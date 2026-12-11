# AGENTS.md — 给 AI 代理的操作规程

> 这是本仓库**唯一的权威操作手册**。`CLAUDE.md` 与其它工具配置都指回这里。
> **命令接口以 [`docs/CLI.md`](docs/CLI.md) 为准**；本文件讲的是「按什么顺序做、哪些地方必失败、交付什么」。
>
> 目标读者是 AI coding agent。请**机械地按第 2 节的编号流程执行**，不要跳步。

---

## 0. 这个工具是什么

### English-only movies / Accurate mode

For English-only movie subtitles use `--lang en --mode accurate`, following
`docs/APPLE-SILICON.md`. The bilingual two-line contract below applies to bilingual
material only. English entries preserve **all original English line breaks** and
never require a Chinese line. The English procedure below takes precedence
over the bilingual pack layout and prompts in later sections.

When the user selects automatic review, use `movie` with one reviewer flag
or resume the existing pack with `ai-review --pack`. See
[automatic review](docs/AUTOMATIC-REVIEW.md). New automatic runs use selective
image review and full text diagnostics. Respect `--review-mode exhaustive`
when requested. Distinguish OCR-only entries from independent image readings
in reports. Never substitute a different provider or publish a staged file
after an incomplete review. Otherwise follow the manual steps below.

1. Run `review --lang en` with an empty output directory. In a fresh context,
   follow only its `PROMPT.md` before reveal. Inspect every E and C image, then
   fill in `transcription.json` with exact first readings. Do not look at the SRT,
   OCR reports or prior answers first. No need to inspect every decoded frame.
2. Run `reveal --pack DIR` and follow `comparison/COMPARE.md`. Reopen every
   disagreement on the enlarged original and inspect neighboring frames.
   Use `third-opinion.json` only if a character remains ambiguous. Tesseract
   never votes, changes text or triggers rechecks. Preserve literal wording,
   punctuation, capitalization, line breaks and visible errors. Never guess.
3. Save a separate reviewed SRT and report, then run lint, split and proofread
   with `--lang en`. Follow the generated diagnostic prompt. Never rewrite
   or translate a subtitle during that pass.

Accurate mode uses the setup-patched VSE `extract_frame_by_det()` on CPU and a
Hardsub adapter that OCRs every decoded frame with PP-OCRv5 server models. Require
the successful `.accuracy.json` report and full `.frames.jsonl` coverage before
claiming exhaustive processing. PTS timestamps replace average-FPS arithmetic.
Total timeout defaults to unlimited for Accurate; the configurable no-progress
watchdog remains enabled. Fast/Auto keep the original VSE algorithms. Patches
belong in setup, never in manual edits to the downloaded engine.

On macOS, English Accurate extractions may optionally go through `refine`
before `review`. Use the source subtitle colors, retain the raw audit and follow
the visual draft's `PROMPT.md`. Inspect every numbered subtitle and every extra
C-numbered check against source pixels, including excluded lines and gaps.
The visual SRT must match the raw bytes. Color exclusions, cleaned OCR and
spacing votes are suggestions. Verify uncertain boundaries
against the source PTS. See `docs/CLI.md` and `docs/APPLE-SILICON.md`.

For `refine --deep`, follow `docs/DEEP-REVIEW.md`. Inspect the boundary
sheet for every event and check, with special attention to short captions,
changes within a cue and missing second lines. A median or majority reading
can be wrong. Use original screenshots and document unresolved differences.

把视频里**烧录在画面上的硬字幕**（hardcoded / hardsub）OCR 成 SRT，
再用 AI **对着画面逐条校对**，最后做一次语言层面的通畅性与逻辑检查。

**它不是语音识别工具**：如果视频里根本没有画面字幕，本项目做不了，请改用 ASR（Whisper 之类）。
**它也只有在没有文本字幕轨时才有意义**：有字幕轨就直接抽，准确率 100%（见第 3 节）。

核心价值在第 8 步：OCR 一定会出错，错法还有规律；本项目把**每一条字幕对应的画面帧**打包好，
逼着 AI 拿画面说话，而不是靠猜。

---

## 1. 环境硬约束（违反任何一条都必失败，先读这一节）

| # | 约束 | 值 / 做法 | 违反后的症状 |
|---|---|---|---|
| 1 | **工作目录必须纯 ASCII、不含空格** | Windows: `C:\hardsub`<br>Linux/macOS: `~/.hardsub` | 「视频能打开但帧数读成 0」；或「模型加载失败，只打印一行看不懂的日志」。`hardsub` 会在入口直接拦住 |
| 2 | **Python 3.12+** | 3.12 / 3.13 均可（已实测） | 引擎 import 失败 |
| 3 | **`PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False`** | 必须设 | PaddlePaddle 3.3.1 在 CPU 上**必崩** |
| 4 | **`PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`** | 必须设 | PaddleX 启动时联网自检，卡很久或直接失败 |
| 5 | **`PYTHONPATH=<workdir>/video-subtitle-extractor`** | 必须设 | 引擎用 `multiprocessing` spawn 子进程，子进程 import 不到 `backend` 包 |
| 6 | **喂给 stdin 的内容必须是「无 BOM 的 UTF-8」** | 写文件时用 UTF-8 no-BOM，再把文件句柄接到子进程 stdin | 视频路径被读成 `'\ufeffC:\...'`，`cv2.VideoCapture` 打不开，日志显示 `帧数：0.0` |
| 7 | **每个视频都要有超时看门狗，超时用 `taskkill /PID <pid> /T /F` 杀进程树** | 见下方示例 | 引擎 OCR 出错时会**静默假死**（详见 1.2） |

### 1.1 约束 3 的报错原文（认这个）

```
NotImplementedError: (Unimplemented) ConvertPirAttribute2RuntimeAttribute not support
[pir::ArrayAttribute<pir::DoubleAttribute>] (onednn_instruction.cc:118)
```

⚠️ **`FLAGS_use_mkldnn=0` 是无效的**，只有 `PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False` 管用。
（`hardsub` 已在内部统一注入，只有你手动跑引擎脚本时才需要自己带上。）

### 1.2 约束 7 为什么必须存在

引擎的 OCR 消费者线程捕获异常后只是 `break`，而生产者线程还阻塞在任务队列上，
主进程的 `join()` **永远不会返回**。

表面现象是「进度条停在某个百分比不动了」，**实际上第一帧就崩了**。
所以不能只靠"等"，必须设超时并**杀整棵进程树**（只杀父进程会留下孤儿子进程继续占 CPU）。

### 1.3 手动驱动引擎时的正确写法（PowerShell 示例）

```powershell
$Repo = "C:\hardsub\video-subtitle-extractor"
$Py   = "C:\hardsub\venv\Scripts\python.exe"
$env:PYTHONPATH = $Repo                                   # 约束 5
$env:PYTHONIOENCODING = "utf-8"
$env:PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK = "True"       # 约束 4
$env:PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT   = "False"       # 约束 3

# 约束 6：写「无 BOM 的 UTF-8」输入文件
$stdin = "C:\hardsub\cache\stdin_1.txt"
[System.IO.File]::WriteAllText($stdin, "D:\videos\1.mp4`n445 544 0 960`n",
    (New-Object System.Text.UTF8Encoding($false)))

Set-Location $Repo
$p = Start-Process -FilePath "cmd.exe" `
     -ArgumentList "/c `"`"$Py`" backend\main.py < `"$stdin`"`"" `
     -NoNewWindow -PassThru `
     -RedirectStandardOutput "C:\hardsub\cache\log_1.txt" `
     -RedirectStandardError  "C:\hardsub\cache\log_1.err.txt"

if (-not $p.WaitForExit(1800 * 1000)) {                   # 约束 7：看门狗
    taskkill /PID $p.Id /T /F                             # 杀整棵进程树
}
```

> 这一节只是**排障参考**。正常情况请直接用 `hardsub extract`，这些它都做了。

---

## 2. 你要按这个顺序做事（编号流程）

严格按顺序执行，每一步都有明确的通过条件。

| 步 | 动作 | 通过条件 |
|---|---|---|
| 1 | **检查环境**：确认 Python ≥ 3.12；确认工作目录是纯 ASCII 且不含空格；确认第 1 节 3/4/5 三个环境变量已设 | 三项都满足，否则先修环境，别往下走 |
| 2 | `hardsub setup` | 输出「初始化完成」；失败时按提示加 `--python` 或 `--pip-index` 重试（该命令**幂等**，可直接重跑修安装） |
| 3 | `hardsub probe "<video>"` | 拿到分辨率 / 帧率 / 时长 / **有没有文本字幕轨** |
| 4 | **决定路线**（见第 3 节） | 确定为「硬字幕 OCR」才继续；是软字幕或无字幕就停下来告诉用户 |
| 5 | `hardsub area --video "<video>"`（或第 6 步用 `--auto-area` 合并） | 拿到 `ymin ymax xmin xmax`，且覆盖到中文行与英文行 |
| 6 | `hardsub extract "<video>" --area "..." --lang ch --mode fast` | 生成 `<video>.srt`；**这一步可能要跑很久**，CPU 上约与视频等长甚至更久 |
| 7 | `hardsub review --video "<video>" --srt "<video>.srt"` | 生成校对包，里面有 `PROMPT.md` / `entries.tsv` / `frames/` / `sheets/` |
| 8 | **按 `PROMPT.md` 逐条校对**（见第 6 节） | 写出 `<名称>.reviewed.srt`。**这一步不可跳过**，也**不许只抽查** |
| 9 | `hardsub lint "<名称>.reviewed.srt"` | 退出码 0（`problems` 为空）。**`notes` 不是错误**，见第 10 节说明 |
| 10 | `hardsub split "<名称>.reviewed.srt"` | 产出**单语逐条**字幕 `zh.srt` / `en.srt`，外加 `bilingual.txt`（带 `[0001]` 序号，便于定位时间轴） |
| 11 | `hardsub proofread "<名称>.reviewed.srt"` | 产出**连续文本** `zh.txt` / `en.txt`（段落间空行分隔）+ `PROOFREAD.md`（通读提示词）+ `PROOFREAD.json`（机械检查报告）。**这一步不能省**，否则第 10 节指的 `prompts/02` 就没人去跑 |
| 12 | **按 `PROOFREAD.md` 做通畅性与逻辑通读**（见第 6 节末） | 产出通读报告；确认过的内容才可交付 |
| 13 | **交付并汇报**（见第 7、9 节） | 自检清单全过；汇报里写清删除/修正/补全/推断各是什么 |

标准命令序列（复制可用）：

```bash
hardsub setup
hardsub probe   "D:/videos/1.mp4"
hardsub area    --video "D:/videos/1.mp4"
hardsub extract "D:/videos/1.mp4" --area "445 544 0 960" --lang ch --mode fast
hardsub review  --video "D:/videos/1.mp4" --srt "D:/videos/1.srt"
#   ↓ 按 review 产出的 PROMPT.md 逐条校对，写出 1.reviewed.srt
hardsub lint     "D:/videos/1.reviewed.srt"
hardsub split    "D:/videos/1.reviewed.srt"     # 逐条单语字幕，用于定位
hardsub proofread "D:/videos/1.reviewed.srt"    # 连续文本 + 机械检查 + 通读提示词
```

> 每一步都接受 `--workdir DIR`，也可用环境变量 `HARDSUB_WORKDIR`。
> `hardsub lint` 也可以在提取完就先跑一次，早点发现结构问题。

**`split` 与 `proofread` 分工不同，两个都要跑**（`docs/CLI.md` 特意强调它们
"deliberately different, not redundant"）：

| | 产物 | 形态 | 用途 |
|---|---|---|---|
| `split` | `zh.srt` / `en.srt` / `bilingual.txt` | **逐条**，带时间轴 | 定位「第几条在什么时间」，逐条比对、做单语字幕 |
| `proofread` | `zh.txt` / `en.txt` | **连续文本**，段落间空行 | 通读语句是否通畅、逻辑是否严密 |

一句话：**要定位看 `split`，要通读看 `proofread`。**
只跑 `split` 的话，"通畅性与逻辑严密性检查"这个功能等于没做。

---

## 3. 先判断：这个视频到底需不需要 OCR

`hardsub probe` 会告诉你。三条路线：

| probe 的结果 | 路线 | 做法 |
|---|---|---|
| **有文本字幕轨** | 直接抽字幕流，**不要 OCR** | `ffmpeg -i "input.mp4" -map 0:s:0 -c:s srt "output.srt"`<br>（有多个字幕轨时把 `0:s:0` 换成对应序号；先 `ffprobe "input.mp4"` 看流列表） |
| 无字幕轨，但**画面里有烧录字幕** | **本项目的主线** | 走第 2 节的第 5 步往下 |
| 无字幕轨，且**画面里也没有字幕** | 本项目不适用 | 这是语音识别（ASR）问题，告诉用户改用 Whisper / faster-whisper 之类，**不要硬做** |

判断「画面里有没有字幕」最省事的办法：用 `hardsub area` 采几帧看看，
或者让用户直接看一眼视频。拿不准就问用户，不要猜。

---

## 4. 怎么确定字幕带

**优先级**：`hardsub area` 自动测量 > 用户直接给 > 你根据采样帧目测。

* 命令：`hardsub area --video "<video>" --save-frames ./area-frames`
  把采样帧存下来可以直接看图确认。
* 结果是绝对像素 `ymin ymax xmin xmax`，正好能喂给 `extract --area`。
* 也可以按比例给：`extract --area-frac "0.82 1.0 0 1"`。

**经验值**：这类视频的字幕带在**画面底部 15% ~ 25%**。
`hardsub area` 测准了就用它；测不准（画面底部有别的固定文字时容易测偏）就手调。

**一个非常实用的技巧**：下游是按「文本框必须**完整落在**区域内」来取舍的
（`SubtitleAreaDeviationRate = 0`）。所以把 `ymin` 提到**中文字幕行的上方一点点**，
就能干净地把压在上面的滚动图形字卡排除掉，而中文行仍然完整落在区域内。
`ymax` 一般直接取到画面底部。

---

## 5. 哪些画面文字**不是**字幕（AI 最容易犯错的地方）

不要以为「底部有文字就是字幕」。实测画面里常有下列内容混进来，**它们全部要删掉**：

| 类型 | 长什么样 | 处理 |
|---|---|---|
| **滚动图形字卡** | 斜体、Title Case 的整句英文，浅色底，位于中文字幕**上方**，并**持续向上滚动** | **整段删除**。它常被 OCR 和真正的中英文拼进同一条 |
| **素材水印** | 例如 `图片素材来源于网络`，常出现在左下角，会**截断**成 `图片素材`、`图片素材来源于网`、`图片素材来源于网丝`… | 全部删除。若水印夹在行中间，**只删水印、保留真正的中英文** |
| **书籍封面 / 文献标题** | 例如 `《中国传统色彩文化中的黄色审美文化研究》`，通常带书名号、位于画面一侧 | 删除 |
| **文物 / 示意图标注** | 画面里指着某个器物的说明小字，位置随图变动 | 删除 |
| **台标** | 例如右上角 `From China`、左上角 `SOMETHING TO SAY` | 删除（通常已在选区外，但务必确认） |
| **标题卡** | 片头/片尾的整屏大字，例如 `This is China's Purple Color` | 删除。除非它同时就是那一段的英文字幕 |
| **竖排署名** | 例如右侧竖排 `@赵一娃 Eva` | 删除 |

**唯一的判据**：只有「**固定位置的中文描边大字行**」和「**画面最底部黑框里的英文行**」才是字幕。

---

## 6. AI 校对的正确姿势

1. **先看带编号的总览图** `sheets/sheet-*.png` —— 每张图上标了条目编号，一批能核对多条，效率最高。
   对可疑条目，再去看单张放大帧 `frames/`。
2. **拿不准就重抽帧**：
   ```bash
   hardsub review --video "<video>" --srt "<srt>" --at 0.2
   ```
   技巧：**滚动字卡持续上移，同一条字幕越靠后段遮挡越少**，所以默认取条目 80% 处；
   如果 80% 处仍被遮挡，就试更靠后的位置，或反过来试 `--at 0.2` 看另一种遮挡情况。
3. **看不清就放大**：加 `--width 2` 或 `--width 3`（小字号汉字尤其需要）。
4. **每一条改动都必须有帧证据，禁止凭上下文猜。** 猜出来的东西一旦进了交付物，
   比留空危害大得多。
5. **不确定的单字要显式标注为推断**，并写清依据。
   例：「该字在所有帧里都被字幕带压住，依据『色 ≠ 淫』的对照逻辑与同行英文 `pornographic` 推定」。

---

## 7. 输出契约

| 产物 | 说明 |
|---|---|
| `<名称>.srt` | `extract` 的原始 OCR 结果。**不是成品**，不要交付 |
| `<名称>.reviewed.srt` | 第 8 步校对后的结果。**这才是交付物** |
| `<名称>.zh.srt` / `.en.srt` | `split` 产出的**单语逐条**字幕（保留时间轴，便于定位） |
| `<名称>.bilingual.txt` | `split` 产出的逐条中英对照（带 `[0001]` 序号） |
| `<名称>.zh.txt` / `.en.txt` | `proofread` 产出的**连续文本**（段落间空行分隔），供 `prompts/02` 做通畅性/逻辑通读 |
| `entries.tsv` | 校对包里的逐条对照表 |
| `PROMPT.md` | `review` 产出的校对提示词，**路径已填好**，直接交给 AI |
| `PROOFREAD.md` / `PROOFREAD.json` | `proofread` 产出的通读提示词与机械检查报告 |

**格式要求（硬性）**：

* 编码 **UTF-8，无 BOM**
* SRT 时间码格式 `HH:MM:SS,mmm --> HH:MM:SS,mmm`，`end > start`，同文件内**不重叠**
* **每条恰好两行**：中文一行 + 英文一行（顺序不能反：中文在上、英文在下）
* 编号从 1 连续到最后，无跳号无重号
* 若某条原片确实只有一种语言，就只保留存在的那一行（这是允许的，见第 8 节）

---

## 8. 禁止事项（Do NOT）

1. **不要臆造画面里没有的译文。** 画面只有中文就只写中文。
   「补齐缺失的英文」是创作，不是提取——宁可留空并说明。
2. **不要改动时间码格式**，也不要为了好看去挪时间轴（除非某条时间轴明显错误，且要在汇报里说明）。
3. **不要把画面没有的语言硬造出来**，也不要"顺手"给中文配一版英文。
4. **不要直接把 OCR 原始结果当成品交付。** 第 8 步的逐条校对是必需环节，不是可选项。
5. **不要静默"修正"原片自带的笔误。** 例如 `Qing's RBG value`、语法不通的英文句子。
   先抽帧确认；画面确实如此就**保留并标注为「原片如此」**。
6. **不要只抽查。** 校对必须逐条过一遍；你可以用总览图提速，但不能跳过条目。
7. **不要手改 `<workdir>/video-subtitle-extractor/` 下的引擎代码**——
   引擎的两个 bug 由 `hardsub setup` 自动打补丁，你手改的内容会在重跑 setup 时丢失。
8. **不要编造命令或参数。** 只用 `docs/CLI.md` 里有的；不确定就去查那份文档。

---

## 9. 交付前自检清单

- [ ] `hardsub lint "<名称>.reviewed.srt"` **退出码为 0**（`notes` 不算失败，但要看一眼）
- [ ] 全文 grep 非字幕关键词为 **0 命中**（至少查：`图片素材`、`素材来源`、`From China`、`SOMETHING TO SAY`、`@`）
- [ ] 所有滚动图形字卡的内容已从字幕里清除
- [ ] 只有单一语言的条目，已逐条确认**是原片如此**，并写进汇报
- [ ] 所有**推断**出来的内容都已显式标注
- [ ] `split` 已产出 `zh.srt` / `en.srt` / `bilingual.txt`
- [ ] `proofread` 已产出 `zh.txt` / `en.txt` / `PROOFREAD.md` / `PROOFREAD.json`
- [ ] **通畅性与逻辑通读已完成**，报告已归档（含未采纳的建议及原因）
- [ ] 汇报里写清了：删除的非字幕内容（分类 + 条目号）、修正项（前 → 后）、补全项、原片如此项、推断项、抽帧核对次数
- [ ] 输出文件编码是 UTF-8 无 BOM

---

## 10. 遇到问题查哪里

| 你想知道 | 去看 |
|---|---|
| 报错怎么解决、环境怎么修、都有哪些坑 | [`docs/PITFALLS.md`](docs/PITFALLS.md) |
| 真实复杂场景长什么样、怎么处理 | [`docs/CASES.md`](docs/CASES.md) |
| 某个命令有哪些参数、参数语义 | [`docs/CLI.md`](docs/CLI.md) |
| 两个提示词分别怎么用、占位符怎么填 | [`prompts/README.md`](prompts/README.md) |
| 校对这一步具体怎么做 | [`prompts/01-review-srt.md`](prompts/01-review-srt.md) |
| 通畅性/逻辑检查怎么做 | [`prompts/02-proofread-txt.md`](prompts/02-proofread-txt.md) |

---

## 11. 目录结构

仓库（你拿到的这份代码）：

```
hardsub-extractor/
  AGENTS.md              ← 本文件（唯一权威手册）
  CLAUDE.md              → 指回本文件
  README.md / README.zh-CN.md
  LICENSE                本仓库自身代码：MIT
  THIRD-PARTY.md         第三方组件许可说明（引擎层、PaddleOCR、VideoSubFinder…）
  examples/              一次真实运行的产物：同一段 17 秒的前后对照 + 校对包
  docs/
    CLI.md               命令接口的权威定义
    PITFALLS.md          踩坑详解
    CASES.md             真实复杂场景示例
  prompts/
    README.md            两个提示词怎么用
    01-review-srt.md     逐条校对提示词（被 review 填成 PROMPT.md）
    02-proofread-txt.md  通畅性/逻辑通读提示词
  scripts/
    hardsub.py           命令行入口
    hardsub.cmd / .sh    薄包装（Windows / Linux+macOS）
    hardsublib/          内部模块
```

工作目录（默认 `C:\hardsub`，可用 `--workdir` 或 `HARDSUB_WORKDIR` 改）：

```
<workdir>/
  video-subtitle-extractor/   OCR 引擎（setup 下载并打补丁，勿手改）
  venv/                       Python 虚拟环境
  work/                       临时工作区（非 ASCII 视频会被复制到这里）
  review/<名称>/              review 命令生成的校对包
  cache/                      日志等缓存
```

---

## 12. TL;DR for agents (English)

* What: OCR **burned-in (hardcoded) subtitles** into SRT, then **verify every entry against the
  actual video frames with an AI**. Not an ASR tool.
* Order: `setup → probe → area → extract → review → (frame-by-frame review) →
  lint → split → proofread → (fluency/logic read-through)`.
* **Hard constraints (violating any one fails):**
  1. workdir must be **pure ASCII, no spaces** (`C:\hardsub`, `~/.hardsub`)
  2. **Python 3.12+**
  3. `PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False` (else PaddlePaddle 3.3.1 crashes on CPU with
     `ConvertPirAttribute2RuntimeAttribute not support ... onednn_instruction.cc:118`)
  4. `PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True`
  5. `PYTHONPATH=<workdir>/video-subtitle-extractor` (spawned children must import `backend`)
  6. stdin must be **UTF-8 without BOM**, else the path becomes `'\ufeffC:\...'` and
     `cv2.VideoCapture` reports `帧数：0.0`
  7. always use a **timeout watchdog + `taskkill /PID <pid> /T /F`**; engine layer hangs silently
* If `probe` finds a **text subtitle track, do not OCR** — extract it:
  `ffmpeg -i in.mp4 -map 0:s:0 -c:s srt out.srt`
* Subtitle band is typically the **bottom 15–25%**. Raising `ymin` just above the Chinese line
  cleanly excludes the scrolling caption graphic (boxes must fall fully inside the area).
* Not subtitles, always delete: scrolling Title-Case caption graphics, stock-footage watermarks,
  book covers, artifact/diagram labels, channel logos, title cards, vertical bylines.
* Review: look at the numbered `sheets/` first, re-grab with `--at` when unsure
  (later in an entry is usually cleaner), zoom with `--width 2|3`.
  **Every change needs frame evidence. Never guess.** Label anything inferred.
* **Never deliver raw OCR output.** Never invent a translation for a language that is not on screen.
  Preserve genuine on-screen typos and flag them as "as-broadcast".

---

## 13. 一句话

> 你的任务不是「把 OCR 结果改得像话」，而是**让每一条字幕都经得起画面核对**。
> 拿不准就抽帧；抽帧还看不清，就如实标注为推断，**不要猜**。
