# -*- coding: utf-8 -*-
"""抽帧与接触表（contact sheet）生成。

抽帧是「AI 校对」的燃料：字幕是画面像素，只有把对应时间点的画面取出来，
才能判断 OCR 的结果对不对。
"""
from __future__ import annotations

import os
import subprocess
from typing import Callable, Iterable, Sequence

from .video import ffmpeg_exe

# 画接触表编号用的字体。
# 顺序很重要：标签里会带一小段字幕原文，**必须**用带 CJK 字形的字体，
# 否则中文会渲染成豆腐块（Arial 没有汉字字形）。
_FONT_CANDIDATES = [
    # 引擎项目自带的思源黑体（review 会优先把它的绝对路径传进来）
    r"backend\tools\NotoSansCJK-Bold.otf",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _load_font(size: int, font_path: str | None = None):
    from PIL import ImageFont

    cands = ([font_path] if font_path else []) + _FONT_CANDIDATES
    for p in cands:
        if p and os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size)
    except Exception:
        return ImageFont.load_default()


def _vf(y0: int | None, y1: int | None, scale: int) -> list[str]:
    parts: list[str] = []
    if y0 is not None and y1 is not None and y1 > y0:
        parts.append(f"crop=iw:{y1 - y0}:0:{y0}")
    if scale and scale > 1:
        parts.append(f"scale=iw*{scale}:ih*{scale}:flags=lanczos")
    return parts


def grab_frame(
    video: str,
    time_s: float,
    out_path: str,
    y0: int | None = None,
    y1: int | None = None,
    scale: int = 1,
) -> bool:
    """抽取单个时间点的画面。`-ss` 放在 `-i` 之前做快速定位。"""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-ss", f"{time_s:.3f}", "-i", video]
    vf = _vf(y0, y1, scale)
    if vf:
        cmd += ["-vf", ",".join(vf)]
    cmd += ["-frames:v", "1", out_path]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return proc.returncode == 0 and os.path.exists(out_path)


def grab_frames(
    video: str,
    times: Sequence[float],
    out_dir: str,
    y0: int | None = None,
    y1: int | None = None,
    scale: int = 1,
    name_fn: Callable[[int, float], str] | None = None,
) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    if name_fn is None:
        def name_fn(i: int, t: float) -> str:  # type: ignore[misc]
            return f"{i:04d}_t{t:08.3f}.png"

    made: list[str] = []
    for i, t in enumerate(times):
        p = os.path.join(out_dir, name_fn(i, t))
        if grab_frame(video, t, p, y0, y1, scale):
            made.append(p)
    return made


def grab_frames_pts(video, times, out_dir, y0=None, y1=None, scale=1):
    """Select the frame displayed at each time, not the next frame (VFR safe)."""
    import bisect
    import json
    from fractions import Fraction
    from pathlib import Path
    from PIL import Image
    from .accurate import open_video, frame_stamp, scan_video

    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    timeline = scan_video(video)
    wanted = {}
    starts = [s.time - timeline.origin for s in timeline.stamps]
    for i, t in enumerate(times):
        target = Fraction(str(t))
        index = bisect.bisect_right(starts, target) - 1
        if index < 0 or target >= timeline.end - timeline.origin:
            raise RuntimeError(f"Review entry {i+1}: timestamp outside video")
        wanted.setdefault(index, []).append(i)
    made = [None] * len(times)
    evidence = [None] * len(times)
    container, stream = open_video(video)
    try:
        for index, frame in enumerate(container.decode(stream)):
            if frame_stamp(frame) != timeline.stamps[index]:
                raise RuntimeError(f"Review decode PTS mismatch at frame {index}")
            if index not in wanted:
                continue
            img = frame.to_image()
            if y0 is not None and y1 is not None:
                img = img.crop((0, y0, img.width, y1))
            if scale > 1:
                img = img.resize((img.width*scale, img.height*scale), Image.Resampling.LANCZOS)
            for i in wanted[index]:
                path = directory / f"{i+1:04d}_t{float(times[i]):08.3f}.png"
                img.save(path)
                made[i] = str(path)
                evidence[i] = {"index": i+1, "frame": index, "pts": frame.pts,
                               "time_base": str(frame.time_base), "file": str(path)}
            if all(made):
                break
    finally:
        container.close()
    if not all(made):
        raise RuntimeError("Not every subtitle has a screenshot; review pack incomplete")
    (directory.parent / "frames.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    return made


def contact_sheets(
    frame_paths: Sequence[str],
    out_dir: str,
    per_sheet: int = 12,
    width: int = 1600,
    labels: Sequence[str] | None = None,
    font_size: int = 22,
    font_path: str | None = None,
) -> list[str]:
    """把若干帧纵向拼成带编号的接触表，方便人/AI 一次看多条。"""
    from PIL import Image, ImageDraw

    os.makedirs(out_dir, exist_ok=True)
    font = _load_font(font_size, font_path)
    sheets: list[str] = []

    for si in range(0, len(frame_paths), per_sheet):
        chunk = list(frame_paths[si : si + per_sheet])
        cells = []
        for k, fp in enumerate(chunk):
            img = Image.open(fp).convert("RGB")
            if img.width != width:
                ratio = width / img.width
                img = img.resize((width, max(1, int(img.height * ratio))), Image.LANCZOS)
            label = labels[si + k] if labels and si + k < len(labels) else os.path.basename(fp)
            # Keep labels above the image, never on top of subtitle pixels.
            header = Image.new("RGB", (img.width, font_size + 20), (24, 24, 28))
            draw = ImageDraw.Draw(header, "RGBA")
            try:
                bbox = draw.textbbox((0, 0), label, font=font)
                tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            except Exception:
                tw, th = len(label) * font_size // 2, font_size
            draw.rectangle([0, 0, tw + 14, th + 12], fill=(0, 0, 0, 190))
            draw.text((7, 5), label, fill=(255, 235, 60), font=font)
            cell = Image.new("RGB", (img.width, img.height + header.height))
            cell.paste(header, (0, 0))
            cell.paste(img, (0, header.height))
            cells.append(cell)

        total_h = sum(c.height + 4 for c in cells)
        sheet = Image.new("RGB", (width, total_h), (24, 24, 28))
        y = 0
        for c in cells:
            sheet.paste(c, (0, y))
            y += c.height + 4
        p = os.path.join(out_dir, f"sheet-{si // per_sheet + 1:02d}.png")
        sheet.save(p)
        sheets.append(p)
    return sheets
