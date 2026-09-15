# -*- coding: utf-8 -*-
"""hardsublib —— 硬字幕提取工具包。

模块划分：

* :mod:`paths`       工作目录策略（必须是纯 ASCII、无空格）
* :mod:`env`         跑底层引擎时必须设置的进程环境（oneDNN 关闭等）
* :mod:`video`       视频探测：分辨率 / 帧率 / 时长 / 是否已带字幕轨
* :mod:`frames`      抽帧与带编号的接触表（contact sheet）
* :mod:`area`        字幕带测量（外层包装）
* :mod:`area_worker` 字幕带测量的工作进程（必须以引擎 venv 运行）
* :mod:`extract`     驱动引擎提取字幕（无 BOM stdin + 看门狗）
* :mod:`review`      生成 AI 校对包（逐条抽帧 + 总览图 + 提示词 + TSV）
* :mod:`srtkit`      SRT 解析 / 生成 / 中英拆分 / 结构校验
* :mod:`txtkit`      TXT 连续文本导出 + 语句通畅性机械检查
* :mod:`engine`    拉取并修补引擎、建环境、装依赖、写配置

入口是 ``scripts/hardsub.py``。
"""

__version__ = "1.0.0"

__all__ = [
    "paths",
    "env",
    "video",
    "frames",
    "area",
    "area_worker",
    "extract",
    "review",
    "srtkit",
    "txtkit",
    "engine",
]
