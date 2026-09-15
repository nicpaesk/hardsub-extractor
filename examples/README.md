# 真实案例：从「不能交付」到「可以交付」

这个目录里是**一次真实运行的产物**，不是编的示例。

素材来自 `1.mp4`（中国日报 *From China* 系列「中国红」，960×544 / 30fps / 208 秒）
的 **20.7s ~ 37.2s** 这一段——短短 17 秒里，硬字幕 OCR 能踩的坑基本都踩齐了。

| 文件 | 是什么 |
|---|---|
| `demo.raw.srt` | **OCR 原始输出**（`hardsub extract` 的结果，未校对）。**不能直接交付** |
| `demo.reviewed.srt` | 同一个片段，**逐帧校对之后**的结果。这才是交付物 |
| `review-pack/` | `hardsub review` 生成的**校对包**：逐条画面帧、带编号总览图、对照表、提示词 |

生成方式（可复现）：

```bash
# 校对包（把画面帧抽出来，供人/AI 逐条核对）
hardsub review --video 1.mp4 --srt examples/demo.raw.srt --out examples/review-pack --at 0.85
```

> `--at 0.85` 表示在每条字幕时间轴的 85% 位置取帧。这不是随手选的，原因见下面「案例 4」。

---

## 先看结果：同一个片段，前后对比

**OCR 原始输出**（`demo.raw.srt`，节选）：

```
2
00:00:22,600 --> 00:00:24,165
Families Would " 有些地方要“挂红子 持红 Hang Red Cloth Stripe " To Celebrate and in some regions, families would

3
00:00:24,166 --> 00:00:25,432
Families Would "挂红 Hang Red Cloth Stripe " To Celebrate 有些地方要“挂红子
“挂红
(guà hóng, hang red cloth stripe " to celebrate.

4
00:00:25,533 --> 00:00:28,432
Families Would "挂红 Hang Red Cloth Stripe " To Celebrate 川用红线事起果买
In Shandong, people even string fruits with red thread

7
00:00:32,533 --> 00:00:33,832
潮汕地区有一个非常隆重的成人礼
In the Chaos han region,
```

**逐帧校对后**（`demo.reviewed.srt`，同样节选）：

```
2
00:00:22,600 --> 00:00:24,165
有些地方要“挂红子”
and in some regions, families would

3
00:00:24,166 --> 00:00:25,432
有些地方要“挂红子”
“挂红 (guà hóng, hang red cloth stripe)” to celebrate.

4
00:00:25,533 --> 00:00:28,432
在山东，人们用红线串起果实
In Shandong, people even string fruits with red thread

7
00:00:32,533 --> 00:00:33,832
潮汕地区有一个非常隆重的成人礼
In the Chaoshan region,
```

---

## 这 17 秒里到底发生了什么

### 案例 1 · 滚动图形字卡被当成字幕

**现象。** 每条字幕开头都多出一截 `Families Would "挂红 Hang Red Cloth Stripe" To Celebrate`。
它甚至还被拆成了两行（`Families Would "挂红 ...` / `... To Celebrate`）。

**画面真相。** 画面上有一层**会持续向上滚动的斜体英文卡片**，内容是把手幕英文字幕用
Title Case 重写一遍，位置正好压在中文字幕上方。它不是字幕。

**怎么发现。** 看 `review-pack/sheets/sheet-01.jpg` 的 `#0002`~`#0004` 三格：白底浅色卡片
与底部黑框字幕是两种完全不同的排版，一眼可辨。文字上也很好认——**全英文、Title Case、
没有句末标点**（`hardsub lint` 的 `疑似画面图形字卡` 提示会先预警）。

**怎么修。** 整段删除。
**更省事的预防**：把 `--area` 的 `ymin` 提到中文字幕行上方一点点。下游的判据是
「文本框必须**完整落在**区域内」，卡片只要有一部分越界就会被整体丢弃，而中文行仍然完整保留。

---

### 案例 2 · 卡片遮挡汉字，导致中文被读错（最隐蔽的一类）

**现象。** 第 4 条的中文是 `川用红线事起果买`——不像人话。

**画面真相。** 该处中文是 **`在山东，人们用红线串起果实`**。
卡片的白框压住了这行汉字的上半部分，OCR 只看到残缺的字形，于是读成完全不同的字。

**怎么发现。** 只要中文读起来不成句，就**必须抽帧**，不要怀疑是模型差。
`review-pack/frames/0003_t0027.997.jpg` 就是这一条的帧。

**怎么修。** 对照帧逐字改正（该条官方英文字幕 `In Shandong, people even string fruits with red thread`
已经把语义说清楚了，两者互相印证）。

> **经验**：中文出错**大概率是被遮挡**，而不是 OCR 模型不行。这一条如果不是抽帧看画面，
> 光看 SRT 永远修不对。

---

### 案例 3 · 中文行整行丢失

**现象。** 第 5 条（`00:00:28,433`）**只有英文，没有中文**：
`Families Would "挂红 Hang Red Cloth Stripe " To Celebrate and hang them on the front door.`

**画面真相。** 该处中文是 **`挂在大门上`**，因为被卡片白框完全压住，OCR 一个汉字都没读出来。

**怎么修。** 抽帧补回 `挂在大门上`。

> 这就是为什么校对必须**逐条**做：这一条在 SRT 里"看起来没问题"（有英文、格式完整），
> 只有对着画面才知道中文丢了。

---

### 案例 4 · 取帧位置决定你能不能看清

**现象/原理。** 卡片是**持续上移**的：同一条字幕在其时间轴内，**越靠后，卡片遮得越少**。

`hardsub review` 默认 `--at 0.8`（条目 80% 处）就是为此。本例用了 `--at 0.85`。
如果某条在 85% 处仍被遮挡，就换 `--at 0.2` 看看另一种遮挡情况，两份对照着读。

> 这条不是"锦上添花"：在校对第 2、3 条时，用条目中点的帧会得到比 85% 处**更差**的读数。

---

### 案例 5 · 拉丁字母被读进中文行

**现象。** 第 7 条英文是 `In the Chaos han region,`——`Chaoshan`（潮汕）被拆成了 `Chaos han`。
另一处（全片）还有 `华为MateBook Fold 非凡大师上` 这种中文里嵌拉丁字母的行。

**为什么值得单独说。** 这直接影响**中英分行**：如果用「这一行有没有中文」来判断哪行是中文，
这些行会被判错。本项目改用**位置**判定——引擎按文本框 y 坐标排序拼接，画面里中文行恒在
英文行上方，所以两行时「第一行 = 中文、第二行 = 英文」是可靠的
（`scripts/hardsublib/srtkit.py` 的 `split_zh_en`，规则与反例都写在文件头注释里）。

**怎么修。** `Chaos han` → `Chaoshan`：抽帧确认画面底部黑框里的官方英文就是 `Chaoshan`。

---

### 案例 6 · 标点与空格

第 9 条原文：

```
出花园
called "出花园"(ch ū huā yuán, leaving the garden ).
```

修正后：

```
“出花园”
called “出花园” (chū huā yuán, leaving the garden).
```

改动：中文补上书名/引号（画面里确实有引号）；拼音里的 `ch ū` 多余空格去掉；
`garden )` 前多出的空格去掉；引号统一为中文引号；句末句号保留。

---

## 校对包里有什么

```
review-pack/
  PROMPT.md                   路径已填好的校对提示词，直接交给 AI
  entries.tsv                 index / start / start_ms / end_ms / chinese / english
  frames/0000_t0022.309.jpg   每条一张画面帧（这里是 9 条 -> 9 张）
  sheets/sheet-01.jpg         带编号的总览图，#0001~#0008
  sheets/sheet-02.jpg         带编号的总览图，#0009
  original.srt                输入字幕的副本
```

AI（或人）的工作方式是：**先扫 `sheets/`**（一张图能看 8 条，效率最高），
对可疑条目再打开 `frames/` 里的单张放大帧；仍然看不清就用 `--at` 换个位置重新生成。

---

## 五条值得记住的经验

1. **中文读起来不像人话 = 大概率被遮挡**，抽帧就能看到真相。不要归因于"模型不行"。
2. **看起来格式完整的条目也可能是错的**（案例 3 那种"只有英文"的情况，光看 SRT 发现不了）。
3. **画面上的英文英文法、原片笔误要保留**，不要"顺手修正"——那是创作不是提取。
   例如全片出现过 `Qing's RBG value`（RGB 写成 RBG）、`Only emperors could wearing all purple clothing.`，
   逐帧确认画面确实如此后原样保留，并在交付说明里标注为「原片如此」。
4. **只有单一语言 ≠ 错误**。原片本身可能就没有该语言的烧录字幕（片尾独白段很常见）。
   **不要自行翻译补齐**；要翻译就单独出一版，并明确标注是译制而非提取。
5. **每条改动都要有帧证据**。拿不准就抽帧；抽帧还看不清，就在交付里**如实标注为推断**
   并写清依据——不要猜。
