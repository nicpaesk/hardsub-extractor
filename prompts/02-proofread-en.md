# Read the verified English transcription without rewriting it

Prerequisite: every subtitle occurrence has already been checked against its
screenshot using the English review prompt. This step does not replace that review.

- Authoritative, multiline SRT: `{{SRT}}`
- Reading view: `{{EN_TXT}}` ({{PARA_COUNT_EN}} paragraphs)
- Write the diagnostic report to: `{{OUT_MD}}`
- Mechanical report: `{{OUT_JSON}}`

Read the complete English text for possible OCR omissions, inconsistent names,
duplicated fragments or unexplained text changes. Reference SRT entry numbers.
Treat each issue below as a clue to inspect the picture, not an instruction to edit:

```
{{MECH_FINDINGS}}
```

Never rewrite, translate, paraphrase or invent text. Never normalize punctuation,
capitalization, grammar or line breaks. Preserve exact as-broadcast wording,
including apparent mistakes. The reading view joins lines for convenience; never
copy its formatting back into the SRT. Repeated dialogue is valid.

For every finding record: entry IDs, evidence, whether a screenshot was rechecked,
and the decision (OCR correction supported by pixels / as-broadcast, retained /
unresolved, needs evidence). Include rejected suggestions and why. If a correction
is warranted, return to visual review before changing the SRT. Do not claim that
fluency proves fidelity, or silently repair the original movie's writing.
