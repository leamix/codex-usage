# codex-usage

Measure the time and token usage of a local Codex chat, including its subagents, with a breakdown by model. Codex already saves the logs: no setup is needed before the task. The collector makes no model or network calls and does not modify the logs.

## Requirements

- Python 3.10+; no third-party packages.
- Local Codex session logs for the chat and its subagents. Remote runs without local logs cannot be measured.
- Network access and repository permissions when installing from GitHub; reports work offline.

Tested on macOS. The collector uses the Python standard library and has no macOS-specific dependencies, but Linux and Windows have not been tested.

## Install

Send a Codex agent this repository link with the request:

> Install the `codex-usage` skill from https://github.com/leamix/codex-usage.

The self-contained skill is in `skills/codex-usage`. After installation, start a new turn or chat to make it discoverable. The installer does not overwrite an existing skill.

To install manually on macOS or Linux:

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/skills/.system/skill-installer/scripts/install-skill-from-github.py" \
  --repo leamix/codex-usage --path skills/codex-usage
```

On Windows, in PowerShell:

```powershell
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
py -3 (Join-Path $codexHome 'skills/.system/skill-installer/scripts/install-skill-from-github.py') --repo leamix/codex-usage --path skills/codex-usage
```

## Use

Ask Codex in your preferred language:

> Use $codex-usage to report this chat's time and tokens, including all subagents and a breakdown by model.

You can also ask for another chat by name. The agent finds its UUID, responds in the language of your request, and creates `report.md` and `report.json`; the reports contain usage data, not message or tool contents. The generated Markdown and CLI output are in English.

### Example agent response

The agent's summary can look like this; exact wording and links depend on the chat and output location:

> **Chat usage** — 1 agent; step count unavailable; 29 responses with usage recorded.
>
> | Model | Agents | Agent time | Input | Cached input | Output | Reasoning | Total |
> | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
> | gpt-6.1-terra | 1 | 5.3 min | 1.92M | 1.85M | 13.62K | 1.63K | 1.93M |
>
> | Overall | Value |
> | --- | ---: |
> | Active time, without double-counting parallel work | 5.3 min |
> | Total agent time, including overlaps | 5.3 min |
> | Elapsed time, including pauses | 7.4 min |
> | Input tokens | 1.92M |
> | Cached input tokens, included in input | 1.85M |
> | Output tokens | 13.62K |
> | Reasoning tokens, included in output | 1.63K |
> | Total tokens | 1.93M |
>
> This chat is still active, so the report is a snapshot. The unknown-model interval occurred before the first model was recorded. See `report.md` and `report.json` for exact values.

### Command line

To run the installed collector directly, replace `THREAD_ID` with the chat UUID. Codex CLI's `/status` shows it as `Session`.

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/skills/codex-usage/codex_usage.py" THREAD_ID --output ./my-report
```

On Windows PowerShell, using `$codexHome` from the installation example:

```powershell
py -3 (Join-Path $codexHome 'skills/codex-usage/codex_usage.py') THREAD_ID --output ./my-report
```

Add `--watch --interval 10` to refresh every 10 seconds (stop with Ctrl+C), or `--since` and `--until` with ISO 8601 timestamps and time zones to limit the window. Run `--help` for all options. By default, logs are read from `sessions` and `archived_sessions` under `CODEX_HOME` or `~/.codex`; use `--sessions-dir` to specify another directory.

## How to read the report

- **Active time** combines overlapping agent intervals; **agent time** sums them, including overlaps. Both include tools and waiting, but exclude pauses between turns.
- Model time is attributed from recorded model changes, not measured compute time. Time before a known model appears under **Unknown model**. Agent counts by model can overlap.
- Cached input is included in input; reasoning is included in output. Do not add either again to the total. Tokens do not determine subscription cost.
- A response is counted by its recorded timestamp, even at a time-window boundary. Active chats are snapshots; rerun after completion for the final report.
- Missing logs, incomplete records, and unknown usage are flagged rather than treated as zero. Unrecorded failed requests cannot be reconstructed; log formats may change between Codex versions.

## Tests

From a checkout, run `python3 -B -m unittest discover -s tests -v` (on Windows: `py -3 -B -m unittest discover -s tests -v`).
