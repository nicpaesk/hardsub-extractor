# -*- coding: utf-8 -*-
"""构建 AI 校对包（review pack）。

这是本项目区别于普通硬字幕 OCR 工具的关键：OCR 一定会出错，所以要把
**每一条字幕对应的画面帧**取出来，连同编号总览图、TSV 和填好路径的提示词
一起打包，交给 AI（或人）逐条核对。

取帧位置默认是条目的 80% 处，而不是中点 —— 因为这类视频画面里常有一层
**持续向上滚动的图形字卡**，它在条目早期会压住中文字幕，越往后越干净。
"""
from __future__ import annotations

import os
import csv
import hashlib
import json
import shutil
from fractions import Fraction
from pathlib import Path

from . import frames as frames_mod
from .paths import review_dir, engine_dir
from .srtkit import Entry, parse_srt, split_zh_en

PROMPT_TEMPLATE_NAME = "01-review-srt.md"

_PLACEHOLDERS = {
    "{{VIDEO}}": None,
    "{{SRT}}": None,
    "{{ENTRIES_TSV}}": None,
    "{{FRAMES_DIR}}": None,
    "{{SHEETS_DIR}}": None,
    "{{OUT_SRT}}": None,
    "{{ENTRY_COUNT}}": None,
    "{{FRAME_AT}}": None,
    "{{YZERO}}": None,
    "{{YONE}}": None,
}


def _read_meta(video: str, srt: str) -> dict | None:
    """读取 extract 写下的 ``<名称>.hardsub.json``（可能和视频或 SRT 同目录）。"""
    import json

    name = os.path.splitext(os.path.basename(video))[0]
    cands = [
        os.path.join(os.path.dirname(os.path.abspath(srt)), f"{name}.hardsub.json"),
        os.path.join(os.path.dirname(os.path.abspath(video)), f"{name}.hardsub.json"),
    ]
    for c in cands:
        if os.path.exists(c):
            try:
                # utf-8-sig：容忍用户手工编辑时留下的 BOM
                # （Windows PowerShell 的 Set-Content -Encoding utf8 就会写 BOM）
                with open(c, encoding="utf-8-sig") as f:
                    return json.load(f)
            except Exception:
                continue
    return None


def _prompt_template(prompts_dir: Path, language: str | None = None) -> str | None:
    p = prompts_dir / ("01-review-en.md" if language == "en" else PROMPT_TEMPLATE_NAME)
    if p.exists():
        return p.read_text(encoding="utf-8")
    return None


def _visual_report(video, srt):
    path = Path(srt)
    if not path.name.endswith(".visual.srt") or path.stem == Path(video).stem:
        return None
    info = path.with_suffix(".json")
    if not info.is_file():
        raise ValueError(f"Missing visual review evidence {info}")
    data = json.loads(info.read_text(encoding="utf-8"))
    stat = Path(video).stat()
    if (data["status"] != "complete" or Path(data["video"]) != Path(video).resolve()
            or data.get("video_size", stat.st_size) != stat.st_size
            or data.get("video_mtime_ns", stat.st_mtime_ns) != stat.st_mtime_ns
            or data["draft_sha256"] != hashlib.sha256(path.read_bytes()).hexdigest()):
        raise ValueError("Visual report does not match the movie and draft. Run refine again.")
    return data


def build(
    workdir: Path,
    video: str,
    srt: str,
    out_dir: str | None = None,
    at: float = 0.8,
    per_sheet: int = 8,
    width: int = 2,
    sheet_width: int = 1280,
    pad: int = 6,
    prompts_dir: Path | None = None,
    y_range: tuple[int, int] | None = None,
    log=print,
    language: str | None = None,
) -> dict:
    if not 0 <= at < 1:
        raise ValueError("--at must be >= 0 and < 1 (end timestamps are exclusive)")
    if per_sheet < 1 or width < 1 or sheet_width < 1:
        raise ValueError("Review image sizes and per-sheet count must be positive")
    visual = _visual_report(video, srt)
    if visual and language == "ch":
        raise ValueError("Visual drafts require English review")
    checks = visual["checks"] if visual else []
    meta = dict(area=visual["area"], language="en") if visual else _read_meta(video, srt)
    language = language or (meta or {}).get("language")
    name = os.path.splitext(os.path.basename(video))[0]
    pack_name = Path(srt).stem if visual else name
    root = (Path(out_dir) if out_dir else (review_dir(workdir) / pack_name)).resolve()
    fdir = root / "frames"
    sdir = root / "sheets"
    root.mkdir(parents=True, exist_ok=True)
    for d in (fdir, sdir):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    entries: list[Entry] = parse_srt(srt)
    if not entries and not checks:
        return {"ok": False, "error": f"解析不到字幕条目：{srt}"}

    # 裁剪范围，优先级：显式 --y > extract 留下的 *.hardsub.json 里的字幕带 > 画面底部 1/3
    #
    # 为什么优先用元数据：extract 已经把字幕带量准了（而且是用真实扫描出来的），
    # 复用它就能裁得又紧又准。整帧会让每格像素多十几倍、模型缩放后反而看不清；
    # "底部 1/3" 只是没有元数据时的兜底。
    from .video import probe

    info = probe(video)
    _, h = info.size
    band = y_range
    source = "默认（画面底部 1/3）"
    if band is None:
        if meta and meta.get("area") and len(meta["area"]) == 4:
            a = meta["area"]
            band = (int(a[0]), int(a[1]))
            source = f"extract 记录的字幕带 {a[0]} {a[1]} {a[2]} {a[3]}"
    if band is not None:
        y0, y1 = band
    elif h:
        y0, y1 = int(h * 0.66), h
    else:
        y0, y1 = 0, 0
    if h:
        y1 = min(y1, h)
        y0 = max(0, y0 - pad)

    log(f"  裁剪范围 y={y0}..{y1}（{source}）")
    log(f"  为 {len(entries)} 条字幕抽帧（取条目 {int(at*100)}% 位置）…")
    times, labels, rows = [], [], []
    for i, e in enumerate(entries, 1):
        t = (e.start_ms + (e.end_ms - e.start_ms) * at) / 1000.0
        times.append(t)
        flag = ""
        if visual and visual["segments"][i-1].get("disagreements"):
            flag = "OCR differences  "
        elif visual and visual["segments"][i-1].get("clean_ocr", {}).get("disagrees"):
            flag = "Check cleaned OCR  "
        labels.append(f"#{i:04d}  {_ms(e.start_ms)}  {flag}{_short(e)}")
        z, n = split_zh_en(e.lines, language)
        rows.append((i, _ms(e.start_ms), e.start_ms, e.end_ms, z, n))

    for i, check in enumerate(checks, 1):
        check["id"] = f"C{i:04d}"
        reason = "Possible miss" if check["visual_gap"] else "Color exclusion"
        if check.get("issues"):
            reason = " / ".join(check["issues"])
        labels.append(f"{check['id']}  {_ms(check['start_ms'])}  {reason}")
        times.append(Fraction(check["time_exact"]))

    grab = frames_mod.grab_frames_pts if language == "en" or (meta or {}).get("mode") == "accurate" else frames_mod.grab_frames
    made = grab(
        video, times, str(fdir),
        y0=y0 if y0 else None, y1=y1 if y1 else None, scale=width,
    )
    log(f"  已抽帧 {len(made)}/{len(times)}")
    if len(made) != len(times):
        return {"ok": False, "error": "Incomplete review pack: at least one screenshot failed"}
    if visual:
        evidence = json.loads((root / "frames.json").read_text(encoding="utf-8"))
        for i, check in enumerate(checks, len(entries)):
            if evidence[i]["frame"] != check["frame"]:
                raise RuntimeError(f"Wrong review frame for {check['id']}")
            check["screenshot"] = made[i]
        for i, segment in enumerate(visual["segments"]):
            segment["entry"] = i + 1
            segment["screenshot"] = made[i]
        if "verification" in visual:
            from . import evidence as details
            details.sheets(video, visual, root, sheet_width)
            log(f"  Boundary evidence sheets={len(times)} -> {root / 'evidence'}")
        (root / "visual.json").write_text(json.dumps(visual, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"  Additional visual checks={len(checks)} -> {root / 'visual.json'}")

    sheets = []
    if made:
        labels_for_sheets = labels[: len(made)]
        # 标签里带字幕原文，必须用有 CJK 字形的字体，否则中文变豆腐块。
        # 优先用引擎自带的思源黑体。
        font_path = engine_dir(workdir) / "backend" / "tools" / "NotoSansCJK-Bold.otf"
        sheets = frames_mod.contact_sheets(
            made, str(sdir), per_sheet=per_sheet, labels=labels_for_sheets,
            width=sheet_width, font_path=str(font_path) if font_path.exists() else None,
        )
        log(f"  生成总览图 {len(sheets)} 张 -> {sdir}")

    tsv = root / "entries.tsv"
    with open(tsv, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(("index", "start", "start_ms", "end_ms", "chinese", "english", "frame", "lines_json"))
        for i, ts, s, e, z, n in rows:
            writer.writerow((i, ts, s, e, z, n, made[i-1], json.dumps(entries[i-1].lines, ensure_ascii=False)))

    shutil.copyfile(srt, root / "original.srt")

    prompt_path = root / "PROMPT.md"
    tpl = _prompt_template(prompts_dir, language) if prompts_dir else None
    if tpl:
        text = tpl
        repl = {
            "{{VIDEO}}": os.path.abspath(video),
            "{{SRT}}": os.path.abspath(srt),
            "{{ENTRIES_TSV}}": str(tsv),
            "{{FRAMES_DIR}}": str(fdir),
            "{{SHEETS_DIR}}": str(sdir),
            "{{OUT_SRT}}": str(root / f"{name}.reviewed.srt"),
            "{{ENTRY_COUNT}}": str(len(entries)),
            "{{FRAME_AT}}": f"{at:g}",
            "{{YZERO}}": str(y0 or 0),
            "{{YONE}}": str(y1 or 0),
        }
        for k, v in repl.items():
            text = text.replace(k, v)
        if visual:
            text += f"""

## Required visual cross-checks

Read `visual.json` in this pack. Verify every draft entry and **all
{len(checks)} additional C-numbered checks** on the contact sheets. Record every
check ID and its disposition in your report, including rejected scene text.
Each check has a source screenshot, frame range and half-open times. A color
exclusion can hide a real subtitle or a second line. A visual gap means that
the visual search or pixel check found a candidate without text. Inspect the original
pixels and the adjacent frames at each suspected boundary before restoring
anything. Preserve genuine one-frame cues. Reconcile overlaps with existing
entries and keep exact display times. Report any unresolved boundaries.

Compare each segment with its spacing votes and any cleaned OCR disagreement.
The image is authoritative. Never copy a vote, an excluded reading or a cleaned
reading without visible evidence. VideoSubFinder times are approximate search
hints only. Use source frame PTS for timing. No checks are needed for frames
outside these entries and candidates unless resolving an ambiguity.
"""
            if "verification" in visual:
                text += """

## Independent checks and OCR evidence

For each numbered entry and each C-numbered check, inspect its corresponding
`evidence_sheet` in the evidence directory. E numbers match the SRT entries.
The first and last cells for the cue are inclusive. Compare them with the
preceding and following frames. The frame labels are zero-based and show
presentation time in milliseconds. Use the first changed or absent frame's
time as the exclusive end. Empty panels indicate the movie boundary or
too few stable frames for a median. No additional frame-by-frame viewing is required.

Read the issues, readings and disagreements in visual.json. A pixel alert
can indicate an omitted line, a false split, a timing offset or moving scenery.
Check the source before deciding. Never treat engine votes, median composites
or processed variants as proof. Verify individual punctuation and line breaks
on the original frame, including cases where multiple engines agree. Document
every decision and unresolved issue. Never guess or rewrite dialogue.
"""
        prompt_path.write_text(text, encoding="utf-8")
        log(f"  已生成提示词 -> {prompt_path}")
    else:
        prompt_path.write_text(
            "# 校对提示词缺失\n\n"
            f"没有找到 `prompts/{PROMPT_TEMPLATE_NAME}`。请把下面的材料交给 AI 逐条校对：\n\n"
            f"- 视频：`{os.path.abspath(video)}`\n"
            f"- 原始字幕：`{os.path.abspath(srt)}`\n"
            f"- 逐条对照表：`{tsv}`\n"
            f"- 单条画面帧：`{fdir}`\n"
            f"- 带编号总览图：`{sdir}`\n"
            f"- 输出到：`{root / (name + '.reviewed.srt')}`\n",
            encoding="utf-8",
        )

    return {
        "ok": True, "root": str(root), "frames": len(made),
        "sheets": sheets, "tsv": str(tsv), "prompt": str(prompt_path),
        "entries": len(entries), "out_srt": str(root / f"{name}.reviewed.srt"),
    }


def _ms(ms: int) -> str:
    return "%02d:%02d:%02d.%03d" % (
        ms // 3600000, (ms // 60000) % 60, (ms // 1000) % 60, ms % 1000
    )


def _short(e: Entry, n: int = 26) -> str:
    z, en = split_zh_en(e.lines)
    s = (z or en).replace("\n", " / ")
    return s[:n] + ("…" if len(s) > n else "")
