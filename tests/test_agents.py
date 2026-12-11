"""Automatic review tests. No provider, sign-in or network required."""
from contextlib import chdir, redirect_stdout
import io
import json
from pathlib import Path
import shlex
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hardsub
from hardsublib import agent_cli, agent_review, review, srtkit
from synthetic import VFR_PTS, make_video


class CliTests(unittest.TestCase):
    def test_parser_defaults_and_mutually_exclusive(self):
        parser = hardsub.build_parser()
        self.assertIsNone(parser.parse_args(["movie"]).agent)
        for provider in agent_cli.PROGRAMS:
            args = parser.parse_args(["movie", "--" + provider, "--tesseract", "--model", "custom",
                                      "--reasoning", "high"])
            self.assertEqual(args.agent, provider)
            self.assertEqual(args.model, "custom")
            self.assertEqual(args.reasoning, "high")
            self.assertTrue(args.tesseract)
        self.assertEqual(parser.parse_args(["movie", "--claude-code"]).agent, "claude")
        with patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["movie", "--codex", "--opencode"])

    def test_missing_binary(self):
        with patch("shutil.which", return_value=None), self.assertRaisesRegex(agent_cli.AgentError, "agy"):
            agent_cli.Reviewer("antigravity")

    def test_provider_processes_and_result_protocols(self):
        # Scripts emulate the four distinct client protocols at the subprocess boundary.
        # Only the deterministic test number is hardcoded. It must not be in the prompt.
        with tempfile.TemporaryDirectory() as tmp:
            for provider, binary in agent_cli.PROGRAMS.items():
                with self.subTest(provider=provider):
                    fake = Path(tmp) / binary
                    fake.write_text("#!" + sys.executable + "\n" + """
import json,sys
from pathlib import Path
name = Path(sys.argv[0]).name
args = sys.argv[1:]
if name == 'opencode' and args == ['run','--help']:
    print('run --model provider/model#variant')
    sys.exit(0)
assert args[args.index('--model')+1] == ('demo/provider#high' if name == 'opencode' else 'demo/provider')
if name in ('agy', 'claude'):
    assert args[args.index('--effort')+1] == 'high'
elif name == 'codex':
    assert args[args.index('-c')+1] == 'model_reasoning_effort="high"'
assert not any('dangerous' in a or 'bypass' in a for a in args)
assert Path('TEST.png').is_file()
prompt = Path('task.txt').read_text() if name == 'agy' else sys.stdin.read()
assert 'TEST.png' in prompt and '10037' not in prompt
reply = json.dumps({'codes':{'TEST.png':'10037'}})
if name == 'codex':
    assert 'exec' in args and '--ephemeral' in args and 'read-only' in args
    assert args[args.index('--image')+1]=='TEST.png'
    Path(args[args.index('--output-last-message')+1]).write_text(reply)
elif name == 'claude':
    assert args[args.index('--tools')+1]=='Read' and '--no-session-persistence' in args
    print(json.dumps({'subtype':'success','result':reply}))
elif name == 'agy':
    assert '-p' in args and 'plan' in args
    print(json.dumps({'status':'SUCCESS','response':reply}))
else:
    assert 'run' in args and '--file=TEST.png' in args and 'plan' in args
    print(json.dumps({'type':'step_start'}))
    print(json.dumps({'type':'text','part':{'text':reply}}))
""")
                    fake.chmod(0o700)
                    with patch("shutil.which", return_value=str(fake)), patch("secrets.randbelow", return_value=37):
                        agent_cli.Reviewer(provider, "demo/provider", reasoning="high").check()

    def test_default_and_effort_only_flags(self):
        with patch("shutil.which", return_value="/mock/client"):
            for provider in agent_cli.PROGRAMS:
                for value in (None, "default"):
                    cli = agent_cli.Reviewer(provider, reasoning=value)
                    self.assertEqual(cli._model_flags(None), [])
                    self.assertEqual(cli.identity["reasoning"], "CLI default")
                if provider == "opencode":
                    continue
                cli = agent_cli.Reviewer(provider, reasoning="xhigh")
                self.assertEqual(cli._model_flags(None), ["-c", 'model_reasoning_effort="xhigh"']
                                 if provider == "codex" else ["--effort", "xhigh"])

    def test_invalid_reasoning_fails_before_client_or_video_picker(self):
        with patch("shutil.which"), patch.object(agent_cli.subprocess, "Popen") as process:
            for provider, model, effort in (("antigravity","m","ultra"), ("claude","m","invalid"),
                                            ("codex","m",'high"\nother=true'), ("codex","m\nx","low"),
                                            ("opencode",None,"high"), ("opencode","p/m","--unsafe"),
                                            ("opencode","p/m#high","low")):
                with self.assertRaises(agent_cli.AgentError):
                    agent_cli.Reviewer(provider, model, reasoning=effort)
            process.assert_not_called()
        with patch.object(hardsub, "_choose_movie") as picker, redirect_stdout(io.StringIO()):
            self.assertEqual(hardsub.main(["movie", "--reasoning", "high"]), 2)
            picker.assert_not_called()

    def test_opencode_legacy_variant_flag_and_cached_help(self):
        with patch("shutil.which", return_value="/mock/opencode"), patch.object(
                agent_cli.subprocess, "run") as help_command:
            help_command.return_value.stdout = " --variant <name>  Provider variant"
            cli = agent_cli.Reviewer("opencode", "example/vision#deep-mode")
            for images in (["sample.png"], []):
                command, _ = cli._command(images, "test", None)
                self.assertEqual(command[command.index("--variant")+1], "deep-mode")
                self.assertEqual(command[command.index("--model")+1], "example/vision")
            help_command.assert_called_once()

    def test_check_aliases_use_the_same_model_and_reasoning(self):
        for alias in ("--effort", "--reasoning-effort", "--reasoning"):
            with patch.object(agent_cli, "Reviewer") as client, redirect_stdout(io.StringIO()):
                self.assertEqual(hardsub.main(["ai-review", "--claude-code", "--model", "opus",
                                               alias, "max", "--check"]), 0)
                client.assert_called_once_with("claude", "opus", 900, reasoning="max")
                client.return_value.check.assert_called_once()

    def test_cli_errors_and_unseen_image(self):
        with patch("shutil.which", return_value="/usr/bin/false"):
            reviewer = agent_cli.Reviewer("claude")
        with self.assertRaisesRegex(agent_cli.AgentError, "exited"):
            reviewer.check()
        with patch.object(reviewer, "_invoke", return_value={"codes": {}}), \
                self.assertRaisesRegex(agent_cli.AgentError, "image code"):
            reviewer.check()
        with self.assertRaisesRegex(agent_cli.AgentError, "quota"):
            reviewer._response(None, '{"is_error":true,"result":"quota exceeded"}')
        with self.assertRaises(agent_cli.AgentError):
            agent_cli.parse_json('{"items":[')

    def test_timeout_terminates_process(self):
        with patch("shutil.which", return_value=sys.executable):
            reviewer = agent_cli.Reviewer("codex", timeout=0.1)
        with patch.object(reviewer, "_command", return_value=([sys.executable, "-c",
                          "import time; time.sleep(20)"], "")), self.assertRaisesRegex(agent_cli.AgentError, "exceeded"):
            reviewer.check()


class ScriptedReviewer:
    identity = {"provider": "fake", "model": "synthetic"}

    def __init__(self):
        self.batches = []
        self.failure = None
        self.status = "visible"
        self.findings = []

    def check(self):
        pass

    def request(self, prompt, images=()):
        if not images:
            self.batches.append(("proof", []))
            if self.failure == "proof":
                raise agent_cli.AgentError("quota")
            body = json.loads(prompt.splitlines()[-1])["entries"]
            return dict(first=body[0]["index"], last=body[-1]["index"], findings=self.findings)
        phase = "blind" if prompt.startswith("Blind") else "compare"
        ids = [label for label, _ in images if not label.endswith("_context")]
        self.batches.append((phase, ids))
        if self.failure == len(self.batches):
            raise agent_cli.AgentError("quota")
        if phase == "blind":
            assert "BAD OCR" not in prompt and "readings" not in prompt
            assert "optional_tesseract" not in prompt
        else:
            assert "BAD OCR" in prompt
        answers = []
        for key in ids:
            lines = {"E0001": ["Hello, world!"], "E0002": ["Wait!"], "E0003": ["Wait?"]}[key]
            answers.append(dict(id=key, status=self.status, lines=lines, note="Read from original"))
        return {"items": answers}


class PipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.video = self.base / "Fixture [42].mkv"
        self.srt = self.video.with_suffix(".srt")
        self.pack = self.base / "review" / "Fixture [42].deep"
        make_video(self.video, VFR_PTS)
        self.truth = [(40, 180, ["Hello, world!"]), (180, 220, ["Wait!"]), (220,350,["Wait?"])]
        srtkit.write_srt(self.srt, [(a,b,["BAD OCR"]) for a,b,_ in self.truth])
        self.raw = self.srt.read_bytes()
        with redirect_stdout(io.StringIO()):
            review.build(self.base, self.video, self.srt, str(self.pack), language="en")
        self.agent = ScriptedReviewer()
        self.final = self.pack / "Fixture [42].reviewed.srt"

    def review(self, size=1, runner=hardsub._run_movie_step):
        with redirect_stdout(io.StringIO()):
            agent_review.run(self.pack, self.agent, size, runner)

    def test_complete_ordered_two_pass_review_and_idempotence(self):
        self.review(2)
        self.assertEqual([p for p, _ in self.agent.batches], ["blind","blind","compare","compare","proof"])
        self.assertEqual(self.raw, self.srt.read_bytes())
        self.assertEqual([(e.start_ms,e.end_ms,e.lines) for e in srtkit.parse_srt(self.final)], self.truth)
        for path in ("REVIEW.md", "PROOFREAD.json", "PROOFREAD.md", "Fixture [42].reviewed.proofread.md",
                     "Fixture [42].reviewed.en.srt", "comparison/entries.tsv"):
            self.assertTrue((self.pack / path).is_file())
        self.review()
        self.assertEqual(len(self.agent.batches), 5)
        self.final.write_text("manual edit")
        with self.assertRaisesRegex(agent_cli.AgentError, "changed"):
            self.review()
        self.assertEqual(self.final.read_text(), "manual edit")

    def test_resume_after_quota_in_each_visual_stage(self):
        self.agent.failure = 2
        with self.assertRaisesRegex(agent_cli.AgentError, "quota"):
            self.review()
        self.assertFalse((self.pack/"comparison").exists())
        self.assertFalse(self.final.exists())
        self.agent.failure = 6
        with self.assertRaisesRegex(agent_cli.AgentError, "quota"):
            self.review()
        self.assertTrue((self.pack/"comparison/blind.json").exists())
        self.assertFalse(self.final.exists())
        self.review()
        self.assertEqual(self.agent.batches.count(("blind",["E0001"])),1)
        self.assertEqual(self.agent.batches.count(("compare",["E0001"])),1)
        self.assertTrue(self.final.is_file())

    def test_no_final_before_successful_proofread_or_failed_validation(self):
        self.agent.failure = "proof"
        with self.assertRaisesRegex(agent_cli.AgentError, "quota"):
            self.review()
        self.assertFalse(self.final.exists())
        self.agent.failure = None
        with self.assertRaisesRegex(agent_cli.AgentError, "lint failed"):
            self.review(runner=lambda *args: 1)
        self.assertFalse(self.final.exists())
        self.review()
        self.assertTrue(self.final.exists())
        self.assertEqual(self.agent.batches.count(("blind",["E0001"])),1)

    def test_invalid_visual_response_and_manual_work_protected(self):
        with patch.object(self.agent, "request", return_value={"items":[]}), self.assertRaises(ValueError):
            self.review()
        self.assertFalse((self.pack/"comparison").exists())
        p = self.pack/"transcription.json"
        doc = json.loads(p.read_text())
        doc["items"][0].update(status="visible", lines=["manual"])
        p.write_text(json.dumps(doc))
        with self.assertRaisesRegex(agent_cli.AgentError, "Manual"):
            self.review()
        self.assertIn("manual", p.read_text())

    def test_stale_evidence_rejected_before_provider_call(self):
        next((self.pack/"frames").glob("*.png")).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.review()
        self.assertEqual(self.agent.batches, [])

    def test_uncertainty_never_published(self):
        self.agent.status = "uncertain"
        with self.assertRaisesRegex(agent_cli.AgentError, "Unresolved"):
            self.review()
        self.assertFalse(self.final.exists())
        self.assertTrue((self.pack/".ai-review/needs-review.md").is_file())

    def test_resume_only_repeats_unresolved_decisions(self):
        real = self.agent.request

        def uncertain(prompt, images=()):
            result = real(prompt, images)
            if prompt.startswith("Reinspect") and images[0][0] == "E0002":
                result["items"][0]["status"] = "uncertain"
            return result

        with patch.object(self.agent, "request", side_effect=uncertain), self.assertRaises(agent_cli.AgentError):
            self.review()
        self.agent.batches.clear()
        self.review()
        self.assertEqual(self.agent.batches, [("compare", ["E0002"]), ("proof", [])])
        self.assertTrue(self.final.is_file())

    def test_diagnostic_flags_reopen_source_images_without_editing(self):
        self.agent.findings = [{"index": 2, "reason": "Check exclamation mark."}]
        self.review()
        self.assertEqual(self.agent.batches[-1], ("compare", ["E0002"]))
        self.assertIn("E0002", self.final.with_suffix(".proofread.md").read_text())
        self.assertEqual(srtkit.parse_srt(self.final)[1].lines, ["Wait!"])

    def test_proofreading_disagreement_withholds_final(self):
        self.agent.findings = [{"index": 2, "reason": "Check punctuation."}]
        real = self.agent.request

        def changed(prompt, images=()):
            result = real(prompt, images)
            if '"previous_reading"' in prompt:
                result["items"][0]["lines"] = ["Wait?"]
            return result

        with patch.object(self.agent, "request", side_effect=changed), self.assertRaises(agent_cli.AgentError):
            self.review()
        self.assertFalse(self.final.exists())
        self.assertEqual(self.raw, self.srt.read_bytes())

    def test_failure_after_reveal_can_resume_without_disclosing_more_blind_data(self):
        real = agent_review.blind.reveal

        def interrupt(pack):
            real(pack)
            raise KeyboardInterrupt

        with patch.object(agent_review.blind, "reveal", side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
            self.review()
        self.review()
        self.assertEqual(sum(p == "blind" for p,_ in self.agent.batches),3)
        self.assertTrue(self.final.is_file())

    def test_only_uncertain_ids_receive_the_optional_third_opinion(self):
        reveal = agent_review.blind.reveal
        request = self.agent.request
        consulted = []

        def with_extra(root):
            reveal(root)
            extra = {f"E{i:04d}": {"original": ["SECRET-OCR"]} for i in range(1,4)}
            (root/"comparison/third-opinion.json").write_text(json.dumps(extra))

        def uncertain(prompt, images=()):
            result = request(prompt, images)
            if "SECRET-OCR" in prompt:
                consulted.extend(label for label, _ in images)
            elif prompt.startswith("Reinspect"):
                for answer in result["items"]:
                    if answer["id"] == "E0002":
                        answer.update(status="uncertain", note="Check the dot.")
            return result

        with patch.object(agent_review.blind, "reveal", side_effect=with_extra), \
                patch.object(self.agent, "request", side_effect=uncertain):
            self.review(3)
        self.assertEqual(consulted, ["E0002"])
        self.assertNotIn("SECRET-OCR", self.final.read_text())

    def test_pack_lock_rejects_a_second_reviewer(self):
        with agent_review._lock(self.pack/".ai-review"), self.assertRaisesRegex(agent_cli.AgentError, "Another"):
            self.review()
        self.assertEqual(self.agent.batches, [])

    def test_resume_movie_skips_extraction(self):
        with chdir(self.base), patch.object(sys,"platform","darwin"), \
                patch.object(hardsub, "_reviewer", return_value=self.agent), redirect_stdout(io.StringIO()):
            rc = hardsub.main(["movie", str(self.video), "--codex", "--resume", "--workdir", str(self.base)])
        self.assertEqual(rc,0)
        self.assertTrue(self.final.is_file())

    def test_requested_settings_survive_quota_and_resume_but_do_not_cross_providers(self):
        options = dict(provider="codex", model="example-model", reasoning="high")
        self.agent.identity = options
        self.agent.failure = 2
        output = io.StringIO()
        with patch.object(agent_cli, "Reviewer", return_value=self.agent), \
                redirect_stdout(output), patch("sys.stderr", io.StringIO()):
            rc = hardsub.main(["ai-review", "--pack", str(self.pack), "--codex", "--model", "example-model",
                               "--reasoning", "high", "--batch-size", "1"])
        self.assertEqual(rc, 1)
        resume = shlex.split(output.getvalue().split("Resume command: ")[-1])
        self.assertEqual(resume[resume.index("--model")+1], options["model"])
        self.assertEqual(resume[resume.index("--reasoning")+1], options["reasoning"])
        self.assertEqual(agent_review.saved_options(self.pack, "claude"), {})
        self.agent.failure = None
        with chdir(self.base), patch.object(sys, "platform", "darwin"), redirect_stdout(io.StringIO()), \
                patch.object(agent_cli, "Reviewer", return_value=self.agent) as factory:
            rc = hardsub.main(["movie", str(self.video), "--codex", "--resume", "--workdir", str(self.base)])
        self.assertEqual(rc, 0)
        factory.assert_called_once_with("codex", "example-model", 900, reasoning="high")
        state = json.loads((self.pack/".ai-review/state.json").read_text())
        for record in [*state["batches"], *state["diagnostics"]]:
            self.assertEqual({k: record[k] for k in options}, options)

    def test_explicit_overrides_on_resume(self):
        self.agent.identity = dict(provider="codex", model="old", reasoning="high")
        self.agent.failure = 2
        with self.assertRaisesRegex(agent_cli.AgentError, "quota"):
            self.review()
        for extra, model, effort in ((["--model","new"], "new", None),
                                     (["--reasoning","default"], "old", "default"),
                                     (["--reasoning","low"], "old", "low")):
            with redirect_stdout(io.StringIO()), patch.object(agent_review, "run"), \
                    patch.object(agent_cli, "Reviewer") as factory:
                rc = hardsub.main(["ai-review", "--pack",str(self.pack),"--codex",*extra])
            self.assertEqual(rc, 0)
            factory.assert_called_once_with("codex", model, 900, reasoning=effort)

    def test_preflight_failure_before_ocr(self):
        with chdir(self.base), patch.object(sys,"platform","darwin"), \
                patch.object(hardsub, "_reviewer", side_effect=agent_cli.AgentError("no CLI")), \
                patch.object(hardsub, "_run_movie_step") as run, redirect_stdout(io.StringIO()), \
                patch("sys.stderr",io.StringIO()):
            other = self.base/"other.mkv"
            other.write_bytes(self.video.read_bytes())
            rc = hardsub.main(["movie",str(other),"--claude","--workdir",str(self.base)])
        self.assertNotEqual(rc,0)
        run.assert_not_called()

    def test_duplicate_checks_merge_only_on_exact_text_and_no_gap(self):
        rows = [dict(id=str(i), start_ms=a, end_ms=b) for i,(a,b) in enumerate(
                [(0,40),(0,40),(40,80),(120,160)])]
        answers = {i["id"]:dict(status="visible",lines=["Go!", "Yes."]) for i in rows}
        cues, issues = agent_review._assemble(rows,answers)
        self.assertEqual(issues,[])
        self.assertEqual(cues,[(0,80,["Go!", "Yes."]),(120,160,["Go!", "Yes."])])
        answers["1"]["lines"] = ["Go?"]
        self.assertTrue(agent_review._assemble(rows,answers)[1])
