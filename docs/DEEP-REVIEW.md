# Deep review on Apple Silicon

Use this optional workflow when unattended processing time is less important than finding missed dialogue, tiny punctuation changes and incorrect boundaries. It builds on an English Accurate extraction. All recognition stays on the Mac.

## Install once

Use an ASCII installation directory without spaces, native ARM64 Python 3.12 and a macOS version with compatible native wheels. The tested Tesseract wheel targets macOS 15 or newer. From the repository root run

```bash
export HARDSUB_WORKDIR="$PWD/.hardsub"
./scripts/hardsub.sh setup --lang en --mode accurate --deep
```

Setup installs the regular models, PyObjC's Vision bridge and the native `tesserocr` wheel. It fetches the English `tessdata_best` model at a pinned revision and verifies its SHA-256. It does not purchase, install or call a desktop OCR subscription or upload images to a remote service.

## Run on a movie

In a new shell, set the workdir again. Change only the movie path.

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

Skip `extract` when you have its matching SRT, frame audit and metadata. If a previous refinement exists, back up any visual draft you want to keep. Add `--force` to **refine** to replace only the generated visual draft and report. Use a separate review folder for each run. A small, confirmed crop can reduce scene text and memory use. Include all subtitle positions and all lines.

## What runs on each frame

1. Accurate uses PaddleOCR PP-OCRv5 server models for every frame, including blanks. It records text, timing and a hash of the crop.
2. Deep refinement estimates colors and letter geometry from recurring OCR boxes. It records up to 64 profiles, including approximate fill, surrounding color, vertical range, letter height, stroke width, alignment and line spacing. It tries the main fill and up to three recurring alternatives in similar positions. Each fill gets a separate VideoSubFinder search. Override the palette with one or more `--fill` options. The estimated outline is advisory. Supply `--outline` only if all captions share it.
3. The audit pass verifies every frame against the original hashes and timestamps. It measures horizontal bands of letter-sized ink and changes in their shapes across the entire selected crop, even when OCR and VideoSubFinder are empty. It compares these signals with the visual draft. Missing or extra lines and unexplained transitions become review checks. Source PTS determine timing.
4. Deep refinement preserves the [conservative spacing vote](APPLE-SILICON.md#how-to-interpret-the-visual-draft). Additional readings never rewrite dialogue or move timestamps.

## What runs per subtitle and candidate

The program ranks frames for sharpness and selects an original image. Where at least three stable frames exist, it also builds a median image from up to nine neighboring frames inside the same visually stable portion of that occurrence. A one-frame cue keeps its original image.

For each selected image variant, the requested engines run concurrently. By default these are PaddleOCR on CPU, Apple Vision in accurate English mode with language correction off, and Tesseract with the English LSTM model. macOS chooses Vision's compute device. The pass makes no GPU or Neural Engine claim.

The variants include the original, inverted grayscale, local contrast enhancement, three mask thresholds, an outline-preserving cutout, 2× and 3× enlargements, individual detected rows and the temporal median when available. Magnification uses the detected vertical extent when available. Full-picture 4K inputs can demand substantial memory.

A failed engine aborts refinement. Inspect `$HARDSUB_WORKDIR/refine-<name>.log`. If a sandbox denies Vision, run from a normal macOS Terminal, or explicitly select `--engines paddle,tesseract`. Only the supplemental pass changes. Accurate always uses PaddleOCR. The no-progress watchdog defaults to 900 seconds and there is no total time limit.

## Review with Codex

Ask Codex to follow `PROMPT.md` in the pack. Check every entry and each C-numbered candidate. Review time scales with the number of occurrences and checks. The user does not need to step through the entire movie manually.

| Evidence | Contents |
|---|---|
| `sheets/`, `frames/` | Numbered overview and original screenshots |
| `evidence/E0001.png` | Previous frame, first visible frame, sharpest original, median, last visible frame and first frame after the cue |
| `evidence/C0001.png` | Equivalent context for an exclusion or suspected omission |
| `visual.json` | Profile estimates, verification counts, frame indices, every variant's readings and disagreements |

The first and last visible frames are inclusive. The SRT end is exclusive. A missing neighbor at the edge of a movie or an unavailable composite is explicitly marked. Compare the original pixels even if several engines agree. For example, two readings can independently mistake an exclamation mark for a letter.

After the verified SRT exists, finish the checks and follow the generated proofread prompt.

```bash
verified="$pack/${name%.*}.reviewed.srt"
./scripts/hardsub.sh lint "$verified" --lang en
./scripts/hardsub.sh split "$verified" --lang en
./scripts/hardsub.sh proofread "$verified" --lang en
```

## Limitations

Pixel changes are independent of OCR text and VSF detection, but use the selected color palette. A poorly chosen fill, a fade, signs, animation or a background of similar color can hide a line or trigger many false alerts. Small punctuation changes can fall below the visual threshold. All image processing and alternate readings are evidence for review. Zero alerts cannot prove perfect recognition. See the [synthetic test results](VALIDATION.md).
