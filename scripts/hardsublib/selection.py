"""Decide locally which occurrences need screenshots before the first AI request."""
import bisect
import json
import re
from pathlib import Path

from . import blind, review, srtkit


MIN_SCORE = 0.90


def _scores(srt, visual):
    """Find the weakest recognized box across every frame of each occurrence.

    The frame audit is next to the original SRT, including for existing deep packs.
    Never infer a high score from a missing frame, an unrelated audit or a blank box.
    """
    path = Path(srt).with_suffix("").with_suffix(".frames.jsonl")
    segments = visual["segments"]
    scores = [1.0] * len(segments)
    pos = count = 0
    try:
        with path.open(encoding="utf-8") as audit:
            for line in audit:
                row = json.loads(line)
                if row["frame"] != count:
                    return None
                while pos < len(segments) and count >= segments[pos]["end_frame_exclusive"]:
                    pos += 1
                active = pos < len(segments) and count >= segments[pos]["start_frame"]
                if row["lines"] != (segments[pos]["lines"] if active else []):
                    return None
                if active:
                    values = [box.get("score") for box in row["ocr"] if box["text"]]
                    if not values or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in values):
                        scores[pos] = None
                    elif scores[pos] is not None:
                        scores[pos] = min(scores[pos], *values)
                count += 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not count or count != visual["verified_frames"] or any(
            not 0 <= s["start_frame"] < s["end_frame_exclusive"] <= count for s in segments):
        return None
    return scores


def _suspicious(lines):
    # Flag possible OCR artifacts for inspection. Never normalize the source text.
    text = "\n".join(lines)
    return (any(not line.strip() or line != line.strip() for line in lines)
            or bool(re.search(r"\ufffd|\t|  | [,.!?;:]|[,!?;:][a-zA-Z]|[!?]{2,}|[,;:]{2,}|(?<!\.)\.\.(?!\.)", text))
            or any(text.count(left) != text.count(right) for left, right in ("()", "[]", "“”"))
            or text.count('"') % 2 != 0)


def _primary_agrees(segment):
    variants = segment.get("readings", {})
    if "original" not in variants:
        return False
    for method, readings in variants.items():
        expected = segment["lines"]
        if method.startswith("line_"):
            index = int(method[5:]) - 1
            expected = expected[index:index+1]
        if any(readings.get(engine) != expected for engine in ("paddle", "vision")):
            return False
    return True


def plan(manifest, mode):
    """Return review reasons by ID. An empty list authorizes unchanged local OCR."""
    items = manifest["items"]

    def all_items(reason):
        return {item["id"]: [reason] for item in items}

    if mode == "exhaustive":
        return all_items("exhaustive review")
    source = manifest["source"]
    srt = Path(source["srt"])
    visual = review._visual_report(source["video"], srt) if source["report_sha256"] else None
    if not visual or not visual.get("verification"):
        return all_items("no deep verification")
    if not (visual["verification"].get("checked_frames") == visual.get("verified_frames")
            == visual.get("total_video_frames")):
        return all_items("incomplete deep verification")
    scores = _scores(srt, visual)
    if scores is None:
        return all_items("missing or inconsistent frame confidence audit")

    # Use the same proposal, boundary and primary discrepancy checks as reveal.
    rows, _ = blind._compare(items, {}, srtkit.parse_srt(srt), visual)
    reasons = {row["id"]: row["recheck"] for row in rows}
    segments = visual["segments"]
    ends = [s["end_frame_exclusive"] for s in segments]
    for i, segment in enumerate(segments):
        flags = reasons[items[i]["id"]]
        if not _primary_agrees(segment) and "primary OCR differs" not in flags:
            flags.append("missing or conflicting primary readings")
        if scores[i] is None or scores[i] < MIN_SCORE:
            flags.append("low or missing OCR confidence")
        if _suspicious(segment["lines"]):
            flags.append("suspicious punctuation or spacing")
        if segment.get("issues"):
            flags.append("visual alert")
        if segment.get("boundary_alert") and i and ends[i-1] == segment["start_frame"]:
            reasons[items[i-1]["id"]].append("check shared boundary")

    # C candidates are always checked. Reopen any E interval they call into question.
    for check in visual["checks"]:
        i = bisect.bisect_right(ends, check["start_frame"])
        while i < len(segments) and segments[i]["start_frame"] < check["end_frame_exclusive"]:
            flags = reasons[items[i]["id"]]
            if "overlapping visual check" not in flags:
                flags.append("overlapping visual check")
            i += 1
    return reasons
