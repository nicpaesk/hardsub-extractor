import json
from fractions import Fraction
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hardsublib import accurate, engine, frames, review, srtkit, txtkit, extract
from hardsub import build_parser
from synthetic import CAPTIONS, CFR_PTS, VFR_PTS, make_video

QUIET = lambda *args: None


class AccuracyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.video = self.root / "test.mkv"
        self.output = self.root / "test.srt"

    def oracle(self, fail_at=None, blank=False):
        count = []

        def recognize(image):
            i = len(count)
            count.append(i)
            if i == fail_at:
                raise RuntimeError("OCR failed")
            return ([] if blank else CAPTIONS[i]), []
        return recognize, count

    def verify_fixture(self, pts):
        truth = make_video(self.video, pts)
        ocr, calls = self.oracle()
        report = accurate.extract_video(self.video, self.output, (230, 360, 0, 640), ocr, log=QUIET)
        self.assertEqual(calls, list(range(16)))
        self.assertEqual([(e.start_ms, e.end_ms, e.lines) for e in srtkit.parse_srt(self.output)], truth)
        self.assertEqual(report["processed_frames"], report["total_video_frames"])
        self.assertEqual(report["skipped_frames"], 0)
        self.assertEqual(report["fallbacks"], [])
        audit = [json.loads(l) for l in self.output.with_suffix(".frames.jsonl").read_text().splitlines()]
        self.assertEqual([x["pts"] for x in audit], pts)
        self.assertEqual([x["lines"] for x in audit], CAPTIONS)
        self.assertFalse(self.output.read_bytes().startswith(b"\xef\xbb\xbf"))
        return report

    def test_cfr_every_frame_including_blanks_and_brief_changes(self):
        self.verify_fixture(CFR_PTS)

    def test_vfr_timing_and_final_subtitle(self):
        report = self.verify_fixture(VFR_PTS)
        self.assertEqual(report["segments"][-1]["end_ms"], 980)
        self.assertEqual(report["segments"][3]["end_ms"] - report["segments"][3]["start_ms"], 40)

    def test_blank_video_does_not_invent_text(self):
        make_video(self.video)
        ocr, calls = self.oracle(blank=True)
        report = accurate.extract_video(self.video, self.output, (0, 230, 0, 640), ocr, log=QUIET)
        self.assertEqual(len(calls), 16)
        self.assertEqual(report["segments"], [])
        self.assertEqual(self.output.read_text(), "")

    def test_ocr_failure_aborts_preserves_existing_output_and_reports(self):
        make_video(self.video)
        self.output.write_text("previous output")
        ocr, calls = self.oracle(fail_at=5)
        with self.assertRaisesRegex(RuntimeError, "OCR failed"):
            accurate.extract_video(self.video, self.output, (230, 360, 0, 640), ocr, log=QUIET)
        self.assertEqual(self.output.read_text(), "previous output")
        report = json.loads(self.output.with_suffix(".accuracy.json").read_text())
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failed_at_frame"], 5)
        self.assertEqual(report["processed_frames"], 5)
        self.assertEqual(report["fallbacks"], [])

    def test_decode_pass_disagreement_is_fatal(self):
        make_video(self.video)
        original_open = accurate.open_video
        opens = []

        def open_modified(video):
            container, stream = original_open(video)
            opens.append(1)
            if len(opens) == 1:
                return container, stream
            proxy = Mock()
            proxy.decode.side_effect = lambda _: (f for i, f in enumerate(container.decode(stream)) if i != 5)
            proxy.close.side_effect = container.close
            return proxy, stream

        ocr, _ = self.oracle()
        with patch.object(accurate, "open_video", open_modified):
            with self.assertRaisesRegex(RuntimeError, "disagree"):
                accurate.extract_video(self.video, self.output, (230, 360, 0, 640), ocr, log=QUIET)
        self.assertFalse(self.output.exists())

    def test_missing_pts_and_corrupt_frames_fail(self):
        for frame in (Mock(is_corrupt=True), Mock(is_corrupt=False, pts=None, time_base=Fraction(1,1000))):
            with self.assertRaises(RuntimeError):
                accurate.frame_stamp(frame)

    def test_scan_rejects_nonmonotonic_and_missing_final_duration(self):
        for pts, duration in (([0, 40, 40], 40), ([0, 40, 80], 0)):
            container, stream = Mock(start_time=0), Mock(duration=None, start_time=0)
            container.decode.return_value = [Mock(is_corrupt=False, pts=p, time_base=Fraction(1,1000), duration=duration) for p in pts]
            with patch.object(accurate, "open_video", return_value=(container, stream)):
                with self.assertRaises(RuntimeError):
                    accurate.scan_video("test", QUIET)

    def test_fractional_frame_times_have_no_fps_drift(self):
        tick = Fraction(1001, 24000)
        self.assertEqual(accurate.milliseconds(tick), 42)
        self.assertEqual(accurate.milliseconds(172800*tick), 7207200)

    def test_vfr_b_frames_use_presentation_order_and_container_origin(self):
        import av
        offset_pts = [p + 2000 for p in VFR_PTS]
        make_video(self.video, offset_pts, codec="libx264")
        with av.open(str(self.video)) as container:
            frames_in_order = list(container.decode(video=0))
        self.assertIn(av.video.frame.PictureType.B, [f.pict_type for f in frames_in_order])
        ocr, calls = self.oracle()
        report = accurate.extract_video(self.video, self.output, (230,360,0,640), ocr, log=QUIET)
        self.assertEqual(len(calls), 16)
        self.assertEqual(report["timeline_origin"], "2")
        self.assertEqual([(e.start_ms,e.end_ms,e.lines) for e in srtkit.parse_srt(self.output)],
                         __import__("synthetic").expected(VFR_PTS))

    def test_visual_rows_keep_case_punctuation_and_line_breaks(self):
        result = {"rec_texts": ["second!", "First,"], "rec_scores": [0.2, 0.99],
                  "rec_polys": [[[0,40],[100,40],[100,60],[0,60]], [[0,0],[100,0],[100,20],[0,20]]]}
        lines, records = accurate.group_lines(result)
        self.assertEqual(lines, ["First,", "second!"])
        self.assertEqual(records[1]["score"], 0.2)  # low confidence retained

    def test_mismatched_ocr_arrays_fail_instead_of_truncating(self):
        with self.assertRaises(RuntimeError):
            accurate.group_lines({})
        with self.assertRaises(RuntimeError):
            accurate.group_lines({"rec_texts": ["lost"], "rec_scores": [], "rec_polys": []})

    def test_review_uses_displayed_vfr_frame(self):
        make_video(self.video, VFR_PTS)
        images = frames.grab_frames_pts(self.video, [0.212, 0.502, 0.972], self.root / "frames", 230, 360)
        evidence = json.loads((self.root / "frames.json").read_text())
        self.assertEqual([x["frame"] for x in evidence], [3, 7, 15])
        self.assertEqual(len(images), 3)
        self.assertTrue(all(Path(p).exists() for p in images))

    def test_review_multiline_table_and_english_prompt(self):
        truth = make_video(self.video, VFR_PTS)
        srtkit.write_srt(self.output, truth)
        pack = review.build(self.root, str(self.video), str(self.output), language="en",
                            prompts_dir=Path(__file__).resolve().parents[1] / "prompts", log=QUIET)
        self.assertEqual(pack["frames"], 7)
        prompt = Path(pack["prompt"]).read_text()
        self.assertIn("Never rewrite", prompt)
        self.assertNotIn("{{", prompt)
        import csv
        from synthetic import complete_transcription
        self.assertNotIn("tsv", pack)
        result = complete_transcription(pack["root"], [item[2] for item in truth])
        self.assertEqual(result["recheck"], 0)
        with Path(result["tsv"]).open(newline="") as handle:
            rows = list(csv.DictReader(handle, delimiter="\t"))
        self.assertEqual(rows[4]["english"], "Keep THIS line.\nAnd this one.")
        self.assertEqual(json.loads(rows[4]["lines_json"]), CAPTIONS[9])

    def test_review_rejects_exclusive_end_and_missing_images(self):
        with self.assertRaises(ValueError):
            review.build(self.root, "v", "s", at=1)
        make_video(self.video)
        srtkit.write_srt(self.output, [(40, 120, ["Hello"]), (120, 160, ["Wait"])] )
        with patch.object(frames, "grab_frames", return_value=["only-one.png"]):
            result = review.build(self.root, str(self.video), str(self.output), language="ch", log=QUIET)
        self.assertFalse(result["ok"])

    def test_english_split_and_lint_preserve_repeated_multiline_dialogue(self):
        items = [(0,40,["One", "TWO", "three!"]), (80,120,["One", "TWO", "three!"])]
        srtkit.write_srt(self.output, items)
        split = srtkit.split_bilingual(self.output, self.root, language="en")
        self.assertEqual(Path(split["en_srt"]).read_bytes(), self.output.read_bytes())
        self.assertEqual(split["zh_entries"], 0)
        self.assertTrue(Path(split["bilingual_txt"]).exists())
        self.assertEqual(srtkit.lint_srt_report(self.output, language="en")["problems"], [])
        text = txtkit.export_texts(self.output, self.root, language="en")
        self.assertEqual(text["en"], "One TWO three! One TWO three!")
        self.assertEqual(txtkit.lint_text("", "Hello!", language="en")["zh_stats"]["issues"], 0)

    def test_bilingual_split_remains_supported(self):
        self.assertEqual(srtkit.split_zh_en(["你好", "Hello!"]), ("你好", "Hello!"))
        srtkit.write_srt(self.output, [(0, 1000, ["你好", "Hello!"])])
        split = srtkit.split_bilingual(self.output, self.root)
        self.assertEqual(split["zh_entries"], 1)
        self.assertEqual(split["en_entries"], 1)

    def test_lint_detects_nonsequential_indices(self):
        self.output.write_text("5\n00:00:00,000 --> 00:00:01,000\nHello!\n", encoding="utf-8")
        self.assertTrue(srtkit.lint_srt_report(self.output)["problems"])

    def test_lint_does_not_silently_ignore_invalid_blocks(self):
        srtkit.write_srt(self.output, [(0, 100, ["Good."])])
        with self.output.open("a") as handle:
            handle.write("2\nbad timecode\nMissing.\n")
        self.assertTrue(srtkit.lint_srt_report(self.output)["problems"])

    def test_existing_srt_does_not_masquerade_as_exhaustive_run(self):
        self.output.write_text("old draft")
        result = extract.extract_one(self.root, str(self.video), mode="accurate", log=QUIET)
        self.assertFalse(result["ok"])
        self.assertIn("--force", result["error"])

    def test_native_manifest_has_server_models_and_correct_platform(self):
        files = [p for p, _ in engine.platform_manifest()]
        self.assertIn("backend/models/V5/PP-OCRv5_server_det_infer/inference.pdiparams", files)
        self.assertIn("backend/models/V5/PP-OCRv5_server_rec_infer/inference.pdiparams", files)
        if sys.platform == "darwin":
            self.assertIn("backend/subfinder/macos/VideoSubFinderCli", files)
            self.assertFalse(any("subfinder/windows" in p for p in files))

    def test_fractional_area_cli_and_mode_timeout_defaults(self):
        args = build_parser().parse_args(["extract", "movie.mkv", "--area-frac", "0.7 1 0 1", "--mode", "accurate"])
        self.assertIsNone(args.timeout)
        self.assertEqual(args.stall_timeout, 900)
        self.assertEqual(extract.area_from_frac(args.area_frac, 1920, 1080), (756,1080,0,1920))

    def test_staged_unicode_names_are_safe_and_distinct(self):
        source = self.root / "a space 字.mkv"
        source.write_bytes(b"video")
        staged = Path(extract.stage_video(self.root, str(source), QUIET))
        self.assertTrue(str(staged).isascii())
        self.assertNotIn(" ", str(staged))
        self.assertEqual(staged.read_bytes(), b"video")


class SetupPatchTests(unittest.TestCase):
    SOURCE = '''class SubtitleExtractor:
    def __init__(self):
        self.sub_detector = SubtitleDetect()
    def run(self):
        """Original run."""
        if self.hardware_accelerator.has_accelerator() and config.mode.value == 'accurate':
            self.extract_frame_by_det()
        else:
            self.extract_frame_by_vsf()
    def extract_frame_by_det(self):
        """Original detector."""
        self.original_detector_called = True
    def manage_process(pid):
        pass
'''

    def test_idempotent_patch_and_cpu_dispatch_preserve_fast_auto(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            main = root / "video-subtitle-extractor/backend/main.py"
            main.parent.mkdir(parents=True)
            main.write_text(self.SOURCE)
            self.assertTrue(engine.patch_main(root, QUIET))
            engine.patch_accurate(root, QUIET)
            first = main.read_bytes()
            engine.patch_accurate(root, QUIET)
            self.assertEqual(first, main.read_bytes())
            for mode in ("accurate", "fast", "auto"):
                scope = {"config": Mock(mode=Mock(value=mode)), "SubtitleDetect": Mock()}
                exec(compile(first, str(main), "exec"), scope)
                obj = scope["SubtitleExtractor"]()
                obj.hardware_accelerator = Mock(has_accelerator=lambda: False)
                obj.update_progress, obj.extract_frame_by_vsf = Mock(), Mock()
                with patch.object(accurate, "extract_vse") as run:
                    obj.run()
                self.assertEqual(run.call_count, int(mode == "accurate"))
                self.assertEqual(obj.extract_frame_by_vsf.call_count, int(mode != "accurate"))

    def test_upstream_layout_drift_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            main = root / "video-subtitle-extractor/backend/main.py"
            main.parent.mkdir(parents=True)
            main.write_text("# unknown upstream\n")
            with self.assertRaisesRegex(RuntimeError, "Unsupported VSE"):
                engine.patch_accurate(root, QUIET)
            self.assertEqual(main.read_text(), "# unknown upstream\n")

    def test_git_fallback_accepts_pinned_commit_instead_of_branch(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def run(command, **kwargs):
                if "checkout" in command:
                    main = root / "video-subtitle-extractor/backend/main.py"
                    main.parent.mkdir(parents=True)
                    main.write_text(self.SOURCE)
                return subprocess.CompletedProcess(command, 0, stdout=b"")

            with patch.object(engine.subprocess, "run", side_effect=run) as command:
                self.assertTrue(engine.git_clone(root, log=QUIET))
            calls = [c.args[0] for c in command.call_args_list]
            self.assertTrue(any("fetch" in c and c[-1] == engine.DEFAULT_REF for c in calls))
            self.assertFalse(any("--branch" in c for c in calls))

    def test_relative_workdir_resolves_before_subprocess_changes_directory(self):
        from hardsublib.paths import check_workdir
        self.assertTrue(check_workdir(".hardsub").is_absolute())

    def test_accurate_config_does_not_change_fast_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = json.loads(engine.write_config(root, "en", "accurate").read_text())["Main"]
            f = json.loads(engine.write_config(root, "ch", "fast").read_text())["Main"]
            self.assertEqual(a["DropScore"], 0)
            self.assertFalse(a["WordSegmentation"])
            self.assertEqual(f["DropScore"], 75)
            self.assertTrue(f["WordSegmentation"])


class WatchdogTests(unittest.TestCase):
    def run_stub(self, source, timeout, stall_timeout):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            main = root / "video-subtitle-extractor/backend/main.py"
            main.parent.mkdir(parents=True)
            main.write_text(source)
            python = root / "venv/bin/python"
            python.parent.mkdir(parents=True)
            python.symlink_to(sys.executable)
            return extract.run_engine(root, "video.mkv", (0,10,0,10), timeout=timeout,
                                      stall_timeout=stall_timeout, log_path=root / "engine.log", log=QUIET)

    def test_explicit_total_timeout_kills_hung_process(self):
        rc, _ = self.run_stub("import time; time.sleep(30)", timeout=1, stall_timeout=0)
        self.assertEqual(rc, -1)

    def test_no_progress_watchdog_works_with_unlimited_total(self):
        rc, _ = self.run_stub("import time; time.sleep(30)", timeout=0, stall_timeout=1)
        self.assertEqual(rc, -1)

    def test_genuine_process_failure_is_not_a_timeout(self):
        rc, _ = self.run_stub("raise SystemExit(7)", timeout=0, stall_timeout=10)
        self.assertEqual(rc, 7)


if __name__ == "__main__":
    unittest.main()
