# English movie subtitles on Apple Silicon

For automatic color selection, independent visual checks on every frame,
concurrent local OCR engines and six-panel evidence sheets, use the
[deep review workflow](DEEP-REVIEW.md). The basic workflow below also
supports a manually selected color and a single supplemental OCR engine.

For hands-off review, see [automatic review](AUTOMATIC-REVIEW.md). Select
one signed-in client with `movie --codex`, `movie --claude`,
`movie --antigravity` or `movie --opencode`. The default sends selected
screenshots and the full subtitle text to the configured reviewer.
Add `--review-mode exhaustive` to check every subtitle image.

## Set up the environment

The commands below install into `.hardsub/`, which Git ignores. The tested Mac used native ARM64 Python 3.12.7, PaddlePaddle 3.3.1, PaddleOCR 3.4.1,
PaddleX 3.4.3 and PyAV 16.1.0. The installed FFmpeg and macOS VideoSubFinder are
ARM64 binaries. Exact installed package versions are saved by setup in
`.hardsub/requirements-installed.txt`. No Rosetta or cloud OCR is required.

From the repository directory, use:

```bash
export HARDSUB_WORKDIR="$PWD/.hardsub"
./scripts/hardsub.sh setup --python "$(command -v python3.12)" --lang en --mode accurate
```

Install a native ARM64 Python 3.12 first or substitute the path to Python 3.13.
Rerunning setup checks and repairs the installation.
Keep the workdir ASCII and free of spaces. Setup downloads local mobile **and
server** models and platform-specific VideoSubFinder files, applies the patches,
installs dependencies and runs a real OCR inference. `--skip-deps` reapplies
patches/configuration and runs the same smoke test without reinstalling packages.

The wrapper sets the Paddle environment and engine import path for each process.
There is no need to change your global Python, shell startup files or system packages.
The default workdir elsewhere remains `~/.hardsub`; export the variable above to
use this repository-local installation. Run only one extraction/setup at a time per
workdir: VSE's configuration is shared.

## Extract a movie

```bash
export HARDSUB_WORKDIR="$PWD/.hardsub"
./scripts/hardsub.sh probe "/absolute/path/Movie.mkv"
```

If the desired English subtitles already exist as a text track, use the stream
identified by the probe/ffprobe output instead of OCR, for example:

```bash
ffmpeg -i "/absolute/path/Movie.mkv" -map 0:s:0 -c:s srt "Movie.srt"
```

For burned-in subtitles, this extraction command covers the whole image so it
cannot clip subtitles at unexpected positions:

```bash
./scripts/hardsub.sh extract "/absolute/path/Movie.mkv" \
  --lang en --mode accurate --area-frac "0 1 0 1" \
  --timeout 0 --stall-timeout 900 --out "$PWD/output"
```

Full-image OCR also collects scene text, which must be removed during review.
If all subtitle positions are known, reduce the band to exclude unrelated text,
for example `--area-frac "0.65 1 0 1"` for the bottom 35%. Confirm that **every
subtitle line and position** fits before narrowing it. Automatic `area` measurement
uses samples and can miss rare positions; it is not a completeness guarantee.
Area selection does not change Accurate's every-frame processing.

Accurate has no default overall time limit (`--timeout 0`). A separate watchdog
kills the entire process tree after 900 seconds without log activity. Raise
`--stall-timeout` for unusually slow frames/model startup; `0` disables it.
Ordinary OCR/decoder exceptions and nonzero process exits fail immediately, with
no silent fallback. Interrupting with Ctrl-C also terminates the process group.
Fast/Auto retain their 1,800-second default total timeout.

Input paths containing spaces or non-ASCII text are copied to safe, unique names.
Accurate also stages other inputs to isolate its output from existing subtitles.
Allow disk space for a movie copy, the per-frame audit, models and the environment.

## What Accurate actually does

The audited upstream is VSE 2.2.0, commit
[`49983ecd4e8f27bbaec0ed34039cabab8bae87c1`](https://github.com/YaoFANGUK/video-subtitle-extractor/tree/49983ecd4e8f27bbaec0ed34039cabab8bae87c1).
Its original `backend/main.py` requires an accelerator to select
`extract_frame_by_det()`. Setup removes that gate and installs an early Accurate
dispatch into that method. Inside it, the repository's `hardsublib.accurate`
adapter handles decoding, OCR and subtitle serialization. It bypasses VSE's
asynchronous queue and lossy postprocessing. Merely removing the GPU gate would
still leave average-FPS timestamp conversion, fuzzy text comparison, text cleanup
and a one-second minimum subtitle duration.

- PyAV performs a complete sequential decode to establish the actual frame count
  and presentation timestamps. It does not trust MKV `nb_frames` or average FPS.
- A second sequential decode runs **both detection and recognition on every frame**,
  including blank frames. Each index, PTS and duration must match the first pass.
  No frame seeking, sampling, image deduplication or OCR-result caching is used.
- Local **PP-OCRv5_server_det** and **PP-OCRv5_server_rec** load explicitly with
  native Paddle CPU, FP32, MKLDNN/HPI disabled. No mobile-model or VSF fallback is
  allowed. Recognition confidence does not discard text; low scores are audited.
  Detection thresholds are 0.3/0.3 (pixel/box), favoring recall at the cost of more
  scene text/false positives. No threshold guarantees perfect detection.
- Only consecutive, exactly equal line arrays are combined. Any OCR text or line
  break change creates a boundary. Blank frames end the current subtitle. A
  one-frame subtitle is retained. Nothing is spellchecked or rewritten.
- Intervals are **[first visible PTS, first changed/blank PTS)**. At EOF the last
  frame's duration supplies the end (or the explicit video-stream end when that
  duration is absent). Missing/duplicate/nonmonotonic timestamps, corrupt decoded
  frames and unknown final duration fail instead of guessing from FPS.
- Times are relative to the container's start time; if that is absent, the first
  video PTS is the documented origin. SRT rounds to the nearest millisecond
  (at most 0.5 ms quantization); the sidecars retain exact rational times and PTS.

The terminal and `engine-Movie.log` show algorithm, model paths/names, backend,
preflight count, processed count, percentage, speed, failures and fallback status.
These are the output files:

| File | Meaning |
|---|---|
| `Movie.srt` | Raw OCR draft, **not reviewed** |
| `Movie.frames.jsonl` | One record per processed frame: zero-based index, raw PTS/time base/duration, crop hash, literal OCR lines, boxes and confidence |
| `Movie.accuracy.json` | Completion/coverage counts, model configuration, exact event boundaries, failures and fallback list |
| `Movie.hardsub.json` | Video, area, language and mode metadata used for review |

Require `status: complete`, `total_video_frames == processed_frames`, zero failed
or skipped frames and an empty fallback list before calling a run exhaustive.
This verifies **processing coverage**, not OCR correctness. Identical wrong OCR on
two different subtitles can still hide a text change. Fades, tiny text, unusual
fonts, moving backgrounds and compression remain difficult. Exact matching may
also fragment one subtitle when OCR fluctuates. Visual review must resolve that;
the extraction deliberately does not smooth over short changes.

## Cross-check with VideoSubFinder

This optional pass borrows color filtering and a separate visual search from
the tutorial. It runs locally on the installed Mac. It reuses the Accurate
frame audit, so experimenting with colors does not require another full OCR run.
Use the **original** SRT and keep its three sidecars in the same folder.

1. Check a frame with the tallest subtitle and any alternative subtitle positions
   before choosing the extraction area. Include all lines. If unsure, keep the
   whole picture. For a first look you can save samples with
   `./scripts/hardsub.sh area --video "$movie" --save-frames "$PWD/area-frames"`
   after setting `movie` below.
2. Sample the center of a thick letter on an original frame. Avoid edges,
   shadows and fades. You can use Digital Color Meter on the Mac or paste a
   VideoSubFinder RGB value directly. The example uses a light gray fill
   `235,235,235`. **Replace it with your movie's actual color.**
3. If captions change color, add another `--fill` for each one. Try
   `--outline 101010` only for a consistent near-black outline. A wrong outline
   can produce a misleading suggestion. Start without it.

Run from the repository root. Skip the `extract` command if you already have
the original Accurate files in `output`.

```bash
export HARDSUB_WORKDIR="$PWD/.hardsub"
movie="/absolute/path/Movie.mkv"
name="${movie##*/}"
base="$PWD/output/${name%.*}"

./scripts/hardsub.sh extract "$movie" --lang en --mode accurate \
  --area-frac "0 1 0 1" --out "$PWD/output"

./scripts/hardsub.sh refine --video "$movie" --srt "$base.srt" \
  --fill 235,235,235 --clean-ocr

./scripts/hardsub.sh review --video "$movie" --srt "$base.visual.srt" \
  --lang en --width 2 --out "$PWD/review/${name%.*}.visual"
```

Give Codex the generated `PROMPT.md`. The usual lint, split and proofread
commands below apply to the reviewed SRT in this new directory. To retune
colors, add `--force` to **refine** and regenerate the pack in a fresh directory. The original
SRT and every-frame audit remain available for comparison.

### How to interpret the visual draft

Both standard and deep refinement copy the raw SRT byte for byte. All exclusions
and spacing changes are proposals in the visual report. To migrate an older
filtered draft, keep the raw SRT and its three sidecars, back up old reports
and rerun refinement with `--force`. Use a new directory for the review.

- Each color gets an independent search using the bundled ARM64 VideoSubFinder
  and FFmpeg. Its intervals are approximate. All output boundaries still come
  from the original frame PTS. The search can miss short cues. A missing VSF
  match alone never removes an OCR result.
- The pass verifies every decoded frame against its original audit and tests
  the colors inside each recognized box. It can propose excluding a differently
  colored sign while keeping dialogue on that same frame. Check each suggestion
  against the pixels. A second subtitle line can have a different color.
- Within a visual interval, a spacing vote requires matching case, punctuation,
  line breaks and all characters except ordinary spaces. The matching color
  pixels inside the boxes must also overlap the first frame's mask by at least
  97% (Dice coefficient). Only an exact reading supported by more than half
  the frames becomes the suggested wording. Ties keep the original sequence. Blank frames interrupt
  voting. A real spacing change can still fool this heuristic.
- `--clean-ocr` runs the same local server models on a second, high-contrast
  image. Check disagreements on the original screenshot. The cleaned reading
  never replaces text automatically.
- After reveal, read `comparison/visual.json` in the pack and inspect every numbered subtitle and
  C-numbered image. A possible miss is a VSF candidate with no surviving OCR
  text. Check the actual first and last visible frames before adding anything.
  Complete gaps missed by both systems remain possible. A final playback
  comparison with the reviewed SRT loaded as an external subtitle in VLC can
  expose those omissions. Never change timing to match speech.

## Review every subtitle occurrence

For the original Accurate draft, use the following command. If you already
built the visual review pack above, continue with that pack.

```bash
./scripts/hardsub.sh review --video "/absolute/path/Movie.mkv" \
  --srt "$PWD/output/Movie.srt" --lang en --width 2 \
  --out "$PWD/review/Movie"
```

Use an empty review directory and start a fresh Codex conversation with
`review/Movie/PROMPT.md`. Ask Codex to complete both stages. It checks every
occurrence and extra candidate against its screenshot and records exact lines
in `transcription.json`. Repeated dialogue is a separate occurrence. The
prompt gives Codex the reveal command for the chosen directory. For this example
it runs

```bash
./scripts/hardsub.sh reveal --pack "$PWD/review/Movie"
```

Continue with `comparison/COMPARE.md` and recheck all disagreements on the
source images. [Deep review](DEEP-REVIEW.md#review-with-codex) explains the
two passes and optional third reader. English mode is inferred from
`Movie.hardsub.json` when `--lang` is omitted.

The English prompt preserves exact wording, punctuation, capitalization, speaker
dashes and original line breaks. It prohibits translation, rewriting, invented text
and silent correction of as-broadcast errors. A diagnostic reading pass may flag
suspected OCR errors, but only visual evidence authorizes corrections.

English/Accurate screenshots are selected by PTS from the frame **displayed at**
the requested time. This avoids seeking to the next frame and showing a different
subtitle for a one-frame entry. `frames.json` records that selection. After reveal,
`comparison/entries.tsv`
includes quoted multiline text, exact line arrays and screenshot paths. Labels
are placed above the screenshots so they do not obscure subtitle pixels. Missing
screenshots fail the pack rather than misaligning later labels.

After Codex completes the visual review and writes `Movie.reviewed.srt`:

```bash
./scripts/hardsub.sh lint "$PWD/review/Movie/Movie.reviewed.srt" --lang en
./scripts/hardsub.sh split "$PWD/review/Movie/Movie.reviewed.srt" --lang en
./scripts/hardsub.sh proofread "$PWD/review/Movie/Movie.reviewed.srt" --lang en
```

Then have Codex follow the generated `PROOFREAD.md` and archive the diagnostic
report. The `.en.srt` preserves original line breaks. Empty Chinese exports are
expected for English-only material. The continuous `.en.txt` is a reading aid,
not a replacement for the authoritative SRT. The bilingual workflow remains
available with `--lang ch`/the existing bilingual prompts.

## Apple acceleration investigation

[Paddle's macOS installation documentation](https://www.paddlepaddle.org.cn/documentation/docs/en/install/pip/macos-pip_en.html)
specifies ARM64 and CPU-only support. The audited VSE hardware helper enumerates
ONNX providers, including CoreML, but its actual `OcrRecogniser.init_model()` selects
Paddle `gpu:0` for CUDA or `cpu` otherwise; it never creates an ONNX session.
Provider enumeration is therefore not evidence of OCR acceleration.

[ONNX Runtime's CoreML provider](https://onnxruntime.ai/docs/execution-providers/CoreML-ExecutionProvider.html)
is a possible separate integration, requiring model conversion, supported operator
and dynamic-shape coverage, profiling of actual node placement, and text/timing
parity tests. That conversion/backend is **not validated here**. No accuracy-neutral
CoreML/Metal/ANE acceleration is claimed or enabled. The native ARM64 CPU path is
the tested choice; VideoToolbox decode or Apple Accelerate linkage alone does not
mean PaddleOCR runs on the Apple GPU/Neural Engine.

## Reproduce validation

```bash
.hardsub/venv/bin/python -m unittest discover -s tests -v
.hardsub/venv/bin/python tests/validate_accuracy.py --workdir .hardsub
```

The second command invokes the **installed, patched VSE CLI and real server OCR**.
It generates lossless CFR and VFR MKVs with known literal text, adjacent punctuation
changes, blanks, one-frame subtitles, multiline text, repeated dialogue after a gap,
and a subtitle reaching EOF. Every frame's OCR result, all subtitle boundaries,
and every frame index/PTS are checked. Artifacts and results live in
`.hardsub/validation/`; see [VALIDATION.md](VALIDATION.md) for the recorded results
and the distinction between synthetic evidence and full-movie accuracy.
