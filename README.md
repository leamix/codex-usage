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

Token counts are rounded to thousands or millions (for example `59,44 млн`); durations are shown in minutes or hours and minutes. The output explains that cache is part of input and reasoning is part of output. Use `--format json` for exact counters and full details without saving a file. The fixed tables use Russian; for other languages the agent translates the labels. Saved Markdown and JSON files are created only when explicitly requested.

### Example chat report

Example output from a completed run, including its recorded model-attribution limitation:

| Показатель | Значение |
| --- | --- |
| Агенты | 5 |
| Длительность работы с паузами | 1 ч 22 мин |
| Активное время без пересечений | 50,60 мин |
| Сумма времени агентов | 1 ч 15 мин |
| Всего токенов | 59,44 млн |
| Вход / из кэша | 59,33 млн / 58,69 млн |
| Выход / рассуждения | 118,53 тыс. / 48,53 тыс. |

**Агенты**

| Агент | Модель | Время | Токены | Вход / кэш | Выход / рассуждения |
| --- | --- | --- | --- | --- | --- |
| основной | gpt-6.1-terra | 50,60 мин | 44,11 млн | 44,05 млн / 43,77 млн | 60,27 тыс. / 19,01 тыс. |
| /root/builder | gpt-6-luna | 13,66 мин | 7,29 млн | 7,25 млн / 7,08 млн | 40,78 тыс. / 28,16 тыс. |
| /root/reviewer_1 | gpt-6.1-terra | 1,18 мин | 666,67 тыс. | 663,92 тыс. / 608,90 тыс. | 2,75 тыс. / 221 |
| /root/reviewer_2 | gpt-6.1-terra | 0,88 мин | 600,90 тыс. | 598,96 тыс. / 561,92 тыс. | 1,94 тыс. / 45 |
| /root/qa | gpt-6.1-terra | 8,87 мин | 6,78 млн | 6,76 млн / 6,67 млн | 12,78 тыс. / 1,09 тыс. |

**Модели**

| Модель | Агенты | Сумма времени | Токены | Вход / кэш | Выход / рассуждения |
| --- | --- | --- | --- | --- | --- |
| gpt-6-luna | 1 | 13,63 мин | 7,29 млн | 7,25 млн / 7,08 млн | 40,78 тыс. / 28,16 тыс. |
| gpt-6.1-terra | 4 | 1 ч 01 мин | 52,15 млн | 52,07 млн / 51,61 млн | 77,74 тыс. / 20,37 тыс. |

Кэш входит во вход, рассуждения — в выход. Время включает инструменты и ожидание.

Ограничения: 0,17 мин суммарного времени не привязано к модели.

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
