#!/usr/bin/env python3
"""session-retro 测试：只用 tests/fixtures 里合成的会话样例，不碰任何真实会话。

运行：python3 -m unittest discover -s skills/session-retro/tests -v
"""

import argparse
import collections
import contextlib
import io
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
sys.path.insert(0, str(HERE.parent / "scripts"))

import session_retro as sr  # noqa: E402

# 假密钥在运行时拼出来，仓库里不出现像真密钥的字符串
FAKE = {
    "{{OPENAI_KEY}}": "sk-" + "proj-" + "Ab3Cd4" * 6,
    "{{GH_TOKEN}}": "gh" + "p_" + "a1B2c3D4" * 5,
}
WINDOW = ["--start", "2026-10-30", "--end", "2026-11-01", "--timezone", "Asia/Shanghai"]


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = sr.main(argv)
    return code, out.getvalue(), err.getvalue()


class FixtureCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="session-retro-test-"))
        cls.data = cls.tmp / "data"
        shutil.copytree(str(FIXTURES), str(cls.data))
        for path in cls.data.rglob("*.jsonl"):
            text = path.read_text(encoding="utf-8")
            for key, value in FAKE.items():
                text = text.replace(key, value)
            path.write_text(text, encoding="utf-8")
        old = next(cls.data.glob("codex/sessions/2026/09/01/*.jsonl"))
        stamp = 1756684800  # 2025-09-01，早于窗口
        os.utime(str(old), (stamp, stamp))
        cls.claude_root = str(cls.data / "claude" / "projects")
        cls.codex_root = str(cls.data / "codex" / "sessions")
        cls.rules = str(cls.data / "rules")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(str(cls.tmp), ignore_errors=True)

    def scan(self, *extra, name="out"):
        out = self.tmp / name
        argv = ["scan"] + WINDOW + ["--claude-root", self.claude_root, "--codex-root", self.codex_root,
                                    "--no-default-rules", "--rules", self.rules, "--out", str(out)] + list(extra)
        code, stdout, stderr = run_cli(argv)
        result = json.loads((out / "signals.json").read_text(encoding="utf-8"))
        markdown = (out / "signals.md").read_text(encoding="utf-8")
        return code, result, markdown

    def user_texts(self, result):
        return [item["text"] for item in result["signals"]["user_messages"]]


class ParseTests(FixtureCase):
    def test_claude_parsing_keeps_only_real_human_messages(self):
        path = next(Path(self.claude_root).glob("-Users-demo-proj-alpha/*0001.jsonl"))
        session = sr.parse_claude(path, sr.Counter())
        self.assertEqual(session["session_id"], "11111111-aaaa-4aaa-8aaa-000000000001")
        self.assertEqual(session["cwd"], "/Users/demo/proj-alpha")
        users = [e.text for e in session["events"] if e.kind == "user"]
        self.assertIn("帮我把报表脚本改成按周汇总", users)
        joined = "\n".join(users)
        self.assertNotIn("<command-name>", joined)          # 斜杠命令/isMeta
        self.assertNotIn("换一种搜法", joined)              # isSidechain 子代理
        self.assertNotIn("task-notification", joined)      # 非人类来源
        kinds = [e.kind for e in session["events"]]
        self.assertEqual(kinds.count("rejection"), 1)
        self.assertEqual(kinds.count("interrupt"), 1)
        rejection = next(e for e in session["events"] if e.kind == "rejection")
        self.assertEqual(rejection.reason, "别直接推 main，先开分支再提 PR")
        self.assertEqual(rejection.key, "Bash: git push origin")

    def test_codex_parsing_prefers_event_messages_and_reads_exit_codes(self):
        path = next(Path(self.codex_root).glob("2026/10/30/*c0de.jsonl"))
        coverage = sr.Counter()
        session = sr.parse_codex(path, coverage)
        self.assertEqual(session["session_id"], "019a0000-0000-7000-8000-00000000c0de")
        self.assertEqual(session["cwd"], "/Users/demo/proj-alpha")
        users = [e.text for e in session["events"] if e.kind == "user"]
        # response_item 与 event_msg 里同一句话只留一份；环境注入不算用户发言
        self.assertEqual(users.count("这次改动先别合并，定了：所有 PR 都由我来审"), 1)
        self.assertFalse(any("environment_context" in u for u in users))
        results = [e for e in session["events"] if e.kind == "tool_result"]
        self.assertEqual([e.ok for e in results], [False, False, False, False])  # JSON 包装 / Exit code / Process exited / apply_patch 失败
        self.assertEqual(results[0].key, "shell: pytest")
        self.assertEqual(results[2].key, "shell: pytest")                       # 去掉了 cd ... &&
        self.assertEqual(results[3].key, "apply_patch: report.py")
        self.assertEqual([e.kind for e in session["events"]].count("rejection"), 1)
        self.assertEqual(coverage["malformed_lines"], 1)

    def test_codex_new_format_filters_injections_and_reads_script_status(self):
        # 2026-11 本机实测的新版 Codex：没有 event_msg/user_message，用户的话混在大量注入里；
        # exec 工具输出首行是 Script completed / Script failed，没有退出码
        path = next((self.data / "codex_new").glob("*.jsonl"))
        session = sr.parse_codex(path, sr.Counter())
        users = [e.text for e in session["events"] if e.kind == "user"]
        self.assertEqual(users, ["不对，重来。以后都先给计划再动手", "定了，就按方案 B", "别动线上数据，先在副本上试"])
        results = [e.ok for e in session["events"] if e.kind == "tool_result"]
        self.assertEqual(results, [False, False, False, True, None])

    def test_codex_user_text_unit(self):
        self.assertEqual(sr.codex_user_text("<codex_delegation>\n  <source>x</source>\n不对</codex_delegation>"), "")
        self.assertEqual(sr.codex_user_text("<skill>\n以后都这样</skill>"), "")
        self.assertEqual(sr.codex_user_text("You are working inside Orca, a multi-agent IDE"), "")
        self.assertEqual(sr.codex_user_text("# Context from my IDE setup:\n\n## Open tabs:\n- a.py\n\n## My request for Codex:\n重来"), "重来")
        self.assertEqual(sr.codex_user_text("  不是这个意思，按表格来  "), "不是这个意思，按表格来")

    def test_codex_subagent_and_legacy_files(self):
        sub = next(Path(self.codex_root).glob("2026/10/30/*beef.jsonl"))
        self.assertTrue(sr.parse_codex(sub, sr.Counter())["subagent"])
        legacy = next(Path(self.codex_root).glob("2026/10/30/*legacy.jsonl"))
        session = sr.parse_codex(legacy, sr.Counter())
        self.assertEqual([e.text for e in session["events"] if e.kind == "user"], ["重来，按我给的表格格式输出"])

    def test_timestamps(self):
        self.assertEqual(sr.parse_ts("2026-10-30T02:00:05.120Z").microsecond, 120000)
        self.assertIsNotNone(sr.parse_ts("2026-10-30T02:00:05.123456789Z"))
        self.assertIsNone(sr.parse_ts("昨天"))


class SignalTests(unittest.TestCase):
    def check(self, text, tags, strength=None):
        got_tags, got_strength, _ = sr.classify_user_text(text)
        self.assertEqual(got_tags, tags, text)
        if strength:
            self.assertEqual(got_strength, strength, text)

    def test_corrections(self):
        self.check("不对，我说的是按周汇总", ["纠正"], "强")
        self.check("重来", ["纠正"], "强")
        self.check("你又忘了跑测试", ["纠正"], "强")
        self.check("That's not what I asked for", ["纠正"], "强")
        self.check("别动 config 文件", ["纠正"], "弱")
        self.check("不是这个文件", ["纠正"], "弱")

    def test_decisions(self):
        self.check("定了，就用方案二", ["决定"], "强")
        self.check("以后都先出提案再改", ["决定"], "强")
        self.check("From now on, always ask first", ["决定"], "强")
        self.check("选 B", ["决定"], "弱")

    def test_false_positive_guards(self):
        self.check("特别好，就这样", [])
        self.check("不错", [])
        self.check("这里的「不对」两个字只是在引用原文", [])
        self.check("帮我查一下 ```git revert``` 怎么用", [])
        self.check("帮我写一份周报，重点讲本周进展和下周计划，篇幅控制在一页以内，别太长", [])

    def test_both_tags(self):
        tags, strength, keywords = sr.classify_user_text("不对。以后不要直接推 main")
        self.assertEqual(tags, ["纠正", "决定"])
        self.assertIn("以后不要", keywords)


class ScanTests(FixtureCase):
    def test_end_to_end_signals(self):
        code, result, markdown = self.scan()
        self.assertEqual(code, 3)  # 样例里故意放了一行坏 JSON，覆盖状态应如实标为 partial
        self.assertEqual(result["coverage_status"], "partial")
        texts = self.user_texts(result)
        self.assertEqual(len(texts), 7, texts)
        joined = "\n".join(texts)
        for unwanted in ("窗口之前的旧消息", "九月的旧会话", "子代理里的话", "换一种搜法", "特别好", "不错", "引用文档原文"):
            self.assertNotIn(unwanted, joined)
        cov = result["coverage"]
        self.assertEqual(cov["files_skipped_older_than_window"], 1)
        self.assertEqual(cov["subagent_sessions_skipped"], 1)
        rejections = result["signals"]["rejections"]
        self.assertEqual(sorted(r["kind"] for r in rejections), ["中断", "中断", "拒绝", "拒绝"])
        failures = {f["key"]: f for f in result["signals"]["repeated_failures"]}
        self.assertEqual(set(failures), {"Bash: npm test", "shell: pytest"})
        self.assertTrue(failures["Bash: npm test"]["resolved"])
        self.assertFalse(failures["shell: pytest"]["resolved"])
        self.assertEqual(failures["shell: pytest"]["count"], 3)
        self.assertIn("## 三、同一操作连续失败（2 组）", markdown)

    def test_citations_have_file_line_and_local_time(self):
        _, result, _ = self.scan()
        first = next(s for s in result["signals"]["user_messages"] if s["text"].startswith("不对，我说的是"))
        cite = first["citation"]
        self.assertTrue(cite["file"].endswith("11111111-aaaa-4aaa-8aaa-000000000001.jsonl"))
        self.assertEqual(cite["line"], 11)
        self.assertEqual(cite["time"], "2026-10-30 10:02")  # UTC 02:02 → 北京时间 10:02
        self.assertEqual(first["prev_assistant"], "好的，我把它改成按月汇总，然后直接推送到 main。")
        codex = next(s for s in result["signals"]["user_messages"] if s["source"] == "codex" and "PR" in s["text"])
        self.assertIn("rollout-2026-10-30T14-00-00-019a0000-0000-7000-8000-00000000c0de.jsonl", codex["citation"]["file"])

    def test_dedup_resumed_session_and_repeated_complaint(self):
        _, result, markdown = self.scan()
        same = [s for s in result["signals"]["user_messages"] if s["text"].startswith("不对，我说的是按周汇总")]
        self.assertEqual(len(same), 1)                        # 续接会话复制的同 uuid 消息被去掉
        self.assertEqual(len(same[0]["repeats"]), 1)          # 第二天又说一遍，合并成「重复 1 次」
        self.assertEqual(same[0]["repeats"][0]["time"], "2026-10-31 11:00")
        self.assertEqual(result["coverage"]["duplicate_messages_removed"], 1)
        self.assertEqual(result["coverage"]["repeated_messages_merged"], 1)
        self.assertIn("同样的话又说了 1 次", markdown)

    def test_project_filter_and_exclude(self):
        _, result, _ = self.scan("--project", "proj-beta", name="beta")
        self.assertEqual(self.user_texts(result), ["重来，表头要用中文"])
        _, result, _ = self.scan("--source", "codex", "--exclude-session", "019a0000-0000-7000-8000-00000000c0de", name="codex")
        self.assertEqual(self.user_texts(result), ["重来，按我给的表格格式输出"])
        # 第 6 轮审查 MS182-P1-05：被排除的会话在窗口里有消息的日子记下来，这几天不算盖住
        self.assertTrue(result["excluded_days"])
        manifest = json.loads((self.tmp / "codex" / sr.COMPLETE_NAME).read_text(encoding="utf-8"))
        self.assertEqual(manifest["excluded_days"], result["excluded_days"])
        self.assertEqual(manifest["generated_at"], result["generated_at"])
        self.assertEqual(manifest["scan_started_at"], result["scan_started_at"])
        self.assertLessEqual(result["scan_started_at"], result["generated_at"])
        self.assertEqual(manifest["filters"]["timezone"], "Asia/Shanghai")

    def test_existing_rules_are_flagged(self):
        _, result, markdown = self.scan()
        first = next(s for s in result["signals"]["user_messages"] if s["text"].startswith("不对，我说的是"))
        self.assertTrue(first["rule_matches"])
        self.assertEqual(first["rule_matches"][0]["line"], 4)
        self.assertIn("确认统计口径", first["rule_matches"][0]["text"])
        self.assertIn("现有规则", markdown)

    def test_refuses_output_inside_git_repo(self):
        repo = self.tmp / "repo"
        (repo / ".git").mkdir(parents=True)
        argv = ["scan"] + WINDOW + ["--claude-root", self.claude_root, "--codex-root", self.codex_root,
                                    "--no-default-rules", "--out", str(repo / "out")]
        code, _, err = run_cli(argv)
        self.assertEqual(code, 2)
        self.assertIn("拒绝写入", err)
        self.assertFalse((repo / "out").exists())

    def test_default_out_does_not_overwrite_previous_scan(self):
        # 盲测 E2（2026-11-27）实际踩到：同一窗口不带 --out 再跑一次，覆盖了上次复盘的 signals.*
        home = self.tmp / "home"
        home.mkdir()
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = str(home)
        try:
            argv = ["scan"] + WINDOW + ["--claude-root", self.claude_root, "--codex-root", self.codex_root, "--no-default-rules"]
            run_cli(argv)
            first = home / "session-retro" / "2026-10-30_2026-11-01" / "signals.json"
            first.write_text("上次的结果", encoding="utf-8")
            _, _, err = run_cli(argv)
            self.assertEqual(first.read_text(encoding="utf-8"), "上次的结果")
            self.assertTrue((home / "session-retro" / "2026-10-30_2026-11-01-2" / "signals.json").exists())
            self.assertIn("已存在", err)
            # 别的扫描正占着 -3（目录已建、还没写结果），这次跳到 -4，不碰 -3
            busy = home / "session-retro" / "2026-10-30_2026-11-01-3"
            busy.mkdir()
            run_cli(argv)
            self.assertEqual(list(busy.iterdir()), [])
            fourth = home / "session-retro" / "2026-10-30_2026-11-01-4"
            self.assertTrue((fourth / "signals.json").exists())
            self.assertEqual(sorted(p.name for p in fourth.iterdir()), ["complete.json", "signals.json", "signals.md"])
        finally:
            if old_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = old_home

    def test_reserve_out_dir_is_exclusive(self):
        # 两个扫描同时预留同一个窗口：建目录是原子的，各拿到不同的目录
        base = self.tmp / "retro" / "2026-10-30_2026-11-01"
        first = sr.reserve_out_dir(base)
        second = sr.reserve_out_dir(base)
        self.assertEqual(first, base)
        self.assertEqual(second.name, "2026-10-30_2026-11-01-2")

    def test_refuses_default_out_inside_git_repo_without_creating_dirs(self):
        home = self.tmp / "repohome"
        (home / ".git").mkdir(parents=True)
        old_home = os.environ.get("HOME")
        os.environ["HOME"] = str(home)
        try:
            argv = ["scan"] + WINDOW + ["--claude-root", self.claude_root, "--codex-root", self.codex_root, "--no-default-rules"]
            code, _, err = run_cli(argv)
            self.assertEqual(code, 2)
            self.assertIn("拒绝写入", err)
            self.assertFalse((home / "session-retro").exists())
        finally:
            if old_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = old_home

    def test_output_files_are_private(self):
        self.scan(name="perm")
        mode = os.stat(str(self.tmp / "perm" / "signals.json")).st_mode & 0o777
        self.assertEqual(mode, 0o600)


class SinceLastTests(unittest.TestCase):
    """「上次复盘以来」只认写完了的结果，按覆盖区间找缺口（my-skills#182 第 3、5 轮审查 MS182-P1-05、P1-07、P2-09）。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.today = sr.date(2026, 12, 2)

    def tearDown(self):
        self.temp.cleanup()

    def make(self, name, status="complete_for_found_files", md=True, manifest=True, projects=(), window=None,
             started=None, generated=None, excluded=(), timezone="Asia/Shanghai", roots=()):
        """照扫描的写法造一个输出目录：两份结果，最后写完整性清单。默认在窗口结束后才开始扫描（每天都过完了）。"""
        out = self.root / name
        out.mkdir()
        days = re.search(r"(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})", name).groups()
        start_day, end_day = window or [sr.date.fromisoformat(part) for part in days]
        if status is not None:
            (out / "signals.json").write_text(json.dumps({"coverage_status": status, "name": name}), encoding="utf-8")
        if md:
            (out / "signals.md").write_text("# signals %s\n" % name, encoding="utf-8")
        if manifest:
            started = started or "%sT00:30:00+08:00" % end_day.isoformat()
            sr.write_complete_manifest(out, start_day, end_day, sr.scan_filters("all", list(projects), timezone, roots),
                                       status, started, generated or started, list(excluded))
        return out

    def start(self, suffix="", projects=(), timezone="Asia/Shanghai", roots=()):
        return sr.since_last_start(self.root, suffix, self.today, sr.scan_filters("all", list(projects), timezone, roots))

    # 第 6 轮审查 MS182-P1-05：日期区间被盖住，不等于那天的数据都扫到了
    def test_day_still_running_when_a_complete_retro_was_generated_is_not_covered(self):
        self.make("2026-11-21_2026-11-29", started="2026-11-28T15:00:00+08:00")
        start, reason = self.start()
        self.assertEqual(start, sr.date(2026, 11, 28))
        self.assertIn("还没过完", reason)

    def test_old_complete_then_later_partial_while_files_kept_growing(self):
        # 完整复盘在 11-27 白天生成：11-27 当天后来追加的消息它没看到，后来的 partial 也没补上
        self.make("2026-11-21_2026-11-28", started="2026-11-27T10:00:00+08:00")
        self.make("2026-11-24_2026-12-01", status="partial", started="2026-12-01T09:00:00+08:00")
        self.assertEqual(self.start()[0], sr.date(2026, 11, 27))

    def test_scan_that_crossed_midnight_does_not_cover_the_day_it_started_on(self):
        # 第 7 轮审查 MS182-P1-05：11-27 23:50 开始读、11-28 00:05 写完。开始读之后 11-27 还可能追加消息，
        # 生成时间已经是 11-28，但 11-27 不能算盖住
        self.make("2026-11-21_2026-11-28", started="2026-11-27T23:50:00+08:00", generated="2026-11-28T00:05:00+08:00")
        start, reason = self.start()
        self.assertEqual(start, sr.date(2026, 11, 27))
        self.assertIn("开始扫描时这天还没过完", reason)

    def test_days_with_excluded_sessions_are_not_covered(self):
        self.make("2026-11-21_2026-11-28", excluded=["2026-11-24"])
        start, reason = self.start()
        self.assertEqual(start, sr.date(2026, 11, 24))
        self.assertIn("排除", reason)

    def test_source_root_that_appeared_since_breaks_the_chain(self):
        self.make("2026-11-21_2026-11-28", roots=["/x/claude"])
        self.assertEqual(self.start(roots=["/x/claude"])[0], sr.date(2026, 11, 28))
        start, reason = self.start(roots=["/x/claude", "/x/codex"])
        self.assertEqual(start, sr.date(2026, 11, 26))
        self.assertIn("来源目录", reason)

    def test_timezone_must_match(self):
        self.make("2026-11-21_2026-11-28")
        start, reason = self.start(timezone="UTC")
        self.assertEqual(start, sr.date(2026, 11, 26))
        self.assertIn("时区", reason)

    def test_malformed_manifest_is_skipped_not_fatal(self):
        # 第 6 轮审查 MS182-P2-12：合法 JSON、结构不对的清单跳过，不让 --since-last 整体退出
        self.make("2026-11-21_2026-11-28")
        for number, broken in enumerate(({"files": []}, {"window": []}, {"scan_started_at": 5}, {"scan_started_at": None}, {"excluded_days": "x"}, []), 2):
            out = self.make("2026-11-28_2026-12-01-%d" % number)
            manifest = json.loads((out / sr.COMPLETE_NAME).read_text(encoding="utf-8"))
            if isinstance(broken, dict):
                manifest.update(broken)
            else:
                manifest = broken
            (out / sr.COMPLETE_NAME).write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(self.start()[0], sr.date(2026, 11, 28))

    def test_no_previous_retro_uses_last_seven_days(self):
        start, reason = self.start()
        self.assertEqual(start, sr.date(2026, 11, 26))
        self.assertIn("没有找到", reason)

    def test_failed_scan_leftovers_do_not_advance_window(self):
        self.make("2026-11-21_2026-11-28")
        (self.root / "2026-11-28_2026-12-01").mkdir()  # 扫描中途失败留下的空目录
        self.make("2026-11-28_2026-12-01-2", md=False, manifest=False)  # 写了一半：只有 signals.json
        self.make("2026-11-28_2026-12-01-3", status=None, manifest=False)  # 只有 signals.md
        self.make("2026-11-28_2026-12-01-4", manifest=False)  # 两份都在，但清单没写上
        start, reason = self.start()
        self.assertEqual(start, sr.date(2026, 11, 28))
        self.assertIn("2026-11-21_2026-11-28", reason)

    def test_results_that_do_not_match_the_manifest_do_not_count(self):
        self.make("2026-11-21_2026-11-28")
        empty_md = self.make("2026-11-28_2026-12-01")
        (empty_md / "signals.md").write_text("", encoding="utf-8")  # JSON 完整、Markdown 为空
        cut_md = self.make("2026-11-28_2026-12-01-2")
        (cut_md / "signals.md").write_text("# sig", encoding="utf-8")  # Markdown 只写了一部分
        mixed = self.make("2026-11-28_2026-12-01-3")
        (mixed / "signals.json").write_text(json.dumps({"coverage_status": "partial"}), encoding="utf-8")  # 新 JSON + 旧 Markdown
        self.assertEqual(self.start()[0], sr.date(2026, 11, 28))

    def test_interrupted_scan_into_existing_out_dir_does_not_advance(self):
        # 用 --out 覆盖一个原来有效的目录，写 Markdown 时中断：旧清单还在，但摘要对不上，不再算数
        self.make("2026-11-21_2026-11-28")
        out = self.make("2026-11-28_2026-12-01")
        real_write = sr.write_private

        def failing(path, text):
            if Path(path).name == "signals.md":
                raise OSError("disk full")
            real_write(path, text)

        args = sr.build_parser().parse_args(
            ["scan", "--start", "2026-11-28", "--end", "2026-12-01", "--out", str(out), "--allow-in-repo",
             "--claude-root", str(self.root / "none"), "--codex-root", str(self.root / "none"), "--no-default-rules"])
        with unittest.mock.patch.object(sr, "write_private", failing), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(OSError):
                sr.cmd_scan(args)
        self.assertEqual(self.start()[0], sr.date(2026, 11, 28))
        self.assertNotIn("disk", (out / "signals.md").read_text(encoding="utf-8"))  # 旧 Markdown 没被写成半份

    def test_numbered_rerun_with_full_results_counts(self):
        self.make("2026-11-21_2026-11-28")
        self.make("2026-11-28_2026-12-01-2")
        self.assertEqual(self.start()[0], sr.date(2026, 12, 1))

    def test_partial_coverage_rescans_from_its_start(self):
        self.make("2026-11-21_2026-11-28", status="partial")
        start, reason = self.start()
        self.assertEqual(start, sr.date(2026, 11, 21))
        self.assertIn("缺口", reason)

    def test_later_complete_retro_does_not_hide_an_uncovered_partial(self):
        # 同一结束日：后一次完整复盘开始得更晚，11-21 到 11-27 仍没盖住
        self.make("2026-11-21_2026-12-01", status="partial")
        self.make("2026-11-28_2026-12-01")
        self.assertEqual(self.start()[0], sr.date(2026, 11, 21))

    def test_partial_before_a_later_complete_retro_with_another_end_day(self):
        self.make("2026-11-21_2026-11-28", status="partial")
        self.make("2026-11-28_2026-12-01")
        self.assertEqual(self.start()[0], sr.date(2026, 11, 21))

    def test_partial_fully_covered_by_a_complete_retro_is_closed(self):
        self.make("2026-11-21_2026-11-25", status="partial")
        self.make("2026-11-20_2026-12-01")
        self.assertEqual(self.start()[0], sr.date(2026, 12, 1))
        self.make("2026-11-28_2026-12-01-2", status="partial")  # 同一结束日、开始更晚的 partial 也被盖住
        self.assertEqual(self.start()[0], sr.date(2026, 12, 1))

    def test_only_the_uncovered_part_of_a_partial_is_rescanned(self):
        self.make("2026-11-21_2026-11-28")
        self.make("2026-11-24_2026-12-01", status="partial")
        start, reason = self.start()
        self.assertEqual(start, sr.date(2026, 11, 28))
        self.assertIn("2026-11-24_2026-12-01", reason)

    def test_older_than_thirty_days_falls_back(self):
        self.make("2026-10-01_2026-10-08")
        start, reason = self.start()
        self.assertEqual(start, sr.date(2026, 11, 26))
        self.assertIn("30 天", reason)

    def test_retro_that_ran_today_resumes_today(self):
        self.make("2026-11-26_2026-12-03")  # 结束日是不含的明天
        self.assertEqual(self.start()[0], self.today)

    def test_project_retros_are_kept_apart(self):
        self.make("2026-11-21_2026-11-28")
        self.make("2026-11-25_2026-11-30_招生", projects=("招生",))
        self.make("baseline-2026-11-13_2026-11-30")
        self.assertEqual(self.start()[0], sr.date(2026, 11, 28))
        self.assertEqual(self.start("_招生", ("招生",))[0], sr.date(2026, 11, 30))

    def test_projects_with_the_same_suffix_are_kept_apart(self):
        # --project "team/a" 和 --project "team-a" 目录后缀都是 _team-a，靠清单里的原始筛选条件分开
        self.assertEqual(sr.project_suffix(["team/a"]), sr.project_suffix(["team-a"]))
        self.make("2026-11-25_2026-11-30_team-a", projects=("team/a",))
        self.assertEqual(self.start("_team-a", ("team-a",))[0], sr.date(2026, 11, 26))
        self.assertEqual(self.start("_team-a", ("team/a",))[0], sr.date(2026, 11, 30))

    def test_source_filter_must_match(self):
        out = self.root / "2026-11-25_2026-11-30"
        out.mkdir()
        (out / "signals.json").write_text("{}", encoding="utf-8")
        (out / "signals.md").write_text("x", encoding="utf-8")
        sr.write_complete_manifest(out, sr.date(2026, 11, 25), sr.date(2026, 11, 30),
                                   sr.scan_filters("claude", [], "Asia/Shanghai", ()), "complete_for_found_files",
                                   "2026-11-30T01:00:00+08:00", "2026-11-30T01:00:00+08:00", [])
        self.assertEqual(self.start()[0], sr.date(2026, 11, 26))

    def test_cli_scan_writes_manifest_and_since_last_resumes_from_it(self):
        home = self.root / "home"
        (home / "session-retro").mkdir(parents=True)
        argv = ["scan", "--start", "2026-10-28", "--end", "2026-10-30", "--timezone", "Asia/Shanghai",
                "--claude-root", str(self.root / "none"), "--codex-root", str(self.root / "none"), "--no-default-rules"]
        with unittest.mock.patch.object(sr.Path, "home", return_value=home), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            sr.cmd_scan(sr.build_parser().parse_args(argv))
        out = home / "session-retro" / "2026-10-28_2026-10-30"
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["complete.json", "signals.json", "signals.md"])
        args = sr.build_parser().parse_args(["scan", "--since-last", "--timezone", "Asia/Shanghai"])
        with unittest.mock.patch.object(sr.Path, "home", return_value=home), \
                unittest.mock.patch.object(sr, "datetime") as fake_dt, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            fake_dt.now.return_value = datetime(2026, 11, 2, 9, 0)
            fake_dt.combine = datetime.combine
            fake_dt.fromisoformat = datetime.fromisoformat
            _, _, start_day, _ = sr.resolve_window(args, sr.ZoneInfo("Asia/Shanghai"), [])
        self.assertEqual(start_day, sr.date(2026, 10, 30))
        self.assertIn("窗口：从上次复盘", err.getvalue())
        explicit = sr.build_parser().parse_args(
            ["scan", "--since-last", "--start", "2026-10-01", "--end", "2026-10-02", "--timezone", "Asia/Shanghai"])
        self.assertEqual(sr.resolve_window(explicit, sr.ZoneInfo("Asia/Shanghai"), [])[2], sr.date(2026, 10, 1))

    # my-skills#191 第 4 轮 MS191-P1-04：上次扫描读完、写结果时来源目录被换掉（路径不变），清单里记的是快照时那个目录的
    # 身份；下次 --since-last 现在这个目录的身份对不上，不能接着它往后扫
    def test_since_last_does_not_resume_from_a_retro_whose_root_was_replaced(self):
        home, claude = self.root / "home", self.root / "claude"
        (home / "session-retro").mkdir(parents=True)
        claude.mkdir()
        argv = ["scan", "--start", "2026-10-28", "--end", "2026-10-30", "--timezone", "Asia/Shanghai", "--source", "claude",
                "--claude-root", str(claude), "--no-default-rules"]
        real_write, swapped = sr.write_private, []
        def write_private(path, text):
            if Path(path).name == "signals.md" and not swapped:  # 结尾核对已过，写结果文件的途中
                swapped.append(True)
                claude.rename(self.root / "claude-old")
                claude.mkdir()
            return real_write(path, text)
        with unittest.mock.patch.object(sr.Path, "home", return_value=home), \
                unittest.mock.patch.object(sr, "write_private", write_private), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sr.cmd_scan(sr.build_parser().parse_args(argv)), 0)
        self.assertTrue(swapped)
        out = home / "session-retro" / "2026-10-28_2026-10-30"
        manifest = json.loads((out / sr.COMPLETE_NAME).read_text(encoding="utf-8"))
        self.assertEqual(manifest["coverage_status"], "complete_for_found_files")
        args = sr.build_parser().parse_args(["scan", "--since-last", "--timezone", "Asia/Shanghai", "--source", "claude",
                                             "--claude-root", str(claude)])
        with unittest.mock.patch.object(sr.Path, "home", return_value=home), \
                unittest.mock.patch.object(sr, "datetime") as fake_dt, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            fake_dt.now.return_value = datetime(2026, 11, 2, 9, 0)
            fake_dt.combine = datetime.combine
            fake_dt.fromisoformat = datetime.fromisoformat
            _, _, start_day, _ = sr.resolve_window(args, sr.ZoneInfo("Asia/Shanghai"), [str(claude.resolve())])
        self.assertIn("不能接上", err.getvalue())
        self.assertEqual(start_day, sr.date(2026, 10, 27))  # 最近 7 天，不是从上次的结束日 10-30 接上

    # 第 8 轮审查 MS182-P1-05：窗口接续、实际读取、完整性清单要用同一份来源目录快照
    def scan_with_hook(self, hook_on):
        """claude 目录一开始就有，codex 目录在 hook_on 指定的时刻才出现（里面有一份窗口内的会话）。"""
        home, claude, codex = self.root / "home", self.root / "claude", self.root / "codex"
        claude.mkdir()
        (home / "session-retro").mkdir(parents=True)

        def appear():
            (codex / "2026" / "10" / "29").mkdir(parents=True)
            (codex / "2026" / "10" / "29" / "rollout-2026-10-29T10-00-00-x.jsonl").write_text("{}\n", encoding="utf-8")

        original = getattr(sr, hook_on) if hook_on != "Scanner.run" else sr.Scanner.run
        def hooked(*a, **k):
            if hook_on == "discover":
                found = original(*a, **k)  # 扫描已经在读文件，这时目录才出现
                appear()
                return found
            appear()
            return original(*a, **k)
        target = (sr.Scanner, "run") if hook_on == "Scanner.run" else (sr, hook_on)
        argv = ["scan", "--start", "2026-10-28", "--end", "2026-10-30", "--timezone", "Asia/Shanghai",
                "--claude-root", str(claude), "--codex-root", str(codex), "--no-default-rules"]
        with unittest.mock.patch.object(sr.Path, "home", return_value=home), unittest.mock.patch.object(*target, hooked), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            sr.cmd_scan(sr.build_parser().parse_args(argv))
        out = home / "session-retro" / "2026-10-28_2026-10-30"
        return out, json.loads((out / sr.COMPLETE_NAME).read_text(encoding="utf-8")), \
            json.loads((out / "signals.json").read_text(encoding="utf-8")), str(claude.resolve()), str(codex.resolve())

    def test_root_that_appears_after_the_snapshot_is_neither_read_nor_claimed(self):
        for hook_on in ("resolve_window", "Scanner.run", "discover"):  # 定完窗口后、开始扫描前、扫描途中
            with self.subTest(hook_on=hook_on):
                self.setUp()
                try:
                    out, manifest, result, claude, codex = self.scan_with_hook(hook_on)
                    self.assertEqual(manifest["filters"]["roots"], [claude])
                    self.assertEqual(result["coverage"].get("files_found", 0), 0)  # 新目录里的会话这次没读
                    self.assertEqual(manifest["coverage_status"], "complete_for_found_files")
                    # 下一次扫描看到两个目录，身份和这份清单对不上，不能接着它往后扫
                    retros, mismatched = sr.find_retros(out.parent, "", sr.scan_filters("all", [], "Asia/Shanghai", [claude, codex]))
                    self.assertEqual((retros, mismatched), ([], 1))
                    self.assertEqual(len(sr.find_retros(out.parent, "", sr.scan_filters("all", [], "Asia/Shanghai", [claude]))[0]), 1)
                finally:
                    self.tearDown()

    # 第 9 轮审查 MS182-P1-05：目录树遍历里的错（子目录途中被删、没权限）和根目录途中被换掉，都要算缺口
    def scan_trees(self, patches=()):
        home, claude, codex = self.root / "home", self.root / "claude", self.root / "codex"
        (home / "session-retro").mkdir(parents=True)
        (claude / "proj").mkdir(parents=True)
        (claude / "proj" / "a.jsonl").write_text("", encoding="utf-8")
        for day in ("28", "29"):
            folder = codex / "2026" / "10" / day
            folder.mkdir(parents=True)
            (folder / ("rollout-2026-10-%sT10-00-00-x.jsonl" % day)).write_text("", encoding="utf-8")
        argv = ["scan", "--start", "2026-10-28", "--end", "2026-10-30", "--timezone", "Asia/Shanghai",
                "--claude-root", str(claude), "--codex-root", str(codex), "--no-default-rules"]
        with contextlib.ExitStack() as stack:
            stack.enter_context(unittest.mock.patch.object(sr.Path, "home", return_value=home))
            for target, name, value in patches:
                stack.enter_context(unittest.mock.patch.object(target, name, value))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            code = sr.cmd_scan(sr.build_parser().parse_args(argv))
        out = home / "session-retro" / "2026-10-28_2026-10-30"
        return (code, json.loads((out / "signals.json").read_text(encoding="utf-8")),
                json.loads((out / sr.COMPLETE_NAME).read_text(encoding="utf-8")), (out / "signals.md").read_text(encoding="utf-8"))

    def test_codex_subdir_removed_while_walking_makes_scan_partial(self):
        real_list = sr._list_dir
        def list_dir(path, coverage, *a, **k):
            listed = real_list(path, coverage, *a, **k)
            if Path(path).name == "10" and listed and "29" in listed[0]:
                shutil.rmtree(str(Path(path) / "29"))  # 上一层已经列出 29，还没进去
            return listed
        code, result, manifest, markdown = self.scan_trees([(sr, "_list_dir", list_dir)])
        self.assertEqual(code, 3)
        self.assertEqual((result["coverage_status"], manifest["coverage_status"]), ("partial", "partial"))
        self.assertTrue(any(x.endswith("29") for x in result["coverage"]["dirs_unreadable"]), result["coverage"])
        self.assertIn("目录读不了", markdown)

    def test_subdir_recreated_at_the_same_path_mid_walk_makes_scan_partial(self):
        # my-skills#191 审查 MS182-P1-05：上一层列出子目录之后、进去之前，它被删掉又在原路径重建，读到的已经不是
        # 列出时那个目录，原来的记录没读到，不能算完整
        real_list = sr._list_dir
        def list_dir(path, coverage, *a, **k):
            listed = real_list(path, coverage, *a, **k)
            if Path(path).name == "10" and listed and "29" in listed[0]:
                day = Path(path) / "29"
                day.rename(Path(path) / "29-old")
                day.mkdir()
                shutil.copy(str(Path(path) / "29-old" / "rollout-2026-10-29T10-00-00-x.jsonl"), str(day))
            return listed
        code, result, manifest, markdown = self.scan_trees([(sr, "_list_dir", list_dir)])
        self.assertEqual(code, 3)
        self.assertEqual((result["coverage_status"], manifest["coverage_status"]), ("partial", "partial"))
        self.assertTrue(any(x.endswith("29") for x in result["coverage"]["dirs_unreadable"]), result["coverage"])
        self.assertIn("目录读不了", markdown)

    @staticmethod
    def swap_dir(path, keep_files=True):
        """把目录改名移走，在原路径新建一个同名目录（keep_files 时放回同名文件）：新目录能正常读，但已经不是原来那个"""
        path = Path(path)
        old = path.with_name(path.name + "-old")
        path.rename(old)
        path.mkdir()
        if keep_files:
            for item in old.iterdir():
                shutil.copy(str(item), str(path))

    @staticmethod
    def restore_dir(path):
        """swap_dir 的反向：删掉替代目录，把原目录改回原路径（ABA 里的第二个 A）"""
        path = Path(path)
        shutil.rmtree(str(path))
        path.with_name(path.name + "-old").rename(path)

    def target_dir(self, target):
        return self.root / "claude" / "proj" if target == "proj" else self.root / "codex" / "2026" / "10" / "29"

    # my-skills#191 第 2 轮审查 MS182-P1-05 窗口 A：列出子目录后、取它的身份之前被换掉，取到的是新目录的身份，
    # 不能拿它当基准；Claude 的项目目录、Codex 的日期目录都要认出来
    def test_subdir_swapped_between_listing_and_identity_makes_scan_partial(self):
        for target in ("proj", "29"):
            with self.subTest(target=target):
                self.tearDown(); self.setUp()
                real_lstat, done = os.lstat, []
                def lstat(path, *a, **k):
                    if Path(path).name == target and not done:
                        done.append(path)
                        self.swap_dir(self.target_dir(target))
                    return real_lstat(path, *a, **k)
                code, result, manifest, _ = self.scan_trees([(sr.os, "lstat", lstat)])
                self.assertTrue(done)
                self.assertEqual((code, manifest["coverage_status"]), (3, "partial"))
                self.assertIn(target, [Path(x).name for x in result["coverage"]["dirs_unreadable"]], result["coverage"])

    # my-skills#191 第 4 轮 MS191-P1-03 路径 B：列目录时条目还是文件，lstat 时已经换成了目录，不能当文件放过、也不进入
    def test_entry_that_turns_into_a_dir_between_listing_and_lstat_makes_scan_partial(self):
        real_list, real_lstat, done = sr._list_dir, os.lstat, []
        def list_dir(path, coverage, *a, **k):
            if Path(path).name == "claude" and not done:
                (Path(path) / "late").write_text("", encoding="utf-8")  # 列目录时是普通文件
            return real_list(path, coverage, *a, **k)
        def lstat(path, *a, **k):
            if str(path) == "late" and k.get("dir_fd") is not None and not done:
                done.append(path)
                late = self.root / "claude" / "late"
                late.unlink()
                late.mkdir()
                (late / "b.jsonl").write_text("", encoding="utf-8")
            return real_lstat(path, *a, **k)
        code, result, manifest, _ = self.scan_trees([(sr, "_list_dir", list_dir), (sr.os, "lstat", lstat)])
        self.assertTrue(done)
        self.assertEqual((code, manifest["coverage_status"]), (3, "partial"))
        self.assertIn("late", [Path(x).name for x in result["coverage"]["dirs_unreadable"]], result["coverage"])

    # MS191-P1-03 路径 A：子目录在另一个文件系统上（挂载点，或被换成别的文件系统上 inode 恰好相同的目录），设备号和
    # 上一层不同。列目录读到的 inode 认不准它，不能因为后面固定目录时设备号、inode 都对得上就当成列出时那个
    def test_subdir_on_another_device_is_not_accepted(self):
        for target in ("proj", "29"):
            with self.subTest(target=target):
                self.tearDown(); self.setUp()
                real_lstat, real_fstat, seen = os.lstat, os.fstat, {}
                def other_device(st):
                    if "ino" not in seen:
                        seen["ino"] = real_lstat(str(self.target_dir(target))).st_ino
                    if st.st_ino != seen["ino"]:
                        return st
                    seen["hit"] = True
                    fields = list(st[:10])
                    fields[2] = st.st_dev + 1
                    return os.stat_result(fields)
                code, result, manifest, _ = self.scan_trees([
                    (sr.os, "lstat", lambda path, *a, **k: other_device(real_lstat(path, *a, **k))),
                    (sr.os, "fstat", lambda fd: other_device(real_fstat(fd)))])
                self.assertTrue(seen.get("hit"))
                self.assertEqual((code, manifest["coverage_status"]), (3, "partial"))
                self.assertIn(target, [Path(x).name for x in result["coverage"]["dirs_unreadable"]], result["coverage"])

    # MS191-P2-06：目录已经固定下来之后，路径被换走又换回（ABA），文件要从固定的那个目录打开，读到的是原来的内容
    def test_file_is_opened_from_the_pinned_dir_not_the_path(self):
        folder = self.root / "pinned"
        folder.mkdir()
        (folder / "a.jsonl").write_bytes(b"A\n")
        st = os.stat(str(folder))
        real_fstat, done = os.fstat, []
        def fstat(fd):
            result = real_fstat(fd)
            if not done:  # 固定目录、核对完身份之后，按名字打开文件之前
                done.append(True)
                self.swap_dir(folder, keep_files=False)
                (folder / "a.jsonl").write_bytes(b"B\n")
            return result
        coverage = {}
        with unittest.mock.patch.object(sr.os, "fstat", fstat):
            with sr.open_pinned(sr.Found("claude", folder / "a.jsonl", (st.st_dev, st.st_ino)), coverage) as opener:
                self.restore_dir(folder)  # 换回原来那个
                with opener() as handle:
                    content = handle.read()
        self.assertTrue(done)
        self.assertEqual(content, b"A\n")
        self.assertEqual(coverage, {})

    # MS191-P2-05：直接放在来源根目录下的会话文件，根目录没有快照身份时（skill-evolution）也要带上固定目录的身份，
    # 不能退回按路径读
    def test_files_directly_under_a_root_carry_the_pinned_root_identity(self):
        codex = self.root / "codex"
        codex.mkdir()
        (codex / "rollout-2026-10-29T10-00-00-x.jsonl").write_text("", encoding="utf-8")
        args = argparse.Namespace(source="codex", claude_root=[], codex_root=[str(codex)])
        coverage = collections.Counter(roots_missing=[])
        start = datetime(2026, 10, 28, tzinfo=timezone.utc)
        found = sr.discover(args, start, start + timedelta(days=3), coverage)
        st = os.stat(str(codex))
        self.assertEqual([item[1].name for item in found], ["rollout-2026-10-29T10-00-00-x.jsonl"])
        self.assertEqual(found[0].dir_id, (st.st_dev, st.st_ino))

    # 第 2、3 轮审查 MS182-P1-05 窗口 B 和 ABA：列完目录之后、读文件之前，目录被换掉（B），读完又换回原来那个（A）。
    # 读完再看路径，身份和列出时一样，认不出读的是 B；要先固定目录、从它里面打开文件
    def test_dir_swapped_and_restored_around_reading_is_not_accepted(self):
        for target, parser in (("proj", "parse_claude"), ("29", "parse_codex")):
            for restore in (False, True):
                with self.subTest(target=target, restore=restore):
                    self.tearDown(); self.setUp()
                    real_discover, real_parse, swapped = sr.discover, getattr(sr, parser), []
                    def discover(*a, **k):
                        found = real_discover(*a, **k)
                        self.swap_dir(self.target_dir(target))
                        swapped.append(True)
                        return found
                    def parse(path, coverage, *a, **k):
                        try:
                            return real_parse(path, coverage, *a, **k)
                        finally:
                            if restore and swapped and Path(path).parent.name == target:
                                swapped.clear()
                                self.restore_dir(self.target_dir(target))
                    code, result, manifest, _ = self.scan_trees([(sr, "discover", discover), (sr, parser, parse)])
                    self.assertEqual((code, manifest["coverage_status"]), (3, "partial"))
                    self.assertIn(target, [Path(x).name for x in result["coverage"]["dirs_unreadable"]], result["coverage"])

    # 第 3 轮审查后同类：列目录时也一样，被换成文件更少的目录（B），列完又换回 A，A 里多出来的文件不能悄悄漏掉
    def test_dir_swapped_and_restored_around_listing_is_not_accepted(self):
        for target in ("proj", "29"):
            with self.subTest(target=target):
                self.tearDown(); self.setUp()
                real_list = sr._list_dir
                def list_dir(path, coverage, *a, **k):
                    if Path(path).name != target:
                        return real_list(path, coverage, *a, **k)
                    self.swap_dir(path, keep_files=False)
                    try:
                        return real_list(path, coverage, *a, **k)
                    finally:
                        self.restore_dir(path)
                code, result, manifest, _ = self.scan_trees([(sr, "_list_dir", list_dir)])
                self.assertEqual((code, manifest["coverage_status"]), (3, "partial"))
                self.assertIn(target, [Path(x).name for x in result["coverage"]["dirs_unreadable"]], result["coverage"])

    # 同类：来源根目录列的时候被换成空目录、列完又换回（ABA），扫描前后比根目录身份都对得上，不能一个文件没找到还算完整；
    # 列根目录时用快照记下的身份核对
    def test_root_swapped_and_restored_around_listing_is_not_accepted(self):
        for target in ("claude", "codex"):
            with self.subTest(target=target):
                self.tearDown(); self.setUp()
                real_list, done = sr._list_dir, []
                def list_dir(path, coverage, *a, **k):
                    if Path(path).name != target or done:
                        return real_list(path, coverage, *a, **k)
                    done.append(path)
                    self.swap_dir(path, keep_files=False)
                    try:
                        return real_list(path, coverage, *a, **k)
                    finally:
                        self.restore_dir(path)
                code, result, manifest, _ = self.scan_trees([(sr, "_list_dir", list_dir)])
                self.assertTrue(done)
                self.assertEqual((code, manifest["coverage_status"]), (3, "partial"))
                self.assertIn(target, [Path(x).name for x in result["coverage"]["dirs_unreadable"]], result["coverage"])

    def test_unreadable_dirs_make_scan_partial(self):
        locked = [self.root / "codex" / "2026" / "10" / "29", self.root / "claude" / "proj"]
        real_discover = sr.discover
        def discover(*a, **k):
            for path in locked:
                path.chmod(0)
            try:
                return real_discover(*a, **k)
            finally:
                for path in locked:
                    path.chmod(0o700)
        code, result, manifest, _ = self.scan_trees([(sr, "discover", discover)])
        self.assertEqual(code, 3)
        self.assertEqual(manifest["coverage_status"], "partial")
        self.assertEqual(len(result["coverage"]["dirs_unreadable"]), 2, result["coverage"])

    def test_root_recreated_at_the_same_path_mid_scan_makes_scan_partial(self):
        real_discover = sr.discover
        def discover(*a, **k):
            claude = self.root / "claude"
            claude.rename(self.root / "claude-old")
            claude.mkdir()  # 同一路径，已经不是快照时那个目录
            return real_discover(*a, **k)
        code, result, manifest, markdown = self.scan_trees([(sr, "discover", discover)])
        self.assertEqual(code, 3)
        self.assertEqual(manifest["coverage_status"], "partial")
        self.assertEqual(len(result["coverage"]["roots_changed"]), 1)
        self.assertIn("扫描途中被换掉", markdown)

    def test_root_replaced_after_all_reads_still_makes_scan_partial(self):
        # 读的途中被换掉，固定目录后再读会认出来（记 dirs_unreadable）；文件全读完才被换掉，读到的都对，
        # 但这条路径已不是快照和清单里记的那个目录，下次 --since-last 接不上，仍算 partial（扫描结尾那次核对兜的就是这种）
        real_run = sr.Scanner.run
        def run(scanner):
            result = real_run(scanner)
            claude = self.root / "claude"
            claude.rename(self.root / "claude-old")
            claude.mkdir()
            return result
        code, result, manifest, markdown = self.scan_trees([(sr.Scanner, "run", run)])
        self.assertEqual(code, 3)
        self.assertEqual(manifest["coverage_status"], "partial")
        self.assertEqual(len(result["coverage"]["roots_changed"]), 1)
        self.assertNotIn("dirs_unreadable", result["coverage"])
        self.assertIn("扫描途中被换掉", markdown)

    # 第 10 轮审查 MS182-P1-05：条目已经列出，判断它是不是目录时出错，或判断前就没了，不能悄悄当成「不是目录」
    def entry_patch(self, behave):
        real_scandir = os.scandir

        class Entry(object):
            def __init__(self, entry):
                self.entry, self.name, self.path = entry, entry.name, entry.path

            def is_dir(self, follow_symlinks=True):
                return behave(self) if self.name in ("proj", "29") else self.entry.is_dir(follow_symlinks=follow_symlinks)

            def inode(self):
                return self.entry.inode()

        @contextlib.contextmanager
        def scandir(path):  # 列目录用的是固定下来的目录描述符
            with real_scandir(path) as entries:
                yield [Entry(entry) for entry in entries]
        return [(sr.os, "scandir", scandir)]

    def test_entry_type_check_error_makes_scan_partial(self):
        def behave(entry):
            raise PermissionError(13, "Permission denied", entry.path)
        code, result, manifest, _ = self.scan_trees(self.entry_patch(behave))
        self.assertEqual((code, manifest["coverage_status"]), (3, "partial"))
        self.assertEqual(sorted(Path(x).name for x in result["coverage"]["dirs_unreadable"]), ["29", "proj"])

    def test_entry_gone_before_type_check_makes_scan_partial(self):
        def behave(entry):
            shutil.rmtree(str(self.target_dir(entry.name)))  # 列目录用的是目录描述符，entry.path 只是名字
            return False  # DirEntry.is_dir 遇到 FileNotFoundError 就返回 False
        code, result, manifest, _ = self.scan_trees(self.entry_patch(behave))
        self.assertEqual((code, manifest["coverage_status"]), (3, "partial"))
        self.assertEqual(sorted(Path(x).name for x in result["coverage"]["dirs_unreadable"]), ["29", "proj"])

    def test_snapshot_takes_path_and_identity_from_one_stat(self):
        root = self.root / "claude"
        root.mkdir()
        args = sr.build_parser().parse_args(["scan", "--source", "claude", "--claude-root", str(root)])
        args.claude_root, args.codex_root = sr.default_roots(args)
        calls = []
        real_stat = os.stat
        def counting_stat(path, *a, **k):
            calls.append(str(path))
            return real_stat(path, *a, **k)
        with unittest.mock.patch.object(sr.os, "stat", counting_stat):
            claude, codex, identities, skipped = sr.snapshot_roots(args)
        self.assertEqual((claude, codex), ([str(root.resolve())], []))
        self.assertEqual(calls, [str(root.resolve())])  # 是不是目录和身份出自同一次 stat
        st = os.stat(str(root))
        self.assertEqual(identities, {str(root.resolve()): (st.st_dev, st.st_ino)})
        self.assertEqual(skipped, {"absent": [], "unreadable": [], "not_dir": []})

    # 第 11 轮审查 MS182-P1-05：快照阶段没纳入的来源，每个都要有原因；读不了的算缺口，不是目录的直接报错
    def test_root_that_cannot_be_stat_at_snapshot_makes_scan_partial(self):
        claude = str((self.root / "claude").resolve())
        real_stat = os.stat
        def stat(path, *a, **k):
            if str(path) == claude:
                raise PermissionError(13, "Permission denied", str(path))
            return real_stat(path, *a, **k)
        code, result, manifest, markdown = self.scan_trees([(sr.os, "stat", stat)])
        self.assertEqual((code, manifest["coverage_status"]), (3, "partial"))
        self.assertIn(Path(claude).name, [Path(x).name for x in result["coverage"]["dirs_unreadable"]])
        self.assertNotIn(claude, manifest["filters"]["roots"])
        self.assertIn("目录读不了", markdown)

    def test_absent_root_is_noted_but_not_a_gap(self):
        home, claude = self.root / "home", self.root / "claude"
        claude.mkdir()
        (home / "session-retro").mkdir(parents=True)
        argv = ["scan", "--start", "2026-10-28", "--end", "2026-10-30", "--timezone", "Asia/Shanghai",
                "--claude-root", str(claude), "--codex-root", str(self.root / "no-codex"), "--no-default-rules"]
        with unittest.mock.patch.object(sr.Path, "home", return_value=home), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = sr.cmd_scan(sr.build_parser().parse_args(argv))
        out = home / "session-retro" / "2026-10-28_2026-10-30"
        result = json.loads((out / "signals.json").read_text(encoding="utf-8"))
        self.assertEqual((code, result["coverage_status"]), (0, "complete_for_found_files"))
        self.assertEqual([Path(x).name for x in result["coverage"]["roots_absent"]], ["no-codex"])
        self.assertIn("来源目录不存在（没纳入）", (out / "signals.md").read_text(encoding="utf-8"))

    def test_root_under_a_plain_file_is_a_config_error(self):
        # my-skills#191 审查 MS191-P1-01：上级路径是文件（stat 报 NotADirectoryError）是路径配置坏了，不是「没用过」，
        # 和来源路径本身是文件一样按配置错误退出，不能当成正常缺失、写出完整清单
        home, claude, codex_home = self.root / "home", self.root / "claude", self.root / "codex-home"
        claude.mkdir()
        codex_home.write_text("x", encoding="utf-8")
        (home / "session-retro").mkdir(parents=True)
        argv = ["scan", "--start", "2026-10-28", "--end", "2026-10-30", "--timezone", "Asia/Shanghai",
                "--claude-root", str(claude), "--codex-root", str(codex_home / "sessions"), "--no-default-rules"]
        with unittest.mock.patch.object(sr.Path, "home", return_value=home), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            code = sr.cmd_scan(sr.build_parser().parse_args(argv))
        self.assertEqual(code, 2)
        self.assertIn("来源路径不是目录", err.getvalue())
        self.assertEqual(list((home / "session-retro").iterdir()), [])

    def test_root_that_is_not_a_directory_is_a_config_error(self):
        home, claude, codex = self.root / "home", self.root / "claude", self.root / "codex-file"
        claude.mkdir()
        codex.write_text("x", encoding="utf-8")
        (home / "session-retro").mkdir(parents=True)
        argv = ["scan", "--start", "2026-10-28", "--end", "2026-10-30", "--timezone", "Asia/Shanghai",
                "--claude-root", str(claude), "--codex-root", str(codex), "--no-default-rules"]
        with unittest.mock.patch.object(sr.Path, "home", return_value=home), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            code = sr.cmd_scan(sr.build_parser().parse_args(argv))
        self.assertEqual(code, 2)
        self.assertIn("来源路径不是目录", err.getvalue())
        self.assertEqual(list((home / "session-retro").iterdir()), [])

    def test_untouched_trees_stay_complete(self):
        code, result, manifest, _ = self.scan_trees()
        self.assertEqual((code, manifest["coverage_status"]), (0, "complete_for_found_files"))
        self.assertNotIn("dirs_unreadable", result["coverage"])
        self.assertEqual(result["coverage"]["files_found"], 3)

    def test_root_in_snapshot_that_vanishes_mid_scan_makes_the_scan_partial(self):
        home, claude = self.root / "home", self.root / "claude"
        claude.mkdir()
        (home / "session-retro").mkdir(parents=True)
        original = sr.discover
        def vanish(*a, **k):
            claude.rmdir()
            return original(*a, **k)
        argv = ["scan", "--start", "2026-10-28", "--end", "2026-10-30", "--timezone", "Asia/Shanghai",
                "--source", "claude", "--claude-root", str(claude), "--no-default-rules"]
        with unittest.mock.patch.object(sr.Path, "home", return_value=home), unittest.mock.patch.object(sr, "discover", vanish), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = sr.cmd_scan(sr.build_parser().parse_args(argv))
        out = home / "session-retro" / "2026-10-28_2026-10-30"
        self.assertEqual(code, 3)
        self.assertEqual(json.loads((out / "signals.json").read_text(encoding="utf-8"))["coverage_status"], "partial")
        self.assertEqual(json.loads((out / sr.COMPLETE_NAME).read_text(encoding="utf-8"))["coverage_status"], "partial")


class RedactionTests(FixtureCase):
    def test_no_secrets_in_any_output(self):
        _, result, markdown = self.scan(name="redact")
        dumped = json.dumps(result, ensure_ascii=False) + markdown
        for secret in FAKE.values():
            self.assertNotIn(secret, dumped)
        self.assertNotIn("demo.user@example.com", dumped)
        self.assertNotIn("13812345678", dumped)
        self.assertIn("OPENAI_API_KEY=[已脱敏]", dumped)
        self.assertIn("[已脱敏:邮箱]", dumped)
        # 出处路径不能被误脱敏
        self.assertIn("rollout-2026-10-30T14-00-00-019a0000-0000-7000-8000-00000000c0de.jsonl", dumped)

    def test_redact_patterns(self):
        samples = {
            "Authorization: Bearer abcdefghijklmnop1234567890": "abcdefghijklmnop1234567890",
            "aws AKIA" + "ABCDEFGHIJKLMNOP": "AKIAABCDEFGHIJKLMNOP",
            "jwt eyJ" + "hbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJlMTIz": "eyJhbGciOiJIUzI1NiJ9",
            "url https://x.example/cb?token=" + "abc123secret&x=1": "abc123secret",
            "git https://bob:" + "hunter2pass@github.com/x.git": "hunter2pass",
            "数据库密码是" + "Pa55word!": "Pa55word!",
            "opaque " + "Qw3rTy" * 8: "Qw3rTy" * 8,
            "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----": "MIIabc",
        }
        for raw, secret in samples.items():
            self.assertNotIn(secret, sr.redact(raw), raw)
        # 不该被误伤的：git 提交号、UUID、普通路径
        keep = "commit 3f2a9c1e4b5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f uuid 11111111-aaaa-4aaa-8aaa-000000000001 /Users/demo/proj-alpha/docs/LESSONS.md"
        self.assertEqual(sr.redact(keep), keep)

    def test_context_command_is_redacted(self):
        path = next((self.data / "codex" / "sessions").glob("2026/10/30/*c0de.jsonl"))
        code, out, _ = run_cli(["context", str(path), "--line", "17", "--before", "2", "--after", "0"])
        self.assertEqual(code, 0)
        self.assertIn("还是不对", out)
        self.assertIn("←", out)
        self.assertNotIn(FAKE["{{GH_TOKEN}}"], out)


class MatchTests(FixtureCase):
    def test_match_flags_existing_and_new(self):
        code, out, _ = run_cli(["match", "--no-default-rules", "--rules", self.rules,
                                "--text", "改代码前先确认统计口径，再动手",
                                "--text", "生成飞书文档前先问清受众"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        existing, new = data["results"]
        self.assertEqual(existing["matches"][0]["level"], "很可能已有")
        self.assertEqual(new["matches"], [])


class OriginTests(FixtureCase):
    """取常浩原话的四个过滤漏洞（my-skills#135）。样例按 2026-11-13～11-26 本机真实记录的结构改写，内容已换成演示文字。"""

    def gamma(self, name):
        return next(Path(self.data / "claude_origin" / "projects" / "-Users-demo-proj-gamma").glob("*%s.jsonl" % name))

    def scan_origin(self, name, *extra):
        out = self.tmp / name
        argv = ["scan"] + WINDOW + ["--claude-root", str(self.data / "claude_origin" / "projects"),
                                    "--codex-root", str(self.data / "codex_exec"),
                                    "--no-default-rules", "--rules", self.rules, "--out", str(out)] + list(extra)
        run_cli(argv)
        result = json.loads((out / "signals.json").read_text(encoding="utf-8"))
        return result, (out / "signals.md").read_text(encoding="utf-8")

    def users(self, name):
        coverage = sr.Counter()
        session = sr.parse_claude(self.gamma(name), coverage)
        return [(e.text, e.channel) for e in session["events"] if e.kind == "user"], coverage

    def test_bug1_reminder_first_block_is_kept(self):
        # 真实样本：origin.kind=human，首块是「Linked sessions now」提醒，第二块是常浩打的「装并重启」一类短话
        users, _ = self.users("0001")
        self.assertEqual(users[0], ("合并", "input"))
        self.assertNotIn("system-reminder", "".join(t for t, _ in users))

    def test_bug2_records_without_origin_are_not_human(self):
        # 真实样本：side-session 首条任务（turnOrigin=host_synthetic）、Hermes 派单（entrypoint=sdk-cli）都没有 origin
        users, coverage = self.users("0001")
        joined = "\n".join(t for t, _ in users)
        self.assertNotIn("Background (from the session", joined)
        self.assertNotIn("Hermes 派来干活", joined)
        self.assertGreaterEqual(coverage["non_human_messages_skipped"], 2)

    def test_bug3_agent_hud_replies_kept_relays_dropped(self):
        # 真实样本：驿窗侧栏回「合并」（pluginPrompt.text）；同一路里的 ChatGPT 审核意见 / 思维评审回信回送、
        # 接力出错通知、别的 agent 经驿窗发来的消息要排除
        users, coverage = self.users("0001")
        self.assertIn(("合并", "agent-hud"), users)
        joined = "\n".join(t for t, _ in users)
        for unwanted in ("审核意见", "思维评审回信", "出错", "Agent HUD · 来自", "The agent-hud plugin sent"):
            self.assertNotIn(unwanted, joined)
        self.assertEqual(coverage["agent_hud_relays_skipped"], 4)

    def test_bug4_codex_exec_is_dispatch_not_user(self):
        # 真实记录里 Codex 的「用户消息」全来自 originator=codex_exec 的派单
        path = next((self.data / "codex_exec").glob("*.jsonl"))
        coverage = sr.Counter()
        session = sr.parse_codex(path, coverage)
        self.assertTrue(session["dispatched"])
        self.assertEqual([e for e in session["events"] if e.kind == "user"], [])
        self.assertEqual(coverage["dispatch_messages_skipped"], 1)
        self.assertEqual([e.ok for e in session["events"] if e.kind == "tool_result"], [False])  # 工具失败照常统计

    def test_fork_copies_counted_once_across_files(self):
        result, _ = self.scan_origin("fork")
        self.assertEqual(result["coverage"]["duplicate_messages_removed"], 1)
        merge = next(s for s in result["signals"]["repeats"]["short_messages"] if s["text"] == "合并")
        self.assertEqual(merge["count"], 5)  # 输入框 4（含「合并。」）+ 驿窗 1，分叉副本不算

    def test_repeat_signal_and_buttons(self):
        result, markdown = self.scan_origin("repeat")
        rep = result["signals"]["repeats"]
        merge = rep["short_messages"][0]
        self.assertEqual((merge["id"], merge["text"]), ("S1", "合并"))
        self.assertEqual(merge["channels"], {"输入框": 4, "驿窗侧栏": 1})
        self.assertEqual(merge["equal_button"], 2)       # 两次都紧跟在给了「合并」按钮的 wrap_up 之后
        self.assertEqual(merge["equal_recommended"], 1)  # 只有第一次「合并」是第一个按钮（推荐）
        self.assertEqual(merge["sessions"], 2)
        self.assertEqual(len(rep["long_paragraphs"]), 1)
        self.assertEqual(rep["long_paragraphs"][0]["count"], 3)
        self.assertIn("AGENTS.md 的工程流程", rep["long_paragraphs"][0]["text"])
        self.assertIn("## 四、重复（短话 1 组，长段 1 段）", markdown)
        self.assertIn("等于按钮 2、等于推荐 1", markdown)
        # 派单和 side-session 任务里的「不对 / 以后都」不再混进纠正信号
        texts = "\n".join(s["text"] for s in result["signals"]["user_messages"])
        self.assertNotIn("以后都", texts)

    def test_short_min_sets_repeat_threshold(self):
        # 盲测 E2 的执行者为了看长尾，另写包装脚本把门槛从 5 改成 2；改成参数
        result, markdown = self.scan_origin("short-min-6", "--short-min", "6")
        rep = result["signals"]["repeats"]
        self.assertEqual(rep["short_min"], 6)
        self.assertEqual(rep["short_messages"], [])  # 「合并」只有 5 次，不够 6
        self.assertIn("出现 ≥ 6 次的列出", markdown)
        low, _ = self.scan_origin("short-min-5", "--short-min", "5")
        self.assertEqual([(x["text"], x["count"]) for x in low["signals"]["repeats"]["short_messages"]], [("合并", 5)])  # 门槛含等于
        self.assertEqual(low["signals"]["repeats"]["short_messages_total"], rep["short_messages_total"])  # 门槛只管列哪些，不改总数
        code, _, err = run_cli(["scan"] + WINDOW + ["--short-min", "0", "--out", str(self.tmp / "bad")])
        self.assertEqual(code, 2)
        self.assertIn("--short-min", err)

    def test_loose_count_goes_to_one_group_only(self):
        # 第 6 轮审查 P2-11：两组全窗口次数相同时，隔开写的次数只归一组，分不出来就谁也不归
        shorts = [{"id": "S1", "text": "合并", "count": 40, "channels": {"输入框": 40}},
                  {"id": "S2", "text": "继续", "count": 40, "channels": {"输入框": 30, "驿窗侧栏": 10}}]
        seen, problems = sr.check_proposal("- 你回「合并」放行 40 次（输入框 40），后面说到「继续」另算\n", shorts)
        self.assertEqual((seen, problems), (["S1"], []))
        seen, problems = sr.check_proposal("- 一周里 40 次回「继续」，和「合并」不是一回事\n", shorts)
        self.assertEqual(seen, ["S2"])
        self.assertEqual([p["id"] for p in problems], ["S2"])
        self.assertEqual(sr.check_proposal("- 「合并」放40次放「继续」\n", shorts), ([], []))
        # 紧跟写法认过的位置不再分给别的组
        self.assertEqual(sr.check_proposal("- 先说「继续」，再说「合并」40 次（输入框 40）\n", shorts), (["S1"], []))
        # 第 7 轮审查 MS182-P2-11：次数夹在两个名字中间时不按远近归。写在名字前面的次数不跨逗号；两组都在同一分句、分不出来的
        # 谁也不归；所有被认作名字两边的引号（含 ASCII 双引号、『』）都是边界
        for quote in ("「」", '""', "『』"):
            left, right = quote
            other = "- %s继续%s重复发生 40 次，另提%s合并%s\n" % (left, right, left, right)
            seen, problems = sr.check_proposal(other, shorts)
            self.assertEqual((seen, [p["id"] for p in problems]), (["S2"], ["S2"]), quote)
            both = "- %s继续%s重复发生 40 次又提%s合并%s\n" % (left, right, left, right)
            self.assertEqual(sr.check_proposal(both, shorts), ([], []), quote)
            later = "- 先说%s继续%s，再讲很久以后 40 次（输入框 40）回%s合并%s\n" % (left, right, left, right)
            self.assertEqual(sr.check_proposal(later, shorts), (["S1"], []), quote)
            # 前一个名字往后找次数，碰到下一个带引号的名字就停：40 次只归紧挨着它的「继续」
            stop = "- %s合并%s那周和%s继续%s一起 40 次\n" % (left, right, left, right)
            self.assertEqual(sr.check_proposal(stop, shorts)[0], ["S2"], quote)

    def test_check_proposal_split(self):
        # 盲测 E2 三轮都卡在「合并」次数没带来源拆分；改成机检。样例的写法取自前几轮真实提案
        self.scan_origin("check")
        out = self.tmp / "check"
        cases = {
            "good": ("| 合并类 | S1「合并」5（输入框 4、驿窗侧栏 1） |\n- 后面再提「合并」5 次不用再拆\n", 0, []),
            "bare": ("| 合并 | 合并 5、Merge 2 等，共 7 |\n", 1, ["第 1 行 S1：第一次写全窗口次数没带来源拆分"]),
            "wrong": ("- S1「合并」5 次（输入框 3、驿窗侧栏 2）\n", 1, ["来源拆分和 signals 对不上"]),
            "paren": ("- S1「合并」5 次（2 次等于推荐）\n", 1, ["第一次写全窗口次数没带来源拆分"]),
            # ChatGPT 审查 P2-01：会话数、项目数不是次数
            "sessions": ("- 「合并」在 5 个会话里反复出现\n- 「合并」覆盖 5 个会话\n- 「合并」5 个项目\n", 0, []),
            # P2-02：同一来源写两次、来源名认不出，都要报
            "dup": ("- S1「合并」5 次（输入框 4、驿窗侧栏 1、输入框 4）\n", 1, ["「输入框」写了两次"]),
            "unknown": ("- S1「合并」5 次（输入框 4、侧栏 1）\n", 1, ["认不出的部分「侧栏 1」"]),
            "total": ("- 「合并」共 5 次（输入框 4、驿窗侧栏 1）\n", 0, []),
            # ChatGPT 审查第 2 轮 P2-01：消息数、带空格的百分号也不是次数
            "units": ("- 「合并」5 条消息\n- 「合并」5 %\n- 合并 5 个会话\n", 0, []),
            "forms": ("- 「合并」：5（输入框 4、驿窗侧栏 1）\n- 「合并」合计 5 次\n- 合并 5（输入框 4、驿窗侧栏 1）\n", 0, []),
            # P2-02：一个合法来源都没有的「侧栏 1」，第一次出现和后面再出现都要报
            "pure-unknown-first": ("- S1「合并」5 次（侧栏 5）\n", 1, ["认不出的来源「侧栏 5」"]),
            "pure-unknown-later": ("- S1「合并」5 次（输入框 4、驿窗侧栏 1）\n- 再说一次「合并」5 次（侧栏 5）\n", 1, ["认不出的来源「侧栏 5」"]),
            # 第 3 轮 P2-01：「次」后面跟别的计量也不是全窗口次数；半角括号的拆分照样认
            "freq": ("- 「合并」5次以上\n- 「合并」5次/周\n", 0, []),
            "half-paren": ("- 合并 5 (输入框 4, 驿窗侧栏 1)\n", 0, []),
            "half-paren-wrong": ("- 合并 5 (输入框 3, 驿窗侧栏 2)\n", 1, ["来源拆分和 signals 对不上"]),
            # 第 3 轮 P2-07：没收录的叫法在后面再提时也报；按项目拆、数字对不上的说明不报
            "unlisted-later": ("- S1「合并」5 次（输入框 4、驿窗侧栏 1）\n- 「合并」5 次（ChatGPT 3、网页端 2）\n- 「合并」5 次（浏览器 5）\n", 1,
                               ["认不出的来源「ChatGPT 3、网页端 2」", "认不出的来源「浏览器 5」"]),
            "not-source": ("- S1「合并」5 次（输入框 4、驿窗侧栏 1）\n- 「合并」5 次（proj-gamma 5）\n- 「合并」5 次（输入法 2）\n- 「合并」5 次（插件 2）\n", 0, []),
            "note-paren": ("- S1「合并」5 次（输入框 4、驿窗侧栏 1）\n- 「合并」5 次（等于推荐 1）\n", 0, []),
            "segment": ("- 「合并」段1 2 次、段2 3 次\n- 这组 5% 不算次数\n", 0, []),
            # 第 9 轮盲测 E2：对话回复把名字和次数隔开写（「你回「合并」放行，共 5 次」「5 次替 AI 回「合并」」），也算第一次写全窗口次数
            "loose-after": ("- 你回「合并」放行，共 5 次，都是点头\n", 1, ["第 1 行 S1：第一次写全窗口次数没带来源拆分"]),
            "loose-before": ("- 一周里 5 次替 AI 回「合并」\n", 1, ["第 1 行 S1：第一次写全窗口次数没带来源拆分"]),
            "loose-good": ("- 你回「合并」放行，共 5 次（输入框 4、驿窗侧栏 1）\n- 你又回「合并」放行，共 5 次\n", 0, []),
            "loose-wrong": ("- 你回「合并」放行，共 5 次（输入框 3、驿窗侧栏 2）\n", 1, ["来源拆分和 signals 对不上"]),
            # 紧跟在别的引号名字后面的次数归那个名字（「合」5 次、「合并」5 次 两组次数恰好相同时不串）
            "loose-neighbour": ("- S1「合并」5 次（输入框 4、驿窗侧栏 1）、S9「别组」5 次（驿窗侧栏 5）、S1「合并」再提\n", 0, []),
            # 第 11 轮审查 MS182-P2-14：隔开写的次数也不跨英文句号认领；缩写里的点不算句号
            "loose-period": ("- 「合并」. 另一项工作共 5 次\n", 0, []),
            "loose-period-before": ("- 另一项工作 5 次. 「合并」放行\n", 0, []),
            "loose-abbr": ("- 你回「合并」放行 e.g. 共 5 次\n", 1, ["第 1 行 S1：第一次写全窗口次数没带来源拆分"]),
            "loose-not-total": ("- 「合并」那天回了 2 次\n- 「合并」里等于推荐 5 次\n- 「合并」很常见。另一件事做了 5 次\n- 「合并」在 5 个会话里\n", 0, []),
        }
        for name, (body, want, needles) in cases.items():
            path = out / ("提案-%s.md" % name)
            path.write_text(body, encoding="utf-8")
            code, stdout, _ = run_cli(["check", str(path)])
            self.assertEqual(code, want, (name, stdout))
            for needle in needles:
                self.assertIn(needle, stdout)
            if want:
                self.assertIn("应写成：「合并」5 次（输入框 4、驿窗侧栏 1）", stdout)
        # 盲测 E2 复测：D 类漏了「落点」、合组只写了等于按钮
        d_text = ("### D1 合并 · 多次\n- 重复信号：S1「合并」5 次（输入框 4、驿窗侧栏 1），等于按钮 2、等于推荐 1\n"
                  "- 常浩在替 AI 做什么：点头\n- 建议做法：〔改规则〕\n- 落点：工程流程\n- 怎么量：下期次数\n\n"
                  "### D2 继续 · 多次\n- 重复信号：S6、S14 合计 7 次，等于按钮 0\n- 常浩在替 AI 做什么：喊醒\n"
                  "- 建议做法：〔做成钩子或定时任务〕\n- 怎么量：下期次数\n\n"
                  "### D3 搬运 · 单次\n- 重复信号：L1 3 条消息、3 个会话\n- 常浩在替 AI 做什么：搬运\n"
                  "- 建议做法：〔做成 skill〕\n- 落点：my-skills\n- 怎么量：下期 L 组\n\n"
                  # 第 2 轮 P2-05：只有关键词没有数字；没列编号
                  "### D4 放行 · 多次\n- 重复信号：S3「都按推荐」5 次（输入框 4、驿窗侧栏 1），等于按钮、等于推荐\n"
                  "- 常浩在替 AI 做什么：点头\n- 建议做法：〔改规则〕\n- 落点：全局指令\n- 怎么量：下期次数\n\n"
                  "### D6 开工 · 多次\n- 重复信号：1 组合计 5 次，等于按钮 2、等于推荐 1\n  - S1「合并」5 次（输入框 4、驿窗侧栏 1）\n"
                  "- 常浩在替 AI 做什么：点头\n- 建议做法：〔改规则〕\n- 落点：全局指令\n- 怎么量：下期次数\n\n"
                  "### D7 示例 · 多次\n- 重复信号：\n  - S1「合并」5 次（输入框 4、驿窗侧栏 1），等于按钮 2、等于推荐 1\n  - 落点：这里只是子项说明\n"
                  "- 常浩在替 AI 做什么：点头\n- 建议做法：〔改规则〕\n- 怎么量：下期次数\n\n"
                  "### D5 交接 · 多次\n- 重复信号：3 组合计 9 次，等于按钮 2、等于推荐 2\n"
                  "- 常浩在替 AI 做什么：点头\n- 建议做法：〔改规则〕\n- 落点：全局指令\n- 怎么量：下期次数\n\n## 已覆盖\n- 无\n")
        path = out / "提案-d.md"
        path.write_text(d_text, encoding="utf-8")
        code, stdout, _ = run_cli(["check", str(path)])
        self.assertEqual(code, 1, stdout)
        self.assertIn("D2：缺「落点」", stdout)
        self.assertIn("D2：重复信号没写「等于推荐」几次", stdout)
        self.assertIn("D4：重复信号没写「等于按钮」「等于推荐」几次", stdout)
        self.assertIn("D5：重复信号没列 S / L 编号", stdout)
        self.assertNotIn("D1：", stdout)
        self.assertNotIn("D6：", stdout)  # 编号写在子项里也算列了
        self.assertIn("D7：缺「落点」", stdout)  # 第 3 轮 P2-06：子项里的「落点」不算主字段
        self.assertNotIn("D3：", stdout)  # L 组没有按钮数据，不要求
        code, _, err = run_cli(["check", str(self.tmp / "nowhere" / "提案.md")])
        self.assertEqual(code, 2)

    def test_group_total_must_add_up(self):
        # 第 22 轮盲测 E2：合组「合计 155 次」而列出的各组相加是 154，check 原先不核加法
        def short(id_, count, button, rec):
            return {"id": id_, "text": id_, "count": count, "equal_button": button, "equal_recommended": rec, "channels": {}}
        shorts = [short("S1", 87, 82, 82), short("S7", 12, 0, 0), short("S21", 6, 6, 6), short("S27", 5, 5, 4), short("S9", 9, 1, 1)]
        def check(signal):
            return sr.check_d_items("### D1 放行 · 多次\n- 重复信号：" + signal + "\n- 常浩在替 AI 做什么：点头\n"
                                    "- 建议做法：〔改规则〕\n- 落点：全局指令\n- 怎么量：下期次数\n", shorts)
        self.assertEqual(check("S1 87 次、S7 12 次、S21 6 次、S27 5 次。合计 110 次，其中等于按钮 93、等于推荐 92"), [])
        bad = check("S1 87 次、S7 12 次、S21 6 次、S27 5 次。合计 111 次，其中等于按钮 93、等于推荐 92（S7 等于按钮 0）")
        self.assertEqual(len(bad), 1)
        self.assertIn("合计写 111、相加是 110", bad[0]["problem"])
        self.assertEqual(bad[0]["expected"], "合计 110 次，其中等于按钮 93、等于推荐 92")
        self.assertIn("等于推荐写 91、相加是 92", check("S1、S7、S21、S27 合计 110 次，等于按钮 93、等于推荐 91")[0]["problem"])
        self.assertIn("等于按钮写 90", check("S1、S7、S21、S27 合计 110 次，其中 90 次等于按钮、92 次等于推荐")[0]["problem"])
        # 一条里分段小计：每个合计只加它那一段的编号；后面顺带提到的编号不算
        self.assertEqual(check("S1 87 次、S7 12 次，合并类合计 99 次，等于按钮 82、等于推荐 82；另含 S21、S27，两组合计 11 次，"
                               "等于按钮 11、等于推荐 10。S9 另说"), [])
        self.assertEqual(len(check("S1、S7 合计 99 次，等于按钮 82、等于推荐 82；另含 S21、S27，两组合计 12 次，等于按钮 11、等于推荐 10")), 1)
        # 编号写在合计后面的子项里
        self.assertEqual(check("2 组合计 99 次，等于按钮 82、等于推荐 82\n  - S1 87 次\n  - S7 12 次"), [])
        self.assertEqual(len(check("2 组合计 98 次，等于按钮 82、等于推荐 82\n  - S1 87 次\n  - S7 12 次")), 1)
        # 第 8 轮审查 MS182-P2-14：连续几段都把编号写在合计后面，或前后混排，各段编号互不串
        trailing = ("2 组合计 99 次，等于按钮 82、等于推荐 82\n  - S1 87 次\n  - S7 12 次\n"
                    "2 组合计 11 次，等于按钮 11、等于推荐 10\n  - S21 6 次\n  - S27 5 次")
        self.assertEqual(check(trailing), [])
        self.assertEqual(len(check(trailing.replace("等于推荐 10", "等于推荐 8"))), 1)
        self.assertEqual(check("2 组合计 99 次，等于按钮 82、等于推荐 82\n  - S1 87 次\n  - S7 12 次\n"
                               "S21、S27 合计 11 次，等于按钮 11、等于推荐 10"), [])
        self.assertEqual(check("S1、S7 合计 99 次，等于按钮 82、等于推荐 82；2 组合计 11 次，等于按钮 11、等于推荐 10\n"
                               "  - S21 6 次\n  - S27 5 次"), [])
        # 第 8 轮审查 MS182-P2-15：每段合计都要写等于按钮、等于推荐，缺哪个报哪个，并给出完整的正确写法
        first = "S1、S7 合计 99 次，等于按钮 82、等于推荐 82；"
        for tail, needle in (("S21、S27 合计 11 次", "没写等于按钮、等于推荐几次"),
                             ("S21、S27 合计 11 次，等于按钮 11", "没写等于推荐几次"),
                             ("S21、S27 合计 11 次，等于按钮 11、等于推荐 8", "等于推荐写 8、相加是 10")):
            problems = check(first + tail)
            self.assertEqual(len(problems), 1, tail)
            self.assertIn(needle, problems[0]["problem"])
            self.assertEqual(problems[0]["expected"], "合计 11 次，其中等于按钮 11、等于推荐 10")
        # 第 9 轮审查 MS182-P2-14：同一个编号算进两段合计要报；下一个合计那一句里的编号归它，同一行前半句的编号仍归上一段
        repeated = check("S1 合计 87 次，等于按钮 82、等于推荐 82；\nS1 合计 87 次，等于按钮 82、等于推荐 82")
        self.assertEqual(len(repeated), 1)
        self.assertIn("S1 在前面的合计里已经算过", repeated[0]["problem"])
        split = check("2 组合计 98 次，等于按钮 82、等于推荐 82\n- S1 87 次；S21、S27 合计 98 次，等于按钮 93、等于推荐 92\n- S7 12 次")
        self.assertEqual(len(split), 2)
        self.assertIn("按 S1 相加", split[0]["problem"])
        self.assertIn("按 S21、S27 相加", split[1]["problem"])
        self.assertEqual(check("1 组合计 87 次，等于按钮 82、等于推荐 82\n- S1 87 次；S21、S7 合计 18 次，等于按钮 6、等于推荐 6"), [])
        # 第 9 轮审查 MS182-P2-15：同一句里两个合计，前一个不能借后一个的等于按钮、等于推荐
        borrowed = check("S1 合计 87 次，S7 合计 12 次，等于按钮 0、等于推荐 0")
        self.assertEqual(len(borrowed), 1)
        self.assertIn("按 S1 相加", borrowed[0]["problem"])
        self.assertIn("没写等于按钮、等于推荐几次", borrowed[0]["problem"])
        # 第 10 轮审查 MS182-P2-14：感叹号、问号、英文句点也是句子边界；「a.md」里的点不是
        for sep in ("！", "？", "!", "?", ". "):
            good = "S1 合计 87 次，等于按钮 82、等于推荐 82%sS7 合计 12 次，等于按钮 0、等于推荐 0" % sep
            self.assertEqual(check(good), [], sep)
            bad = check(good.replace("S7 合计 12 次", "S7 合计 13 次"))
            self.assertEqual(len(bad), 1, sep)
            self.assertIn("按 S7 相加", bad[0]["problem"])
        self.assertEqual(check("S1、S7 合计 99 次（见 a.md），等于按钮 82、等于推荐 82"), [])
        # 第 11 轮审查 MS182-P2-14：英文缩写末尾的点不是句尾
        for abbr in ("i.e.", "e.g.", "vs."):
            self.assertEqual(check("S1 合计 87 次，%s 等于按钮 82、等于推荐 82" % abbr), [], abbr)
        # 混有 L 组或 signals 里没有的编号：报「核不了」，要求拆开写；只有 L 组的段、单组不写合计：不核
        for mixed, needle in (("S1、L2 合计 200 次，等于按钮 82、等于推荐 82", "混有 L 组 L2"),
                              ("S1、S99 合计 200 次，等于按钮 82、等于推荐 82", "signals 里没有 S99")):
            problems = check(mixed)
            self.assertEqual(len(problems), 1, mixed)
            self.assertIn(needle, problems[0]["problem"])
        self.assertEqual(check("L1、L2 合计 9 条，6 个会话"), [])
        self.assertEqual(check("S1 87 次，等于按钮 82、等于推荐 82"), [])

    def test_group_total_edge_layouts_are_all_checked(self):
        # my-skills#190：几种写法原先整段不核（静默放过），都要核到
        def short(id_, count, button, rec):
            return {"id": id_, "text": id_, "count": count, "equal_button": button, "equal_recommended": rec, "channels": {}}
        shorts = [short("S1", 87, 82, 82), short("S7", 12, 0, 0), short("S21", 6, 6, 6), short("S27", 5, 5, 4), short("S9", 9, 1, 1)]
        def check(signal):
            return sr.check_d_items("### D1 放行 · 多次\n- 重复信号：" + signal + "\n- 常浩在替 AI 做什么：点头\n"
                                    "- 建议做法：〔改规则〕\n- 落点：全局指令\n- 怎么量：下期次数\n", shorts)
        # 两段合计用逗号连在同一句：后一段的编号写在前一段的等于推荐之后
        chained = "S1、S7 合计 99 次，等于按钮 82、等于推荐 82，S21、S27 合计 11 次，等于按钮 11、等于推荐 10"
        self.assertEqual(check(chained), [])
        bad = check(chained.replace("合计 11 次", "合计 12 次"))
        self.assertEqual(len(bad), 1)
        self.assertIn("按 S21、S27 相加", bad[0]["problem"])
        # 合计在前、编号用冒号接在同一句后面
        colon = "2 组合计 99 次，等于按钮 82、等于推荐 82：S1 87 次、S7 12 次"
        self.assertEqual(check(colon), [])
        bad = check(colon.replace("合计 99 次", "合计 98 次"))
        self.assertEqual(len(bad), 1)
        self.assertIn("按 S1、S7 相加", bad[0]["problem"])
        # 编号紧贴汉字或紧跟「次」
        self.assertEqual(check("编号S1、S7 合计 99 次，等于按钮 82、等于推荐 82"), [])
        tight = check("编号S1、S7次数合计 98 次，等于按钮 82、等于推荐 82")
        self.assertEqual(len(tight), 1)
        self.assertIn("按 S1、S7 相加", tight[0]["problem"])
        # 编号写在后面的，合计自己没写等于按钮、等于推荐时，不借第一个子项的数
        lent = check("2 组合计 99 次：S1 87 次，等于按钮 82、等于推荐 82；S7 12 次")
        self.assertEqual(len(lent), 1)
        self.assertIn("没写等于按钮、等于推荐几次", lent[0]["problem"])
        # 编号写在前面的，合计和等于按钮之间的括注编号不挡住找等于按钮
        self.assertEqual(check("S1、S7 合计 99 次（含 S7 的 12 次），等于按钮 82、等于推荐 82"), [])
        # my-skills#191 审查 MS191-P1-02：编号后面紧跟英文字母、下划线的不是编号
        for text in ("S1abc", "S1_foo", "AS1", "xS1"):
            self.assertIsNone(sr.ANY_ID.search(text), text)
        for text, want in (("编号S1", "S1"), ("S3次", "S3"), ("（S10）", "S10"), ("L2、", "L2")):
            self.assertEqual(sr.ANY_ID.search(text).group(), want)
        self.assertEqual(check("S1abc、S7 合计 12 次，等于按钮 0、等于推荐 0"), [])
        # my-skills#191 审查 MS191-P2-03：上一段等于推荐后面紧跟的括注，没有分号也归上一段，不算进下一段
        self.assertEqual(check("S1、S7 合计 99 次，等于按钮 82、等于推荐 82（S7 等于按钮 0），S21、S27 合计 11 次，"
                               "等于按钮 11、等于推荐 10"), [])
        # my-skills#191 审查 MS182-P2-14：缩写紧贴汉字、全大写、多段缩写的点都不是句尾；「etc.。」的句号照样是句尾
        for abbr in ("建议e.g.", "E.G.", "I.E.", "U.S.", "Prof.", "p.m."):
            self.assertEqual(check("S1 合计 87 次，%s 等于按钮 82、等于推荐 82" % abbr), [], abbr)
        ended = check("S1 合计 87 次，等于按钮 82、等于推荐 82 etc.。S7 合计 13 次，等于按钮 0、等于推荐 0")
        self.assertEqual(len(ended), 1)
        self.assertIn("按 S7 相加", ended[0]["problem"])
        # 前一段等于推荐之后、句号之前的括注编号仍不算进下一段（原有行为不变）
        self.assertEqual(check("S1、S7 合计 99 次，等于按钮 82、等于推荐 82（S7 等于按钮 0）；S21、S27 合计 11 次，等于按钮 11、等于推荐 10"), [])

    def test_parse_split_project_names(self):
        # ChatGPT 审查第 4 轮 P2-07：projects 只存前 5 个，第 6 个项目名不能被当成认不出的来源
        names = ["proj-%s" % x for x in "abcdef"]
        item = {"count": 6, "projects": dict((n, 1) for n in names[:5]), "project_names": names}
        paren = "（%s）" % "、".join("%s 1" % n for n in names)
        self.assertEqual(sr.parse_split(paren, item), (None, None))
        self.assertIn("认不出的来源", sr.parse_split("（浏览器 6）", item)[1])
        # 旧版 signals 没有完整名单、前 5 个已满：名单可能不全，不据此报
        old = {"count": 6, "projects": item["projects"]}
        self.assertEqual(sr.parse_split(paren, old), (None, None))
        # 「等于…」是统计说明，不是来源
        self.assertEqual(sr.parse_split("（等于按钮 3、等于推荐 3）", item), (None, None))
        # 第 5 轮 P2-08：只放过这两个确切的统计说明，别的「等于…」叫法照样报
        self.assertIn("认不出的来源", sr.parse_split("（等于浏览器 6）", item)[1])
        self.assertIn("认不出的来源", sr.parse_split("（等于侧栏 6）", item)[1])
        self.assertIn("认不出的来源", sr.parse_split("（等于按钮 3、等于侧栏 3）", item)[1])


class DecideTests(unittest.TestCase):
    """用户定完之后，把每条结论写回提案.md（my-skills#250）。读它的是每周的「待决提案」卡（digital-twin proposal_digest.py）。"""

    HEADS = {
        "A1": "### A1 改代码前先确认统计口径 · 新增 · 多次 / 跨会话\n",
        "A2": "### A2 发通知只留一个入口 · 新增 · 单次，待验证\n",
        "B1": "### B1 模拟器偶发启动超时 · 新增 · 单次，待验证\n",
        "C1": "### C1 所有 PR 由本人审 · 新增\n",
        "D1": "### D1 同一段话不用再搬 · 多次\n",
    }
    PROPOSAL = (
        "# 会话复盘提案：2026-10-30 至 2026-11-05\n\n- 结论：A 2 条、B 1 条、C 1 条、D 1 条；最值得批的是 A1\n\n"
        "## A 规则提案\n\n" + HEADS["A1"] + "- 记录落点：x\n- 依据：……\n\n" + HEADS["A2"] + "- 记录落点：y\n\n"
        "## B 坑提案\n\n" + HEADS["B1"] + "- 记录落点：z\n\n## C 决定\n\n" + HEADS["C1"] + "- 落点：Vault\n\n"
        "## D 自动化\n\n" + HEADS["D1"] + "- 重复信号：L1 3 条消息、3 个会话\n- 常浩在替 AI 做什么：搬运\n"
        "- 依据：~/.claude/projects/-Users-demo/1111.jsonl:12（2026-10-30 10:00）\n"
        "- 建议做法：〔做成 skill〕\n- 落点：my-skills\n- 怎么量：下期 L 组\n\n"
        "## 已覆盖（不出提案）\n\n### E1 表头用中文 · 已有\n- 规则里已经写了\n")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="session-retro-decide-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.path = self.tmp / "提案.md"
        self.path.write_text(self.PROPOSAL, encoding="utf-8")
        (self.tmp / "signals.json").write_text('{"signals": {"repeats": {"short_messages": []}}}', encoding="utf-8")

    def decide(self, *args):
        return run_cli(["decide", str(self.path)] + list(args))

    @staticmethod
    def still_open(text):
        """照「待决提案」卡的认法（proposal_digest.py 的 RETRO_HEAD 和 collect_retro）列出还没定的编号。"""
        found, decided, cur, listed = [], set(), None, True
        for line in text.splitlines():
            head = re.match(r"^### ([A-Z]\d+) (.+?)(?: · (.+))?\s*$", line)
            if line.startswith("## "):
                listed, cur = not any(word in line for word in ("已覆盖", "筛掉")), None
            elif head and listed:
                cur = head.group(1)
                found.append(cur)
            elif line.startswith("#"):
                cur = None
            elif cur and line.startswith("- 结论："):  # 几行都有时后面的盖掉前面的
                (decided.add if line.startswith(("- 结论：采纳", "- 结论：否决")) else decided.discard)(cur)
        return [x for x in found if x not in decided]

    def test_writes_each_verdict_right_under_its_heading(self):
        os.chmod(str(self.path), 0o644)
        said = "A1、D1 批准，B1 不要，C1 先放着"
        code, out, err = self.decide("--adopt", "A1,D1", "--reject", "B1", "--defer", "C1", "--said", said, "--day", "2026-11-06")
        self.assertEqual(code, 0, err)
        want = self.PROPOSAL
        for id_, word in (("A1", "采纳"), ("D1", "采纳"), ("B1", "否决"), ("C1", "延期")):
            want = want.replace(self.HEADS[id_], self.HEADS[id_] + "- 结论：%s（2026-11-06，常浩在会话里回「%s」）\n" % (word, said))
        text = self.path.read_text(encoding="utf-8")
        self.assertEqual(text, want)  # 只多这四行，文件头的「- 结论：」总览和别的内容一个字不动
        self.assertIn("已写回 4 条：采纳 A1、D1；否决 B1；延期 C1", out)
        self.assertIn("还没有结论的 1 条：A2", out)
        self.assertIn("延期的 1 条，还算没定：C1", out)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        # 卡片那边：采纳、否决的不再列，没提到的和延期的照列
        self.assertEqual(self.still_open(self.PROPOSAL), ["A1", "A2", "B1", "C1", "D1"])
        self.assertEqual(self.still_open(text), ["A2", "C1"])
        self.assertNotIn("卡", out)  # 卡片每条只列一次，延期的不会再列，这里不许诺
        self.assertEqual(run_cli(["check", str(self.path)])[0], 0)  # 写回之后 check 照样通过

    def test_day_defaults_to_today(self):
        before = datetime.now().date().isoformat()
        self.assertEqual(self.decide("--adopt", "A1", "--said", "A1 批准")[0], 0)
        after = datetime.now().date().isoformat()
        text = self.path.read_text(encoding="utf-8")
        self.assertTrue(any("- 结论：采纳（%s，" % day in text for day in (before, after)), text)

    def test_later_decision_replaces_the_earlier_one(self):
        self.decide("--defer", "A1", "--reject", "A2", "--said", "A1 再想想，A2 不要", "--day", "2026-11-06")
        code, out, _ = self.decide("--adopt", "a1", "--said", "A1 还是批了", "--day", "2026-11-08")
        self.assertEqual(code, 0)
        text = self.path.read_text(encoding="utf-8")
        self.assertEqual(text.count("- 结论：采纳"), 1)
        self.assertNotIn("延期", text)
        self.assertIn(self.HEADS["A1"] + "- 结论：采纳（2026-11-08，常浩在会话里回「A1 还是批了」）\n- 记录落点：x\n", text)
        self.assertIn("A1 原来是：延期（2026-11-06，", out)
        self.assertIn("还没有结论的 3 条：B1、C1、D1", out)  # A2 上次已经定了，不算没提到
        self.assertNotIn("延期的", out)
        code, out, _ = self.decide("--defer", "B1", "--said", "B1 等等", "--day", "2026-11-09")
        self.assertIn("延期的 1 条，还算没定：B1", out)
        out = self.decide("--reject", "D1", "--said", "D1 不要", "--day", "2026-11-10")[1]
        self.assertIn("延期的 1 条，还算没定：B1", out)  # 上次延期、这次没提到的也算

    def test_untouched_items_are_counted_the_way_the_card_reads_them(self):
        """没点名的条目照卡片的认法算：几行都有时看最后一行，不是采纳、否决的都算没定。"""
        odd = (self.PROPOSAL.replace("- 记录落点：y\n", "- 结论：采纳（2026-11-01，x）\n- 结论：延期（2026-11-02，y）\n")
               .replace("- 记录落点：z\n", "- 结论：先写一句话，再写依据\n")
               .replace("- 落点：Vault\n", "- 结论：延期（2026-11-01，x）\n- 结论：否决（2026-11-02，y）\n"))
        self.path.write_text(odd, encoding="utf-8")
        code, out, err = self.decide("--adopt", "A1", "--said", "A1 批准")
        self.assertEqual(code, 0, err)
        self.assertIn("还没有结论的 2 条：B1、D1\n延期的 1 条，还算没定：A2\n", out)
        self.assertEqual(self.still_open(self.path.read_text(encoding="utf-8")), ["A2", "B1", "D1"])

    def test_refuses_without_writing_anything(self):
        twice = self.PROPOSAL.replace(self.HEADS["A2"], self.HEADS["A2"].replace("A2", "A1"))
        glued = self.PROPOSAL.replace("### B1 ", "### B1（G-??）")
        body_line = self.PROPOSAL.replace("- 记录落点：y\n", "- 建议原文：\n- 结论：先写一句话，再写依据\n")
        two = self.PROPOSAL.replace("- 记录落点：y\n", "- 结论：延期（2026-11-01，x）\n- 结论：采纳（2026-11-02，y）\n")
        ok = ["--said", "批准"]
        cases = {
            "没有这个编号": (self.PROPOSAL, ["--adopt", "A1,A9"] + ok, "A9"),
            "已覆盖那节里的不是提案": (self.PROPOSAL, ["--adopt", "E1"] + ok, "E1"),
            "编号出现两次": (twice, ["--adopt", "A1"] + ok, "A1"),
            "编号贴着括号，认不出": (glued, ["--adopt", "A1,B1"] + ok, "B1"),
            "一条写了两种结论": (self.PROPOSAL, ["--adopt", "A1", "--reject", "A1,A2"] + ok, "A1"),
            "正文里有一行「- 结论：」不是采纳、否决、延期": (body_line, ["--adopt", "A1,A2"] + ok, "A2 下面第 13 行"),
            "一条下面有两行结论": (two, ["--adopt", "A1,A2"] + ok, "A2 下面第 12、13 行"),
            "没给编号": (self.PROPOSAL, ok, "编号"),
            "原话是空的": (self.PROPOSAL, ["--adopt", "A1", "--said", " \n "], "原话"),
            "日期写错": (self.PROPOSAL, ["--adopt", "A1", "--day", "11-06"] + ok, "11-06"),
        }
        for name, (body, args, needle) in cases.items():
            self.path.write_text(body, encoding="utf-8")
            code, out, err = self.decide(*args)
            self.assertEqual((code, out), (2, ""), name)
            self.assertIn(needle, err, name)
            self.assertIn("一条都没写", err, name)
            self.assertEqual(self.path.read_text(encoding="utf-8"), body, name)
        self.path.unlink()
        self.assertEqual(self.decide("--adopt", "A1", *ok)[0], 2)
        self.assertEqual(sorted(x.name for x in self.tmp.iterdir()), ["signals.json"])  # 不新建文件，也不留临时文件
        with self.assertRaises(SystemExit) as stop:
            self.decide("--adopt", "A1")  # 没写 --said
        self.assertEqual(stop.exception.code, 2)

    def test_quote_stays_on_one_line_and_is_redacted(self):
        token = FAKE["{{GH_TOKEN}}"]
        self.assertEqual(self.decide("--adopt", "A1", "--said", "A1 改成「先问再改」\n再批，令牌 " + token, "--day", "2026-11-06")[0], 0)
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn(token, text)
        self.assertIn("- 结论：采纳（2026-11-06，常浩在会话里回「A1 改成『先问再改』 再批，令牌 [已脱敏", text)
        self.assertEqual(len(text.splitlines()), len(self.PROPOSAL.splitlines()) + 1)

    def test_check_flags_headings_the_card_cannot_read(self):
        body = ("## A 规则提案\n\n### A1 正常 · 新增\n\n### 并进已有项：不是提案\n\n### 1. 也不是\n\n"
                "### B1（G-??）编号后面没空格 · 新增\n\n## C1 级别不对 · 新增\n\n#### D1 级别不对 · 多次\n- 重复信号：L1\n"
                "- 常浩在替 AI 做什么：x\n- 建议做法：x\n- 落点：x\n- 怎么量：x\n\n###A2 没空格\n\n## 筛掉的信号\n\n### E1（x）不算\n")
        self.path.write_text(body, encoding="utf-8")
        code, out, _ = run_cli(["check", str(self.path)])
        self.assertEqual(code, 1, out)
        flagged = re.findall(r"第 (\d+) 行 ([A-Z]\d+)：标题", out)
        self.assertEqual(flagged, [("9", "B1"), ("11", "C1"), ("13", "D1"), ("20", "A2")], out)
        self.assertIn("应写成：### B1 标题", out)
        self.assertIn("不是提案就别用编号开头", out)
        self.assertEqual(self.still_open(body), ["A1"])  # 报出来的正是卡片认不出的那几条

    def test_check_flags_items_written_as_bold_paragraphs(self):
        # 真实出现过：整份提案用「**D1 …**」一行当标题，卡片一条都认不出
        body = "## A 规则提案\n\n**A1 先确认统计口径**\n- 记录落点：x\n\n##### B1 级别太深\n\n- **C1 列表里提到的不算**\n"
        self.path.write_text(body, encoding="utf-8")
        code, out, _ = run_cli(["check", str(self.path)])
        self.assertEqual((code, re.findall(r"第 (\d+) 行 ([A-Z]\d+)：标题", out)), (1, [("3", "A1"), ("6", "B1")]), out)
        self.assertEqual(self.still_open(body), [])

    def test_check_leaves_mentions_and_signal_groups_alone(self):
        # 有正经标题的编号，别处再提到不算；信号组编号（S、L、U……）不是提案；对话回复里的标题卡片不读
        mentions = "\n**A1 和 B1 是一回事**\n\n#### A1 怎么量\n\n#### S3 明细（3 次）\n\n**L1 三条消息**\n"
        self.path.write_text(self.PROPOSAL + "\n## 附：明细\n" + mentions, encoding="utf-8")
        code, out, _ = run_cli(["check", str(self.path)])
        self.assertEqual(code, 0, out)
        reply = self.tmp / "回复.md"
        reply.write_text("### A1（最值得批）先确认统计口径\n\n**B1 模拟器超时**\n", encoding="utf-8")
        self.assertEqual(run_cli(["check", str(reply)])[0], 0)

    def test_check_wants_a_session_source_for_every_d_item(self):
        # 盲测出现过：D 类只写了 L 编号和应用日志的行号，顺着找不回原话。只写到文件、没写行号也不算
        item = "### D%d 放行 · 多次\n- 重复信号：L1 3 条消息、3 个会话\n%s- 常浩在替 AI 做什么：x\n- 建议做法：x\n- 落点：x\n- 怎么量：x\n\n"
        cites = ("", "- 依据：~/Library/Logs/app/main1.log:44996（10:00）\n",
                 "- 依据：~/.claude/projects/-Users-demo/1111.jsonl:12（2026-10-30 10:00）\n",
                 "- 依据：\n  - ~/.codex/sessions/2026/10/30/rollout-1.jsonl.zst:5（2026-10-30 14:00）\n",
                 "- 依据：~/.claude/projects/-Users-demo/1111.jsonl（2026-10-30 10:00）\n")
        body = "## D 自动化\n\n" + "".join(item % (i, cite) for i, cite in enumerate(cites, 1))
        self.path.write_text(body, encoding="utf-8")
        code, out, _ = run_cli(["check", str(self.path)])
        self.assertEqual((code, re.findall(r"第 (\d+) 行 (D\d)：没写会话出处", out)), (1, [("3", "D1"), ("10", "D2"), ("35", "D5")]), out)
        self.assertIn("共 3 处要改", out)
        self.assertIn("signals.md 第四节", out)
        reply = self.tmp / "回复.md"  # 对话回复里不用带出处
        reply.write_text(body, encoding="utf-8")
        self.assertEqual(run_cli(["check", str(reply)])[0], 0)
        example = (Path(__file__).resolve().parent.parent / "references" / "proposal-format.md").read_text(encoding="utf-8")
        self.assertEqual((len(sr.d_items(example)), sr.check_d_sources(example)), (1, []))  # 给人照抄的示例自己要过得了


class RejectionGuardTests(unittest.TestCase):
    def test_plain_output_mentioning_rejection_is_not_a_rejection(self):
        tmp = Path(tempfile.mkdtemp(prefix="session-retro-guard-"))
        try:
            claude = tmp / "c.jsonl"
            claude.write_text("\n".join(json.dumps(r) for r in [
                {"type": "assistant", "timestamp": "2026-10-30T02:00:00Z", "sessionId": "s", "uuid": "a",
                 "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "grep -r rejected ."}}]}},
                {"type": "user", "timestamp": "2026-10-30T02:00:01Z", "sessionId": "s", "uuid": "b",
                 "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": False,
                                                          "content": "notes.md: the tool use was rejected by the user last time"}]}},
            ]) + "\n", encoding="utf-8")
            kinds = [e.kind for e in sr.parse_claude(claude, sr.Counter())["events"]]
            self.assertEqual(kinds, ["tool_call", "tool_result"])
            codex = tmp / "rollout-2026-10-30T10-00-00-x.jsonl"
            codex.write_text("\n".join(json.dumps(r) for r in [
                {"timestamp": "2026-10-30T02:00:00Z", "type": "session_meta", "payload": {"id": "x", "cwd": "/d", "source": "cli"}},
                {"timestamp": "2026-10-30T02:00:01Z", "type": "response_item", "payload": {"type": "function_call", "name": "shell", "arguments": "{}", "call_id": "c1"}},
                {"timestamp": "2026-10-30T02:00:02Z", "type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1",
                 "output": "Exit code: 0\nOutput:\n" + "log line\n" * 60 + "request was rejected by user policy"}},
            ]) + "\n", encoding="utf-8")
            kinds = [e.kind for e in sr.parse_codex(codex, sr.Counter())["events"]]
            self.assertEqual(kinds, ["tool_call", "tool_result"])
        finally:
            shutil.rmtree(str(tmp), ignore_errors=True)


class SafetyTests(unittest.TestCase):
    def test_script_has_no_network_imports(self):
        source = (HERE.parent / "scripts" / "session_retro.py").read_text(encoding="utf-8")
        for module in ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib"):
            self.assertNotIn("import " + module, source)
            self.assertNotIn("from " + module, source)


class ZstdTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.zstd = shutil.which("zstd") or ("/opt/homebrew/bin/zstd" if Path("/opt/homebrew/bin/zstd").is_file() else None)
        cls.stdlib_zstd = sr._zstd
        if not cls.zstd and cls.stdlib_zstd is None:
            raise unittest.SkipTest("没有 compression.zstd 或 zstd 命令，无法生成真实压缩夹具")
        cls.tmp = Path(tempfile.mkdtemp(prefix="session-retro-zstd-"))
        cls.plain = cls.tmp / "rollout-2026-10-30T10-00-00-x.jsonl"
        cls.compressed = Path(str(cls.plain) + ".zst")
        cls.rows = [
            {"timestamp": "2026-10-30T02:00:00Z", "type": "session_meta", "payload": {"id": "x", "cwd": "/d", "source": "cli"}},
            {"timestamp": "2026-10-30T02:00:01Z", "type": "event_msg", "payload": {"type": "user_message", "message": "真实压缩消息"}},
        ]
        cls.plain.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in cls.rows), encoding="utf-8")
        if cls.stdlib_zstd is not None:
            cls.compressed.write_bytes(cls.stdlib_zstd.compress(cls.plain.read_bytes()))
        else:
            subprocess.run([cls.zstd, "-q", "-f", str(cls.plain), "-o", str(cls.compressed)], check=True)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "tmp"):
            shutil.rmtree(str(cls.tmp), ignore_errors=True)

    def test_pinned_reading_decompresses_the_same_with_both_decompressors(self):
        # my-skills#191 第 3 轮审查：读文件改成先固定所在目录、再从它打开，压缩记录交给标准库或 zstd 命令（从标准输入）解压，
        # 读出来的要和未压缩原文一样；同一个 opener 读两遍（skill-evolution 读两次）也要从头读
        folder = self.tmp / "codex-pinned" / "2026" / "10" / "30"
        folder.mkdir(parents=True)
        packed = folder / self.compressed.name
        shutil.copyfile(self.compressed, packed)
        args = argparse.Namespace(source="codex", claude_root=[], codex_root=[str(self.tmp / "codex-pinned")])
        coverage = sr.Counter()
        found = sr.discover(args, datetime(2026, 10, 29, tzinfo=timezone.utc), datetime(2026, 10, 31, tzinfo=timezone.utc), coverage)
        self.assertEqual([path for _, path in found], [packed])
        self.assertIsNotNone(found[0].dir_id)
        want = list(sr.iter_jsonl(self.plain, coverage))
        for stdlib in ((self.stdlib_zstd,) if self.stdlib_zstd is not None else ()) + ((None,) if self.zstd else ()):
            with self.subTest(stdlib=stdlib is not None), unittest.mock.patch.object(sr, "_zstd", stdlib), \
                    sr.open_pinned(found[0], coverage) as opener:
                self.assertEqual(list(sr.iter_jsonl(packed, coverage, opener=opener)), want)
                self.assertEqual(list(sr.iter_jsonl(packed, coverage, opener=opener)), want)
        self.assertNotIn("dirs_unreadable", coverage)

    def test_compressed_and_plain_have_same_messages_and_lines(self):
        a, b = sr.Counter(), sr.Counter()
        plain = list(sr.iter_jsonl(self.plain, a))
        packed = list(sr.iter_jsonl(self.compressed, b))
        self.assertEqual(plain, packed)
        self.assertEqual(packed[1][0], 2)
        self.assertTrue(str(self.compressed).endswith(".jsonl.zst"))

    def test_python_standard_library_decompressor(self):
        if sr._zstd is None:
            self.skipTest("Python < 3.14：compression.zstd 不可用；宿主机 3.14 会覆盖此路径")
        self.assertEqual(len(list(sr.iter_jsonl(self.compressed, sr.Counter()))), 2)

    def test_consumer_value_error_is_not_rewritten_as_decompression_error(self):
        def consume():
            for _ in sr.iter_jsonl(self.plain, sr.Counter()):
                raise ValueError("consumer failure")
        with self.assertRaisesRegex(ValueError, "consumer failure"):
            consume()

    def test_context_reports_unavailable_decompressor(self):
        args = argparse.Namespace(file=str(self.compressed), line=2, before=1, after=0, width=200, timezone="UTC")
        out, err = io.StringIO(), io.StringIO()
        with unittest.mock.patch.object(sr, "_zstd", None), unittest.mock.patch.object(sr, "_zstd_binary", return_value=None), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sr.cmd_context(args)
        self.assertNotEqual(code, 0)
        self.assertIn("没能读取", err.getvalue())
        self.assertNotIn("没有可显示的对话", out.getvalue() + err.getvalue())

    def test_cli_decompressor_and_context(self):
        if not self.zstd:
            self.skipTest("没有 zstd 命令，跳过命令行解压路径")
        with unittest.mock.patch.object(sr, "_zstd", None):
            self.assertEqual(len(list(sr.iter_jsonl(self.compressed, sr.Counter()))), 2)
        args = argparse.Namespace(file=str(self.compressed), line=2, before=1, after=0, width=200, timezone="UTC")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(sr.cmd_context(args), 0)
        self.assertIn("真实压缩消息", out.getvalue())

    def test_no_decompressor_reports_gap_and_markdown(self):
        with unittest.mock.patch.object(sr, "_zstd", None), unittest.mock.patch.object(sr, "_zstd_binary", return_value=None):
            coverage = sr.Counter()
            self.assertEqual(list(sr.iter_jsonl(self.compressed, coverage)), [])
        self.assertEqual(coverage["codex_zst_unread"], 1)

    def test_bad_compressed_file_is_unreadable_and_does_not_stop_next(self):
        bad = self.tmp / "rollout-2026-10-30T10-00-00-bad.jsonl.zst"
        bad.write_bytes(b"bad!")
        coverage = sr.Counter()
        with self.assertRaises(OSError):
            list(sr.iter_jsonl(bad, coverage))
        self.assertEqual(list(sr.iter_jsonl(self.plain, coverage))[1][1]["payload"]["message"], "真实压缩消息")

    def test_discover_prefers_plain_duplicate(self):
        root = self.tmp / "codex"
        folder = root / "2026" / "10" / "30"
        folder.mkdir(parents=True)
        plain = folder / self.plain.name
        packed = Path(str(plain) + ".zst")
        shutil.copyfile(self.plain, plain)
        shutil.copyfile(self.compressed, packed)
        args = argparse.Namespace(source="codex", claude_root=[], codex_root=[str(root)])
        coverage = sr.Counter()
        found = sr.discover(args, datetime(2026, 10, 29, tzinfo=timezone.utc), datetime(2026, 10, 31, tzinfo=timezone.utc), coverage)
        self.assertEqual([str(path) for _, path in found], [str(plain)])
        self.assertEqual(coverage["codex_zst_duplicates_skipped"], 1)

    def test_symlink_plain_does_not_hide_valid_compressed_file(self):
        root = self.tmp / "codex-symlink"
        folder = root / "2026" / "10" / "30"
        folder.mkdir(parents=True)
        plain = folder / self.plain.name
        packed = Path(str(plain) + ".zst")
        plain.symlink_to(self.tmp / "missing-target.jsonl")
        shutil.copyfile(self.compressed, packed)
        args = argparse.Namespace(source="codex", claude_root=[], codex_root=[str(root)])
        coverage = sr.Counter()
        found = sr.discover(args, datetime(2026, 10, 29, tzinfo=timezone.utc), datetime(2026, 10, 31, tzinfo=timezone.utc), coverage)
        self.assertEqual([path for _, path in found], [packed])
        self.assertEqual(len(list(sr.iter_jsonl(found[0][1], coverage))), 2)

    def test_missing_plain_after_discovery_is_unreadable_without_reading_compressed(self):
        root = self.tmp / "codex-race"
        folder = root / "2026" / "10" / "30"
        folder.mkdir(parents=True)
        plain = folder / self.plain.name
        packed = Path(str(plain) + ".zst")
        shutil.copyfile(self.plain, plain)
        shutil.copyfile(self.compressed, packed)
        args = argparse.Namespace(source="codex", claude_root=[], codex_root=[str(root)])
        coverage = sr.Counter()
        original_discover = sr.discover

        def discover_then_remove(*discover_args):
            found = original_discover(*discover_args)
            plain.unlink()  # 模拟 discover 完成后 Codex 删除未压缩记录
            return found

        scanner_args = sr.build_parser().parse_args([
            "scan", "--source", "codex", "--codex-root", str(root), "--no-default-rules",
        ])
        start, end = datetime(2026, 10, 29, tzinfo=timezone.utc), datetime(2026, 10, 31, tzinfo=timezone.utc)
        scanner = sr.Scanner(scanner_args, start, end, sr.ZoneInfo("UTC"))
        with unittest.mock.patch.object(sr, "discover", side_effect=discover_then_remove):
            result = scanner.run()
        self.assertTrue(packed.is_file())
        self.assertEqual(result["coverage"]["files_unreadable"], 1)
        self.assertEqual(result["coverage_status"], "partial")

    def test_both_decompressors_missing_records_gap_in_scan(self):
        coverage = sr.Counter(codex_zst_unread=1)
        result = {"coverage": dict(coverage), "coverage_status": "partial", "window": {"start": "a", "end_exclusive": "b", "timezone": "UTC"},
                  "signals": {"user_messages": [], "rejections": [], "repeated_failures": []}, "truncated": {}, "projects": {}}
        rendered = sr.render_markdown(result)
        self.assertIn("codex_zst_unread 1", rendered)


if __name__ == "__main__":
    unittest.main()
