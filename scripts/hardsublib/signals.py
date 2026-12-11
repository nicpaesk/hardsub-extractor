"""Estimate subtitle styles and compare pixel activity with the draft on every frame."""
from collections import Counter
from dataclasses import dataclass
import json
import time

from . import accurate


def _palette(patch):
    """Estimate a glyph interior and neighboring outline using local contrast."""
    import cv2
    import numpy as np
    if min(patch.shape[:2]) < 3:
        return None
    bg = np.median(patch.reshape(-1, 3), axis=0)
    distance = np.max(np.abs(patch.astype('int16') - bg), axis=2)
    candidates = distance >= max(40, np.percentile(distance, 90))
    if candidates.sum() < 4:
        return None
    fill = np.median(patch[candidates], axis=0).round().astype('int16')
    core = (np.max(np.abs(patch.astype('int16') - fill), axis=2) < 28).astype('uint8')
    if not core.any():
        return None
    ring = cv2.dilate(core, np.ones((5, 5), 'uint8')) - core
    if not ring.any():
        return None
    outline = np.median(patch[ring > 0], axis=0)
    stroke = 2 * np.median(cv2.distanceTransform(np.pad(core, 1), cv2.DIST_L2, 3)[1:-1,1:-1][core > 0])
    return tuple(map(int, fill[::-1])), tuple(map(int, outline[::-1])), round(float(stroke), 1)


def discover(video, audit, area, timeline):
    """Accumulate recurring colors and geometry without keeping movie frames in RAM."""
    import numpy as np
    y0, y1, x0, x1 = area
    colors = Counter()
    styles = {}
    last = time.monotonic()
    container, stream = accurate.open_video(video)
    try:
        with audit.open(encoding="utf-8") as rows:
            for i, frame in enumerate(container.decode(stream)):
                row = json.loads(next(rows, "null"))
                if not row or row["frame"] != i or accurate.frame_stamp(frame) != timeline.stamps[i]:
                    raise RuntimeError(f"Style discovery audit mismatch at frame {i}")
                if time.monotonic() - last > 10:
                    print(f"[refine] discovering styles frame={i}/{len(timeline.stamps)}")
                    last = time.monotonic()
                if not row["ocr"]:
                    continue
                image = frame.to_ndarray(format="bgr24")[y0:y1, x0:x1]
                tops = []
                for box in row["ocr"]:
                    if not box["text"]:
                        continue
                    points = np.array(box['polygon'], dtype=int)
                    x, y = np.maximum(0, points.min(axis=0))
                    right, bottom = points.max(axis=0)
                    patch = image[y:bottom+1, x:right+1]
                    palette = _palette(patch)
                    if palette is None:
                        continue
                    fill, outline, stroke = palette
                    group = tuple(round(v/32) for v in fill)
                    center = int((right+x)/2)
                    width = x1-x0
                    alignment = "center" if abs(center-width/2) < width*0.12 else ("left" if center < width/2 else "right")
                    height = int(bottom-y+1)
                    key = (group, int((y+bottom)//2)//8, alignment)
                    stats = styles.setdefault(key, dict(count=0, fills=Counter(), outlines=Counter(),
                        heights=Counter(), strokes=Counter(), spacings=Counter(), ymin=int(y), ymax=int(bottom)+1))
                    stats["count"] += 1
                    stats["fills"][fill] += 1
                    stats["outlines"][outline] += 1
                    stats["heights"][height] += 1
                    stats["strokes"][stroke] += 1
                    stats["ymin"] = min(stats["ymin"], int(y))
                    stats["ymax"] = max(stats["ymax"], int(bottom)+1)
                    if tops and int(y)-tops[-1] > height/2:
                        stats["spacings"][int(y)-tops[-1]] += 1
                    tops.append(int(y))
                    colors[group] += (2 if alignment == "center" else 1) * (1 + min(fill)/255)
    finally:
        container.close()

    def typical(counter):
        return counter.most_common(1)[0][0] if counter else None

    ranked = sorted(styles.items(), key=lambda pair: pair[1]["count"], reverse=True)
    profiles = []
    for (group, _, alignment), stat in ranked[:64]:
        profiles.append(dict(fill=bytes(typical(stat["fills"])).hex().upper(),
            outline=bytes(typical(stat["outlines"])).hex().upper(), observations=stat["count"],
            y=[y0+stat["ymin"], y0+stat["ymax"]], height=typical(stat["heights"]),
            stroke_px=typical(stat["strokes"]), line_spacing=typical(stat["spacings"]), alignment=alignment))
    # Alternate palettes remain eligible for independent checks. Do not make a
    # minority color (e.g. scene signage) a reason to delete the raw evidence.
    primary = colors.most_common(1)
    if primary:
        group = primary[0][0]
        best = next(stat for (g, _, _), stat in ranked if group == g)
        fill = bytes(typical(best["fills"])).hex().upper()
    else:
        fill = "FFFFFF"
        print("[refine] WARNING no usable OCR boxes, testing white for visual omissions")
    fills = matching_fills(fill, profiles)
    print(f"[refine] discovered profiles={len(profiles)} fills={fills} outline estimates are advisory")
    return dict(primary=fill, fills=fills, profiles=profiles)


def matching_fills(primary, profiles):
    """Run independent color searches for recurrent alternatives in the same row."""
    fills = [primary]
    anchors = [p for p in profiles if p["fill"] == primary]
    for candidate in profiles:
        if candidate["observations"] < 3 or len(fills) >= 4:
            continue
        shade = bytes.fromhex(candidate["fill"])
        if any(max(abs(a-b) for a,b in zip(shade, bytes.fromhex(f))) <= 32 for f in fills):
            continue
        if any(a["alignment"] == candidate["alignment"]
               and abs(a["y"][1]-candidate["y"][1]) <= a["height"]*0.4
               and 0.7 <= candidate["height"]/a["height"] <= 1.3 for a in anchors):
            fills.append(candidate["fill"])
    return fills


@dataclass
class Signal:
    bands: list
    cut: bool
    sharpness: float


def bands(mask):
    """Find horizontal rows of small glyph-like components across the full crop."""
    import cv2
    import numpy as np
    h, w = mask.shape
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    valid = (stats[:, 4] >= 2) & (stats[:, 2] < max(10, w*0.25)) & (stats[:, 3] < max(12, h*0.85))
    valid[0] = False
    ink = valid[labels].astype('uint8')
    ys = np.flatnonzero(ink.sum(axis=1) >= 4)
    rows = []
    for group in np.split(ys, np.flatnonzero(np.diff(ys) > 4)+1):
        if len(group) < 4:
            continue
        top, bottom = int(group[0]), int(group[-1])+1
        if bottom-top > max(80, h*0.4):
            continue
        rows.append((top, bottom))
    return rows, ink


class Monitor:
    """Observe every frame independently of OCR boxes, VSF and SRT text."""
    def __init__(self):
        self.signals = []
        self.previous = None
        self.anchor = None

    def observe(self, image, mask):
        import cv2
        import numpy as np
        from .visual import similar_ink
        rows, ink = bands(mask)
        active = bool(rows)
        cut = self.previous is None or bool(self.signals[-1].bands) != active
        if active and not cut:
            cut = not similar_ink(self.previous, ink) or not similar_ink(self.anchor, ink)
        if cut:
            self.anchor = ink
        self.previous = ink
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if active:
            gray = np.vstack([gray[a:b] for a, b in rows])
        clarity = float(cv2.Laplacian(gray, cv2.CV_32F).var())
        self.signals.append(Signal(rows, cut, clarity))

    def verify(self, segments, checks, times):
        """Compare draft occupancy and transitions, including times with no VSF hit."""
        count = len(self.signals)
        if count != len(times)-1:
            raise RuntimeError("Incomplete independent verification")
        boundaries = {i for s in segments for i in (s["start_frame"], s["end_frame_exclusive"])}
        pos = 0
        alerts = []
        for i, sig in enumerate(self.signals):
            while pos < len(segments) and i >= segments[pos]["end_frame_exclusive"]:
                pos += 1
            cue = segments[pos] if pos < len(segments) and i >= segments[pos]["start_frame"] else None
            expected = len(cue["lines"]) if cue else 0
            seen = len(sig.bands)
            issues = []
            if seen != expected:
                issues.append("extra visible line" if seen > expected else "fewer visible lines")
            if i and sig.cut and i not in boundaries and (seen or self.signals[i-1].bands):
                issues.append("visual change inside interval")
            if i and not sig.cut and i in boundaries:
                issues.append("draft boundary without visual change")
            if not issues:
                continue
            if (alerts and alerts[-1]["end_frame_exclusive"] == i and not sig.cut
                    and alerts[-1]["issues"] == issues and i not in boundaries):
                alerts[-1].update(end_frame_exclusive=i+1, end_ms=times[i+1])
                continue
            alerts.append(dict(start_frame=i, end_frame_exclusive=i+1, start_ms=times[i],
                               end_ms=times[i+1], issues=issues, observed_lines=seen,
                               expected_lines=expected, excluded=[], visual_gap=not cue, windows=[]))
        by_span = {(c["start_frame"], c["end_frame_exclusive"]): c for c in checks}
        for alert in alerts:
            existing = by_span.get((alert["start_frame"], alert["end_frame_exclusive"]))
            if existing is None:
                checks.append(alert)
            else:
                for key in ("issues", "observed_lines", "expected_lines"):
                    existing[key] = alert[key]
        checks.sort(key=lambda c: c["start_frame"])
        cuts = [i for i, s in enumerate(self.signals) if i and s.cut]
        print(f"[refine] independent check={count}/{count} transitions={len(cuts)} alerts={len(alerts)}")
        return dict(checked_frames=count, transitions=cuts, alerts=len(alerts))
