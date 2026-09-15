# -*- coding: utf-8 -*-
"""执行一次硬字幕提取。

这里集中处理三个最容易出问题的地方：

1. **stdin 必须无 BOM** —— 引擎 CLI 用 ``input()`` 读视频路径。如果通过
   PowerShell 管道喂输入，编码会带上 UTF-8 BOM，``input()`` 拿到的字符串开头是
   ``'\\ufeff'``，``cv2.VideoCapture`` 便打不开视频，日志显示 ``帧数：0.0``。
   这里改成写一个无 BOM 的 UTF-8 文件并把文件句柄直接接到子进程 stdin，从根上避免。
2. **非 ASCII 路径** —— 视频原路径若含中文/空格，先透明复制到 ASCII 工作区。
3. **看门狗** —— 引擎 OCR 子进程出错时会静默退出，而生产者线程仍阻塞在队列上，
   主进程 ``join()`` 会永久挂起。必须超时强杀整棵进程树。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .env import engine_env
from .paths import is_ascii_path, engine_dir, venv_python, work_dir
from . import engine
from .video import probe

IS_WINDOWS = os.name == "nt"


def _needs_copy(path: str) -> bool:
    p = os.path.abspath(path)
    return (not is_ascii_path(p)) or (" " in p)


def stage_video(workdir: Path, video: str, log=print) -> str:
    """把视频放到 ASCII、无空格的工作区；本来就合规则原样返回。"""
    if not _needs_copy(video):
        return os.path.abspath(video)
    src = os.path.abspath(video)
    dst_dir = work_dir(workdir)
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / os.path.basename(video)
    need = True
    if dst.exists() and dst.stat().st_size == os.path.getsize(src):
        need = False
    if need:
        log(f"  路径含非 ASCII/空格，复制到工作区：{dst}")
        shutil.copyfile(src, dst)
    return str(dst)


def _kill_tree(pid: int, log=print) -> None:
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        import signal

        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except Exception:
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
    log(f"  已强杀进程树 PID={pid}")


def parse_area(spec: str) -> tuple[int, int, int, int]:
    parts = spec.replace(",", " ").split()
    if len(parts) != 4:
        raise ValueError(f"--area 需要 4 个数字（ymin ymax xmin xmax），收到：{spec!r}")
    return tuple(int(float(x)) for x in parts)  # type: ignore[return-value]


def area_from_frac(spec: str, width: int, height: int) -> tuple[int, int, int, int]:
    parts = spec.replace(",", " ").split()
    if len(parts) != 4:
        raise ValueError(f"--area-frac 需要 4 个数字（ymin ymax xmin xmax），收到：{spec!r}")
    vals = [float(x) for x in parts]
    if any(v < 0 or v > 1 for v in vals):
        raise ValueError("--area-frac 的取值必须在 0~1 之间")
    ymin = int(round(vals[0] * height))
    ymax = int(round(vals[1] * height))
    xmin = int(round(vals[2] * width))
    xmax = int(round(vals[3] * width))
    return ymin, ymax, xmin, xmax


def run_engine(
    workdir: Path,
    video: str,
    area: tuple[int, int, int, int],
    timeout: int = 1800,
    log_path: Path | None = None,
    log=print,
) -> tuple[int, str]:
    """调用引擎 CLI，返回 (returncode, 日志尾部)。-1 表示超时。"""
    up = engine_dir(workdir)
    py = venv_python(workdir)
    stdin_path = workdir / "stdin.txt"
    ymin, ymax, xmin, xmax = area

    # 无 BOM 的 UTF-8
    payload = f"{os.path.abspath(video)}\n{ymin} {ymax} {xmin} {xmax}\n"
    stdin_path.write_bytes(payload.encode("utf-8"))

    env = engine_env(workdir)
    logfile = open(log_path, "wb") if log_path else subprocess.DEVNULL
    fin = open(stdin_path, "rb")
    kwargs: dict = {}
    if IS_WINDOWS:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    t0 = time.time()
    proc = subprocess.Popen(
        [str(py), "backend/main.py"],
        cwd=str(up),
        env=env,
        stdin=fin,
        stdout=logfile,
        stderr=subprocess.STDOUT,
        **kwargs,
    )
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tree(proc.pid, log=log)
        try:
            proc.wait(timeout=60)
        except Exception:
            pass
    finally:
        fin.close()
        if logfile is not subprocess.DEVNULL:
            logfile.close()

    elapsed = time.time() - t0
    tail = ""
    if log_path and log_path.exists():
        try:
            data = log_path.read_bytes()[-4000:].decode("utf-8", "replace")
            tail = data
        except Exception:
            pass
    if timed_out:
        return -1, tail
    log(f"  引擎退出码 {proc.returncode}，耗时 {elapsed:.0f}s")
    return proc.returncode or 0, tail


def extract_one(
    workdir: Path,
    video: str,
    area: tuple[int, int, int, int] | None = None,
    out_dir: str | None = None,
    language: str = "ch",
    mode: str = "fast",
    timeout: int = 1800,
    force: bool = False,
    auto_area: bool = False,
    samples: int = 8,
    log=print,
) -> dict:
    name = os.path.splitext(os.path.basename(video))[0]
    target_out = out_dir or os.path.dirname(os.path.abspath(video)) or "."
    os.makedirs(target_out, exist_ok=True)
    final_srt = os.path.join(target_out, f"{name}.srt")

    if os.path.exists(final_srt) and not force:
        log(f"[{name}] 已存在 {final_srt}，跳过（--force 可强制重跑）")
        return {"name": name, "ok": True, "skipped": True, "srt": final_srt}

    info = probe(video)
    w, h = info.size
    if not w or not h:
        return {"name": name, "ok": False, "error": "读不到分辨率，无法确定字幕区域"}

    if area is None and auto_area:
        from . import area as area_mod

        log(f"[{name}] 自动测量字幕带…")
        r = area_mod.measure(workdir, video, samples=samples)
        if not r.get("ok"):
            return {"name": name, "ok": False, "error": f"字幕带测量失败：{r.get('error')}"}
        area = (r["ymin"], r["ymax"], r["xmin"], r["xmax"])
        log(f"[{name}] 测得字幕带：{area[0]} {area[1]} {area[2]} {area[3]}")
    if area is None:
        return {"name": name, "ok": False,
                "error": "未指定字幕区域。请用 --area / --area-frac，或加 --auto-area。"}

    ymin, ymax, xmin, xmax = area
    if not (0 <= ymin < ymax <= h):
        return {"name": name, "ok": False,
                "error": f"字幕区域的 y 范围 ({ymin},{ymax}) 超出画面高度 {h}"}

    staged = stage_video(workdir, video, log=log)
    engine.write_config(workdir, language=language, mode=mode)

    # 清掉引擎可能残留的输出，避免读到上一次的结果
    tmp_out = engine_dir(workdir) / "output" / os.path.splitext(os.path.basename(staged))[0]
    if tmp_out.exists():
        shutil.rmtree(tmp_out, ignore_errors=True)
    produced = os.path.splitext(staged)[0] + ".srt"
    if os.path.exists(produced):
        os.remove(produced)

    log(f"[{name}] 开始提取（{w}x{h}, {info.duration_s:.1f}s, "
        f"区域 {ymin} {ymax} {xmin} {xmax}, 语言 {language}, 模式 {mode}）")
    log_path = workdir / f"engine-{name}.log"
    rc, tail = run_engine(workdir, staged, area, timeout=timeout, log_path=log_path, log=log)

    if rc == -1:
        return {"name": name, "ok": False, "timeout": True,
                "error": f"超过 {timeout}s 未完成，已强杀进程树。日志：{log_path}", "log": tail}
    if not os.path.exists(produced):
        return {"name": name, "ok": False,
                "error": f"引擎没有生成 SRT。日志：{log_path}", "log": tail}

    shutil.copyfile(produced, final_srt)

    # 把这次用到的一切写下来。review 会读它，从而精确裁出字幕带而不是猜"底部三分之一"。
    meta = {
        "name": name,
        "video": os.path.abspath(video),
        "staged_video": staged,
        "srt": final_srt,
        "area": [ymin, ymax, xmin, xmax],
        "width": w,
        "height": h,
        "fps": info.video.fps if info.video else None,
        "duration_s": round(info.duration_s, 3),
        "language": language,
        "mode": mode,
        "engine": "video-subtitle-extractor + PaddleOCR PP-OCRv5",
    }
    meta_path = os.path.join(target_out, f"{name}.hardsub.json")
    with open(meta_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    log(f"[{name}] 完成 -> {final_srt}")
    return {"name": name, "ok": True, "srt": final_srt, "meta": meta_path,
            "log": str(log_path), "area": list(area),
            "duration_s": info.duration_s, "size": [w, h]}
