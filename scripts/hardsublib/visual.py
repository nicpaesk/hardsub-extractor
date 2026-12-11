"""Optional visual cross-check of a completed English Accurate extraction on macOS."""
from __future__ import annotations

import bisect
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from . import accurate, srtkit
from .paths import engine_dir, work_dir


def color(value):
    value = value.strip().removeprefix("#")
    rgb = (re.fullmatch(r"(\d{1,3}),\s*(\d{1,3}),\s*(\d{1,3})", value)
           or re.fullmatch(r"RGB:\s*r:(\d{1,3})\s+g:(\d{1,3})\s+b:(\d{1,3})(?:\s+L:\d{1,3})?", value))
    if rgb:
        return bytes(map(int, rgb.groups())).hex().upper()
    if not re.fullmatch(r"[0-9a-fA-F]{6}", value):
        raise ValueError("Use RRGGBB hex or R,G,B decimal values")
    return value.upper()


def _vsf_color(value):
    if not value:
        return "none"
    r, g, b = bytes.fromhex(color(value))
    light = round(0.299*r + 0.587*g + 0.114*b)
    return f"RGB: r:{r} g:{g} b:{b} L:{light}"


def search(workdir, video, meta, fills, outline):
    """Run the bundled Mac VSF in isolation. Its times are only candidate windows."""
    source = engine_dir(workdir) / "backend/subfinder/macos"
    y0, y1, x0, x1 = meta["area"]
    w, h = meta["width"], meta["height"]
    intervals = []
    with tempfile.TemporaryDirectory(dir=work_dir(workdir), prefix="visual_") as tmp:
        root = Path(tmp)
        local = root / "vsf"
        shutil.copytree(source, local)
        exe = local / "VideoSubFinderCli"
        exe.chmod(0o755)
        movie = root / ("input" + video.suffix)
        movie.symlink_to(video.resolve())
        settings = local / "settings/general.cfg"
        template = settings.read_text(encoding="utf-8")
        # A separate search for each color avoids relying on GUI-specific list encoding.
        for fill in fills:
            config = template
            for key, value in [("use_filter_color", fill), ("use_outline_filter_color", outline)]:
                config, count = re.subn(rf"^{key} = .*$", f"{key} = {_vsf_color(value)}",
                                        config, flags=re.MULTILINE)
                if count != 1:
                    raise RuntimeError(f"Unknown VSF settings format for {key}")
            settings.write_text(config, encoding="utf-8")
            dest = root / fill
            dest.mkdir()
            times = dest / "times.srt"
            print(f"[refine] VideoSubFinder FFmpeg CPU search fill={fill} outline={outline}")
            cmd = [exe, "-r", "-ovffmpeg", "-i", movie, "-o", dest, "-ces", times,
                   "-gs", settings, "-te", str(1-y0/h), "-be", str(1-y1/h),
                   "-le", str(x0/w), "-re", str(x1/w), "-nthr", "3"]
            done = False
            # Inherit the worker's process group so its watchdog also kills VSF.
            with subprocess.Popen(cmd, cwd=local, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, errors="replace") as proc:
                for line in proc.stdout:
                    print(line.rstrip())
                    done |= line.rstrip().endswith("FINISH")
            if proc.returncode or not done or not times.is_file():
                raise RuntimeError(f"VideoSubFinder search failed (exit {proc.returncode})")
            entries = srtkit.parse_srt(times)
            blocks = re.split(r"\n\s*\n", times.read_text(encoding="utf-8-sig").strip())
            if len(entries) != sum(bool(b) for b in blocks):
                raise RuntimeError("Unrecognized VideoSubFinder timing output")
            print(f"[refine] fill={fill} visual intervals={len(entries)}")
            for entry in entries:
                if entry.end_ms < entry.start_ms:
                    raise RuntimeError("VideoSubFinder returned a reversed interval")
                intervals.append(dict(fill=fill, start_ms=entry.start_ms, end_ms=entry.end_ms))
    return sorted(intervals, key=lambda x: x["start_ms"])


def pixel_mask(image, fills, outline, tolerance):
    import cv2
    import numpy as np

    def near(value):
        bgr = np.array(list(bytes.fromhex(value))[::-1], dtype=int)
        return cv2.inRange(image, np.maximum(0, bgr-tolerance).astype("uint8"),
                           np.minimum(255, bgr+tolerance).astype("uint8"))

    mask = near(fills[0])
    for value in fills[1:]:
        mask |= near(value)
    if outline:
        mask &= cv2.dilate(near(outline), np.ones((9, 9), dtype="uint8"))
    return mask


def select_boxes(records, mask):
    """Keep the original OCR strings. Save rejected boxes separately for review."""
    import cv2
    import numpy as np

    accepted, rejected = [], []
    ink = np.zeros_like(mask)
    for record in records:
        if not record["text"]:
            continue
        poly = np.array(record["polygon"], dtype=np.int32)
        region = cv2.fillPoly(np.zeros_like(mask), [poly], 255)
        matched = region & mask
        if cv2.countNonZero(matched) >= max(3, cv2.countNonZero(region) * 0.01):
            accepted.append(record)
            ink |= matched
        else:
            rejected.append(record)
    return (tuple(accurate.lines_from_records(accepted)),
            tuple(accurate.lines_from_records(rejected)), ink)


def similar_ink(first, current):
    import cv2
    size = cv2.countNonZero(first) + cv2.countNonZero(current)
    return size > 0 and 2 * cv2.countNonZero(first & current) >= 0.97 * size


def window_map(intervals, times):
    """Map VSF hints to frames with overlapping display times, including VFR."""
    windows = [[] for _ in range(len(times) - 1)]
    for i, hint in enumerate(intervals):
        start = max(0, bisect.bisect_right(times, hint["start_ms"]) - 1)
        stop = min(len(windows), bisect.bisect_right(times, hint["end_ms"]))
        if start >= stop:
            raise RuntimeError("Visual interval outside the movie timeline")
        for frame in range(start, stop):
            windows[frame].append(i)
    return windows


def consolidate(frames, times, windows):
    """Generate review proposals only. Never use these votes to write the draft."""
    segments, checks = [], []
    variants = []
    previous = None
    reference = None

    def span(start, end):
        return dict(start_frame=start, end_frame_exclusive=end,
                    start_ms=times[start], end_ms=times[end])

    def emit(start, end, lines, votes):
        if times[end] <= times[start]:
            raise RuntimeError("Subtitle shorter than SRT time resolution")
        segments.append(dict(**span(start, end), lines=list(lines), votes=votes))

    def flush(end):
        if not variants:
            return
        counts = Counter(text for _, text in variants)
        ranked = counts.most_common()
        if ranked[0][1] * 2 > len(variants):
            votes = [dict(lines=list(text), frames=n) for text, n in ranked]
            emit(variants[0][0], end, ranked[0][0], votes)
        else:
            # There is no strict majority. Retain the exact sequence.
            start, last = variants[0]
            for i, text in variants[1:]:
                if text != last:
                    emit(start, i, last, [])
                    start, last = i, text
            emit(start, end, last, [])
        variants.clear()

    for i, lines, excluded, ink in frames:
        window = windows[i]
        # Removing only ASCII spaces keeps all punctuation, case and row boundaries.
        key = (window, tuple(s.replace(" ", "") for s in lines) if window else lines)
        if key != previous or (lines and window and not similar_ink(reference, ink)):
            flush(i)
            reference = ink
            previous = key
        if lines:
            variants.append((i, lines))

        gap = bool(window and not lines)
        if excluded or gap:
            reason = dict(excluded=list(excluded), visual_gap=gap, windows=window if gap else [])
            if (checks and checks[-1]["end_frame_exclusive"] == i
                    and all(checks[-1][k] == v for k, v in reason.items())):
                checks[-1].update(span(checks[-1]["start_frame"], i+1))
            else:
                checks.append(dict(**span(i, i+1), **reason))
    flush(len(times)-1)
    return segments, checks


def verified_frames(video, audit, area, timeline, fills, outline, tolerance, monitor=None, segments=None):
    y0, y1, x0, x1 = area
    total = len(timeline.stamps)
    started = last_log = time.monotonic()
    container, stream = accurate.open_video(video)
    count = 0
    pos = 0
    try:
        with audit.open(encoding="utf-8") as rows:
            for i, frame in enumerate(container.decode(stream)):
                if i >= total or accurate.frame_stamp(frame) != timeline.stamps[i]:
                    raise RuntimeError(f"Decode mismatch at frame {i}")
                stamp = timeline.stamps[i]
                row = json.loads(next(rows, "null"))
                crop = frame.to_ndarray(format="bgr24")[y0:y1, x0:x1].copy()
                if (not row or row["frame"] != i or row["pts"] != stamp.pts
                        or row["time_base"] != str(stamp.time_base) or row["duration"] != stamp.duration
                        or row["time_exact"] != str(stamp.time - timeline.origin)
                        or row["crop_sha256"] != hashlib.sha256(crop).hexdigest()
                        or row["lines"] != accurate.lines_from_records(row["ocr"])):
                    raise RuntimeError(f"Incorrect or missing Accurate audit at frame {i}")
                if segments is not None:
                    while pos < len(segments) and i >= segments[pos]["end_frame_exclusive"]:
                        pos += 1
                    active = segments[pos] if pos < len(segments) and i >= segments[pos]["start_frame"] else None
                    if row["lines"] != (active["lines"] if active else []):
                        raise RuntimeError(f"Frame audit disagrees with raw SRT at frame {i}")
                mask = pixel_mask(crop, fills, outline, tolerance)
                if monitor is not None:
                    monitor.observe(crop, mask)
                yield i, *select_boxes(row["ocr"], mask)
                count += 1
                now = time.monotonic()
                if now - last_log >= 10 or count == total:
                    print(f"[refine] verified={count}/{total} ({100*count/total:.1f}%) "
                          f"speed={count/(now-started):.2f} fps skipped=0 failed=0 fallback=none")
                    last_log = now
            if count != total or next(rows, None) is not None:
                raise RuntimeError("Movie and frame audit lengths differ")
    finally:
        container.close()


def clean_readings(video, area, timeline, items, recognizer, fills, outline, tolerance):
    """Use one high-contrast rendering per event as a second opinion only."""
    import cv2
    y0, y1, x0, x1 = area
    # A rejected line and a raw cue can have the same midpoint.
    selected = {}
    for item in items:
        i = (item["start_frame"] + item["end_frame_exclusive"]) // 2
        selected.setdefault(i, []).append(item)
    container, stream = accurate.open_video(video)
    done = 0
    last_log = time.monotonic()
    try:
        for i, frame in enumerate(container.decode(stream)):
            if not selected:
                break
            if i not in selected:
                continue
            if accurate.frame_stamp(frame) != timeline.stamps[i]:
                raise RuntimeError(f"Clean OCR frame mismatch at {i}")
            crop = frame.to_ndarray(format="bgr24")[y0:y1, x0:x1]
            mask = pixel_mask(crop, fills, outline, tolerance)
            lines, boxes = recognizer(cv2.cvtColor(255 - mask, cv2.COLOR_GRAY2BGR))
            for item in selected.pop(i):
                done += 1
                item["clean_ocr"] = dict(frame=i, lines=lines, boxes=boxes,
                                         disagrees=lines != item.get("lines", []))
            if time.monotonic() - last_log >= 10 or not selected:
                print(f"[refine] cleaned image OCR {done}/{len(items)}")
                last_log = time.monotonic()
        if selected:
            raise RuntimeError("Incomplete clean OCR pass")
    finally:
        container.close()


def attach_boundary_alerts(segments, checks):
    """Reuse the cue's own boundary sheet for a split without a pixel change."""
    starts = {s["start_frame"]: s for s in segments}
    extra = []
    for check in checks:
        segment = starts.get(check["start_frame"])
        if (segment and not check["excluded"] and not check["windows"]
                and check.get("issues") == ["draft boundary without visual change"]):
            segment["boundary_alert"] = check
        else:
            extra.append(check)
    return extra


def refine(workdir, video, srt, fills, outline=None, tolerance=32, clean_ocr=False, force=False,
           deep=False, engines=None):
    from . import signals, evidence, readers
    fills = list(dict.fromkeys(color(value) for value in fills))
    outline = color(outline) if outline else None
    if (not fills and not deep) or not 0 <= tolerance <= 255:
        raise ValueError("Provide at least one --fill and a --tolerance between 0 and 255")
    output = srt.with_suffix(".visual.srt")
    report = output.with_suffix(".json")
    if not force and (output.exists() or report.exists()):
        raise FileExistsError(f"Visual output already exists. Use --force to replace {output} and {report}")
    raw = srt.read_bytes()
    meta = json.loads(srt.with_suffix(".hardsub.json").read_text(encoding="utf-8"))
    data = json.loads(srt.with_suffix(".accuracy.json").read_text(encoding="utf-8"))
    total = data["total_video_frames"]
    if (meta["mode"] != "accurate" or meta["language"] != "en" or data["status"] != "complete"
            or total != data["processed_frames"] or total != data["decoded_frames"]
            or data["failed_frames"] or data["skipped_frames"] or data["fallbacks"]):
        raise ValueError("Refine requires a complete English Accurate extraction without skipped frames")
    if [(e.start_ms, e.end_ms, e.lines) for e in srtkit.parse_srt(srt)] != [
            (r["start_ms"], r["end_ms"], r["lines"]) for r in data["segments"]]:
        raise ValueError("Use the original Accurate SRT matching the audit")
    audit = srt.with_suffix(".frames.jsonl")
    area = meta["area"]
    print(f"[refine] source={srt} area={area} total={total} tolerance={tolerance}")
    timeline = accurate.scan_video(video)
    if len(timeline.stamps) != total or str(timeline.origin) != data["timeline_origin"]:
        raise RuntimeError("Movie and original Accurate timeline differ")
    times = [accurate.milliseconds(s.time - timeline.origin) for s in timeline.stamps]
    times.append(accurate.milliseconds(timeline.end - timeline.origin))
    segments = data["segments"]
    last = 0
    for segment in segments:
        a, b = segment["start_frame"], segment["end_frame_exclusive"]
        if not (last <= a < b <= total and times[a] == segment["start_ms"] and times[b] == segment["end_ms"]):
            raise ValueError("Invalid Accurate segment boundaries")
        last = b
    monitor = signals.Monitor() if deep else None
    if deep:
        styles = signals.discover(video, audit, area, timeline)
        if not fills:
            fills = styles["fills"]
    intervals = search(workdir, video, meta, fills, outline)
    windows = window_map(intervals, times)
    rows = verified_frames(video, audit, area, timeline, fills, outline, tolerance, monitor, segments)
    proposals, checks = consolidate(rows, times, windows)
    if deep:
        verification = monitor.verify(segments, checks, times)
        checks = attach_boundary_alerts(segments, checks)
    for check in checks:
        i = (check["start_frame"] + check["end_frame_exclusive"]) // 2
        check["frame"] = i
        check["time_exact"] = str(timeline.stamps[i].time - timeline.origin)
    result = dict(status="complete", video=str(video.resolve()), area=area,
                  video_size=video.stat().st_size, video_mtime_ns=video.stat().st_mtime_ns,
                  total_video_frames=total, verified_frames=total, source=str(srt.resolve()),
                  fills=fills, outline=outline, tolerance=tolerance, intervals=intervals,
                  segments=segments, checks=checks, proposals=proposals,
                  source_sha256=hashlib.sha256(raw).hexdigest(), proposal_policy="review-only")
    if deep:
        result.update(styles=styles, verification=verification)
        selected = readers.PRIMARY if engines is None else engines
        evidence.analyze(workdir, video, timeline, result, monitor.signals, selected)
    elif clean_ocr and (items := segments + [c for c in checks if c["visual_gap"]]):
        models = engine_dir(workdir) / "backend/models/V5"
        recognizer = accurate.ServerOCR(models, max(area[1]-area[0], area[3]-area[2]))
        result["clean_models"] = recognizer.description
        clean_readings(video, area, timeline, items, recognizer, fills, outline, tolerance)
        print(f"[refine] cleaned OCR disagreements={sum(r['clean_ocr']['disagrees'] for r in items)} "
              "(review only)")
    with tempfile.TemporaryDirectory(dir=srt.parent) as tmp:
        draft = Path(tmp) / output.name
        info = Path(tmp) / report.name
        if srt.read_bytes() != raw:
            raise RuntimeError("Raw SRT changed during refinement")
        draft.write_bytes(raw)
        result["draft_sha256"] = hashlib.sha256(draft.read_bytes()).hexdigest()
        info.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        info.replace(report)
        draft.replace(output)
    if not segments:
        print("[refine] WARNING empty raw SRT. Inspect all candidate images for possible omissions.")
    if not intervals:
        print("[refine] No VSF intervals. Spacing votes disabled, color exclusions still require review.")
    print(f"[refine] raw entries={len(data['segments'])} draft entries={len(segments)} "
          f"review-only proposals={len(proposals)} checks={len(checks)} visual gaps={sum(c['visual_gap'] for c in checks)}")
    print(f"[refine] review draft {output} with {report}")
    return result


if __name__ == "__main__":
    options = json.loads(sys.argv[1])
    for key in ("workdir", "video", "srt"):
        options[key] = Path(options[key])
    refine(**options)
