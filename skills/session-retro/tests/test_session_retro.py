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

    def test_refuses_output_that_syncs_to_the_cloud(self):
        # 只在本机处理是用户定的边界；直接指过去、经软链指过去、还没建的子目录都算
        home = self.tmp / "home"
        cloud = home / "Library/Mobile Documents/com~apple~CloudDocs"
        cloud.mkdir(parents=True)
        (home / "Library/CloudStorage").mkdir()
        (home / "桌面").symlink_to(cloud)
        argv = ["scan"] + WINDOW + ["--claude-root", self.claude_root, "--codex-root", self.codex_root, "--no-default-rules", "--allow-in-repo", "--out"]
        with unittest.mock.patch.dict(os.environ, {"HOME": str(home)}):
            for out in (cloud, cloud / "retro", home / "Library/CloudStorage/某盘", home / "桌面/retro"):
                code, _, err = run_cli(argv + [str(out)])
                self.assertEqual((code, "会同步到云端" in err), (2, True), err)
            self.assertEqual([x.name for x in cloud.iterdir()], [])
            self.assertIn(run_cli(argv + [str(home / "retro")])[0], (0, 3))  # 3 是样例里有坏记录，照样写出来
            self.assertTrue((home / "retro/signals.json").exists())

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
            "unknown": ("- S1「合并」5 次（输入框 4、侧栏 1）\n", 1, ["来源拆分里有认不出的来源"]),
            "total": ("- 「合并」共 5 次（输入框 4、驿窗侧栏 1）\n", 0, []),
            # ChatGPT 审查第 2 轮 P2-01：消息数、带空格的百分号也不是次数
            "units": ("- 「合并」5 条消息\n- 「合并」5 %\n- 合并 5 个会话\n", 0, []),
            "forms": ("- 「合并」：5（输入框 4、驿窗侧栏 1）\n- 「合并」合计 5 次\n- 合并 5（输入框 4、驿窗侧栏 1）\n", 0, []),
            # P2-02：一个合法来源都没有的「侧栏 1」，第一次出现和后面再出现都要报
            "pure-unknown-first": ("- S1「合并」5 次（侧栏 5）\n", 1, ["来源拆分里有认不出的来源"]),
            "pure-unknown-later": ("- S1「合并」5 次（输入框 4、驿窗侧栏 1）\n- 再说一次「合并」5 次（侧栏 5）\n", 1, ["来源拆分里有认不出的来源"]),
            # 第 3 轮 P2-01：「次」后面跟别的计量也不是全窗口次数；半角括号的拆分照样认
            "freq": ("- 「合并」5次以上\n- 「合并」5次/周\n", 0, []),
            "half-paren": ("- 合并 5 (输入框 4, 驿窗侧栏 1)\n", 0, []),
            "half-paren-wrong": ("- 合并 5 (输入框 3, 驿窗侧栏 2)\n", 1, ["来源拆分和 signals 对不上"]),
            # 第 3 轮 P2-07：没收录的叫法在后面再提时也报；按项目拆、数字对不上的说明不报
            "unlisted-later": ("- S1「合并」5 次（输入框 4、驿窗侧栏 1）\n- 「合并」5 次（ChatGPT 3、网页端 2）\n- 「合并」5 次（浏览器 5）\n", 1,
                               ["第 2 行 S1：来源拆分里有认不出的来源", "第 3 行 S1：来源拆分里有认不出的来源"]),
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
                self.assertIn("应写成：S1 那句话后面写 5 次（输入框 4、驿窗侧栏 1）", stdout)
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
    # 上面那份够 decide 用，过不了 check（#287 起字段和出处都要写全）；要 check 通过的测试用这份
    REST = ("- 建议原文：x\n- 依据：~/.claude/projects/-Users-demo/1111.jsonl:12（2026-10-30 10:00）\n- 现有规则对照：无\n"
            "- 建议层级：〔文字〕\n- 理由：x\n- 执行落点：无\n- 验证方式：无\n")
    FULL = (PROPOSAL.replace("- 依据：……\n", REST).replace("- 记录落点：y\n", "- 记录落点：y\n" + REST)
            .replace("- 记录落点：z\n", "- 记录落点：z\n" + REST)
            .replace("- 落点：Vault\n", "- 落点：Vault\n- 记录内容：x\n- 依据：同 A1\n- 现有规则对照：无\n"))
    SIGNALS = {"signals": {"repeats": {"short_messages": [], "long_paragraphs": [{"id": "L1", "text": "x", "citations": [
        {"file": "~/.claude/projects/-Users-demo/1111.jsonl", "line": 12, "time": "2026-10-30 10:00"},
        {"file": "~/.codex/sessions/2026/10/30/rollout-1.jsonl.zst", "line": 5, "time": "2026-10-30 14:00"}]}]}}}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="session-retro-decide-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.path = self.tmp / "提案.md"
        self.path.write_text(self.PROPOSAL, encoding="utf-8")
        (self.tmp / "signals.json").write_text(json.dumps(self.SIGNALS), encoding="utf-8")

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
        self.path.write_text(self.FULL, encoding="utf-8")
        os.chmod(str(self.path), 0o644)
        said = "A1、D1 批准，B1 不要，C1 先放着"
        code, out, err = self.decide("--adopt", "A1,D1", "--reject", "B1", "--defer", "C1", "--said", said, "--day", "2026-11-06")
        self.assertEqual(code, 0, err)
        want = self.FULL
        for id_, word in (("A1", "采纳"), ("D1", "采纳"), ("B1", "否决"), ("C1", "延期")):
            want = want.replace(self.HEADS[id_], self.HEADS[id_] + "- 结论：%s（2026-11-06，常浩在会话里回「%s」）\n" % (word, said))
        text = self.path.read_text(encoding="utf-8")
        self.assertEqual(text, want)  # 只多这四行，文件头的「- 结论：」总览和别的内容一个字不动
        self.assertIn("已写回 4 条：采纳 A1、D1；否决 B1；延期 C1", out)
        self.assertIn("还没有结论的 1 条：A2", out)
        self.assertIn("延期的 1 条，还算没定：C1", out)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        # 卡片那边：采纳、否决的不再列，没提到的和延期的照列
        self.assertEqual(self.still_open(self.FULL), ["A1", "A2", "B1", "C1", "D1"])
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
        self.path.write_text(self.FULL + "\n## 附：明细\n" + mentions, encoding="utf-8")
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
        self.assertEqual((len(sr.d_items(EXAMPLE)), sr.check_d_sources(EXAMPLE)), (1, []))


# 一份填好的提案，内容和数字全是虚构的
EXAMPLE = """# 会话复盘提案：2026-10-30 至 2026-11-05

- 覆盖：Claude Code 12 个会话、Codex 8 个会话；项目 proj-alpha、proj-beta
- 缺口：扫描状态 partial，原因是 Codex 有 1 行坏记录（不影响结论）
- 对照过的规则：~/.claude/CLAUDE.md、~/.codex/AGENTS.md、agent-kit/LESSONS.md、proj-alpha/docs/LESSONS.md
- 结论：A、B 各 2 条，C、D 各 1 条；最值得批的是 A1（同一件事纠正了 2 次）

## A 规则提案

### A1 改代码前先确认统计口径 · 新增 · 多次 / 跨会话
- 记录落点：~/.claude/CLAUDE.md 和 ~/.codex/AGENTS.md（两边各加一条）
- 建议原文：
  > - 涉及统计、汇总的改动，先用一句话复述口径（按周还是按月、含不含退费），用户确认后再改代码。
- 依据（共 2 次）：
  - 「不对，我说的是按周汇总，不是按月……」— ~/.claude/projects/-Users-demo-proj-alpha/1111….jsonl:11（2026-10-30 10:02）
  - 同一句话第二天又说了一次 — …0002.jsonl:2（2026-10-31 11:00）
- 现有规则对照：无相近规则（match 最高 0.21）
- 建议层级：〔文字〕
- 理由：要不要先复述口径取决于具体需求，机器判不了，〔结构〕〔机检〕〔体检〕都做不到
- 执行落点：无（文字层）
- 验证方式：无（文字层；看之后的复盘里还有没有同类纠正）
- 注意：要改的是已定内容，先单独确认

### A2 发通知只留 notify() 一个入口 · 已有但没被遵守 · 多次 / 跨会话
- 记录落点：proj-alpha/docs/LESSONS.md（记一条，说明为什么只留一个入口）
- 建议原文：删掉 `sendMail()`、`pushMessage()` 两个直接发送的旧函数，调用方全部改走 `notify()`
- 依据：「又绕过 notify 直接 sendMail 了，夜里把用户吵醒」— …0003.jsonl:20（2026-11-01 09:30）
- 现有规则对照：proj-alpha/AGENTS.md:12 已写「发通知走 notify()」，AI 还是照着旁边的旧代码直接调了 `sendMail()`
- 建议层级：〔结构〕（从〔文字〕直接升上来，不经过〔机检〕）
- 理由：旧函数还在，照着附近的代码抄就会绕过
- 执行落点：proj-alpha 的 `src/notify/`：取消 `sendMail()`、`pushMessage()` 的导出，迁移全部调用方
- 验证方式：仓库里搜不到这两个函数的调用

## B 坑提案

### B1 proj-alpha 测试依赖 report-utils 本地包 · 新增 · 单次，待验证
- 记录落点：proj-alpha/docs/LESSONS.md
- 建议原文：（按该文件现有条目的格式写：现象 → 原因 → 怎么做）
- 依据：`Bash: npm test` 连续失败 3 次，报错 Cannot find module 'report-utils' — …0001.jsonl:4 至 :8（2026-10-30 10:00）
- 现有规则对照：无
- 建议层级：〔机检〕
- 理由：〔结构〕（改成工作区依赖）要动包管理方式，超出这个坑的范围
- 执行落点：proj-alpha 的 `npm test` 前置检查 `scripts/pretest.mjs`
- 验证方式：去掉 report-utils 的链接后跑一次 `npm test`，看到的是前置检查的报错

### B2 proj-beta 模拟器偶发启动超时 · 新增 · 单次，待验证
- 记录落点：proj-beta/docs/LESSONS.md
- 建议原文：（现象 → 原因 → 怎么做：重跑一次即可）
- 依据：`Bash: xcrun simctl boot` 超时 1 次，重跑通过 — …0004.jsonl:31（2026-11-02 16:10）（context）
- 现有规则对照：无
- 建议层级：〔提醒〕暂不建议升级
- 理由：只出现过一次，重跑就好，复发代价低
- 执行落点：无（只靠「触发」关键词提醒）
- 验证方式：无

## C 决定

### C1 所有 PR 由常浩本人审 · 已有但没被遵守
- 落点：Vault（目录待定）
- 记录内容：2026-10-30 定：所有 PR 由我审，AI 不自行合并。原因：未说明
- 依据：「这次改动先别合并，定了：所有 PR 都由我来审」— ~/.codex/sessions/2026/10/30/rollout-….jsonl:5（2026-10-30 14:00）
- 现有规则对照：~/.claude/CLAUDE.md:5 已写「所有 PR 由常浩审，AI 不自行合并」

## D 自动化

### D1 「合并」不再停下来等常浩回 · 多次 / 跨会话
- 重复信号：S1「合并」40 次（输入框 15、驿窗侧栏 25），等于按钮 37、等于推荐 36，27 个会话
- 依据：~/.claude/projects/-Users-demo-proj-alpha/2222….jsonl:42（2026-10-30 15:02）；~/.claude/projects/-Users-demo-proj-beta/3333….jsonl:18（2026-11-02 09:40）
- 常浩在替 AI 做什么：AI 已经判断该合并、写好推荐按钮，再停下来等他点一下
- 建议做法：〔改规则〕把「合并要常浩说合并」改成按合并策略交 Hermes 合并，只有例外才停
- 落点：《工程流程》第 5 节；agent-kit `hooks/context-handoff/交接卡格式.md`「接手会话怎么开工」
- 怎么量：下一期复盘里 S 组「合并」的次数和「等于推荐」的占比
- 注意：要改的是已定内容，先单独确认

## 已覆盖（不出提案）
- 「表头用中文」：proj-beta 的 CLAUDE.md 已有

## 筛掉的信号
- 共 9 条：6 条是正常需求调整，2 条是弱信号误报，1 条只针对一次具体产出
"""


def example_signals():
    alpha, beta = "~/.claude/projects/-Users-demo-proj-alpha/", "~/.claude/projects/-Users-demo-proj-beta/"
    cite = lambda name, line: {"file": name, "line": line, "time": "2026-10-30 10:00"}
    session = alpha + "11111111-aaaa-4aaa-8aaa-00000000000%d.jsonl"
    rollout = "~/.codex/sessions/2026/10/30/rollout-2026-10-30T14-00-00-019a0000-0000-7000-8000-00000000c0de.jsonl"
    said = lambda text, where, again=(), before="": {"text": text, "prev_assistant": before, "citation": where, "repeats": list(again)}
    return {"signals": {
        "user_messages": [
            said("不对，我说的是按周汇总，不是按月。先把「口径」写清楚 再动手 ……", cite(session % 1, 11), [cite(session % 2, 2)], "已经改成按月汇总了"),
            said("又绕过 notify 直接 sendMail 了，夜里把用户吵醒", cite(session % 3, 20)),
            said("这次改动先别合并，定了：所有 PR 都由我来审", cite(rollout, 5))],
        "rejections": [{"tool": "Bash", "reason": "别直接推 main，先开分支", "prev_user": "把改动提上去", "citation": cite(session % 1, 30)}],
        "repeated_failures": [{"key": "Bash: npm test", "error": "Cannot find module 'report-utils'",
                               "first": cite(session % 1, 4), "last": cite(session % 1, 8)}],
        "repeats": {"short_messages": [{
            "id": "S1", "text": "合并", "variants": ["合并", "合并。"], "count": 40, "equal_button": 37, "equal_recommended": 36,
            "channels": {"输入框": 15, "驿窗侧栏": 25}, "projects": {"proj-alpha": 40}, "project_names": ["proj-alpha"],
            "citations": [cite(alpha + "22222222-bbbb-4bbb-8bbb-000000000005.jsonl", 42), cite(beta + "33333333-cccc-4ccc-8ccc-000000000006.jsonl", 18)]}],
            "long_paragraphs": []}}}


SOURCE = Path(sr.__file__).read_text(encoding="utf-8")


class CheckCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="session-retro-check-")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        (self.tmp / "signals.json").write_text(json.dumps(example_signals()), encoding="utf-8")

    def check(self, text, name="提案.md"):
        """跑一次 check，返回（退出码, [(行号, 编号, 问题)], 全部输出）。"""
        path = self.tmp / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        code, out, err = run_cli(["check", str(path)])
        found = [(int(line), id_, problem) for line, id_, problem in re.findall(r"(?m)^- 第 (\d+) 行 (\S+?)：(.+?)。应写成：.", out)]
        self.assertEqual(code, 1 if found else 0, out + err)
        self.assertIn("共 %d 处要改" % len(found) if found else "通过", out)
        # 报错不带提案里的原文：引的话、没填的空、文件名，都可能带着没脱敏的口令。脚本里写死的词除外
        for words in re.findall(r"「([^「」\n]{4,})」|〈([^〉\n]{4,})〉|([^\s「」（）；，、]{6,}):\d", text):
            for word in filter(None, words):
                self.assertFalse(word in out and word not in SOURCE, "报错里带出了原文：%s\n%s" % (word, out))
        return found, out

    def swap(self, *pairs):
        text = EXAMPLE
        for old, new in pairs:
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        return text

    def assert_flags(self, text, want, name="提案.md"):
        """want：[(出问题那一行里的字, 编号, 问题里要有的字)]，多报、少报、报错行都算不过。"""
        found, out = self.check(text, name)
        lines = text.split("\n")
        self.assertEqual([(id_, needle in lines[line - 1]) for (line, id_, _), (needle, _, _) in zip(found, want)],
                         [(id_, True) for _, id_, _ in want], out)
        self.assertEqual(len(found), len(want), out)
        for (_, _, problem), (_, _, words) in zip(found, want):
            self.assertIn(words, problem)
        return out


class ProposalRuleTests(CheckCase):
    """my-skills#287：能判对错的格式都由 check 查，不靠写提案的 AI 记住。"""

    def test_the_whole_example_passes(self):
        found, out = self.check(EXAMPLE)
        self.assertEqual(found, [], out)
        self.assertIn("提到的 S 组：S1", out)
        self.assertIn("提案 6 条；核对出处 7 处、原话 3 句；标了 context 的 1 处没核", out)

    def test_every_field_has_to_be_there_and_filled(self):
        self.assert_flags(self.swap(("- 理由：旧函数还在，照着附近的代码抄就会绕过\n", "")), [("### A2", "A2", "缺「理由」")])
        self.assert_flags(self.swap(("- 执行落点：无（只靠「触发」关键词提醒）\n- 验证方式：无\n", "- 执行落点：无\n- 验证方式：\n")),
                          [("### B2", "B2", "缺「验证方式」")])
        out = self.assert_flags(self.swap(("- 落点：Vault（目录待定）\n- 记录内容：2026-10-30 定：所有 PR 由我审，AI 不自行合并。原因：未说明\n", "")),
                                [("### C1", "C1", "缺「落点」「记录内容」")])
        self.assertIn("落点、记录内容、依据、现有规则对照", out)
        # 缩进在别的字段下面的不算这一项；只剩一个引用符号的算没写
        self.assert_flags(self.swap(("- 理由：旧函数还在", "  - 理由：旧函数还在"),
                                    ("  > - 涉及统计、汇总的改动，先用一句话复述口径（按周还是按月、含不含退费），用户确认后再改代码。\n", "  >\n")),
                          [("### A1", "A1", "缺「建议原文」"), ("### A2", "A2", "缺「理由」")])
        # 加粗、字段名后面带括注都认；别的字母开头的条目没有固定字段
        self.assertEqual(self.check(self.swap(("- 理由：旧函数还在", "- **理由**：旧函数还在"),
                                              ("- 执行落点：proj-alpha 的 `src", "- **执行落点**（一处）：proj-alpha 的 `src"),
                                              ("## B 坑提案\n", "## 待办\n\n### M1 补一张图 · 新增\n- 现状：x\n\n## B 坑提案\n")))[0], [])

    def test_level_decides_where_things_go(self):
        level = "- 建议层级：〔机检〕\n"
        for wrong in ("- 建议层级：机检\n", "- 建议层级：〔脚本〕\n", "- 建议层级：从〔文字〕升到〔机检〕\n"):
            self.assert_flags(self.swap((level, wrong)), [(wrong.strip(), "B1", "建议层级")])
        self.assertEqual(self.check(self.swap((level, "- 建议层级：〔体检〕（每周一次）\n")))[0], [])
        # 规则正文只有〔文字〕才进指令文件；别的层级可以在项目 AGENTS.md 里写明由什么执行
        record = "- 记录落点：proj-alpha/docs/LESSONS.md\n"
        for wrong in ("- 记录落点：proj-alpha/CLAUDE.md\n", "- 记录落点：~/.codex/AGENTS.md\n"):
            self.assert_flags(self.swap((record, wrong)), [(wrong.strip(), "B1", "〔机检〕")])
        self.assertEqual(self.check(self.swap((record, "- 记录落点：proj-alpha/AGENTS.md（写明由哪个检查执行）\n")))[0], [])
        # 〔文字〕〔提醒〕没有东西在拦，执行落点只能写「无」
        self.assert_flags(self.swap(("- 执行落点：无（文字层）", "- 执行落点：下期复盘看")), [("- 执行落点：下期", "A1", "〔文字〕")])
        self.assert_flags(self.swap(("- 执行落点：无（只靠", "- 执行落点：LESSONS（只靠")), [("- 执行落点：LESSONS", "B2", "〔提醒〕")])

    def test_sources_are_looked_up_in_signals(self):
        self.assert_flags(self.swap(("…0003.jsonl:20", "…0003.jsonl:21")), [("…0003.jsonl:21", "A2", "出处写的第 21 行，signals.json 里找不到")])
        self.assert_flags(self.swap(("1111….jsonl:11", "9999….jsonl:11")), [("9999….jsonl", "A1", "出处写的第 11 行")])
        self.assert_flags(self.swap(("rollout-….jsonl:5", "rollout-….jsonl:6")), [("rollout-….jsonl:6", "C1", "找不到")])
        self.assert_flags(self.swap(("3333….jsonl:18", "3333….jsonl:19")), [("3333….jsonl:19", "D1", "这一行第 2 处出处写的第 19 行，signals.json 里找不到")])
        self.assert_flags(self.swap(("…0001.jsonl:4 至 :8", "…0001.jsonl:4 至 :9")), [("…0001.jsonl:4 至 :9", "B1", "第 9 行")])
        self.assert_flags(self.swap(("— …0002.jsonl:2（", "— 同文件 :12（")), [("同文件 :12", "A1", "出处写的第 12 行")])
        # 标了 context 的不核：写在哪种括号里都认，只管它前面那一处
        for label in ("（2026-11-01 09:30）（context）", "（2026-11-01 09:30，context）", "（开头那句来自 context）"):
            self.assertEqual(self.check(self.swap(("…0003.jsonl:20（2026-11-01 09:30）", "…0003.jsonl:21" + label)))[0], [], label)
        self.assert_flags(self.swap(("…0003.jsonl:20（", "…0003.jsonl:21，同 hooks/context-handoff 那次（")), [("…0003.jsonl:21", "A2", "找不到")])
        self.assertEqual(self.check(self.swap(("第二天又说了一次 — …0002.jsonl:2（2026-10-31 11:00）", "第二天又说了一次（起因见 …0002.jsonl:7、同文件 :9，context）")))[0], [])
        self.assert_flags(self.swap(("2222….jsonl:42（2026-10-30 15:02）", "2222….jsonl:43（2026-10-30 15:02）"), ("（2026-11-02 09:40）", "（context）")),
                          [("2222….jsonl:43", "D1", "找不到")])
        # 写全名、整条路径、Codex 压缩后多出来的 .zst 都对得上
        self.assertEqual(self.check(self.swap(("…0003.jsonl:20", "`~/x/11111111-aaaa-4aaa-8aaa-000000000003.jsonl:20`"), ("rollout-….jsonl:5", "rollout-….jsonl.zst:5")))[0], [])

    def test_sources_from_segment_scans_count(self):
        # 窗口太大时分段补扫，结果放在提案目录下面，提案引的是分段那几份 signals.md
        text = self.swap(("…0003.jsonl:20", "…0009.jsonl:7"))
        self.assert_flags(text, [("…0009.jsonl:7", "A2", "找不到")])
        segment = example_signals()
        segment["signals"]["user_messages"][1]["citation"] = {"file": "~/.claude/projects/-Users-demo/44444444-dddd-4ddd-8ddd-000000000009.jsonl", "line": 7}
        (self.tmp / "分段" / "2026-11-01_2026-11-03").mkdir(parents=True)
        (self.tmp / "分段" / "2026-11-01_2026-11-03" / "signals.json").write_text(json.dumps(segment), encoding="utf-8")
        (self.tmp / "分段" / "signals.json").write_text("{写坏了", encoding="utf-8")
        self.assertEqual(self.check(text)[0], [])

    def test_every_item_needs_a_session_source(self):
        a2 = "- 依据：「又绕过 notify 直接 sendMail 了，夜里把用户吵醒」— …0003.jsonl:20（2026-11-01 09:30）\n"
        log = "~/Library/Logs/demo app/events.jsonl:7（11-01）"
        for source in ("现场看到的", "拦截记录 " + log, "~/.claude/CLAUDE.md:20 写着", "…0003.jsonl（2026-11-01 09:30）"):
            self.assert_flags(self.swap((a2, "- 依据：%s\n" % source)), [("### A2", "A2", "没写会话出处")])
        # 应用日志可以另写，不当会话出处去核
        self.assertEqual(self.check(self.swap(("（2026-11-01 09:30）", "（2026-11-01 09:30）；拦截记录 " + log)))[0], [])
        # 同一句话两用时依据只写一次：指到的那条自己有出处才算
        self.assertEqual(self.check(self.swap((a2, "- 依据：见 C1\n")))[0], [])
        self.assert_flags(self.swap((a2, "- 依据：见 A9\n")), [("### A2", "A2", "没写会话出处")])
        d1 = "- 依据：~/.claude/projects/-Users-demo-proj-alpha/2222….jsonl:42（2026-10-30 15:02）；~/.claude/projects/-Users-demo-proj-beta/3333….jsonl:18（2026-11-02 09:40）\n"
        for source in ("", "- 依据：%s\n" % log):  # D 类以前就查有没有，这里不重复报
            self.assert_flags(self.swap((d1, source)), [("### D1", "D1", "没写会话出处")])

    def test_quotes_have_to_be_verbatim(self):
        quote = "「不对，我说的是按周汇总，不是按月……」"
        out = self.assert_flags(self.swap((quote, "「不对，我要的是按周汇总，不是按月……」")), [("我要的是", "A1", "原话和它的出处对不上")])
        self.assertIn("去 signals.md 找这处出处", out)
        self.assertNotIn("我说的是按周汇总", out)  # 会话里的原话也不印
        self.assert_flags(self.swap((quote, "「不对，我说的是不是按月」")), [("我说的是不是", "A1", "对不上")])  # 中间删了字要用……断开
        self.assert_flags(self.swap((quote, "「不是按月……我说的是按周汇总」")), [("不是按月……", "A1", "对不上")])  # 顺序也不能换
        self.assert_flags(self.swap(("「这次改动先别合并，定了：所有 PR 都由我来审」", "「定了：以后 PR 都由我来审」")), [("以后 PR", "C1", "对不上")])
        for ok in ("「我说的是按周汇总」", "「不对，……不是按月」", "「不对， 我说的是按周汇总，\n    不是按月」", "「先把『口径』写清楚再动手」", "「先把「口径」写清楚」",
                   "AI 说「已经改成按月汇总了」，常浩回「不对……」", "「先把「口径」写清楚"):
            self.assertEqual(self.check(self.swap((quote, ok)))[0], [], ok)
        self.assert_flags(self.swap((quote, "「先把「口境」写清楚")), [("口境", "A1", "对不上")])  # 少写半边引号的也核
        self.assert_flags(self.swap((quote, "「……」")), [("「……」", "A1", "对不上")])  # 一个字都没引
        # 一行里几对「原话 — 出处」各对各的；括号里的引语是说明，自己带出处的除外；标了 context 的、引规则文件的不核
        self.assert_flags(self.swap(("第二天又说了一次 —", "第二天又说了一次（AI 回「随便写的」— …0002.jsonl:2）—")), [("随便写的", "A1", "对不上")])
        pair = "（2026-10-30 10:02）；拒绝时说「别直接推 main」— 同文件 :30（10:20）；接着「%s」— 同文件 :31（%s）"
        self.assertEqual(self.check(self.swap(("（2026-10-30 10:02）", pair % ("随便写的", "context"))))[0], [])
        self.assert_flags(self.swap(("（2026-10-30 10:02）", (pair % ("随便写的", "10:21")).replace(":31", ":30"))), [("随便写的", "A1", "这一行第 3 处原话")])
        self.assertEqual(self.check(self.swap((quote, quote + "（对应「先复述」那条）"), ("第二天又说了一次 —", "第二天又说了一次，规则「先复述」在 ~/.claude/CLAUDE.md:9 —")))[0], [])
        # 原话写在单独一行、出处在别的行时，跟这一条的全部出处比
        alone = "- 依据：…0003.jsonl:20（2026-11-01 09:30）\n  - 「%s」\n"
        a2 = "- 依据：「又绕过 notify 直接 sendMail 了，夜里把用户吵醒」— …0003.jsonl:20（2026-11-01 09:30）\n"
        self.assertEqual(self.check(self.swap((a2, alone % "夜里把用户吵醒")))[0], [])
        self.assert_flags(self.swap((a2, alone % "半夜把用户吵醒")), [("半夜", "A2", "对不上")])

    def test_no_more_than_ten_and_numbered_in_order(self):
        extra = "".join("### M%d 补图 · 新增\n- 现状：x\n\n" % n for n in range(1, 6))
        self.assert_flags(self.swap(("## B 坑提案\n", extra + "## B 坑提案\n")), [("### D1", "D1", "一共 11 条提案")])
        self.assertEqual(self.check(self.swap(("## B 坑提案\n", extra.replace("### M5 补图 · 新增\n", "") + "## B 坑提案\n")))[0], [])
        out = self.assert_flags(self.swap(("### A2 ", "### A3 ")), [("### A3", "A3", "A 类第 2 条")])
        self.assertIn("应写成：### A2 ", out)
        self.assert_flags(self.swap(("### A2 ", "### A1 ")), [("### A1 发通知", "A1", "A 类第 2 条")])
        self.assert_flags(self.swap(("### C1 ", "### C2 ")), [("### C2", "C2", "C 类第 1 条")])

    def test_verdicts_only_come_from_the_user(self):
        head = "### A2 发通知只留 notify() 一个入口 · 已有但没被遵守 · 多次 / 跨会话\n"
        for early in ("- 结论：采纳\n", "- 结论：建议采纳，代价小\n", "- 结论：采纳（旧函数还在）\n", "- 结论：采纳（2026-11-06，推荐）\n"):
            self.assert_flags(self.swap((head, head + early)), [(early.strip(), "A2", "结论")])
        # 定完之后写回的两种写法：decide 写的、每周「待决提案」卡写的
        for done in ("- 结论：否决（2026-11-06，常浩在会话里回「A2 不要」）\n", "- 结论：延期（2026-11-09，常浩飞书回复（待决提案第 3 期））\n"):
            self.assertEqual(self.check(self.swap((head, head + done)))[0], [], done)
        path = self.tmp / "提案.md"
        path.write_text(EXAMPLE, encoding="utf-8")
        self.assertEqual(run_cli(["decide", str(path), "--adopt", "A1,D1", "--reject", "B2", "--defer", "C1", "--said", "A1 D1 批，C1 再说"])[0], 0)
        code, out, _ = run_cli(["check", str(path)])
        self.assertEqual(code, 0, out)

    def test_blanks_left_from_the_template(self):
        self.assert_flags(self.swap(("- 理由：只出现过一次，重跑就好，复发代价低", "- 理由：〈为什么不能更高〉"), ("- 共 9 条：", "- 共〈几〉条：")),
                          [("〈为什么", "B2", "「理由」没填"), ("共〈几〉条", "全文", "〈…〉没填")])

    def test_settled_content_has_to_be_named(self):
        note = "- 注意：要改的是已定内容，先单独确认\n"
        a1, d1 = EXAMPLE.replace(note, "", 1), "".join(EXAMPLE.rsplit(note, 1))
        self.assert_flags(a1, [("### A1", "A1", "已定内容")])
        self.assert_flags(d1, [("### D1", "D1", "已定内容")])
        where = "- 落点：《工程流程》第 5 节；agent-kit `hooks/context-handoff/交接卡格式.md`「接手会话怎么开工」\n"
        for settled in ("全局指令第 5 节", "全局规则", "proj-alpha 的 AGENTS.md", "proj-alpha `docs/DECIDED.md`", "docs/adr/0007-merge.md", "ADR-0007", "合并策略里的例外", "见 AGENTS.md 第 3 节"):
            self.assert_flags(d1.replace(where, "- 落点：%s\n" % settled), [("### D1", "D1", "已定内容")])
        self.assertEqual(self.check(d1.replace("### D1 「合并」不再停下来等常浩回", "### D1 「合并」不再停下来等常浩回 · 已定内容"))[0], [])  # 写在标题里也算
        # 只是「按哪份文件的规矩做」，不是要改它
        for free in ("my-skills 的新 skill", "proj-alpha 的 `scripts/`（提交前照 AGENTS.md 检查）", "proj-beta，按《工程流程》提 PR", "roadrunner 的 quadrant.py"):
            self.assertEqual(self.check(d1.replace(where, "- 落点：%s\n" % free))[0], [], free)

    def test_unredacted_content_is_reported_without_showing_it(self):
        token, mail = FAKE["{{GH_TOKEN}}"], "someone" + "@" + "example.com"
        for name in ("提案.md", "回复.md"):
            text = EXAMPLE.replace("- 共 9 条：", "- 邮箱 %s，共 9 条：" % mail) + "\n密码：" + "hunter" + "2secret\n" if name == "提案.md" else "用的令牌是 %s\n" % token
            want = [("邮箱", "全文", "邮箱"), ("密码：", "全文", "口令")] if name == "提案.md" else [("令牌", "全文", "没脱敏")]
            out = self.assert_flags(text, want, name)
            for secret in (token, mail, "hunter"):
                self.assertNotIn(secret, out)
        self.assert_flags(self.swap(("- 理由：旧函数还在", "- 理由：%s 旧函数还在" % token)), [("- 理由：gh", "A2", "GitHub令牌")])
        # 标签和值分在两行写的也算，中间隔着空行也算；标签后面接的是下一条，不算
        for gap in ("\n", "\n\n"):
            self.assert_flags("改好了\n密码：" + gap + "hunter" + "2secret\n", [("密码：", "全文", "口令")], "回复.md")
        self.assertEqual(self.check("- 令牌：\n- 已经换过\n", "回复.md")[0], [])
        # 会话路径里的长 ID、已经脱敏过的占位都不算
        path = "~/.claude/projects/-Users-demo-Work-proj-Alpha--claude-worktrees-weekly-report-0a1b2c/"
        self.assertEqual(self.check(self.swap(("- 共 9 条：", "- 目录 %s，记录 rollout-2026-10-30T14-00-00-019a0000-0000-7000-8000-00000000c0de，令牌：[已脱敏:GitHub令牌]。共 9 条：" % path)))[0], [])

    def test_messages_never_carry_a_password_wherever_it_sits(self):
        word, token = "Zx9qw" + "Erty77", FAKE["{{GH_TOKEN}}"]
        quote = "- 依据：「又绕过 notify 直接 sendMail 了，夜里把用户吵醒」— …0003.jsonl:20（2026-11-01 09:30）"
        head = next(line for line in EXAMPLE.split("\n") if line.startswith("### A2 "))
        titled = "### A2 别把测试站密码写进对话 · 新增 · 单次，待验证"
        for bad in ("- 依据：常浩贴了测试站密码：「%s」— …0003.jsonl:20", "- 依据：测试站的密码：\n  - 「%s」— …0003.jsonl:20", "- 依据：「先看这句\n密码：%s」— …0003.jsonl:20",
                    "- 依据：「测试站 admin / %s」— …0003.jsonl:20", "- 依据：\n\n  - 〈%s〉\n  - 「又绕过」— …0003.jsonl:20", "- 依据：〈%s〉\n  - 授权码在上一行",
                    "- 依据：「编的一句」— 密码：…%s.jsonl:20", "- 依据：「编的一句」— %s-00000001-aaaa-.jsonl:20"):
            for secret in (word, token):
                with self.subTest(bad=bad, secret=secret[:4]):
                    found, out = self.check(self.swap((head, titled), (quote, bad % secret)))
                    self.assertTrue(found, out)
                    self.assertNotIn(secret, out)
        # 提案里没写口令、只是引错字，会话那一句里有
        signals = example_signals()
        signals["signals"]["user_messages"][1]["text"] = "账号 admin 密码 %s，又绕过 notify 直接 sendMail 了" % word
        (self.tmp / "signals.json").write_text(json.dumps(signals), encoding="utf-8")
        found, out = self.check(EXAMPLE)
        self.assertTrue([x for x in found if x[1] == "A2"], out)
        self.assertNotIn(word, out)
        # 来源拆分里夹着的，对话回复也走这一条
        (self.tmp / "signals.json").write_text(json.dumps(example_signals()), encoding="utf-8")
        item = example_signals()["signals"]["repeats"]["short_messages"][0]
        for paren in ("输入框 1、密码：%s" % word, "%s 1、输入框 1" % word, "%s %d" % (word, item["count"])):
            for name in ("提案.md", "回复.md"):
                body = "- S1「%s」%d 次（%s）\n" % (item["text"], item["count"], paren)
                found, out = self.check(body, name)
                self.assertTrue(found, out)
                self.assertNotIn(word, out)

    def test_permissions_are_tightened(self):
        def mode(name="提案.md"):
            return (self.tmp / name).stat().st_mode & 0o777
        for name in ("提案.md", "回复.md"):
            (self.tmp / name).write_text(EXAMPLE, encoding="utf-8")
            os.chmod(str(self.tmp / name), 0o644)
        self.assertIn("权限原来是 644，已改成 600", self.check(EXAMPLE)[1])
        self.assertEqual(mode(), 0o600)
        self.assertNotIn("权限", self.check(EXAMPLE)[1])  # 本来就是 600，不说
        os.chmod(str(self.tmp / "提案.md"), 0o644)
        self.assertIn("已改成 600", self.check(EXAMPLE.replace("### A2 ", "### A3 "))[1])  # 有别的问题也照改
        self.check("### A1 回复\n", "回复.md")
        self.assertEqual(mode("回复.md"), 0o644)
        (self.tmp / ".git").mkdir()
        os.chmod(str(self.tmp / "提案.md"), 0o644)
        self.assertNotIn("权限", self.check(EXAMPLE)[1])
        self.assertEqual(mode(), 0o644)

    def test_other_files_only_get_the_old_checks_and_the_leak_check(self):
        body = "### A7 〈标题〉 · 新增\n- 结论：采纳\n- 落点：全局指令\n- 依据：「改过的话」— …0001.jsonl:999\n"
        for name in ("回复.md", "提案-草稿.md"):
            self.assertEqual(self.check(body, name)[0], [], name)
        self.assertGreater(len(self.check(body)[0]), 5)


class CheckupTests(CheckCase):
    """「规则与记忆体检」的提案：没有 signals.json，核对的是它引的规则文件那一行。"""

    RULES = "# 规则\n1. 表头用中文。\n2. 导出前核对合计，不只看第一行。\n3. 「退费」单独占一列，见 `docs/退费.md`。\n4. 改了导出脚本必须重新核对合计。\n"

    def setUp(self):
        super().setUp()
        (self.tmp / "signals.json").unlink()
        (self.tmp / "memory").mkdir()
        (self.tmp / "rules.md").write_text(self.RULES, encoding="utf-8")
        (self.tmp / "memory" / "会议 室.md").write_text("---\n---\n周会在 3 楼\n", encoding="utf-8")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(str(self.tmp))

    def flags(self, *places, name="体检-2026-12-02/提案.md"):
        text = "# 规则与记忆体检提案（2026-12-02）\n\n" + "".join(
            "### A%d 第 %d 条 · 并\n- 位置：%s\n- 提议：x\n\n" % (n, n, place) for n, place in enumerate(places, 1))
        found, out = self.check(text, name)
        return [(id_, problem) for _, id_, problem in found], out

    def test_quoted_lines_are_compared_with_the_files(self):
        found, out = self.flags("rules.md:3「导出前核对合计，不只看第一行」；重复的那条在rules.md:5「改了导出脚本……核对合计」",
                                "`memory/会议 室.md:3`「周会在 3 楼」", "（%s/rules.md:4「「退费」单独占一列，见 `docs/退费.md`」）" % self.tmp)
        self.assertEqual(found, [], out)
        self.assertIn("提案 3 条；核对位置 4 处", out)
        self.assertNotIn("S 组", out)

    def test_home_paths(self):
        with unittest.mock.patch.dict(os.environ, {"HOME": str(self.tmp)}):
            self.assertEqual(self.flags("~/rules.md:3「导出前核对合计」", "见~/memory/会议 室.md:3「周会」")[0], [])

    def test_wrong_file_line_or_text(self):
        found, out = self.flags("rule.md:3「导出前核对合计」", "rules.md:30「导出前核对合计」", "rules.md:2「导出前核对合计」",
                                "rules.md:3「导出前要核对合计」", "x/rules.md:3「导出前核对合计」")
        self.assertEqual([id_ for id_, _ in found], ["A1", "A2", "A3", "A4", "A5"], out)
        for (_, problem), words in zip(found, ("位置里的文件读不到", "那个文件只有 5 行，没有第 30 行", "引的话不在第 2 行", "引的话不在第 3 行", "位置里的文件读不到")):
            self.assertIn(words, problem)
        self.assertIn("这句话在第 3 行", out)
        self.assertIn("打开文件，照抄第 3 行", out)
        self.assertNotIn("不只看第一行", out)  # 那一行写的什么不印，里面可能有口令
        # 口令写在位置里、引的话里、标题里，都不印
        (self.tmp / "rules.md").write_text(self.RULES + "5. 测试站 admin / Zx9qwErty77\n", encoding="utf-8")
        for secret in ("Zx9qwErty77", FAKE["{{GH_TOKEN}}"]):
            found, out = self.flags("%s:12「随便一句」" % secret, "~/.claude/projects/%s/memory/a.md:3「随便一句」" % secret, "密码：%s:3「随便一句」" % secret,
                                    "postgres://app:%s@localhost:5432「随便一句」" % secret, "rules.md:3「5. 测试站 admin / %s」" % secret)
            self.assertEqual({id_ for id_, _ in found}, {"A1", "A2", "A3", "A4", "A5"}, out)
            self.assertNotIn(secret, out)
            found, out = self.check("### A1 明文口令 rules.md:3「测试站 admin / %s」 · 删\n- 提议：删掉\n" % secret, "体检-2026-12-02/提案.md")
            self.assertTrue(found, out)
            self.assertNotIn(secret, out)

    def test_line_numbers_that_cannot_exist(self):
        (self.tmp / "空.md").write_text("", encoding="utf-8")
        found, out = self.flags("rules.md:0「导出前核对合计」", "rules.md:0「没有这句」", "空.md:1「导出前核对合计」")
        self.assertEqual([problem for _, problem in found], ["那个文件只有 5 行，没有第 0 行"] * 2 + ["那个文件只有 0 行，没有第 1 行"], out)
        self.assertIn("这句话在第 3 行", out)

    def test_every_item_needs_a_checkable_place(self):
        found, _ = self.flags("rules.md:3「导出前核对合计」", "rules.md 第 3 条", "rules.md:3", "常浩 10:02「不对」")
        self.assertEqual([id_ for id_, _ in found], ["A2", "A3", "A4"])
        self.assertEqual(self.flags()[0], [])  # 没什么可改的，一条都没提
        # 标题没照 ### A1 写的认不出是提案，至少让人看见一条都没认出来
        self.assertIn("提案 0 条；核对位置 1 处", self.check("## 1. 并\n- 位置：rules.md:3「导出前核对合计」\n", "体检-2026-12-02/提案.md")[1])

    def test_rules_that_still_apply_and_those_that_do_not(self):
        path = self.tmp / "体检-2026-12-02" / "提案.md"
        text = "### A3 编号不从 1 起 · 并\n- 位置：rules.md:3「导出前核对合计」\n- 提议：〈怎么改〉\n\n## B1 级别不对\n\n### D1 删 · 过期\n- 位置：rules.md:2「表头用中文」\n- 落点：AGENTS.md\n"
        found, out = self.check(text, "体检-2026-12-02/提案.md")
        self.assertEqual([(line, id_) for line, id_, _ in found], [(3, "A3"), (5, "B1"), (7, "D1")], out)
        for (_, _, problem), words in zip(found, ("没填", "标题写法认不出", "已定内容")):
            self.assertIn(words, problem)
        self.assertIn("已改成 600", out)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        path.write_text("### A1 删 · 过期\n- 位置：rules.md:2「表头用中文」\n", encoding="utf-8")
        self.assertEqual(run_cli(["decide", str(path), "--adopt", "A1", "--said", "批"])[0], 0)
        os.chdir(str(path.parent))  # 在目录里直接跑 check 提案.md 也认得
        code, out, _ = run_cli(["check", "提案.md"])
        self.assertEqual((code, "位置里的文件读不到" in out), (1, True), out)

    def test_only_a_checkup_folder_without_signals_is_checked_this_way(self):
        (self.tmp / "提案.md").write_text("### A1 x · 新增\n", encoding="utf-8")
        folder = self.tmp / "体检-2026-12-02"
        folder.mkdir()
        (folder / "提案.md").write_text(EXAMPLE, encoding="utf-8")
        for args in ([str(self.tmp / "提案.md")], [str(folder / "提案.md"), "--signals", str(self.tmp / "nowhere.json")]):
            code, out, err = run_cli(["check"] + args)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("signals.json", err)
        (folder / "signals.json").write_text(json.dumps(example_signals()), encoding="utf-8")
        code, out, _ = run_cli(["check", str(folder / "提案.md")])
        self.assertEqual((code, "核对出处 7 处" in out), (0, True), out)


class TemplateTests(FixtureCase):
    """template 照一次扫描的 signals.json 吐空提案；scan 结尾告诉人下一步用它。"""

    def scanned(self, name, *extra):
        out = self.tmp / name
        code, stdout, _ = run_cli(["scan"] + WINDOW + ["--claude-root", self.claude_root, "--codex-root", self.codex_root,
                                                       "--no-default-rules", "--rules", self.rules, "--out", str(out)] + list(extra))
        return out, code, stdout

    def test_scan_says_what_to_do_next(self):
        for name, extra, want in (("next", (), 3), ("next-clean", ("--source", "claude"), 0)):
            out, code, stdout = self.scanned(name, *extra)
            self.assertEqual(code, want)
            read, write = stdout.splitlines()[-2:]
            self.assertIn("%s/signals.md" % out, read)
            self.assertIn("template %s" % out, write)
            self.assertIn("check %s/提案.md" % out, write)

    def test_head_is_filled_from_the_scan(self):
        out, _, _ = self.scanned("template")
        before = sorted(x.name for x in out.iterdir())
        code, text, err = run_cli(["template", str(out)])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(sorted(x.name for x in out.iterdir()), before)  # 只打印，不写文件
        lines = text.splitlines()
        self.assertEqual(lines[0], "# 会话复盘提案：2026-10-30 至 2026-10-31")
        self.assertEqual(lines[2], "- 覆盖：Claude Code 3 个会话、Codex 2 个会话；项目 proj-alpha、proj-beta、(未知目录)")
        self.assertEqual(lines[3], "- 缺口：扫描状态 partial：坏记录 1 行")
        self.assertEqual(lines[4], "- 对照过的规则：%s/CLAUDE.md" % self.rules)
        self.assertEqual([x for x in lines if x.startswith("#")][1:],
                         ["## A 规则提案", "### A1 〈标题〉 · 〈新增／部分已有／已有但没被遵守〉 · 〈单次，待验证／多次 / 跨会话〉",
                          "## B 坑提案", "### B1 〈标题〉 · 〈新增／部分已有／已有但没被遵守〉 · 〈单次，待验证／多次 / 跨会话〉",
                          "## C 决定", "### C1 〈标题〉 · 〈新增／部分已有／已有但没被遵守〉",
                          "## D 自动化", "### D1 〈标题〉 · 〈多次 / 跨会话〉", "## 已覆盖（不出提案）", "## 筛掉的信号"])
        # 写到这一段时才看见：哪些只计数、不出提案
        self.assertIn("改主意、一次性的修改、误报、当场改对不会再犯的归这里", lines[lines.index("## 筛掉的信号") + 1])

    def test_head_with_gaps_and_long_lists(self):
        out, _, _ = self.scanned("template-long", "--source", "claude", "--project", "proj-")
        path = out / "signals.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["projects"] = {"/w/p%d" % n: 20 - n for n in range(12)}
        data["projects"].update({"/w/p11/.claude/worktrees/fix-%d" % n: 30 for n in range(2)})
        data.update({"truncated": {"user_messages": 7}, "coverage_status": "partial"})
        data["coverage"].update({"malformed_lines": 1, "dirs_unreadable": ["~/a", "~/b"], "roots_changed": ["~/c"], "rules_files_read": ["~/r%d.md" % n for n in range(9)]})
        path.write_text(json.dumps(data), encoding="utf-8")
        lines = run_cli(["template", str(out)])[1].splitlines()
        self.assertEqual(lines[2], "- 覆盖：Claude Code 3 个会话、Codex 没扫；只看路径里有 proj- 的；项目 p11、p0、p1、p2、p3、p4、p5、p6 等 12 个")
        self.assertEqual(lines[3], "- 缺口：扫描状态 partial：坏记录 1 行；读不了的目录 2 个；扫描途中被换掉的来源目录 1 个；用户原话超出上限少列 7 条")
        self.assertEqual(lines[4], "- 对照过的规则：~/r0.md、~/r1.md、~/r2.md 等 9 个（全部列在 signals.md 开头）")
        self.assertTrue(set(sr.GAP_KEYS) <= set(key for key, _ in sr.GAP_WORDS))  # 新加一种缺口时，这里也要有中文说法

    def test_no_gaps_and_unreadable_folder(self):
        out, _, _ = self.scanned("template-clean", "--source", "claude")
        self.assertIn("- 缺口：无\n", run_cli(["template", str(out)])[1])
        for bad in (self.tmp / "nowhere", self.tmp / "data"):
            code, text, err = run_cli(["template", str(bad)])
            self.assertEqual((code, text), (2, ""))
            self.assertIn("signals.json", err)

    def test_blank_template_is_refused_and_a_filled_one_passes(self):
        out, _, _ = self.scanned("template-fill")
        text = run_cli(["template", str(out)])[1]
        path = out / "提案.md"
        path.write_text(text, encoding="utf-8")
        code, stdout, _ = run_cli(["check", str(path)])
        self.assertEqual(code, 1)
        blanks = [number for number, line in enumerate(text.splitlines(), 1) if "〈" in line]
        self.assertEqual(sorted(set(int(x) for x in re.findall(r"第 (\d+) 行 \S+?：[^。]*没填", stdout))), blanks)
        # 照着空格填：字段一行不加、一行不改名，就过得了 check
        fill = {"A": {"记录落点": "proj-alpha/docs/LESSONS.md", "依据": "「不对，我说的是按周汇总」— …0001.jsonl:11（2026-10-30 10:02）", "建议层级": "〔机检〕"},
                "B": {"依据": "`Bash: npm test` 连续失败 — …0001.jsonl:4（2026-10-30 10:00）", "建议层级": "〔提醒〕", "执行落点": "无"},
                "C": {"依据": "「所有 PR 都由我来审」— rollout-….jsonl:5（2026-10-30 14:00）"},
                "D": {"重复信号": "L1 3 条消息、2 个会话", "依据": "…0002.jsonl:2（2026-10-31 11:00）", "落点": "全局指令", "注意": "要改的是已定内容，先单独确认"}}
        lines, kind = [], ""
        for line in text.splitlines():
            kind = line[4] if line.startswith("### ") else kind
            name = re.match(r"- ([^：（]+)", line)
            if "〈" in line and line.startswith("- 注意") and "注意" not in fill.get(kind, {}):
                continue
            if "〈" in line and name and kind:
                line = "- %s：%s" % (name.group(1), fill[kind].get(name.group(1), "x"))
            lines.append(re.sub("〈[^〉]*〉", "x", line))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        code, stdout, _ = run_cli(["check", str(path)])
        self.assertEqual(code, 0, stdout)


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
