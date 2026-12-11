# Second pass · Resolve differences from visible pixels

The source movie is `{{VIDEO}}`. Save the verified result at `{{OUT_SRT}}`.
Keep the first reading in `blind.json` unchanged. The pack root is one directory up.

1. Check every E entry ({{ENTRY_COUNT}}) and C candidate ({{CHECK_COUNT}}) in
   `comparison.json` against their first readings. Use `entries.tsv` and
   `original.srt` for the raw line arrays and original timings. Use `visual.json`
   when present for PaddleOCR, Apple Vision, processed variants, channel histories,
   possible exclusions, color and spacing proposals. Proposal indexes are zero-based.
2. Reopen each discrepancy or uncertainty at full resolution and enlarge individual
   letters, punctuation and spaces. Compare the earlier and later original frames
   in `../evidence/` when available. Inspect additional source frames when needed.
   Resolve by the picture, even when engines agree. If a character is still
   ambiguous, consult `third-opinion.json` if present. Tesseract cannot decide
   a reading or trigger a correction. No engine vote, filter, median or proposal
   authorizes a change.
3. Check every possible omission and boundary against the movie. A C check can
   overlap an E entry or refer to scene text. Avoid duplicates. Keep all genuine
   one-frame cues and lines of different colors. Remove signs, logos and other
   scene text only with visual evidence. Preserve on-screen typos as broadcast.
   Never rewrite, translate or invent text. Preserve exact wording, case, punctuation,
   spacing, speaker marks and visible line breaks.
4. Keep source PTS. The first visible frame starts a cue. The first blank or
   changed frame ends it exclusively. Compare the previous, first, last and
   following frames. VideoSubFinder intervals are hints. Merge fragments only
   when images prove uninterrupted identical dialogue. Never bridge a blank gap.
   Document evidence for any change of text or timing.
5. Write UTF-8 without BOM, consecutive indices and positive, non-overlapping
   millisecond intervals. Run `lint`, `split` and `proofread` with `--lang en`
   on the reviewed SRT. Follow `PROOFREAD.md` diagnostically. Record every ID,
   C disposition, before/after changes, evidence filenames, as-broadcast errors,
   unresolved items and extra screenshots in a report beside the SRT. Never
   label uncertain items as verified.
