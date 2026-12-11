# -*- coding: utf-8 -*-
"""SRT 解析 / 生成 / 中英拆分 / 结构校验（纯标准库，无需安装任何依赖）。

设计要点
--------
**中英分行的判定用位置，不用字符类型。**

引擎按文本框 y 坐标排序后拼接文本，画面里中文行恒在英文行上方，所以
「两行时：第一行=中文、第二行=英文」是可靠的。单纯按「是否含中文」判定会在
中英混排行上翻车，这类行在真实素材里很常见，例如::

    便化作华为MateBook Fold 非凡大师上
    Jamani 和平 nakupenda 爱 wewe 我们爱你
    最显眼明亮的是“丹”or“朱”

这些行都含大量拉丁字母，但它们**是中文行**。所以只有当第一行完全不含中文、
第二行含中文时才认为顺序反了。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

TIME_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})$")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
LATIN_RE = re.compile(r"[A-Za-z]")

# 常见于画面水印 / 素材署名的片段，出现在字幕里几乎一定是误收
WATERMARK_HINTS = (
    "图片素材",
    "素材来源",
    "来源于网络",
    "图片素",
)

# 句末标点（英文行必须以此结尾之一，否则提示）
_EN_TERMINALS = ".!?,:;\"')]}…—"


def ts_to_ms(h: str, m: str, s: str, ms: str) -> int:
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms)


def ms_to_ts(ms: int) -> str:
    ms = max(0, int(ms))
    return "%02d:%02d:%02d,%03d" % (
        ms // 3600000,
        (ms // 60000) % 60,
        (ms // 1000) % 60,
        ms % 1000,
    )


@dataclass
class Entry:
    index: int
    start_ms: int
    end_ms: int
    lines: list[str] = field(default_factory=list)

    @property
    def timecode(self) -> str:
        return f"{ms_to_ts(self.start_ms)} --> {ms_to_ts(self.end_ms)}"

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


def parse_srt(path: str | os.PathLike) -> list[Entry]:
    """解析 SRT。对引擎产物常见的畸形（多余空行、BOM、CRLF）做了容错。"""
    with open(path, encoding="utf-8-sig", errors="replace") as handle:
        raw = handle.read()
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    entries: list[Entry] = []
    for block in re.split(r"\n\s*\n", raw.strip()):
        lines = block.split("\n")
        if len(lines) < 2:
            continue
        idx_s, tc = lines[0].strip(), lines[1].strip()
        m = TIME_RE.match(tc)
        if not m or not idx_s.isdigit():
            continue
        g = m.groups()
        entries.append(
            Entry(
                index=int(idx_s),
                start_ms=ts_to_ms(*g[:4]),
                end_ms=ts_to_ms(*g[4:]),
                lines=[l for l in lines[2:] if l.strip() != ""],
            )
        )
    return entries


def write_srt(path: str | os.PathLike, items: list[tuple[int, int, list[str]]]) -> None:
    """写出 SRT。``items`` 为 ``[(start_ms, end_ms, lines), ...]``，编号自动从 1 重排。"""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for i, (s, e, lines) in enumerate(items, 1):
            f.write(f"{i}\n{ms_to_ts(s)} --> {ms_to_ts(e)}\n")
            for l in lines:
                f.write(l + "\n")
            f.write("\n")


def cjk_ratio(line: str) -> float:
    """中文字符占「中文 + 拉丁字母」的比例。"""
    c = len(CJK_RE.findall(line))
    l = len(LATIN_RE.findall(line))
    return c / (c + l) if (c + l) else 0.0


def split_zh_en(lines: list[str], language: str | None = None) -> tuple[str, str]:
    """把一条字幕拆成 ``(中文行, 英文行)``。判定规则见模块 docstring。"""
    if not lines:
        return "", ""
    if language == "en" or not any(CJK_RE.search(line) for line in lines):
        return "", "\n".join(lines)
    if len(lines) == 1:
        line = lines[0]
        return (line, "") if cjk_ratio(line) > 0.5 else ("", line)
    first, second = lines[0], " ".join(lines[1:])
    if not CJK_RE.search(first) and CJK_RE.search(second):
        return second, first
    return first, second


# --------------------------------------------------------------------------- #
# 校验
# --------------------------------------------------------------------------- #

_QUOTE_PAIRS = (
    ("\u201c", "\u201d"),  # “ ”
    ("\u2018", "\u2019"),  # ‘ ’
    ("\uff08", "\uff09"),  # （ ）
    ("\u3010", "\u3011"),  # 【 】
    ("\u300a", "\u300b"),  # 《 》
)


def _looks_like_graphic(line: str) -> bool:
    """启发式判断某行是否更像「画面上的图形字卡」而不是字幕。

    这类字卡的典型特征：全英文、每个单词首字母大写（Title Case）、较长、
    且没有句末标点。它们是硬字幕项目里最常见的污染源。
    """
    s = line.strip()
    if CJK_RE.search(s) or not s:
        return False
    words = [w for w in re.split(r"[^A-Za-z']+", s) if w]
    if len(words) < 6:
        return False
    titled = sum(1 for w in words if w[:1].isupper())
    if titled / len(words) < 0.6:
        return False
    return s[-1] not in _EN_TERMINALS


def lint_srt_report(path: str | os.PathLike, language: str | None = None) -> dict:
    """两级体检，返回 ``{"problems": [...], "notes": [...], "entries": n}``。

    为什么要分级：硬字幕的英文/中文句子**天然跨多条**（说话是连续的，字幕按时间切），
    所以「行尾没有句末标点」在硬字幕里是常态、不是缺陷。把它当成错误会淹没真正的问题。
    因此分成两级：

    **problems（结构性，基本可以确定是错的）**
      * 编号不连续、时间码非法、时间重叠、``end <= start``
      * 单条超过两行、文本为空
      * 相邻两条文本完全相同（应合并）
      * 混入素材水印

    **notes（启发式，需要人/看图判断）**
      * 行尾缺少句末标点（很可能只是句子跨条）
      * 引号/括号不配对（可能引号跨条，也可能真的多了一个）
      * 疑似画面图形字卡（Title Case 整句英文）
    """
    entries = parse_srt(path)
    problems: list[str] = []
    notes: list[str] = []
    with open(path, encoding="utf-8-sig") as handle:
        blocks = re.split(r"\n\s*\n", handle.read().strip())
    for i, block in enumerate(blocks, 1):
        raw_lines = block.splitlines()
        match = TIME_RE.fullmatch(raw_lines[1].strip()) if len(raw_lines) > 1 else None
        if not raw_lines or not raw_lines[0].strip().isdigit() or match is None:
            problems.append(f"Block {i}: invalid SRT index/timecode")
        elif any(int(match.group(j)) >= 60 for j in (2, 3, 6, 7)):
            problems.append(f"Block {i}: minutes/seconds out of range")
    if not entries:
        return {"problems": problems + ["文件里解析不到任何字幕条目（SRT 格式可能已损坏）"],
                "notes": [], "entries": 0}

    for i, e in enumerate(entries, 1):
        if e.index != i:
            problems.append(f"Entry {i}: expected index {i}, found {e.index}")
        if e.end_ms <= e.start_ms:
            problems.append(f"第{i}条 结束时间不大于开始时间：{e.timecode}")
        if i > 1 and entries[i - 2].end_ms > e.start_ms:
            problems.append(
                f"第{i}条 与上一条时间重叠：{ms_to_ts(entries[i-2].end_ms)} > {ms_to_ts(e.start_ms)}"
            )
        if len(e.lines) > 2 and language != "en":
            problems.append(f"第{i}条 有 {len(e.lines)} 行文本（预期最多两行）")
        if not e.lines or all(not l.strip() for l in e.lines):
            problems.append(f"第{i}条 文本为空")

        for line in e.lines:
            s = line.strip()
            for hint in WATERMARK_HINTS:
                if hint in line:
                    problems.append(f"第{i}条 疑似混入素材水印「{hint}」：{line}")
                    break
            for op, cl in _QUOTE_PAIRS:
                if line.count(op) != line.count(cl):
                    notes.append(f"第{i}条 引号/括号不配对（可能跨条）：{line}")
                    break
            if s and not CJK_RE.search(s) and s[-1] not in _EN_TERMINALS:
                notes.append(f"第{i}条 英文行未以句末标点结尾（可能句子跨条）：{line}")
            if language != "en" and _looks_like_graphic(s):
                notes.append(f"第{i}条 疑似画面图形字卡（非字幕）：{line}")

    for i in range(1, len(entries)):
        a, b = entries[i - 1], entries[i]
        if a.end_ms == b.start_ms and a.text.strip() and a.text.strip() == b.text.strip():
            problems.append(
                f"第{i}条与第{i+1}条 文本完全相同（时间相邻），通常应合并：{a.text.strip()[:40]}"
            )
        za, ea = split_zh_en(a.lines)
        zb, eb = split_zh_en(b.lines)
        if a.end_ms == b.start_ms and za and za == zb and ea and ea == eb:
            problems.append(f"第{i}条与第{i+1}条 中英两行都完全相同")

    return {"problems": problems, "notes": notes, "entries": len(entries)}


def lint_srt(path: str | os.PathLike) -> list[str]:
    """兼容旧接口：返回 problems + notes（notes 带 ``[提示]`` 前缀）。"""
    r = lint_srt_report(path)
    return list(r["problems"]) + [f"[提示] {n}" for n in r["notes"]]


# --------------------------------------------------------------------------- #
# 导出
# --------------------------------------------------------------------------- #

def split_bilingual(
    path: str | os.PathLike, out_dir: str | os.PathLike, base: str | None = None,
    language: str | None = None,
) -> dict:
    """把双语 SRT 拆成 zh/en 两套 SRT。TXT 导出见 :mod:`txtkit`。"""
    entries = parse_srt(path)
    out_dir = str(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    if base is None:
        base = os.path.splitext(os.path.basename(path))[0]
        base = re.sub(r"\.(中英双语|bilingual|zh-en)$", "", base)

    zh_items, en_items, pairs = [], [], []
    for e in entries:
        z, n = split_zh_en(e.lines, language)
        if z:
            zh_items.append((e.start_ms, e.end_ms, [z]))
        if n:
            en_items.append((e.start_ms, e.end_ms, n.splitlines()))
        pairs.append((z, n))

    zh_srt = os.path.join(out_dir, f"{base}.zh.srt")
    en_srt = os.path.join(out_dir, f"{base}.en.srt")
    write_srt(zh_srt, zh_items)
    write_srt(en_srt, en_items)
    bilingual_txt = os.path.join(out_dir, f"{base}.bilingual.txt")
    with open(bilingual_txt, "w", encoding="utf-8", newline="\n") as f:
        for e, (z, n) in zip(entries, pairs):
            f.write(f"[{e.index:04d}] {e.timecode}\n")
            f.write("\n".join(part for part in (z, n) if part) + "\n\n")

    return {
        "zh_srt": zh_srt,
        "en_srt": en_srt,
        "bilingual_txt": bilingual_txt,
        "entries": len(entries),
        "zh_entries": len(zh_items),
        "en_entries": len(en_items),
        "pairs": pairs,
    }
