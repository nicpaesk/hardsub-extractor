"""Two-stage, local English review. Only reveal OCR after a complete first reading."""
import bisect
import hashlib
import json
from pathlib import Path
import secrets
import shlex
import shutil
import tempfile

from .srtkit import parse_srt


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _identity(video):
    stat = video.stat()
    return [stat.st_size, stat.st_mtime_ns]


def sources(video, srt, visual):
    video, srt = Path(video).resolve(), Path(srt).resolve()
    return dict(video=str(video), movie_stat=_identity(video), srt=str(srt),
                srt_sha256=_digest(srt),
                report_sha256=_digest(srt.with_suffix(".json")) if visual else None)


def _template(folder, name, **values):
    path = (folder or Path(__file__).resolve().parents[2] / "prompts") / name
    text = path.read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", str(value))
    return text


def prepare(root, source, entries, checks, prompts_dir, at, band, workdir):
    """Keep predictions, exclusion reasons and all OCR-derived labels out of the pack."""
    if sources(source["video"], source["srt"], source["report_sha256"]) != source:
        raise ValueError("Source changed during review preparation")
    ids = [f"E{i:04d}" for i in range(1, len(entries)+1)] + [c["id"] for c in checks]
    spans = [(e.start_ms, e.end_ms) for e in entries] + [(c["start_ms"], c["end_ms"]) for c in checks]
    images = _load(root / "frames.json")
    items = []
    for label, (a, b), image in zip(ids, spans, images, strict=True):
        item = dict(id=label, start_ms=a, end_ms=b, frame=image["frame"],
                    screenshot=str(Path(image["file"]).relative_to(root)))
        sheet = root / "evidence" / f"{label}.png"
        if sheet.exists():
            item["evidence_sheet"] = str(sheet.relative_to(root))
        items.append(item)
    files = [root / "frames.json", *root.glob("*/*.png")]
    manifest = root / "blind-manifest.json"
    _write(manifest, dict(run=secrets.token_hex(16), source=source, items=items,
                          files={str(f.relative_to(root)): _digest(f) for f in files}))
    path = root / "transcription.json"
    _write(path, dict(manifest_sha256=_digest(manifest),
                      items=[dict(id=k, status="pending", lines=[], note="") for k in ids]))
    text = _template(prompts_dir, "01-review-en.md", ENTRY_COUNT=len(entries), CHECK_COUNT=len(checks),
                     PACK=shlex.quote(str(root)), WORKDIR=shlex.quote(str(Path(workdir).resolve())),
                     FRAME_AT=at, YZERO=band[0], YONE=band[1])
    (root / "PROMPT.md").write_text(text, encoding="utf-8")
    return str(path)


def _answers(root, manifest, ocr_only):
    doc = _load(root / "transcription.json")
    if (not isinstance(doc, dict) or doc.get("manifest_sha256") != _digest(root / "blind-manifest.json")
            or not isinstance(doc.get("items"), list)):
        raise ValueError("Transcription does not belong to this pack")
    expected = {item["id"] for item in manifest["items"]}
    # The manual command cannot opt out by editing transcription.json.
    if doc.get("ocr_only", []) != sorted(ocr_only) or not set(ocr_only) <= expected:
        raise ValueError("Unexpected OCR-only IDs in transcription")
    return doc, validate_answers(doc["items"], expected.difference(ocr_only))


def validate_answers(items, expected):
    """Check one automated batch or the whole manual transcription."""
    if not isinstance(items, list):
        raise ValueError("Expected an items array of transcriptions")
    answers = {}
    for answer in items:
        if not isinstance(answer, dict) or not isinstance(answer.get("id"), str):
            raise ValueError("Every transcription needs an ID")
        key = answer["id"]
        if key not in expected or key in answers:
            raise ValueError(f"Unknown or duplicate transcription ID {key}")
        status, lines, note = answer.get("status"), answer.get("lines"), answer.get("note", "")
        if status not in ("visible", "none", "uncertain"):
            raise ValueError(f"Complete the blind transcription for {key} before reveal")
        if (not isinstance(lines, list) or not isinstance(note, str)
                or any(not isinstance(s, str) or not s.strip() or s.splitlines() != [s] for s in lines)
                or (status == "visible" and not lines) or (status == "none" and lines)
                or (status == "uncertain" and not note.strip())):
            raise ValueError(f"Invalid lines or missing uncertainty note for {key}")
        answers[key] = answer
    if missing := expected - answers.keys():
        raise ValueError(f"Missing transcription for {min(missing)}")
    return answers


def _compare(items, answers, entries, visual):
    proposals = visual["proposals"] if visual else []
    ends = [p["end_frame_exclusive"] for p in proposals]
    events = visual["segments"] + visual["checks"] if visual else [{} for _ in entries]
    comparisons, advisory = [], {}
    for i, (item, event) in enumerate(zip(items, events, strict=True)):
        key = item["id"]
        # A local routing pass and OCR-only rows have no independent reading.
        answer = answers.get(key)
        raw = entries[i].lines if i < len(entries) else None
        reasons = []
        if answer and answer["status"] == "uncertain":
            reasons.append("uncertain transcription")
        if raw is None:
            reasons.append("additional visual check")
        elif answer and answer["lines"] != raw:
            reasons.append("blind reading differs from raw")
        if event.get("boundary_alert"):
            reasons.append("check boundary")
        if event.get("disagreements") or event.get("clean_ocr", {}).get("disagrees"):
            reasons.append("primary OCR differs")
        # Strip the third opinion from the main comparison, including blank readings.
        for method, readings in event.get("readings", {}).items():
            if "tesseract" in readings:
                advisory.setdefault(key, {})[method] = readings.pop("tesseract")
        proposal_ids = []
        if visual:
            j = bisect.bisect_right(ends, event["start_frame"])
            while j < len(proposals) and proposals[j]["start_frame"] < event["end_frame_exclusive"]:
                proposal_ids.append(j)
                j += 1
            if raw is not None and (not proposal_ids or any(
                    any(proposals[j][k] != event[k] for k in ("lines", "start_frame", "end_frame_exclusive"))
                    for j in proposal_ids)):
                reasons.append("color or spacing proposal differs")
        comparisons.append(dict(id=key, blind=answer, raw=raw, recheck=reasons,
                                proposal_indexes=proposal_ids, screenshot=item["screenshot"]))
    return comparisons, advisory


def verify_inputs(root, manifest):
    source = manifest["source"]
    video, srt = Path(source["video"]), Path(source["srt"])
    if sources(video, srt, source["report_sha256"]) != source:
        raise ValueError("Movie, SRT or visual evidence changed since blind review")
    for name, digest in manifest["files"].items():
        if _digest(root / name) != digest:
            raise ValueError(f"Review evidence changed since preparation: {name}")
    return video, srt


def reveal(pack, prompts_dir=None, *, ocr_only=()):
    """Validate all responses and evidence before publishing a comparison atomically."""
    from .review import _visual_report, _write_table
    root = Path(pack).resolve()
    target = root / "comparison"
    if target.exists():
        raise FileExistsError("Already revealed. Continue with comparison/COMPARE.md or use a new pack.")
    manifest = _load(root / "blind-manifest.json")
    doc, answers = _answers(root, manifest, ocr_only)
    video, srt = verify_inputs(root, manifest)
    entries = parse_srt(srt)
    visual = _visual_report(video, srt)
    items = manifest["items"]
    if visual:
        for i, (event, item) in enumerate(zip(visual["segments"] + visual["checks"], items, strict=True)):
            event["id"] = item["id"]
            if i < len(entries):
                event["entry"] = i+1
            event["screenshot"] = str(root / item["screenshot"])
            if "evidence_sheet" in item:
                event["evidence_sheet"] = str(root / item["evidence_sheet"])
    comparisons, advisory = _compare(items, answers, entries, visual)
    if any(row["blind"] is None and row["recheck"] for row in comparisons):
        raise ValueError("An OCR-only entry requires visual review")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "comparison"
        stage.mkdir()
        _write(stage / "blind.json", doc)
        _write(stage / "comparison.json", comparisons)
        if visual:
            _write(stage / "visual.json", visual)
        if advisory:
            _write(stage / "third-opinion.json", advisory)
        _write_table(stage / "entries.tsv", entries, [str(root / i["screenshot"]) for i in items], "en")
        shutil.copyfile(srt, stage / "original.srt")
        if _digest(stage / "original.srt") != manifest["source"]["srt_sha256"]:
            raise ValueError("Draft changed during reveal")
        prompt = _template(prompts_dir, "01-compare-en.md", VIDEO=video, ENTRY_COUNT=len(entries),
                           CHECK_COUNT=len(items)-len(entries), OUT_SRT=root / f"{video.stem}.reviewed.srt")
        (stage / "COMPARE.md").write_text(prompt, encoding="utf-8")
        stage.rename(target)
    return dict(prompt=str(target / "COMPARE.md"), tsv=str(target / "entries.tsv"),
                recheck=sum(bool(r["recheck"]) for r in comparisons), total=len(items))
