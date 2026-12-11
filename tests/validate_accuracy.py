"""Run REAL installed VSE + PaddleOCR, never a mocked recognizer.

Usage: .hardsub/venv/bin/python tests/validate_accuracy.py --workdir .hardsub
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hardsublib.srtkit import parse_srt
from synthetic import CAPTIONS, CFR_PTS, VFR_PTS, make_video


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", type=Path, required=True)
    args = parser.parse_args()
    workdir = args.workdir.resolve()
    root = Path(__file__).resolve().parents[1]
    dest = workdir / "validation"
    dest.mkdir(exist_ok=True)
    results = []
    for name, pts in (("cfr", CFR_PTS), ("vfr", VFR_PTS)):
        video = dest / f"{name}.mkv"
        truth = make_video(video, pts)
        (dest / f"{name}.expected.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
        cmd = [sys.executable, str(root / "scripts/hardsub.py"), "extract", str(video),
               "--workdir", str(workdir), "--area", "230 360 0 640", "--lang", "en",
               "--mode", "accurate", "--force", "--timeout", "600"]
        subprocess.run(cmd, check=True, timeout=660)
        actual = [(e.start_ms, e.end_ms, e.lines) for e in parse_srt(dest / f"{name}.srt")]
        report = json.loads((dest / f"{name}.accuracy.json").read_text())
        audit = [json.loads(line) for line in (dest / f"{name}.frames.jsonl").read_text().splitlines()]
        assert report["status"] == "complete", report
        assert report["models"]["device"] == "cpu", report
        assert report["processed_frames"] == report["total_video_frames"] == len(CAPTIONS)
        assert [x["frame"] for x in audit] == list(range(len(CAPTIONS)))
        assert [x["pts"] for x in audit] == pts
        assert [x["lines"] for x in audit] == CAPTIONS, audit
        assert actual == truth, {"expected": truth, "actual": actual}
        results.append({"fixture": name, "frames": len(audit), "subtitles": len(actual),
                        "missed_subtitles": 0, "timing_errors_ms": 0, "exact_text": True,
                        "model": report["models"], "seconds": report["elapsed_seconds"]})
        print(f"PASS {name}: exact text, {len(audit)}/{len(CAPTIONS)} frames, all boundaries exact", flush=True)
    (dest / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
