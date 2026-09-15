# CLAUDE.md

**必须完整阅读 [`AGENTS.md`](AGENTS.md) 并严格遵循其中的操作规程。** 本文件只是入口提示，不重复其内容。

@AGENTS.md

## 一句话说明

把视频里**烧录在画面上的硬字幕** OCR 成 SRT，再用 AI **对着画面逐条校对**。
视频本身有文本字幕轨时**不要 OCR**，直接抽字幕流。

## 五条最致命的硬约束（违反必失败）

1. **工作目录必须纯 ASCII、不含空格**（Windows `C:\hardsub`，Linux/macOS `~/.hardsub`）。
2. **Python 3.12+**。
3. **`PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False`** —— 否则 PaddlePaddle 3.3.1 在 CPU 上必崩
   （`ConvertPirAttribute2RuntimeAttribute not support ... onednn_instruction.cc:118`；
   注意 `FLAGS_use_mkldnn=0` **无效**）。
4. **喂 stdin 必须是无 BOM 的 UTF-8** —— 否则路径变成 `'\ufeffC:\...'`，
   `cv2.VideoCapture` 打不开，日志报 `帧数：0.0`。
5. **每个视频都要有超时看门狗**，超时用 `taskkill /PID <pid> /T /F` 杀**进程树** ——
   引擎 OCR 出错时会静默假死，表面是进度条不动，实际第一帧就崩了。

## 延伸阅读

- 命令接口（权威）：[`docs/CLI.md`](docs/CLI.md)
- 踩坑与排障：[`docs/PITFALLS.md`](docs/PITFALLS.md)
- 真实复杂场景：[`docs/CASES.md`](docs/CASES.md)
- 提示词怎么用：[`prompts/README.md`](prompts/README.md)
