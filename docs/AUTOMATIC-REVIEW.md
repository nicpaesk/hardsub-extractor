# Automatic English subtitle review

Run the OCR pipeline and visual review from one Terminal command on macOS. Choose **one** signed-in CLI. The three OCR readers and the AI reviewer have separate roles. PaddleOCR reads every decoded frame. Deep refinement compares additional readings. The selected agent reads screenshots for subtitle occurrences and extra candidates.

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

## Test a model first

The following example makes a small, real request using only a synthetic verification image. Replace the reviewer flag with the one from the table if needed. No movie is required.

```bash
./scripts/hardsub.sh ai-review --codex --check
```

By default the CLI chooses the model. Use `--model` to specify a vision-capable model accepted by that client. OpenCode takes a `provider/model` identifier. Use the same option on the check and movie commands. A passing check demonstrates that this client and model read the test image in unattended mode. It cannot guarantee accuracy or sufficient remaining account quota.

## What happens during a run

1. The launcher probes the selected file. It stops on unreadable video or a text subtitle track. With a reviewer selected it checks image input and authentication before long-running OCR.
2. The normal [Accurate and deep workflow](DEEP-REVIEW.md) prepares an English blind pack. The original and visual SRTs stay unchanged.
3. Each batch starts a fresh CLI process. The first pass receives only occurrence IDs, timings, images and literal transcription instructions. No OCR predictions are in the first prompt. Each temporary PNG has a random number above the original pixels. The response must return every number and every ID. These checks detect missing attachments and incomplete replies. They cannot prove careful reading of every character.
4. Only after every first reading passes validation does the wrapper populate `transcription.json` and run the reveal step. The second pass revisits all images with the primary readings, original text and proposals. Tesseract is available only in a further pass for uncertain items. It never votes or causes a recheck by itself.
5. Python assembles the reviewed subtitle file using the original half-open time intervals. It keeps one-frame cues and blank gaps. Matching, adjoining or overlapping readings coalesce. A missed candidate can restore a cue at its recorded interval. Conflicting overlaps or uncertain readings stop publication. The agent cannot create arbitrary timestamps.
6. The wrapper runs English lint, split and proofread in a staging folder. The reviewer reads the numbered dialogue in batches of up to 60 entries with neighboring context. Findings trigger a fresh visual check. A conflicting reading blocks publication. Proofreading cannot rewrite the dialogue.
7. Look in `review/<movie>.deep/` for `<movie>.reviewed.srt`, `REVIEW.md`, `<movie>.reviewed.proofread.md` and the diagnostic files. The reviewed SRT is published last. Check the reports for source decisions and retained irregularities.

The default batch size is three IDs, each with a main screenshot and a context image when available. `--batch-size 1` is useful for large frames or limited model context. `--agent-timeout 900` controls seconds per CLI invocation. Extraction retains its separate stall watchdog. The AI step has no overall time limit.

## Resume after interruption

After signing back in or waiting for the quota to reset, select the same movie again using the appropriate reviewer flag.

```bash
./scripts/hardsub.sh movie --codex --resume
```

The launcher also prints a shell-quoted `ai-review --pack` command with the actual directory, model and options. Copy that line to resume a specific pack, including after a custom crop. The standalone command can start on an untouched English blind pack produced by `review`.

The wrapper records validated batches atomically in `.ai-review/state.json` inside the pack. A failed batch is uncommitted. A restart can use a smaller batch size. A change of reviewer must be explicit and only applies to remaining work. There is no automatic provider switching or background retry loop. Resume covers AI review after pack creation. It cannot restore an interrupted initial extraction or deep OCR pass.

- **Missing CLI or permission error** — Run the client's own sign-in flow, check image support and rerun `ai-review --check` with that provider. Antigravity needs permission to read the staged task and PNG files. Avoid disabling approval checks globally.
- **Unresolved reading** — Inspect `.ai-review/needs-review.md`. Resuming revisits unresolved IDs and repeats diagnostics if needed. When evidence remains ambiguous, use the manual comparison instructions and document the uncertainty. Do not treat staging files as final output.
- **Changed source, evidence or manual edits** — Preserve the original pack. Use a fresh review directory for a new run. The automation refuses to replace an existing manual transcription or a different reviewed SRT.
- **Review complete** — Repeating the same resume command checks the published files without another model call.

[Validation and limitations](VALIDATION.md#automatic-review) distinguish live tests from simulated CLI responses.
