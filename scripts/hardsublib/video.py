# -*- coding: utf-8 -*-
"""视频探测：分辨率 / 帧率 / 时长 / 流信息 / 是否已带文本字幕轨。

只依赖 ffmpeg（通过 imageio-ffmpeg 自带的静态二进制，或系统 PATH 上的 ffmpeg），
不引入额外依赖。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field

_DUR_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+)\.(\d+)")
_STREAM_RE = re.compile(r"Stream #\d+:\d+(?:\[[^\]]*\])?(?:\([^)]*\))?:\s*(\w+):\s*([^,\n]+)(.*)")
_RES_RE = re.compile(r"(?<![\d.])(\d{2,5})x(\d{2,5})(?![\d.])")
_FPS_RE = re.compile(r"([\d.]+)\s*fps")

SUBTITLE_CODECS = {
    "subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text", "hdmv_pgs_subtitle",
    "dvd_subtitle", "dvb_subtitle", "xsub",
}
IMAGE_SUBTITLE_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}


@dataclass
class StreamInfo:
    kind: str
    codec: str
    detail: str
    width: int | None = None
    height: int | None = None
    fps: float | None = None

    @property
    def is_text_subtitle(self) -> bool:
        return self.kind == "Subtitle" and self.codec in SUBTITLE_CODECS - IMAGE_SUBTITLE_CODECS

    @property
    def is_image_subtitle(self) -> bool:
        return self.kind == "Subtitle" and self.codec in IMAGE_SUBTITLE_CODECS


@dataclass
class VideoInfo:
    path: str
    duration_s: float = 0.0
    streams: list[StreamInfo] = field(default_factory=list)

    @property
    def video(self) -> StreamInfo | None:
        return next((s for s in self.streams if s.kind == "Video"), None)

    @property
    def subtitles(self) -> list[StreamInfo]:
        return [s for s in self.streams if s.kind == "Subtitle"]

    @property
    def text_subtitles(self) -> list[StreamInfo]:
        return [s for s in self.streams if s.is_text_subtitle]

    @property
    def size(self) -> tuple[int | None, int | None]:
        v = self.video
        return (v.width, v.height) if v else (None, None)


def ffmpeg_exe() -> str:
    """优先用 imageio-ffmpeg 自带的静态 ffmpeg，其次系统 PATH。"""
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    raise RuntimeError(
        "找不到 ffmpeg。请先运行 `hardsub setup`（会安装 imageio-ffmpeg），"
        "或把 ffmpeg 加入 PATH。"
    )


def _run_ffmpeg_probe(path: str) -> str:
    """`ffmpeg -i` 把信息写到 stderr，这里把 stderr 抓回来。"""
    exe = ffmpeg_exe()
    proc = subprocess.run(
        [exe, "-hide_banner", "-i", path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return proc.stderr.decode("utf-8", "replace")


def probe(path: str) -> VideoInfo:
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    text = _run_ffmpeg_probe(path)
    info = VideoInfo(path=path)

    m = _DUR_RE.search(text)
    if m:
        h, mi, s, frac = m.groups()
        info.duration_s = int(h) * 3600 + int(mi) * 60 + int(s) + float("0." + frac)

    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("Stream #"):
            continue
        sm = _STREAM_RE.match(line)
        if not sm:
            continue
        kind, codec, rest = sm.group(1), sm.group(2).strip(), sm.group(3)
        st = StreamInfo(kind=kind, codec=codec.split()[0].lower(), detail=rest.strip())
        if kind == "Video":
            rm = _RES_RE.search(rest)
            if rm:
                st.width, st.height = int(rm.group(1)), int(rm.group(2))
            fm = _FPS_RE.search(rest)
            if fm:
                st.fps = float(fm.group(1))
        info.streams.append(st)
    return info


def format_report(info: VideoInfo) -> str:
    w, h = info.size
    v = info.video
    lines = [
        f"文件        : {info.path}",
        f"时长        : {info.duration_s:.2f}s "
        f"({int(info.duration_s // 60)}分{info.duration_s % 60:04.1f}秒)",
        f"分辨率      : {w}x{h}" if w else "分辨率      : 未知",
        f"帧率        : {v.fps} fps" if v and v.fps else "帧率        : 未知",
        f"视频编码    : {v.codec if v else '无视频流'}",
    ]
    subs = info.subtitles
    if not subs:
        lines.append("字幕轨      : 无 —— 只能做硬字幕 OCR")
    else:
        for s in subs:
            tag = "文本字幕（可直接抽取，无需 OCR）" if s.is_text_subtitle else (
                "图形字幕（需 OCR）" if s.is_image_subtitle else "未知类型"
            )
            lines.append(f"字幕轨      : {s.codec} —— {tag}")
    if info.text_subtitles:
        lines.append("")
        lines.append(">>> 这个视频自带文本字幕轨，不需要 OCR。直接抽取即可：")
        lines.append(f'    ffmpeg -i "{info.path}" -map 0:s:0 -c:s srt output.srt')
    return "\n".join(lines)
