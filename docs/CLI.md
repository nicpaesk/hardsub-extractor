# CLI Reference

All commands are run through the thin wrapper `hardsub` (`scripts/hardsub.cmd` on Windows,
`scripts/hardsub.sh` on Linux/macOS). The wrapper simply calls
`<workdir>/venv/bin/python scripts/hardsub.py "$@"`, so you can also call the Python
entry point directly if you prefer.

```
hardsub <command> [options]
```

| Command | Purpose |
|---|---|
| `setup` | One-time bootstrap: fetch + patch the OCR engine, create the venv, install deps, write config |
| `probe` | Inspect a video: resolution, fps, duration, audio/subtitle streams, ASCII-path check |
| `area` | Measure the burned-in subtitle band (`ymin ymax xmin xmax`) from sampled frames |
| `extract` | Extract hard subtitles from one or more videos into SRT |
| `review` | Build an **AI review pack**: per-entry frames, labeled contact sheets, prompt, TSV |
| `split` | Split a bilingual SRT into `zh.srt` / `en.srt` / `bilingual.txt` |
| `proofread` | Stitch entries into continuous text, run mechanical checks, emit an AI semantic-check prompt |
| `lint` | Structural + language sanity checks on an SRT |

Every command accepts `--workdir DIR`. The default workdir is:

* Windows: `C:\hardsub`
* Linux/macOS: `~/.hardsub`

The workdir **must not contain non-ASCII characters or spaces** — this is a hard requirement
of the underlying OCR engine. `hardsub` checks this and refuses to run otherwise.

---

## `hardsub setup`

```
hardsub setup [--workdir DIR] [--python PATH] [--skip-deps] [--engine-version main] [--force]
```

* `--python PATH` — interpreter used to create the venv. Default: auto-detect `python3.12`/`python`.
  Python **3.12+** is required.
* `--skip-deps` — only fetch + patch engine layer and write config, do not touch pip.
* `--force` — re-download engine layer even if present.

The command is idempotent: re-running it repairs a broken install.

## `hardsub probe`

```
hardsub probe VIDEO [VIDEO ...] [--json FILE]
```

Prints duration, fps, resolution, video/audio stream codecs, and **whether the file already
contains a text subtitle track**. If a soft subtitle track exists you do not need OCR at all —
the command tells you so explicitly.

## `hardsub area`

```
hardsub area --video VIDEO [--samples 8] [--json FILE] [--save-frames DIR]
```

Samples frames across the video, OCRs the lower part of the frame, and reports the band where
text keeps appearing — that is the burned-in subtitle band. Output is directly usable as
`--area "ymin ymax xmin xmax"`.

`--save-frames DIR` writes the sampled frames so you can eyeball the band yourself.

How it decides (worth knowing, because the bias is deliberate):

1. **Locate the core by density.** Scene text — a vertical byline, a corner title, an artifact
   label — also shows up in several sampled frames, so taking the min/max of every row that
   contains text drags in half the picture (measured: `293..544` on a 960×544 frame). Subtitles,
   by contrast, keep reappearing on *the same few rows*, so the sliding window with the highest
   **mean hits per row** is the subtitle core.
2. **Grow outward, asymmetrically.**
   * Upward it demands rows be *almost as ever-present as the peak* — going up is how the
     **scrolling caption graphic** gets included, and that is the single biggest pollution source.
   * Downward it is loose, because the English line lives *below* the Chinese line. Clipping the
     bottom silently deletes the entire English line, which is a far worse failure than pulling in
     a bottom-corner watermark that the review step is going to delete anyway.
3. **Cap the height** at ~32% of the frame and pad for ascenders/descenders.

The result therefore **errs wide on purpose**. The asymmetry is real: too narrow loses subtitles
silently (downstream requires a text box to fall *fully inside* the area,
`SubtitleAreaDeviationRate = 0`); too wide only imports scene text, which `review` is designed to
remove. Always glance at `--save-frames` output the first time you run this on a new video style,
and pass an explicit `--area` if you disagree with the guess.

## `hardsub extract`

```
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

* `--area` — absolute pixel band, e.g. `--area "445 544 0 960"`.
* `--area-frac` — same band as 0–1 fractions of width/height, e.g. `--area-frac "0.82 1.0 0 1"`.
* `--auto-area` — call the `area` measurement per video first (requires OCR, adds ~1 min/video).
* `--out DIR` — output directory. Default: next to each video.
* `--lang` — recognition language. `ch` (default) means **Simplified Chinese + English
  bilingual**; other values follow the engine layer (`chinese_cht`, `en`, `japan`, `ko`,
  `vi`, `ar`, `es`, `fr`, `de`, `ru`, ...).
* `--mode` — `fast` (default, mobile PP-OCRv5, CPU-friendly), `auto`, `accurate` (needs the
  large models and much more time).
* `--timeout` — per-video watchdog in seconds (default `1800`). The engine layer OCR worker can
  hang silently; the watchdog kills the process tree and reports it.
* `--force` — re-extract even if the SRT already exists.

Output: `<out>/<name>.srt`. Non-ASCII video paths are transparently copied into the ASCII
workdir first, so you can keep your videos wherever you like.

## `hardsub review`

```
hardsub review --video VIDEO --srt FILE [--out DIR]
               [--at 0.8] [--per-sheet 8] [--width 2] [--sheet-width 1280]
               [--pad 6] [--y "ymin,ymax"]
```

Builds everything an AI agent (or a human) needs to *verify* the OCR result against the
picture:

```
<out>/                       (default: <workdir>/review/<name>/)
  PROMPT.md                  ready-to-paste review prompt with all paths filled in
  entries.tsv                index, timecode, Chinese line, English line (tab separated)
  frames/0001_t0000.03.png   one frame per entry, grabbed at the entry's `--at` position
  sheets/sheet-01.png        labeled contact sheets, `--per-sheet` frames each
  original.srt               copy of the input SRT
```

* `--at 0.8` — where inside each entry to grab the frame. `0.8` means 80% into the entry.
  This matters: burned-in videos often have a **scrolling caption** that overlaps the
  subtitle early in a segment and clears later, so grabbing late usually gives a cleaner
  read. Use `--at 0.2` when you want the opposite.
* `--y "ymin,ymax"` — vertical crop. **Default is the bottom third of the frame**, which is
  where the subtitle band and the scrolling caption both live. Cropping the *whole* frame
  instead makes each cell ~12× heavier and the text correspondingly smaller after the vision
  model rescales it — a tight crop is both cheaper and more legible.
* `--width` — upscale factor applied to each crop (2 = 2×, helps with small CJK glyphs, which
  are only ~28 px tall in a 960×544 frame).
* `--per-sheet` / `--sheet-width` — frames per contact sheet and its pixel width. Keep the
  sheet under ~1.3 Mpx: a sheet that is too large gets downscaled by the model and every cell
  becomes unreadable, which defeats the purpose.
* `--pad` — extra pixels kept above the crop, so a caption sitting just above the subtitle is
  still visible.

## `hardsub split`

```
hardsub split SRT [--out DIR]
```

Splits a bilingual SRT (one Chinese line + one English line per entry) into:

| File | Content |
|---|---|
| `name.zh.srt` | Chinese-only subtitle, **per-entry timing preserved** |
| `name.en.srt` | English-only subtitle, same |
| `name.bilingual.txt` | Chinese/English interleaved with `[0001]` index markers, for locating a line in the timeline |

`split` keeps the original per-entry cuts on purpose: it is what you use when you need to
point at a specific moment. If you want readable **continuous** text instead, use
`proofread` — the two commands are deliberately different, not redundant.

## `hardsub proofread`

```
hardsub proofread SRT [--out DIR] [--gap-ms 1200] [--max-para-chars 240]
                      [--json FILE] [--prompt-out FILE] [--fail-on-issue]
```

A sentence is usually chopped across several subtitle entries. `proofread` stitches the
entries back into continuous prose, then does two things with it:

1. **Mechanical (deterministic) checks** — things a script can decide, printed as a report:

   | Check | Meaning |
   |---|---|
   | `missing-space-script` | CJK glued to Latin, e.g. `在e中国`, `红色ta贯穿着` — OCR often eats decorative Latin letters into the Chinese line. **The highest-signal check.** |
   | `repeated-punctuation` | duplicated punctuation marks |
   | `unbalanced-quote` | quote / bracket counts do not match (may just be a quote spanning two entries) |
   | `no-terminal-punctuation` | sentence without terminal punctuation |

   > Note on paragraph splitting: hard-subtitle Chinese **almost never carries terminal
   > punctuation** — a three-minute film may contain a single `！` at the very end. Splitting
   > paragraphs on punctuation alone would yield one unreadable 800-character blob, so
   > paragraphs are cut at **soft breaks** (`，、；：,;:`) once they exceed `--max-para-chars`.
   > Consequently a paragraph legitimately ends on a comma, and "paragraph ends on a comma"
   > is deliberately **not** reported as a problem — it would only drown out the real signal.

2. **An AI semantic prompt** — writes `PROOFREAD.md` (filled from
   `prompts/02-proofread-txt.md`) with the paths and the mechanical report already embedded,
   ready to hand to a model for the *semantic* pass: fluency, terminology consistency, and
   whether the English actually matches the Chinese.

Outputs `name.zh.txt` and `name.en.txt` (paragraph-joined, blank line between paragraphs, so a
model can cite "paragraph 3" unambiguously), plus `name.bilingual.txt` with `[0001]`-indexed
per-entry pairs.

Exit code is `1` when mechanical issues exist **and** `--fail-on-issue` is given.

> Mechanical checks cannot replace frame-level review. Text that reads perfectly can still
> disagree with what is on screen. Use `review` for that; the two are complementary.

## `hardsub lint`

```
hardsub lint SRT [--json FILE] [--strict] [--max-show N]
```

Two severity tiers, because they mean very different things:

**`problems`** — structural, almost certainly wrong:

* sequential indices, legal timecodes, no overlap, no `end <= start`
* at most two lines per entry, non-empty text
* adjacent entries with identical text (should be merged)
* stock-footage watermark fragments mixed into a line

**`notes`** — heuristics, need a human or a frame to judge:

* a line not ending in terminal punctuation (**normal** for hard subtitles: sentences span entries)
* unbalanced quotes/brackets (a quote may legitimately open in one entry and close in the next)
* a line that looks like an on-screen Title-Case graphic rather than a subtitle

Exit code is `1` only when `problems` is non-empty, so `lint` can gate CI without being
defeated by the inherent messiness of hard-subtitle text.

Exit code is `0` when clean, `1` when issues are found (so it can gate CI).
