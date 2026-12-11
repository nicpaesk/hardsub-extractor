#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""hardsub 命令行入口。

命令一览见 docs/CLI.md。这个文件只做参数解析与输出编排，
真正的逻辑都在 hardsublib/ 里。
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hardsublib import extract as extract_mod  # noqa: E402
from hardsublib import review as review_mod  # noqa: E402
from hardsublib import agent_cli, srtkit, engine, video  # noqa: E402
from hardsublib.paths import (  # noqa: E402
    DEFAULT_WORKDIR,
    PathPolicyError,
    check_workdir,
    describe_layout,
    ensure_dirs,
    engine_dir,
    venv_python,
)

REPO_ROOT = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROMPTS_DIR = REPO_ROOT / "prompts"


def _workdir(args) -> Path:
    raw = getattr(args, "workdir", None) or os.environ.get("HARDSUB_WORKDIR") or DEFAULT_WORKDIR
    return check_workdir(raw)


def _log(msg: str) -> None:
    print(msg, flush=True)


def _require_ready(workdir: Path) -> bool:
    if not engine.is_ready(workdir):
        _log("工作区尚未初始化。请先运行：hardsub setup")
        _log(describe_layout(workdir))
        return False
    return True


# --------------------------------------------------------------------------- #
# setup
# --------------------------------------------------------------------------- #

def cmd_setup(args) -> int:
    workdir = _workdir(args)
    if args.tesseract and not args.deep:
        _log("Use setup --deep --tesseract for the optional third reader.")
        return 2
    if args.deep and sys.platform != "darwin":
        _log("Deep refinement requires macOS.")
        return 2
    _log(f"工作目录：{workdir}")
    ensure_dirs(workdir)

    if not args.skip_deps:
        py, ver = (args.python, None) if args.python else engine.find_python()
        if py is None:
            _log("找不到可用的 Python 3.12+。已尝试：")
            for t in ver.split("; "):
                _log(f"  - {t}")
            _log("")
            _log("请安装 Python 3.12 或更高版本，然后用 --python 指定，例如：")
            _log('  hardsub setup --python "C:\\Python312\\python.exe"')
            return 2
        ok, ver = engine._run_python_version(py)
        _log(f"使用 Python：{py}（{ver}）")
        if not ok:
            _log(f"这个解释器不可用或版本低于 3.12：{py} → {ver}")
            _log('请用 --python 指定，例如 --python "C:\\Python312\\python.exe"')
            return 2

    missing = any(not (engine_dir(workdir) / name).is_file() for name, _ in engine.platform_manifest())
    if args.force or missing:
        _log("[1/4] 获取 OCR 引擎…")
        got, failed = engine.fetch_manifest(workdir, ref=args.engine_version, log=_log)
        if failed:
            _log(f"  文件下载失败较多（{failed} 个），改用 git clone 兜底…")
            if not engine.git_clone(workdir, ref=args.engine_version, log=_log):
                _log("git clone 也失败了。请检查网络后重试。")
                return 3
        _log(f"  完成：成功 {got} 个，失败 {failed} 个")
    else:
        _log("[1/4] 引擎已存在，跳过下载（--force 可重下）")

    _log("[2/4] 修补引擎代码…")
    if not engine.patch_main(workdir, log=_log):
        return 3
    engine.patch_accurate(workdir, log=_log)

    _log("[3/4] 准备 Python 环境…")
    py = venv_python(workdir)
    if args.skip_deps:
        _log("  --skip-deps：跳过依赖安装")
    else:
        if not py.exists():
            pycmd, pyver = (args.python, None) if args.python else engine.find_python()
            if pycmd is None:
                _log("找不到可用的 Python 3.12+：")
                for t in pyver.split("; "):
                    _log(f"  - {t}")
                return 4
            created = engine.create_venv(pycmd, workdir, log=_log)
            if not created:
                return 4
            py = created
        else:
            _log(f"  复用已有虚拟环境：{py}")
        if not engine.install_deps(py, workdir, pip_index=args.pip_index, log=_log):
            return 5

    if args.deep:
        from hardsublib.readers import install
        install(py, workdir, args.pip_index, args.skip_deps, tesseract=args.tesseract)
    _log("[4/4] 写入配置并自检…")
    engine.write_config(workdir, language=args.lang, mode=args.mode, log=_log)
    if not py.exists():
        _log("  虚拟环境不存在，跳过自检。请重跑 `hardsub setup`（不要加 --skip-deps）。")
        return 0
    if not engine.smoke_test(workdir, log=_log):
        return 6

    _log("")
    _log("初始化完成。")
    _log(describe_layout(workdir))
    _log("")
    _log("下一步：")
    _log(f'  hardsub probe  "<video>"')
    _log(f'  hardsub extract "<video>" --auto-area')
    _log(f'  hardsub review --video "<video>" --srt "<video>.srt"')
    return 0


# --------------------------------------------------------------------------- #
# probe / area
# --------------------------------------------------------------------------- #

def _has_video(path) -> bool:
    if Path(path).is_file():
        return True
    _log(f"Video file not found: {path}")
    if sys.platform == "darwin":
        _log("Select the actual file with ./scripts/hardsub.sh movie or supply its full path.")
    return False


def cmd_probe(args) -> int:
    rc = 0
    for v in args.videos:
        if not _has_video(v):
            rc = 1
            continue
        try:
            info = video.probe(v)
        except Exception as exc:  # noqa: BLE001
            _log(f"[错误] {v}: {exc}")
            rc = 1
            continue
        _log(video.format_report(info))
        if not _ascii_ok(v):
            _log("注意        : 路径含非 ASCII 字符或空格，extract 时会自动复制到 ASCII 工作区")
        _log("")
    return rc


def _ascii_ok(p: str) -> bool:
    a = os.path.abspath(p)
    try:
        a.encode("ascii")
        return " " not in a
    except UnicodeEncodeError:
        return False


def cmd_area(args) -> int:
    from hardsublib import area as area_mod

    workdir = _workdir(args)
    if not _require_ready(workdir):
        return 1
    r = area_mod.measure(
        workdir, args.video, samples=args.samples, save_frames=args.save_frames, timeout=args.timeout
    )
    _log(area_mod.format_result(r))
    if args.json:
        import json

        Path(args.json).write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
        _log(f"\n已写入 {args.json}")
    return 0 if r.get("ok") else 1


# --------------------------------------------------------------------------- #
# extract
# --------------------------------------------------------------------------- #

def cmd_extract(args) -> int:
    workdir = _workdir(args)
    if not _require_ready(workdir):
        return 1
    ensure_dirs(workdir)

    area = extract_mod.parse_area(args.area) if args.area else None
    frac = args.area_frac
    if area and frac:
        _log("--area 与 --area-frac 只能用一个")
        return 2

    rc = 0
    results = []
    for v in args.videos:
        if not _has_video(v):
            rc = 1
            continue
        a = area
        if frac:
            info = video.probe(v)
            w, h = info.size
            if not w or not h:
                _log(f"[错误] 读不到 {v} 的分辨率")
                rc = 1
                continue
            a = extract_mod.area_from_frac(args.area_frac, w, h)
        r = extract_mod.extract_one(
            workdir, v, area=a, out_dir=args.out, language=args.lang, mode=args.mode,
            timeout=args.timeout, force=args.force, auto_area=args.auto_area,
            samples=args.samples, log=_log, stall_timeout=args.stall_timeout,
        )
        results.append(r)
        if not r.get("ok"):
            rc = 1
            _log(f"[失败] {r.get('name')}: {r.get('error')}")
            if r.get("log"):
                _log("--- 引擎日志尾部 ---")
                _log(r["log"][-1500:])
        _log("")

    ok = [r for r in results if r.get("ok")]
    _log(f"完成 {len(ok)}/{len(args.videos)}")
    for r in results:
        if r.get("ok"):
            _log(f"  {r['name']}: {r.get('srt')}")
    if ok:
        _log("")
        _log("Required next step: visually verify every subtitle occurrence using a review pack.")
        _log(f'  hardsub review --video "{args.videos[0]}" --srt "{ok[0].get("srt")}"')
    return rc


# --------------------------------------------------------------------------- #
# review / split / lint
# --------------------------------------------------------------------------- #

def cmd_refine(args) -> int:
    workdir = _workdir(args)
    from hardsublib.readers import ENGINES
    names = [name.strip() for name in args.engines.split(",")] if args.engines is not None else None
    if names and (set(names) - set(ENGINES) or len(set(names)) != len(names)):
        _log(f"Choose each engine at most once from {', '.join(ENGINES)}")
        return 2
    if not args.deep and (args.engines or not args.fill):
        _log("Use --fill for standard refinement. Use --deep for automatic colors and --engines.")
        return 2
    if not _has_video(args.video):
        return 1
    srt = Path(args.srt)
    for path in (srt, srt.with_suffix(".accuracy.json"), srt.with_suffix(".frames.jsonl"),
                 srt.with_suffix(".hardsub.json")):
        if not path.is_file():
            _log(f"Missing extraction input: {path}. Complete English Accurate extraction first.")
            return 1
    if sys.platform != "darwin" or not _require_ready(workdir):
        _log("Refine requires the macOS installation with VideoSubFinder. Run setup on the Mac.")
        return 2
    if args.stall_timeout < 0:
        _log("--stall-timeout must be nonnegative")
        return 2
    ensure_dirs(workdir)
    opts = dict(workdir=str(workdir), video=os.path.abspath(args.video),
                srt=os.path.abspath(args.srt), fills=args.fill or [], outline=args.outline,
                deep=args.deep, engines=names,
                tolerance=args.tolerance, clean_ocr=args.clean_ocr, force=args.force)
    # Concurrent jobs can have the same basename. The stall watchdog reads
    # this log, so each process must observe only its own worker's progress.
    log_path = workdir / f"refine-{Path(args.srt).stem}-{os.getpid()}.log"
    _log(f"[refine] no-progress watchdog={args.stall_timeout}s log={log_path}")
    command = [str(venv_python(workdir)), "-m", "hardsublib.visual", json.dumps(opts)]
    rc, tail = extract_mod.run_watched(workdir, command, workdir, log_path, 0,
                                       args.stall_timeout, _log)
    if rc:
        _log(f"Refine failed. See {log_path}\n{tail}")
        return 1
    return 0


def cmd_review(args) -> int:
    if not _has_video(args.video):
        return 1
    if not Path(args.srt).is_file():
        _log(f"Subtitle file not found: {args.srt}. Check the preceding command before review.")
        return 1
    workdir = _workdir(args)
    ensure_dirs(workdir)
    y_range = None
    if args.y:
        parts = args.y.replace(",", " ").split()
        if len(parts) == 2:
            y_range = (int(parts[0]), int(parts[1]))
    r = review_mod.build(
        workdir, args.video, args.srt, out_dir=args.out, at=args.at,
        per_sheet=args.per_sheet, width=args.width, sheet_width=args.sheet_width,
        pad=args.pad, prompts_dir=PROMPTS_DIR, y_range=y_range, log=_log, language=args.lang,
    )
    if not r.get("ok"):
        _log(f"[失败] {r.get('error')}")
        return 1
    _log("")
    _log("校对包已生成：")
    _log(f"  目录      : {r['root']}")
    _log(f"  条目数    : {r['entries']}")
    _log(f"  画面帧    : {r['frames']} 个 -> {os.path.join(r['root'], 'frames')}")
    _log(f"  总览图    : {len(r['sheets'])} 张 -> {os.path.join(r['root'], 'sheets')}")
    if "transcription" in r:
        _log(f"  Blind transcription (entries={r['entries']} checks={r['checks']}) -> {r['transcription']}")
    else:
        _log(f"  对照表    : {r['tsv']}")
    _log(f"  提示词    : {r['prompt']}")
    _log(f"  校对后输出: {r['out_srt']}")
    _log("")
    _log("For manual review, follow PROMPT.md and verify every occurrence against its screenshot.")
    return 0


def _choose_movie() -> str | None:
    """Get a literal POSIX path without shell parsing. Cancellation is a clean exit."""
    script = """
        try
            return POSIX path of (choose file with prompt "Select a movie with burned-in English subtitles")
        on error number -128
            return ""
        end try
    """
    result = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True)
    if result.returncode:
        raise OSError(f"Could not open the macOS file picker. {result.stderr.strip()}")
    return result.stdout.removesuffix("\n") or None


def _run_movie_step(*argv) -> int:
    """Reuse the same command handlers, options and failure codes as individual runs."""
    return main([str(arg) for arg in argv])


def _reviewer(args):
    reviewer = agent_cli.Reviewer(args.agent, args.model, args.agent_timeout, reasoning=args.reasoning)
    _log(f"[ai-review] {args.agent} requested model={reviewer.identity['model']} "
         f"reasoning={reviewer.identity['reasoning']}. "
         "Selected screenshots and dialogue may be sent to its configured provider.")
    return reviewer


def _auto_review(args, pack, checked=None):
    from hardsublib import agent_review
    if not checked and args.model is None:
        saved = agent_review.saved_options(pack, args.agent)
        if saved:
            args.model = saved.get("model")
            if args.reasoning is None:
                args.reasoning = saved.get("reasoning")
    reviewer = checked or _reviewer(args)
    command = ["./scripts/hardsub.sh", "ai-review", "--pack", str(Path(pack).resolve()),
               "--agent", args.agent, "--batch-size", str(args.batch_size),
               "--agent-timeout", str(args.agent_timeout), "--workdir", str(_workdir(args))]
    if args.model:
        command.extend(["--model", args.model])
    if args.reasoning:
        command.extend(["--reasoning", args.reasoning])
    if args.review_mode:
        command.extend(["--review-mode", args.review_mode])
    _log(f"[ai-review] Resume without repeating OCR with {shlex.join(command)}")
    try:
        agent_review.run(pack, reviewer, args.batch_size, _run_movie_step,
                         log=_log, checked=checked is not None, review_mode=args.review_mode)
    except (agent_cli.AgentError, ValueError, OSError, KeyboardInterrupt):
        _log(f"[ai-review] Stopped. Resume command: {shlex.join(command)}")
        raise
    return 0


def cmd_ai_review(args):
    if args.check:
        _reviewer(args).check()
        _log("[ai-review] Image check passed.")
        return 0
    return _auto_review(args, args.pack)


def cmd_movie(args) -> int:
    if not args.agent and (args.model is not None or args.reasoning is not None or args.resume or args.review_mode):
        _log("Choose an AI reviewer to use --model, --reasoning, --resume or --review-mode.")
        return 2
    workdir = _workdir(args)
    if sys.platform != "darwin":
        _log("The movie launcher uses macOS deep refinement.")
        return 2
    selected = args.video or _choose_movie()
    if not selected:
        _log("Selection cancelled. No extraction started.")
        return 0
    movie = Path(selected).expanduser().absolute()
    if not _has_video(movie):
        return 1
    info = video.probe(str(movie))
    _log(video.format_report(info))
    if not all(info.size):
        _log("Could not read the video dimensions. Check that the selected file is a playable movie.")
        return 1
    if info.text_subtitles:
        _log("Text subtitle tracks found. Check the desired language before using OCR.")
        return 1
    output = Path.cwd() / "output"
    draft = output / f"{movie.stem}.srt"
    pack = Path.cwd() / "review" / f"{movie.stem}.deep"
    if args.resume:
        manifest = pack / "blind-manifest.json"
        if not manifest.is_file() or Path(json.loads(manifest.read_text())["source"]["video"]) != movie.resolve():
            _log(f"No matching review pack for this movie at {pack}.")
            return 1
        return _auto_review(args, pack)
    if pack.exists() and (not pack.is_dir() or any(pack.iterdir())):
        _log(f"Existing review work at {pack}. Use a fresh output directory with the individual commands.")
        return 1
    if draft.with_suffix(".visual.srt").exists() or draft.with_suffix(".visual.json").exists():
        _log(f"Visual output already exists for {movie.stem}. Check the existing results before rerunning.")
        return 1
    reviewer = None
    if args.agent:
        reviewer = _reviewer(args)
        _log("[ai-review] Checking CLI authentication and vision on a generated image before OCR.")
        reviewer.check()
    engines = ["--engines", "paddle,vision,tesseract"] if args.tesseract else []
    steps = [
        ("extract", str(movie), "--lang", "en", "--mode", "accurate", "--area-frac", "0 1 0 1", "--out", output),
        ("refine", "--video", movie, "--srt", draft, "--deep", *engines),
        ("review", "--video", movie, "--srt", draft.with_suffix(".visual.srt"), "--lang", "en", "--out", pack),
    ]
    for step in steps:
        rc = _run_movie_step(*step, "--workdir", workdir)
        if rc:
            _log(f"Stopped at {step[0]} (exit {rc}).")
            return rc
    if reviewer:
        return _auto_review(args, pack, reviewer)
    _log(f"Open this prompt in a fresh Codex conversation: {pack / 'PROMPT.md'}")
    return 0


def cmd_reveal(args) -> int:
    from hardsublib import blind
    result = blind.reveal(args.pack, PROMPTS_DIR)
    _log(f"Compared {result['total']} blind readings. Reinspect {result['recheck']} flagged items.")
    _log(f"Continue the visual review with {result['prompt']}")
    return 0


def cmd_split(args) -> int:
    out = args.out or os.path.dirname(os.path.abspath(args.srt)) or "."
    made = srtkit.split_bilingual(args.srt, out, language=args.lang)
    _log(f"条目 {made['entries']}（中文 {made['zh_entries']} / 英文 {made['en_entries']}）")
    for k in ("zh_srt", "en_srt"):
        _log(f"  {k:14s} {made[k]}")
    _log("")
    _log("提示：连续文本（便于通读与 AI 检查语义）请用 `hardsub proofread`。")
    return 0


def cmd_proofread(args) -> int:
    """把碎片字幕接回连续文本，做机械检查，并生成 AI 语义检查用的提示词。"""
    import json

    from hardsublib import txtkit

    out = args.out or os.path.dirname(os.path.abspath(args.srt)) or "."
    r = txtkit.export_texts(args.srt, out, gap_ms=args.gap_ms, max_para_chars=args.max_para_chars, language=args.lang)
    _log(f"连续文本已导出（{r['entries']} 条 -> 中文 {r['zh_paragraph_count']} 段 / "
         f"英文 {r['en_paragraph_count']} 段）")
    _log("  段落之间用空行分隔；超长段落已在软断点（，、；：等）处切开，方便逐段复核。")
    for k in ("zh_txt", "en_txt", "bilingual_txt"):
        if r.get(k):
            _log(f"  {k:14s} {r[k]}")

    report = txtkit.lint_text(r["zh"], r["en"], language=args.lang)
    findings = txtkit.format_lint(report)
    _log("")
    _log("机械层面检查：")
    _log(findings)

    json_out = args.json or os.path.join(out, "PROOFREAD.json")
    Path(json_out).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    tpl_path = PROMPTS_DIR / ("02-proofread-en.md" if args.lang == "en" else "02-proofread-txt.md")
    prompt_out = Path(args.prompt_out) if args.prompt_out else Path(out) / "PROOFREAD.md"
    if tpl_path.exists():
        text = tpl_path.read_text(encoding="utf-8")
        # 占位符命名与 prompts/02-proofread-txt.md 的契约保持一致
        for k, v in {
            "{{SRT}}": os.path.abspath(args.srt),
            "{{ZH_TXT}}": r["zh_txt"],
            "{{EN_TXT}}": r["en_txt"],
            "{{GAP_MS}}": str(args.gap_ms),
            "{{PARA_COUNT_ZH}}": str(r["zh_paragraph_count"]),
            "{{PARA_COUNT_EN}}": str(r["en_paragraph_count"]),
            "{{MECH_FINDINGS}}": findings,
            "{{OUT_MD}}": str(prompt_out.with_name(
                os.path.splitext(os.path.basename(args.srt))[0] + ".proofread.md")),
            "{{OUT_JSON}}": str(json_out),
        }.items():
            text = text.replace(k, v)
        prompt_out.write_text(text, encoding="utf-8")
        _log(f"\n语义检查提示词 -> {prompt_out}")
        _log(f"机械检查结果   -> {json_out}")
    else:
        _log(f"\n未找到 {tpl_path}，跳过提示词生成。")

    _log("")
    _log("注意：机械检查只覆盖标点、粘连、重复这类可确定的问题；")
    _log("语义是否严密、是否与画面一致，需要 AI 通读或看图校对。")
    total = report["zh_stats"].get("issues", 0) + report["en_stats"].get("issues", 0)
    return 1 if total and args.fail_on_issue else 0


def cmd_lint(args) -> int:
    r = srtkit.lint_srt_report(args.srt, language=args.lang)
    problems, notes = r["problems"], r["notes"]
    if args.json:
        import json

        Path(args.json).write_text(
            json.dumps({"srt": args.srt, "entries": r["entries"],
                        "problems": problems, "notes": notes},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    _log(f"{args.srt}（{r['entries']} 条）")
    if not problems and not notes:
        _log("通过：没有发现结构性问题，也没有启发式提示。")
        return 0

    if problems:
        _log(f"\n结构性问题 {len(problems)} 个（基本可以确定是错的）：")
        for p in problems[: args.max_show]:
            _log(f"  ✗ {p}")
        if len(problems) > args.max_show:
            _log(f"  ... 另有 {len(problems) - args.max_show} 个（--max-show 调整）")
    if notes:
        _log(f"\n启发式提示 {len(notes)} 条（需要人/看图判断，不一定是错的）：")
        _log("  说明：硬字幕的句子天然跨多条，行尾不断句是常态；引号也可能跨条开合。")
        for n in notes[: args.max_show]:
            _log(f"  · {n}")
        if len(notes) > args.max_show:
            _log(f"  ... 另有 {len(notes) - args.max_show} 条（--max-show 调整）")

    if problems:
        _log("")
        _log("提示：结构性问题可先修；画面污染的最终判定仍需看图校对：")
        _log("      hardsub review --video <video> --srt <srt>")
    return 1 if problems else 0


# --------------------------------------------------------------------------- #
# 参数解析
# --------------------------------------------------------------------------- #

def _add_reviewer(sp, required=False):
    agents = sp.add_mutually_exclusive_group(required=required)
    agents.add_argument("--agent", choices=tuple(agent_cli.PROGRAMS), help="Use one installed vision-capable CLI")
    for provider, binary in agent_cli.PROGRAMS.items():
        flags = ["--" + provider]
        if provider == "claude":
            flags.append("--claude-code")
        agents.add_argument(*flags, action="store_const", const=provider, dest="agent",
                            help=f"Run {binary} for automatic English review")
    sp.add_argument("--model", help="Model accepted by the selected CLI, e.g. provider/model for OpenCode")
    sp.add_argument("--reasoning", "--reasoning-effort", "--effort", metavar="LEVEL",
                    help="Model-specific effort (e.g. low, medium, high, xhigh) or OpenCode variant. "
                         "Use default for the client's own setting.")
    sp.add_argument("--review-mode", choices=("selective", "exhaustive"),
                    help="Which screenshots to send to AI (default: selective, resume keeps the saved mode)")
    sp.add_argument("--batch-size", type=int, choices=range(1, 9), default=3, help="Occurrence or candidate IDs per visual request")
    sp.add_argument("--agent-timeout", type=int, default=900, help="Seconds per AI request, default 900")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hardsub",
        description="把视频里烧录的硬字幕提取成 SRT，并准备 AI 逐帧校对材料。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="完整文档：docs/CLI.md ｜ 给 AI 的操作规程：AGENTS.md",
    )
    p.add_argument("--version", action="version", version="hardsub 1.0.0")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_workdir(sp):
        sp.add_argument("--workdir", help=f"工作目录（必须纯 ASCII、不含空格，默认 {DEFAULT_WORKDIR}）")

    sp = sub.add_parser("setup", help="一次性初始化：获取并修补引擎、建虚拟环境、装依赖")
    add_workdir(sp)
    sp.add_argument("--python", help="用于创建虚拟环境的解释器（需 3.12+）")
    sp.add_argument("--skip-deps", action="store_true", help="只下载与打补丁，不装依赖")
    sp.add_argument("--deep", action="store_true", help="Install Apple Vision for deep refinement")
    sp.add_argument("--tesseract", action="store_true", help="Also install optional Tesseract with --deep")
    sp.add_argument("--engine-version", default=engine.DEFAULT_REF, help="引擎分支/标签/提交")
    sp.add_argument("--pip-index", default=os.environ.get("HARDSUB_PIP_INDEX"),
                    help="pip 镜像源，例如 https://pypi.tuna.tsinghua.edu.cn/simple")
    sp.add_argument("--lang", default="ch", help="默认识别语言（写入配置）")
    sp.add_argument("--mode", default="fast", choices=["fast", "auto", "accurate"])
    sp.add_argument("--force", action="store_true", help="强制重新下载引擎")
    sp.set_defaults(func=cmd_setup)

    sp = sub.add_parser("movie", help="Select a movie on macOS and prepare a blind English review pack")
    add_workdir(sp)
    sp.add_argument("video", nargs="?", help="Omit to open the macOS file picker")
    sp.add_argument("--tesseract", action="store_true", help="Add optional Tesseract to PaddleOCR and Vision")
    _add_reviewer(sp)
    sp.add_argument("--resume", action="store_true", help="Continue AI review from the selected movie's pack")
    sp.set_defaults(func=cmd_movie)

    sp = sub.add_parser("ai-review", help="Start or resume automatic English review without repeating OCR")
    add_workdir(sp)
    _add_reviewer(sp, required=True)
    job = sp.add_mutually_exclusive_group(required=True)
    job.add_argument("--pack", help="Path to a blind English review pack")
    job.add_argument("--check", action="store_true", help="Check authentication and image input on a synthetic code")
    sp.set_defaults(func=cmd_ai_review)

    sp = sub.add_parser("probe", help="探测视频：分辨率/帧率/时长/是否已带字幕轨")
    sp.add_argument("videos", nargs="+")
    sp.set_defaults(func=cmd_probe)

    sp = sub.add_parser("area", help="自动测量画面里的字幕带")
    add_workdir(sp)
    sp.add_argument("--video", required=True)
    sp.add_argument("--samples", type=int, default=8)
    sp.add_argument("--save-frames", help="把采样帧存下来，便于人工确认")
    sp.add_argument("--timeout", type=int, default=1800)
    sp.add_argument("--json")
    sp.set_defaults(func=cmd_area)

    sp = sub.add_parser("extract", help="提取硬字幕")
    add_workdir(sp)
    sp.add_argument("videos", nargs="+")
    sp.add_argument("--area", help='绝对像素区域，例如 "445 544 0 960"')
    sp.add_argument("--area-frac", help='按比例指定区域，例如 "0.82 1.0 0 1"')
    sp.add_argument("--auto-area", action="store_true", help="先自动测量字幕带再提取")
    sp.add_argument("--samples", type=int, default=8, help="--auto-area 的采样帧数")
    sp.add_argument("--out", help="输出目录（默认与视频同目录）")
    sp.add_argument("--lang", default="ch", help="识别语言，ch = 简体中文+中英双语")
    sp.add_argument("--mode", default="fast", choices=["fast", "auto", "accurate"])
    sp.add_argument("--timeout", type=int, default=None, help="Total seconds: Accurate default 0 (unlimited); Fast/Auto 1800")
    sp.add_argument("--stall-timeout", type=int, default=900, help="Kill process tree after this many seconds without log progress; 0 disables")
    sp.add_argument("--force", action="store_true", help="已存在 SRT 也重跑")
    sp.set_defaults(func=cmd_extract)

    from hardsublib.visual import color
    sp = sub.add_parser("refine", help="Cross-check English Accurate OCR with local macOS VideoSubFinder")
    add_workdir(sp)
    sp.add_argument("--video", required=True)
    sp.add_argument("--srt", required=True, help="Original Accurate SRT with its audit files")
    sp.add_argument("--deep", action="store_true", help="Automatic styles, pixel audit and parallel OCR")
    sp.add_argument("--engines", help="Deep OCR list (default paddle,vision). Add ,tesseract for advisory readings")
    sp.add_argument("--fill", action="append", type=color,
                    help="Subtitle color as RRGGBB, R,G,B or quoted VSF RGB. Repeat for more colors.")
    sp.add_argument("--outline", type=color, help="Optional shared outline color in the same format")
    sp.add_argument("--tolerance", type=int, default=32, help="Per-channel mask tolerance, 0 to 255")
    sp.add_argument("--clean-ocr", action="store_true", help="Also OCR cleaned images for review")
    sp.add_argument("--force", action="store_true", help="Replace the generated visual draft and report")
    sp.add_argument("--stall-timeout", type=int, default=900, help="Seconds without progress, 0 disables")
    sp.set_defaults(func=cmd_refine)

    sp = sub.add_parser("review", help="生成 AI 校对包（逐条抽帧 + 总览图 + 提示词）")
    add_workdir(sp)
    sp.add_argument("--lang", choices=["en", "ch"], default=None, help="Review language; inferred from extraction metadata when omitted")
    sp.add_argument("--video", required=True)
    sp.add_argument("--srt", required=True)
    sp.add_argument("--out", help="输出目录（默认 <workdir>/review/<name>）")
    sp.add_argument("--at", type=float, default=0.8,
                    help="在条目内的取帧位置，0.8 = 条目 80%% 处（滚动字卡后段更干净）")
    sp.add_argument("--per-sheet", type=int, default=8, help="每张总览图包含几条（默认 8）")
    sp.add_argument("--width", type=int, default=2, help="放大倍数（小字号汉字建议 2~3）")
    sp.add_argument("--sheet-width", type=int, default=1280,
                    help="总览图宽度像素（默认 1280；太大模型会缩放，反而看不清）")
    sp.add_argument("--pad", type=int, default=6, help="字幕带上方额外保留的像素")
    sp.add_argument("--y", help='只截取纵向范围，例如 "400,544"（默认画面底部 1/3）')
    sp.set_defaults(func=cmd_review)

    sp = sub.add_parser("reveal", help="Compare completed English blind transcriptions with OCR")
    add_workdir(sp)
    sp.add_argument("--pack", required=True, help="English review directory containing transcription.json")
    sp.set_defaults(func=cmd_reveal)

    sp = sub.add_parser("split", help="把中英双语 SRT 拆成 zh/en 两套 SRT")
    sp.add_argument("--lang", choices=["en", "ch"], default=None)
    sp.add_argument("srt")
    sp.add_argument("--out")
    sp.set_defaults(func=cmd_split)

    sp = sub.add_parser(
        "proofread",
        help="把碎片字幕接回连续文本，做机械检查，并生成 AI 语义检查提示词",
    )
    sp.add_argument("srt")
    sp.add_argument("--out", help="输出目录（默认与 SRT 同目录）")
    sp.add_argument("--gap-ms", type=int, default=1200,
                    help="相邻条目间隔超过该毫秒数就断段（默认 1200）")
    sp.add_argument("--lang", choices=["en", "ch"], default=None)
    sp.add_argument("--max-para-chars", type=int, default=240,
                    help="段落长度上限，超长会在软断点处切开（默认 240 字）")
    sp.add_argument("--json", help="把机械检查结果写成 JSON")
    sp.add_argument("--prompt-out", help="提示词输出路径（默认 <out>/PROOFREAD.md）")
    sp.add_argument("--fail-on-issue", action="store_true",
                    help="发现机械问题时以退出码 1 结束（便于 CI 卡口）")
    sp.set_defaults(func=cmd_proofread)

    sp = sub.add_parser("lint", help="校验 SRT 结构与语言规范性")
    sp.add_argument("--lang", choices=["en", "ch"], default=None)
    sp.add_argument("srt")
    sp.add_argument("--json")
    sp.add_argument("--max-show", type=int, default=30)
    sp.add_argument("--strict", action="store_true")
    sp.set_defaults(func=cmd_lint)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except PathPolicyError as exc:
        print(f"[路径不合规] {exc}", file=sys.stderr)
        return 2
    except agent_cli.AgentError as exc:
        print(f"AI review stopped: {exc}", file=sys.stderr)
        return 1
    except (ValueError, OSError) as exc:
        if args.func not in (cmd_movie, cmd_review, cmd_reveal, cmd_ai_review):
            raise
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
