import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "period_index.py"
SPEC = importlib.util.spec_from_file_location("period_index", str(SCRIPT))
period_index = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(period_index)


def zstd_binary():
    found = shutil.which("zstd")
    if found:
        return found
    return next((path for path in ("/opt/homebrew/bin/zstd", "/usr/local/bin/zstd")
                 if os.path.isfile(path) and os.access(path, os.X_OK)), None)


def compress(data):
    try:
        import compression.zstd
        return compression.zstd.compress(data)
    except ImportError:
        binary = zstd_binary()
        if not binary:
            raise unittest.SkipTest("Python compression.zstd 与 zstd 命令均不可用，无法生成压缩夹具")
        result = subprocess.run([binary, "-q", "-c"], input=data, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=True)
        return result.stdout


class PeriodIndexCompressedTests(unittest.TestCase):
    thread_id = "12345678-1234-5678-1234-567812345678"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.start = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.end = datetime(2026, 12, 2, tzinfo=timezone.utc)

    def tearDown(self):
        self.temp.cleanup()

    def content(self, events=1, filler=0):
        rows = [{"type": "session_meta", "payload": {
            "id": self.thread_id, "source": "cli", "agent_path": "/root"
        }}]
        rows.extend({"type": "irrelevant", "padding": "x" * 80} for _ in range(filler))
        for number in range(events):
            rows.append({"type": "response_item", "timestamp": "2026-12-01T%02d:00:00Z" % (12 + number), "payload": {"n": number}})
        return b"\n".join(json.dumps(row).encode("utf-8") for row in rows) + b"\n"

    def write_zst(self, path, data):
        path.write_bytes(compress(data))
        return path

    def index(self, paths, **kwargs):
        roots = kwargs.pop("roots", [])
        max_seconds = kwargs.pop("max_seconds", 10)
        return period_index.build_index(roots, paths, self.start, self.end, "UTC", set(),
                                        max_seconds=max_seconds, **kwargs)

    def test_plain_and_compressed_records_match_and_keep_source_path(self):
        rows = self.content(events=2).splitlines()
        data = b"\n".join([rows[0], b"{bad json"] + rows[1:]) + b"\n"
        plain = self.root / "rollout-a.jsonl"
        compressed = self.root / "rollout-b.jsonl.zst"
        plain.write_bytes(data)
        self.write_zst(compressed, data)

        plain_result = self.index([plain])
        zst_result = self.index([compressed])

        self.assertEqual(plain_result["parent_thread_count"], zst_result["parent_thread_count"])
        self.assertEqual(plain_result["threads"][0]["first_event_at"], zst_result["threads"][0]["first_event_at"])
        self.assertEqual(plain_result["threads"][0]["last_event_at"], zst_result["threads"][0]["last_event_at"])
        self.assertEqual(plain_result["coverage"]["issue_counts"], zst_result["coverage"]["issue_counts"])
        self.assertEqual(zst_result["threads"][0]["local_files"], [str(compressed)])
        self.assertEqual(zst_result["coverage"]["inventory"]["compressed_files_discovered"], 1)
        self.assertEqual(zst_result["coverage"]["inventory"]["jsonl_files_discovered"], 0)
        bad_row = next(row for row in zst_result["coverage"]["issue_samples"] if row["code"] == "malformed_record")
        self.assertEqual(bad_row["line"], 2)
        self.assertEqual(bad_row["path"], str(compressed))

    def test_zstd_command_decoder_is_used_without_standard_library(self):
        binary = zstd_binary()
        if not binary:
            self.skipTest("zstd 命令不可用，无法验证命令解压路径")
        path = self.write_zst(self.root / "rollout-command.jsonl.zst", self.content())
        with mock.patch.object(period_index, "_zstd", None), mock.patch.object(period_index, "_zstd_binary", return_value=binary):
            result = self.index([path])
        self.assertEqual(result["parent_thread_count"], 1)
        self.assertEqual(result["coverage"]["issue_counts"], {})

    def test_missing_decoders_report_gap_without_raising(self):
        path = self.root / "rollout-no-decoder.jsonl.zst"
        path.write_bytes(b"not opened")
        with mock.patch.object(period_index, "_zstd", None), mock.patch.object(period_index, "_zstd_binary", return_value=None):
            result = self.index([path])
        self.assertEqual(result["parent_thread_count"], 0)
        self.assertEqual(result["coverage"]["issue_counts"]["compressed_record_unreadable_no_decoder"], 1)
        self.assertEqual(result["coverage"]["issue_samples"][0]["path"], str(path))

    def test_corrupt_compressed_file_does_not_stop_other_files(self):
        bad = self.root / "rollout-bad.jsonl.zst"
        bad.write_bytes(b"not a zstd frame")
        good = self.root / "rollout-good.jsonl"
        good.write_bytes(self.content())
        result = self.index([bad, good])
        self.assertEqual(result["parent_thread_count"], 1)
        self.assertEqual(result["coverage"]["issue_counts"]["compressed_record_unreadable"], 1)

    def test_same_name_plain_file_wins(self):
        plain = self.root / "rollout-same.jsonl"
        compressed = self.root / "rollout-same.jsonl.zst"
        plain.write_bytes(self.content())
        self.write_zst(compressed, self.content())
        result = self.index([], roots=[self.root])
        counts = {}
        paths, rows = period_index.discover([self.root], [], period_index.Coverage(),
                                            period_index.Budget(10, 100000, 10, 100000), counts=counts)
        self.assertEqual(paths, [plain.absolute()])
        self.assertEqual(rows[0]["jsonl_files"], 1)
        self.assertEqual(rows[0]["compressed_files"], 1)
        self.assertEqual(counts["compressed_files_discovered"], 1)
        self.assertEqual(counts["compressed_files_selected"], 0)
        self.assertEqual(counts["jsonl_files_selected"], 1)
        coverage = period_index.Coverage()
        counts = {}
        selected, _ = period_index.discover([self.root], [], coverage,
                                            period_index.Budget(10, 100000, 10, 100000), counts=counts)
        self.assertEqual(coverage.counts["duplicate_compressed_copy_skipped"], 1)
        self.assertEqual(result["parent_thread_count"], 1)
        self.assertEqual(result["threads"][0]["local_files"], [str(plain)])
        self.assertEqual(result["coverage"]["inventory"]["jsonl_files_discovered"], 1)
        self.assertEqual(result["coverage"]["inventory"]["compressed_files_discovered"], 1)
        self.assertEqual(result["coverage"]["inventory"]["compressed_files_selected"], 0)

    def test_compressed_read_has_no_false_truncation_and_limits_use_expanded_bytes(self):
        data = self.content(events=4, filler=8)
        path = self.write_zst(self.root / "rollout-limits.jsonl.zst", data)
        complete = self.index([path], max_file_bytes=len(data) + 10, max_bytes=len(data) + 100)
        self.assertNotIn("file_truncated_during_scan", complete["coverage"]["issue_counts"])

        plain = self.root / "rollout-limits.jsonl"
        plain.write_bytes(data)
        sampled = self.index([path], max_file_bytes=180, max_bytes=len(data) + 100)
        plain_sampled = self.index([plain], max_file_bytes=180, max_bytes=len(data) + 100)
        self.assertEqual(sampled["coverage"]["issue_counts"].get("large_file_tail_sample_only"), 1)
        self.assertEqual(sampled["threads"][0]["first_event_at"], plain_sampled["threads"][0]["first_event_at"])
        self.assertEqual(sampled["threads"][0]["last_event_at"], plain_sampled["threads"][0]["last_event_at"])
        self.assertEqual(sampled["coverage"]["inventory"]["bytes_not_scanned_before_tail"],
                         plain_sampled["coverage"]["inventory"]["bytes_not_scanned_before_tail"])

        budgeted = self.index([path], max_file_bytes=len(data) + 10, max_bytes=100)
        self.assertIn("total_byte_budget_reached", budgeted["coverage"]["issue_counts"])
        self.assertLessEqual(budgeted["coverage"]["budgets"]["read_bytes"], 100)

    def test_decompression_budget_stops_without_temporary_file_or_index(self):
        header = self.content(events=1).splitlines()[0] + b"\n"
        path = self.write_zst(self.root / "rollout-bomb.jsonl.zst", header + b"x" * (64 * 1024 * 1024))
        with mock.patch.object(tempfile, "TemporaryFile", side_effect=AssertionError("temporary file created")):
            result = self.index([path], max_bytes=8 * 1024 * 1024, max_file_bytes=1024)
        self.assertEqual(result["parent_thread_count"], 0)
        self.assertIn("compressed_decompress_incomplete", result["coverage"]["issue_counts"])
        self.assertLessEqual(result["coverage"]["budgets"]["read_bytes"], 8 * 1024 * 1024)

    def test_decompression_time_budget_stops_without_index(self):
        path = self.write_zst(self.root / "rollout-time.jsonl.zst", self.content(events=1))
        ticks = iter([0, 0, 0, 100])
        with mock.patch.object(period_index.clock, "monotonic", side_effect=lambda: next(ticks, 100)):
            result = self.index([path], max_seconds=1)
        self.assertEqual(result["parent_thread_count"], 0)
        self.assertIn("compressed_decompress_incomplete", result["coverage"]["issue_counts"])

    def test_compressed_source_open_error_has_distinct_issue(self):
        path = self.root / "rollout-source.jsonl.zst"
        path.write_bytes(b"source exists")
        decoder = mock.Mock()
        decoder.open.side_effect = OSError("permission denied")
        with mock.patch.object(period_index, "_zstd", decoder):
            result = self.index([path])
        self.assertEqual(result["coverage"]["issue_counts"]["compressed_source_unreadable"], 1)

    def test_compressed_source_change_is_reported_and_indexed(self):
        path = self.write_zst(self.root / "rollout-changing.jsonl.zst", self.content())
        signatures = iter([(10, 20, 30), (11, 20, 30)])
        with mock.patch.object(period_index, "_stat_signature", side_effect=lambda unused: next(signatures)):
            result = self.index([path])
        self.assertEqual(result["parent_thread_count"], 1)
        self.assertIn("file_changed_during_scan", result["coverage"]["issue_counts"])


if __name__ == "__main__":
    unittest.main()
