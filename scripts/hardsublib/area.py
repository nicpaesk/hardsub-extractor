# -*- coding: utf-8 -*-
"""字幕带测量：包一层 subprocess，调用 area_worker.py。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from .env import engine_env
from .paths import engine_dir, venv_python


def worker_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "area_worker.py")


def measure(
    workdir: Path,
    video: str,
    samples: int = 8,
    save_frames: str | None = None,
    timeout: int = 1800,
    python: Path | None = None,
) -> dict:
    py = str(python or venv_python(workdir))
    if not os.path.exists(py):
        raise RuntimeError(f"虚拟环境不存在：{py}\n请先运行 `hardsub setup`。")

    cmd = [py, worker_path(), "--video", os.path.abspath(video), "--samples", str(samples)]
    if save_frames:
        cmd += ["--save-frames", os.path.abspath(save_frames)]

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(engine_dir(workdir)),
            env=engine_env(workdir),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"字幕带测量超时（{timeout}s）"}

    out = proc.stdout.decode("utf-8", "replace").strip()
    err = proc.stderr.decode("utf-8", "replace").strip()
    # worker 的最后一行才是 JSON（前面可能有 Paddle 的日志）
    payload = None
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                payload = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    if payload is None:
        return {
            "ok": False,
            "error": "字幕带测量未返回结果",
            "stdout": out[-2000:],
            "stderr": err[-2000:],
        }
    if not payload.get("ok"):
        payload.setdefault("stderr", err[-2000:])
    return payload


def format_result(r: dict) -> str:
    if not r.get("ok"):
        return f"字幕带测量失败：{r.get('error')}\n{r.get('stderr','')[:800]}"
    return (
        f"画面尺寸 : {r['width']}x{r['height']}\n"
        f"采样帧数 : {r['samples']}（命中文本框 {r['boxes']} 个）\n"
        f"字幕带   : ymin={r['ymin']} ymax={r['ymax']}\n"
        f"建议参数 : --area \"{r['area']}\""
    )
