"""Verify exactly which images leave a deep English pack. No model calls."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hardsub
from hardsublib import accurate, agent_cli, agent_review, blind, evidence, review, selection, srtkit, visual
from synthetic import CAPTIONS, VFR_PTS, expected, make_video


class SelectiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.video = self.root / "Film.2026.mkv"
        self.srt = self.video.with_suffix(".srt")
        self.pack = self.root / "review"
        self.final = self.pack / "Film.2026.reviewed.srt"
        self.state = self.pack / ".ai-review/state.json"
        self.truth = expected(VFR_PTS)
        self.calls = []
        self.findings = []
        self.fail = None
        self.identity = {"provider": "fixture", "model": "oracle"}

    def build(self, *, change=lambda report: None, scores=None, yellow=False, lines=None):
        make_video(self.video, VFR_PTS, second_fill="#FFDC0F" if yellow else "white")
        frames = iter(enumerate(lines or CAPTIONS))

        def oracle(image):
            i, text = next(frames)
            boxes = [dict(text=t, score=(scores or {}).get(i, 0.99),
                          polygon=[[120,y],[500,y],[500,y+30],[120,y+30]])
                     for t,y in zip(text, (25,67))]
            return text, boxes

        def readings(workdir, video, timeline, report, signals, engines):
            for item in report["segments"] + report["checks"]:
                item["evidence"] = evidence.plan(item, signals)
                raw = item.get("lines", [])
                item["readings"] = {"original": dict(paddle=raw, vision=raw, tesseract=["SECRET"])}
                item["disagreements"] = []
            change(report)

        area = [230,360,0,640]
        accurate.extract_video(self.video, self.srt, area, oracle, log=lambda *_: None)
        blind._write(self.srt.with_suffix(".hardsub.json"),
                     dict(area=area, mode="accurate", language="en", width=640, height=360))
        with patch.object(visual, "search", return_value=[]), patch.object(evidence, "analyze", readings), \
                redirect_stdout(io.StringIO()):
            visual.refine(self.root, self.video, self.srt, ["FFFFFF"], deep=True)
            review.build(self.root, self.video, self.srt.with_suffix(".visual.srt"), self.pack)

    def check(self):
        pass

    def request(self, prompt, images=()):
        self.assertNotIn("SECRET", prompt)
        if not images:
            rows = json.loads(prompt.splitlines()[-1])["entries"]
            self.calls.append(("proof", [r["index"] for r in rows]))
            return dict(first=1, last=len(rows), findings=self.findings)
        phase = "blind" if prompt.startswith("Blind") else "compare"
        if phase == "blind":
            self.assertNotIn("readings", prompt)
            self.assertNotIn("diagnostic", prompt)
        ids = [label for label, _ in images if not label.endswith("_context")]
        self.assertEqual([label for label, _ in images], [x for k in ids for x in (k, k+"_context")])
        self.calls.append((phase, ids))
        if self.fail == phase:
            raise agent_cli.AgentError("quota")
        return dict(items=[dict(id=k, status="visible", note="Visible on original",
                    lines=self.truth[4 if k.startswith("C") else int(k[1:])-1][2]) for k in ids])

    def run_review(self, mode=None):
        with redirect_stdout(io.StringIO()):
            agent_review.run(self.pack, self, 8, hardsub._run_movie_step, review_mode=mode)

    def test_selective_default_never_sends_clean_images_or_tesseract_only_differences(self):
        self.build()
        with patch.object(hardsub, "_reviewer", return_value=self), redirect_stdout(io.StringIO()):
            result = hardsub.main(["ai-review", "--pack", str(self.pack), "--opencode"])
        self.assertEqual(result, 0)
        self.assertEqual(self.calls, [("proof", list(range(1,8)))])
        self.assertEqual(self.final.read_bytes(), self.srt.read_bytes())
        self.assertIn("OCR only: 7", (self.pack / "REVIEW.md").read_text())
        self.assertEqual(blind._load(self.pack / "transcription.json")["items"], [])
        self.assertTrue(all(row["blind"] is None for row in blind._load(self.pack/"comparison/comparison.json")))

    def test_uncertain_frame_and_primary_conflicts_select_only_affected_ids(self):
        def change(report):
            rows = report["segments"]
            rows[1]["readings"]["original"]["vision"] = ["Wait?"]
            rows[2]["readings"]["mask"] = dict(vision=["Wait? "], paddle=["Wait?"])
            rows[4]["readings"]["line_2"] = dict(vision=["And this one."], paddle=["And this one."])
            del rows[5]["readings"]["original"]["vision"]
        self.build(change=change, scores={2: 0.89, 15: 0.90})
        self.run_review()
        ids = ["E0001", "E0002", "E0003", "E0006"]
        self.assertEqual(self.calls, [("blind", ids), ("compare", ids), ("proof",list(range(1,8)))])
        self.assertEqual(blind._load(self.pack/"transcription.json")["ocr_only"], ["E0004","E0005","E0007"])
        self.assertEqual(self.final.read_bytes(), self.srt.read_bytes())

    def test_boundary_alerts_color_omissions_and_proposals(self):
        def change(report):
            report["segments"][1]["boundary_alert"] = {"issues":["draft boundary without visual change"]}
            report["proposals"][-1]["lines"] = ["Lastsubtitle."]
        self.build(change=change, yellow=True)
        self.run_review()
        ids = ["E0001", "E0002", "E0005", "E0007", "C0001"]
        self.assertEqual(self.calls[:2], [("blind", ids), ("compare", ids)])
        self.assertEqual(self.final.read_bytes(), self.srt.read_bytes())

    def test_spacing_punctuation_and_invalid_confidence_require_inspection(self):
        lines = list(CAPTIONS)
        lines[3] = ["Wait !"]
        lines[4] = lines[5] = ["Wait??"]
        self.build(lines=lines, scores={14: 1.01})
        self.run_review()
        self.assertEqual(self.calls[0], ("blind", ["E0002", "E0003", "E0007"]))
        self.assertEqual([(e.start_ms,e.end_ms,e.lines) for e in srtkit.parse_srt(self.final)], self.truth)
        self.assertFalse(selection._suspicious(["Wait...", "And this one."]))

    def test_no_audit_or_incomplete_audit_never_assumes_confidence(self):
        self.build()
        path = self.srt.with_suffix(".frames.jsonl")
        manifest = blind._load(self.pack/"blind-manifest.json")
        data = blind._load(self.srt.with_suffix(".visual.json"))
        data["verification"]["checked_frames"] -= 1
        with patch.object(review, "_visual_report", return_value=data):
            self.assertTrue(all(selection.plan(manifest, "selective").values()))
        path.write_text(path.read_text().splitlines()[0] + "\n")
        self.assertTrue(all(selection.plan(manifest, "selective").values()))
        path.unlink()
        self.run_review()
        self.assertEqual(len(self.calls[0][1]), 7)
        self.assertIn("missing or inconsistent", (self.pack/"REVIEW.md").read_text())

    def test_proofreading_can_escalate_previously_skipped_entries(self):
        self.build()
        self.findings = [{"index": 4, "reason": "Check the last letter."}]
        self.run_review()
        self.assertEqual(self.calls, [("proof", list(range(1,8))), ("blind",["E0004"]), ("compare",["E0004"])])
        self.assertIn("AI image readings: 1/7", (self.pack/"REVIEW.md").read_text())
        self.assertEqual(self.final.read_bytes(), self.srt.read_bytes())

    def test_conflicting_image_after_proofreading_blocks_and_resumes_with_visual_decision(self):
        lines = list(CAPTIONS)
        lines[7] = ["G0!"]
        self.build(lines=lines)
        self.findings = [{"index":4,"reason":"Zero or letter O?"}]
        with self.assertRaisesRegex(agent_cli.AgentError, "Unresolved"):
            self.run_review()
        self.assertFalse(self.final.exists())
        self.findings = []
        self.calls.clear()
        self.run_review()
        self.assertEqual(self.calls, [("compare",["E0004"]), ("proof",list(range(1,8)))])
        self.assertEqual(srtkit.parse_srt(self.final)[3].lines, ["GO!"])

    def test_resume_preserves_selection_and_rejects_mode_changes(self):
        self.build(scores={2: 0.7})
        self.fail = "compare"
        with self.assertRaisesRegex(agent_cli.AgentError, "quota"):
            self.run_review()
        with self.assertRaisesRegex(agent_cli.AgentError, "selective"):
            self.run_review("exhaustive")
        self.fail = None
        self.calls.clear()
        self.run_review()
        self.assertEqual(self.calls, [("compare", ["E0001"]), ("proof",list(range(1,8)))])
        self.assertEqual(blind._load(self.state)["mode"], "selective")

    def test_exhaustive_override_and_pre_selective_checkpoint(self):
        self.build()
        self.fail = "compare"
        with patch.object(hardsub, "_reviewer", return_value=self), redirect_stdout(io.StringIO()), \
                patch("sys.stderr", io.StringIO()) as errors:
            result = hardsub.main(["ai-review", "--pack", str(self.pack), "--claude",
                                   "--review-mode", "exhaustive", "--batch-size", "8"])
        self.assertEqual(result, 1)
        self.assertIn("quota", errors.getvalue())
        self.assertEqual(len(self.calls[0][1]), 7)
        state = blind._load(self.state)
        state["version"] = 1
        del state["plan"], state["mode"]
        blind._write(self.state, state)
        self.fail = None
        self.run_review()
        self.assertEqual(len(self.calls[-2][1]), 7)
        self.assertEqual(blind._load(self.state)["mode"], "exhaustive")

    def test_manual_reveal_cannot_mark_entries_as_ocr_only(self):
        self.build()
        path = self.pack/"transcription.json"
        doc = blind._load(path)
        doc["ocr_only"] = [row["id"] for row in doc["items"]]
        doc["items"] = []
        blind._write(path, doc)
        with self.assertRaisesRegex(ValueError, "OCR-only"):
            blind.reveal(self.pack)
