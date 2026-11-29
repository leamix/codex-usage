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

You can also ask for another chat by name. The agent finds its UUID and returns a compact, consistent report in the chat, without an introductory sentence or files by default. It includes overall time and token totals, a table for each agent and a table by model. Each table includes total, input, cached input, output and reasoning tokens; a separate agent/model breakdown appears when an agent used multiple models. Actual warnings, incomplete data, running agents and unassigned model time remain visible.

Token counts are rounded to thousands or millions (for example `59.44 million`); durations are shown in minutes or hours and minutes. The output explains that cache is part of input and reasoning is part of output. Use `--format json` for exact counters and full details without saving a file. The fixed tables use Russian; for other languages the agent translates the labels. Saved Markdown and JSON files are created only when explicitly requested.

### Example chat report

Example from a completed run, translated into English by the agent:

| Metric | Value |
| --- | --- |
| Agents | 5 |
| Elapsed time including pauses | 1 h 22 min |
| Active time without overlaps | 50.60 min |
| Total agent time | 1 h 15 min |
| Total tokens | 59.44 million |
| Input / cached input | 59.33 million / 58.69 million |
| Output / reasoning | 118.53 thousand / 48.53 thousand |

**Agents**

| Agent | Model | Time | Tokens | Input / cache | Output / reasoning |
| --- | --- | --- | --- | --- | --- |
| root | gpt-6.1-terra | 50.60 min | 44.11 million | 44.05 million / 43.77 million | 60.27 thousand / 19.01 thousand |
| /root/builder | gpt-6-luna | 13.66 min | 7.29 million | 7.25 million / 7.08 million | 40.78 thousand / 28.16 thousand |
| /root/reviewer_1 | gpt-6.1-terra | 1.18 min | 666.67 thousand | 663.92 thousand / 608.90 thousand | 2.75 thousand / 221 |
| /root/reviewer_2 | gpt-6.1-terra | 0.88 min | 600.90 thousand | 598.96 thousand / 561.92 thousand | 1.94 thousand / 45 |
| /root/qa | gpt-6.1-terra | 8.87 min | 6.78 million | 6.76 million / 6.67 million | 12.78 thousand / 1.09 thousand |

**Models**

| Model | Agents | Total agent time | Tokens | Input / cache | Output / reasoning |
| --- | --- | --- | --- | --- | --- |
| gpt-6-luna | 1 | 13.63 min | 7.29 million | 7.25 million / 7.08 million | 40.78 thousand / 28.16 thousand |
| gpt-6.1-terra | 4 | 1 h 01 min | 52.15 million | 52.07 million / 51.61 million | 77.74 thousand / 20.37 thousand |

Cached input is included in input; reasoning is included in output. Time includes tools and waiting.

Limitations: 0.17 min of total agent time could not be attributed to a model.

### Command line

To run the installed collector directly, replace `THREAD_ID` with the chat UUID. Codex CLI's `/status` shows it as `Session`.

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/skills/codex-usage/codex_usage.py" THREAD_ID --format chat
```

On Windows PowerShell, using `$codexHome` from the installation example:

```powershell
py -3 (Join-Path $codexHome 'skills/codex-usage/codex_usage.py') THREAD_ID --format chat
```

The default console format is English Markdown; `--format json` prints the full structured data, and `--format chat` prints the fixed compact Russian tables. Add `--output ./my-report` only when files are wanted; it creates `report.md` and `report.json`. Add `--watch --interval 10` to refresh every 10 seconds (stop with Ctrl+C), or `--since` and `--until` with ISO 8601 timestamps and time zones to limit the window. Run `--help` for all options. By default, logs are read from `sessions` and `archived_sessions` under `CODEX_HOME` or `~/.codex`; use `--sessions-dir` to specify another directory.

## How to read the report

- **Active time** combines overlapping agent intervals; **agent time** sums them, including overlaps. Both include tools and waiting, but exclude pauses between turns.
- Model time is attributed from recorded model changes, not measured compute time. Time before a known model appears under **Unknown model**. Agent counts by model can overlap.
- Cached input is included in input; reasoning is included in output. Do not add either again to the total. Tokens do not determine subscription cost.
- A response is counted by its recorded timestamp, even at a time-window boundary. Active chats are snapshots; rerun after completion for the final report.
- Missing logs, incomplete records, and unknown usage are flagged rather than treated as zero. Unrecorded failed requests cannot be reconstructed; log formats may change between Codex versions.

## Tests

From a checkout, run `python3 -B -m unittest discover -s tests -v` (on Windows: `py -3 -B -m unittest discover -s tests -v`).
