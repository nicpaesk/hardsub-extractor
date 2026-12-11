# Hardsub Extractor

Extract English subtitles burned into the picture of an MKV movie on Apple Silicon. Accurate mode runs local PP-OCRv5 server detection and recognition on every decoded frame, then builds a draft SRT from presentation timestamps. A review pack pairs each subtitle occurrence with its source image.

[Deep review](docs/DEEP-REVIEW.md) · [Mac guide](docs/APPLE-SILICON.md) · [CLI reference](docs/CLI.md) · [Validation](docs/VALIDATION.md) · [Roadmap](ROADMAP.md) · [Bilingual guide](BILINGUAL.md) · [简体中文](README.zh-CN.md)

This fork of [liuzhongze7/hardsub-extractor](https://github.com/liuzhongze7/hardsub-extractor) adds CPU support for exhaustive Accurate mode, variable-frame-rate timing, English-only review and an optional visual search. The original Fast, Auto and bilingual workflows remain available.

**For the most thorough checks on a Mac**, use [deep review](docs/DEEP-REVIEW.md). Five visual checks cover every frame. PaddleOCR and Apple Vision run concurrently on multiple versions of each candidate image. Optional Tesseract readings stay separate. Codex transcribes the pictures before revealing OCR. All automated suggestions leave the original text and timing intact.

## Install on an Apple Silicon Mac

Use a native Python 3.12 or 3.13 interpreter. Keep the installation path free of spaces and non-ASCII characters. Movie paths may contain either.

```bash
git clone https://github.com/nicpaesk/hardsub-extractor.git
cd hardsub-extractor
export HARDSUB_WORKDIR="$PWD/.hardsub"
./scripts/hardsub.sh setup --lang en --mode accurate --deep
```

Setup downloads the pinned VSE engine and models, installs dependencies and tests real inference. The tested Paddle backend uses ARM64 CPU and FP32. Allow room for the environment, a staged movie copy, a frame audit and review images. In a new shell, set `HARDSUB_WORKDIR` again from the repository root.

## Extract and review a movie

```bash
export HARDSUB_WORKDIR="$PWD/.hardsub"
movie="/absolute/path/Movie.mkv"
name="${movie##*/}"
base="$PWD/output/${name%.*}"
pack="$PWD/review/${name%.*}"
./scripts/hardsub.sh probe "$movie"
```

If the desired English subtitles already exist as a text track, [extract that track directly](docs/APPLE-SILICON.md#extract-a-movie). For burned-in dialogue, continue with OCR.

```bash
./scripts/hardsub.sh extract "$movie" --lang en --mode accurate \
  --area-frac "0 1 0 1" --out "$PWD/output"
./scripts/hardsub.sh refine --video "$movie" --srt "$base.srt" --deep
./scripts/hardsub.sh review --video "$movie" --srt "$base.visual.srt" --lang en --out "$pack"
```

The example scans the entire picture to cover unusual subtitle positions. A confirmed subtitle band reduces scene text. Accurate has no default overall time limit. Its watchdog terminates a stalled process group after 900 seconds without log activity.

To include Tesseract, add `--tesseract` to setup and `--engines paddle,vision,tesseract` to refine. It can help inspect ambiguous characters. Its readings never change text or trigger a recheck. For the [basic workflow](docs/APPLE-SILICON.md), omit `--deep` from setup, skip refinement and use `"$base.srt"` for review.

**Upgrading an existing run** — Keep the raw SRT and its audit files. Regenerate older visual reports using `refine --force` on the raw SRT. The visual SRT now matches the raw bytes, including any fragmented OCR. The visual report holds color and spacing suggestions. Use an empty review directory for each run.

### Finish the review

Give a fresh Codex conversation only the generated `PROMPT.md`. Ask it to complete both stages and the diagnostic checks. Codex records exact visible lines for every occurrence and extra check in `transcription.json`. Then it runs the following command and follows `comparison/COMPARE.md`.

```bash
./scripts/hardsub.sh reveal --pack "$pack"
```

Reveal checks completeness and saves the first readings. Codex must inspect discrepancies against original and neighboring frames before writing a reviewed SRT. Preserve exact wording, capitalization, punctuation and line breaks. Report any uncertainty.

After the verified file exists, run the following and follow the generated `PROOFREAD.md`.

```bash
verified="$pack/${name%.*}.reviewed.srt"
./scripts/hardsub.sh lint "$verified" --lang en
./scripts/hardsub.sh split "$verified" --lang en
./scripts/hardsub.sh proofread "$verified" --lang en
```

## How to verify a run

| File | What to check |
|---|---|
| `Movie.accuracy.json` | Complete status, matching total, decoded and processed counts, zero failures or skips, no fallbacks |
| `Movie.frames.jsonl` | One record per frame with PTS, crop hash, OCR text, boxes and scores |
| `Movie.hardsub.json` | Source movie, crop and extraction settings |
| `Movie.visual.json` | Optional color exclusions, possible omissions, spacing votes and alternate readings |
| `frames.json` in the pack | Frame index and PTS selected for each screenshot |

Each cue ends at the first blank or changed frame. At EOF the decoder's final duration or explicit stream end supplies the boundary. SRT rounds to milliseconds. Complete coverage can still contain OCR mistakes, particularly around fades, small punctuation or changing backgrounds.

## Development

```bash
.hardsub/venv/bin/python -m unittest discover -s tests -v
.hardsub/venv/bin/python tests/validate_accuracy.py --workdir .hardsub
.hardsub/venv/bin/python tests/validate_visual.py --workdir .hardsub
# On macOS with setup --deep, after validate_visual.py
.hardsub/venv/bin/python tests/validate_deep.py --workdir .hardsub
```

The integration checks use real local models and generated MKVs. See [recorded results and limits](docs/VALIDATION.md). Keep movies, review images, downloaded engines and local reports out of commits.

The wrapper is [MIT licensed](LICENSE). See [third-party notices](THIRD-PARTY.md) for the independently downloaded components.
