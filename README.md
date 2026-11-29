# codex-usage

A passive collector for the time and token usage of local Codex chats. It reads the recorded logs of a root agent and all its descendants, including nested subagents, and produces reports by agent and model across projects.

**No advance recording is required:** Codex writes its own logs. Generate a report after a task or monitor it from a separate terminal while it runs. The collector does not start agents, call models, access the network, or modify the source logs, Codex settings, or orchestration.

## Requirements

- Python 3.10 or newer; no third-party Python packages are required.
- Locally accessible Codex session logs for the chat being measured, including logs of any subagents to include. Remote runs without local logs cannot be reconstructed.
- To install the skill from GitHub: network access, Codex's skill installer, and repository access if the repository is private. Generating reports does not require network access.

The collector uses Python's standard library and has no macOS-specific dependencies. It has been tested on macOS; Linux and Windows have not been tested. Shell examples below use POSIX syntax on macOS and Linux; PowerShell alternatives for Windows are provided below.

## Install in Codex

Send your Codex agent this repository link and ask it to install the skill:

> Install the `codex-usage` skill from https://github.com/leamix/codex-usage.

The installable skill is at `skills/codex-usage` and includes the collector, so a separate checkout or command installation is not required. The agent can use Codex's built-in `skill-installer` with repository `leamix/codex-usage` and path `skills/codex-usage`. After installation, start a new Codex turn or chat so the skill can be discovered. The installer does not overwrite an existing skill; update or remove an existing installation deliberately.

Alternatively, run the Codex skill installer yourself:

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/skills/.system/skill-installer/scripts/install-skill-from-github.py" \
  --repo leamix/codex-usage --path skills/codex-usage
```

On Windows in PowerShell, use `py -3` and the installed location of the skill installer (set `$codexHome` to your custom `CODEX_HOME` if applicable):

```powershell
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
py -3 (Join-Path $codexHome 'skills/.system/skill-installer/scripts/install-skill-from-github.py') --repo leamix/codex-usage --path skills/codex-usage
```

The GitHub installation methods require the repository and the desired revision to be available to the installer, plus network access and credentials if the repository is private.

## Ask from a chat

Once installed, ask for a report in your preferred language, for example:

> Use $codex-usage to report this chat's time and tokens, including all subagents and a breakdown by model.

Or:

> Use $codex-usage for the chat named “name”: find its ID, save the report, and give me a link.

The skill helps find the chat ID and run the collector. The script itself accepts a UUID, not a chat name. If the skill is not yet visible in the current chat, start a new turn or chat, or explicitly provide the path to its `SKILL.md`.

## Report on a specific chat

A chat ID is a UUID such as `01a21e03-9e5f-7e60-bf48-0b0b9cb2ebe5`, not a task number or branch name. In the desktop app, ask the agent to show the current chat ID or find another chat by name. In Codex CLI, `/status` shows the UUID in the `Session` line. The ID also appears in the `rollout-...-THREAD_ID.jsonl` filename and the log's `session_meta.payload.id` field.

Run the installed collector from any project:

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/skills/codex-usage/codex_usage.py" THREAD_ID \
  --output artifacts/measurements/my-chat
```

Replace `THREAD_ID` with the UUID and `my-chat` with a suitable name. The program prints the summary and exits. The output directory contains a readable `report.md` and a `report.json` for comparisons. These reports are not a new source of task state. Messages, requests, and tool results are not copied into the reports.

On Windows in PowerShell, using the `$codexHome` variable defined above:

```powershell
py -3 (Join-Path $codexHome 'skills/codex-usage/codex_usage.py') THREAD_ID --output artifacts/measurements/my-chat
```

To run from a checkout instead:

```sh
python3 /path/to/codex-usage/skills/codex-usage/codex_usage.py THREAD_ID \
  --output artifacts/measurements/my-chat
```

By default, the collector reads `~/.codex/sessions/` and `~/.codex/archived_sessions/`, or their equivalents under `CODEX_HOME` if set. To use other directories, repeat `--sessions-dir /path/to/sessions`. Data from remote runs without a local log cannot be recovered.

## Monitor a running chat

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/skills/codex-usage/codex_usage.py" THREAD_ID \
  --watch --interval 10 --output artifacts/measurements/my-chat
```

New subagents are discovered automatically and the report is refreshed every 10 seconds. Press Ctrl+C to stop. Run the one-shot command again after the agent's last response to obtain the final report. The collector itself consumes no tokens; calls made by an agent running it from a chat count toward that chat's usage.

For a clean comparison, use a separate chat for each task. Continuing the same chat includes earlier turns and new descendants. Independent forked chats are not counted as subagents.

## Restrict the time window

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/skills/codex-usage/codex_usage.py" THREAD_ID \
  --since 2026-11-27T17:50:32.002Z \
  --until 2026-11-27T17:51:03.194Z \
  --output artifacts/measurements/my-window
```

ISO 8601 timestamps must include a time zone. Tokens are selected by the recorded completion time of a response: a response crossing a window boundary is not split. Start the window before the task request and end it after the last response. If the chat is still active, future activity is outside the snapshot.

## Models, time, and tokens

Markdown reports contain three tables: agents, totals by model, and models within each agent. When a model changes, each response's tokens are attributed to the model recorded at the time of its usage event. Sources are `turn_context.model` and `thread_settings_applied.thread_settings.model`; shared subagent records use the model history of their owning `thread_id`, not that of the root agent.

Model time consists of portions of an agent's active intervals between recorded model changes. It includes tools and waiting; it does not measure each model's compute time. Time before the first known model is shown in a separate “Unknown model” row (`model: null`). Gaps are not filled by guessing. Provider-side model routing that is absent from these events cannot be detected.

| JSON field | Meaning |
| --- | --- |
| `agents[].models` | Known models with usage or active time in the selected window |
| `agents[].model_usage[]` | Tokens, response count with usage, and `active_seconds` by model for this agent |
| `totals.model_usage[]` | Aggregate tokens, agent and response counts, summed time, and non-overlapping time by model |
| `totals.model_attribution_complete` | Whether all available time and usage were attributed to known models without warnings |
| `totals.active_wall_seconds` | Time when at least one agent was active, without double-counting parallel work |
| `totals.agent_seconds` | Sum of all agent times, including overlaps |
| `totals.elapsed_seconds` | Time from first start to last end, including pauses; with both boundaries, the window length |

In `totals.model_usage`, `agent_seconds` sums agent time for that model, while `active_wall_seconds` combines their intervals. When different models run in parallel, their non-overlapping times cannot be added to obtain the chat's total time. Token and time boundaries can differ: a response is counted in full by its timestamp, while time is clipped to the selected window.

JSON format version 2 retains the previous aggregate fields and adds `model_usage`.

## Accounting details

- `token_usage_record.usage` records response usage. Duplicates with the same owner and `response_id` are counted once, including archived copies or shared logs.
- For turns without the newer format, differences between cumulative `token_count` values are used, including prior values before `--since`. A decreasing counter produces a warning.
- Cached input is already included in input; reasoning is already included in output. Neither is added to `total_tokens` again.
- Active intervals run from `task_started` to `task_complete` or `turn_aborted`. Pauses between turns are excluded; tools and waiting within a turn remain included.
- An active agent is clipped at the snapshot time and marked active. Missing logs, partial lines, and unknown usage are reported separately rather than treated as zero.
- Failed requests without recorded usage cannot be reconstructed. The internal log format changes across Codex versions. Live verification was performed with runtime `0.171.0-alpha.13.2`.
- Token counts do not determine subscription percentage or cost.

## Optional command alias

If you want a `codex-usage` command in your terminal as well as the installed skill, add a link on macOS or Linux:

```sh
mkdir -p "$HOME/.local/bin"
ln -s "${CODEX_HOME:-$HOME/.codex}/skills/codex-usage/codex_usage.py" "$HOME/.local/bin/codex-usage"
```

`~/.local/bin` must be on `PATH`. The link depends on the installed skill remaining at that location. If a command with that name already exists, inspect it before replacing it.

## Tests

From a checkout:

```sh
python3 -B -m unittest discover -s tests -v
```

On Windows, use `py -3 -B -m unittest discover -s tests -v`.

The tests cover the descendant tree, parallel work, pauses, windows, duplicates, legacy counters, missing data, model changes, shared subagent records, and source-log immutability.
