<div align="center">

# Hardsub Extractor · Bilingual workflow

**Extract burned-in Chinese/English subtitles from any video into clean SRT on any CPU — then let an AI verify every single line against the actual video frame.**

Hardcoded subtitle extraction · hardsub OCR · bilingual Chinese–English subtitles · **no GPU** · **no API key** · fully offline extraction · a Whisper alternative when the subtitles are *drawn on the picture* rather than spoken

[English](README.md) · [简体中文](README.zh-CN.md)

![License](https://img.shields.io/badge/License-MIT-yellow)
![Python](https://img.shields.io/badge/Python-3.12%2B-blue)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-green)
![CPU only](https://img.shields.io/badge/GPU-not%20required-success)
![No API key](https://img.shields.io/badge/API%20key-not%20required-informational)
![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)
Real output, not a mock-up — this is a labeled contact sheet produced by `hardsub review`
(one cell per subtitle entry, index + timecode + the OCR'd text burned into the corner):

<p align="center">
  <img src="examples/review-pack/sheets/sheet-02.jpg" alt="hardsub review contact sheet" width="900"/>
</p>

In this frame the AI can see, at a glance, that the italic Title-Case English line
(`Young People Dress In Red Clothing And Wear Red Wooden Clogs, ...`) is **an on-screen
scrolling graphic, not a subtitle**, while the white outline Chinese line and the white-on-black
English line at the very bottom are the real thing. Walking through the whole 17-second excerpt —
6 distinct defect classes, before/after, with the frames — is in
[`examples/README.md`](examples/README.md).

</div>

---

## Table of contents

- [Why this exists](#why-this-exists)
- [Highlights](#highlights)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Quickstart](#quickstart)
- [Usage](#usage)
- [The AI review loop](#the-ai-review-loop)
- [Output files](#output-files)
- [Real-world results](#real-world-results)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Model recommendation](#model-recommendation)
- [For AI agents](#for-ai-agents)
- [Contributing](#contributing)
- [License](#license)
- [Acknowledgements](#acknowledgements)
- [Keywords](#keywords)

---

## Why this exists

Most "video → subtitles" tooling solves a different problem.

**Whisper-family tools do speech recognition.** They transcribe what was *said*. But a large amount
of Chinese video content — documentaries, culture shorts, brand films, lecture recordings, re-uploads
— carries **burned-in subtitles**: text that was typeset and rendered into the picture itself. That
text is not audio, and very often it is not even a transcription. The English line is frequently a
curated rewrite of the Chinese line; both may be trimmed to fit. Run ASR on such a video and you get a
*different* text from the one on screen, with different wording, punctuation and line breaks. If what
you need is **the subtitle that is actually displayed**, there is exactly one way to get it: OCR the
picture.

**Existing hardcoded-subtitle OCR tools each leave a gap.** Some are GUI-only, so they cannot be
scripted or driven by an agent. Most have **no verification stage at all** — you get the OCR output and
are trusted to notice that a scrolling caption card silently corrupted twenty lines. Many assume you
have a discrete GPU and fall over on a laptop. And nearly all of them treat "which text on screen is
*actually* a subtitle" as an afterthought, when it is the central problem.

`hardsub-extractor` is a CLI built around exactly that gap:

1. it runs **entirely on CPU**, offline, with no API key and no cloud OCR service;
2. it does not pretend OCR is correct — it **packages the evidence** (one frame per subtitle entry,
   plus labeled contact sheets) so an AI or a human can **check every line against the picture**;
3. it then runs a second, *language-level* pass over the stitched-together text, because SRT is a
   terrible format in which to judge whether prose makes sense.

---

## Highlights

### 1. Low hardware requirements — any CPU, no GPU, no CUDA, no cloud

Extraction is 100% local: **VideoSubFinder** finds the frames that contain subtitles, **PaddleOCR
PP-OCRv5** reads them. Nothing is uploaded, and no OCR API is billed.

Measured on the machine this was developed against — **Intel Core i5-14600K, 64 GB RAM, and no NVIDIA
GPU at all** (Intel UHD 770 integrated graphics only):

| | |
|---|---|
| OCR inference | roughly **0.6–1.2 s per frame** on CPU |
| Extraction | roughly **7 minutes per 3–4 minute video** (`--mode fast`) |
| Our 5-video run | **18 min 53 s of video → about 37 minutes total** |
| Peak memory | ~600 MB per OCR worker |

No discrete GPU, no CUDA toolkit, no driver juggling.

### 2. AI review of subtitle accuracy — built in, not bolted on

OCR on typeset video text is good and *never* correct. So `hardsub review` builds a **review pack**:

- **one video frame per subtitle entry**, grabbed at a configurable position inside the entry
- **labeled contact sheets** — several entries per image, each frame stamped with its entry index
- `entries.tsv` — index, timecode, Chinese line, English line
- `PROMPT.md` — a review prompt with every path already filled in, ready to hand to a model

The reviewer looks at the picture and corrects the text. In our own five-video run this used
**~800 extracted frames**, checked one by one rather than sampled.

### 3. Automatic frame extraction for verification — frame-accurate, not spot checks

Every entry is tied to its own timestamp and the frame is pulled from *that* moment. If a line is
unreadable, you re-grab it at a different position inside the entry (`--at`) or zoom in (`--width
2|3`) and look again.

Timing is frame-level: at 30 fps that is **0.033 s resolution**. We used it to pin a mid-entry
subtitle change to **frame 5839** — the exact frame where the Chinese line switches while the English
line does not — and split that entry in two.

---

## How it works

```
  video.mp4
      │
      ▼
  probe ──────────────► does it already have a text subtitle track?
      │                   └─► YES → extract it with ffmpeg. Do NOT run OCR.
      ▼
  stage into an ASCII workdir          (the OCR engines fail on non-ASCII paths)
      │
      ▼
  area  ──────────────► measure the burned-in subtitle band → "445 544 0 960"
      │
      ▼
  extract
      ├─ Fast/Auto: original VSE frame selection + subtitle postprocessing
      ├─ Accurate: sequential PTS decode + detection AND recognition on every frame
      ├─ PaddleOCR PP-OCRv5: mobile (Fast), server (Accurate), locally on CPU
      └─ Accurate keeps exact text changes, original rows and one-frame subtitles
      │
      ▼
  name.srt ──► lint                    (structural + language sanity; CI-gateable)
      │
      ▼
  review ─────────────► review pack: frames/ + labeled sheets/ + entries.tsv + PROMPT.md
      │
      ▼
  AI / human, frame by frame           ◄── the step that decides output quality
      │
      ▼
  name.reviewed.srt
      │
      ├─► split ─────► name.zh.srt / name.en.srt / name.bilingual.txt   (per entry, with timecodes)
      │
      └─► proofread ─► name.zh.txt / name.en.txt + PROOFREAD.md         (continuous prose + checks)
```

**Why not Whisper?** Short version: ASR recovers speech; OCR recovers *typography*. If the video has no
burned-in subtitles at all, this is the wrong tool — use ASR.

---

## Requirements

| | |
|---|---|
| **OS** | Windows (primary, end-to-end tested), Linux, macOS |
| **Python** | **3.12 or newer** (3.13 works) — required by the OCR engine layer |
| **GPU** | **not required.** No CUDA, no DirectML, no vendor drivers |
| **Disk** | ~5 GB for the virtual environment, dependencies and PP-OCRv5 models |
| **Network** | only for `hardsub setup`. Extraction is fully offline |
| **Workdir** | **pure ASCII, no spaces** — default `C:\hardsub` (Windows) or `~/.hardsub` (Linux/macOS) |

> **Why the ASCII / no-space rule?** VideoSubFinder, PaddleOCR and the engine CLI all fail on
> non-ASCII paths in ways that *never mention the path*. The classic symptom is a video that opens but
> reports `帧数：0.0` (zero frames). `hardsub` validates the workdir up front and refuses to run rather
> than letting you debug it three steps later. **Your videos can live anywhere** — non-ASCII video
> paths are staged into the workdir automatically.

---

## Quickstart

**English-only MKV movies on an M1/M2/M3 Mac:** use the
[Apple Silicon accuracy guide](docs/APPLE-SILICON.md). `--lang en --mode accurate`
now invokes a setup-patched VSE detector on native CPU, with PP-OCRv5 **server**
models and OCR on every decoded frame. It preserves PTS-based CFR/VFR timing,
one-frame subtitles and English line breaks. Frame coverage is audited; visual
review is still mandatory. [Validation results](docs/VALIDATION.md).

On macOS, the optional [`refine` pass](docs/APPLE-SILICON.md#cross-check-with-videosubfinder)
uses VideoSubFinder with your subtitle colors to check the Accurate results.
It writes a separate visual draft, flags possible omissions and scene text for
review, and can run a second local OCR pass on high-contrast images.

### 1. Install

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

`setup` fetches and patches the OCR engine layer, creates a virtual environment, installs
dependencies, writes the config, and then **runs one real OCR inference** to prove the install works.
It is idempotent — re-run it to repair a broken installation.

Behind a slow network (e.g. mainland China):

```bash
hardsub setup --pip-index https://pypi.tuna.tsinghua.edu.cn/simple
```

### 2. Extract

```bash
hardsub extract video.mp4 --auto-area
```

`--auto-area` measures the subtitle band first (adds roughly a minute), then extracts. On CPU expect
this to take a few minutes for a short video; use `--timeout` to raise the watchdog if your machine is
slow.

If you already know the band, skip the measurement:

```bash
hardsub extract video.mp4 --area "445 544 0 960" --out out
```

### 3. Review with AI

```bash
hardsub review --video video.mp4 --srt out/video.srt
```

This writes a review pack (default `<workdir>/review/<name>/`). Open its **`PROMPT.md`**, hand the
whole folder to an AI agent (or work through it yourself), and follow it entry by entry. The result is
`video.reviewed.srt` — **that** is your deliverable. Raw OCR output is a draft.

```bash
hardsub lint      out/video.reviewed.srt      # structural sanity
hardsub split     out/video.reviewed.srt      # per-entry zh / en subtitles
hardsub proofread out/video.reviewed.srt      # continuous text + language checks
```

---

## Usage

All commands go through the thin wrapper (`scripts\hardsub.cmd` on Windows, `scripts/hardsub.sh` on
Linux/macOS), which forwards to `<workdir>/venv/.../python scripts/hardsub.py "$@"`. Every command
accepts `--workdir DIR`, or the environment variable `HARDSUB_WORKDIR`.

| Command | Purpose |
|---|---|
| `setup` | One-time bootstrap: fetch + patch the OCR engine, create the venv, install deps, write config |
| `probe` | Inspect videos: resolution, fps, duration, codecs, and **whether a text subtitle track exists** |
| `area` | Measure the burned-in subtitle band from sampled frames |
| `extract` | Extract hard subtitles from one or more videos into SRT |
| `refine` | Check English Accurate results on macOS with color filters and visual evidence |
| `review` | Build the **AI review pack**: per-entry frames, labeled contact sheets, prompt, TSV |
| `split` | Split a bilingual SRT into per-entry `zh.srt` / `en.srt` / `bilingual.txt` |
| `proofread` | Stitch entries into continuous text, run mechanical checks, emit an AI semantic-check prompt |
| `lint` | Structural + language sanity checks on an SRT |

### `hardsub probe`

```bash
hardsub probe VIDEO [VIDEO ...] [--json FILE]
```

Prints duration, fps, resolution and stream codecs, and **tells you whether the file already contains a
text subtitle track**. If it does, you do not need OCR at all:

```bash
ffmpeg -i input.mp4 -map 0:s:0 -c:s srt output.srt
```

### `hardsub area`

```bash
hardsub area --video VIDEO [--samples 8] [--json FILE] [--save-frames DIR]
```

Samples frames, OCRs the lower part, and reports the band where text keeps appearing. The output is
directly usable as `--area "ymin ymax xmin xmax"`. `--save-frames` writes the sampled frames so you can
eyeball the result. Typical band for this kind of content: the **bottom 15–25 %** of the frame.

> **Useful trick:** downstream, a text box is kept only if it falls **entirely inside** the band
> (`SubtitleAreaDeviationRate = 0`). Raising `ymin` to just above the Chinese line therefore cleanly
> excludes a scrolling caption graphic that sits above it, while the Chinese line still lands fully
> inside.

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

| Option | Meaning |
|---|---|
| `--area` | absolute pixel band, e.g. `"445 544 0 960"` |
| `--area-frac` | the same band as 0–1 fractions, e.g. `"0.82 1.0 0 1"` |
| `--auto-area` | measure the band per video first (requires OCR, ~1 min extra per video) |
| `--out DIR` | output directory; default is next to each video |
| `--lang` | recognition language. `ch` (default) = **Simplified Chinese + English bilingual**; others follow the engine layer (`chinese_cht`, `en`, `japan`, `ko`, `vi`, `ar`, `es`, `fr`, `de`, `ru`, …) |
| `--mode` | `fast` (default: mobile PP-OCRv5), `auto` (existing VSE path), `accurate` (exhaustive server-model OCR on CPU, PTS timing, no VSF fallback) |
| `--timeout` | total seconds: `1800` for Fast/Auto; `0` (unlimited) for Accurate |
| `--stall-timeout` | seconds without log progress before killing the process tree; default `900`, `0` disables |
| `--force` | re-extract even if the SRT already exists |

Output: `<out>/<name>.srt`. Batch mode requires the same resolution and subtitle band across videos.

Accurate also writes `.frames.jsonl` (every processed frame) and `.accuracy.json`
(coverage, backend/models and exact timing). It refuses to reuse an existing SRT
as evidence of exhaustive processing; pass `--force` to re-extract.

### `hardsub review`

```bash
hardsub review --video VIDEO --srt FILE [--out DIR]
               [--at 0.8] [--per-sheet 12] [--width 2] [--pad 6]
```

Builds everything needed to verify OCR against the picture:

For English-only material, add `--lang en` (also inferred from extraction metadata).
The English prompt requires literal transcription and original line breaks, with
one screenshot per subtitle occurrence. Use `--lang en` for `lint`, `split` and
`proofread` too. English review uses PTS-aware screenshot selection for short/VFR
subtitles; its reading pass never authorizes rewriting the original movie.

```
<out>/                       (default: <workdir>/review/<name>/)
  PROMPT.md                  ready-to-paste review prompt with all paths filled in
  entries.tsv                index, timecode, Chinese line, English line (tab separated)
  frames/0001_t0000.03.jpg   one frame per entry, grabbed at the entry's `--at` position
  sheets/sheet-01.jpg        labeled contact sheets, `--per-sheet` frames each
  original.srt               copy of the input SRT
```

| Option | Meaning |
|---|---|
| `--at 0.8` | where inside the entry to grab the frame (0.8 = 80 % in). **This matters** — see below |
| `--per-sheet` | frames per contact sheet |
| `--width` | upscale factor for crops (2 = 2×, helps with small CJK glyphs) |
| `--pad` | vertical padding in pixels above the band |

### `hardsub split`

```bash
hardsub split SRT [--out DIR]
```

| File | Content |
|---|---|
| `name.zh.srt` | Chinese-only subtitle, **per-entry timing preserved** |
| `name.en.srt` | English-only subtitle, same |
| `name.bilingual.txt` | Chinese/English interleaved with `[0001]` index markers, for locating a line in the timeline |

`split` deliberately keeps the original per-entry cuts: it is what you use when you need to point at a
specific moment.

### `hardsub proofread`

```bash
hardsub proofread SRT [--out DIR] [--gap-ms 1200] [--max-para-chars 240]
                      [--json FILE] [--prompt-out FILE] [--fail-on-issue]
```

A sentence is usually chopped across several subtitle entries. `proofread` stitches the entries back
into continuous prose, then does two things with it:

1. **Mechanical (deterministic) checks**, printed as a report:

   | Check | Meaning |
   |---|---|
   | `missing-space-script` | CJK glued to Latin, e.g. `在e中国`, `红色ta贯穿着` — OCR often eats decorative Latin letters into the Chinese line. **The highest-signal check.** |
   | `repeated-punctuation` | duplicated punctuation marks |
   | `unbalanced-quote` | quote / bracket counts do not match (may simply be a quote spanning two entries) |
   | `no-terminal-punctuation` | sentence without terminal punctuation |

2. **An AI semantic prompt** — writes `PROOFREAD.md` (filled from `prompts/02-proofread-txt.md`) with
   the paths and the mechanical report already embedded, ready for the *semantic* pass: fluency,
   terminology consistency, and whether the English actually matches the Chinese.

Outputs `name.zh.txt` and `name.en.txt` (paragraph-joined, blank line between paragraphs, so a model
can cite "paragraph 3" unambiguously), plus `name.bilingual.txt` and `PROOFREAD.json`.

> **Note on paragraph splitting:** hard-subtitle Chinese almost never carries terminal punctuation — a
> three-minute film may contain a single `！` at the very end. Splitting paragraphs on punctuation alone
> would yield one unreadable 800-character blob, so paragraphs are cut at **soft breaks**
> (`，、；：,;:`) once they exceed `--max-para-chars`. Consequently a paragraph may legitimately end on
> a comma, and "paragraph ends on a comma" is deliberately **not** reported as a problem.

Exit code is `1` when mechanical issues exist **and** `--fail-on-issue` is given.

### `hardsub lint`

```bash
hardsub lint SRT [--json FILE] [--strict] [--max-show N]
```

Two severity tiers, because they mean very different things:

- **`problems`** — structural, almost certainly wrong: non-sequential indices, illegal timecodes,
  overlapping entries, `end <= start`, more than two lines per entry, empty text, adjacent entries with
  identical text, stock-footage watermark fragments mixed into a line.
- **`notes`** — heuristics that need a human or a frame to judge: a line without terminal punctuation
  (**normal** for hard subtitles, where sentences span entries), unbalanced quotes (a quote may open in
  one entry and close in the next), or a line that looks like an on-screen Title-Case graphic.

Exit code is `1` only when `problems` is non-empty, so `lint` can gate CI without being defeated by the
inherent messiness of hard-subtitle text.

Full option-by-option reference: [`docs/CLI.md`](docs/CLI.md).

---

## The AI review loop

This is the part that decides whether the output is usable.

### Why the picture is mandatory

OCR reads what is rendered. When the rendering itself is ambiguous, no model can recover the text by
staring harder at the string. Every one of these is real, from our own run:

- A **scrolling caption card** sits above the Chinese subtitle and its white box clips the top of the
  glyphs. `在山东，人们用红线串起果实` was OCR'd as `川用红线事起果买`. In that frame, the pixels are
  simply gone.
- The same card gets read **as** a subtitle, producing entries like
  `Families Would "挂红 Hang Red Cloth Stripe" To Celebrate 有些地方要“挂红子`.
- A single stock-footage watermark `图片素材来源于网络` came back as **six different strings**
  (`图片素材`, `图片素材来源于网`, `图片素材来源于网丝`, …).
- Book covers, museum plate labels, channel logos and title cards all look exactly like subtitles to OCR.

Only the frame settles these. `review` exists to make looking at the frame the *default* action.

### Why frames are grabbed at 80 % into the entry

Because that is where the picture is cleanest. The scrolling caption card moves **upward**, so it
occludes the Chinese line early in a segment and clears later. Grabbing at `--at 0.8` usually gives a
readable frame; when an entry is still occluded there, regenerate with `--at 0.5` or `--at 0.2` and
compare. For small CJK glyphs, add `--width 2` or `--width 3` to upscale the crop.

### How the contact sheets work

`sheets/sheet-01.jpg` packs several entries into one labeled image. Each frame carries its **entry
index**, so a correction maps straight back to a specific SRT entry. Reviewing sheets first is far
faster than opening one file per entry; drop into `frames/` only for the suspicious ones.

### What the reviewer is told to do

1. Classify every text element in the frame. In this kind of content the subtitle band can hold **three
   layers**: a scrolling Title-Case English caption card · the Chinese subtitle (white with black
   outline) · the English subtitle (white on a translucent black box). Only the last two are subtitles.
2. Delete everything that is not a subtitle.
3. Fix Chinese misreads — **and when unsure, extract the frame and look at it.** Never guess from
   context.
4. Fix English spelling, spacing and punctuation.
5. Fill in missing lines, but **never invent a translation for a line the video does not contain**.
6. Keep the original timecodes; keep at most two lines per entry (Chinese above, English below).
7. Report what changed, separating *corrected* from *inferred* from *left as-is because the source
   really says that*.

Representative corrections from our run: `川用红线事起果买` → `在山东，人们用红线串起果实`, `超一娃` →
`赵一娃`, `best ie` → `bestie`, `育经`/`會经` → `曾经`, plus roughly twenty non-subtitle intrusions
removed and several lines the extractor had missed added back from the frames.

### The one thing to get right

**The picture always wins.** Text that reads beautifully can still be wrong; text that reads awkwardly
can be perfectly correct because the source itself has a typo. When a single glyph is occluded in
*every* frame, the honest output is to say so and give the basis for any reconstruction — not to fill in
something plausible. Our own run left one such character (`淫`) explicitly flagged as inferred from the
色 ≠ 淫 contrast and the English `pornographic`.

---

## Output files

| File | Produced by | Purpose |
|---|---|---|
| `name.srt` | `extract` | Raw OCR result, bilingual. **A draft — do not ship it.** |
| `name.reviewed.srt` | you / the AI after review | **The deliverable.** We shipped these as `N.中英双语.srt` |
| `name.zh.srt` | `split` | Chinese-only, per-entry timing preserved |
| `name.en.srt` | `split` | English-only, per-entry timing preserved |
| `name.bilingual.txt` | `split` / `proofread` | Per-entry Chinese/English pairs with `[0001]` index markers — use it to locate a line on the timeline |
| `name.zh.txt` | `proofread` | Chinese-only **continuous prose**, one paragraph per block — for reading and for AI fluency/logic checks |
| `name.en.txt` | `proofread` | English-only continuous prose, same |
| `name.sheets/`, `name.frames/` | `review` | Review-pack imagery: labeled contact sheets and one frame per entry |
| `entries.tsv` | `review` | Index, timecode, Chinese line, English line |
| `PROMPT.md` | `review` | Frame-by-frame review prompt, paths pre-filled |
| `PROOFREAD.md` / `PROOFREAD.json` | `proofread` | Semantic read-through prompt and the mechanical check report |

**Why TXT mode matters.** Separating the two languages into plain continuous text is what makes
**sentence fluency and logical rigour** checkable at all. Cue-by-cue SRT hides the problem: a sentence
cut across four cues looks fine line by line and incoherent as a whole. Reflowed into paragraphs, an AI
(or you) can finally ask: does this sentence finish? do these two clauses contradict each other? did the
translation drift?

All outputs are **UTF-8 without BOM**, with timecodes in `HH:MM:SS,mmm --> HH:MM:SS,mmm` form.

---

## Real-world results

Five China Daily *"From China"* culture shorts, processed end to end on a **CPU-only** desktop. All are
HEVC (H.265), 960×544, 30 fps, and **none of them has a text subtitle track** — the bilingual subtitles
are burned into the picture.

| Video | Duration | Entries | Both languages | Chinese only | English only |
|---|---|---|---|---|---|
| `1.mp4` (Red) | 3:28 | 96 | 96 | 0 | 0 |
| `2.mp4` (Qing) | 4:14 | 104 | 104 | 0 | 0 |
| `3.mp4` (Yellow) | 4:30 | 93 | 93 | 0 | 0 |
| `4.mp4` (White) | 3:21 | 86 | 86 | 0 | 0 |
| `5.mp4` (Purple) | 3:20 | 73 | 56 | 16 | 1 |
| **Total** | **18:53** | **452** | **435** | **16** | **1** |

Review effort: **~800 frames extracted and inspected one by one**, with one reviewing agent per video.

**Known, deliberate limitations in this dataset** — kept faithful to the source rather than "fixed":

- `5.mp4` entries 57–72: the closing monologue has **only Chinese** on screen, so the English lines are
  left **empty** rather than machine-translated. A missing language is not automatically a bug.
- `5.mp4` entry 1: only the English subtitle exists. The purple `This is China's 紫色!` on screen is
  title art, not a subtitle.
- `3.mp4` entry 11: one character is occluded in every frame; it is **inferred and explicitly flagged**,
  not silently filled in.
- Source-side English typos are preserved where the video genuinely contains them (`Qing's RBG value`,
  `Only emperors could wearing all purple clothing.`).

---

## Troubleshooting

**Extraction hangs with the progress bar frozen at some percentage.**
The engine layer OCR worker died silently and the parent process is waiting on a `join()` that will never
return. `hardsub` runs every extraction under a watchdog that kills the whole process tree, so you get a
log instead of a hang. If you raise `--timeout` dramatically, expect hangs to come back.

**`NotImplementedError: ... ConvertPirAttribute2RuntimeAttribute not support ... onednn_instruction.cc`**
PaddlePaddle 3.3.x crashing on CPU via the oneDNN backend. `FLAGS_use_mkldnn=0` does **not** fix it.
The working fix is `PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False`, which `hardsub` sets for every child
process automatically.

**The video opens but reports `帧数：0.0` / zero frames.**
Almost always a path problem — non-ASCII characters, a space, or a UTF-8 BOM contaminating the path that
is fed to the engine CLI on stdin. `hardsub` enforces an ASCII workdir, stages non-ASCII video paths
automatically, and feeds stdin as raw bytes.

**Watermarks or on-screen graphics are mixed into the subtitles.**
Your subtitle band is too generous, or the reviewer did not delete them. Re-run `hardsub area
--save-frames` and look at the frames; raise `ymin` to just above the Chinese line so boxes that extend
above the band are rejected.

**Chinese characters are misread.**
Usually occlusion rather than a weak model — a scrolling caption card clipping the glyph tops.
Regenerate the review pack with a different `--at`, raise `--width`, and compare frames within the entry.

**`git clone` fails during `setup`.**
`setup` falls back to downloading only the files it needs (~220 MB) instead of the whole repository.
If you hit GitHub's anonymous API rate limit, set `GITHUB_TOKEN`.

Fuller write-ups: [`docs/PITFALLS.md`](docs/PITFALLS.md) and [`docs/CASES.md`](docs/CASES.md).

---

## FAQ

**Can I use it without an AI at all?**
Yes. `extract` → `lint` → `split` → `proofread` all work offline with no model. But then you are
shipping unreviewed OCR, and on our data that meant roughly twenty bad entries across five videos. The
review pack is equally usable by a human with an hour to spare.

**Which languages are supported?**
`--lang` follows the engine layer: `ch` (Simplified Chinese + English bilingual, the default and the
common case for Chinese content), `chinese_cht`, `en`, `japan`, `ko`, `vi`, `ar`, `es`, `fr`, `de`, `ru`
and more. Languages other than `ch` may need the larger models (`--mode auto`).

**My video already has a subtitle track — do I still need OCR?**
**No, and you should not use it.** Run `hardsub probe`; if it reports a text subtitle track, extract it
directly: `ffmpeg -i input.mp4 -map 0:s:0 -c:s srt output.srt`. That is 100 % accurate and takes
seconds.

**Can it handle an English-only video with burned-in English subtitles?**
Yes — use `--lang en`. The `ch` mode is specifically for the Chinese+English bilingual layout, where
each entry has a Chinese line above an English line.

**What is the relationship to Whisper?**
They solve different problems and are not competitors. Whisper transcribes **speech**; this tool reads
**text rendered into the picture**. If a video has no burned-in subtitles, use Whisper. If it has
burned-in subtitles that differ from the audio (which is common — the on-screen English is often a
rewrite), Whisper will not give you the on-screen text; OCR will.

**Do the entry counts change between raw extraction and the final file?**
Yes, on purpose: non-subtitle entries are deleted and subtitle lines the extractor missed are added back
from the frames. Raw OCR output is a draft.

**What about the `accurate` mode?**
Use Accurate for an exhaustive frame audit with the PP-OCRv5 server models. See the [Mac workflow](docs/APPLE-SILICON.md) for precise timing and English review.

**Is it commercial-use friendly?**
This repository is MIT. Note that the engine layer is Apache-2.0 and bundles PP-OCRv5 models and
VideoSubFinder — check their terms before redistributing.

---

## Model recommendation

For the frame-by-frame review pass we used **DeepSeek 4.1 Flash**, and it performed well on exactly the
things this step needs: it is fast, it reads text off a picture accurately, and it stays coherent across
a long SRT context — which matters, because a single short video can produce well over a hundred entries
plus their frames in one pass.

It also behaved correctly under the instruction that matters most: when a line was doubtful it went back
to the frame instead of guessing, and when a glyph was genuinely unreadable in every frame it reported
the inference and its basis rather than inventing a plausible character. That behaviour is the whole
point of the review stage — a reviewer that silently hallucinates plausible-looking subtitles is worse
than no reviewer at all.

**DeepSeek 4.1 Flash is therefore the recommended default model for the review step.**

> This is our empirical experience running the workflow, not a formal benchmark. The prompt in
> `PROMPT.md` is model-agnostic; other capable long-context multimodal models should also work.

---

## For AI agents

**If you are an AI agent, read [`AGENTS.md`](AGENTS.md) first.** It is the authoritative runbook: the
exact command order, the hard environment constraints that cause silent failures, what counts as a
subtitle versus on-screen graphics, and the reporting contract. `CLAUDE.md` points there too.

The one-line summary: `setup → probe → area → extract → review → (frame-by-frame AI review) → lint →
split → proofread → (fluency/logic read-through)`.

---

## Contributing

Issues and pull requests are welcome. Useful things to know before you start:

- `scripts/hardsub.py` is the CLI entry point; `scripts/hardsublib/` holds the implementation.
- [`docs/CLI.md`](docs/CLI.md) is the frozen interface contract. **If you change an option, update it
  there in the same PR.**
- [`AGENTS.md`](AGENTS.md) is the single source of truth for operational procedure — please do not
  duplicate its content elsewhere.
- Real-world failure cases with reproduction steps live in [`docs/CASES.md`](docs/CASES.md); the
  environment traps live in [`docs/PITFALLS.md`](docs/PITFALLS.md). Both are good places to add what you
  hit.
- Please do not commit large media files (sample videos, frame dumps, demo captures) — this repository
  is meant to stay lightweight.

---

## License

**MIT** for this repository's own code — see [`LICENSE`](LICENSE).

Components that are fetched at setup time or installed at runtime keep their own licenses. The
breakdown — including why the bundled GPL-licensed frame-detection binary does not make this
repository GPL — is in [`THIRD-PARTY.md`](THIRD-PARTY.md).

---

## Acknowledgements

**This project's pipeline design, its AI frame-verification loop, and every bit of tuning written up
in `docs/PITFALLS.md` are its own.** It builds on these components:

- **[YaoFANGUK/video-subtitle-extractor](https://github.com/YaoFANGUK/video-subtitle-extractor)**
  (Apache-2.0) — used as the **OCR engine layer**: `hardsub extract` drives its frame detection and
  PaddleOCR wiring as a subprocess. `hardsub setup` fetches it into the workdir and applies a small
  compatibility patch (`manage_process` missing `self`). It is **a dependency, not the design** — the
  workdir/ASCII strategy, the environment fixes, the watchdog, the band measurement, the review pack,
  and every check inside `lint` / `proofread` are original to this repository.
- **VideoSubFinder** — the frame-differencing binary that engine layer uses to find subtitle frames.
- **[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) PP-OCRv5** — local text detection and
  recognition.

Want a different OCR backend? `scripts/hardsublib/extract.py` is the only place that knows how to
invoke the engine layer; the rest of the toolchain is engine-agnostic.

---

## Keywords

hardcoded subtitle extraction, burned-in subtitle OCR, hardsub extractor, hardsub OCR, video subtitle
extraction, extract subtitles from video, subtitle OCR, SRT generator, bilingual subtitles, Chinese
English subtitles, 中英双语字幕, PaddleOCR, PP-OCRv5, VideoSubFinder, CPU-only OCR, no GPU, offline
subtitle extraction, no API key, Whisper alternative, AI subtitle proofreading, subtitle accuracy
review, frame-accurate subtitle verification, 视频硬字幕提取, 硬字幕OCR, 烧录字幕提取, 中文字幕提取,
中英雙語字幕, 字幕识别, 无显卡, 离线字幕识别, 不用API, AI字幕校对, 字幕准确性校验

---

<div align="center">
<sub>If this saved you an afternoon of subtitle pain, a ⭐ helps other people find it.</sub>
</div>
