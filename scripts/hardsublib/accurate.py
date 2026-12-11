"""Exhaustive, fail-closed OCR for VSE's Accurate mode.

Every decoded frame (including blanks) gets detection AND recognition. Only exact
adjacent OCR line tuples are joined. No FPS arithmetic, temporal sampling, fuzzy
matching, minimum duration, spelling correction or VideoSubFinder is involved.
OCR is still fallible: the frame audit and visual review remain essential.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from .srtkit import write_srt

DET_MODEL = "PP-OCRv5_server_det"
REC_MODEL = "PP-OCRv5_server_rec"


@dataclass(frozen=True)
class Stamp:
    pts: int
    time_base: Fraction
    duration: int

    @property
    def time(self) -> Fraction:
        return self.pts * self.time_base


@dataclass
class Timeline:
    stamps: list[Stamp]
    origin: Fraction
    end: Fraction


def open_video(video):
    import av

    container = av.open(str(video), options={"err_detect": "explode"})
    if not container.streams.video:
        container.close()
        raise ValueError("No video stream")
    stream = container.streams.video[0]
    stream.codec_context.options = {"err_detect": "explode"}
    return container, stream


def frame_stamp(frame) -> Stamp:
    if frame.is_corrupt:
        raise RuntimeError("Corrupt decoded frame; refusing to skip it")
    if frame.pts is None or frame.time_base is None:
        raise RuntimeError("Missing frame PTS/time base; FPS-based timing fallback is forbidden")
    return Stamp(frame.pts, Fraction(frame.time_base), frame.duration or 0)


def scan_video(video, log=print) -> Timeline:
    """Independent decoding pass: exact count and PTS, not container nb_frames.

    Abort on missing/nonmonotonic PTS, damaged frames or unknown final duration.
    Container start time is the media timeline origin (also accounts for audio
    beginning before video). Keep raw PTS in the audit for lossless reconstruction.
    """
    import av

    container, stream = open_video(video)
    stamps = []
    last_log = time.monotonic()
    try:
        origin = Fraction(container.start_time, av.time_base) if container.start_time is not None else None
        for frame in container.decode(stream):
            stamp = frame_stamp(frame)
            if stamps and stamp.time <= stamps[-1].time:
                raise RuntimeError(f"Nonmonotonic/duplicate PTS at frame {len(stamps)}")
            stamps.append(stamp)
            if time.monotonic() - last_log >= 10:
                log(f"[accurate] preflight decoded={len(stamps)}; counting every frame, no sampling")
                last_log = time.monotonic()
        if not stamps:
            raise RuntimeError("Video decoded to zero frames")
        if origin is None:
            origin = stamps[0].time
            log("[accurate] container start time absent; using first video PTS as timeline origin")
        if stamps[0].time < origin:
            raise RuntimeError("Video PTS precedes media origin; cannot represent negative SRT timestamps")
        last = stamps[-1]
        if last.duration > 0:
            end = last.time + last.duration * last.time_base
        elif stream.duration is not None and stream.start_time is not None:
            end = (stream.start_time + stream.duration) * Fraction(stream.time_base)
            log("[accurate] final frame duration absent; using video stream end timestamp")
        else:
            raise RuntimeError("Final frame duration unknown; refusing to guess from average FPS")
        if end <= last.time:
            raise RuntimeError("Invalid final frame end timestamp")
        log(f"[accurate] preflight total_video_frames={len(stamps)} origin={origin} end={end}; PTS verified")
        return Timeline(stamps, origin, end)
    finally:
        container.close()


def milliseconds(seconds: Fraction) -> int:
    # One shared nearest-ms conversion for both sides of each half-open interval.
    value = seconds * 1000
    return (value.numerator * 2 + value.denominator) // (2 * value.denominator)


def group_lines(result) -> tuple[list[str], list[dict]]:
    """Reconstruct visual rows, keeping OCR's literal strings and row breaks.

    rec_polys, not dt_polys, matches rec_texts after Paddle's filtering/sorting.
    Same-row fragments are separated by a space. The reviewer verifies spacing.
    """
    if any(key not in result for key in ("rec_texts", "rec_scores", "rec_polys")):
        raise RuntimeError("PaddleOCR result lacks recognition fields; refusing to treat it as a blank frame")
    texts = result.get("rec_texts", [])
    scores = result.get("rec_scores", [])
    boxes = result.get("rec_polys", [])
    if not (len(texts) == len(scores) == len(boxes)):
        raise RuntimeError("PaddleOCR returned mismatched recognition texts/scores/polygons")
    records = []
    for text, score, poly in zip(texts, scores, boxes):
        points = [[float(x), float(y)] for x, y in poly]
        records.append({"text": text, "score": float(score), "polygon": points})
    records.sort(key=lambda r: (min(p[1] for p in r["polygon"]), min(p[0] for p in r["polygon"])))
    return lines_from_records(records), records


def lines_from_records(records) -> list[str]:
    """Rebuild the rows of an ordered set of audited recognition boxes."""
    rows = []
    for record in records:
        if not record["text"]:
            continue
        ys = [p[1] for p in record["polygon"]]
        top, bottom = min(ys), max(ys)
        for row in rows:
            overlap = min(bottom, row["bottom"]) - max(top, row["top"])
            if overlap > 0.5 * min(bottom - top, row["bottom"] - row["top"]):
                row["parts"].append(record)
                break
        else:
            rows.append({"top": top, "bottom": bottom, "parts": [record]})
    lines = []
    for row in rows:
        parts = sorted(row["parts"], key=lambda r: min(p[0] for p in r["polygon"]))
        lines.append(" ".join(p["text"] for p in parts))
    return lines


class ServerOCR:
    def __init__(self, models: Path, side_limit: int, log=print):
        import paddle
        from paddleocr import PaddleOCR
        import yaml

        paths = {}
        for kind, name in (("det", DET_MODEL), ("rec", REC_MODEL)):
            directory = models / f"{name}_infer"
            for file in ("inference.yml", "inference.json", "inference.pdiparams"):
                if not (directory / file).is_file():
                    raise RuntimeError(f"Missing server model file: {directory / file}; run setup")
            spec = yaml.safe_load((directory / "inference.yml").read_text(encoding="utf-8"))
            if spec["Global"]["model_name"] != name:
                raise RuntimeError(f"Wrong model identity in {directory}")
            paths[kind] = str(directory)
        # Native Paddle on macOS supports CPU. Finding an ONNX provider does NOT
        # make this Paddle predictor accelerated. Explicit CPU, FP32, no HPI.
        paddle.set_device("cpu")
        self.ocr = PaddleOCR(
            text_detection_model_name=DET_MODEL, text_detection_model_dir=paths["det"],
            text_recognition_model_name=REC_MODEL, text_recognition_model_dir=paths["rec"],
            use_doc_orientation_classify=False, use_doc_unwarping=False,
            use_textline_orientation=False, text_rec_score_thresh=0.0,
            text_det_limit_type="max", text_det_limit_side_len=max(32, side_limit),
            text_det_thresh=0.3, text_det_box_thresh=0.3,
            device="cpu", enable_mkldnn=False, enable_hpi=False,
        )
        self.description = {"detection": DET_MODEL, "recognition": REC_MODEL,
                            "paths": paths, "device": paddle.get_device(),
                            "architecture": platform.machine(), "precision": "fp32",
                            "det_box_threshold": 0.3, "recognition_threshold": 0.0,
                            "det_side_limit": max(32, side_limit)}
        log("[accurate] loaded_models=" + json.dumps(self.description))

    def __call__(self, image):
        result = list(self.ocr.predict_iter(image))
        if len(result) != 1:
            raise RuntimeError(f"Expected one OCR result per frame, received {len(result)}")
        lines, records = group_lines(result[0])
        return lines, records


def extract_video(video, output, area, recognizer, *, log=print, progress=None) -> dict:
    """Testable runner; production uses ServerOCR, tests may inject an oracle.

    A per-frame JSONL audit proves frame coverage. A success report is written
    only if the OCR pass matches the independent decode pass frame for frame.
    """
    output = Path(output)
    audit_path = output.with_suffix(".frames.jsonl")
    report_path = output.with_suffix(".accuracy.json")
    temporary = output.with_suffix(".srt.part")
    report = {"status": "running", "algorithm": "VSE.extract_frame_by_det / hardsub exhaustive PTS OCR",
              "models": getattr(recognizer, "description", {"test_double": True}),
              "decoded_frames": 0, "processed_frames": 0, "skipped_frames": 0,
              "failed_frames": 0, "low_confidence_frames": 0, "fallbacks": [],
              "frame_audit": str(audit_path), "segments": []}
    start = time.monotonic()
    container = None
    current_index = None
    try:
        log("[accurate] algorithm=exhaustive detection+recognition on EVERY frame; backend=CPU; fallback=disabled")
        timeline = scan_video(video, log)
        total = len(timeline.stamps)
        report["total_video_frames"] = total
        report["timeline_origin"] = str(timeline.origin)
        ymin, ymax, xmin, xmax = area
        container, stream = open_video(video)
        active = ()
        start_index = 0
        items = []

        def finish(end_index, end_time):
            if not active:
                return
            a = timeline.stamps[start_index].time - timeline.origin
            b = end_time - timeline.origin
            s, e = milliseconds(a), milliseconds(b)
            if e <= s:
                raise RuntimeError("Subtitle interval is too short for millisecond SRT resolution")
            items.append((s, e, list(active)))
            report["segments"].append({"index": len(items), "start_frame": start_index,
                "end_frame_exclusive": end_index, "start_exact": str(a), "end_exact": str(b),
                "start_ms": s, "end_ms": e, "lines": list(active)})

        with audit_path.open("w", encoding="utf-8") as audit:
            last_log = time.monotonic()
            for index, frame in enumerate(container.decode(stream)):
                current_index = index
                report["decoded_frames"] += 1
                stamp = frame_stamp(frame)
                if index >= total or stamp != timeline.stamps[index]:
                    raise RuntimeError(f"Decode passes disagree at frame {index}")
                if not (0 <= ymin < ymax <= frame.height and 0 <= xmin < xmax <= frame.width):
                    raise ValueError(f"Subtitle area outside decoded frame {index}: {frame.width}x{frame.height}")
                pixels = frame.to_ndarray(format="bgr24")[ymin:ymax, xmin:xmax].copy()
                lines, records = recognizer(pixels)  # unconditional, including blank frames
                report["processed_frames"] += 1
                if any(r["score"] < 0.75 for r in records):
                    report["low_confidence_frames"] += 1
                audit.write(json.dumps({"frame": index, "pts": stamp.pts,
                    "time_base": str(stamp.time_base), "duration": stamp.duration,
                    "time_exact": str(stamp.time - timeline.origin), "lines": lines,
                    "ocr": records, "crop_sha256": hashlib.sha256(pixels.tobytes()).hexdigest()},
                    ensure_ascii=False) + "\n")
                audit.flush()
                if tuple(lines) != active:
                    finish(index, stamp.time)
                    active, start_index = tuple(lines), index
                if progress:
                    progress(index + 1, total)
                if index == 0 or index + 1 == total or time.monotonic() - last_log >= 10:
                    speed = (index + 1) / max(time.monotonic() - start, 0.001)
                    log(f"[accurate] processed={index + 1}/{total} ({100*(index+1)/total:.2f}%) "
                        f"speed={speed:.3f} fps skipped=0 failed=0 fallback=none")
                    last_log = time.monotonic()
            if report["processed_frames"] != total:
                raise RuntimeError(f"Premature EOF: processed {report['processed_frames']}/{total} frames")
            finish(total, timeline.end)
        write_srt(temporary, items)
        os.replace(temporary, output)
        report["status"] = "complete"
        log(f"[accurate] VERIFIED coverage {total}/{total}; subtitles={len(items)}; "
            f"low_confidence_frames={report['low_confidence_frames']}; audit={audit_path}")
    except BaseException as exc:
        report.update(status="failed", failed_frames=1, failed_at_frame=current_index, error=str(exc))
        log(f"[accurate] FAILED frame={current_index}: {exc}; no fallback, no finished SRT")
        raise
    finally:
        if container is not None:
            container.close()
        report["elapsed_seconds"] = round(time.monotonic() - start, 3)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def extract_vse(extractor):
    """Called by the setup-patched installed VSE extract_frame_by_det method."""
    from backend.config import BASE_DIR

    if extractor.video_cap is not None:
        extractor.video_cap.release()
    if extractor.sub_area is None:
        raise ValueError("Accurate mode requires an explicit subtitle area; no sampling fallback")
    area = extractor.sub_area
    band = (area.ymin, area.ymax, area.xmin, area.xmax)
    recognizer = ServerOCR(Path(BASE_DIR) / "models/V5", max(area.xmax-area.xmin, area.ymax-area.ymin),
                           log=extractor.append_output)
    return extract_video(extractor.video_path, extractor.subtitle_output_path, band, recognizer,
                         log=extractor.append_output,
                         progress=lambda n, total: extractor.update_progress(ocr=100*n/total, frame_extract=100*n/total))
