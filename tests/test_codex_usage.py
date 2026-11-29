"""Test accounting on small logs with independently calculated totals."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "codex-usage"))
import codex_usage


class CodexUsageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="codex-usage-")
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def row(self, second, kind, **payload):
        return {"timestamp": f"2026-11-27T10:00:{second:02d}Z",
                "type": kind, "payload": payload}

    def event(self, second, event, turn="turn", **payload):
        return self.row(second, "event_msg", type=event, turn_id=turn, **payload)

    def usage(self, second, owner, response, input_tokens, cached, output, reasoning=0):
        return self.row(second, "token_usage_record", thread_id=owner,
                        turn_id="turn", response_id=response, usage={
                            "input_tokens": input_tokens, "cached_input_tokens": cached,
                            "output_tokens": output, "reasoning_output_tokens": reasoning,
                            "total_tokens": input_tokens + output})

    def rollout(self, identifier, events, parent=None, **meta):
        source = {"subagent": {"thread_spawn": {"parent_thread_id": parent,
                  "agent_path": f"/root/{identifier}", "agent_role": "default"}}} if parent else "vscode"
        path = self.folder / f"rollout-{identifier}.jsonl"
        rows = [self.row(0, "session_meta", id=identifier, source=source, **meta), *events]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return path

    def report(self, **kwargs):
        return codex_usage.collect([self.folder], "root", **kwargs)

    def tree(self):
        one = self.usage(2, "root", "response-1", 100, 80, 10, 4)
        self.rollout("root", [self.event(0, "task_started"),
                     self.row(1, "turn_context", model="strong"), one, one,
                     self.event(3, "token_count", info={"total_token_usage": {
                         "input_tokens": 100, "cached_input_tokens": 80,
                         "output_tokens": 10, "total_tokens": 110}}),
                     self.event(10, "task_complete"),
                     self.event(20, "task_started", turn="next"),
                     self.usage(23, "root", "response-2", 10, 0, 1),
                     self.event(25, "task_complete", turn="next")])
        self.rollout("child", [self.event(4, "task_started"),
                     self.usage(5, "child", "response-3", 40, 20, 8),
                     self.event(8, "task_complete")], parent="root")
        self.rollout("grandchild", [self.event(6, "task_started"),
                     self.usage(6, "grandchild", "response-4", 20, 0, 2),
                     self.event(7, "task_complete")], parent="child")
        self.rollout("other", [self.event(0, "task_started"),
                     self.usage(2, "other", "response-5", 999, 0, 9),
                     self.event(30, "task_complete")])

    def test_descendants_deduplication_cache_and_parallel_time(self):
        self.tree()
        result = self.report(until="2026-11-27T10:00:30Z")
        self.assertEqual({a["thread_id"] for a in result["agents"]}, {"root", "child", "grandchild"})
        self.assertEqual(result["totals"]["tokens"]["total_tokens"], 191)
        self.assertEqual(result["totals"]["tokens"]["input_tokens"], 170)
        self.assertEqual(result["totals"]["tokens"]["cached_input_tokens"], 100)
        self.assertEqual(result["totals"]["tokens"]["output_tokens"], 21)
        self.assertEqual(result["totals"]["responses_with_usage"], 4)
        self.assertEqual(result["totals"]["agent_seconds"], 20)
        self.assertEqual(result["totals"]["active_wall_seconds"], 15)
        self.assertEqual(result["totals"]["elapsed_seconds"], 25)

    def test_window_clips_time_and_excludes_prior_responses(self):
        self.tree()
        result = self.report(since="2026-11-27T10:00:03Z", until="2026-11-27T10:00:09Z")
        self.assertEqual(result["totals"]["tokens"]["total_tokens"], 70)
        self.assertEqual(result["totals"]["agent_seconds"], 11)
        self.assertEqual(result["totals"]["active_wall_seconds"], 6)

    def test_legacy_cumulative_events_are_differenced_before_window_filter(self):
        def counter(second, input_tokens, output_tokens):
            return self.event(second, "token_count", info={"total_token_usage": {
                "input_tokens": input_tokens, "output_tokens": output_tokens,
                "cached_input_tokens": 0, "reasoning_output_tokens": 0,
                "total_tokens": input_tokens + output_tokens}})
        self.rollout("root", [self.event(0, "task_started"), counter(2, 100, 10),
                     counter(3, 100, 10), counter(7, 150, 15), self.event(9, "task_complete")])
        result = self.report(since="2026-11-27T10:00:05Z", until="2026-11-27T10:00:10Z")
        self.assertEqual(result["totals"]["tokens"]["total_tokens"], 55)
        self.assertEqual(result["totals"]["responses_with_usage"], 1)

    def test_live_agent_and_missing_usage_are_not_reported_as_completed_zero(self):
        self.rollout("root", [self.event(0, "task_started"), self.usage(2, "root", "r1", 10, 0, 1)])
        self.rollout("child", [self.event(5, "task_started")], parent="root")
        result = self.report(until="2026-11-27T10:00:10Z")
        child = next(a for a in result["agents"] if a["thread_id"] == "child")
        self.assertEqual(child["status"], "running")
        self.assertIsNone(child["tokens"])
        self.assertFalse(result["totals"]["usage_complete"])
        self.assertEqual(result["totals"]["agent_seconds"], 15)

    def test_missing_child_log_is_visible_and_late_log_is_discovered(self):
        reference = self.event(1, "item_completed", item={"type": "sub_agent_activity",
                               "kind": "started", "agent_thread_id": "child", "agent_path": "/root/child"})
        self.rollout("root", [self.event(0, "task_started"), reference,
                     self.usage(2, "root", "r1", 10, 0, 1), self.event(9, "task_complete")])
        result = self.report(until="2026-11-27T10:00:10Z")
        self.assertFalse(result["totals"]["usage_complete"])
        self.assertIn("missing_rollout", {w["code"] for w in result["warnings"]})
        self.rollout("child", [self.event(2, "task_started"),
                     self.usage(3, "child", "r2", 20, 0, 2), self.event(4, "task_complete")], parent="root")
        result = self.report(until="2026-11-27T10:00:10Z")
        self.assertEqual(result["totals"]["tokens"]["total_tokens"], 33)
        self.assertTrue(result["totals"]["usage_complete"])

    def test_partial_last_line_is_reported_without_losing_completed_usage(self):
        path = self.rollout("root", [self.event(0, "task_started"),
                            self.usage(2, "root", "r1", 10, 0, 1)])
        with path.open("a") as stream:
            stream.write('{"type":"token_usage_record"')
        result = self.report(until="2026-11-27T10:00:10Z")
        self.assertEqual(result["totals"]["tokens"]["total_tokens"], 11)
        self.assertIn("partial_line", {w["code"] for w in result["warnings"]})
        self.assertFalse(result["totals"]["usage_complete"])

    def test_unrelated_internal_review_source_does_not_break_discovery(self):
        self.rollout("root", [self.event(0, "task_started"),
                     self.usage(2, "root", "r1", 10, 0, 1), self.event(3, "task_complete")])
        path = self.rollout("internal-review", [])
        header = json.loads(path.read_text())
        header["payload"]["source"] = {"subagent": "review"}
        path.write_text(json.dumps(header) + "\n")
        result = self.report(until="2026-11-27T10:00:10Z")
        self.assertEqual(result["totals"]["agent_count"], 1)
        self.assertEqual(result["totals"]["tokens"]["total_tokens"], 11)

    def test_shared_usage_records_and_archived_copies_are_counted_once(self):
        child_usage = self.usage(3, "child", "r-child", 20, 0, 2)
        path = self.rollout("root", [self.event(0, "task_started"),
                            self.usage(1, "root", "r-root", 10, 0, 1),
                            child_usage, self.event(9, "task_complete")])
        self.rollout("child", [self.event(2, "task_started"), child_usage,
                     self.event(4, "task_complete")], parent="root")
        (self.folder / "archived-root.jsonl").write_bytes(path.read_bytes())
        result = self.report(until="2026-11-27T10:00:10Z")
        self.assertEqual(result["totals"]["tokens"]["total_tokens"], 33)
        self.assertEqual(result["totals"]["responses_with_usage"], 2)
        self.assertEqual(result["totals"]["agent_seconds"], 11)

    def switching_models(self, legacy=False):
        def usage(second, response, input_tokens, output_tokens):
            if legacy:
                return self.event(second, "token_count", info={"total_token_usage": {
                    "input_tokens": input_tokens, "output_tokens": output_tokens,
                    "cached_input_tokens": 0, "reasoning_output_tokens": 0,
                    "total_tokens": input_tokens + output_tokens}})
            return self.usage(second, "root", response, input_tokens, 0, output_tokens)
        first = usage(2, "r1", 100, 10)
        self.rollout("root", [self.event(0, "task_started"),
                     self.row(0, "turn_context", model="alpha"), first, first,
                     self.row(6, "turn_context", model="beta"),
                     usage(8, "r2", 150 if legacy else 50, 15 if legacy else 5),
                     self.event(10, "task_complete")])

    def test_model_switch_splits_time_and_tokens_without_changing_totals(self):
        self.switching_models()
        result = self.report(until="2026-11-27T10:00:12Z")
        models = {m["model"]: m for m in result["agents"][0].get("model_usage", [])}
        self.assertEqual(set(models), {"alpha", "beta"})
        self.assertEqual(models["alpha"]["active_seconds"], 6)
        self.assertEqual(models["beta"]["active_seconds"], 4)
        self.assertEqual(models["alpha"]["tokens"]["total_tokens"], 110)
        self.assertEqual(models["beta"]["tokens"]["total_tokens"], 55)
        self.assertEqual(result["totals"]["tokens"]["total_tokens"], 165)
        self.assertTrue(result["totals"]["model_attribution_complete"])

    def test_model_breakdown_respects_window_and_prior_model_state(self):
        self.switching_models()
        result = self.report(since="2026-11-27T10:00:07Z", until="2026-11-27T10:00:10Z")
        models = result["agents"][0].get("model_usage", [])
        self.assertEqual([m["model"] for m in models], ["beta"])
        self.assertEqual(result["agents"][0]["models"], ["beta"])
        self.assertEqual(models[0]["active_seconds"], 3)
        self.assertEqual(models[0]["tokens"]["total_tokens"], 55)

    def test_global_models_merge_parallel_agents_and_keep_wall_time_separate(self):
        self.rollout("root", [self.event(0, "task_started"), self.row(0, "turn_context", model="alpha"),
                     self.usage(1, "root", "r1", 100, 0, 10), self.event(10, "task_complete")])
        self.rollout("child", [self.event(2, "task_started"), self.row(2, "turn_context", model="alpha"),
                     self.usage(3, "child", "r2", 20, 0, 2), self.event(6, "task_complete")], parent="root")
        self.rollout("grandchild", [self.event(4, "task_started"), self.row(4, "turn_context", model="beta"),
                     self.usage(5, "grandchild", "r3", 30, 0, 3), self.event(8, "task_complete")], parent="child")
        result = self.report(until="2026-11-27T10:00:12Z")
        models = {m["model"]: m for m in result["totals"].get("model_usage", [])}
        self.assertEqual(set(models), {"alpha", "beta"})
        self.assertEqual(models["alpha"]["agent_seconds"], 14)
        self.assertEqual(models["alpha"]["active_wall_seconds"], 10)
        self.assertEqual(models["alpha"]["tokens"]["total_tokens"], 132)
        self.assertEqual(models["beta"]["agent_seconds"], 4)
        self.assertEqual(models["beta"]["tokens"]["total_tokens"], 33)
        self.assertEqual(result["totals"]["agent_seconds"], 18)

    def test_unknown_model_remains_a_separate_accounting_bucket(self):
        self.rollout("root", [self.event(0, "task_started"),
                     self.usage(2, "root", "r1", 100, 0, 10), self.event(10, "task_complete")])
        result = self.report(until="2026-11-27T10:00:12Z")
        models = result["agents"][0].get("model_usage", [])
        self.assertEqual(len(models), 1)
        self.assertIsNone(models[0]["model"])
        self.assertEqual(models[0]["active_seconds"], 10)
        self.assertEqual(models[0]["tokens"]["total_tokens"], 110)
        self.assertFalse(result["totals"]["model_attribution_complete"])

    def test_legacy_counter_deltas_are_attributed_to_the_model_at_each_response(self):
        self.switching_models(legacy=True)
        result = self.report(until="2026-11-27T10:00:12Z")
        models = {m["model"]: m for m in result["agents"][0].get("model_usage", [])}
        self.assertEqual(set(models), {"alpha", "beta"})
        self.assertEqual(models["alpha"]["tokens"]["total_tokens"], 110)
        self.assertEqual(models["beta"]["tokens"]["total_tokens"], 55)

    def test_shared_record_uses_owning_agents_model_and_settings_changes(self):
        child_usage = self.usage(4, "child", "r-child", 50, 0, 5)
        self.rollout("root", [self.event(0, "task_started"), self.row(0, "turn_context", model="alpha"),
                     self.usage(1, "root", "r-root", 100, 0, 10), child_usage,
                     self.event(10, "task_complete")])
        self.rollout("child", [self.event(2, "task_started"), self.row(2, "turn_context", model="alpha"),
                     self.event(3, "thread_settings_applied", thread_id="child", thread_settings={"model": "beta"}),
                     child_usage, self.event(6, "task_complete")], parent="root")
        result = self.report(until="2026-11-27T10:00:12Z")
        models = {m["model"]: m for m in result["totals"].get("model_usage", [])}
        self.assertEqual(set(models), {"alpha", "beta"})
        self.assertEqual(models["beta"]["tokens"]["total_tokens"], 55)
        self.assertEqual(models["beta"]["agent_seconds"], 3)
        self.assertEqual(models["alpha"]["agent_seconds"], 11)

    def test_cli_writes_only_reports_and_does_not_copy_message_contents(self):
        self.tree()
        path = self.folder / "rollout-root.jsonl"
        with path.open("a") as stream:
            stream.write(json.dumps(self.row(26, "response_item", type="message",
                                             content="PRIVATE_PROMPT_MARKER")) + "\n")
        before = {p.name: p.read_bytes() for p in self.folder.glob("*.jsonl")}
        output = self.folder / "report"
        result = subprocess.run([sys.executable, "-B", str(Path(codex_usage.__file__)), "root",
                                 "--sessions-dir", str(self.folder), "--until", "2026-11-27T10:00:30Z",
                                 "--output", str(output)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((output / "report.json").read_text())["totals"]["tokens"]["total_tokens"], 191)
        self.assertNotIn("PRIVATE_PROMPT_MARKER", (output / "report.md").read_text())
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.folder.glob("*.jsonl")})

    def test_chat_output_is_compact_consistent_and_creates_no_reports(self):
        self.tree()
        cmd = [sys.executable, "-B", str(Path(codex_usage.__file__)), "root",
               "--sessions-dir", str(self.folder), "--until", "2026-11-27T10:00:30Z",
               "--format", "chat"]
        before = set(self.folder.iterdir())
        first = subprocess.run(cmd, capture_output=True, text=True)
        second = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(set(self.folder.iterdir()), before)
        self.assertTrue(first.stdout.startswith("| Показатель | Значение |"))
        for required in ("**Агенты**", "**Модели**", "/root/child", "/root/grandchild",
                         "Вход / кэш", "Выход / рассуждения", "| Всего токенов | 191 |"):
            self.assertIn(required, first.stdout)
        self.assertNotIn("**Качество данных**", first.stdout)
        self.assertNotIn("**Агенты с несколькими моделями**", first.stdout)

    def test_chat_output_formats_large_numbers_and_long_durations(self):
        self.rollout("root", [self.event(0, "task_started"), self.row(0, "turn_context", model="alpha"),
                     self.usage(1, "root", "r1", 59325792, 58687360, 118527, 48532),
                     self.event(2, "task_complete")])
        report = self.report(until="2026-11-27T10:00:05Z")
        report["totals"]["elapsed_seconds"] = 4944.01
        report["totals"]["agent_seconds"] = 4510.598
        rendered = codex_usage.chat_report(report)
        self.assertIn("| Всего токенов | 59,44 млн |", rendered)
        self.assertIn("59,33 млн / 58,69 млн", rendered)
        self.assertIn("118,53 тыс. / 48,53 тыс.", rendered)
        self.assertIn("| Длительность работы с паузами | 1 ч 22 мин |", rendered)
        self.assertIn("| Сумма времени агентов | 1 ч 15 мин |", rendered)

    def test_chat_output_marks_running_agent_and_missing_counters(self):
        self.rollout("root", [self.event(0, "task_started"), self.row(1, "turn_context", model="alpha"),
                     self.usage(2, "root", "r1", 100, 80, 10)])
        report = self.report(until="2026-11-27T10:00:05Z")
        report["agents"][0]["tokens"]["cached_input_tokens"] = None
        rendered = codex_usage.chat_report(report)
        self.assertIn("основной (работает)", rendered)
        self.assertIn("недоступно", rendered)
        self.assertIn("работа продолжается", rendered)

    def test_chat_output_shows_multiple_models_without_hiding_unknown_usage(self):
        self.switching_models()
        report = self.report(until="2026-11-27T10:00:12Z")
        report["totals"]["model_usage"].append({"model": None, "agent_count": 1, "agent_seconds": 1,
            "tokens": {"input_tokens": 10, "cached_input_tokens": 5, "output_tokens": 1,
                       "reasoning_output_tokens": 0, "total_tokens": 11}})
        rendered = codex_usage.chat_report(report)
        self.assertIn("**Агенты с несколькими моделями**", rendered)
        self.assertIn("| недоступно | 1 |", rendered)

    def test_copied_skill_runs_without_repository(self):
        self.tree()
        skill_source = Path(__file__).resolve().parents[1] / "skills" / "codex-usage"
        installed_skill = self.folder / "installed" / "codex-usage"
        shutil.copytree(skill_source, installed_skill)
        output = self.folder / "installed-report"
        result = subprocess.run([sys.executable, "-B", str(installed_skill / "codex_usage.py"), "root",
                                 "--sessions-dir", str(self.folder), "--until", "2026-11-27T10:00:30Z",
                                 "--output", str(output)], cwd=self.folder, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((output / "report.json").read_text())["totals"]["tokens"]["total_tokens"], 191)

    def test_reports_are_utf8_and_contain_english_headings(self):
        model = "model-\u00e9"
        self.rollout("root", [self.event(0, "task_started"), self.row(1, "turn_context", model=model),
                     self.usage(2, "root", "r1", 100, 0, 10), self.event(3, "task_complete")])
        output = self.folder / "unicode-report"
        result = subprocess.run([sys.executable, "-B", str(Path(codex_usage.__file__)), "root",
                                 "--sessions-dir", str(self.folder), "--output", str(output)],
                                capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        report = json.loads((output / "report.json").read_text(encoding="utf-8"))
        markdown = (output / "report.md").read_text(encoding="utf-8")
        self.assertEqual(report["totals"]["model_usage"][0]["model"], model)
        self.assertIn(model, markdown)
        self.assertIn("## By model, all agents", markdown)


if __name__ == "__main__":
    unittest.main()
