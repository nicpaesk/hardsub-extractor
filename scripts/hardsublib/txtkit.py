# -*- coding: utf-8 -*-
"""TXT 导出 + 「语句通畅性 / 逻辑严密性」确定性检查（纯标准库）。

为什么需要它
------------
SRT 是按「一条字幕一次出现」切的，一句话常常被切成好几条，直接读很碎。
把它们**按时间顺序接回连续文本**之后，才能做两件有价值的事：

1. **人读**：得到一篇能顺畅读完的中文稿 / 英文稿，便于通读校对；
2. **AI 读**：把连续文本交给大模型检查「语句是否通畅、逻辑是否严密」，
   比逐条看 SRT 高效得多——模型能看到完整上下文，而不是碎片。

本模块负责第 1 件，以及**机械层面**的自动检查（标点、粘连、重复、断句）。
语义层面的检查交给 AI，提示词见 ``prompts/`` 目录。
"""
from __future__ import annotations

import os
import re

from . import srtkit
from .srtkit import CJK_RE, LATIN_RE

# 相邻两条字幕间隔超过这个毫秒数，就认为进入了新段落
DEFAULT_GAP_MS = 1200

# 中文句末标点（用于判断是否该断段/是否缺标点）
_ZH_END = "。！？…"
_EN_END = ".!?…"


def _join_cjk(parts: list[str]) -> str:
    """中文片段拼接：直接相连，但避免把标点挤在一起。"""
    out = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if out and (p[0] in "，。！？、；：”）】》" or out[-1] in "（“【《"):
            out += p
        else:
            out += p
    return out


def _join_latin(parts: list[str]) -> str:
    """英文片段拼接：用空格相连，遇到标点做基本清理。"""
    out = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if not out:
            out = p
        elif p[0] in ",.!?;:)]}":
            out += p
        else:
            out += " " + p
    return re.sub(r"\s{2,}", " ", out).strip()


def _cap_paragraph(text: str, max_chars: int, is_cjk: bool) -> list[str]:
    """把过长的段落切开。

    为什么需要：这类中文文化短片**几乎不带句末标点**（可能全片只有一个「！」），
    按标点断段会把整片并成一大段（实测 842 字），通读和复核都没法进行。
    所以对超长段落做「软断点」切分：优先切在 `，、；：,;:` 之后，
    英文再优先切在空格处，实在找不到就硬切。切点保留标点，不改动任何字符。
    """
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    soft = "，、；：,;:）)》」" if is_cjk else ",;:)]}\""
    strong = "。！？…!?." if not is_cjk else "。！？…"
    out: list[str] = []
    rest = text
    while len(rest) > max_chars:
        window = rest[: max_chars + 1]
        cut = -1
        for marks in (strong, soft):
            for i in range(len(window) - 1, 0, -1):
                if window[i] in marks:
                    cut = i + 1
                    break
            if cut > max_chars // 3:
                break
            cut = -1
        if cut <= 0:
            if not is_cjk:
                sp = rest.rfind(" ", 0, max_chars + 1)
                cut = sp if sp > max_chars // 3 else max_chars
            else:
                cut = max_chars
        out.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    if rest:
        out.append(rest)
    return out


def build_texts(
    pairs: list[tuple[str, str]],
    durations: list[tuple[int, int]] | None = None,
    gap_ms: int = DEFAULT_GAP_MS,
    max_para_chars: int = 240,
) -> dict:
    """把 ``[(中文行, 英文行), ...]`` 接成连续文本。

    返回 ``{"zh_paragraphs": [...], "en_paragraphs": [...], "zh": str, "en": str}``。

    * 相邻条目文本完全相同时（硬字幕 OCR 的典型产物：一句话横跨多条）
      不重复累积；
    * 两条之间时间间隔超过 ``gap_ms`` 时断段；
    * 段落超过 ``max_para_chars`` 时按软断点切开（见 :func:`_cap_paragraph`），
      否则中文会因为几乎没有句末标点而并成一大段，没法复核。
    """
    zh_paras: list[list[str]] = [[]]
    en_paras: list[list[str]] = [[]]
    last_zh = last_en = None

    for i, (z, n) in enumerate(pairs):
        if durations and i > 0:
            prev_end = durations[i - 1][1]
            start = durations[i][0]
            if start - prev_end > gap_ms:
                if zh_paras[-1]:
                    zh_paras.append([])
                if en_paras[-1]:
                    en_paras.append([])
        z = (z or "").strip()
        n = (n or "").strip()
        if z and z != last_zh:
            zh_paras[-1].append(z)
            last_zh = z
        if n and n != last_en:
            en_paras[-1].append(n)
            last_en = n

    zh_final: list[str] = []
    for p in zh_paras:
        if p:
            zh_final.extend(_cap_paragraph(_join_cjk(p), max_para_chars, True))
    en_final: list[str] = []
    for p in en_paras:
        if p:
            en_final.extend(_cap_paragraph(_join_latin(p), int(max_para_chars * 1.6), False))

    return {
        "zh_paragraphs": zh_final,
        "en_paragraphs": en_final,
        # 段落之间用空行分隔：既方便人通读，也方便 AI 按「第 N 段」精确引用
        "zh": "\n\n".join(zh_final),
        "en": "\n\n".join(en_final),
    }


def export_texts(srt_path: str | os.PathLike, out_dir: str | os.PathLike, base: str | None = None,
                 gap_ms: int = DEFAULT_GAP_MS, max_para_chars: int = 240,
                 language: str | None = None) -> dict:
    """从双语 SRT 导出 ``zh.txt`` / ``en.txt`` / ``bilingual.txt``。

    * ``zh.txt``        —— 仅中文，接成连续段落（段落间空行分隔），可直接通读校对
    * ``en.txt``        —— 仅英文，同上
    * ``bilingual.txt`` —— 逐条中英对照（带 ``[0001]`` 序号，便于定位时间轴）

    连续文本与逐条对照**两种视图都有**，因为两种需求都存在：
    通读语句/逻辑要看连续文本，定位"第几条在什么时间"要看逐条对照。
    """
    entries = srtkit.parse_srt(srt_path)
    out_dir = str(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    if base is None:
        base = os.path.splitext(os.path.basename(str(srt_path)))[0]
        base = re.sub(r"\.(中英双语|bilingual|zh-en)$", "", base)

    pairs = [srtkit.split_zh_en(e.lines, language) for e in entries]
    spans = [(e.start_ms, e.end_ms) for e in entries]
    built = build_texts(pairs, spans, gap_ms, max_para_chars)
    if language == "en":
        # A reading view only. Keep repetitions and punctuation; never feed
        # reformatted prose back into the authoritative multiline SRT.
        paragraphs = []
        parts = []
        for i, e in enumerate(entries):
            if parts and i and e.start_ms - entries[i-1].end_ms > gap_ms:
                paragraphs.append(" ".join(parts))
                parts = []
            parts.append(" ".join(e.lines))
        if parts:
            paragraphs.append(" ".join(parts))
        built = {"zh_paragraphs": [], "en_paragraphs": paragraphs,
                 "zh": "", "en": "\n\n".join(paragraphs)}

    zh_txt = os.path.join(out_dir, f"{base}.zh.txt")
    en_txt = os.path.join(out_dir, f"{base}.en.txt")
    bi_txt = os.path.join(out_dir, f"{base}.bilingual.txt")

    with open(zh_txt, "w", encoding="utf-8", newline="\n") as f:
        f.write(built["zh"] + "\n")
    with open(en_txt, "w", encoding="utf-8", newline="\n") as f:
        f.write(built["en"] + "\n")
    with open(bi_txt, "w", encoding="utf-8", newline="\n") as f:
        for i, (z, n) in enumerate(pairs, 1):
            f.write(f"[{i:04d}] {z or ''}\n")
            f.write(f"       {n or ''}\n\n")

    return {
        "zh_txt": zh_txt,
        "en_txt": en_txt,
        "bilingual_txt": bi_txt,
        "entries": len(entries),
        # 注意：**built 里也有 zh_paragraphs / en_paragraphs，但那是**列表**。
        # 这里把「数量」放在后面并把名字区分开，避免被覆盖（曾经踩过）。
        **built,
        "zh_paragraph_count": len(built["zh_paragraphs"]),
        "en_paragraph_count": len(built["en_paragraphs"]),
    }


# --------------------------------------------------------------------------- #
# 确定性检查（机械层面）
# --------------------------------------------------------------------------- #

_GLUED_SCRIPT = re.compile(r"[\u4e00-\u9fff][A-Za-z]|[A-Za-z][\u4e00-\u9fff]")
_REPEAT_PUNCT = re.compile(r"([，。！？、])\1{1,}")


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？!?…])", text)
    return [p.strip() for p in parts if p.strip()]


def lint_text(zh_text: str, en_text: str, *, sample: int = 15, language: str | None = None) -> dict:
    """对连续文本做机械层面的通畅性检查。

    只报**可以确定的问题**，不做语义判断（语义交给 AI）。返回::

        {"zh": [...], "en": [...], "zh_stats": {...}, "en_stats": {...}}

    各类问题的含义：

    ``missing-space-script``
        中英直接粘连（如 ``在e中国``、``赵一娃Eva``、``红色ta贯穿着``）。硬字幕 OCR 常把
        装饰性拉丁字母读进中文行，这个检查很能说明问题，是本模块最有价值的一项。
    ``repeated-punctuation``
        连续重复标点。
    ``unbalanced-quote``
        引号/括号不配对（也可能只是引号跨条开合，需要看图判断）。
    ``no-terminal-punctuation``
        句子没有句末标点。

    **刻意不做「段落末尾停在逗号即报错」这条检查。**
    实测这类中文文化短片几乎完全不带句末标点（三分钟可能只在最后出现一个「！」），
    所以为了能通读，:func:`_cap_paragraph` 必须按长度在软断点处切开——
    切出来的段落结尾停在逗号上是**预期行为**，不是缺陷。
    把它报出来只会淹没真正的信号。

    返回 ``{"zh": [...], "en": [...], "zh_stats": {...}, "en_stats": {...}}``。
    """
    report: dict = {"zh": [], "en": [], "zh_stats": {}, "en_stats": {}}

    for lang, text in (("zh", zh_text), ("en", en_text)):
        if language == "en" and lang == "zh":
            report["zh_stats"] = {"chars": 0, "paragraphs": 0, "sentences": 0, "issues": 0}
            continue
        issues: list[str] = []
        paras = [p for p in text.split("\n")]
        nonempty = [p for p in paras if p.strip()]
        sents = _sentences(text)

        if not nonempty:
            issues.append("文本为空")
        for idx, p in enumerate(nonempty, 1):
            if _REPEAT_PUNCT.search(p):
                issues.append(f"[repeated-punctuation] 第{idx}段有连续重复标点：{p[:40]}")
            m = _GLUED_SCRIPT.search(p)
            if m:
                issues.append(
                    f"[missing-space-script] 第{idx}段中英粘连：…{p[max(0,m.start()-8):m.start()+8]}…"
                )

        for op, cl in srtkit._QUOTE_PAIRS:
            if text.count(op) != text.count(cl):
                issues.append(f"[unbalanced-quote] {op}{cl} 数量不等（{text.count(op)} vs {text.count(cl)}）")

        if lang == "en":
            for s in sents:
                if s and s[-1] not in _EN_END and not s.endswith(("\"", ")", "]")):
                    issues.append(f"[no-terminal-punctuation] {s[:50]}")
        else:
            for s in sents:
                if s and s[-1] not in _ZH_END:
                    issues.append(f"[no-terminal-punctuation] {s[:50]}")

        report[lang] = issues[:80]
        report[f"{lang}_stats"] = {
            "chars": len(text),
            "paragraphs": len(nonempty),
            "sentences": len(sents),
            "issues": len(issues),
            "truncated_report": len(issues) > 80,
        }

    return report


def format_lint(report: dict) -> str:
    lines: list[str] = []
    for lang, label in (("zh", "中文"), ("en", "英文")):
        st = report.get(f"{lang}_stats", {})
        lines.append(
            f"— {label}：{st.get('chars', 0)} 字 / {st.get('paragraphs', 0)} 段 / "
            f"{st.get('sentences', 0)} 句，发现 {st.get('issues', 0)} 处机械问题"
        )
        for it in report.get(lang, []):
            lines.append(f"    · {it}")
        if st.get("truncated_report"):
            lines.append("    · （问题过多，仅显示前 80 条）")
    return "\n".join(lines)
