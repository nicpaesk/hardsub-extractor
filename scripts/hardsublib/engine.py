# -*- coding: utf-8 -*-
"""引导安装：获取并修补 OCR 引擎 (YaoFANGUK/video-subtitle-extractor)。

为什么不直接 `git clone` 整个仓库：仓库里包含 12 个测试视频（约 340MB）、
设计稿（约 50MB）以及 macOS/Linux 平台二进制（约 100MB），全部下载约 1GB。
我们只需要运行所需的那部分（约 220MB），所以按文件清单下载并校验体积。

同时也保留了 `git clone` 作为兜底（部分网络环境下 git 协议可用而 HTTP 不可用，
也可能反过来）。
"""
from __future__ import annotations

import json
import os
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from .paths import engine_dir, venv_python

OWNER, REPO = "YaoFANGUK", "video-subtitle-extractor"
# Audited VSE 2.2.0. Unknown layouts fail patching rather than silently reverting.
DEFAULT_REF = "49983ecd4e8f27bbaec0ed34039cabab8bae87c1"

# (相对路径, 期望字节数) —— 期望大小来自仓库文件树，用于识别下载截断。
# 体积可能随引擎更新而变化，因此只作为告警而非硬失败。
MANIFEST: list[tuple[str, int]] = [
    ("gui.py", 7809), ("requirements.txt", 315), ("README.md", 8977),
    ("backend/__init__.py", 131),
    ("backend/main.py", 51467),
    ("backend/config.py", 6099),
    ("backend/bean/subtitle_area.py", 1349),
    ("backend/configs/typoMap.json", 100),
    ("backend/interface/ch.ini", 10039),
    ("backend/interface/chinese_cht.ini", 10141),
    ("backend/interface/en.ini", 10293),
    ("backend/interface/es.ini", 12065),
    ("backend/interface/japan.ini", 13176),
    ("backend/interface/ko.ini", 11864),
    ("backend/interface/tr.ini", 11404),
    ("backend/interface/vi.ini", 12465),
    ("backend/tools/__init__.py", 0),
    ("backend/tools/constant.py", 664),
    ("backend/tools/ocr.py", 4566),
    ("backend/tools/paddle_model_config.py", 6792),
    ("backend/tools/subtitle_ocr.py", 14298),
    ("backend/tools/subtitle_detect.py", 1207),
    ("backend/tools/reformat.py", 9114),
    ("backend/tools/hardware_accelerator.py", 3010),
    ("backend/tools/process_manager.py", 4294),
    ("backend/tools/python_runner.py", 5257),
    ("backend/tools/makedist.py", 2362),
    ("backend/tools/theme_listener.py", 744),
    ("backend/tools/version_service.py", 3047),
    ("backend/tools/subtitle_extractor_remote_call.py", 2030),
    ("backend/tools/NotoSansCJK-Bold.otf", 17111432),
    ("backend/tools/concurrent/__init__.py", 46),
    ("backend/tools/concurrent/future.py", 6855),
    ("backend/tools/concurrent/task.py", 1285),
    ("backend/tools/concurrent/task_manager.py", 3380),
    ("backend/sushi/__init__.py", 30660),
    ("backend/sushi/__main__.py", 8139),
    ("backend/sushi/chapters.py", 1031),
    ("backend/sushi/common.py", 870),
    ("backend/sushi/demux.py", 13905),
    ("backend/sushi/keyframes.py", 453),
    ("backend/sushi/regression-tests.py", 7900),
    ("backend/sushi/run.bat", 60),
    ("backend/sushi/subs.py", 10004),
    ("backend/sushi/sushi.bat", 175),
    ("backend/sushi/sushi_main.py", 1986),
    ("backend/sushi/wav.py", 7625),
    ("backend/models/V5/PP-OCRv5_mobile_det_infer/inference.json", 229777),
    ("backend/models/V5/PP-OCRv5_mobile_det_infer/inference.pdiparams", 4692937),
    ("backend/models/V5/PP-OCRv5_mobile_det_infer/inference.yml", 903),
    ("backend/models/V5/PP-OCRv5_mobile_rec_infer/inference.json", 217724),
    ("backend/models/V5/PP-OCRv5_mobile_rec_infer/inference.pdiparams", 16458665),
    ("backend/models/V5/PP-OCRv5_mobile_rec_infer/inference.yml", 148345),
    ("backend/subfinder/windows/VideoSubFinderWXW.exe", 6285824),
    ("backend/subfinder/windows/avcodec-58.dll", 44948480),
    ("backend/subfinder/windows/avdevice-58.dll", 2752512),
    ("backend/subfinder/windows/avfilter-7.dll", 10862592),
    ("backend/subfinder/windows/avformat-58.dll", 11337728),
    ("backend/subfinder/windows/avutil-56.dll", 1057280),
    ("backend/subfinder/windows/concrt140.dll", 315784),
    ("backend/subfinder/windows/cudart64_110.dll", 401408),
    ("backend/subfinder/windows/finished.wav", 111212),
    ("backend/subfinder/windows/msvcp140.dll", 565640),
    ("backend/subfinder/windows/nppc64_11.dll", 232448),
    ("backend/subfinder/windows/nppicc64_11.dll", 4529152),
    ("backend/subfinder/windows/nppig64_11.dll", 26118656),
    ("backend/subfinder/windows/opencv_videoio_ffmpeg430_64.dll", 22099456),
    ("backend/subfinder/windows/opencv_world430.dll", 58043904),
    ("backend/subfinder/windows/postproc-55.dll", 135168),
    ("backend/subfinder/windows/previous_video.inf", 48),
    ("backend/subfinder/windows/swresample-3.dll", 428544),
    ("backend/subfinder/windows/swscale-5.dll", 556544),
    ("backend/subfinder/windows/vcruntime140.dll", 109392),
    ("backend/subfinder/windows/vcruntime140_1.dll", 49520),
    ("backend/subfinder/windows/settings/general.cfg", 2365),
    ("backend/subfinder/windows/settings/eng/locale.cfg", 7551),
    ("backend/subfinder/windows/bitmaps/left_na.bmp", 1638),
    ("backend/subfinder/windows/bitmaps/left_od.bmp", 1638),
    ("backend/subfinder/windows/bitmaps/right_na.bmp", 1638),
    ("backend/subfinder/windows/bitmaps/right_od.bmp", 1638),
    ("backend/subfinder/windows/bitmaps/sb_la.bmp", 966),
    ("backend/subfinder/windows/bitmaps/sb_lc.bmp", 102),
    ("backend/subfinder/windows/bitmaps/sb_ra.bmp", 966),
    ("backend/subfinder/windows/bitmaps/sb_rc.bmp", 102),
    ("backend/subfinder/windows/bitmaps/sb_t.bmp", 966),
    ("backend/subfinder/windows/bitmaps/tb_pause.bmp", 238),
    ("backend/subfinder/windows/bitmaps/tb_run.bmp", 238),
    ("backend/subfinder/windows/bitmaps/tb_stop.bmp", 238),
]

MIRROR_PREFIXES = [
    "",  # 直连
    "https://ghfast.top/",
    "https://ghproxy.net/",
    "https://gh-proxy.com/",
]

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE


def _raw_urls(path: str, ref: str) -> list[str]:
    tail = f"{OWNER}/{REPO}/{ref}/{path}"
    return [f"{m}https://raw.githubusercontent.com/{tail}" for m in MIRROR_PREFIXES]


def _download(url: str, timeout: int = 300) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "hardsub-extractor"})
    with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
        return r.read()


def fetch_file(dest_root: Path, path: str, expect: int, ref: str) -> tuple[bool, str]:
    dst = dest_root / path.replace("/", os.sep)
    if dst.exists() and (expect == 0 or dst.stat().st_size == expect):
        return True, "skip"
    dst.parent.mkdir(parents=True, exist_ok=True)
    last = ""
    for url in _raw_urls(path, ref):
        for attempt in range(3):
            try:
                data = _download(url)
                tmp = dst.with_suffix(dst.suffix + ".part")
                tmp.write_bytes(data)
                os.replace(tmp, dst)
                if expect and len(data) != expect:
                    return True, f"size-warn({len(data)}!={expect})"
                return True, "ok"
            except Exception as exc:  # noqa: BLE001
                last = f"{type(exc).__name__}: {exc}"
                time.sleep(1 + attempt * 2)
    return False, last


def fetch_manifest(workdir: Path, ref: str = DEFAULT_REF, log=print) -> tuple[int, int]:
    root = engine_dir(workdir)
    root.mkdir(parents=True, exist_ok=True)
    manifest = platform_manifest()
    total = sum(s for _, s in manifest)
    log(f"  下载引擎所需文件：{len(manifest)} 个 / 约 {total/1048576:.0f} MB")
    ok = skip = 0
    failed: list[str] = []
    for i, (p, s) in enumerate(manifest, 1):
        good, how = fetch_file(root, p, s, ref)
        if good:
            if how == "skip":
                skip += 1
            else:
                ok += 1
            if how.startswith("size-warn"):
                log(f"    ! {p} {how}（引擎可能已更新，继续）")
        else:
            failed.append(p)
            log(f"    × {p}: {how}")
        if i % 20 == 0 or i == len(manifest):
            log(f"    [{i}/{len(manifest)}] 新增 {ok} / 已存在 {skip} / 失败 {len(failed)}")
    if not failed:
        (root / "HARDSUB_UPSTREAM_REF").write_text(ref + "\n", encoding="utf-8")
    return ok + skip, len(failed)


def platform_manifest() -> list[tuple[str, int]]:
    files = [item for item in MANIFEST if os.name == "nt" or not item[0].startswith("backend/subfinder/")]
    for kind, sizes in (("det", (402480, 87932887, 903)), ("rec", (325204, 84390117, 148345))):
        for ext, size in zip(("json", "pdiparams", "yml"), sizes):
            files.append((f"backend/models/V5/PP-OCRv5_server_{kind}_infer/inference.{ext}", size))
    if sys.platform == "darwin":
        files += [("backend/subfinder/macos/VideoSubFinderCli", 50996096),
                  ("backend/subfinder/macos/settings/general.cfg", 3934)]
        for lang, size in (("chn", 15856), ("eng", 16606), ("rus", 28394)):
            files.append((f"backend/subfinder/macos/settings/Localization/{lang}/locale.cfg", size))
    elif os.name != "nt":
        files += [("backend/subfinder/linux/VideoSubFinderCli", 47121988),
                  ("backend/subfinder/linux/VideoSubFinderCli.run", 127),
                  ("backend/subfinder/linux/settings/general.cfg", 972)]
    return files


def git_clone(workdir: Path, ref: str = DEFAULT_REF, log=print) -> bool:
    dest = engine_dir(workdir)
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    for url in [
        f"https://github.com/{OWNER}/{REPO}.git",
        f"https://ghfast.top/https://github.com/{OWNER}/{REPO}.git",
    ]:
        log(f"  尝试 git clone {url}")
        # A pinned commit is not a branch: `clone --branch <sha>` cannot work.
        # Fetch the selected ref directly, also supporting branches and tags.
        if dest.exists():
            shutil.rmtree(dest)
        commands = [
            ["git", "init", str(dest)],
            ["git", "-C", str(dest), "remote", "add", "origin", url],
            ["git", "-C", str(dest), "-c", "http.version=HTTP/1.1", "fetch", "--depth", "1", "origin", ref],
            ["git", "-C", str(dest), "checkout", "--detach", "FETCH_HEAD"],
        ]
        for command in commands:
            proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if proc.returncode:
                break
        if proc.returncode == 0 and (dest / "backend" / "main.py").exists():
            (dest / "HARDSUB_UPSTREAM_REF").write_text(ref + "\n", encoding="utf-8")
            return True
        log("    " + proc.stdout.decode("utf-8", "replace").strip().splitlines()[-1:][0]
            if proc.stdout else "    失败")
    return False


# --------------------------------------------------------------------------- #
# 修补引擎
# --------------------------------------------------------------------------- #

PATCH_FROM = "    def manage_process(pid):\n        pass"
PATCH_TO = "    def manage_process(self, pid):\n        pass"


def patch_main(workdir: Path, log=print) -> bool:
    """修引擎 CLI 的 `def manage_process(pid)` 缺 `self` 的 bug。

    不修的话 CLI 一定抛：
      TypeError: SubtitleExtractor.manage_process() takes 1 positional argument
      but 2 were given
    """
    main_py = engine_dir(workdir) / "backend" / "main.py"
    if not main_py.exists():
        return False
    src = main_py.read_text(encoding="utf-8")
    if PATCH_TO in src:
        log("  [patch] manage_process 已是修好的版本")
        return True
    if PATCH_FROM in src:
        main_py.write_text(src.replace(PATCH_FROM, PATCH_TO), encoding="utf-8")
        log("  [patch] 已修复 manage_process 缺少 self 的 bug")
        return True
    # 引擎版本变了，尝试宽松匹配
    import re

    new, n = re.subn(r"(\n\s*)def manage_process\(pid\):", r"\1def manage_process(self, pid):", src)
    if n:
        main_py.write_text(new, encoding="utf-8")
        log(f"  [patch] 已修复 manage_process（宽松匹配，{n} 处）")
        return True
    log("  [patch] ! 未能匹配 manage_process，引擎可能已重构，请检查")
    return False


def patch_accurate(workdir: Path, log=print) -> bool:
    """Install the audited exhaustive path, leaving Fast/Auto bodies untouched.

    The early return deliberately bypasses VSE's queue, fuzzy merging, word
    segmentation, minimum-one-second extension and frame/fps timestamp conversion.
    """
    import ast
    import hashlib

    path = engine_dir(workdir) / "backend/main.py"
    src = path.read_text(encoding="utf-8")
    original_hash = hashlib.sha256(src.encode()).hexdigest()
    marker = "# HARDSUB_EXHAUSTIVE_V1"
    run_hook = ("        " + marker + "\n"
                "        if config.mode.value == 'accurate':\n"
                "            self.extract_frame_by_det()\n"
                "            self.isFinished = True\n"
                "            self.update_progress(ocr=100, frame_extract=100, post=100)\n"
                "            return\n")
    det_hook = ("        " + marker + "\n"
                "        if config.mode.value == 'accurate':\n"
                "            from hardsublib.accurate import extract_vse\n"
                "            return extract_vse(self)\n")
    old_gate = "if self.hardware_accelerator.has_accelerator() and config.mode.value == 'accurate':"
    old_detector = "self.sub_detector = SubtitleDetect()"
    new_detector = "self.sub_detector = None if config.mode.value == 'accurate' else SubtitleDetect()"
    if marker not in src:
        if src.count(old_gate) != 1 or src.count(old_detector) != 1:
            raise RuntimeError("Unsupported VSE layout: Accurate patch anchors differ. No fallback allowed.")
        cls = next(n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "SubtitleExtractor")
        inserts = []
        for name, hook in (("run", run_hook), ("extract_frame_by_det", det_hook)):
            method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name)
            first = method.body[0]
            after_doc = isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
            inserts.append((first.end_lineno if after_doc else first.lineno - 1, hook))
        lines = src.splitlines(keepends=True)
        for pos, hook in sorted(inserts, reverse=True):
            lines.insert(pos, hook)
        src = "".join(lines).replace(old_gate, "if config.mode.value == 'accurate':").replace(old_detector, new_detector)
    if run_hook not in src or det_hook not in src or new_detector not in src or old_gate in src:
        raise RuntimeError("Incomplete Accurate patch; refusing to run setup successfully.")
    compile(src, str(path), "exec")
    path.write_text(src, encoding="utf-8")
    record = engine_dir(workdir) / "HARDSUB_PATCH.json"
    if not record.exists():
        record.write_text(json.dumps({"patch": "exhaustive-v1", "pre_patch_sha256": original_hash}, indent=2), encoding="utf-8")
    log("  [patch] Accurate -> extract_frame_by_det on CPU; exhaustive PTS adapter installed (idempotent)")
    return True


CONFIG_TEMPLATE = {
    "Main": {
        "Language": "ch",
        "Mode": "fast",
        "GenerateTxt": False,
        "WordSegmentation": True,
        # 2 = SubtitleArea.UNKNOWN。使用显式 --area 时必须保持 UNKNOWN，
        # 否则引擎会裁剪画面，导致坐标与选区不在同一坐标系里。
        "SubtitleArea": 2,
        "SubtitleAreaDeviationRate": 0,
        "DropScore": 75,
        "ThresholdTextSimilarity": 80,
    }
}


def write_config(workdir: Path, language: str = "ch", mode: str = "fast",
                 generate_txt: bool = False, log=None) -> Path:
    up = engine_dir(workdir)
    cfg_dir = up / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg = json.loads(json.dumps(CONFIG_TEMPLATE))
    cfg["Main"]["Language"] = language
    cfg["Main"]["Mode"] = mode
    cfg["Main"]["GenerateTxt"] = generate_txt
    if mode == "accurate":
        cfg["Main"].update(WordSegmentation=False, DropScore=0,
                            ThresholdTextSimilarity=100, HardwareAcceleration=False)
    p = cfg_dir / "config.json"
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=4), encoding="utf-8")
    if log:
        log(f"  [config] {p} (Language={language}, Mode={mode})")
    return p


# --------------------------------------------------------------------------- #
# 依赖安装
# --------------------------------------------------------------------------- #

def install_deps(python: Path, workdir: Path, pip_index: str | None = None, log=print) -> bool:
    up = engine_dir(workdir)
    req = up / "requirements.txt"
    idx = ["-i", pip_index] if pip_index else []

    log("  安装 paddlepaddle（CPU 版，约 100MB）…")
    r1 = subprocess.run(
        [str(python), "-m", "pip", "install", "paddlepaddle==3.3.1", *idx],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    if r1.returncode != 0:
        log("  paddlepaddle 安装失败：\n" + r1.stdout.decode("utf-8", "replace")[-2000:])
        return False

    if req.exists():
        log("  安装引擎依赖（paddleocr / pyside6 等，约 400MB）…")
        r2 = subprocess.run(
            [str(python), "-m", "pip", "install", "-r", str(req), *idx],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        if r2.returncode != 0:
            log("  依赖安装失败：\n" + r2.stdout.decode("utf-8", "replace")[-3000:])
            return False
    own_req = Path(__file__).resolve().parents[2] / "requirements.txt"
    r3 = subprocess.run([str(python), "-m", "pip", "install", "-r", str(own_req), *idx])
    if r3.returncode:
        return False
    arch = subprocess.check_output([str(python), "-c", "import platform;print(platform.machine())"], text=True).strip()
    log(f"  Runtime architecture: {arch}; Paddle inference backend: CPU")
    if sys.platform == "darwin" and arch != "arm64":
        raise RuntimeError("Apple Silicon requires a native ARM64 Python; refusing a Rosetta runtime.")
    frozen = subprocess.check_output([str(python), "-m", "pip", "freeze"], text=True)
    (workdir / "requirements-installed.txt").write_text(frozen, encoding="utf-8")
    return True


def create_venv(python: str, workdir: Path, log=print) -> Path | None:
    py = venv_python(workdir)
    if py.exists():
        log(f"  虚拟环境已存在：{py}")
        return py
    log(f"  创建虚拟环境：{workdir / 'venv'}")
    r = subprocess.run(
        [python, "-m", "venv", str(workdir / "venv")],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    if r.returncode != 0:
        log("  创建虚拟环境失败：\n" + r.stdout.decode("utf-8", "replace")[-2000:])
        return None
    return py if py.exists() else None


def _run_python_version(python_cmd: str) -> tuple[bool, str]:
    """真正执行一次候选解释器来判断版本，而不是相信它的文件名。

    Windows 上 `WindowsApps\\python3.EXE` 是应用商店占位符：文件存在、`shutil.which`
    能找到，但执行后输出为空。只按文件名挑选会踩这个坑。
    """
    try:
        out = subprocess.run(
            python_cmd.split() + ["-c", "import sys;print('%d.%d'%sys.version_info[:2])"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"无法执行（{type(exc).__name__}）"
    raw = out.stdout.decode("utf-8", "replace").strip()
    if out.returncode != 0 or not raw:
        return False, "执行后拿不到版本号（可能是应用商店占位符）"
    try:
        major, minor = (int(x) for x in raw.split("."))
    except ValueError:
        return False, f"输出无法解析：{raw[:40]!r}"
    return (major, minor) >= (3, 12), f"{major}.{minor}"


def check_python_version(python_cmd: str) -> tuple[bool, str]:
    """兼容旧名字；等价于 :func:`_run_python_version`。"""
    return _run_python_version(python_cmd)


def find_python() -> tuple[str | None, str]:
    """找到第一个真正可用的 Python 3.12+。

    返回 ``(命令, 说明)``；找不到时命令为 ``None``，说明里列出所有尝试过的候选，
    方便用户直接照着报错去装/去指定 ``--python``。
    """
    candidates: list[str] = []
    if os.name == "nt" and shutil.which("py"):
        candidates += ["py -3.13", "py -3.12", "py -3"]
    candidates += ["python3.13", "python3.12", "python3", "python"]
    # 用户就是用某个解释器把 hardsub.py 跑起来的，它一定存在且可用
    if sys.executable:
        candidates.append(sys.executable)

    tried: list[str] = []
    seen: set[str] = set()
    for cand in candidates:
        exe = cand.split()[0]
        if exe not in ("py",) and not shutil.which(exe) and cand != sys.executable:
            continue
        if cand in seen:
            continue
        seen.add(cand)
        ok, ver = _run_python_version(cand)
        tried.append(f"{cand} → {ver}")
        if ok:
            return cand, ver
    return None, "; ".join(tried) if tried else "没有找到任何 python 命令"


def is_ready(workdir: Path) -> bool:
    up = engine_dir(workdir)
    return (up / "backend" / "main.py").exists() and venv_python(workdir).exists()


def smoke_test(workdir: Path, log=print) -> bool:
    """Verify native imports, model paths and a real OCR inference."""
    code = (
        "import sys,os;"
        "sys.path.insert(0,os.getcwd());"
        "from backend.config import config;"
        "from backend.tools.paddle_model_config import PaddleModelConfig;"
        "from backend.tools.hardware_accelerator import HardwareAccelerator;"
        "mc=PaddleModelConfig(HardwareAccelerator.instance());"
        "print('LANG',config.language.value);"
        "print('MODE',config.mode.value);"
        "print('DET_OK',os.path.exists(mc.DET_MODEL_PATH or ''));"
        "print('REC_OK',os.path.exists(mc.REC_MODEL_PATH or ''));"
    )
    code += '''
from PIL import Image, ImageDraw, ImageFont
import numpy as np
image = Image.new('RGB', (640, 130), (16, 20, 32))
font = ImageFont.truetype('backend/tools/NotoSansCJK-Bold.otf', 38)
ImageDraw.Draw(image).text((40, 35), 'Hello', font=font, fill='white')
if config.mode.value == 'accurate':
    from pathlib import Path
    from hardsublib.accurate import ServerOCR
    ocr = ServerOCR(Path('backend/models/V5').resolve(), 640)
    lines, _ = ocr(np.asarray(image)[:, :, ::-1].copy())
else:
    from backend.tools.ocr import OcrRecogniser
    _, rec = OcrRecogniser().predict(np.asarray(image)[:, :, ::-1].copy())
    lines = [text for text, score in rec]
print('OCR_TEXT', repr(lines))
assert lines == ['Hello'], 'Real OCR smoke test failed'
print('OCR_OK True')
'''
    from .env import engine_env

    r = subprocess.run(
        [str(venv_python(workdir)), "-c", code],
        cwd=str(engine_dir(workdir)),
        env=engine_env(workdir),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300,
    )
    out = r.stdout.decode("utf-8", "replace")
    ok = r.returncode == 0 and all(token in out for token in ("DET_OK True", "REC_OK True", "OCR_OK True"))
    log("  自检：" + ("通过" if ok else "失败"))
    for line in out.splitlines():
        if line.startswith(("LANG", "MODE", "DET_OK", "REC_OK", "OCR_", "[accurate]")):
            log("    " + line)
    if not ok:
        log(out[-2000:])
    return ok
