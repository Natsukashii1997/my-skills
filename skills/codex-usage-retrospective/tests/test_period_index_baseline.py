"""period_index.py 的普通 JSONL 基线行为。全部输入均为临时合成文件。"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import period_index as pi  # noqa: E402

THREAD = "11111111-1111-4111-8111-111111111111"
START = datetime(2026, 10, 1, tzinfo=timezone.utc)
END = datetime(2026, 11, 1, tzinfo=timezone.utc)


def line(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8") + b"\n"


def meta(thread=THREAD, source="cli", **extra):
    payload = {"id": thread, "source": source, "agent_path": "/root"}
    payload.update(extra)
    return {"type": "session_meta", "payload": payload}


def event(stamp, kind="event_msg"):
    return {"type": kind, "timestamp": stamp}


class PeriodIndexBaselineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="period-index-")
        self.root = Path(self.tmp.name) / "root"
        self.root.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, records):
        path = self.root / name
        path.write_bytes(b"".join(line(record) if isinstance(record, dict) else record for record in records))
        return path

    def build(self, roots=None, explicit=None, **kwargs):
        return pi.build_index(roots or [self.root], explicit or [], START, END,
                              "UTC", set(), **kwargs)

    def test_discovery_filters_symlinks_counts_root_and_accepts_explicit_jsonl(self):
        good = self.write("rollout-a.jsonl", [meta(), event("2026-10-10T00:00:00Z")])
        self.write("notes.jsonl", [])
        self.write("rollout-b.txt", [])
        link = self.root / "rollout-link.jsonl"
        link.symlink_to(good)
        outside = Path(self.tmp.name) / "chosen.jsonl"
        outside.write_bytes(line(meta("22222222-2222-4222-8222-222222222222")) + line(event("2026-10-11T00:00:00Z")))
        cov, budget = pi.Coverage(), pi.Budget(20, 100000, 30, 100000)
        files, rows = pi.discover([self.root], [outside], cov, budget)
        self.assertEqual(set(files), {good.absolute(), outside.absolute()})
        self.assertEqual(rows[0]["jsonl_files"], 1)
        self.assertEqual(cov.counts["unsupported_file_not_opened"], 2)
        self.assertEqual(cov.counts["file_symlink_not_followed"], 1)
        result = self.build(explicit=[outside])
        self.assertEqual(result["coverage"]["inventory"]["jsonl_files_discovered"], 2)

    def test_parent_index_window_and_inventory(self):
        self.write("rollout-a.jsonl", [meta(source="exec"), event("2026-10-02T00:00:00Z"), event("2026-11-01T00:00:00Z")])
        result = self.build()
        self.assertEqual(result["parent_thread_count"], 1)
        row = result["threads"][0]
        self.assertEqual(row["thread_id"], THREAD)
        self.assertEqual(row["first_event_at"], "2026-10-02T00:00:00Z")
        self.assertEqual(row["last_event_at"], "2026-10-02T00:00:00Z")
        self.assertEqual(row["source_kinds"], ["exec"])
        inv = result["coverage"]["inventory"]
        self.assertEqual(inv["jsonl_files_discovered"], 1)
        self.assertEqual(inv["parent_files_scanned"], 1)

    def test_invalid_header_thread_subagent_and_excluded_thread(self):
        self.write("rollout-header.jsonl", [line({"type": "event_msg"})])
        self.write("rollout-id.jsonl", [meta("not-a-uuid"), event("2026-10-02T00:00:00Z")])
        self.write("rollout-sub.jsonl", [meta("22222222-2222-4222-8222-222222222222", source={"subagent": True}), event("2026-10-02T00:00:00Z")])
        excluded = "33333333-3333-4333-8333-333333333333"
        self.write("rollout-excluded.jsonl", [meta(excluded), event("2026-10-02T00:00:00Z")])
        result = pi.build_index([self.root], [], START, END, "UTC", {excluded})
        counts, inv = result["coverage"]["issue_counts"], result["coverage"]["inventory"]
        self.assertEqual(counts["missing_or_invalid_session_header"], 1)
        self.assertEqual(counts["missing_or_unsupported_thread_id"], 1)
        self.assertEqual(inv["subagent_files_excluded"], 1)
        self.assertEqual(inv["specified_thread_files_excluded"], 1)

    def test_malformed_and_oversized_records(self):
        self.write("rollout-a.jsonl", [meta(), b"not-json\n", event("2026-10-03T00:00:00Z"), b"x" * 256 + b"\n"])
        with mock.patch.object(pi, "MAX_LINE_BYTES", 200):
            result = self.build()
        counts = result["coverage"]["issue_counts"]
        self.assertEqual(counts["malformed_record"], 1)
        self.assertEqual(counts["oversized_record_skipped"], 1)

    def test_large_file_tail_sample_records_bytes_and_tail_timestamps(self):
        path = self.write("rollout-large.jsonl", [meta(), event("2026-10-01T00:00:00Z")] +
                   [event("2026-10-20T00:00:00Z") for _ in range(120)] +
                   [event("2026-10-25T00:00:00Z")])
        result = self.build(max_file_bytes=4096)
        counts, inv = result["coverage"]["issue_counts"], result["coverage"]["inventory"]
        self.assertEqual(counts["large_file_tail_sample_only"], 1)
        body_bytes = path.stat().st_size - len(line(meta()))
        self.assertEqual(inv["bytes_not_scanned_before_tail"], body_bytes - 4096)
        self.assertEqual(result["threads"][0]["first_event_at"], "2026-10-20T00:00:00Z")
        self.assertEqual(result["threads"][0]["last_event_at"], "2026-10-25T00:00:00Z")

    def test_total_byte_and_time_budgets_leave_partial_inventory(self):
        for n in range(3):
            self.write("rollout-%d.jsonl" % n, [meta("%08d-1111-4111-8111-111111111111" % (n + 1)), event("2026-10-02T00:00:00Z")])
        byte_result = self.build(max_bytes=1)
        self.assertEqual(byte_result["coverage"]["status"], "partial")
        self.assertIn("total_byte_budget_reached", byte_result["coverage"]["issue_counts"])
        self.assertGreater(byte_result["coverage"]["inventory"]["files_not_attempted"], 0)
        with mock.patch.object(pi.clock, "monotonic", side_effect=[0, 0, 2, 2, 2, 2, 2, 2, 2, 2]):
            time_result = self.build(max_seconds=1)
        self.assertEqual(time_result["coverage"]["status"], "partial")
        self.assertIn("time_budget_reached", time_result["coverage"]["issue_counts"])

    def test_changed_file_is_reported(self):
        self.write("rollout-change.jsonl", [meta(), event("2026-10-02T00:00:00Z")])
        original = os.fstat
        calls = [0]
        def changed(fd):
            result = original(fd)
            calls[0] += 1
            if calls[0] == 2:
                values = list(result)
                values[8] += 1
                return os.stat_result(values)
            return result
        with mock.patch.object(pi.os, "fstat", side_effect=changed):
            result = self.build()
        self.assertEqual(result["coverage"]["issue_counts"]["file_changed_during_scan"], 1)

    def test_main_help_json_and_partial_exit_code(self):
        with self.assertRaises(SystemExit) as help_exit:
            pi.main(["--help"])
        self.assertEqual(help_exit.exception.code, 0)
        self.write("rollout-a.jsonl", [meta(), event("2026-10-02T00:00:00Z")])
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = pi.main(["--start", "2026-10-01", "--end", "2026-11-01", "--timezone", "UTC", "--root", str(self.root)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout.getvalue())["parent_thread_count"], 1)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = pi.main(["--start", "2026-10-01", "--end", "2026-11-01", "--timezone", "UTC", "--root", str(self.root), "--max-bytes", "1"])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(stdout.getvalue())["coverage"]["status"], "partial")


if __name__ == "__main__":
    unittest.main()
