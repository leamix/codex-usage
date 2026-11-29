---
name: codex-usage
description: Measure token usage and agent runtime for specific local Codex chats from saved logs, including subagents and per-model breakdowns. Use for chat usage reports and comparisons.
---

# Codex chat usage

Run the collector bundled in this skill directory using Python 3.10 or newer:

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/skills/codex-usage/codex_usage.py" THREAD_ID --format chat
```

Use the actual location of this SKILL.md if installed somewhere else. The collector reads local Codex logs, does not rerun tasks or call models, and has no third-party dependencies.

On Windows PowerShell, use `py -3` and `Join-Path` to locate the script under `$env:CODEX_HOME`, or `$HOME/.codex` when `CODEX_HOME` is unset.

Identify the UUID of the requested chat. For the current chat, use available context or `CODEX_THREAD_ID` in the tool environment. For a chat named by the user, use application tools such as `list_threads` if available; clarify if multiple chats match. Do not confuse the UUID with a task number or search unrelated conversation contents for it.

Do not save reports by default. Only if the user explicitly asks to save them, pass `--output` with their requested destination (or a suitable workspace location if none was given). For a selected time window, add `--since` and `--until` with time zones. Use `--watch` only when continuous monitoring is requested. An ordinary report needs no background process, hooks, new agents, repeated task execution, or orchestration changes.

## Required response contract

For an ordinary single-chat report, use `--format chat` and reproduce its complete output without an introduction or additional service details. Translate the labels if the user requests another language while preserving the tables and values. Follow a more specific user request when provided.

The fixed report contains overall agent count, elapsed time with pauses, non-overlapping active time, summed agent time and total input, cached input, output, reasoning and total tokens; tables show each agent and each model with time and usage. Show a separate per-agent model table only when an agent used multiple models. Show zero cache writes and routine completion or quality flags only if requested; do not hide missing data, actual warnings, running agents, unassigned model time or a selected time window. Cached input is included in input, and reasoning in output. Agent time includes tools and waiting. Do not infer step counts from response counts, subscription percentages or cost.

Round token counts to two decimal places in thousands or millions (for example `59,44 млн`), and display times in minutes or hours and minutes. Missing values remain unavailable, not zero. If exact counters or further breakdowns are requested, get them from `--format json` without creating a file. Use the same boundaries and conditions when comparing runs. Only when saving is explicitly requested, add links to the saved Markdown and JSON files.

Run the bundled script with `--help` if parameters are unclear. If the requested local log is unavailable, say so; do not substitute another chat.
