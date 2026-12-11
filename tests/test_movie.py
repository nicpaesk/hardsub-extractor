"""Regression tests for the English movie launcher and missing inputs."""
from contextlib import chdir, redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hardsub
from synthetic import make_video


class MovieTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.movie = self.root / "Test [123] — English.mkv"
        self.output = StringIO()
        ready = patch.object(hardsub, "_require_ready", return_value=True)
        ready.start()
        self.addCleanup(ready.stop)

    def cli(self, *args):
        with chdir(self.root), redirect_stdout(self.output), redirect_stderr(self.output):
            # The launcher is Mac-only. Exercise the CLI flow on other test hosts
            # without invoking a real dialog or installing Apple Vision.
            with patch.object(hardsub.sys, "platform", "darwin"):
                return hardsub.main([str(arg) for arg in args])

    def test_missing_movie_is_a_short_error_even_for_fractional_area(self):
        args = ["extract", self.movie, "--area-frac", "0 1 0 1", "--lang", "en",
                "--mode", "accurate", "--workdir", self.root]
        with patch.object(hardsub.extract_mod, "extract_one") as worker:
            self.assertNotEqual(self.cli(*args), 0)
            worker.assert_not_called()
        self.assertIn("Video file not found", self.output.getvalue())
        self.assertNotIn("Traceback", self.output.getvalue())

    def test_missing_movie_stops_before_workers(self):
        with patch.object(hardsub, "_run_movie_step") as worker:
            self.assertNotEqual(self.cli("movie", self.movie, "--workdir", self.root), 0)
            worker.assert_not_called()

    def test_missing_raw_srt_does_not_start_refinement(self):
        make_video(self.movie)
        with patch.object(hardsub.extract_mod, "run_watched") as worker:
            self.assertNotEqual(self.cli("refine", "--deep", "--video", self.movie, "--srt",
                                         self.root / "missing.srt", "--workdir", self.root), 0)
            worker.assert_not_called()
        self.assertIn("Missing extraction input", self.output.getvalue())

    def test_chooser_cancel_does_nothing(self):
        with patch.object(hardsub, "_choose_movie", return_value=None), \
                patch.object(hardsub, "_run_movie_step") as worker:
            self.assertEqual(self.cli("movie", "--workdir", self.root), 0)
            worker.assert_not_called()

    def test_picker_preserves_spaces_brackets_and_unicode(self):
        result = subprocess.CompletedProcess([], 0, stdout=str(self.movie)+"\n", stderr="")
        with patch.object(hardsub.subprocess, "run", return_value=result):
            self.assertEqual(hardsub._choose_movie(), str(self.movie))

    def test_no_followup_after_failed_step(self):
        make_video(self.movie)
        for codes in ([1], [0, 3], [0, 0, 4]):
            with patch.object(hardsub, "_run_movie_step", side_effect=codes) as worker:
                self.assertEqual(self.cli("movie", self.movie, "--workdir", self.root), codes[-1])
                self.assertEqual(worker.call_count, len(codes))

    def test_successful_picker_uses_three_requested_readers(self):
        make_video(self.movie)
        with patch.object(hardsub, "_choose_movie", return_value=str(self.movie)), \
                patch.object(hardsub, "_run_movie_step", return_value=0) as worker:
            self.assertEqual(self.cli("movie", "--tesseract", "--workdir", self.root), 0)
        calls = [call.args for call in worker.call_args_list]
        self.assertEqual([args[0] for args in calls], ["extract", "refine", "review"])
        self.assertIn(str(self.movie), calls[0])
        self.assertIn("accurate", calls[0])
        self.assertIn("0 1 0 1", calls[0])
        self.assertIn("paddle,vision,tesseract", calls[1])
        self.assertTrue(any(str(a).endswith("Test [123] — English.visual.srt") for a in calls[2]))

    def test_text_track_stops_before_ocr(self):
        make_video(self.movie)
        info = hardsub.video.probe(str(self.movie))
        info.streams.append(hardsub.video.StreamInfo("Subtitle", "subrip", ""))
        with patch.object(hardsub.video, "probe", return_value=info), \
                patch.object(hardsub, "_run_movie_step") as worker:
            self.assertNotEqual(self.cli("movie", self.movie, "--workdir", self.root), 0)
            worker.assert_not_called()
