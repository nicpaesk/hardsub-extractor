# Automatic English subtitle review

Run the OCR pipeline and visual review from one Terminal command on macOS. Choose **one** signed-in CLI. PaddleOCR reads every decoded frame. Deep refinement compares additional readings. **Selective review is the default.** The AI reads flagged screenshots and proofreads all dialogue.

## Choose a reviewer

From the repository root, run one of these commands. A file picker opens. Select a movie with burned-in English dialogue.

| Reviewer | Command with all three installed OCR readers | Required executable |
|---|---|---|
| [Codex](https://developers.openai.com/codex/cli/reference/) | `./scripts/hardsub.sh movie --tesseract --codex` | `codex` |
| [Claude Code](https://code.claude.com/docs/en/cli-reference) | `./scripts/hardsub.sh movie --tesseract --claude` | `claude` |
| [Antigravity CLI](https://antigravity.google/docs/cli/headless/) | `./scripts/hardsub.sh movie --tesseract --antigravity` | `agy` |
| [OpenCode](https://opencode.ai/docs/cli/commands) | `./scripts/hardsub.sh movie --tesseract --opencode` | `opencode` |

Omit `--tesseract` to use the default PaddleOCR and Apple Vision pair. An existing three-reader installation needs no additional OCR setup. For a fresh install, follow [deep setup](DEEP-REVIEW.md#install). Install the chosen CLI separately, put it on PATH and sign in using that CLI. A desktop app login alone may be insufficient. The wrapper never installs a reviewer, reads credentials itself or falls back to another provider.

**Privacy and usage.** The OCR runs locally. Selecting an AI reviewer authorizes its configured client and model to process the selected screenshots, boundary panels, OCR readings after reveal and subtitle text. A hosted model can receive and retain those data, consume quota or incur charges. A full-picture crop can include the entire scene. The wrapper stages the batch images in a temporary directory. It does not attach the MKV, give the agent the pack directory or bypass CLI permissions. Existing client configuration, tools, hooks and provider policies still apply. Use `movie` without any AI option to stop at the local pack.

## Which images go to the AI?

The same default applies to `movie` with a reviewer and to `ai-review --pack`. The launcher logs the number of selected IDs. Open `REVIEW.md` after completion to see why each occurrence was selected and which ones kept their OCR text without an AI image reading.

| What the local checks find | Image review |
|---|---|
| High-confidence, exact PaddleOCR and Apple Vision agreement with no alerts | Keep the original text locally |
| A missing primary reading or a mismatch on the original or a processed variant, including line crops | Inspect |
| A PaddleOCR text box scores below 0.90 on any frame of the occurrence, or its score is invalid | Inspect |
| Suspicious spacing, punctuation, replacement characters or unbalanced quotes | Inspect |
| Timing alerts, conflicting color or spacing proposals, possible missing lines and extra C candidates | Inspect the candidate and any overlapping cue |
| Only Tesseract disagrees | Keep the same decision as without Tesseract |
| Full text proofreading flags a previously accepted cue | Reopen the original images |

The 0.90 cutoff is a conservative screening choice. It does not measure the probability that the subtitle is correct. Two engines can make the same mistake. A difficult movie can still trigger checks on most or all cues. Keep the original `.frames.jsonl` beside the raw SRT. A missing or inconsistent frame audit, or a pack without deep verification, triggers a logged review of all images.

For an independent image reading of every occurrence and candidate, choose exhaustive review when starting the job.

```bash
./scripts/hardsub.sh movie --tesseract --codex --review-mode exhaustive
```

Changing the image review mode leaves per-frame OCR, candidate generation, timestamps and the full text check unchanged. The manual workflow still requires checking every image.

## Choose a model and reasoning level

Use the same options on `movie`, `ai-review --check` and `ai-review --pack`. The selection applies to the image check, blind readings, comparisons, rechecks and text proofreading. The table shows examples. Choose a vision-capable model and an effort level available through your own client and account.

| Client | Example command | How the wrapper passes effort |
|---|---|---|
| [Codex](https://developers.openai.com/codex/config-reference/) | `./scripts/hardsub.sh movie --tesseract --codex --model gpt-6.3-astra --reasoning high` | Per-run `model_reasoning_effort` configuration |
| [Claude Code](https://code.claude.com/docs/en/cli-reference) | `./scripts/hardsub.sh movie --tesseract --claude --model opus --reasoning high` | `--effort high` |
| [Antigravity CLI](https://antigravity.google/docs/cli/headless/) | `./scripts/hardsub.sh movie --tesseract --antigravity --model gemini-4-neon-high --reasoning high` | `--effort high` with the model slug from `agy models` |
| [OpenCode](https://opencode.ai/docs/models/) | `./scripts/hardsub.sh movie --tesseract --opencode --model openai/gpt-6.1-sol --reasoning high` | `provider/model#high` or the separate `--variant high` when advertised by `opencode run --help` |

Omit both options on a new run for the client's defaults. `--effort` and `--reasoning-effort` are aliases for `--reasoning`. The wrapper accepts `low`, `medium`, `high`, `xhigh` and `max` for Codex, Claude Code and Antigravity. Some models support fewer levels. Codex also accepts model-specific levels such as `ultra` when available. OpenCode requires `--model provider/model` with an effort and accepts custom variant names. You can also supply `--model 'provider/model#variant'` directly.

The wrapper logs the requested settings and records them for each completed batch. Model support and the actual amount of reasoning are controlled by the underlying client and service. Higher effort may use more quota or take longer. The wrapper never retries a failed request at a lower effort or with a different model.

## Test a model first

The following example makes a small, real request using only a synthetic verification image. Replace the reviewer flag with the one from the table if needed. No movie is required.

```bash
./scripts/hardsub.sh ai-review --codex --model gpt-6.3-astra --reasoning high --check
```

Use the same model and reasoning options on the check and movie commands. A passing check demonstrates that this client read the test image in unattended mode. It cannot guarantee transcription accuracy, the reasoning budget used or sufficient remaining account quota.

## What happens during a run

1. The launcher probes the selected file. It stops on unreadable video or a text subtitle track. With a reviewer selected it checks image input and authentication before long-running OCR.
2. The normal [Accurate and deep workflow](DEEP-REVIEW.md) prepares an English blind pack. The original and visual SRTs stay unchanged.
3. Each batch starts a fresh CLI process. The first pass receives only occurrence IDs, timings, images and literal transcription instructions. No OCR predictions are in the first prompt. Each temporary PNG has a random number above the original pixels. The response must return every number and every ID. These checks detect missing attachments and incomplete replies. They cannot prove careful reading of every character.
4. Once all selected first readings pass validation, the wrapper populates `transcription.json` and runs the reveal step. The separate `ocr_only` list identifies IDs without an initial AI transcription. These rows have a null first reading in `comparison.json`. The second pass revisits the selected images with the primary readings, original text and proposals. Tesseract is available only in a further pass for uncertain items. It never votes or causes a recheck by itself.
5. Python assembles the reviewed subtitle file using the original half-open time intervals. It keeps one-frame cues and blank gaps. Matching, adjoining or overlapping readings coalesce. A missed candidate can restore a cue at its recorded interval. Conflicting overlaps or uncertain readings stop publication. The agent cannot create arbitrary timestamps.
6. The wrapper runs English lint, split and proofread in a staging folder. The reviewer reads the complete numbered dialogue in batches of up to 60 entries with neighboring context. Findings trigger a fresh visual check. A previously skipped image gets a blind reading first. A conflicting reading blocks publication. Proofreading cannot rewrite the dialogue.
7. Look in `review/<movie>.deep/` for `<movie>.reviewed.srt`, `REVIEW.md`, `<movie>.reviewed.proofread.md` and the diagnostic files. The reviewed SRT is published last. Check the reports for source decisions and retained irregularities.

The default batch size is three IDs, each with a main screenshot and a context image when available. `--batch-size 1` is useful for large frames or limited model context. `--agent-timeout 900` controls seconds per CLI invocation. Extraction retains its separate stall watchdog. The AI step has no overall time limit.

## Resume after interruption

After signing back in or waiting for the quota to reset, select the same movie again using the appropriate reviewer flag.

```bash
./scripts/hardsub.sh movie --codex --resume
```

The launcher also prints a shell-quoted `ai-review --pack` command with the actual directory, model and reasoning options. Copy that line to resume a specific pack, including after a custom crop. The standalone command can start on an untouched English blind pack produced by `review`.

When resuming with the same client, omitting both settings reuses the saved request. Pass only `--reasoning` to change the effort on the saved model, or `--reasoning default` to use the client's default effort. Passing a new `--model` starts with its default effort unless you also set `--reasoning`. Switching clients starts with the new client's settings. Changes apply to remaining batches. For checkpoints created before model and reasoning settings were saved, repeat your options when resuming.

The wrapper records the mode, selected IDs, reasons and validated batches atomically in `.ai-review/state.json` inside the pack. A failed batch is uncommitted. A restart can use a smaller batch size. Resume keeps the saved mode, including exhaustive review for runs started before selective review was available. Use a fresh pack to change modes. A change of reviewer must be explicit and only applies to remaining work. There is no automatic provider switching or background retry loop. Resume covers AI review after pack creation. It cannot restore an interrupted initial extraction or deep OCR pass.

- **Missing CLI or permission error** — Run the client's own sign-in flow, check image support and rerun `ai-review --check` with that provider. Antigravity needs permission to read the staged task and PNG files. Avoid disabling approval checks globally.
- **Unresolved reading** — Inspect `.ai-review/needs-review.md`. Resuming revisits unresolved IDs and repeats diagnostics if needed. When evidence remains ambiguous, use the manual comparison instructions and document the uncertainty. Do not treat staging files as final output.
- **Changed source, evidence or manual edits** — Preserve the original pack. Use a fresh review directory for a new run. The automation refuses to replace an existing manual transcription or a different reviewed SRT.
- **Review complete** — Repeating the same resume command checks the published files without another model call.

[Validation and limitations](VALIDATION.md#automatic-review) distinguish live tests from simulated CLI responses.
