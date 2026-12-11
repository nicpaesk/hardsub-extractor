# Verify English burned-in subtitles against the pictures

This is literal transcription, not editing or translation. Read all {{ENTRY_COUNT}}
subtitle entries. Visually verify each distinct subtitle occurrence against its
corresponding screenshot. You do not need to inspect every decoded video frame.
Repeated wording at a later time is a separate occurrence and must also be checked.

| Material | Path |
|---|---|
| Video | `{{VIDEO}}` |
| OCR draft | `{{SRT}}` |
| Entry table, screenshot paths and original line arrays | `{{ENTRIES_TSV}}` |
| Screenshots | `{{FRAMES_DIR}}` |
| Numbered contact sheets | `{{SHEETS_DIR}}` |
| Write verified subtitle file here | `{{OUT_SRT}}` |

The screenshot time is {{FRAME_AT}} of the way through each entry. The crop is
y={{YZERO}}…{{YONE}}. `frames.json` beside the table records the selected frame
index and presentation timestamp. English review uses the frame displayed at that
time, including for variable-frame-rate video and one-frame subtitles.

1. Read the table, then inspect every numbered cell in every contact sheet.
   Keep a checklist of entry IDs reviewed; no spot checks or omitted entries.
2. Read the screenshot, not merely its OCR label. Open the full-size image for
   small or ambiguous characters. Preserve the exact visible English wording,
   punctuation, capitalization, speaker dashes, spacing and **line breaks**.
   One, two or more English lines are allowed. Never add a Chinese line.
3. Distinguish subtitles from scene text using the actual video. Movie subtitles
   need not have a black background or a particular font. Title Case, uppercase,
   italics or a speaker's name alone are not reasons to delete text.
4. Correct OCR only when pixels support the change. Preserve on-screen misspellings,
   unusual grammar and punctuation; record them as **as-broadcast**. Never rewrite,
   translate, expand abbreviations, improve dialogue or invent missing text.
5. If uncertain, re-grab a different position in the same interval, for example:
   `hardsub review --video "{{VIDEO}}" --srt "{{SRT}}" --lang en --at 0.2 --width 3`.
   Use a separate `--out` directory to preserve earlier evidence. Do not guess.
   Record unresolved characters/entries in the report and do not call them verified.
6. Preserve timestamps. Accurate extraction uses half-open intervals: start is
   the first visible frame's PTS, end is the first changed/blank frame's PTS.
   Do not extend short subtitles. Any timing correction requires boundary frames
   and a documented reason. Do not merge identical wording across a blank gap.
   Adjacent OCR fragments may be merged only when their screenshots confirm one
   continuously displayed, identical subtitle; preserve the union of their times.
7. Write UTF-8 without BOM, consecutive indices and exact original line breaks.
   Run `hardsub lint "{{OUT_SRT}}" --lang en`, then `split` and `proofread` with
   `--lang en`. The subsequent reading pass is diagnostic only; the picture wins.

Write a review report beside the SRT listing every reviewed entry ID, corrections
(before → after with evidence filenames), removed scene text, as-broadcast errors,
unresolved items and extra screenshots inspected. Do not claim review is complete
unless all {{ENTRY_COUNT}} occurrences have been visually checked. Exhaustive OCR
coverage proves every frame was processed, not that every subtitle was recognized.
