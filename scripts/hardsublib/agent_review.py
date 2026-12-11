"""Resumable English visual review. Only this process may assemble or publish an SRT."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import tempfile

from . import blind, selection, srtkit
from .agent_cli import AgentError


_INSTRUCTIONS = """Transcribe burned-in English dialogue from the original screenshots. Each ID is
one occurrence. C IDs are additional candidates, possibly duplicates. Read the WHOLE subtitle
in the main image, even for C. The optional context image shows before, first, clearest,
median, last and after. Inspect the original panels to check continuity, punctuation and
timing. Ignore neighboring dialogue and never use a median alone as proof. Preserve exact
capitalization, punctuation, spelling errors, spaces and displayed line breaks. Never rewrite,
translate, normalize, complete or invent text. Ignore signs, logos and unrelated scene text.
Use status visible with one string per subtitle line, none with [] for no subtitle, or uncertain
with a note for any illegible text or unsupported boundary. A genuine one-frame cue counts.
Do not invent times. Report uncertainty if the assigned interval contains different subtitles.
Return {"items":[{"id":"E0001","status":"visible","lines":["..."],"note":"visual evidence"}]}
with each requested ID exactly once. Use a brief note describing actual visual evidence for
each decision. Do not copy the example. Labels and CODE headers are never dialogue."""


def _save(path, value):
    """Write a checkpoint as a unit, including on interruption or low disk space."""
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        blind._write(staged, value)
        staged.replace(path)


def saved_options(pack, provider):
    """Keep the last requested model and effort only for the same pack and client."""
    root = Path(pack).expanduser().resolve()
    checkpoint = root / ".ai-review" / "state.json"
    if checkpoint.parent.is_symlink() or not checkpoint.is_file():
        return {}
    state = blind._load(checkpoint)
    saved = state.get("reviewer", {})
    if (saved.get("provider") != provider
            or state.get("manifest") != blind._digest(root / "blind-manifest.json")):
        return {}
    return {key: value for key, value in saved.items()
            if key in ("model", "reasoning") and value != "CLI default"}


@contextmanager
def _lock(folder):
    try:
        import fcntl
    except ImportError as exc:
        raise AgentError("Automatic review requires macOS or Linux.") from exc
    folder.mkdir(exist_ok=True)
    with (folder / "lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise AgentError("Another automatic reviewer is using this pack.") from exc
        yield


def _validate_pack(root, manifest):
    ids = set()
    for item in manifest["items"]:
        key = item["id"]
        if not re.fullmatch(r"[EC][0-9]{4,}", key) or key in ids:
            raise AgentError("Invalid or duplicate review ID.")
        ids.add(key)
        if not 0 <= item["start_ms"] < item["end_ms"]:
            raise AgentError(f"Invalid presentation interval for {key}")
        for field in ("screenshot", "evidence_sheet"):
            if field == "evidence_sheet" and field not in item:
                continue
            name = item[field]
            path = root / name
            if (name not in manifest["files"] or path.suffix != ".png" or not path.is_file()
                    or path.resolve().parent not in (root / "frames", root / "evidence")):
                raise AgentError(f"Invalid image reference for {key}.")
    if not ids:
        raise AgentError("No reviewable entries in pack.")
    return blind.verify_inputs(root, manifest)


def _batches(items, size):
    for start in range(0, len(items), size):
        yield items[start:start+size]


def _read_batch(reviewer, root, batch, details=None, advisory=None):
    images, evidence = [], []
    for item in batch:
        key = item["id"]
        images.append((key, root / item["screenshot"]))
        if item.get("evidence_sheet"):
            images.append((key + "_context", root / item["evidence_sheet"]))
        event = dict(id=key, start_ms=item["start_ms"], end_ms=item["end_ms"])
        if details is not None:
            event.update(details[key])
        if advisory is not None:
            event["optional_tesseract"] = advisory.get(key, {})
        evidence.append(event)
    if details is None:
        phase = "Blind reading. Transcribe each original independently, from pixels alone."
    else:
        phase = ("Reinspect every original at full size and compare with its first reading and OCR. "
                 "Resolve differences using source pixels. Color and spacing choices are proposals. "
                 "Ignore voting. Explain corrections, exclusions and uncertainties.")
    if advisory is not None:
        phase += (" A character remained uncertain. Tesseract is advisory only. Keep uncertain "
                  "unless the original visibly resolves the ambiguity.")
    payload = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"))
    result = reviewer.request(f"{phase}\n{_INSTRUCTIONS}\nItems (end times exclusive)\n{payload}", images)
    answers = blind.validate_answers(result.get("items"), {item["id"] for item in batch})
    clean = {}
    for key, answer in answers.items():
        if not answer.get("note", "").strip():
            raise AgentError(f"No visual evidence note for {key}.")
        clean[key] = {field: answer[field] for field in ("id", "status", "lines", "note")}
    return clean


def _details(folder, manifest):
    comparisons = blind._load(folder / "comparison.json")
    details = {}
    visual = blind._load(folder / "visual.json") if manifest["source"]["report_sha256"] else None
    events = visual["segments"] + visual["checks"] if visual else [{} for _ in comparisons]
    for row, event in zip(comparisons, events, strict=True):
        info = {k: row[k] for k in ("blind", "raw", "recheck")}
        for field in ("readings", "clean_ocr", "issues", "boundary_alert", "excluded"):
            if field in event:
                info[field] = event[field]
        if visual:
            info["proposals"] = [visual["proposals"][j]["lines"] for j in row["proposal_indexes"]]
        details[row["id"]] = info
    return details


def _assemble(items, answers, retry=None):
    """Keep immutable source intervals. Refuse to choose between conflicting images."""
    cues = []
    issues = []
    retry = set() if retry is None else retry
    active = []
    for item in sorted(items, key=lambda x: (x["start_ms"], x["end_ms"])):
        key = item["id"]
        a, b = item["start_ms"], item["end_ms"]
        answer = answers[key]
        if answer["status"] == "uncertain":
            retry.add(key)
            issues.append(f"{key} — {answer['note']}")
            continue
        lines = answer["lines"]
        active = [(end, label, text) for end, label, text in active if end > a]
        for _, other, text in active:
            if lines != text:
                retry.update((other, key))
                issues.append(f"Conflicting source intervals for {other} and {key}")
        active.append((b, key, lines))
        if not lines:
            continue
        if cues and a <= cues[-1][1] and lines == cues[-1][2]:
            cues[-1] = (cues[-1][0], max(b, cues[-1][1]), lines)
        else:
            cues.append((a, b, lines))
    if not cues:
        retry.update(answers)
        issues.append("No confirmed subtitle text.")
    return cues, issues


def _diagnose(reviewer, cues, state, save, log):
    """The reading pass can request inspection. It has no text-editing interface."""
    rows = [dict(index=i, lines=lines) for i, (_, _, lines) in enumerate(cues, 1)]
    reports = state["diagnostics"]
    for i, batch in enumerate(_batches(rows, 60)):
        if i < len(reports):
            continue
        first, last = batch[0]["index"], batch[-1]["index"]
        payload = dict(entries=batch, before=rows[max(0, first-3):first-1], after=rows[last:last+2])
        prompt = """Read every numbered English subtitle in entries. Adjacent context is for reference.
Identify possible OCR errors, dropped words or duplicate fragments. Repeated dialogue, typos and
unusual writing can be intentional. Never rewrite, normalize, translate or propose replacement text.
Return {"first":1,"last":60,"findings":[{"index":1,"reason":"..."}]} using the actual first and
last entry numbers. Use [] for no findings. Only flag entries in the numbered range.\n"""
        result = reviewer.request(prompt + json.dumps(payload, ensure_ascii=False))
        findings = result.get("findings")
        if (result.get("first") != first or result.get("last") != last or not isinstance(findings, list)
                or any(not isinstance(f, dict) or type(f.get("index")) is not int
                       or not first <= f["index"] <= last or not isinstance(f.get("reason"), str)
                       or not f["reason"].strip() for f in findings)):
            raise AgentError(f"Invalid diagnostic response for subtitles {first}–{last}.")
        reports.append(dict(first=first, last=last, findings=findings, **reviewer.identity))
        save()
        log(f"[ai-review] diagnostic read {last}/{len(rows)}")


def _reinspect_findings(cues, items, details, decisions, state, visual_pass):
    """A diagnostic concern must go back to the original pixels before delivery."""
    flagged = {}
    for batch in state["diagnostics"]:
        for finding in batch["findings"]:
            a, b, _ = cues[finding["index"] - 1]
            for item in items:
                key = item["id"]
                if item["start_ms"] < b and item["end_ms"] > a:
                    flagged.setdefault(key, []).append(finding)
    if not flagged:
        return [], set()
    requested = [i for i in items if i["id"] in flagged]
    # A previously accepted OCR line has never had an independent image reading.
    # Get one in a fresh context before showing this reviewer the textual concern.
    new = [i for i in requested if details[i["id"]]["blind"] is None]
    if new:
        state.setdefault("late_blind", {})
        visual_pass("late_blind", new)
        for item in new:
            key = item["id"]
            details[key]["blind"] = state["late_blind"][key]
    context = {k: dict(details[k], diagnostic=notes, previous_reading=decisions[k])
               for k, notes in flagged.items()}
    state.setdefault("reinspection", {})
    visual_pass("reinspection", requested, context)
    notes, issues = [], set()
    for key in flagged:
        answer = state["reinspection"][key]
        notes.append(f"- {key} — {answer['note']}")
        if (answer["status"] != decisions[key]["status"] or
                answer["lines"] != decisions[key]["lines"]):
            issues.add(key)
    return notes, issues


def _report(items, details, decisions, issues, state):
    seen = state["blind"].keys() | state.get("late_blind", {}).keys()
    lines = ["# English visual review", "", f"Mode: {state['mode']}. "
             f"AI image readings: {len(seen)}/{len(items)}. "
             f"OCR only: {len(items)-len(seen)}.", ""]
    if issues:
        lines += ["## Requires inspection", "", *issues, ""]
    lines += ["## Source decisions", ""]
    for item in items:
        key = item["id"]
        answer = decisions[key]
        original = json.dumps(details[key]["raw"], ensure_ascii=False)
        final = json.dumps(answer["lines"], ensure_ascii=False)
        route = ", ".join(state["plan"][key]) or (
            "flagged by proofreading" if key in seen else "OCR only")
        lines.append(f"- {key} {item['start_ms']}–{item['end_ms']} ms "
                     f"({item['screenshot']}) [{route}] {answer['status']} "
                     f"{original} → {final} — {answer['note']}")
    return "\n".join(lines) + "\n"


def _prepare(work, name, cues, run_step):
    stage = work / "files"
    stage.mkdir(exist_ok=True)
    draft = stage / f"{name}.reviewed.srt"
    srtkit.write_srt(draft, cues)
    for command in ("lint", "split", "proofread"):
        if run_step(command, str(draft), "--lang", "en"):
            raise AgentError(f"{command} failed. No reviewed SRT published.")
    return stage, draft


def _publish(root, stage, draft, state, save, log, report, checks, count):
    (stage / "REVIEW.md").write_text(report, encoding="utf-8")
    findings = [f for batch in state["diagnostics"] for f in batch["findings"]]
    notes = [f"- Entry {f['index']} — {f['reason']}" for f in findings]
    diagnostic = "# Diagnostic reading\n\n" + ("\n".join(notes) or "No concerns flagged.") + "\n"
    if checks:
        diagnostic += "\n## Visual reinspection\n\n" + "\n".join(checks) + "\n"
    (stage / f"{draft.stem}.proofread.md").write_text(diagnostic, encoding="utf-8")
    prompt = stage / "PROOFREAD.md"
    prompt.write_text(prompt.read_text(encoding="utf-8").replace(str(stage), str(root)), encoding="utf-8")
    # Publish the reviewed file last. A retry can finish an interrupted publication,
    # but must never overwrite a person's different work.
    paths = [stage / name for name in ("PROOFREAD.md", "PROOFREAD.json", "REVIEW.md")]
    paths.extend(stage / (draft.stem + suffix) for suffix in (
        ".proofread.md", ".zh.srt", ".en.srt", ".bilingual.txt", ".zh.txt", ".en.txt"))
    paths.append(draft)
    for path in paths:
        target = root / path.name
        if target.exists() and blind._digest(target) != blind._digest(path):
            raise AgentError(f"Existing output differs. Preserving {target}")
    for path in paths:
        target = root / path.name
        if not target.exists():
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                copy = Path(tmp) / path.name
                copy.write_bytes(path.read_bytes())
                os.link(copy, target)
    state["published"] = {p.name: blind._digest(p) for p in paths}
    save()
    log(f"[ai-review] Complete. Subtitles={count} diagnostic findings={len(findings)} "
        f"-> {root / draft.name}")


def run(pack, reviewer, batch_size, run_step, log=print, *, checked=False, review_mode=None):
    """Resume from the last fully validated batch, with fresh contexts on every call."""
    root = Path(pack).expanduser().resolve()
    index = root / "blind-manifest.json"
    if not index.is_file():
        raise AgentError(f"Missing English blind review pack at {root}")
    manifest = blind._load(index)
    key = blind._digest(index)
    work = root / ".ai-review"
    items = manifest["items"]
    if work.is_symlink():
        raise AgentError("Use a local checkpoint directory inside the review pack.")
    with _lock(work):
        checkpoint = work / "state.json"
        transcription = root / "transcription.json"
        comparison = root / "comparison"
        doc = blind._load(transcription)
        if doc.get("manifest_sha256") != key:
            raise AgentError("Transcription and review manifest differ.")
        if checkpoint.is_file():
            state = blind._load(checkpoint)
            if state.get("manifest") != key or state.get("version") not in (1, 2):
                raise AgentError("Stale checkpoint. Keep this pack and create a fresh one.")
            if state["version"] == 1:
                # All runs from before selective review covered every ID.
                state.update(version=2, mode="exhaustive", plan=selection.plan(manifest, "exhaustive"))
            if review_mode and review_mode != state["mode"]:
                raise AgentError(f"This pack uses {state['mode']} review. Resume without "
                                 "--review-mode or create a fresh pack to change modes.")
        else:
            if comparison.exists() or any(row.get("status") != "pending" or row.get("lines")
                                          or row.get("note") for row in doc["items"]):
                raise AgentError("This pack already has manual review work. Use a fresh blind pack.")
            state = dict(version=2, mode=review_mode or "selective", manifest=key, initial=blind._digest(transcription),
                         blind={}, decisions={}, advisory={}, diagnostics=[], batches=[])
        video, _ = _validate_pack(root, manifest)
        if "plan" not in state:
            state["plan"] = selection.plan(manifest, state["mode"])
        plan = state["plan"]
        selected = [item for item in items if plan[item["id"]]]
        ocr_only = {key for key, reasons in plan.items() if not reasons}
        log(f"[ai-review] mode={state['mode']} initial visual checks={len(selected)}/{len(items)} "
            f"OCR only={len(ocr_only)}. Text diagnostics cover all subtitles.")
        if state["mode"] == "selective" and not ocr_only:
            reasons = sorted({reason for flags in plan.values() for reason in flags})
            log("[ai-review] All items require images: " + ", ".join(reasons))
        name = video.stem
        if state.get("published"):
            for file, digest in state["published"].items():
                if blind._digest(root / file) != digest:
                    raise AgentError("Published files changed. Preserving existing work.")
            log(f"[ai-review] Already completed -> {root / (name + '.reviewed.srt')}")
            return
        if (root / f"{name}.reviewed.srt").exists() and not checkpoint.exists():
            raise AgentError("A reviewed SRT already exists. Preserving existing work.")

        def save():
            _save(checkpoint, state)

        def visual_pass(stage, requested, details=None, advisory=None):
            results = state[stage]
            remaining = [row for row in requested if row["id"] not in results]
            log(f"[ai-review] {stage} completed={len(requested)-len(remaining)}/{len(requested)}")
            for batch in _batches(remaining, batch_size):
                answers = _read_batch(reviewer, root, batch, details, advisory)
                results.update(answers)
                state["batches"].append(dict(stage=stage, ids=list(answers), **reviewer.identity))
                save()
                log(f"[ai-review] {stage} completed={len(results)}/{len(requested)}")

        if not checked:
            reviewer.check()
        state["reviewer"] = reviewer.identity
        save()
        if not state.get("revealed"):
            if not state.get("ready"):
                if comparison.exists() or blind._digest(transcription) != state["initial"]:
                    raise AgentError("Manual review changes detected. Keeping your work.")
                visual_pass("blind", selected)
                state["ready"] = True
                save()
            # Recover even if interrupted between the transcription and reveal.
            completed = dict(manifest_sha256=key, items=[state["blind"][i["id"]] for i in selected])
            if ocr_only:
                completed["ocr_only"] = sorted(ocr_only)
            if blind._digest(transcription) == state["initial"]:
                _save(transcription, completed)
            if blind._load(transcription) != completed:
                raise AgentError("The transcription changed outside this review.")
            if not comparison.exists():
                if ocr_only:
                    blind.reveal(root, ocr_only=ocr_only)
                else:
                    blind.reveal(root)
            if blind._load(comparison / "blind.json") != completed:
                raise AgentError("Revealed evidence does not match the first reading.")
            state["revealed"] = {p.name: blind._digest(p) for p in comparison.iterdir() if p.is_file()}
            save()
        if blind._load(comparison / "blind.json") != blind._load(transcription):
            raise AgentError("The saved first reading changed after reveal.")
        for file, digest in state["revealed"].items():
            if blind._digest(comparison / file) != digest:
                raise AgentError("Comparison evidence changed. Refusing stale decisions.")
        details = _details(comparison, manifest)
        # Revisit only unresolved IDs on the next launch. Never repeat the blind
        # reading or apply an unsupported proofreading suggestion automatically.
        retry = state.pop("retry", [])
        if retry:
            # A conflicting proofreading recheck must not revert to accepted OCR on retry.
            state["promoted"] = sorted(set(state.get("promoted", [])) | (ocr_only & set(retry)))
            for stage in ("decisions", "advisory"):
                for label in retry:
                    state[stage].pop(label, None)
            state.update(diagnostics=[], reinspection={})
            save()
        promoted = set(state.get("promoted", []))
        for key in promoted:
            details[key]["blind"] = state["late_blind"][key]
        requested = [item for item in items if plan[item["id"]] or item["id"] in promoted]
        visual_pass("decisions", requested, details)
        extra = comparison / "third-opinion.json"
        if "third-opinion.json" in state["revealed"]:
            unsure = [i for i in requested if state["decisions"][i["id"]]["status"] == "uncertain"]
            if unsure:
                context = {i["id"]: dict(details[i["id"]], uncertainty=state["decisions"][i["id"]]["note"])
                           for i in unsure}
                visual_pass("advisory", unsure, context, blind._load(extra))
        accepted = {k: dict(id=k, status="visible", lines=details[k]["raw"],
                            note="Original text kept. High PaddleOCR scores and matching Apple Vision readings.")
                    for k in ocr_only - promoted}
        decisions = accepted | state["decisions"] | state["advisory"]
        pending = set()
        cues, issues = _assemble(items, decisions, pending)
        if not issues:
            stage, draft = _prepare(work, name, cues, run_step)
            _diagnose(reviewer, cues, state, save, log)
            checks, pending = _reinspect_findings(cues, items, details, decisions, state, visual_pass)
            if pending:
                issues.append("Visual reinspection disagrees on " + ", ".join(sorted(pending)))
                issues.extend(checks)
        report = _report(items, details, decisions, issues, state)
        if issues:
            state["retry"] = sorted(pending)
            save()
            path = work / "needs-review.md"
            path.write_text(report, encoding="utf-8")
            raise AgentError(f"Unresolved visual evidence. No reviewed SRT published. Inspect {path}")
        # Do not publish a result against media replaced during a long review.
        blind.verify_inputs(root, manifest)
        _publish(root, stage, draft, state, save, log, report, checks, len(cues))
