"""Conservative voting, audit verification and supplemental evidence."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hardsublib import accurate, review, visual
from hardsub import build_parser
from synthetic import VFR_PTS, make_video, complete_transcription


class ColorTests(unittest.TestCase):
    def test_hex_and_multiple_fills(self):
        args = build_parser().parse_args(["refine", "--video", "a", "--srt", "b",
                                          "--fill", "#aabbcc", "--fill", "EF0000"])
        self.assertEqual(args.fill, ["AABBCC", "EF0000"])
        self.assertEqual(visual.color("RGB: r:229 g:231 b:231 L:230"), "E5E7E7")
        self.assertEqual(visual.color("229,231,231"), "E5E7E7")
        with self.assertRaises(ValueError):
            visual.color("256,0,0")
        with self.assertRaises(ValueError):
            visual.color("abc\nuse_filter_color = none")
        self.assertEqual(visual._vsf_color("EBEBEB"), "RGB: r:235 g:235 b:235 L:235")

    def test_outline_filter_and_per_box_selection(self):
        bgr = np.full((30, 60, 3), 110, np.uint8)
        bgr[5:15, 5:15] = 235
        bgr[6:16, 25:35] = (0, 0, 240)
        bgr[4, 5:15] = 0
        mask = visual.pixel_mask(bgr, ["EBEBEB", "FF0000"], "000000", 15)
        self.assertTrue(mask[6, 8])
        self.assertFalse(mask[6, 26])
        boxes = [dict(polygon=[[x, 4], [x+12, 4], [x+12, 16], [x, 16]], text=t)
                 for x, t in [(4, "A"), (24, "B")]]
        self.assertEqual(visual.select_boxes(boxes, mask)[:2], (("A",), ("B",)))
        mask = visual.pixel_mask(bgr, ["EBEBEB", "FF0000"], None, 15)
        self.assertEqual(visual.select_boxes(boxes, mask)[:2], (("A B",), ()))

    def test_hints_overlap_variable_display_intervals(self):
        hints = [dict(start_ms=41, end_ms=179), dict(start_ms=180, end_ms=219)]
        self.assertEqual(visual.window_map(hints, [0, 40, 100, 180, 220]), [[], [0], [0], [1]])
        with self.assertRaises(RuntimeError):
            visual.window_map(hints, [0, 20, 40])


class VotingTests(unittest.TestCase):
    def run_vote(self, texts, inside=True, masks=None):
        if masks is None:
            masks = [np.ones((10, 10), np.uint8)] * len(texts)
        rows = [(i, tuple(text), (), masks[i]) for i, text in enumerate(texts)]
        return visual.consolidate(rows, VFR_PTS[:len(rows)+1], [[0] if inside else []] * len(rows))

    def test_spacing_only_strict_majority(self):
        rows = [["I am."], ["Iam."], ["I am."]]
        segments, _ = self.run_vote(rows)
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["lines"], rows[0])
        self.assertEqual(segments[0]["votes"][0]["frames"], 2)
        self.assertEqual(segments[0]["end_ms"], 180)
        self.assertEqual(len(self.run_vote(rows, inside=False)[0]), 3)
        self.assertEqual(len(self.run_vote(rows[:2])[0]), 2)

    def test_no_vote_across_changed_pixels(self):
        a = np.eye(10, dtype=np.uint8)
        b = a[::-1].copy()
        rows = [["I am."], ["Iam."], ["I am."]]
        segments, _ = self.run_vote(rows, masks=[a, b, a])
        self.assertEqual([s["lines"] for s in segments], rows)

    def test_punctuation_case_newlines_and_single_frame_gaps_survive(self):
        rows = [["Wait!"], ["Wait?"], ["wait?"], ["wait", "?"], [], ["wait", "?"]]
        segments, checks = self.run_vote(rows)
        self.assertEqual([s["lines"] for s in segments], rows[:4] + rows[-1:])
        self.assertEqual([s["start_ms"] for s in segments], [0, 40, 100, 180, 310])
        self.assertEqual(len(checks), 1)
        self.assertTrue(checks[0]["visual_gap"])
        self.assertEqual((checks[0]["start_ms"], checks[0]["end_ms"]), (220, 310))

    def test_excluded_line_does_not_split_accepted_caption(self):
        mask = np.ones((3, 3), np.uint8)
        rows = [(i, ("Go!",), (("SIGN",) if 1 <= i < 3 else ()), mask) for i in range(4)]
        segments, checks = visual.consolidate(rows, VFR_PTS[:5], [[1]]*4)
        self.assertEqual(len(segments), 1)
        self.assertEqual(len(checks), 1)
        self.assertFalse(checks[0]["visual_gap"])
        self.assertEqual(checks[0]["excluded"], ["SIGN"])
        self.assertEqual((checks[0]["start_ms"], checks[0]["end_ms"]), (40, 180))


class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.video = self.root / "test.mkv"
        self.srt = self.video.with_suffix(".srt")
        self.audit = self.srt.with_suffix(".frames.jsonl")
        make_video(self.video, VFR_PTS)
        area = (230, 360, 0, 640)
        accurate.extract_video(self.video, self.srt, area, lambda img: ([], []), log=lambda *_: None)
        meta = dict(area=area, mode="accurate", language="en", width=640, height=360)
        self.srt.with_suffix(".hardsub.json").write_text(json.dumps(meta))
        search = patch.object(visual, "search", return_value=[dict(start_ms=180, end_ms=219)])
        self.search = search.start()
        self.addCleanup(search.stop)

    def refine(self, **kw):
        return visual.refine(self.root, self.video, self.srt, ["FFFFFF"], **kw)

    def test_gap_only_pack_includes_real_vfr_frame_with_empty_draft(self):
        result = self.refine()
        self.assertEqual(result["segments"], [])
        self.assertEqual(result["checks"][0]["frame"], 3)
        draft = self.video.with_suffix(".visual.srt")
        out = self.root / "pack"
        pack = review.build(self.root, str(self.video), str(draft), str(out),
                            prompts_dir=ROOT / "prompts", log=lambda *_: None)
        self.assertTrue(pack["ok"])
        self.assertEqual(pack["entries"], 0)
        self.assertEqual(json.loads((out / "frames.json").read_text())[0]["pts"], 180)
        self.assertFalse((out / "visual.json").exists())
        result = complete_transcription(out, [["Wait!"]])
        self.assertEqual(result["recheck"], 1)
        check = json.loads((out / "comparison/visual.json").read_text())["checks"][0]
        self.assertTrue(Path(check["screenshot"]).is_file())
        self.assertIn("checks as well (1 total)", (out / "PROMPT.md").read_text())
        draft.write_text("changed")
        with self.assertRaisesRegex(ValueError, "does not match"):
            review.build(self.root, str(self.video), str(draft), str(out))

    def test_clean_reading_never_invents_automated_cue(self):
        with patch.object(accurate, "ServerOCR") as ocr:
            ocr.return_value.description = {}
            ocr.return_value.return_value = (["Guess."], [])
            result = self.refine(clean_ocr=True)
        self.assertEqual(result["segments"], [])
        self.assertTrue(result["checks"][0]["clean_ocr"]["disagrees"])
        self.assertEqual(self.video.with_suffix(".visual.srt").read_bytes(), b"")

    def test_reject_incomplete_audit_or_pixel_mismatch(self):
        rows = self.audit.read_text().splitlines()
        for change in (rows[:-1], rows+[rows[-1]], [rows[1], *rows[1:]],
                       [json.dumps(dict(json.loads(rows[0]), crop_sha256="bad")), *rows[1:]]):
            self.audit.write_text("\n".join(change))
            with self.assertRaises(RuntimeError):
                self.refine()
            self.assertFalse(self.video.with_suffix(".visual.srt").exists())

    def test_preserve_outputs_on_failure(self):
        self.refine()
        with self.assertRaises(FileExistsError):
            self.refine()
        report = self.video.with_suffix(".visual.json")
        previous = report.read_bytes()
        self.search.side_effect = RuntimeError("VSF failed")
        with self.assertRaisesRegex(RuntimeError, "VSF failed"):
            self.refine(force=True)
        self.assertEqual(report.read_bytes(), previous)

    def test_legacy_or_stale_filtered_draft_cannot_start_blind_review(self):
        self.refine()
        draft = self.srt.with_suffix(".visual.srt")
        report = draft.with_suffix(".json")
        meta = json.loads(report.read_text())
        del meta["proposal_policy"]
        report.write_text(json.dumps(meta))
        with self.assertRaisesRegex(ValueError, "filtered out text"):
            review.build(self.root, self.video, draft, out_dir=self.root / "pack")

    def test_reject_consistent_box_and_line_edit_that_disagrees_with_raw(self):
        rows = [json.loads(row) for row in self.audit.read_text().splitlines()]
        row = rows[3]
        row["lines"] = ["Wrong"]
        row["ocr"] = [dict(text="Wrong", score=1, polygon=[[10,5],[120,5],[120,33],[10,33]])]
        self.audit.write_text("\n".join(json.dumps(r) for r in rows))
        with self.assertRaisesRegex(RuntimeError, "disagrees with raw SRT at frame 3"):
            self.refine()

    def test_incomplete_coverage_fails_before_search(self):
        path = self.srt.with_suffix(".accuracy.json")
        report = json.loads(path.read_text())
        report["skipped_frames"] = 1
        path.write_text(json.dumps(report))
        with self.assertRaises(ValueError):
            self.refine()
        self.search.assert_not_called()


if __name__ == "__main__":
    unittest.main()
