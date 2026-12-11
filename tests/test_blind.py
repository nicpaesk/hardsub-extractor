"""English first readings stay separate from OCR and cannot be reused accidentally."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hardsublib import blind, frames, readers, review, srtkit
from synthetic import VFR_PTS, make_video


class BlindTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.video = self.root / "sample with spaces.mkv"
        self.srt = self.video.with_suffix(".srt")
        self.pack = self.root / "first reading"
        self.path = self.pack / "transcription.json"
        make_video(self.video, VFR_PTS)
        srtkit.write_srt(self.srt, [(40,180,["DO NOT LEAK"]), (180,220,["Wait?"])])
        with patch.object(frames, "contact_sheets", wraps=frames.contact_sheets) as render:
            self.build()
            self.labels = render.call_args.kwargs["labels"]
        self.doc = json.loads(self.path.read_text())

    def build(self, folder=None):
        return review.build(self.root, self.video, self.srt, folder or self.pack,
                            language="en", log=lambda *_: None)

    def save(self):
        self.path.write_text(json.dumps(self.doc))

    def test_blind_pack_has_only_neutral_labels_and_no_predictions(self):
        self.assertEqual(self.labels, ["E0001  00:00:00.040", "E0002  00:00:00.180"])
        for f in self.pack.rglob("*"):
            if f.is_file() and f.suffix != ".png":
                self.assertNotIn("DO NOT LEAK", f.read_text())
                self.assertNotIn("Wait?", f.read_text())
        self.assertFalse((self.pack / "original.srt").exists())
        self.assertFalse((self.pack / "entries.tsv").exists())
        self.assertIn("reveal --pack '", (self.pack / "PROMPT.md").read_text())
        with self.assertRaises(FileExistsError):
            self.build()

    def test_incomplete_duplicate_unknown_and_malformed_answers_cannot_reveal(self):
        first, second = self.doc["items"]
        valid = dict(first, status="visible", lines=["Hello, world!"])
        for items in ([first, second], [valid], [valid, valid], [valid, dict(valid, id="ZZ")],
                      [valid, dict(second, status="visible")],
                      [valid, dict(second, status="uncertain")],
                      [valid, dict(second, status="visible", lines=["a\nb"])],
                      [valid, dict(second, status="none", lines=["a"])]):
            self.doc["items"] = items
            self.save()
            with self.assertRaises(ValueError):
                blind.reveal(self.pack)
            self.assertFalse((self.pack / "comparison").exists())

    def test_reveal_freezes_first_reading_and_never_promotes_a_correction(self):
        first, second = self.doc["items"]
        first.update(status="visible", lines=["Hello, world!"])
        second.update(status="uncertain", note="Check punctuation on the preceding frame")
        self.save()
        raw = self.srt.read_bytes()
        result = blind.reveal(self.pack)
        compare = self.pack / "comparison"
        self.assertEqual(result["recheck"], 2)
        self.assertEqual(json.loads((compare/"blind.json").read_text()), self.doc)
        self.assertEqual((compare/"original.srt").read_bytes(), raw)
        self.assertEqual(self.srt.read_bytes(), raw)
        self.assertFalse(list(self.pack.glob("*.reviewed.srt")))
        self.assertFalse((compare/"third-opinion.json").exists())
        self.assertNotIn("{{", Path(result["prompt"]).read_text())
        self.path.write_text("{}")
        with self.assertRaises(FileExistsError):
            blind.reveal(self.pack)
        self.assertEqual(json.loads((compare/"blind.json").read_text()), self.doc)

    def test_stale_transcription_and_changed_input_fail_closed(self):
        for item in self.doc["items"]:
            item.update(status="none")
        self.save()
        other = self.root / "new"
        self.build(other)
        (other/"transcription.json").write_bytes(self.path.read_bytes())
        with self.assertRaisesRegex(ValueError, "does not belong"):
            blind.reveal(other)
        for f in (self.srt, next((self.pack/"frames").glob("*.png"))):
            original = f.read_bytes()
            f.write_bytes(original + b"X")
            with self.assertRaisesRegex(ValueError, "changed"):
                blind.reveal(self.pack)
            f.write_bytes(original)
        self.assertFalse((self.pack/"comparison").exists())

    def test_existing_bilingual_review_still_has_table_and_draft(self):
        other = self.root / "bilingual"
        result = review.build(self.root, self.video, self.srt, other, language="ch",
                              prompts_dir=ROOT / "prompts", log=lambda *_: None)
        self.assertTrue(Path(result["tsv"]).exists())
        self.assertTrue((other/"original.srt").exists())
        self.assertFalse((other/"transcription.json").exists())


class SetupTests(unittest.TestCase):
    def test_default_deep_setup_never_requires_tesseract_or_its_download(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(readers.subprocess, "run") as run, \
                patch.object(readers.subprocess, "check_output", return_value=b""), \
                patch.object(readers.urllib.request, "urlopen") as download:
            readers.install(sys.executable, Path(tmp))
            download.assert_not_called()
            self.assertIn("pyobjc-framework-Vision", str(run.call_args_list))
            self.assertNotIn("tesserocr", str(run.call_args_list))
