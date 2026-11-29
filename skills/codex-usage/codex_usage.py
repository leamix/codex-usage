#!/usr/bin/env python3
"""Passively measure an agent tree using local Codex JSONL logs."""

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time


TOKEN_FIELDS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens",
                "output_tokens", "reasoning_output_tokens", "total_tokens")


def timestamp(value):
    if isinstance(value, (int, float)):
        return float(value)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("The timestamp must include a time zone, for example 2026-11-27T17:00:00Z")
    return parsed.timestamp()


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def union_seconds(intervals):
    end = None
    total = 0.0
    for start, stop in sorted(intervals):
        total += max(0.0, stop - max(start, end if end is not None else start))
        end = max(stop, end if end is not None else stop)
    return round(total, 3)


def add_tokens(usages):
    usages = list(usages)
    if not usages:
        return None
    return {field: (sum(u[field] for u in usages) if all(u.get(field) is not None for u in usages)
                    else None) for field in TOKEN_FIELDS}


def model_changes(rows):
    changes = defaultdict(list)
    for file_owner, events in rows.items():
        for at, row in events:
            payload = row.get("payload", {})
            if row.get("type") == "turn_context" and "model" in payload:
                changes[file_owner].append((at, payload.get("model")))
            elif row.get("type") == "event_msg" and payload.get("type") == "thread_settings_applied":
                settings = payload.get("thread_settings") or {}
                if isinstance(settings, dict) and "model" in settings:
                    changes[payload.get("thread_id", file_owner)].append((at, settings.get("model")))
    return {owner: sorted(dict.fromkeys((at, model if isinstance(model, str) and model else None)
                                       for at, model in events), key=lambda event: event[0])
            for owner, events in changes.items()}


def model_at(changes, at):
    for changed_at, model in reversed(changes):
        if changed_at <= at:
            return model
    return None


def split_model_intervals(intervals, changes):
    result = defaultdict(list)
    for start, stop in intervals:
        boundaries = sorted({start, stop, *(at for at, _ in changes if start < at < stop)})
        for begin, end in zip(boundaries, boundaries[1:]):
            result[model_at(changes, begin)].append((begin, end))
    return result


def ordered_models(models):
    return sorted(models, key=lambda model: (model is None, model or ""))


def token_fields(raw):
    if not isinstance(raw, dict):
        raise ValueError("missing usage object")
    result = {key: raw.get(key) for key in TOKEN_FIELDS}
    if result["total_tokens"] is None and all(result[k] is not None for k in ("input_tokens", "output_tokens")):
        result["total_tokens"] = result["input_tokens"] + result["output_tokens"]
    for key, value in result.items():
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            raise ValueError(f"invalid counter {key}")
    if any(result[k] is None for k in ("input_tokens", "output_tokens", "total_tokens")):
        raise ValueError("incomplete primary token counters")
    return result


def discover(directories):
    """Read only headers of other chats; read content only for the selected tree."""
    threads = {}
    for directory in directories:
        for path in sorted(Path(directory).expanduser().rglob("*.jsonl")):
            try:
                with path.open(encoding="utf-8") as stream:
                    row = json.loads(next(stream))
                meta = row.get("payload", {})
                if row.get("type") != "session_meta" or not meta.get("id"):
                    continue
            except (OSError, ValueError, StopIteration, UnicodeError):
                continue
            identifier = meta["id"]
            source = meta.get("source")
            subagent = source.get("subagent") if isinstance(source, dict) else None
            spawn = subagent.get("thread_spawn", {}) if isinstance(subagent, dict) else {}
            if not isinstance(spawn, dict):
                spawn = {}
            thread = threads.setdefault(identifier, {
                "thread_id": identifier, "parent_id": spawn.get("parent_thread_id"),
                "agent_path": spawn.get("agent_path"), "role": meta.get("agent_role") or spawn.get("agent_role"),
                "cli_version": meta.get("cli_version"), "paths": set(),
            })
            thread["paths"].add(path.resolve())
    return threads


def collect(directories, root_id, since=None, until=None):
    observed = time.time()
    lower = timestamp(since) if since else float("-inf")
    upper = timestamp(until) if until else observed
    if lower >= upper:
        raise ValueError("The start of the window must be before the end")
    threads = discover(directories)
    if root_id not in threads:
        raise ValueError(f"Root chat log not found: {root_id}")
    selected = {root_id}
    while True:
        children = {key for key, t in threads.items() if t["parent_id"] in selected}
        if children <= selected:
            break
        selected.update(children)
    warnings = []

    def warn(code, owner, detail):
        item = {"code": code, "thread_id": owner, "detail": detail}
        if item not in warnings:
            warnings.append(item)

    rows = defaultdict(list)
    for owner in sorted(selected):
        for path in sorted(threads[owner]["paths"]):
            try:
                with path.open(encoding="utf-8") as stream:
                    for number, line in enumerate(stream, 1):
                        try:
                            row = json.loads(line)
                            at = timestamp(row["timestamp"])
                        except (ValueError, KeyError, TypeError):
                            warn("partial_line" if not line.endswith("\n") else "invalid_line", owner,
                                 f"{path.name}:{number}")
                            continue
                        if at <= upper:
                            rows[owner].append((at, row))
            except (OSError, UnicodeError) as error:
                warn("unreadable_rollout", owner, f"{path.name}: {type(error).__name__}")

    changes = model_changes(rows)
    # Usage can also appear in a shared log. Key it by response owner, not filename.
    modern = {}
    modern_turns = set()
    for file_owner, events in rows.items():
        for at, row in sorted(events, key=lambda entry: entry[0]):
            if row.get("type") != "token_usage_record":
                continue
            payload = row.get("payload", {})
            owner = payload.get("thread_id", file_owner)
            if owner not in selected:
                continue
            modern_turns.add((owner, payload.get("turn_id")))
            try:
                usage = token_fields(payload.get("usage"))
            except ValueError as error:
                warn("invalid_usage", owner, str(error))
                continue
            identity = payload.get("response_id") or (payload.get("turn_id"), at, json.dumps(usage, sort_keys=True))
            key = (owner, identity)
            if key in modern and modern[key][1] != usage:
                warn("conflicting_usage", owner, "Conflicting counters for one response; using the last record")
            modern[key] = (at, usage)

    responses = defaultdict(list)
    model_responses = defaultdict(lambda: defaultdict(list))
    sources = defaultdict(set)
    for (owner, _), (at, usage) in modern.items():
        if lower <= at <= upper:
            responses[owner].append(usage)
            model_responses[owner][model_at(changes.get(owner, []), at)].append(usage)
            sources[owner].add("token_usage_record")

    agents = []
    all_intervals = []
    all_model_intervals = defaultdict(list)
    all_model_seconds = defaultdict(float)
    all_model_responses = defaultdict(list)
    all_model_agents = defaultdict(set)
    expected_children = {}
    for owner in sorted(selected, key=lambda key: (key != root_id, key)):
        starts = {}
        turns = {}
        current_turn = None
        previous = None
        activity = False
        for at, row in sorted(rows[owner], key=lambda entry: entry[0]):
            payload = row.get("payload", {})
            kind = row.get("type")
            if kind != "event_msg":
                continue
            event = payload.get("type")
            turn = payload.get("turn_id") or current_turn or "unknown"
            if event == "task_started":
                current_turn = turn
                starts[turn] = min(at, starts.get(turn, at))
            elif event in ("task_complete", "task_completed", "turn_aborted"):
                start = starts.get(turn)
                if start is None and isinstance(payload.get("duration_ms"), (int, float)):
                    start = at - payload["duration_ms"] / 1000
                if start is None:
                    warn("missing_turn_start", owner, f"Missing start of turn {turn}")
                else:
                    turns[turn] = (start, at, "interrupted" if event == "turn_aborted" else "completed")
            item = payload.get("item") or {}
            child = item.get("agent_thread_id") if isinstance(item, dict) else None
            if child and lower <= at <= upper:
                expected_children[child] = {"parent_id": owner, "agent_path": item.get("agent_path")}
            if event != "token_count":
                continue
            info = payload.get("info") or {}
            if not info.get("total_token_usage"):
                continue
            try:
                cumulative = token_fields(info["total_token_usage"])
            except ValueError as error:
                warn("invalid_usage", owner, str(error))
                continue
            delta = {key: (cumulative[key] - previous[key] if previous is not None
                           and cumulative[key] is not None and previous[key] is not None else cumulative[key])
                     for key in TOKEN_FIELDS}
            previous = cumulative
            if (owner, turn) in modern_turns:
                continue
            if any(v is not None and v < 0 for v in delta.values()):
                if lower <= at <= upper:
                    warn("counter_reset", owner, "Counter decreased; ambiguous usage was not included")
                continue
            if lower <= at <= upper and delta["total_tokens"] > 0:
                responses[owner].append(delta)
                model_responses[owner][model_at(changes.get(owner, []), at)].append(delta)
                sources[owner].add("token_count_delta")

        for turn, start in starts.items():
            turns.setdefault(turn, (start, min(upper, observed), "running"))
        intervals = []
        turn_states = []
        for start, stop, state in turns.values():
            begin, end = max(start, lower), min(stop, upper)
            if end > begin:
                intervals.append((begin, end))
                turn_states.append(state)
                activity = True
        if owner != root_id and not activity and not responses[owner]:
            continue
        tokens = add_tokens(responses[owner])
        if tokens is None:
            warn("missing_usage", owner, "No usage records in the selected window; this does not mean zero tokens")
        if not intervals:
            warn("missing_timing", owner, "No activity boundaries in the selected window")
        all_intervals.extend(intervals)
        intervals_by_model = split_model_intervals(intervals, changes.get(owner, []))
        model_usage = []
        for model in ordered_models(set(intervals_by_model) | set(model_responses[owner])):
            parts = intervals_by_model[model]
            usage = model_responses[owner][model]
            seconds = union_seconds(parts) if intervals else None
            model_usage.append({"model": model, "active_seconds": seconds,
                                "tokens": add_tokens(usage), "responses_with_usage": len(usage)})
            all_model_intervals[model].extend(parts)
            all_model_seconds[model] += seconds or 0
            all_model_responses[model].extend(usage)
            all_model_agents[model].add(owner)
        agents.append({
            **{key: threads[owner][key] for key in ("thread_id", "parent_id", "agent_path", "role", "cli_version")},
            "models": [m["model"] for m in model_usage if m["model"] is not None],
            "model_usage": model_usage, "status": ("running" if "running" in turn_states else
                    "interrupted" if "interrupted" in turn_states else "completed" if intervals else "unknown"),
            "active_seconds": union_seconds(intervals) if intervals else None,
            "intervals": [{"start": iso(start), "end": iso(end)} for start, end in intervals],
            "tokens": tokens, "responses_with_usage": len(responses[owner]),
            "usage_sources": sorted(sources[owner]),
        })

    for child, details in expected_children.items():
        if child in selected:
            continue
        warn("missing_rollout", child, "Subagent is mentioned in its parent log, but its own log was not found")
        agents.append({"thread_id": child, **details, "role": None, "cli_version": None,
                       "models": [], "model_usage": [], "status": "missing", "active_seconds": None, "intervals": [],
                       "tokens": None, "responses_with_usage": 0, "usage_sources": []})

    elapsed_start = lower if since else min((start for start, _ in all_intervals), default=None)
    elapsed_end = upper if since and until else max((stop for _, stop in all_intervals), default=None)
    model_totals = [{"model": model, "agent_count": len(all_model_agents[model]),
                     "agent_seconds": round(all_model_seconds[model], 3),
                     "active_wall_seconds": union_seconds(all_model_intervals[model]),
                     "tokens": add_tokens(all_model_responses[model]),
                     "responses_with_usage": len(all_model_responses[model])}
                    for model in ordered_models(all_model_agents)]
    return {
        "format_version": 2, "root_thread_id": root_id, "generated_at": iso(observed),
        "window": {"since": iso(lower) if since else None, "until": iso(upper),
                   "token_selection": "by completed response timestamp; responses crossing a window boundary are not split"},
        "agents": agents, "warnings": warnings,
        "totals": {
            "agent_count": len(agents), "responses_with_usage": sum(a["responses_with_usage"] for a in agents),
            "tokens": add_tokens(a["tokens"] for a in agents if a["tokens"] is not None),
            "usage_complete": not warnings and all(a["tokens"] is not None for a in agents),
            "timing_complete": all(a["active_seconds"] is not None for a in agents),
            "model_usage": model_totals,
            "model_attribution_complete": (not warnings and None not in all_model_agents
                and all(a["active_seconds"] is not None and a["tokens"] is not None for a in agents)),
            "agent_seconds": round(sum(a["active_seconds"] or 0 for a in agents), 3),
            "active_wall_seconds": union_seconds(all_intervals),
            "elapsed_seconds": round(elapsed_end - elapsed_start, 3)
                if elapsed_start is not None and elapsed_end is not None else None,
        },
    }


def markdown(report):
    def show(value):
        return "unknown" if value is None else str(value)

    def cell(value):
        return str(value or "-").replace("|", "\\|").replace("\n", " ")

    total = report["totals"]
    lines = ["# Codex usage", "", f"Root chat: `{report['root_thread_id']}`.",
             f"Snapshot: {report['window']['since'] or 'from start of log'} to {report['window']['until']}.", "",
             f"Agents: {total['agent_count']}. Responses with usage: {total['responses_with_usage']}.",
             f"Token completeness: {'confirmed for available records' if total['usage_complete'] else 'incomplete, see warnings'}.",
             f"Total agent time: {total['agent_seconds']} s. Time with at least one active agent: "
             f"{total['active_wall_seconds']} s. Window/run duration: {show(total['elapsed_seconds'])} s.", "",
             "| Agent | Model from log | Status | Time, s | Input | Cached input | Output | Reasoning | Total |",
             "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    states = {"running": "active at snapshot", "completed": "turns completed", "interrupted": "interrupted",
              "missing": "log missing", "unknown": "unknown"}
    for agent in report["agents"]:
        usage = agent["tokens"] or {}
        values = [cell(agent["agent_path"] or agent["thread_id"]), cell(", ".join(agent["models"])),
                  states[agent["status"]], show(agent["active_seconds"])]
        values.extend(show(usage.get(key)) for key in (
            "input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens"))
        lines.append("| " + " | ".join(values) + " |")
    lines.extend(["", "## By model, all agents", "",
                  "| Model | Agents | Total agent time, s | Non-overlapping time, s | Input | Cached input | Output | Reasoning | Total |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for entry in total["model_usage"]:
        usage = entry["tokens"] or {}
        values = [cell(entry["model"] or "Unknown model"), show(entry["agent_count"]),
                  show(entry["agent_seconds"]), show(entry["active_wall_seconds"])]
        values.extend(show(usage.get(key)) for key in (
            "input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens"))
        lines.append("| " + " | ".join(values) + " |")
    lines.extend(["", "## Models within each agent", "",
                  "| Agent | Model | Time, s | Responses with usage | Input | Cached input | Output | Reasoning | Total |",
                  "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for agent in report["agents"]:
        for entry in agent["model_usage"]:
            usage = entry["tokens"] or {}
            values = [cell(agent["agent_path"] or agent["thread_id"]),
                      cell(entry["model"] or "Unknown model"), show(entry["active_seconds"]),
                      show(entry["responses_with_usage"])]
            values.extend(show(usage.get(key)) for key in (
                "input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens"))
            lines.append("| " + " | ".join(values) + " |")
    lines.extend(["", "Model time is the part of an agent's active time between model changes in the log, "
                  "including tools and waiting. It is not the compute time for a specific request. "
                  "Time before the first known model is shown in a separate 'Unknown model' row."])
    lines.extend(["", "Totals from available records:", ""])
    for key, value in (total["tokens"] or {}).items():
        lines.append(f"- `{key}`: {show(value)}")
    lines.extend(["", "Cached input tokens are included in input; reasoning is included in output. "
                  "These columns are not added to the total again.", "",
                  "Agent time covers task_started to task_complete/turn_aborted; pauses between turns "
                  "are excluded. Tools and waiting within an interval are included. This is not pure model time. "
                  "Parallel intervals are combined for total active time.", "",
                  "Missing usage and unrecorded failed requests are not estimated. "
                  "Counters do not represent subscription cost. The model is taken from the log; "
                  "hidden provider routing may not be reflected in it.", "",
                  "Tokens are selected by the response timestamp. Active turns are clipped at the snapshot boundary; "
                  "their future responses will appear in the next report."])
    if report["warnings"]:
        lines.extend(["", "## Warnings", ""])
        for item in report["warnings"]:
            lines.append(f"- `{item['code']}` - `{cell(item['thread_id'])}`: {cell(item['detail'])}")
    return "\n".join(lines) + "\n"


def chat_report(report):
    """Render a compact, consistent Russian report without writing files."""
    def cell(item):
        return "недоступно" if item is None else str(item).replace("|", "\\|").replace("\n", " ")

    def amount(number):
        if number is None:
            return "недоступно"
        if number < 1000:
            return str(number)
        if number >= 999995:
            return f"{number / 1000000:.2f}".replace(".", ",") + " млн"
        return f"{number / 1000:.2f}".replace(".", ",") + " тыс."

    def duration(seconds):
        if seconds is None:
            return "недоступно"
        if seconds >= 3597:
            mins = int(seconds / 60 + 0.5)
            return f"{mins // 60} ч {mins % 60:02d} мин"
        if 0 < seconds < 0.3:
            return "<0,01 мин"
        return f"{seconds / 60:.2f}".replace(".", ",") + " мин"

    def token(entry, key):
        return amount((entry.get("tokens") or {}).get(key))

    def table(headers, rows):
        return ["| " + " | ".join(headers) + " |",
                "| " + " | ".join("---" for _ in headers) + " |", *(
                    "| " + " | ".join(map(str, row)) + " |" for row in rows)]

    def usage_columns(entry):
        return [token(entry, "total_tokens"),
                token(entry, "input_tokens") + " / " + token(entry, "cached_input_tokens"),
                token(entry, "output_tokens") + " / " + token(entry, "reasoning_output_tokens")]

    total, agents = report["totals"], report["agents"]
    overall = [("Агенты", cell(total.get("agent_count"))),
               ("Длительность работы с паузами", duration(total.get("elapsed_seconds"))),
               ("Активное время без пересечений", duration(total.get("active_wall_seconds"))),
               ("Сумма времени агентов", duration(total.get("agent_seconds"))),
               ("Всего токенов", token(total, "total_tokens")),
               ("Вход / из кэша", token(total, "input_tokens") + " / " + token(total, "cached_input_tokens")),
               ("Выход / рассуждения", token(total, "output_tokens") + " / " + token(total, "reasoning_output_tokens"))]
    cache_write = (total.get("tokens") or {}).get("cache_write_input_tokens")
    if cache_write not in (None, 0):
        overall.append(("Запись в кэш", amount(cache_write)))
    lines = table(["Показатель", "Значение"], overall)
    statuses = {"running": "работает", "interrupted": "прерван", "missing": "нет журнала", "unknown": "статус неизвестен"}
    agent_rows, split_rows = [], []
    for agent in agents:
        name = "основной" if agent.get("parent_id") is None else (agent.get("agent_path") or agent.get("thread_id"))
        status = statuses.get(agent.get("status"))
        if status:
            name += f" ({status})"
        models = ", ".join(cell(model) for model in agent.get("models", [])) or "неизвестна"
        agent_rows.append([cell(name), models, duration(agent.get("active_seconds")), *usage_columns(agent)])
        known_models = [m for m in agent.get("model_usage", []) if m.get("model") is not None]
        if len(known_models) > 1:
            for model in agent.get("model_usage", []):
                if model.get("model") is not None or model.get("tokens") is not None:
                    split_rows.append([cell(name), cell(model.get("model")), duration(model.get("active_seconds")), *usage_columns(model)])
    headers = ["Агент", "Модель", "Время", "Токены", "Вход / кэш", "Выход / рассуждения"]
    lines += ["", "**Агенты**", ""] + table(headers, agent_rows)
    if split_rows:
        lines += ["", "**Агенты с несколькими моделями**", ""] + table(headers, split_rows)
    model_rows = []
    unknown_time = None
    for model in total.get("model_usage", []):
        if model.get("model") is None and model.get("tokens") is None:
            unknown_time = model.get("agent_seconds")
            continue
        model_rows.append([cell(model.get("model")), cell(model.get("agent_count")),
                           duration(model.get("agent_seconds")), *usage_columns(model)])
    lines += ["", "**Модели**", ""] + table(
        ["Модель", "Агенты", "Сумма времени", "Токены", "Вход / кэш", "Выход / рассуждения"], model_rows)
    lines += ["", "Кэш входит во вход, рассуждения — в выход. Время включает инструменты и ожидание."]
    notes = []
    if unknown_time:
        notes.append(f"{duration(unknown_time)} суммарного времени не привязано к модели")
    if total.get("usage_complete") is not True:
        notes.append("данные о токенах неполные или их полнота неизвестна")
    if total.get("timing_complete") is not True:
        notes.append("данные о времени неполные или их полнота неизвестна")
    if total.get("model_attribution_complete") is not True and not unknown_time:
        notes.append("привязка к моделям неполная или её полнота неизвестна")
    if any(agent.get("status") == "running" for agent in agents):
        notes.append("работа продолжается, данные приведены на момент снимка")
    window = report.get("window") or {}
    if window.get("since") or window.get("until") != report.get("generated_at"):
        notes.append(f"окно: {cell(window.get('since') or 'начало журнала')} — {cell(window.get('until'))}")
    for warning in report.get("warnings") or []:
        notes.append(f"{cell(warning.get('code'))}: {cell(warning.get('thread_id'))} — {cell(warning.get('detail'))}")
    if notes:
        lines += ["", "Ограничения: " + "; ".join(notes) + "."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    if os.name == "nt" and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("thread_id", help="Root Codex chat ID")
    parser.add_argument("--sessions-dir", action="append", type=Path,
                        help="Log directory; repeat as needed. Defaults to Codex sessions and archived_sessions")
    parser.add_argument("--since", help="Start of window in ISO 8601 with time zone")
    parser.add_argument("--until", help="End of window in ISO 8601; defaults to the current snapshot")
    parser.add_argument("--output", type=Path, help="Directory for report.json and report.md")
    parser.add_argument("--format", choices=("markdown", "chat", "json"), default="markdown",
                        help="Console output format; chat is a compact Russian table report")
    parser.add_argument("--watch", action="store_true", help="Refresh the snapshot until Ctrl+C, without model calls")
    parser.add_argument("--interval", type=float, default=10, help="Refresh interval for --watch in seconds (10)")
    args = parser.parse_args(argv)
    if args.interval <= 0:
        parser.error("--interval must be greater than zero")
    codex_directory = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    directories = args.sessions_dir or [codex_directory / "sessions", codex_directory / "archived_sessions"]
    try:
        while True:
            result = collect(directories, args.thread_id, args.since, args.until)
            if args.output:
                args.output.mkdir(parents=True, exist_ok=True)
                (args.output / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                (args.output / "report.md").write_text(markdown(result), encoding="utf-8")
            if not args.watch:
                output = {"markdown": markdown, "chat": chat_report,
                          "json": lambda report: json.dumps(report, ensure_ascii=False, indent=2) + "\n"}
                print(output[args.format](result), end="")
                return 0
            total = result["totals"]
            tokens = (total["tokens"] or {}).get("total_tokens")
            print(f"{result['generated_at']}: agents {total['agent_count']}, tokens {tokens}, "
                  f"active time {total['active_wall_seconds']} s, warnings {len(result['warnings'])}", flush=True)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
