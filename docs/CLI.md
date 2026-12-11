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
| `movie` | Select a movie on macOS, run English Accurate and deep refinement, then optionally start an AI reviewer |
| `ai-review` | Check a CLI, start a blind English review or resume validated batches |
| `probe` | Inspect a video: resolution, fps, duration, audio/subtitle streams, ASCII-path check |
| `area` | Measure the burned-in subtitle band (`ymin ymax xmin xmax`) from sampled frames |
| `extract` | Extract hard subtitles from one or more videos into SRT |
| `refine` | Cross-check English Accurate results with macOS VideoSubFinder and optional cleaned OCR |
| `review` | Build per-entry frames, contact sheets and the review prompt |
| `reveal` | Compare complete English first readings against OCR |
| `split` | Split a bilingual SRT into `zh.srt` / `en.srt` / `bilingual.txt` |
| `proofread` | Stitch entries into continuous text, run mechanical checks, emit an AI semantic-check prompt |
| `lint` | Structural + language sanity checks on an SRT |

Use `HARDSUB_WORKDIR` to select the environment for the shell wrapper. The
`setup`, `movie`, `ai-review`, `area`, `extract`, `refine`, `review` and `reveal` commands also accept
`--workdir DIR`. Defaults depend on the platform.

* Windows: `C:\hardsub`
* Linux/macOS: `~/.hardsub`

The workdir **must not contain non-ASCII characters or spaces** — this is a hard requirement
of the underlying OCR engine. `hardsub` checks this and refuses to run otherwise.

---

## `hardsub setup`

```
hardsub setup [--workdir DIR] [--python PATH] [--skip-deps] [--engine-version REF]
              [--lang ch|en] [--mode fast|auto|accurate] [--pip-index URL] [--force] [--deep [--tesseract]]
```

* `--python PATH` — interpreter used to create the venv. Default: auto-detect `python3.12`/`python`.
  Python **3.12+** is required.
* `--skip-deps` — only fetch + patch engine layer and write config, do not touch pip.
* `--deep` installs the macOS Vision bridge. Add `--tesseract` to install the optional native Tesseract binding and checksum-verified English model. With `--skip-deps`, the Python packages must already exist.
* `--force` — re-download engine layer even if present.

The command is idempotent: re-running it repairs a broken install.
The default engine ref is audited commit `49983ecd4e8f27bbaec0ed34039cabab8bae87c1`.
Setup installs both mobile and PP-OCRv5 server models and the correct platform's
VideoSubFinder. It patches Accurate's CPU dispatch and exhaustive PTS adapter,
rejects an unknown upstream layout, and verifies a real OCR inference. Missing
files are repaired on rerun. Apple Silicon setup requires native ARM64 Python.
See [Apple Silicon guide](APPLE-SILICON.md) for the tested installation and commands.

## `hardsub movie` (macOS)

```bash
./scripts/hardsub.sh movie [VIDEO] [--tesseract] [--workdir DIR]
  [--codex | --claude | --antigravity | --opencode] [--model MODEL] [--reasoning LEVEL]
  [--review-mode selective|exhaustive] [--batch-size 3] [--agent-timeout 900] [--resume]
```

Omit VIDEO for a macOS file picker. Cancelling leaves the movie and outputs untouched.
The wrapper uses the repository's `.hardsub` installation if present, unless you
specify `--workdir` or `HARDSUB_WORKDIR`. Run `setup --deep` first. The optional
`--tesseract` flag requires `setup --deep --tesseract`.

Select a movie with burned-in English subtitles. The launcher checks the video
and stops if a text subtitle stream is present, the picture cannot be read or a
step fails. It runs `extract --lang en --mode accurate --area-frac "0 1 0 1"`,
`refine --deep` and `review --lang en` in sequence. Results go under `output/`
and `review/<movie>.deep/` in the current directory. Follow the printed
`PROMPT.md` for both review stages. For an existing draft or different crop,
use the individual commands instead.

With a reviewer selected, the launcher checks a generated image before extraction,
then runs selective image review, lint, split and full text proofreading.
`--review-mode exhaustive` sends every occurrence and candidate for image review.
`--resume` requires a reviewer and a matching existing movie pack. It skips
extraction and refinement and keeps the original review mode.

## `hardsub ai-review`

```
hardsub ai-review (--pack DIR | --check)
  (--codex | --claude | --antigravity | --opencode)
  [--review-mode selective|exhaustive] [--model MODEL] [--reasoning LEVEL]
  [--batch-size 3] [--agent-timeout 900] [--workdir DIR]
```

- The same provider options work on `movie`. Choose exactly one reviewer via
  a flag or `--agent codex|claude|antigravity|opencode`. `--claude-code` is an
  alias for `--claude`. The Antigravity CLI executable is `agy`.
- `--check` sends a synthetic image to test the configured model and sign-in.
  `--pack` starts or resumes a blind pack without starting OCR.
- `--review-mode selective` is the default for new automatic runs. The AI
  visually checks flagged occurrences and every extra candidate. Missing deep
  evidence or an unusable frame audit sends all IDs for review. Both modes
  proofread the complete text. The manual `review` and `reveal` commands still
  require a first reading for every ID.
- `--model` selects a vision-capable model. `--reasoning LEVEL` (aliases
  `--effort` and `--reasoning-effort`) requests a supported effort or
  OpenCode variant. OpenCode needs a `provider/model` when specifying a variant.
  New runs use client defaults when omitted. Resume with the same client to
  reuse saved settings. An explicit model uses its own effort default unless
  overridden. See [examples for each client](AUTOMATIC-REVIEW.md#choose-a-model-and-reasoning-level).
- `--batch-size` accepts 1 through 8 IDs per visual request. `--agent-timeout`
  is a positive per-request timeout in seconds.
- Selecting an AI client can send images and text to its configured provider.
  See [automatic review](AUTOMATIC-REVIEW.md) for data handling, output and recovery.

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
                [--stall-timeout SEC]
                [--force]
```

* `--area` — absolute pixel band, e.g. `--area "445 544 0 960"`.
* `--area-frac` — same band as 0–1 fractions of width/height, e.g. `--area-frac "0.82 1.0 0 1"`.
* `--auto-area` — call the `area` measurement per video first (requires OCR, adds ~1 min/video).
* `--out DIR` — output directory. Default: next to each video.
* `--lang` — recognition language. `ch` (default) means **Simplified Chinese + English
  bilingual**; other values follow the engine layer (`chinese_cht`, `en`, `japan`, `ko`,
  `vi`, `ar`, `es`, `fr`, `de`, `ru`, ...).
* `--mode` — `fast` (default, original VSE + mobile PP-OCRv5), `auto` (original VSE),
  `accurate` (every-frame detection **and** recognition with PP-OCRv5 server models
  on CPU, no sampling or VSF fallback). Accurate bypasses VSE's fuzzy merging,
  one-second extension and word rewriting; one-frame subtitles are retained.
* `--timeout` — total extraction seconds: default `1800` for Fast/Auto, `0`
  (unlimited) for Accurate. An explicit positive value overrides either default.
* `--stall-timeout` — process-tree watchdog after this many seconds without log
  activity; default `900`, `0` disables. Genuine process/OCR/decoder failures return
  an error. Ctrl-C terminates the extraction process group.
* `--force` — re-extract even if the SRT already exists.

Output: `<out>/<name>.srt`. Non-ASCII video paths are transparently copied into the ASCII
workdir first, so you can keep your videos wherever you like.
Accurate outputs `.frames.jsonl` (one entry per processed frame) and
`.accuracy.json` (exact counts, backend/models, failure status and event boundaries).
It requires a fresh run or `--force` if the SRT already exists. PTS defines half-open
subtitle intervals; SRT rounds to the nearest millisecond. Missing/corrupt timing
fails instead of using average FPS. Full-image `--area-frac "0 1 0 1"` avoids
clipping unusual subtitle positions but includes scene text for review to remove.

## `hardsub refine`

```
hardsub refine --video VIDEO --srt ORIGINAL.srt [--fill RRGGBB ...]
               [--outline RRGGBB] [--tolerance 32] [--clean-ocr]
               [--deep] [--engines paddle,vision,tesseract]
               [--stall-timeout 900] [--force]
```

Optional macOS pass for a completed `--mode accurate --lang en` run. Keep the
original SRT beside its `.hardsub.json`, `.accuracy.json` and `.frames.jsonl`.
The command checks frame coverage, PTS and pixel hashes against the source.
It uses an isolated copy of the bundled VideoSubFinder CLI and settings.
No global settings are changed. Failures abort the pass.

* `--deep` enables [automatic style discovery, a frame-level pixel check and parallel OCR](DEEP-REVIEW.md). It includes cleaned OCR. Without this flag at least one `--fill` is required. Deep and standard refinement use the same output names.
* `--engines` selects a comma-separated subset of `paddle,vision,tesseract` for deep refinement only. The default is `paddle,vision`. Add Tesseract explicitly for advisory readings only. Its differences never trigger rechecks. The programs run concurrently for each image variant. There is no automatic engine substitution.

* `--fill` accepts hex `EBEBEB`, decimal `235,235,235` or a quoted VideoSubFinder
  string such as `"RGB: r:235 g:235 b:235 L:235"`. Repeat for multiple colors.
  RGB determines the color. The program computes luminance for the VSF settings.
* `--outline` uses the same formats. Only supply it if all captions share that
  outline. The mask requires an outline pixel within four pixels of the fill.
* `--tolerance` sets the allowed difference per RGB channel (0–255) for local
  pixel masks. VSF uses its own color tolerances. An OCR box needs at least
  three matching pixels and at least 1% of its pixels matching the mask.
* `--clean-ocr` runs both PP-OCRv5 server models on a black-on-white mask from
  one middle frame per draft entry and possible missed interval. Results and
  disagreements go into the report for visual review only.
* `--stall-timeout` sets the watchdog in seconds with no worker log output.
  Zero disables it. There is no total time limit.
* `--force` replaces existing `ORIGINAL.visual.srt` and `ORIGINAL.visual.json`
  when retuning. Keep verified edits in a separate reviewed SRT.

The visual SRT is byte-identical to the raw SRT. The report retains the original
`segments`, separate review-only `proposals`, and `checks`. Deep reports record
the palette, unrestricted color, grayscale, edge and temporal passes separately
under `verification.channels`. Inspect the frame counts for all five channels.
Use the [Mac workflow](APPLE-SILICON.md#cross-check-with-videosubfinder) for
color selection, voting rules and interpretation of visual checks.

## `hardsub review`

```
hardsub review --video VIDEO --srt FILE [--out DIR]
               [--at 0.8] [--per-sheet 8] [--width 2] [--sheet-width 1280]
               [--pad 6] [--y "ymin,ymax"]
               [--lang en|ch]
```

English review starts with a **blind transcription**. Choose an empty output
directory. Existing work is protected. The default is `<workdir>/review/<name>`.
The pack includes `PROMPT.md`, `frames/`, `frames.json`, `sheets/`,
`blind-manifest.json` and an empty answer form in `transcription.json`. Labels
show only IDs and times. The bilingual workflow keeps its original labeled
sheets, `entries.tsv` and `original.srt` at the pack root.

For `<name>.visual.srt`, keep the corresponding `.visual.json` beside it. The
default directory is `<workdir>/review/<name>.visual`. Regenerate visual
reports from versions that applied color filtering automatically using
`refine --force` on the original raw SRT. C-numbered checks show suspected
omissions and exclusions even with an empty SRT. Deep reports add neighboring
frames for each E and C occurrence in `evidence/`.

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
* `--lang en` — select the English literal-transcription prompt; auto-detected from
  extraction metadata when omitted. English/Accurate uses sequential PTS decoding
  to capture the displayed frame, including one-frame VFR subtitles. `frames.json`
  records frame indices/PTS. After reveal, `comparison/entries.tsv` preserves multiline fields with standard
  TSV quoting and a `lines_json` array. Labels sit above the picture. Missing
  screenshots fail the pack. `--at` must satisfy `0 <= at < 1`.

## `hardsub reveal`

```bash
hardsub reveal --pack DIR
```

After inspecting every screenshot, fill in each ID in `transcription.json`.
Keep the manifest hash. Use status `visible` with a nonempty array of literal
lines, `none` with an empty array, or `uncertain` with an explanatory `note`.
Every item requires a `lines` array. The command rejects incomplete responses,
duplicate or unknown IDs, a different pack, changed source files or changed
pictures. Keep the pack and source files in place. A second reveal cannot
overwrite the first reading.

The `comparison/` directory contains `COMPARE.md`, `blind.json`,
`comparison.json`, `original.srt` and `entries.tsv`. Visual packs add
`visual.json` with the primary evidence and a separate `third-opinion.json`
if Tesseract ran. No reviewed SRT is produced automatically. Follow
[the two-stage procedure](DEEP-REVIEW.md#review-with-codex).

## `hardsub split`

```
hardsub split SRT [--out DIR] [--lang en|ch]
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
For English-only subtitles, `--lang en` preserves all original line breaks in
`.en.srt`; an empty `.zh.srt` is expected. Two English lines are not treated as
Chinese + English. Repeated dialogue after a gap is retained.

## `hardsub proofread`

```
hardsub proofread SRT [--out DIR] [--gap-ms 1200] [--max-para-chars 240]
                      [--json FILE] [--prompt-out FILE] [--fail-on-issue]
                      [--lang en|ch]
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
With `--lang en`, missing Chinese is not an error and `PROOFREAD.md` uses the
English diagnostic prompt. It forbids rewriting, translation or invented text;
suspected errors require frame evidence. The continuous reading view keeps
repetitions and must not overwrite SRT line breaks.

> Mechanical checks cannot replace frame-level review. Text that reads perfectly can still
> disagree with what is on screen. Use `review` for that; the two are complementary.

## `hardsub lint`

```
hardsub lint SRT [--json FILE] [--strict] [--max-show N] [--lang en|ch]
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

`--lang en` permits more than two original English lines and disables the
bilingual Title-Case graphic heuristic. Exact duplicates are flagged only when
their time intervals touch; repetition after a blank gap is legitimate. Invalid
blocks/timecodes and nonsequential input indices are reported, not silently lost.
