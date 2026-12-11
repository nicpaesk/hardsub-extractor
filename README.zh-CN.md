> 此分支新增了适用于 Apple Silicon 的英语硬字幕提取和逐条校对流程。请参阅[英文入门指南](README.md)、[命令参考](docs/CLI.md)和[路线图](ROADMAP.md)。下文保留原项目的双语说明。

<div align="center">

# hardsub-extractor

**在任意一台只有 CPU 的机器上，把视频里烧录的中英双语硬字幕提取成 SRT，再让 AI 对着视频画面逐条校对。**

硬字幕提取 · 硬字幕 OCR · 中英双语字幕 · **不需要显卡** · **不需要 API Key** · 提取全程离线 · 当字幕是"画在画面上的"而不是"说出来的"时，它就是 Whisper 的替代方案

[English](README.md) · [简体中文](README.zh-CN.md)

![License](https://img.shields.io/badge/License-MIT-yellow)
![Python](https://img.shields.io/badge/Python-3.12%2B-blue)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-green)
![CPU only](https://img.shields.io/badge/GPU-%E4%B8%8D%E9%9C%80%E8%A6%81-success)
![No API key](https://img.shields.io/badge/API%20Key-%E4%B8%8D%E9%9C%80%E8%A6%81-informational)
![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)

真实产物，不是示意图——这是 `hardsub review` 生成的带编号总览图（一格 = 一条字幕，
角标上烧了编号、时间码和识别出的文字）：

<p align="center">
  <img src="examples/review-pack/sheets/sheet-02.jpg" alt="hardsub review 带编号总览图" width="900"/>
</p>

在这一帧里，AI 一眼就能看出：那行斜体、Title Case 的英文
（`Young People Dress In Red Clothing And Wear Red Wooden Clogs, ...`）是**画面上的滚动字卡，
不是字幕**；而白色描边的中文行、以及画面最底部黑框里的英文行，才是真正的字幕。

完整的 17 秒实录——6 类典型缺陷、逐条前后对照、每一处都附画面帧——在
[`examples/README.md`](examples/README.md)。

</div>

---

## 目录

- [为什么做这个](#为什么做这个)
- [核心亮点](#核心亮点)
- [工作原理](#工作原理)
- [环境要求](#环境要求)
- [快速开始](#快速开始)
- [命令用法](#命令用法)
- [AI 校对闭环](#ai-校对闭环)
- [输出文件](#输出文件)
- [实测数据](#实测数据)
- [常见问题排查](#常见问题排查)
- [FAQ](#faq)
- [模型推荐](#模型推荐)
- [给 AI 代理](#给-ai-代理)
- [参与贡献](#参与贡献)
- [许可](#许可)
- [致谢](#致谢)
- [关键词](#关键词)

---

## 为什么做这个

市面上大多数「视频 → 字幕」工具，解决的是另一个问题。

**Whisper 系工具做的是语音识别**，转写的是**说出来的话**。但中文视频里有很大一部分——纪录片、
文化短片、品牌片、课程录像、二次搬运——字幕是**烧录进画面**的：文字被排版、渲染成了画面像素。
它不是音频，而且往往连"转写"都不是：**英文行常常是对中文行的改写**，两边还都可能为了长度删改。
对这类视频跑 ASR，你拿到的是**和画面上不一样的另一段文字**——措辞不同、标点不同、断行也不同。
如果你要的是**画面上真实显示的那条字幕**，只有一条路：OCR 画面。

**现有的硬字幕 OCR 工具，各自都缺一块。** 有的只有 GUI，没法脚本化、没法交给 agent 驱动；
多数**完全没有校对环节**，OCR 出来什么样就给你什么样，指望你自己发现某个滚动字卡悄悄毁掉了
二十条字幕；很多默认你有独显，在笔记本上直接翻车；而且几乎所有工具都把「画面上哪些文字
**才算**字幕」当作细枝末节，可这恰恰是整件事的核心难点。

`hardsub-extractor` 就是围绕这个缺口做的一个 CLI：

1. **纯 CPU、离线**运行，不需要 API Key，不调用任何云端 OCR；
2. 它**不假装 OCR 是对的**——而是把**证据打包好**（每条字幕对应一张画面帧 + 带编号的总览图），
   让 AI 或人可以**拿画面逐条核对**；
3. 最后再对缝合起来的文本做一遍**语言层面**的检查——因为 SRT 这种按条切碎的格式，
   根本不适合判断一段话通不通顺。

---

## 核心亮点

### 1. 低硬件要求：任意 CPU，无显卡、无 CUDA、无云端

提取 100% 本地完成：**VideoSubFinder** 找出真正含字幕的帧，**PaddleOCR PP-OCRv5** 负责识别。
不上传任何内容，也不产生 OCR API 账单。

以下是本项目的开发与实测机器——**Intel i5-14600K / 64 GB 内存 / 完全没有 NVIDIA 显卡**
（只有 Intel UHD 770 核显）：

| 项目 | 实测 |
|---|---|
| OCR 推理 | CPU 上约 **0.6~1.2 秒/帧** |
| 提取速度 | `--mode fast` 下每个 3~4 分钟视频约 **7 分钟** |
| 我们那次 5 个视频 | **18 分 53 秒的视频 → 合计约 37 分钟** |
| 峰值内存 | 单个 OCR 工作进程约 600 MB |

不需要独显，不需要装 CUDA，不需要折腾驱动。

### 2. AI 自动 review 字幕准确度——内置环节，不是外挂

对画面排版文字做 OCR，效果不错，但**永远不可能全对**。所以 `hardsub review` 会生成一个**校对包**：

- **每条字幕对应一张画面帧**，在该条目内的可配置位置抽取
- **带编号的总览图**——一张图放多条，每帧都标着它的条目编号
- `entries.tsv`——条目号、时间码、中文行、英文行
- `PROMPT.md`——**路径已全部填好**的校对提示词，直接交给模型即可

校对者看着画面改文字。我们那次 5 个视频一共用掉**约 800 张画面帧**，是逐条过的，不是抽查。

### 3. 自动截取对应视频片段核验——定位到帧，不是抽查

每条字幕都绑定自己的时间码，帧就是**从那个时刻**抽出来的。某条看不清，就在条目内换个位置
重新抽（`--at`），或者放大再看（`--width 2|3`）。

精度是**帧级**的：30fps 下就是 **0.033 秒**。我们实际用它把某条字幕的中途换句精确定位到了
**第 5839 帧**——那一帧中文换了、英文没换——并据此把该条拆成了两条。

---

## 工作原理

```
  video.mp4
      │
      ▼
  probe ──────────────► 视频本身有没有文本字幕轨？
      │                   └─► 有 → 直接用 ffmpeg 抽出来，别做 OCR
      ▼
  暂存到纯 ASCII 工作目录            （OCR 引擎在非 ASCII 路径下会失败）
      │
      ▼
  area  ──────────────► 量出烧录字幕所在像素带 → "445 544 0 960"
      │
      ▼
  extract
      ├─ VideoSubFinder：图像差分找出画面里真正出现字幕的帧
      ├─ PaddleOCR PP-OCRv5（mobile 轻量模型）：本地检测 + 识别，纯 CPU
      ├─ Levenshtein + 图像相似度：合并重复帧，保留最长文本
      └─ 把中文行和英文行分开
      │
      ▼
  name.srt ──► lint                    （结构与语言体检，可做 CI 门禁）
      │
      ▼
  review ─────────────► 校对包：frames/ + 带编号的 sheets/ + entries.tsv + PROMPT.md
      │
      ▼
  AI / 人工 逐帧核对                    ◄── 决定最终质量的就是这一步
      │
      ▼
  name.reviewed.srt
      │
      ├─► split ─────► name.zh.srt / name.en.srt / name.bilingual.txt   （逐条，带时间轴）
      │
      └─► proofread ─► name.zh.txt / name.en.txt + PROOFREAD.md         （连续文本 + 机械检查）
```

**为什么不用 Whisper？** 一句话：ASR 还原的是**语音**，OCR 还原的是**排版文字**。如果视频里压根
没有烧录字幕，那本项目就不适用——请用 ASR。

---

## 环境要求

| | |
|---|---|
| **系统** | Windows（主要平台，已端到端验证）、Linux、macOS |
| **Python** | **3.12 或更高**（3.13 亦可）——OCR 引擎的硬性要求 |
| **显卡** | **不需要。** 不用 CUDA，不用 DirectML，不用装任何厂商驱动 |
| **磁盘** | 虚拟环境 + 依赖 + PP-OCRv5 模型，约 5 GB |
| **网络** | 只有 `hardsub setup` 需要联网；提取阶段完全离线 |
| **工作目录** | **必须纯 ASCII、不含空格**——默认 `C:\hardsub`（Windows）/ `~/.hardsub`（Linux、macOS） |

> **为什么有这条路径规则？** VideoSubFinder、PaddleOCR 和引擎 CLI 在非 ASCII 路径下都会失败，
> 而且**报错信息里从来不提路径**。最典型的症状是：视频能打开，但帧数读成 `帧数：0.0`。
> `hardsub` 会在入口就校验工作目录并拒绝执行，而不是让你在三步之后去 debug。
> **你的视频可以放在任何地方**——含中文的视频路径会被自动暂存到工作目录里。

---

## 快速开始

### 1. 安装

```bash
git clone https://github.com/nicpaesk/hardsub-extractor.git
cd hardsub-extractor
```

```bat
:: Windows
scripts\hardsub.cmd setup
```

```bash
# Linux / macOS
./scripts/hardsub.sh setup
```

`setup` 会拉取并修补 OCR 引擎、创建虚拟环境、安装依赖、写入配置，最后**真跑一次 OCR 推理**
来证明装好了。它是幂等的——装坏了直接重跑一遍即可。

网络较慢时（例如国内）：

```bash
hardsub setup --pip-index https://pypi.tuna.tsinghua.edu.cn/simple
```

### 2. 提取

```bash
hardsub extract video.mp4 --auto-area
```

`--auto-area` 会先自动测量字幕带（每个视频多约 1 分钟），然后再提取。CPU 上短片通常需要几分钟；
如果机器较慢，可以把 `--timeout` 调大。

已经知道字幕带位置的话，可以跳过测量：

```bash
hardsub extract video.mp4 --area "445 544 0 960" --out out
```

### 3. 交给 AI 校对

```bash
hardsub review --video video.mp4 --srt out/video.srt
```

这会生成一个校对包（默认在 `<workdir>/review/<名称>/`）。打开里面的 **`PROMPT.md`**，
把整个目录交给 AI agent（或者你自己照着做），逐条核对。产出是 `video.reviewed.srt`——
**那个才是交付物**，OCR 原始输出只是草稿。

```bash
hardsub lint      out/video.reviewed.srt      # 结构体检
hardsub split     out/video.reviewed.srt      # 逐条的单语字幕
hardsub proofread out/video.reviewed.srt      # 连续文本 + 语言机械检查
```

---

## 命令用法

所有命令都通过薄包装调用（Windows 上是 `scripts\hardsub.cmd`，Linux/macOS 上是
`scripts\hardsub.sh`），它们只是把参数转发给 `<workdir>/venv/.../python scripts/hardsub.py "$@"`。
每个命令都接受 `--workdir DIR`，也可以用环境变量 `HARDSUB_WORKDIR`。

| 命令 | 作用 |
|---|---|
| `setup` | 一次性初始化：拉取并修补 OCR 引擎、建虚拟环境、装依赖、写配置 |
| `probe` | 体检：分辨率、帧率、时长、编码，以及**是否存在文本字幕轨** |
| `area` | 从采样帧量出烧录字幕带的位置 |
| `extract` | 从一个或多个视频提取硬字幕生成 SRT |
| `review` | 生成 **AI 校对包**：逐条画面帧、带编号总览图、提示词、TSV |
| `split` | 把双语 SRT 拆成逐条的 `zh.srt` / `en.srt` / `bilingual.txt` |
| `proofread` | 把碎片缝成连续文本，跑机械检查，并生成 AI 语义检查提示词 |
| `lint` | SRT 结构与语言体检 |

### `hardsub probe`

```bash
hardsub probe VIDEO [VIDEO ...] [--json FILE]
```

打印时长、帧率、分辨率与音视频编码，并**明确告诉你这个文件有没有文本字幕轨**。
如果有，就根本不需要 OCR：

```bash
ffmpeg -i input.mp4 -map 0:s:0 -c:s srt output.srt
```

### `hardsub area`

```bash
hardsub area --video VIDEO [--samples 8] [--json FILE] [--save-frames DIR]
```

采样若干帧、对画面下半部分做 OCR，报告「文字反复出现的那条带」——那就是烧录字幕带。
输出可以直接当 `--area "ymin ymax xmin xmax"` 用。`--save-frames` 会把采样帧存下来供你肉眼确认。
这类内容的字幕带通常在**画面底部 15%~25%**。

> **一个很实用的技巧：** 下游是按「文本框必须**完整落在**区域内」来取舍的
> （`SubtitleAreaDeviationRate = 0`）。所以把 `ymin` 提到**中文字幕行的上方一点点**，
> 就能干净地把压在上面的滚动字卡排除掉，而中文行仍然完整落在区域内。

### `hardsub extract`

```bash
hardsub extract VIDEO [VIDEO ...]
                [--area "ymin ymax xmin xmax"]
                [--area-frac "ymin ymax xmin xmax"]
                [--auto-area]
                [--out DIR]
                [--lang ch]
                [--mode fast|auto|accurate]
                [--timeout SEC]
                [--force]
```

| 参数 | 含义 |
|---|---|
| `--area` | 绝对像素区域，如 `"445 544 0 960"` |
| `--area-frac` | 同样的区域，用 0~1 的比例表示，如 `"0.82 1.0 0 1"` |
| `--auto-area` | 先对每个视频自动测量字幕带（需要 OCR，每个视频多约 1 分钟） |
| `--out DIR` | 输出目录；默认与视频同目录 |
| `--lang` | 识别语言。`ch`（默认）= **简体中文 + 中英双语**；其它取值跟随引擎（`chinese_cht`、`en`、`japan`、`ko`、`vi`、`ar`、`es`、`fr`、`de`、`ru` 等） |
| `--mode` | `fast`（默认，mobile PP-OCRv5，CPU 友好）、`auto`、`accurate`（大模型，**慢很多**） |
| `--timeout` | 单视频看门狗秒数（默认 `1800`）。引擎 OCR 工作进程可能静默挂起，看门狗会杀掉整棵进程树并报告 |
| `--force` | 已有 SRT 也重新提取 |

输出：`<out>/<name>.srt`。批量模式要求各视频分辨率与字幕带一致。

### `hardsub review`

```bash
hardsub review --video VIDEO --srt FILE [--out DIR]
               [--at 0.8] [--per-sheet 12] [--width 2] [--pad 6]
```

生成「把 OCR 结果对着画面核对」所需的一切：

```
<out>/                       （默认 <workdir>/review/<名称>/）
  PROMPT.md                  已填好所有路径的校对提示词，可直接粘贴给 AI
  entries.tsv                条目号、时间码、中文行、英文行（制表符分隔）
  frames/0001_t0000.03.jpg   每条字幕一张画面帧，取该条目 `--at` 位置
  sheets/sheet-01.jpg        带编号的总览图，每张含 `--per-sheet` 条
  original.srt               输入字幕的副本
```

| 参数 | 含义 |
|---|---|
| `--at 0.8` | 在条目内的哪个位置抽帧（0.8 = 80% 处）。**这个位置很重要**，见下文 |
| `--per-sheet` | 每张总览图包含几条 |
| `--width` | 裁剪图的放大倍数（2 = 放大 2 倍，汉字较小时很需要） |
| `--pad` | 字幕带上方留白像素 |

### `hardsub split`

```bash
hardsub split SRT [--out DIR]
```

| 文件 | 内容 |
|---|---|
| `name.zh.srt` | 仅中文字幕，**保留逐条时间轴** |
| `name.en.srt` | 仅英文字幕，同上 |
| `name.bilingual.txt` | 中英对照，带 `[0001]` 序号，用于在时间轴上定位某一句 |

`split` 是**有意保留逐条切分**的：它的用途就是「指着某一个具体时刻」。
如果你要的是可读的**连续文本**，请用 `proofread`——两个命令的分工是有意设计的，不是重复。

### `hardsub proofread`

```bash
hardsub proofread SRT [--out DIR] [--gap-ms 1200] [--max-para-chars 240]
                      [--json FILE] [--prompt-out FILE] [--fail-on-issue]
```

一句话常常被切在好几条字幕里。`proofread` 把这些碎片缝回连续文本，然后做两件事：

1. **机械（确定性）检查**，打印成报告：

   | 检查项 | 含义 |
   |---|---|
   | `missing-space-script` | 中英直接粘连，如 `在e中国`、`红色ta贯穿着`——OCR 常把装饰性拉丁字母吃进中文行。**信号最强的一项检查。** |
   | `repeated-punctuation` | 标点重复 |
   | `unbalanced-quote` | 引号／括号数量不匹配（也可能只是一句话跨了两条） |
   | `no-terminal-punctuation` | 句子缺少句末标点 |

2. **一份 AI 语义检查提示词**——写出 `PROOFREAD.md`（由 `prompts/02-proofread-txt.md` 填充），
   里面已经嵌好路径和机械检查报告，直接交给模型做**语义**层面的通读：语句是否通畅、
   术语是否一致、英文是否真的对得上中文。

产物是 `name.zh.txt` 与 `name.en.txt`（段落缝合、段间空行分隔，模型可以明确引用「第 3 段」），
外加 `name.bilingual.txt` 与 `PROOFREAD.json`。

> **关于断段：** 硬字幕中文**几乎不带句末标点**——一条三分钟的片子可能全片只有最后出现一个 `！`。
> 只按标点断段会得到一整块没法读的 800 字文本，所以段落超过 `--max-para-chars` 时会在
> **软断点**（`，、；：,;:`）处切开。因此段落合法地可能以逗号结尾，
> 「段落以逗号结尾」这一项被**有意排除**在检查之外。

只有当机械检查发现问题 **且** 传了 `--fail-on-issue` 时，退出码才是 `1`。

### `hardsub lint`

```bash
hardsub lint SRT [--json FILE] [--strict] [--max-show N]
```

分两个严重度等级，因为它们的含义完全不同：

- **`problems`**——结构性问题，几乎可以确定是错的：编号不连续、时间码非法、条目重叠、
  `end <= start`、单条超过两行、文本为空、相邻条目文本完全相同、素材水印碎片混进字幕行。
- **`notes`**——启发式提示，需要人或画面来判断：某行没有句末标点（对硬字幕**是正常的**，
  句子本来就跨条）、引号不配对（引号可能上一条开、下一条闭）、某行看起来像画面上的
  Title Case 图形字卡而不是字幕。

只有 `problems` 非空时退出码才是 `1`，这样 `lint` 可以进 CI 门禁，又不会被硬字幕本身的
「不规整」误伤。

完整参数说明见 [`docs/CLI.md`](docs/CLI.md)。

---

## AI 校对闭环

这一节是决定输出能不能用的部分。

### 为什么必须看画面

OCR 读的是**已经被渲染出来的东西**。当渲染本身就是模糊的，再强的模型盯着字符串也救不回来。
下面每一条都来自我们真实那次运行：

- 画面上有一层**滚动字卡**，悬在中文行上方，它的白框把汉字顶部切掉了。
  `在山东，人们用红线串起果实` 被 OCR 成 `川用红线事起果买`——那一帧里，像素确实已经不在了。
- 同一层字卡本身也被当成字幕读进来，产生出
  `Families Would "挂红 Hang Red Cloth Stripe" To Celebrate 有些地方要“挂红子` 这样的条目。
- 一处素材水印 `图片素材来源于网络` 被读成了**六种不同的字符串**
  （`图片素材`、`图片素材来源于网`、`图片素材来源于网丝`……）。
- 书籍封面、文物图版标签、台标、标题卡，在 OCR 眼里都和字幕长得一模一样。

这些只有画面能定案。`review` 存在的意义，就是让「去看那一帧」成为**默认动作**。

### 为什么默认取条目 80% 的位置抽帧

因为那里画面最干净。滚动字卡是**向上移动**的，所以它在条目早期遮挡中文行，越往后越清爽。
`--at 0.8` 通常能拿到可读的一帧；如果某条在 80% 处仍被遮挡，就用 `--at 0.5` 或 `--at 0.2`
重新生成一份对照。汉字偏小时加上 `--width 2` 或 `--width 3` 放大裁剪图。

### 总览图是怎么用的

`sheets/sheet-01.jpg` 把若干条目打进一张带标注的图。每帧都带着它的**条目编号**，
所以一处修改能直接对应回某一条 SRT。先看总览图比逐个打开文件快得多；只有可疑条目才下钻到
`frames/` 里的单张帧。

### 我们给校对者的指令

1. 先给画面里的每一处文字分类。这类内容的字幕带里可能同时有**三层**：滚动的 Title Case
   英文字卡 · 中文字幕（白字黑边）· 英文字幕（白字 + 半透明黑底框）。**只有后两层是字幕。**
2. 删掉所有非字幕内容。
3. 修中文误读——**拿不准就抽帧看图**，不许凭上下文猜。
4. 修英文拼写、空格与标点。
5. 补缺失的行，但**绝不替原片编造它没有的译文**。
6. 保持原有时间码；每条最多两行（中文在上、英文在下）。
7. 报告改了什么，并区分**修正**、**推断**、**原片本来如此所以保留**。

我们那次有代表性的修正：`川用红线事起果买` → `在山东，人们用红线串起果实`、`超一娃` → `赵一娃`、
`best ie` → `bestie`、`育经`/`會经` → `曾经`，另外清掉约二十处非字幕内容，
并从画面里补回了若干条提取器漏掉的字幕。

### 唯一要牢记的原则

**画面永远优先。** 读起来很漂亮的文字也可能是错的；读起来别扭的文字也可能完全正确，
因为原片自己就有笔误。当某个字在**每一帧**里都被遮挡时，诚实的做法是**说明这一点**并给出
任何还原的依据，而不是填一个看起来合理的字进去。我们那次就有一个这样的字（`淫`），
是依据「色 ≠ 淫」的对照逻辑与同行英文 `pornographic` 推定的，并在报告里明确标注为推断。

---

## 输出文件

| 文件 | 由谁产出 | 用途 |
|---|---|---|
| `name.srt` | `extract` | OCR 原始结果，双语。**只是草稿，不要直接交付** |
| `name.reviewed.srt` | 校对之后由你／AI 写出 | **交付物**。我们那次交付时命名为 `N.中英双语.srt` |
| `name.zh.srt` | `split` | 仅中文，保留逐条时间轴 |
| `name.en.srt` | `split` | 仅英文，保留逐条时间轴 |
| `name.bilingual.txt` | `split` / `proofread` | 逐条中英对照，带 `[0001]` 序号——用它定位「第几条在什么时间」 |
| `name.zh.txt` | `proofread` | 仅中文的**连续文本**，一段一块——供人通读、供 AI 检查语句与逻辑 |
| `name.en.txt` | `proofread` | 仅英文的连续文本，同上 |
| `name.frames/`、`name.sheets/` | `review` | 校对包图像：带编号总览图与逐条画面帧 |
| `entries.tsv` | `review` | 条目号、时间码、中文行、英文行 |
| `PROMPT.md` | `review` | 逐帧校对提示词，路径已填好 |
| `PROOFREAD.md` / `PROOFREAD.json` | `proofread` | 语义通读提示词与机械检查报告 |

**为什么 TXT 模式很重要。** 把两种语言分开导成连续的纯文本，才让**语句通畅性与逻辑严密性**
的检查成为可能。按条切碎的 SRT 会掩盖问题：一句话被切成四条，逐条看都正常，
合起来却读不通。缝成段落后，AI（或你）才能真正问出：这句话说完了吗？这两句是不是互相矛盾？
译文有没有跑偏？

所有产物都是 **UTF-8 无 BOM**，时间码格式为 `HH:MM:SS,mmm --> HH:MM:SS,mmm`。

---

## 实测数据

五个中国日报（China Daily）*"From China"* 系列文化短片，在一台**纯 CPU** 台式机上端到端跑完。
全部为 HEVC(H.265)、960×544、30fps，且**都没有文本字幕轨**——中英双语字幕是烧录在画面上的。

| 视频 | 时长 | 条目数 | 中英齐全 | 仅中文 | 仅英文 |
|---|---|---|---|---|---|
| `1.mp4`（红） | 3:28 | 96 | 96 | 0 | 0 |
| `2.mp4`（青） | 4:14 | 104 | 104 | 0 | 0 |
| `3.mp4`（黄） | 4:30 | 93 | 93 | 0 | 0 |
| `4.mp4`（白） | 3:21 | 86 | 86 | 0 | 0 |
| `5.mp4`（紫） | 3:20 | 73 | 56 | 16 | 1 |
| **合计** | **18:53** | **452** | **435** | **16** | **1** |

校对投入：**约 800 张画面帧，逐张看过**，每个视频配一个独立的校对 agent。

**这批数据里已知且有意的限制**——忠实于原片，而不是「修得好看」：

- `5.mp4` 第 57–72 条：片尾独白段画面上**只有中文**，所以英文行**留空**，不做机翻补齐。
  只有一种语言并不自动等于错误。
- `5.mp4` 第 1 条：画面上只有英文字幕。紫色的 `This is China's 紫色!` 是标题装饰字，不是字幕。
- `3.mp4` 第 11 条：有一个字在每一帧里都被遮挡，它是**推断出来的、并且被显式标注**，不是悄悄填上的。
- 原片自带的英文笔误予以保留（`Qing's RBG value`、`Only emperors could wearing all purple clothing.`）。

---

## 常见问题排查

**提取卡住了，进度条停在某个百分比不动。**
引擎的 OCR 工作进程已经静默死掉，而父进程在等一个永远不会返回的 `join()`。
`hardsub` 会让每次提取都在看门狗下运行、超时杀掉整棵进程树，所以你拿到的是日志而不是挂起。
但如果你把 `--timeout` 调得极大，挂起就会回来。

**报 `NotImplementedError: ... ConvertPirAttribute2RuntimeAttribute not support ... onednn_instruction.cc`**
这是 PaddlePaddle 3.3.x 在 CPU 上经 oneDNN 后端崩溃。设 `FLAGS_use_mkldnn=0` **没有用**。
真正有效的是 `PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False`，`hardsub` 会为所有子进程自动设置。

**视频能打开，但显示 `帧数：0.0`（读不到帧）。**
几乎总是路径问题——含中文、含空格，或者是喂给引擎 CLI 的 stdin 带了 UTF-8 BOM 污染了路径。
`hardsub` 强制 ASCII 工作目录、自动暂存含中文的视频路径，并以原始字节喂 stdin。

**水印或画面图形文字混进字幕了。**
要么字幕带给得太宽松，要么校对时没删干净。重新跑 `hardsub area --save-frames` 看一眼采样帧，
把 `ymin` 提到中文行稍上方，这样越过区域上边界的大框就会被拒绝。

**中文被识别错了。**
通常是遮挡而不是模型弱——滚动字卡把字顶切掉了。换个 `--at` 重新生成校对包、加大 `--width`，
并在同一条目内多比较几帧。

**`setup` 阶段 `git clone` 失败。**
`setup` 会自动降级为只下载所需文件（约 220 MB），而不是整个仓库。如果撞上 GitHub 匿名 API
限流，设置 `GITHUB_TOKEN`。

更详细的排查见 [`docs/PITFALLS.md`](docs/PITFALLS.md)，真实复杂场景见 [`docs/CASES.md`](docs/CASES.md)。

---

## FAQ

**完全不用 AI 可以吗？**
可以。`extract` → `lint` → `split` → `proofread` 都能离线跑，不需要任何模型。但那样你交付的就是
未经校对的 OCR 结果——在我们这批数据上，五个视频里大约有二十条是坏的。校对包同样适合人工拿着
看一小时。

**支持哪些语言？**
`--lang` 跟随引擎：`ch`（简体中文 + 中英双语，默认值，也是中文内容最常见的形式）、
`chinese_cht`、`en`、`japan`、`ko`、`vi`、`ar`、`es`、`fr`、`de`、`ru` 等。
非 `ch` 的语言可能需要更大的模型（`--mode auto`）。

**视频本来就有字幕轨，还需要 OCR 吗？**
**不需要，而且不应该用。** 跑 `hardsub probe`，如果它报告有文本字幕轨，直接抽取即可：
`ffmpeg -i input.mp4 -map 0:s:0 -c:s srt output.srt`。这是 100% 准确的，而且只要几秒。

**纯英文的烧录字幕视频能处理吗？**
能，用 `--lang en`。`ch` 模式是专门为「中文行在上、英文行在下」的双语版式设计的。

**和 Whisper 是什么关系？**
解决的是不同问题，不是竞品。Whisper 转写的是**语音**，本工具读的是**渲染进画面的文字**。
视频没有烧录字幕就用 Whisper；视频有烧录字幕、而且字幕和音频并不一致（很常见——画面上的英文
往往是改写过的），Whisper 给不了你画面上的文字，OCR 可以。

**为什么条目数和原始提取不一样？**
因为删掉了非字幕条目，并从画面里补回了漏掉的字幕行。这是有意为之——OCR 原始输出是草稿。

**`accurate` 模式怎么样？**
它用 PP-OCRv5 的 server 大模型替代 mobile 轻量模型。质量会好一些，但在 CPU 上**慢非常多**，
模型下载也大得多。推荐默认用 `fast`；只有 `fast` 在你的素材上确实不满意时再试 `accurate`。

**能商用吗？**
本仓库是 MIT。注意引擎是 Apache-2.0，并且打包了 PP-OCRv5 模型和 VideoSubFinder——
再分发前请核对这些组件的条款。

---

## 模型推荐

校对那一步我们用的是 **DeepSeek 4.1 Flash**，在这个环节需要的每一点上表现都很好：
速度快、看图改字准、而且在一份很长的 SRT 上下文里也稳——这一点很关键，因为一条短片就能
产生上百个条目，外加它们对应的画面帧，全都得在一次会话里处理完。

更重要的是它在最关键的那条指令上表现正确：遇到拿不准的行，它会**回去看画面**而不是猜；
遇到某个字在每一帧里确实都读不到时，它会**报告推断过程和依据**，而不是编一个看起来合理的字
填进去。这个行为正是整个校对环节的意义所在——一个会悄悄编出「看起来很像样」字幕的校对者，
比没有校对者更糟。

**因此推荐把 DeepSeek 4.1 Flash 作为校对步骤的默认模型。**

> 这是我们跑这套流程的实测体感，不是正式 benchmark。`PROMPT.md` 里的提示词与模型无关，
> 其它足够强的长上下文多模态模型应该也能胜任。

---

## 给 AI 代理

**如果你是 AI agent，请先读 [`AGENTS.md`](AGENTS.md)。** 那是本仓库唯一的权威操作手册：
精确的命令顺序、会导致静默失败的环境硬约束、什么算字幕什么算画面图形文字，以及汇报契约。
`CLAUDE.md` 也指向它。

一句话概括：
`setup → probe → area → extract → review →（AI 逐帧校对）→ lint → split → proofread →（通畅性与逻辑通读）`。

---

## 参与贡献

欢迎提 Issue 和 PR。动手前需要知道的几件事：

- `scripts/hardsub.py` 是命令行入口，`scripts/hardsublib/` 是具体实现。
- [`docs/CLI.md`](docs/CLI.md) 是**冻结的接口契约**。**改了参数就要在同一个 PR 里更新它。**
- [`AGENTS.md`](AGENTS.md) 是操作流程的唯一权威来源，请不要在别处复制它的内容。
- 带复现步骤的真实失败案例放在 [`docs/CASES.md`](docs/CASES.md)，环境坑放在
  [`docs/PITFALLS.md`](docs/PITFALLS.md)。这两个文件很适合记录你新踩到的坑。
- 请不要提交大体积媒体文件（样片、抽帧结果、演示录屏）——这个仓库要保持轻量。

---

## 许可

本仓库自身的代码采用 **MIT** 许可 —— 见 [`LICENSE`](LICENSE)。

在安装时下载、以及运行时安装并驱动的第三方组件，保留各自的许可。
完整说明（包括「为什么其中那个 GPL 的字幕帧检测二进制不会让本仓库变成 GPL」）在
[`THIRD-PARTY.md`](THIRD-PARTY.md)。

---

## 致谢

**本项目的流水线设计、AI 逐帧校对闭环、以及 `docs/PITFALLS.md` 里记录的全部调优，都是它自己的东西。**
它站在下面这些组件之上：

- **[YaoFANGUK/video-subtitle-extractor](https://github.com/YaoFANGUK/video-subtitle-extractor)**（Apache-2.0）——
  作为**引擎层**使用：`hardsub extract` 以子进程方式驱动它的字幕帧检测与 PaddleOCR 接线。
  `hardsub setup` 会把它取到工作目录并打一个小小的兼容补丁（`manage_process` 少写 `self`）。
  它是**一个依赖，不是本项目的设计**——工作目录/ASCII 策略、环境修复、看门狗、
  字幕带测量、校对包，以及 `lint` / `proofread` 里的每一项检查，都出自本仓库。
- **VideoSubFinder** —— 上述引擎层用来做字幕帧差分的二进制。
- **[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) PP-OCRv5** —— 本地文字检测与识别。

想把引擎层换掉的话，`scripts/hardsublib/extract.py` 是唯一知道怎么调用它的地方，
工具链的其余部分与引擎无关。

---

## 关键词

视频硬字幕提取, 硬字幕OCR, 硬字幕提取工具, 烧录字幕提取, 中文字幕提取, 中英双语字幕, 中英雙語字幕,
字幕识别, 视频字幕提取, SRT 生成, 无显卡, 不用显卡, 纯CPU, 离线字幕识别, 不用API, 离线OCR,
AI字幕校对, 字幕准确性校验, 逐帧校对, 画面核对, 字幕校对工具, PaddleOCR, PP-OCRv5, VideoSubFinder,
hardcoded subtitle extraction, burned-in subtitle OCR, hardsub OCR, hardsub extractor, video subtitle
extraction, extract subtitles from video, bilingual subtitles, Chinese English subtitles, SRT generator,
CPU-only OCR, no GPU, offline subtitle extraction, no API key, Whisper alternative, AI subtitle
proofreading, frame-accurate subtitle verification

---

<div align="center">
<sub>如果它替你省下了一个下午的字幕苦工，点个 ⭐ 能让更多人找到它。</sub>
</div>
