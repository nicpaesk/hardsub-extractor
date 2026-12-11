"""Known-answer pixel checks and concurrent OCR guardrails, without model downloads."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hardsub import build_parser
from hardsublib import accurate, evidence, readers, review, signals, visual
from synthetic import CAPTIONS, VFR_PTS, make_video, complete_transcription


class EngineTests(unittest.TestCase):
    def test_submit_all_before_waiting(self):
        barrier = Barrier(3, timeout=5)

        def reader(image):
            barrier.wait()
            return ["GO!"]

        with ThreadPoolExecutor(max_workers=3) as pool:
            result = readers.parallel_read(pool, dict.fromkeys(readers.ENGINES, reader), None)
        self.assertEqual(result, dict.fromkeys(readers.ENGINES, ["GO!"]))

    def test_failure_is_not_blank(self):
        with ThreadPoolExecutor(max_workers=1) as pool, self.assertRaisesRegex(RuntimeError, "vision"):
            readers.parallel_read(pool, {"vision": lambda im: 1/0}, None)

    def test_variants_keep_punctuation_and_line_crops_separate(self):
        image = np.zeros((90, 180, 3), np.uint8)
        image[20:35, 40:70] = 255
        image[50:65, 50:90] = 255
        original = image.copy()
        variants = dict(evidence.variants(image, image.copy(), [(20,35),(50,65)], ["FFFFFF"], None, 32))
        self.assertEqual(set(variants), {"original", "temporal_median", "inverted_gray", "mask",
                                       "mask_16", "mask_64", "contrast", "with_outline",
                                       "scale_2x", "scale_3x", "line_1", "line_2"})
        self.assertEqual(variants["scale_3x"].shape[1], 540)
        np.testing.assert_array_equal(image, original)

    def test_equal_brightness_color_change_has_independent_support(self):
        import cv2
        background = np.full((100, 280, 3), (0, 0, 255), np.uint8)
        text = background.copy()
        cv2.putText(text, "Test", (50, 64), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 130, 0), 2)
        self.assertTrue(np.all(cv2.cvtColor(text, cv2.COLOR_BGR2GRAY) == 76))
        monitor = signals.Monitor()
        for image in (background, text, text, background):
            monitor.observe(image, np.zeros((100,280), np.uint8))
        checks = []
        monitor.verify([], checks, [0,40,80,120,160])
        self.assertEqual(len(checks), 1)
        self.assertEqual((checks[0]["start_ms"], checks[0]["end_ms"]), (40,120))
        self.assertEqual(checks[0]["channel_lines"],
                         dict(palette=0, unrestricted=1, grayscale=0, edges=0, temporal=1))

    def test_temporal_median_and_one_frame(self):
        a = np.zeros((89,30,3), np.uint8)
        self.assertIsNone(evidence.median_image([a]))
        self.assertIsNone(evidence.median_image([a,a]))
        np.testing.assert_array_equal(evidence.median_image([a+9,a+255,a+1]), a+9)

    def test_composite_never_crosses_visual_cut(self):
        seq = [signals.Signal([(9,25)], i in (0,3), i) for i in range(6)]
        plan = evidence.plan(dict(start_frame=0, end_frame_exclusive=6), seq)
        self.assertEqual(plan["median_frames"], [3,4,5])
        self.assertEqual(plan["clearest"], 5)
        self.assertIsNone(plan["before"])
        self.assertIsNone(plan["after"])
        plan = evidence.plan(dict(start_frame=1, end_frame_exclusive=2), seq)
        self.assertEqual(plan["median_frames"], [1])
        self.assertEqual((plan["before"], plan["first"], plan["last"], plan["after"]), (0,1,1,2))

    def test_auto_and_explicit_style_selection(self):
        args = build_parser().parse_args(["refine", "--video", "v", "--srt", "s", "--deep"])
        self.assertTrue(args.deep)
        self.assertIsNone(args.fill)
        box = dict(height=24, alignment="center", observations=9, y=[210,235])
        palette = [dict(box, fill="FFFFFF"), dict(box, fill="F5F5F5"),
                   dict(box, fill="FFFF00"), dict(box, fill="FF0000", y=[15,39])]
        self.assertEqual(signals.matching_fills("FFFFFF", palette), ["FFFFFF", "FFFF00"])


class MovieTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.video = self.root / "fixture.mkv"
        self.srt = self.video.with_suffix(".srt")
        make_video(self.video, VFR_PTS)
        self.area = [230,360,0,640]
        self.monitor = signals.Monitor()
        self.times = VFR_PTS + [980]
        frames = iter(CAPTIONS)

        def oracle(im):
            texts = next(frames)
            self.monitor.observe(im, visual.pixel_mask(im, ["FFFFFF"], None, 32))
            boxes = [dict(text=text, score=1, polygon=[[120,y],[500,y],[500,y+36],[120,y+36]])
                     for text, y in zip(texts,(25,67))]
            return texts, boxes

        report = accurate.extract_video(self.video, self.srt, self.area, oracle, log=lambda *_: None)
        self.cues = report["segments"]
        self.srt.with_suffix(".hardsub.json").write_text(json.dumps(
            dict(area=self.area, mode="accurate", language="en", width=640, height=360)))

    def verify(self, cues):
        checks = []
        report = self.monitor.verify(cues, checks, self.times)
        self.assertEqual(report["checked_frames"], 16)
        return report, checks

    def test_incomplete_channel_coverage_fails(self):
        self.monitor.tracks["edges"].count -= 1
        with self.assertRaises(RuntimeError):
            self.verify(self.cues)

    def test_correct_draft_has_no_spurious_checks(self):
        report, checks = self.verify(self.cues)
        self.assertEqual(checks, [])
        self.assertEqual(report["transitions"], [1,3,4,6,7,8,9,11,12,13,14])

    def test_missing_second_line_and_no_vsf(self):
        self.cues[4]["lines"] = self.cues[4]["lines"][:1]
        _, checks = self.verify(self.cues)
        self.assertEqual([(c["start_ms"], c["end_ms"]) for c in checks], [(550,670)])
        self.assertEqual(checks[0]["observed_lines"], 2)

    def test_missing_single_frame_and_late_end(self):
        _, missing = self.verify(self.cues[:3]+self.cues[4:])
        self.assertIn(470, [c["start_ms"] for c in missing if c["visual_gap"]])
        self.cues[3].update(end_frame_exclusive=9, end_ms=550)
        _, late = self.verify(self.cues)
        self.assertIn(510, [c["start_ms"] for c in late])

    def test_hidden_punctuation_change_with_same_line_count(self):
        self.cues[1].update(end_frame_exclusive=6, end_ms=350)
        _, checks = self.verify(self.cues[:2]+self.cues[3:])
        self.assertEqual(checks[0]["start_ms"], 220)
        self.assertIn("visual change inside interval", checks[0]["issues"])

    def test_optional_reader_alone_never_escalates(self):
        def fake(image):
            return {"paddle": ["GO!"], "vision": ["GO!"], "tesseract": ["G0I"]}

        with patch.object(visual, "search", return_value=[]), patch.object(
                readers, "readers", return_value=(fake, {})) as init:
            result = visual.refine(self.root, self.video, self.srt, [], deep=True)
        self.assertEqual(init.call_args.args[1], ("paddle", "vision"))
        self.assertEqual(result["segments"][3]["disagreements"], [])
        out = self.root / "pack"
        review.build(self.root, str(self.video), str(self.srt.with_suffix(".visual.srt")), str(out))
        complete_transcription(out, [c["lines"] for c in self.cues])
        data = json.loads((out/"comparison/comparison.json").read_text())
        self.assertEqual(data[3]["recheck"], [])
        self.assertNotIn("G0I", (out/"comparison/visual.json").read_text())

    def test_two_colors_preserved_even_if_palette_omits_second_line(self):
        make_video(self.video, VFR_PTS, second_fill="#FFDC0F")
        frames = iter(CAPTIONS)

        def oracle(image):
            lines = next(frames)
            boxes = [dict(text=t, score=1, polygon=[[120,y],[500,y],[500,y+30],[120,y+30]])
                     for t,y in zip(lines, (25,67))]
            return lines, boxes

        accurate.extract_video(self.video, self.srt, self.area, oracle, log=lambda *_: None)
        raw = self.srt.read_bytes()
        with patch.object(visual, "search", return_value=[]), patch.object(
                readers, "readers", return_value=(lambda _: {"paddle": []}, {})):
            result = visual.refine(self.root, self.video, self.srt, [], deep=True)
        self.assertEqual(result["fills"], ["FFFFFF"])
        self.assertEqual(raw, self.srt.with_suffix(".visual.srt").read_bytes())
        self.assertEqual(result["segments"][4]["lines"], CAPTIONS[9])
        self.assertEqual(result["proposals"][4]["lines"], CAPTIONS[9][:1])
        self.assertEqual(result["checks"][0]["excluded"], CAPTIONS[9][1:])
        self.assertEqual(result["checks"][0]["channel_lines"],
                         dict(palette=1, unrestricted=2, grayscale=2, edges=2, temporal=2))
        self.assertIn("line_2", result["segments"][4]["readings"])
        # Simulate both OCR and palette missing line two.
        self.monitor = signals.Monitor()
        timeline = accurate.scan_video(self.video)
        list(visual.verified_frames(self.video, self.srt.with_suffix(".frames.jsonl"), self.area,
                                    timeline, ["FFFFFF"], None, 32, self.monitor))
        self.cues[4]["lines"] = self.cues[4]["lines"][:1]
        verification, checks = self.verify(self.cues)
        self.assertEqual([(c["start_ms"], c["end_ms"]) for c in checks], [(550,670)])
        self.assertIn("extra visible line", checks[0]["issues"])
        for channel in verification["channels"].values():
            self.assertEqual(channel["checked_frames"], 16)

    def test_missing_one_frame_with_empty_mask_and_without_vsf(self):
        self.monitor = signals.Monitor()
        timeline = accurate.scan_video(self.video)
        list(visual.verified_frames(self.video, self.srt.with_suffix(".frames.jsonl"), self.area,
                                    timeline, ["00FF00"], None, 0, self.monitor))
        _, checks = self.verify([])
        check = next(c for c in checks if c["start_ms"] == 470)
        self.assertEqual(check["end_ms"], 510)
        self.assertEqual(check["channel_lines"]["palette"], 0)
        self.assertEqual(check["channel_lines"]["unrestricted"], 1)

    def test_complete_run_and_no_majority_override(self):
        def fake(image):
            return {"paddle": ["GO!"], "vision": ["GOI"], "tesseract": ["GOI"]}

        raw = self.srt.read_bytes()
        with patch.object(visual, "search", return_value=[]), patch.object(
                readers, "readers", return_value=(fake, {"local": True})):
            result = visual.refine(self.root, self.video, self.srt, [], deep=True)
        self.assertEqual(result["verification"]["checked_frames"], 16)
        self.assertEqual(result["fills"], ["FFFFFF"])
        self.assertEqual(result["checks"], [])
        self.assertEqual(result["segments"][3]["lines"], ["GO!"])
        self.assertIn("original/vision", result["segments"][3]["disagreements"])
        self.assertEqual(result["segments"][3]["readings"]["original"], fake(None))
        draft = self.srt.with_suffix(".visual.srt")
        self.assertEqual(raw, self.srt.read_bytes())
        self.assertEqual(raw, draft.read_bytes())
        out = self.root / "pack"
        response = review.build(self.root, str(self.video), str(draft), str(out),
                                prompts_dir=ROOT / "prompts", log=lambda *_: None)
        self.assertTrue(response["ok"])
        self.assertEqual(len(list((out/"evidence").glob("*.png"))), 7)
        self.assertFalse((out/"visual.json").exists())
        self.assertNotIn("original/tesseract", result["segments"][3]["disagreements"])
        complete_transcription(out, [c["lines"] for c in self.cues])
        data = json.loads((out/"comparison/visual.json").read_text())
        self.assertNotIn("tesseract", data["segments"][3]["readings"]["original"])
        extra = json.loads((out/"comparison/third-opinion.json").read_text())
        self.assertEqual(extra["E0004"]["original"], ["GOI"])
        self.assertTrue(Path(data["segments"][0]["evidence_sheet"]).is_file())
        self.assertEqual(data["segments"][3]["evidence"]["clearest"], 7)
        self.assertIsNone(data["segments"][-1]["evidence"]["after"])


if __name__ == "__main__":
    unittest.main()
