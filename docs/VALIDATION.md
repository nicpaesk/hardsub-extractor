# Recorded validation on the M1 Mac

Tested locally on 2026-12-11, native ARM64 Python 3.12.7, PaddlePaddle 3.3.1,
PaddleOCR 3.4.1, PaddleX 3.4.3, PyAV 16.1.0. VSE 2.2.0 upstream commit:
`49983ecd4e8f27bbaec0ed34039cabab8bae87c1`.

## Real OCR through the installed VSE CLI

```bash
.hardsub/venv/bin/python tests/validate_accuracy.py --workdir .hardsub
```

This invokes `backend/main.py`, its setup-patched `run()` and
`extract_frame_by_det()`, then the exhaustive adapter. It does **not** substitute
an oracle or mocked OCR. The actual models loaded were `PP-OCRv5_server_det` and
`PP-OCRv5_server_rec`, native Paddle CPU, FP32, no hardware acceleration or fallback.

| Fixture | Decoded / OCR-processed | Events | Missing events | Exact text / line breaks | Boundary error |
|---|---:|---:|---:|---|---:|
| CFR MKV, 25 fps, 0.640 s | 16 / 16 | 7 | 0 | All matched | 0 ms |
| VFR MKV, 0.980 s | 16 / 16 | 7 | 0 | All matched | 0 ms |

Both passes independently decode all frames. Assertions compare all 16 frame
indices, PTS and per-frame OCR line arrays to the known fixture, including blank
frames. Each emitted SRT event's exact text, start and exclusive end must match.
No skipped or failed frames, missing subtitles or off-by-one-frame boundaries
were observed in either fixture. These checks passed again after the wrapper's
output verification changes.

The VFR expected/actual events are:

| Start–end (ms) | Literal subtitle |
|---|---|
| 40–180 | `Hello, world!` |
| 180–220 | `Wait!` |
| 220–350 | `Wait?` |
| 470–510 | `GO!` |
| 550–670 | `Keep THIS line.` + newline + `And this one.` |
| 750–790 | `Hello, world!` |
| 900–980 | `Last subtitle.` |

The fixtures include adjacent punctuation-only changes, one-frame captions,
blank intervals, a multiline caption, a repeated greeting after a gap and a
subtitle extending through the final frame. OCR processing took about 7.3 seconds
per fixture, excluding interpreter/model startup. This is not a movie benchmark.

Artifacts are in `.hardsub/validation/`: `results.json`, generated MKVs,
`*.expected.json`, raw test SRTs, complete frame audits and coverage reports.
Generated test files are intentionally excluded from Git; the reproducible fixture
generator and assertions are tracked in `tests/`.

## Regression and failure tests

```bash
.hardsub/venv/bin/python -m unittest discover -s tests -v
```

**110 tests passed** across the baseline, visual refinement and review suites.

- Every-frame calls including blanks; exact CFR/VFR boundaries and EOF; one-frame
  subtitles; fractional 24000/1001 timing arithmetic without cumulative drift.
- H.264 with B-frames, VFR PTS and a 2-second media origin: decoded presentation
  order and normalized timestamps match the fixture. This timing test uses an
  injected text oracle, not real OCR; real OCR is tested separately above.
- OCR exceptions, corrupt frames, missing or nonmonotonic PTS, unknown final
  duration, decode-pass disagreement and mismatched OCR arrays fail explicitly.
  Failed runs preserve existing output and never silently switch algorithms.
- Actual subprocess total timeout, no-progress watchdog with unlimited total
  duration, and nonzero process failure handling.
- Setup patch idempotence; CPU Accurate dispatch; unchanged Fast/Auto dispatch;
  unknown upstream layout rejection; server-model/platform manifests; pinned-SHA
  git fallback; relative workdir resolution; mode-specific config defaults.
- PTS-based review selection for brief VFR captions; complete screenshots and
  label alignment; multiline TSV and English prompt; English/bilingual split;
  repeated dialogue after gaps; linting of invalid indices/blocks; safe staging.
- Color parsing, multiple fills and outline support, per-box filtering, visual
  interval overlap, spacing votes and ties, one-frame changes, candidate-only
  review, missing or mismatched audit rows and failure preservation. An injected
  OCR miss verifies that even an empty draft can surface a one-frame candidate
  on the correct VFR screenshot. The cleaned reading stays out of that draft.
- Two simultaneous local refinements of different paths named `same.mkv` wrote
  distinct logs. Each log tracked only its own worker and recorded 16/16
  frames. Both drafts matched their respective raw inputs byte for byte.

The macOS movie launcher also completed a four-frame test with all three local
readers on an MKV filename containing spaces, square brackets and Unicode. It
created a blind pack with one occurrence. The picker script compiled successfully.
Unit tests simulate selection and cancellation. The integration test used a
direct file argument. A missing file, text track or failed step stopped the
launcher before subsequent workers ran.

Fast and Auto additionally passed **real OCR smoke tests** using their existing
model selection. Their extraction algorithms and postprocessing remain the
upstream implementation. Full-movie Fast/Auto timing/accuracy was not benchmarked.

## Optional macOS visual pass

Run this from the repository root with the installed Mac environment.

```bash
.hardsub/venv/bin/python tests/validate_visual.py --workdir .hardsub
```

The test regenerates four MKVs, runs real Accurate extraction, invokes the
bundled VideoSubFinder with `--fill EBEBEB` and runs `--clean-ocr`. It checks
that every visual SRT matches the raw SRT byte for byte and that all candidate
screenshots use the expected frames. Artifacts live in `.hardsub/validation/visual/`.

| Clip | Verified frames | Raw and visual entries | Proposed entries | Additional checks |
|---|---:|---:|---:|---:|
| Moving background and orange sign | 90/90 | 37 | 1 | 12 |
| CFR | 16/16 | 7 | 7 | 0 |
| VFR | 16/16 | 7 | 7 | 0 |
| VFR with a yellow second line | 16/16 | 7 | 7 | 1 |

All 138 frames had an audit row, with zero skipped or failed frames and no
fallbacks. Each of the three 16-frame fixtures matched all seven expected
entries and every start and end timestamp. The moving scene still has raw
spacing errors and sign text. The orange sign appears twice and the dialogue
“Don't miss the last train.” appears on frames 34 through 77. The raw OCR
had correct spacing on 24 of those 44 frames. The spacing proposal gives the
expected line from 1360 to 3120 ms. Applying that proposal requires checking
the image. Keeping every original result means reviewing more fragments.

The two-color fixture deliberately defeats automatic palette selection. The
older refinement in `5aaaac2` dropped the yellow line at 550–670 ms and the
palette-based check missed the loss. The new proposal still misses that line.
The raw and visual SRTs both retain it. Counting seven entries alone would
have missed the regression, so the test compares exact text and line breaks.

## Setup persistence and native installation

Fresh setup installed the ARM64 environment and both server models. Repeated setup
passed the real OCR smoke test. A forced setup re-downloaded the original upstream
`main.py`, reapplied the patches, and produced **the identical patched SHA-256**:

`e5b276c3d82115a6c736503e9fb37e6824b6fe516b1f431de55fc25141d3df6d`

The installed macOS VideoSubFinder is a native ARM64 Mach-O executable. The bundled
FFmpeg is `ffmpeg-macos-aarch64-v9.0`. No Rosetta, ONNX/CoreML or MPS/ANE OCR was used.
`pip check` found no broken dependencies. Setup records all package versions in
`.hardsub/requirements-installed.txt`.

## Visual review and reading pass

All seven VFR occurrences were visually checked against the two numbered contact
sheets. No text corrections, deletions, additions or inferred characters were
needed. Entry 5's two original lines and every punctuation/capitalization choice
were preserved. The reviewed `.en.srt` is byte-identical to the reviewed SRT,
UTF-8 without BOM. `lint --lang en`, `split --lang en` and `proofread --lang en`
completed successfully, with zero mechanical findings. The diagnostic reading
pass retained repeated dialogue and original capitalization without rewriting.

Evidence, reviewed SRT, `REVIEW.md`, `PROOFREAD.md`, `PROOFREAD.json` and the completed
`vfr.reviewed.proofread.md` are in `.hardsub/validation/review-vfr/`.

## Limits of this evidence

This establishes exhaustive processing and precise timing **on the fixtures**,
not perfect OCR on arbitrary movies. The fixture backgrounds are simple and the
letters are clear. A separate setup font sample produced `Hello,world!` instead
of `Hello, world!`; the bootstrap liveness test therefore uses the single word
`Hello`, while the integration tests still compare complete strings, punctuation
and spaces exactly. This observed OCR spacing error is why visual review is required.

Fades, small text, compression, moving backgrounds and unusual fonts remain
unmeasured here. Exact text matching can fragment fluctuating OCR, or miss a real
change when two different frames are recognized identically. Full-image OCR may
include scene text. SRT quantizes rational frame times to milliseconds; source PTS
remains in the audit. Unusable/missing final timing fails rather than being guessed.
CoreML model conversion and output parity have not been validated. No claim of
accuracy-neutral Apple GPU/Neural Engine acceleration is made.


## Deep review with three engines

The default pair is PaddleOCR and Apple Vision. The optional third reader
runs alongside both and cannot vote or trigger review by itself. Use a normal
macOS Terminal with access to Apple Vision.

```bash
export HARDSUB_WORKDIR="$PWD/.hardsub"
./scripts/hardsub.sh setup --lang en --mode accurate --deep --tesseract
.hardsub/venv/bin/python tests/validate_visual.py --workdir .hardsub
.hardsub/venv/bin/python tests/validate_deep.py --workdir .hardsub
.hardsub/venv/bin/python tests/validate_deep.py --workdir .hardsub --fixture two-colors --tesseract
```

Append `--verify-only` to recheck existing results. Each deep test requires
the matching Accurate outputs in `validation/visual` inside the workdir,
then uses `validation/deep-pair` or `validation/deep-three`. These automated
tests use known fixture answers to exercise reveal. They do not measure
an independent AI reviewer's accuracy.

### Observations

- All three local readers ran on the two-color VFR fixture. Eight events
  produced 246 readings across variants. Each of the five visual channels
  covered all 16 frames. There were 11 internal transitions. The palette
  reported one line on frames 9–10. Unrestricted RGB contrast, grayscale
  contrast, edges and adjacent pixel consistency each reported two. The
  discrepancy was preserved as C0001 alongside E0005.
- The seven screenshots and candidate were visually inspected with the
  original boundary panels. C0001 refers to the same two lines as E0005.
  The reviewed SRT matched the raw bytes. Lint, split and diagnostic reading
  passed. The fixture text was known in advance.
- In the station fixture the palette found the two dialogue transitions
  at frames 34 and 78. The additional signals also detected the scene sign
  appearing and disappearing at frames 8, 26, 46 and 64. Every signal covered
  90 frames. Extra visual detections can be scene text. The final grouping
  check used Tesseract alone for supplemental readings, preserved all 37
  raw fragments, added 18 candidates and produced zero reader disagreements
  affecting review priority. All 55 original screenshots had the expected
  frame selection with `--at 0` for the raw entries.
- The unit suite injects a missing second line, a missing one-frame subtitle,
  a late boundary and an omitted punctuation transition. A red and green
  equal-luminance fixture tests a case where grayscale and the learned
  palette both fail. The color and temporal channels recover the 40–120 ms
  interval as a single check.
- Tests verify concurrent execution, isolation of Tesseract-only differences,
  coverage of all five channels, exact preservation of raw SRT bytes, neutral
  contact-sheet labels, rejection of incomplete or stale first readings,
  separate optional suggestions and preservation of the bilingual workflow.

These results apply to the generated images and settings. They cannot establish
that every subtitle in a full-length movie will be detected or read correctly.

## Automatic review

The installed Codex CLI (0.177.1) was signed in with ChatGPT on the M1 Mac.
The following exhaustive trials predate the change to selective review.
They made real model requests using generated material only.
The CLI received fresh batches of original screenshots and boundary panels
before OCR disclosure, then received the corresponding comparison evidence.

| Trial | Images to review | Reviewed cues | Result |
|---|---:|---:|---|
| `movie --tesseract --codex` on a four-frame MKV | 1 occurrence | 1 | Exact “Hello, world!” at 40–120 ms |
| `ai-review --codex` on the two-color VFR pack | 7 occurrences and 1 candidate | 7 | All lines, punctuation and 14 boundaries matched the fixture |

The two-color pack required three blind batches, three comparison batches and
a diagnostic reading, plus the generated vision check. The overlapping C item
did not produce duplicate text. No timing shifts, omitted lines or lint problems
were observed. Reopening the completed pack recognized the saved result.
These tests do not establish full-length movie accuracy.

The unit suite also launches simulated `codex`, `claude`, `agy` and `opencode`
executables to check argument passing, image staging and response parsing.
Claude Code, Antigravity CLI and OpenCode were absent on this Mac, so their
authenticated image review remains unverified. Run the
[synthetic image check](AUTOMATIC-REVIEW.md#test-a-model-first) for your
installed client and model before committing to a long job.

Regression tests include timeouts, missing clients, bad image codes,
incomplete batches, quota failures, interruption during reveal, stale images,
manual edits, conflicting time intervals and reinspection after proofreading.
Checkpoint tests simulate interruption without consuming account quota.

The installed Codex CLI also passed a live synthetic image check with
`--model gpt-6.3-astra --reasoning high`. The command requested those settings.
The response confirms the image was read and does not report the reasoning
budget used. Tests with simulated clients cover both OpenCode variant formats,
per-client effort flags, invalid options and restoring settings on resume.

### Selective review

An offline replay used the same two-color VFR fixture, the real three-reader
report and saved Codex answers from the exhaustive trial. The default selected
five of seven occurrences and the additional candidate. Two high-confidence
occurrences kept their OCR text. Both image passes covered the same six IDs.
The final SRT matched the exhaustive result byte for byte, including all seven
cues and 14 boundaries. The replay made no new model requests.

With simulated, fully agreeing primary readers and a dissenting Tesseract,
the seven-cue fixture required zero subtitle images and one complete text
check. Tests also cover a shared recognition error flagged by proofreading,
low confidence on a later frame, missing audit data, selection on resume
and compatibility with earlier exhaustive checkpoints. Savings and missed
errors will vary with the movie.
