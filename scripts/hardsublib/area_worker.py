# -*- coding: utf-8 -*-
"""字幕带自动探测的工作进程。

**必须**以 `<workdir>/venv` 的 Python 运行，且 cwd = 引擎项目根目录、
PYTHONPATH 含引擎项目根目录（因为要 import 引擎的 backend 包）。

复用引擎已经封装好的 `OcrRecogniser`（它内部处理了 PaddleOCR 3.x 的
模型名匹配问题，自己直接调 PaddleOCR 会抛
`AssertionError: Model name mismatch, please input the correct model dir.`）。

输出：一行 JSON 到 stdout。
"""
from __future__ import annotations

import argparse
import json
import os
import sys


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--samples", type=int, default=8)
    ap.add_argument("--save-frames", default="")
    ap.add_argument("--bottom-frac", type=float, default=0.45,
                    help="只 OCR 画面下方这个比例的区域")
    ap.add_argument("--min-score", type=float, default=0.60)
    ap.add_argument("--pad", type=int, default=6)
    args = ap.parse_args()

    import cv2
    from backend.tools.ocr import OcrRecogniser, get_coordinates
    from backend.tools.hardware_accelerator import HardwareAccelerator

    cap = cv2.VideoCapture(args.video)
    if not cap.isOpened():
        print(json.dumps({"ok": False, "error": f"无法打开视频: {args.video}"}))
        return 0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if total <= 0 or w <= 0 or h <= 0:
        print(json.dumps({"ok": False, "error": "读取不到视频元信息（帧数/分辨率）"}))
        return 0

    # 均匀采样，但避开片头片尾（那里常有标题卡/黑屏）
    n = max(2, args.samples)
    fracs = [0.06 + (0.88 * i / max(1, n - 1)) for i in range(n)]
    frame_nos = [min(total - 1, max(0, int(total * f))) for f in fracs]

    ocr = OcrRecogniser()
    ocr.hardware_accelerator = HardwareAccelerator.instance()

    y_cut = int(h * (1.0 - args.bottom_frac))
    row_hits = [0] * h          # 每一行被多少个帧的文本框覆盖
    box_rows: list[tuple[int, int]] = []
    saved: list[str] = []
    frame_texts: list[list[str]] = []

    if args.save_frames:
        os.makedirs(args.save_frames, exist_ok=True)

    for fn in frame_nos:
        cap.set(cv2.CAP_PROP_POS_FRAMES, fn)
        ok, frame = cap.read()
        if not ok:
            continue
        crop = frame[y_cut:h, :]
        try:
            dt_box, rec_res = ocr.predict(crop)
        except Exception as exc:  # 单帧失败不影响整体
            sys.stderr.write(f"[area] frame {fn} OCR 失败: {exc}\n")
            continue
        texts: list[str] = []
        for box, (text, score) in zip(dt_box, rec_res):
            if float(score) < args.min_score:
                continue
            (xmin, xmax, ymin, ymax) = get_coordinates([box])[0]
            # 换回整帧坐标
            ymin_abs = ymin + y_cut
            ymax_abs = ymax + y_cut
            box_rows.append((ymin_abs, ymax_abs))
            for y in range(max(0, ymin_abs), min(h, ymax_abs + 1)):
                row_hits[y] += 1
            texts.append(text)
        frame_texts.append(texts)
        if args.save_frames:
            p = os.path.join(args.save_frames, f"{fn:07d}.png")
            cv2.imwrite(p, frame)
            saved.append(p)

    cap.release()

    if not box_rows:
        print(json.dumps({
            "ok": False,
            "error": "采样帧里没有识别到任何文本，无法推断字幕带。请用 --area 手动指定。",
            "width": w, "height": h, "samples": len(frame_texts),
        }, ensure_ascii=False))
        return 0

    # 阈值：至少出现在 1/4 的采样帧里才算"稳定出现的字幕带"
    threshold = max(1, int(round(len(frame_texts) * 0.25)))
    cand = [y for y in range(y_cut, h) if row_hits[y] >= threshold]
    if not cand:
        cand = [y for y in range(y_cut, h) if row_hits[y] >= 1]
    if not cand:
        print(json.dumps({"ok": False, "error": "推断字幕带失败", "width": w, "height": h}))
        return 0

    # 第一步：用「密度」定位字幕的**核心**。
    #
    # 画面里除了字幕还有别的东西——竖排署名、左上角标题、器物标注，它们也各自出现在
    # 好几帧里。字幕的特征是**反复出现在固定的那几行**，所以「每行命中数均值」最高的
    # 窗口就是字幕核心；向上扩到稀疏的署名区会把均值拉低，从而被自然排除。
    # （直接用 min/max 会测出 5.mp4 的 293..544，几乎半屏。）
    min_h = max(6, int(h * 0.06))
    max_h = max(min_h + 2, int(h * 0.25))
    best_score, core_top, core_h = -1.0, None, 0
    for hh in range(min_h, max_h + 1, 2):
        for top in range(y_cut, h - hh + 1):
            mean = sum(row_hits[top:top + hh]) / hh
            if mean >= best_score:            # 同分保留更高的窗口（更完整）
                best_score, core_top, core_h = mean, top, hh
    if core_top is None:                      # 极端情况兜底
        core_top, core_h = max(cand), 1

    # 第二步：从核心向外扩张，把完整字幕块包进来。
    #
    # 这一步不能省，而且刻意偏保守：下游的判据是「文本框必须**完整落在**区域内」
    # （SubtitleAreaDeviationRate = 0）。区域**太窄**会静默丢掉整行字幕——比如
    # 只圈住中文行、把下面的英文行整体丢掉；区域**太宽**只是多带进一些场景文字，
    # 而那正是 review 环节要清理的东西。两者代价不对称，所以宁可宽一点。
    #
    # 但也不能无脑扩：场景文字（署名、图注）同样会出现在好几帧里。所以扩张行必须
    # **几乎每帧都出现**（接近峰值密度），并且整条带的高度封顶。
    # 上下用不同的门槛，因为两侧的风险不对称：
    #   * 上方放宽 → 会把**滚动图形字卡**圈进来，那是最大的污染源 → 严格
    #   * 下方放宽 → 最多多带进底部的水印/图注，而 review 环节本来就要清它们 → 宽松
    # 反过来说，下方收得太紧会把**英文行整行丢掉**（它就在中文行下面），这个失误更严重。
    peak_hits = max(row_hits) if row_hits else 1
    grow_thr_up = max(threshold, int(round(peak_hits * 0.6)))
    grow_thr_down = threshold
    max_total = int(h * 0.32)
    gap_tol = max(4, int(h * 0.015))

    y0, y1 = core_top, core_top + core_h - 1
    gap = 0
    for y in range(core_top, y_cut - 1, -1):
        if row_hits[y] >= grow_thr_up and (y1 - y + 1) <= max_total:
            y0, gap = y, 0
        else:
            gap += 1
            if gap > gap_tol:
                break
    gap = 0
    for y in range(core_top + core_h - 1, h):
        if row_hits[y] >= grow_thr_down and (y - y0 + 1) <= max_total:
            y1, gap = y, 0
        else:
            gap += 1
            if gap > gap_tol:
                break

    # 第三步：留足上下余量，吸收字形的升部/降部
    pad = max(args.pad, int(h * 0.02))
    ymin = max(0, y0 - pad)
    ymax = min(h, y1 + 1 + pad)
    result = {
        "ok": True,
        "width": w,
        "height": h,
        "fps": float(cap.get(cv2.CAP_PROP_FPS) or 0),
        "ymin": ymin,
        "ymax": ymax,
        "xmin": 0,
        "xmax": w,
        "area": f"{ymin} {ymax} 0 {w}",
        "samples": len(frame_texts),
        "boxes": len(box_rows),
        "threshold": threshold,
        "peak_row": max(cand, key=lambda y: row_hits[y]),
        "core_top": core_top,
        "core_height": core_h,
        "grow_threshold_up": grow_thr_up,
        "grow_threshold_down": grow_thr_down,
        "max_total_height": max_total,
        "row_hits_max": max(row_hits) if row_hits else 0,
        "saved_frames": saved,
        "sample_texts": frame_texts,
    }
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
