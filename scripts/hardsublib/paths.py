# -*- coding: utf-8 -*-
"""路径解析与硬约束校验。

本项目有一个贯穿始终的硬约束：**工作目录必须是纯 ASCII、不含空格**。

为什么：底层引擎（VideoSubFinder / PaddleOCR / 引擎 CLI）在非 ASCII 或含空格
的路径下会以各种难以诊断的方式失败，典型表现是「视频能打开但帧数读成 0」
或「模型加载失败但只打印一行看不懂的日志」。与其让用户去猜，不如在这里直接
拦住并给出可执行的建议。

这里统一做校验，**绝不静默放行**。
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

IS_WINDOWS = os.name == "nt"

# 默认工作目录：纯 ASCII、无空格、有写权限
DEFAULT_WORKDIR = r"C:\hardsub" if IS_WINDOWS else os.path.join(Path.home(), ".hardsub")


class PathPolicyError(RuntimeError):
    """工作目录不符合硬约束时抛出。"""


def is_ascii_path(path: str | os.PathLike) -> bool:
    try:
        str(path).encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def check_workdir(path: str | os.PathLike) -> Path:
    """校验并返回工作目录。不满足硬约束时抛出 :class:`PathPolicyError`。"""
    p = Path(path).expanduser().resolve()
    s = str(p)
    if not is_ascii_path(s):
        raise PathPolicyError(
            f"工作目录含非 ASCII 字符，底层 OCR 引擎会失败：{s}\n"
            f"请改用纯英文路径，例如 {DEFAULT_WORKDIR}"
        )
    if " " in s:
        raise PathPolicyError(
            f"工作目录含空格，底层 OCR 引擎会失败：{s}\n"
            f"请改用不含空格的路径，例如 {DEFAULT_WORKDIR}"
        )
    return p


def suggest_ascii_path(src: str | os.PathLike) -> str:
    """给一个非 ASCII 的源路径，建议一个 ASCII 的暂存名字（不含目录）。"""
    name = Path(src).name
    safe = "".join(ch if (ch.isalnum() and ch.isascii()) or ch in "._-" else "_" for ch in name)
    if not safe or safe.startswith("."):
        safe = "video_" + safe
    return safe


def venv_python(workdir: Path) -> Path:
    return workdir / "venv" / ("Scripts" if IS_WINDOWS else "bin") / (
        "python.exe" if IS_WINDOWS else "python"
    )


def engine_dir(workdir: Path) -> Path:
    return workdir / "video-subtitle-extractor"


def work_dir(workdir: Path) -> Path:
    return workdir / "work"


def review_dir(workdir: Path) -> Path:
    return workdir / "review"


def cache_dir(workdir: Path) -> Path:
    return workdir / "cache"


def ensure_dirs(workdir: Path) -> None:
    for d in (workdir, work_dir(workdir), review_dir(workdir), cache_dir(workdir)):
        d.mkdir(parents=True, exist_ok=True)


def find_python_312() -> str | None:
    """找一个 >= 3.12 的解释器。引擎要求 Python 3.12+。"""
    candidates: list[str] = []
    if IS_WINDOWS:
        candidates += ["py -3.12", "py -3.13", "python", "python3"]
    else:
        candidates += ["python3.12", "python3.13", "python3", "python"]

    def ok(cmd: str) -> str | None:
        parts = cmd.split()
        exe = shutil.which(parts[0])
        if not exe:
            return None
        import subprocess

        try:
            out = subprocess.run(
                parts + ["-c", "import sys;print('%d.%d'%sys.version_info[:2])"],
                capture_output=True,
                text=True,
                timeout=20,
            )
        except Exception:
            return None
        if out.returncode != 0:
            return None
        ver = out.stdout.strip()
        try:
            major, minor = (int(x) for x in ver.split("."))
        except Exception:
            return None
        return cmd if (major, minor) >= (3, 12) else None

    # 优先带版本号的
    for c in candidates:
        if c.startswith("py ") or "3.1" in c:
            if ok(c):
                return c
    for c in candidates:
        if ok(c):
            return c
    return None


def is_inside_venv() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def describe_layout(workdir: Path) -> str:
    up = engine_dir(workdir)
    py = venv_python(workdir)
    return (
        f"workdir        : {workdir}\n"
        f"  引擎      : {up}  {'[已就绪]' if (up / 'backend' / 'main.py').exists() else '[缺失]'}\n"
        f"  虚拟环境      : {py}  {'[已就绪]' if py.exists() else '[缺失]'}"
    )
