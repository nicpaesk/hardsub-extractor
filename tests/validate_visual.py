"""Reproduce the local macOS VSF, Accurate and cleaned OCR comparison."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hardsublib.srtkit import parse_srt
from synthetic import CFR_PTS, VFR_PTS, make_station, make_video


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", type=Path, required=True)
    workdir = parser.parse_args().workdir.resolve()
    dest = workdir / "validation/visual"
    dest.mkdir(parents=True, exist_ok=True)

    def cli(*args):
        subprocess.run([sys.executable, ROOT / "scripts/hardsub.py", *args,
                        "--workdir", workdir], check=True, timeout=660)

    for name, pts in (("station", None), ("cfr", CFR_PTS), ("vfr", VFR_PTS), ("two-colors", VFR_PTS)):
        video = dest / f"{name}.mkv"
        srt = video.with_suffix(".srt")
        truth = make_station(video) if pts is None else make_video(
            video, pts, second_fill="#FFDC0F" if name == "two-colors" else "white")
        area = "234 360 0 640" if pts is None else "230 360 0 640"
        cli("extract", video, "--area", area, "--mode", "accurate", "--lang", "en",
            "--force", "--timeout", "600")
        original = srt.read_bytes()
        cli("refine", "--video", video, "--srt", srt, "--fill", "EBEBEB",
            "--clean-ocr", "--force")
        assert original == srt.read_bytes()
        draft = srt.with_suffix(".visual.srt")
        info = json.loads(draft.with_suffix(".json").read_text())
        count = len(pts) if pts else 90
        assert info["verified_frames"] == count
        assert info["clean_models"]["device"] == "cpu"
        actual = [(e.start_ms, e.end_ms, e.lines) for e in parse_srt(draft)]
        assert original == draft.read_bytes()
        proposed = [(p["start_ms"], p["end_ms"], p["lines"]) for p in info["proposals"]]
        if name != "station":
            assert actual == truth, (actual, truth)
        if name == "two-colors":
            assert proposed[4] == (550, 670, ["Keep THIS line."])
            assert info["checks"][0]["excluded"] == ["And this one."]
        else:
            assert proposed == truth, (proposed, truth)
        if name == "station":
            assert info["intervals"] and info["checks"]
            assert all("clean_ocr" in s for s in info["segments"])
            assert any(s["clean_ocr"]["lines"] == truth[0][2] for s in info["segments"])
            assert sum(v["frames"] for v in info["proposals"][0]["votes"]) == 44
        review = Path(tempfile.mkdtemp(prefix=f"{name}-review-", dir=dest))
        cli("review", "--video", video, "--srt", draft, "--out", review, "--sheet-width", "720")
        frames = json.loads((review / "frames.json").read_text())
        assert len(frames) == len(actual) + len(info["checks"])
        assert [x["frame"] for x in frames[len(actual):]] == [x["frame"] for x in info["checks"]]
        print(f"PASS {name} {count} frames, {len(parse_srt(srt))} raw, {len(actual)} preserved, "
              f"{len(info['checks'])} checks, proposals verified", flush=True)


if __name__ == "__main__":
    main()
