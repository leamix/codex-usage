---
name: codex-usage
description: Measure token usage and agent runtime for specific local Codex chats from saved logs, including subagents and per-model breakdowns. Use for chat usage reports and comparisons.
---

# Codex chat usage

Run the collector bundled in this skill directory using Python 3.10 or newer:

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/skills/codex-usage/codex_usage.py" THREAD_ID --output OUTPUT_DIR
```

Use the actual location of this SKILL.md if installed somewhere else. The collector reads local Codex logs, does not rerun tasks or call models, and has no third-party dependencies.

On Windows PowerShell, use `py -3` and `Join-Path` to locate the script under `$env:CODEX_HOME`, or `$HOME/.codex` when `CODEX_HOME` is unset.

Identify the UUID of the requested chat. For the current chat, use available context or `CODEX_THREAD_ID` in the tool environment. For a chat named by the user, use application tools such as `list_threads` if available; clarify if multiple chats match. Do not confuse the UUID with a task number or search unrelated conversation contents for it.

Save the report at the user's requested location or, by default, in an available workspace at `artifacts/measurements/codex-THREAD_ID/`. Do not put user reports in the tool's own repository. For a selected time window, add `--since` and `--until` with time zones. Use `--watch` only when continuous monitoring is requested. An ordinary report needs no background process, hooks, new agents, repeated task execution, or orchestration changes.

Respond in the language of the user's request unless they explicitly ask for another language. Present a concise summary with a table by model and links to `report.md` and, when useful, `report.json`. Show agent count, step count when reliably available, models, time, and token usage. For each model show its agent count, total agent time, and tokens from `totals.model_usage`. Show overall values, including input, cached input, output, reasoning, and total tokens, separately. Model agent counts cannot be summed to obtain the total: an agent may use multiple models. The collector's CLI and generated Markdown are in English; translate the chat summary, and do not claim the files are localized.

Convert seconds to minutes, usually to one decimal place. Distinguish `active_wall_seconds` (active time without double-counting parallel work) from `agent_seconds` (sum of agent time). Round large token counts to thousands or millions for the summary; exact values remain in the report. When comparing runs, use the same boundaries and conditions.

Only state a step count if it is reliably available from logs or chat history, and explain what was counted. Otherwise say it is unavailable. `responses_with_usage` counts responses with usage data and is not necessarily a step count.

Model time is the part of an agent's active intervals attributed to that model, including tools and waiting; it is not pure model compute time. A `model: null` row, warnings, and active agents indicate limitations of the snapshot. Missing data is not zero. Cached input and reasoning are already part of input and output respectively; do not add them again. Do not convert raw token counts into subscription percentages or present a credit estimate as a measured charge.

Run the bundled script with `--help` if parameters are unclear. If the requested local log is unavailable, say so; do not substitute another chat.
