# Roadmap

The goal is faithful English transcription and frame-level timing with as little manual work as possible. Extra computation is welcome. Keep the original OCR audit intact, preserve one-frame events and require visual evidence before changing any text.

## Available today

- [x] CPU Accurate mode with PP-OCRv5 server models, sequential decoding and an independently checked PTS timeline.
- [x] English review packs, verbatim transcription prompts and structural checks.
- [x] Optional color-filtered VideoSubFinder search, spacing votes and cleaned-image OCR on macOS.

## Implemented in deep review

All six features below are available through [setup and refinement with `--deep`](docs/DEEP-REVIEW.md). The [synthetic validation](docs/VALIDATION.md#deep-review-with-three-engines) is the first acceptance test. Evaluation on full-length movies remains open.

| Priority | Feature | Acceptance check |
|---|---|---|
| 1 | Independent visual verification across the movie | Compare displayed subtitle lines and pixel changes with the SRT at every frame, including empty intervals. Flag missing second lines, early or late boundaries, one-frame omissions and changes inside one cue. |
| 2 | Concurrent independent OCR | Run local PaddleOCR, Apple Vision and Tesseract together. Keep each engine's literal English reading and any failures. PaddleOCR and Vision are the default pair. Tesseract is optional and its suggestions never change review priority. |
| 3 | Multiple image preparations | Compare the original with inverted grayscale, fill masks at different thresholds, outline-preserving cleanup, 2× and 3× enlargements and individual line crops. Test punctuation and difficult backgrounds. |
| 4 | Temporal combination | Combine frames from the same stable display with a median and a pixel consistency check. Prevent blending across gaps, adjacent text changes and one-frame cues. |
| 5 | Automatic style discovery | Learn likely fill and outline colors, vertical positions, letter height, alignment and line spacing. Keep alternate colors and positions eligible. Allow manual overrides. |
| 6 | Boundary evidence sheets | Show the previous frame, first visible frame, clearest frame, temporal composite, last visible frame and following frame for each occurrence. Handle the first and last movie frame explicitly. |

## Accuracy safeguards delivered

- [x] Make Tesseract opt-in at installation and runtime. Isolate its readings after reveal.
- [x] Preserve the original SRT byte for byte, including short cues, spacing variants and lines rejected by color. Keep all edits as review proposals.
- [x] Compare five visual channels on every frame. Verify a missing yellow line when the selected palette contains only white.
- [x] Require blind transcriptions for every selected image before revealing OCR. Reject stale evidence and retain the independent reading for comparison.

## Automatic review

- [x] Launch one signed-in CLI for both visual passes and a diagnostic reading.
- [x] Default to selective image review, record the reason for each selection and retain exhaustive review as an option. Reopen screenshots flagged during full text proofreading.
- [x] Check vision support before OCR, validate image codes, checkpoint completed batches and resume after interruption.
- [ ] Run authenticated end-to-end trials with Claude Code, Antigravity CLI and OpenCode. Codex has passed short synthetic trials.

## Remaining work

- [x] Reproduce the CFR, VFR and moving-sign clips. Test injected omissions, timing shifts and a case where two recognizers agree on the wrong punctuation.
- [ ] Expand coverage to fades, letterboxing, karaoke, more speaker colors, animated backgrounds and rare text positions.
- [ ] Reduce duplicate alerts from moving scene text while protecting brief subtitles.
- [ ] Add resumable long-running refinement with validated checkpoints.
- [ ] Measure missed and extra cues, exact multiline matches, first and last frame errors, and the number of cases requiring human attention on diverse movie excerpts.
- [ ] Evaluate other local OCR engines that can run unattended. Remote OCR and licensed desktop software require a separate integration decision. Keep source images local by default.
- [ ] Investigate native acceleration only with verified device use and measured text and timing parity.

See [validation](docs/VALIDATION.md) for the tested baseline and [the Mac guide](docs/APPLE-SILICON.md) for commands that are currently available.
