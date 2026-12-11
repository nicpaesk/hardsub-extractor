# Deep review on Apple Silicon

Use this workflow for English subtitles burned into a movie. PaddleOCR reads every decoded frame in Accurate mode. Deep refinement uses five visual checks across the entire selected area and runs the requested readers on multiple images per occurrence and candidate. Automatic review selects screenshots for the AI. Manual review covers every occurrence and candidate.

## Install

Use native ARM64 Python 3.12 or 3.13 and an ASCII installation directory without spaces. Run from the repository root.

```bash
export HARDSUB_WORKDIR="$PWD/.hardsub"
./scripts/hardsub.sh setup --lang en --mode accurate --deep
```

The default supplemental readers are PaddleOCR and Apple Vision. For an optional third opinion, add `--tesseract` to **setup**. This installs the native `tesserocr` wheel and verifies the pinned English `tessdata_best` model by SHA-256. The tested wheel requires macOS 15 or newer. An existing installation with all three readers can skip setup.

## Extract and prepare the pack

For a new extraction on macOS, use the picker from the repository root.

```bash
./scripts/hardsub.sh movie
```

Add `--tesseract` for all three installed engines. Choose the source movie in
the dialog. The launcher stops if it finds text subtitles or a step fails.
After it finishes, go directly to [review with Codex](#review-with-codex)
using the printed prompt path.

### Individual commands

For more control, use these separate steps. Replace `/absolute/path/Movie.mkv`
with the actual movie path. Run each step only after the previous one succeeds.

```bash
export HARDSUB_WORKDIR="$PWD/.hardsub"
movie="/absolute/path/Movie.mkv"
name="${movie##*/}"
base="$PWD/output/${name%.*}"
pack="$PWD/review/${name%.*}.deep"
./scripts/hardsub.sh probe "$movie"
```

If the wanted English track is already present as text, [extract it directly](APPLE-SILICON.md#extract-a-movie). For burned-in dialogue run

```bash
./scripts/hardsub.sh extract "$movie" --lang en --mode accurate \
  --area-frac "0 1 0 1" --out "$PWD/output"
./scripts/hardsub.sh refine --video "$movie" --srt "$base.srt" --deep
./scripts/hardsub.sh review --video "$movie" --srt "$base.visual.srt" \
  --lang en --out "$pack"
```

For all three readers, add `--engines paddle,vision,tesseract` to **refine**. They run concurrently on each image variant. Tesseract is advisory even when installed. Its disagreements never raise review priority or change a subtitle. Selecting an unavailable reader fails explicitly.

### Existing extractions

Skip extraction when the raw SRT and matching `.frames.jsonl`, `.accuracy.json` and `.hardsub.json` are available. Older visual drafts may have lost real text. Archive any visual files you want to keep, then regenerate them with `refine --force` using the **raw** SRT. The new `.visual.srt` is a byte-for-byte copy of the raw SRT. Both standard and deep refinement store suggested changes in `.visual.json`. Use a new empty review folder each time. Finish a review before replacing its source files.

## Automatic review

For unattended processing, add `--codex`, `--claude`, `--antigravity` or
`--opencode` to the movie launcher. With a fresh pack from the individual
commands, run `./scripts/hardsub.sh ai-review --pack "$pack" --codex` with
the desired flag. This can send screenshots and dialogue to your configured
provider. The default is selective image review and complete text proofreading.
Add `--review-mode exhaustive` to send every occurrence and candidate.
Read [automatic review and recovery](AUTOMATIC-REVIEW.md) first.

## Review with Codex

Open a fresh Codex conversation in this repository. Give it only the pack's `PROMPT.md` and ask it to complete both passes. If the context has already seen the OCR, starting fresh helps prevent anchoring. Without a reviewer flag the local commands prepare evidence and validate answers. They cannot ensure a person or agent looked at the pictures. They make no calls to an AI service. Sharing images with Codex is a separate review step.

1. **Transcribe from pixels.** The pack has pictures labeled only with IDs and times. `E` marks a raw occurrence and `C` marks an additional check. Codex inspects every occurrence, even repeated phrases, and records the exact visible lines in `transcription.json`. Each item must be `visible`, `none` or `uncertain`. An uncertain answer needs a note. No predictions are in this initial pack. Keep outside logs, reports and subtitles closed.
2. **Reveal.** After completing all items, Codex runs the following command using the actual pack path in the generated prompt.

```bash
./scripts/hardsub.sh reveal --pack "$pack"
```

3. **Resolve differences.** Follow `comparison/COMPARE.md`. Reopen every discrepancy on enlarged originals and inspect neighboring frames. Never guess, rewrite, translate or normalize visible text. Keep original capitalization, punctuation, spacing, typos and line breaks. A color exclusion can be a missed second line. A candidate may duplicate a cue or show scene text alone. Record each disposition.
4. **Finish.** Write the reviewed SRT and evidence report in the pack root. Run these checks and follow the diagnostic `PROOFREAD.md`.

```bash
verified="$pack/${name%.*}.reviewed.srt"
./scripts/hardsub.sh lint "$verified" --lang en
./scripts/hardsub.sh split "$verified" --lang en
./scripts/hardsub.sh proofread "$verified" --lang en
```

### Evidence files

| Path inside the pack | Contents |
|---|---|
| `sheets/`, `frames/` | Numbered overview and enlarged original screenshots |
| `evidence/E0001.png`, `evidence/C0001.png` | Previous, first, clearest, median, last and following frames for deep review |
| `blind-manifest.json` | Screenshot mapping, source paths, file hashes, movie size and modification time |
| `comparison/blind.json` | Snapshot of the complete first reading at reveal |
| `comparison/original.srt`, `comparison/entries.tsv` | Draft and exact line arrays |
| `comparison/comparison.json` | First readings, raw lines, reasons to recheck and references to proposals |
| `comparison/visual.json` | Per-channel observations, primary readings, proposals and their supporting votes |
| `comparison/third-opinion.json` | Optional Tesseract readings by ID and variant. Consult only for remaining ambiguity. |

The first and last visible frames are inclusive. Use the PTS of the first changed or absent frame as the exclusive end. The final frame uses the decoder's end time. Only visual evidence justifies changing boundaries. Preserve one-frame appearances and genuine blank gaps.

## How the checks work

Accurate records the original text boxes, crop hashes and PTS for every frame. Deep refinement learns up to 64 style profiles from recurring boxes and searches the main fill plus up to three similar-position alternatives in VideoSubFinder. Override with one or more `--fill` options. Supply `--outline` only for a consistent outline. VideoSubFinder times serve as search hints. The audit verifies the decoded pixels, frame order, timings and corresponding raw text before accepting the report.

| Channel | Signal |
|---|---|
| `palette` | Learned or supplied fills and optional outline |
| `unrestricted` | Local contrast in any RGB channel, including equal-luminance colors |
| `grayscale` | Light and dark local luminance contrast |
| `edges` | Canny edges on the original grayscale image |
| `temporal` | Persistent high-contrast pixels matching an adjacent frame in all color channels |

Only the palette channel depends on the selected colors. Each channel records its frame count and runs of observed lines in `verification.channels`. A run starts at its zero-based frame and ends at the next run or EOF. A spatial change can trigger a check even if OCR and VideoSubFinder both missed it. Missing temporal support alone cannot suppress a brief cue. Unexplained splits can use the existing entry's boundary sheet. Color and [spacing proposals](APPLE-SILICON.md#how-to-interpret-the-visual-draft) always require verification.

Each occurrence or candidate gets supplemental OCR on the clearest original, inverted grayscale, local contrast, multiple mask thresholds, an outline-preserving cutout, enlargements and individual detected rows. A temporal median uses three to nine stable frames when available. It cannot replace original pixels. PaddleOCR uses the PP-OCRv5 server models on CPU. Apple Vision uses accurate English mode with language correction off. macOS chooses its compute device.

## Limits

A full-picture 4K run can demand substantial memory and produce many false alerts from scenery. A confirmed crop reduces scene text if it includes every caption position. Fades, small punctuation, animation and low contrast can still hide changes. The five signals share the same source pixels and glyph grouping. Zero alerts cannot prove perfect recognition. See [validation](VALIDATION.md).

A failed reader aborts refinement. Inspect `$HARDSUB_WORKDIR/refine-<name>-<pid>.log`. If a sandbox blocks Vision, use a normal macOS Terminal or explicitly select `--engines paddle`. The no-progress watchdog defaults to 900 seconds with no overall time limit.
