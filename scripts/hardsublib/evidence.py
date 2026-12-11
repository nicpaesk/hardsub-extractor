"""Plan OCR and contact sheets from exact decoded frame indices."""
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
import time

from . import accurate, readers


def plan(item, signals):
    start, stop = item["start_frame"], item["end_frame_exclusive"]
    center = (start + stop - 1) / 2
    best = max(range(start, stop), key=lambda i: (bool(signals[i].bands),
               signals[i].sharpness, -abs(i-center)))
    # Even inside an OCR cue the pixels may change. Stay in the best frame's run.
    left = right = best
    if signals[best].bands:
        while left > start and not signals[left].cut:
            left -= 1
        while right+1 < stop and not signals[right+1].cut:
            right += 1
    picks = sorted(range(left, right+1), key=lambda i: abs(i-best))[:9]
    if len(picks) % 2 == 0:
        picks.pop()
    return dict(before=start-1 if start else None, first=start, clearest=best,
                median_frames=sorted(picks), last=stop-1, after=stop if stop < len(signals) else None,
                bands=signals[best].bands)


def median_image(images):
    """Bound intermediate allocations by combining one strip at a time."""
    import numpy as np
    if len(images) < 3:
        return None
    output = np.empty_like(images[0])
    for y in range(0, output.shape[0], 64):
        block = np.stack([img[y:y+64] for img in images])
        block.partition(len(images)//2, axis=0)
        output[y:y+64] = block[len(images)//2]
    return output


def visit(video, area, timeline, items, handle, include_edges):
    """Single sequential decode per pass. Retain only active evidence frames."""
    schedule = defaultdict(list)
    finish = defaultdict(list)
    for k, item in enumerate(items):
        plan = item["evidence"]
        wanted = set(plan["median_frames"]) | {plan["clearest"]}
        if include_edges:
            wanted.update(plan[key] for key in ("before", "first", "last", "after") if plan[key] is not None)
        for i in wanted:
            schedule[i].append(k)
        finish[max(wanted)].append(k)
    y0, y1, x0, x1 = area
    active = defaultdict(dict)
    container, stream = accurate.open_video(video)
    last_log = time.monotonic()
    try:
        for i, frame in enumerate(container.decode(stream)):
            if not schedule:
                break
            if accurate.frame_stamp(frame) != timeline.stamps[i]:
                raise RuntimeError(f"Evidence timestamp mismatch at frame {i}")
            if time.monotonic() - last_log > 10:
                print(f"[refine] preparing evidence frame={i}/{len(timeline.stamps)}")
                last_log = time.monotonic()
            if i not in schedule:
                continue
            crop = frame.to_ndarray(format="bgr24")[y0:y1, x0:x1].copy()
            for k in schedule.pop(i):
                active[k][i] = crop
            for k in finish.pop(i, []):
                images = active.pop(k)
                indices = items[k]["evidence"]["median_frames"]
                combined = median_image([images[j] for j in indices])
                handle(k, items[k], images, combined)
        if schedule or active or finish:
            raise RuntimeError("Missing frames for evidence")
    finally:
        container.close()


def variants(image, composite, bands, fills, outline, tolerance):
    """All variants are advisory. Retain the original for comparison."""
    import cv2
    import numpy as np
    from .visual import pixel_mask

    yield "original", image
    if composite is not None:
        yield "temporal_median", composite
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    yield "inverted_gray", cv2.cvtColor(255-gray, cv2.COLOR_GRAY2BGR)
    yield "contrast", cv2.cvtColor(cv2.createCLAHE(clipLimit=2.0).apply(gray), cv2.COLOR_GRAY2BGR)
    core = pixel_mask(image, fills, outline, tolerance)
    yield "mask", cv2.cvtColor(255-core, cv2.COLOR_GRAY2BGR)
    for threshold in sorted({max(0, tolerance-16), min(255, tolerance+32)} - {tolerance}):
        mask = pixel_mask(image, fills, outline, threshold)
        yield f"mask_{threshold}", cv2.cvtColor(255-mask, cv2.COLOR_GRAY2BGR)
    keep = cv2.dilate(core, np.ones((9, 9), dtype="uint8"))
    yield "with_outline", cv2.bitwise_and(image, image, mask=keep)
    # Limit large magnifications to the rows with ink. Always run the full original.
    focus = image
    if bands:
        focus = image[max(0,bands[0][0]-12):bands[-1][1]+12]
    for factor in (2, 3):
        yield f"scale_{factor}x", cv2.resize(focus, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
    for j, (top, bottom) in enumerate(bands):
        pad = max(4, (bottom-top)//3)
        start = max(top-pad, (bands[j-1][1]+top)//2 if j else 0)
        stop = min(bottom+pad, (bottom+bands[j+1][0])//2 if j+1 < len(bands) else len(image))
        yield f"line_{j+1}", cv2.copyMakeBorder(image[start:stop], 8, 8, 8, 8, cv2.BORDER_REPLICATE)


def analyze(workdir, video, timeline, result, signals, names):
    items = result["segments"] + result["checks"]
    for entry in items:
        entry["evidence"] = plan(entry, signals)
    result["ocr_models"] = {}
    if not items:
        print("[refine] no candidates for supplemental OCR")
        return
    area = result["area"]
    with ExitStack() as stack:
        run, models = readers.readers(workdir, names, stack, max(area[1]-area[0], area[3]-area[2])*3)
        result["ocr_models"] = models
        done = 0
        started = last_log = time.monotonic()

        def recognize(k, item, images, combined):
            nonlocal done, last_log
            ev = item["evidence"]
            image = images[ev["clearest"]]
            readings = item["readings"] = {}
            differences = item["disagreements"] = []
            for method, variant in variants(image, combined, ev["bands"], result["fills"],
                                            result["outline"], result["tolerance"]):
                try:
                    readings[method] = run(variant)
                except Exception as exc:
                    raise RuntimeError(f"Frame {ev['clearest']} variant {method}: {exc}") from exc
                expected = item.get("lines", [])
                if method.startswith("line_"):
                    j = int(method[5:])-1
                    expected = expected[j:j+1]
                for engine, lines in readings[method].items():
                    if engine in readers.PRIMARY and lines != expected:
                        differences.append(f"{method}/{engine}")
                if method == "mask" and "paddle" in readings[method]:
                    lines = readings[method]["paddle"]
                    item["clean_ocr"] = dict(frame=ev["clearest"], lines=lines,
                                             disagrees=lines != item.get("lines", []))
                if time.monotonic() - last_log > 10:
                    print(f"[refine] OCR {done}/{len(items)} frame={ev['clearest']} variant={method}")
                    last_log = time.monotonic()
            done += 1
            if done == len(items) or done == 1 or done % 10 == 0:
                print(f"[refine] supplemental OCR {done}/{len(items)} "
                      f"rate={done/(time.monotonic()-started):.3f} events/s")

        visit(video, area, timeline, items, recognize, include_edges=False)


def sheets(video, report, root, width):
    """Produce one labeled sheet per occurrence or check. Never fill missing edge frames."""
    from PIL import Image, ImageDraw
    from .frames import _load_font
    timeline = accurate.scan_video(video)
    if len(timeline.stamps) != report["verified_frames"]:
        raise RuntimeError("Evidence movie length changed")
    target = Path(root) / "evidence"
    target.mkdir(exist_ok=True)
    font = _load_font(19)
    items = report["segments"] + report["checks"]
    width = max(420, width//2)

    def render(k, item, images, combined):
        ev = item["evidence"]
        label = item.get("id") or f"E{item['entry']:04d}"
        h, w = images[ev["first"]].shape[:2]
        row = round(h*width/w)+42
        sheet = Image.new("RGB", (2*width, 3*row), (21, 25, 32))
        draw = ImageDraw.Draw(sheet)
        for j, key in enumerate(("before", "first", "clearest", "median", "last", "after")):
            x, y = (j%2)*width, (j//2)*row
            if key == "median":
                img = combined
                desc = f"Median of {len(ev['median_frames'])} frames" if img is not None else "Too few stable frames"
            else:
                index = ev[key]
                img = images.get(index)
                desc = key.title()
                if index is None:
                    desc += " outside video"
                else:
                    ms = accurate.milliseconds(timeline.stamps[index].time-timeline.origin)
                    desc += f"  #{index}  {ms} ms"
            draw.text((x+8, y+7), label+"  "+desc, font=font, fill=(255,218,122))
            if img is not None:
                tile = Image.fromarray(img[:, :, ::-1].copy()).resize((width,row-42), Image.Resampling.LANCZOS)
                sheet.paste(tile, (x, y+38))
        path = target / f"{label}.png"
        sheet.save(path)
        item["evidence_sheet"] = str(path)

    visit(video, report["area"], timeline, items, render, include_edges=True)
