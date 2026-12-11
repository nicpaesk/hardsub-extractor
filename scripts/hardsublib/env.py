# -*- coding: utf-8 -*-
"""运行底层引擎时必须设置的进程环境。

这些环境变量都是踩坑换来的，**不要随便去掉**：

* ``PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False`` — PaddlePaddle 3.3.1 在 CPU 上启用
  oneDNN 会崩：
  ``NotImplementedError: ConvertPirAttribute2RuntimeAttribute not support
  [pir::ArrayAttribute<pir::DoubleAttribute>] (onednn_instruction.cc:118)``
  注意 ``FLAGS_use_mkldnn=0`` **无效**，必须用这个变量。
* ``PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`` — 跳过 PaddleX 启动时的联网自检。
* ``PYTHONPATH`` 指向引擎项目根目录 —— 引擎用 ``multiprocessing`` spawn 子进程，
  子进程需要能 ``import backend.*``。
"""
from __future__ import annotations

import os
from pathlib import Path

from .paths import engine_dir


def engine_env(workdir: Path, base: dict | None = None) -> dict:
    env = dict(base if base is not None else os.environ)
    up = str(engine_dir(workdir))
    existing = env.get("PYTHONPATH", "")
    scripts = str(Path(__file__).resolve().parents[1])
    parts = [up, scripts] + [p for p in existing.split(os.pathsep) if p and p not in (up, scripts)]
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env.setdefault("PADDLE_HOME", str(workdir / "cache/paddle"))
    env.setdefault("PADDLE_PDX_CACHE_HOME", str(workdir / "cache/paddlex"))
    env.setdefault("HF_HOME", str(workdir / "cache/huggingface"))
    env["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    env["PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT"] = "False"
    # 线程数可被用户覆盖；默认留两个核心给系统
    env.setdefault("OMP_NUM_THREADS", str(max(1, (os.cpu_count() or 4) - 2)))
    return env


ENV_NOTES = [
    ("PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT", "False", "关闭 oneDNN，否则 PaddlePaddle 3.3.1 在 CPU 上必崩"),
    ("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True", "跳过 PaddleX 联网自检"),
    ("PYTHONPATH", "<workdir>/video-subtitle-extractor", "spawn 子进程需要 import backend.*"),
    ("PYTHONIOENCODING", "utf-8", "避免 Windows 控制台编码问题"),
]
