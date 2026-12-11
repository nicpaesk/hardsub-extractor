# English-only movie workflow

1. `review --lang en` fills [01-review-en.md](01-review-en.md) as `PROMPT.md`.
   Inspect all screenshots and record independent readings in `transcription.json`.
2. `reveal --pack DIR` checks the answers and fills [01-compare-en.md](01-compare-en.md)
   as `comparison/COMPARE.md`. Resolve differences using original and adjacent frames.
3. `proofread --lang en` uses [02-proofread-en.md](02-proofread-en.md) for the diagnostic pass.

Keep original English line breaks and wording. Never rewrite or translate.
The bilingual prompts below continue to apply to Chinese/English material.

# prompts/ — 提示词模板

这个目录放**给 AI 用的提示词模板**。它们是流水线里「AI 介入」的那两步，不是给人读的说明文档。

## 有哪些提示词，分别用在哪一步

| 文件 | 用在哪一步 | 谁把它填好 | 填好后叫什么 |
|---|---|---|---|
| [`01-review-srt.md`](01-review-srt.md) | 第 8 步：**逐条对着画面校对** OCR 结果 | `hardsub review` | 校对包里的 `PROMPT.md` |
| [`02-proofread-txt.md`](02-proofread-txt.md) | 第 11 步之后：对缝合出的连续文本做**语句通畅性 + 逻辑严密性**检查 | `hardsub proofread` | `PROOFREAD.md` |

流程位置：

```
extract ──► <名称>.srt                  （OCR 原始结果，一定有错，不是成品）
              │
              └─► review ──► 校对包 + PROMPT.md ──►【01 逐条校对】──► <名称>.reviewed.srt
                                                                            │
                                                        ┌───────────────────┴───────────────────┐
                                                        ▼                                       ▼
                                                      split                                proofread
                                          zh.srt / en.srt / bilingual.txt        zh.txt / en.txt / PROOFREAD.md
                                            （逐条，带时间轴，用于定位）        （连续文本，段落化，用于通读与语义检查）
                                                                                                │
                                                                            【02 通读检查】◄────┘
```

> `split` 与 `proofread` 是**有意设计成互补**的，两个都要跑（`docs/CLI.md` 原话是
> "deliberately different, not redundant"）：一个给你**定位能力**，一个给你**通读能力**。
> 只跑 `split`，"通畅性与逻辑严密性检查"这个功能等于没做。

## 怎么用

### 方式一：把填好的提示词直接交给 AI（推荐）

`hardsub review` 和 `hardsub proofread` 会把模板里的 `{{占位符}}` **全部替换成真实路径与统计数字**，
分别写出 `PROMPT.md` 和 `PROOFREAD.md`。你只要说一句「按这个文件做」即可 ——
**不用手动改模板，也不用手动填路径**。

### 方式二：让 AI 自己读目录

如果 AI 能访问文件系统，直接告诉它读校对包目录（里面就有 `PROMPT.md`、`entries.tsv`、
`sheets/`、`frames/`），或读 `PROOFREAD.md`，然后照做。

### 方式三：手动使用模板

想改提示词、或脱离 CLI 自己搭流程时，复制模板文件，把 `{{...}}` 换成实际路径再用。

---

## 两个提示词的分工（别搞混）

| | `01-review-srt.md` | `02-proofread-txt.md` |
|---|---|---|
| 回答的问题 | 这一条**跟画面一致吗**？ | 整段**读得通吗、逻辑顺吗、中英对得上吗**？ |
| 依据 | **画面帧**（硬证据） | **文本本身**（语义） |
| 输入 | 视频 + SRT + 逐条画面帧 + 编号总览图 | `zh.txt` / `en.txt`（连续文本，**段落化，无时间轴**）+ 机械检查报告 |
| 能发现 | 误读、漏读、混入的非字幕内容、缺行 | 错别字、缺字多字、标点误用、断句不自然、专有名词不一致、译文与中文语义对不上、上下文逻辑断裂 |
| **不能**发现 | 语言层面的别扭 | **是否与画面一致**（必须靠 01） |
| 顺序 | **先做** | 后做 |

**02 不能替代 01。** 语言模型读得通，不代表跟画面一致；
反过来，画面正确的原文也可能"读起来别扭"（原片笔误）。两者互补，且**以画面为准**。

---

## 占位符契约

### `01-review-srt.md` —— 由 `hardsublib/review.py` 填充

| 占位符 | 含义 |
|---|---|
| `{{VIDEO}}` | 视频绝对路径 |
| `{{SRT}}` | 待校对的 SRT 绝对路径 |
| `{{ENTRIES_TSV}}` | 逐条对照表（`index / start / start_ms / end_ms / chinese / english`） |
| `{{FRAMES_DIR}}` | 逐条画面帧目录 |
| `{{SHEETS_DIR}}` | 带编号的总览图目录 |
| `{{OUT_SRT}}` | 校对结果应写到这里 |
| `{{ENTRY_COUNT}}` | 条目总数 |
| `{{FRAME_AT}}` | 取帧位置（占条目时长的比例，默认 `0.8`） |
| `{{YZERO}}` / `{{YONE}}` | 取帧时的纵向裁剪范围（默认为整帧） |

### `02-proofread-txt.md` —— 由 `hardsub proofread` 填充

| 占位符 | 含义 |
|---|---|
| `{{SRT}}` | 校对后的 SRT 绝对路径 |
| `{{ZH_TXT}}` / `{{EN_TXT}}` | `proofread` 缝合出的中文 / 英文连续文本（段落化） |
| `{{GAP_MS}}` | 断段用的时间间隔阈值（毫秒），默认 `1200` |
| `{{PARA_COUNT_ZH}}` / `{{PARA_COUNT_EN}}` | 中文 / 英文的段落数 |
| `{{MECH_FINDINGS}}` | 机械检查结果（见下） |
| `{{OUT_MD}}` / `{{OUT_JSON}}` | 通读报告的落盘路径 |

> ⚠️ 这套名字必须与 `scripts/hardsub.py` 里 `cmd_proofread` 的替换表保持一致，
> 否则生成的 `PROOFREAD.md` 里会残留 `{{...}}` 字面量。改名字时**两处一起改**。

`hardsub proofread` 会先跑一轮**机械（确定性）检查**，把结果填进 `{{MECH_FINDINGS}}`：

| 检查项 | 含义 |
|---|---|
| `missing-space-script` | 中英直接粘连（`在e中国`、`红色ta贯穿着`）—— **信号最强的一项**，通常是 OCR 把装饰性拉丁字母吃进了中文行 |
| `repeated-punctuation` | 连续重复标点 |
| `unbalanced-quote` | 引号/括号数量不配对（也可能只是跨条目的一个引号） |
| `no-terminal-punctuation` | 句子没有句末标点 |

**注意一个刻意的设计**：硬字幕的中文**几乎不带句末标点**（三分钟短片可能只有一个 `！`），
所以段落是按 `--max-para-chars` 在软断点（`，、；：,;:`）处切开的，
**"段落末尾停在逗号"属于正常现象，被有意排除在检查项之外**——
否则真实信号会被淹没。这一点也写进了 `02` 提示词里，让 AI 不要把它当问题。

---

## 推荐模型：DeepSeek 4.1 Flash

**推荐把 DeepSeek 4.1 Flash 作为默认校对模型**，实测它在这些点上表现不错：

* **响应快** —— 校对是"量大、单条判断简单"的活，一条视频几百条字幕，速度很重要；
* **看图改名准** —— 能从画面帧里认字形，也分得清哪个是滚动字卡、哪个是真正的中文字幕；
* **能吃下很长的 SRT 上下文** —— 不必把几百条字幕切成很多小段来喂；
* **中文语境理解好** —— 对中文文化类内容里的专有名词、生僻字、原片笔误判断比较稳。

换别的模型也可以，但要确保它**能读图**（01 必须读图），并且被明确要求**不许编造**。

---

## 三条提醒

1. **不要把 `PROMPT.md` / `PROOFREAD.md` 只喂一半** —— 里面写了输出路径，AI 看不到就会写错地方。
2. **01 必须先于 02** —— 拿没校对过的 SRT 去做通读检查，等于在错的文本上检查语句通顺。
3. **结论要落盘**（`{{OUT_SRT}}` / `{{OUT_MD}}`）—— 口头汇报不算交付，也没法审计。
