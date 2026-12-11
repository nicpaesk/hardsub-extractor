# Hardsub Extractor

Extract English subtitles burned into the picture of an MKV movie on Apple Silicon. Accurate mode runs local PP-OCRv5 server detection and recognition on every decoded frame, then builds a draft SRT from presentation timestamps. A review pack pairs each subtitle occurrence with its source image.

[Automatic review](docs/AUTOMATIC-REVIEW.md) · [Deep review](docs/DEEP-REVIEW.md) · [Mac guide](docs/APPLE-SILICON.md) · [CLI reference](docs/CLI.md) · [Validation](docs/VALIDATION.md) · [Roadmap](ROADMAP.md) · [Bilingual guide](BILINGUAL.md) · [简体中文](README.zh-CN.md)

This fork of [liuzhongze7/hardsub-extractor](https://github.com/liuzhongze7/hardsub-extractor) adds CPU support for exhaustive Accurate mode, variable-frame-rate timing, English-only review and an optional visual search. The original Fast, Auto and bilingual workflows remain available.

On a Mac, [deep review](docs/DEEP-REVIEW.md) runs five visual checks on every frame. PaddleOCR and Apple Vision run concurrently on multiple versions of each candidate image. Optional Tesseract readings stay separate. The original SRT is preserved.

## Install on an Apple Silicon Mac

Use a native Python 3.12 or 3.13 interpreter. Keep the installation path free of spaces and non-ASCII characters. Movie paths may contain either.

```bash
git clone https://github.com/nicpaesk/hardsub-extractor.git
cd hardsub-extractor
export HARDSUB_WORKDIR="$PWD/.hardsub"
./scripts/hardsub.sh setup --lang en --mode accurate --deep
```

Setup downloads the pinned VSE engine and models, installs dependencies and tests real inference. The tested Paddle backend uses ARM64 CPU and FP32. Allow room for the environment, a staged movie copy, a frame audit and review images. In a new shell, set `HARDSUB_WORKDIR` again from the repository root.

## Extract and review a movie on macOS

For unattended review, install and sign in to a vision-capable CLI. From the repository root, choose **one** of the commands below and select your movie in the Mac file picker.

| Reviewer | Command |
|---|---|
| Codex | `./scripts/hardsub.sh movie --codex` |
| Claude Code | `./scripts/hardsub.sh movie --claude` |
| Antigravity CLI | `./scripts/hardsub.sh movie --antigravity` |
| OpenCode | `./scripts/hardsub.sh movie --opencode` |

Use `--model` and `--reasoning` to choose a vision model and its effort for the entire review. Omit both to use the client's defaults on a new run. For example, on a Mac with access to GPT-6.3 Astra, run

```bash
./scripts/hardsub.sh movie --tesseract --codex --model gpt-6.3-astra --reasoning high
```

See [model and reasoning examples for all four clients](docs/AUTOMATIC-REVIEW.md#choose-a-model-and-reasoning-level). Resuming with the same client restores the saved choices.

**Automatic image review is selective by default.** The AI checks disagreements, low confidence, suspicious punctuation or spacing, possible omissions and timing alerts. High-confidence matches keep their original OCR text. The AI proofreads the entire dialogue and can request more screenshots. Add `--review-mode exhaustive` to visually inspect every occurrence and candidate. Local OCR always processes every frame in Accurate mode.

Add `--tesseract` to both setup and movie for the optional third OCR reader. To check a client without a movie, run `./scripts/hardsub.sh ai-review --codex --check` with your chosen flag. See [automatic review](docs/AUTOMATIC-REVIEW.md) for executable names, model selection, recovery and limits.

**Selecting a reviewer may send images and dialogue to its configured provider and consume quota.** For local pack preparation only, run `./scripts/hardsub.sh movie` without a reviewer flag.

The launcher probes your selected movie, runs English Accurate over the full picture, performs deep refinement and builds the blind review pack. An optional reviewer completes both visual passes for the selected images and runs diagnostics. It stops on the first failure or when it finds a text subtitle track. [Inspect or extract an existing text track](docs/APPLE-SILICON.md#extract-a-movie) before considering OCR.

Files go into `output/` and `review/` under your current directory. Use the printed pack path in the review steps below. The launcher uses the local `.hardsub` installation when available. An explicit `--workdir` or `HARDSUB_WORKDIR` takes priority.

For [individual commands](docs/DEEP-REVIEW.md#extract-and-prepare-the-pack), a smaller confirmed subtitle area or an existing extraction, follow the [Mac workflow](docs/APPLE-SILICON.md). Accurate has no default overall time limit. Its watchdog terminates a stalled process group after 900 seconds without log activity.

**Upgrading an existing run** — Keep the raw SRT and its audit files. Regenerate older visual reports using `refine --force` on the raw SRT. The visual SRT matches the raw bytes, including any fragmented OCR. The visual report holds color and spacing suggestions. Use an empty review directory for each run.

### Results and resume

The reviewed file appears in `review/<movie>.deep/<movie>.reviewed.srt` after verification. If interrupted during AI review, run `./scripts/hardsub.sh movie --codex --resume` with the selected reviewer and choose the same movie. The launcher also prints a resume command with the pack path filled in.

### Finish a manual review

Give a fresh Codex conversation the `PROMPT.md` path printed at the end of the run. Ask it to complete both stages and the diagnostic checks. Codex records exact visible lines for every occurrence and extra check in `transcription.json`. The prompt includes the exact `reveal` command for that pack.

Codex must inspect discrepancies against original and neighboring frames before writing a reviewed SRT. Preserve exact wording, capitalization, punctuation and line breaks. Report any uncertainty. See the [complete review procedure](docs/DEEP-REVIEW.md#review-with-codex).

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
