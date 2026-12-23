#!/usr/bin/env python3
"""skill-evolution 测试：只用 make_fixture.py 生成的合成会话，不碰任何真实会话。

运行：python3 -m unittest discover -s skills/skill-evolution/tests -v
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))

import make_fixture  # noqa: E402
import skill_evolution as se  # noqa: E402


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = se.main(argv)
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    with_zst = False

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="skill-evolution-test-"))
        cls.root = make_fixture.build(cls.tmp / "week", with_zst=cls.with_zst)
        cls.has_zst = any(cls.root.joinpath("codex").rglob("*.jsonl.zst"))
        cls.out = cls.tmp / "out"
        cls.code, cls.stdout, cls.stderr = run_cli(cls.argv(cls.out))
        cls.result = json.loads((cls.out / "sessions.json").read_text(encoding="utf-8"))
        cls.markdown = (cls.out / "sessions.md").read_text(encoding="utf-8")
        cls.by_sid = {s["session_id"]: s for s in cls.result["sessions"]}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(str(cls.tmp), ignore_errors=True)

    @classmethod
    def argv(cls, out, *extra):
        return ["scan", "--start", "2026-11-02", "--end", "2026-11-09", "--claude-root", str(cls.root / "claude"),
                "--codex-root", str(cls.root / "codex"), "--skills-root", str(cls.root / "skills"),
                "--own-skills-root", str(cls.root / "skills"), "--out", str(out)] + list(extra)


class ScanCase(Base):
    def test_exit_and_counts(self):
        self.assertEqual(self.code, 0, self.stderr)
        self.assertEqual(len(self.result["sessions"]), 11 if self.has_zst else 10)
        self.assertEqual(self.result["coverage"]["sessions_claude"], 9)
        self.assertEqual(self.result["coverage"]["sessions_codex"], 2 if self.has_zst else 1)
        self.assertEqual(self.result["coverage"]["sessions_without_human"], 1)
        self.assertNotIn("dispatch-1", self.by_sid)
        self.assertEqual(self.result["gaps"], [])

    def test_projects_group_worktree_back_to_repo(self):
        self.assertEqual(self.by_sid["push-2"]["project"], "sidebar")
        self.assertEqual(sum(1 for s in self.result["sessions"] if s["project"] == "sidebar"), 3)
        self.assertEqual(self.result["projects"][0], "sidebar")  # 发话最多的项目排最前
        self.assertIn("### sidebar（3 个会话", self.markdown)

    def test_ids_unique_and_ordered(self):
        ids = [s["id"] for s in self.result["sessions"]]
        self.assertEqual(ids, ["H%02d" % n for n in range(1, 11)])

    def test_session_summary_fields(self):
        push = self.by_sid["push-3"]
        self.assertIn("收集这周的需求反馈", push["first"]["text"])
        self.assertEqual(push["user_messages"], 2)
        self.assertEqual(push["tool_calls"], 3)
        self.assertEqual(len(push["strong_corrections"]), 1)
        keys = [k for k, _ in push["footprint"]]
        self.assertIn("Bash: lark-cli im +messages-search", keys)
        self.assertIn("Write: 推进说明.md", keys)

    def test_redaction(self):
        self.assertNotIn(make_fixture.FAKE_KEY, self.markdown)
        self.assertNotIn(make_fixture.FAKE_KEY, json.dumps(self.result, ensure_ascii=False))
        self.assertIn("[已脱敏", self.by_sid["push-3"]["later"][0]["text"])

    def test_session_started_before_window_shows_original_request(self):
        early = self.by_sid["early-1"]
        self.assertTrue(early["began_before"])
        self.assertEqual(early["first"]["text"], "搭一个周报生成器")
        self.assertEqual([m["text"] for m in early["later"]], ["继续"])
        self.assertEqual(early["tool_calls"], 1)  # 只算窗口内的
        self.assertIn("起始请求（会话始于窗口前）：「搭一个周报生成器」", self.markdown)

    def test_skill_usage(self):
        usage = {row["skill"]: row for row in self.result["usage"]}
        self.assertEqual(sorted(usage), ["matt-flow", "ui-styles"])  # /model 不是 skill，不算
        ui = usage["ui-styles"]
        self.assertEqual((ui["calls"], ui["sessions"]), (2, 2))
        self.assertEqual(dict(ui["how"]), {"Skill 工具": 1, "斜杠命令": 1})
        self.assertEqual(len(ui["after_corrections"]), 1)
        self.assertIn("细线", ui["after_corrections"][0]["text"])
        flow = usage["matt-flow"]
        self.assertEqual((flow["calls"], flow["sessions"]), (2, 2))  # 派单会话 1 次 + Codex 同一会话读两遍只算 1 次
        self.assertTrue(ui["own"])
        self.assertEqual(self.by_sid["page-1"]["skills"], ["ui-styles"])

    def test_skill_call_and_later_lines_are_cited(self):
        page = self.by_sid["page-1"]
        self.assertEqual(page["skill_calls"], [{"name": "ui-styles", "line": 2, "how": "Skill 工具"}])
        self.assertIn("skill：ui-styles×1（行 2）", self.markdown)
        self.assertIn("「不对，说了用细线风格，你怎么用了柔光」（行 %d）" % page["later"][0]["line"], self.markdown)
        self.assertIn("会话编号是 H01、H02", self.markdown)

    def test_fixture_excel_aura_description_has_no_trigger_word(self):
        # 样例的用意是「说明里没有这类说法，所以没触发」；说明里一旦有「美化」，该提的就变成转规则（盲测第 1 轮）
        self.assertNotIn("美化", make_fixture.SKILLS["excel-aura"])

    def test_unused_own_skills(self):
        self.assertEqual(self.result["unused_own"], [])
        self.assertEqual(self.result["created_unknown"], ["excel-aura", "idle-skill"])
        self.assertEqual(self.result["built_after_window"], [])  # 查不到时间必须单列
        self.assertIn("`excel-aura`、`idle-skill`", self.markdown)

    def test_output_is_private(self):
        self.assertEqual(os.stat(str(self.out / "sessions.md")).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(str(self.out)).st_mode & 0o777, 0o700)

    def test_exclude_and_project_filter(self):
        out = self.tmp / "out-filter"
        code, _, err = run_cli(self.argv(out, "--project", "sidebar", "--exclude-session", "push-1"))
        self.assertEqual(code, 0, err)
        sessions = json.loads((out / "sessions.json").read_text(encoding="utf-8"))["sessions"]
        self.assertEqual(sorted(s["session_id"] for s in sessions), ["push-2", "push-3"])

    def test_refuses_git_repo(self):
        repo = self.tmp / "repo"
        (repo / ".git").mkdir(parents=True)
        code, _, err = run_cli(self.argv(repo / "out"))
        self.assertEqual(code, 2)
        self.assertIn("拒绝写入", err)

    def test_noise_tools_not_in_footprint(self):
        class Event(object):
            def __init__(self, tool, key):
                self.tool, self.key = tool, key
        retro = se.load_retro()
        self.assertIsNone(se.footprint_key(retro, Event("mcp__ccd_turn__update_plan", "mcp__ccd_turn__update_plan")))
        self.assertEqual(se.footprint_key(retro, Event("Bash", "Bash: ")), "Bash（其他）")
        self.assertTrue(se.footprint_key(retro, Event("Bash", "Bash: " + "x" * 200)).endswith("…"))


class ZstGapCase(Base):
    with_zst = True

    def test_compressed_codex_files_are_read_without_gap(self):
        if not self.has_zst:
            self.skipTest("没有 compression.zstd 或 zstd 命令，无法生成有效压缩夹具")
        self.assertEqual(self.code, 0)
        self.assertNotIn("codex_zst_unread", self.result["coverage"])
        self.assertNotIn("codex_zst_unread", self.result["gaps"])
        self.assertIn("压缩会话读取验证", self.markdown)

    def test_skill_call_is_extracted_from_compressed_codex_session(self):
        if not self.has_zst:
            self.skipTest("没有 compression.zstd 或 zstd 命令，无法生成有效压缩夹具")
        self.assertEqual(self.code, 0)
        usage = {row["skill"]: row for row in self.result["usage"]}
        self.assertIn("idle-skill", usage)
        self.assertEqual((usage["idle-skill"]["calls"], usage["idle-skill"]["sessions"]), (1, 1))
        self.assertEqual(dict(usage["idle-skill"]["how"]), {"路径线索，未证实采用": 1})
        codex_2 = self.by_sid["codex-2"]
        self.assertTrue(codex_2["file"].endswith(".jsonl.zst"), codex_2["file"])
        self.assertEqual(codex_2["skills"], ["idle-skill"])
        self.assertNotIn("codex_zst_unread", self.result["coverage"])

    def test_unavailable_decompressors_still_report_gap(self):
        if not self.has_zst:
            folder = self.root / "codex" / "2026" / "11" / "04"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "rollout-2026-11-04T12-00-00-codex-2.jsonl.zst").write_bytes(b"fixture for unavailable decoder")
        retro = se.load_retro()
        with unittest.mock.patch.object(retro, "_zstd", None), unittest.mock.patch.object(retro, "_zstd_binary", return_value=None):
            out = self.tmp / "out-no-zstd"
            code, _, err = run_cli(self.argv(out))
        result = json.loads((out / "sessions.json").read_text(encoding="utf-8"))
        self.assertEqual(code, 3, err)
        self.assertEqual(result["coverage"]["codex_zst_unread"], 1)
        self.assertIn("codex_zst_unread", result["gaps"])


class UnreadableDirCase(Base):
    def test_own_root_required_even_with_default_skill_search(self):
        own = self.root / "own"
        original = Path.iterdir
        def listed(path):
            if path == own and own.exists():
                raise PermissionError("synthetic denied")
            return original(path)
        with unittest.mock.patch.dict(os.environ, HOME=str(self.tmp)), \
                unittest.mock.patch.object(se, "SKILLS_DIR", self.root / "skills"), \
                unittest.mock.patch.object(Path, "iterdir", listed):
            for gap in ("roots_missing", "dirs_unreadable"):
                with self.subTest(gap=gap):
                    if gap == "dirs_unreadable":
                        own.mkdir()
                    out = self.tmp / ("out-own-" + gap)
                    args = self.argv(out)
                    pos = args.index("--skills-root")
                    del args[pos:pos+2]
                    args[args.index("--own-skills-root") + 1] = str(own)
                    code, _, err = run_cli(args)
                    self.assertEqual(code, 3, err)
                    result = json.loads((out / "sessions.json").read_text(encoding="utf-8"))
                    self.assertEqual(result["gaps"], [gap])
                    self.assertEqual(result["coverage"][gap], [se.load_retro().short_path(own)])

    def test_own_skill_root_does_not_extend_search_and_missing_path_is_counted_once(self):
        own = self.root / "other-skills"
        out = self.tmp / "out-both-missing"
        code, _, err = run_cli(self.argv(out, "--own-skills-root", str(own), "--skills-root", str(own)))
        self.assertEqual(code, 3, err)
        result = json.loads((out / "sessions.json").read_text(encoding="utf-8"))
        self.assertEqual(result["coverage"]["roots_missing"], [se.load_retro().short_path(own)])
        (own / "not-installed").mkdir(parents=True)
        (own / "not-installed" / "SKILL.md").touch()
        out = self.tmp / "out-only-own"
        code, _, err = run_cli(self.argv(out, "--own-skills-root", str(own)))
        self.assertEqual(code, 0, err)
        self.assertNotIn("not-installed", (out / "sessions.json").read_text(encoding="utf-8"))

    def test_missing_explicit_skill_root_is_a_gap_even_with_another_valid_root(self):
        out = self.tmp / "out-missing-skills"
        missing = self.root / "missing-skills"
        code, _, err = run_cli(self.argv(out, "--skills-root", str(missing)))
        self.assertEqual(code, 3, err)
        result = json.loads((out / "sessions.json").read_text(encoding="utf-8"))
        self.assertIn("roots_missing", result["gaps"])
        self.assertIn(se.load_retro().short_path(missing), result["coverage"]["roots_missing"])
        self.assertEqual(result["usage"], self.result["usage"])

    def test_unreadable_explicit_skill_root_is_a_gap(self):
        out = self.tmp / "out-unreadable-skills"
        root = self.root / "skills"
        original = Path.iterdir
        def listed(path):
            if path == root:
                raise PermissionError("synthetic denied")
            return original(path)
        with unittest.mock.patch.object(Path, "iterdir", listed):
            code, _, err = run_cli(self.argv(out))
        self.assertEqual(code, 3, err)
        result = json.loads((out / "sessions.json").read_text(encoding="utf-8"))
        self.assertIn("dirs_unreadable", result["gaps"])
        self.assertEqual(result["coverage"]["dirs_unreadable"], [se.load_retro().short_path(root)])

    def test_unreadable_session_dir_is_a_gap(self):
        # my-skills#190：和 session-retro 共用目录遍历，列不出的目录要进缺口列表，不能静默当成完整
        retro = se.load_retro()
        codex = str(self.root / "codex")
        real = retro.os.open
        def open_(path, *a, **k):  # 列目录先打开目录：这一步就读不了
            if str(path) == codex:
                raise PermissionError(13, "Permission denied", str(path))
            return real(path, *a, **k)
        out = self.tmp / "out-unreadable"
        with unittest.mock.patch.object(retro.os, "open", open_):
            code, _, err = run_cli(self.argv(out))
        result = json.loads((out / "sessions.json").read_text(encoding="utf-8"))
        self.assertEqual(code, 3, err)
        self.assertIn("dirs_unreadable", result["gaps"])
        self.assertEqual([Path(x).name for x in result["coverage"]["dirs_unreadable"]], ["codex"])

class SwappedDirCase(Base):
    def test_dir_swapped_and_restored_around_reading_is_a_gap(self):
        # my-skills#191 第 3 轮审查 MS182-P1-05：列完之后所在目录被换掉、读完又换回原来那个（ABA），读到的不是列出时
        # 那个目录里的文件，要记缺口，不能因为读完时路径的身份又对上了就当成完整
        retro = se.load_retro()
        real_discover, real_parse, state = retro.discover, retro.parse_codex, {}
        def discover(*a, **k):
            found = real_discover(*a, **k)
            folder = next(path for source, path in found if source == "codex").parent
            old = folder.with_name(folder.name + "-old")
            folder.rename(old)
            folder.mkdir()
            for item in old.iterdir():
                shutil.copy(str(item), str(folder))
            state["folder"], state["old"] = folder, old
            return found
        def parse(path, coverage, *a, **k):
            try:
                return real_parse(path, coverage, *a, **k)
            finally:
                if state.get("old"):
                    shutil.rmtree(str(state["folder"]))
                    state.pop("old").rename(state["folder"])
        out = self.tmp / "out-swapped"
        with unittest.mock.patch.object(retro, "discover", discover), unittest.mock.patch.object(retro, "parse_codex", parse):
            code, _, err = run_cli(self.argv(out))
        result = json.loads((out / "sessions.json").read_text(encoding="utf-8"))
        self.assertTrue(state.get("folder"))
        self.assertEqual(code, 3, err)
        self.assertIn("dirs_unreadable", result["gaps"])


class NoTimestampCase(Base):
    def test_records_without_timestamp_are_a_gap(self):
        # my-skills#191 审查 MS191-P2-04：解析时跳过的没有时间的记录，session-retro 算缺口，这里口径一致
        project = self.root / "claude" / "notime"
        project.mkdir(exist_ok=True)
        (project / "notime.jsonl").write_text(json.dumps({"type": "user", "sessionId": "notime", "message": {"role": "user", "content": "x"}}) + "\n", encoding="utf-8")
        out = self.tmp / "out-notime"
        try:
            code, _, err = run_cli(self.argv(out))
        finally:
            shutil.rmtree(str(project))
        result = json.loads((out / "sessions.json").read_text(encoding="utf-8"))
        self.assertEqual(code, 3, err)
        self.assertIn("records_without_timestamp", result["gaps"])

class BuiltAfterWindowCase(unittest.TestCase):
    def test_skill_created_after_window_is_listed_separately(self):
        tmp = Path(tempfile.mkdtemp(prefix="skill-evolution-git-"))
        try:
            root = make_fixture.build(tmp / "week")
            skills = root / "skills"

            def git(*argv, when=None):
                env = dict(os.environ)
                if when:
                    env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
                subprocess.run(["git", "-C", str(skills), "-c", "user.name=t", "-c", "user.email=t@example.com"] + list(argv),
                               check=True, capture_output=True, env=env)

            git("init", "-q")
            git("add", "excel-aura", "ui-styles", "matt-flow")
            git("commit", "-q", "-m", "old", when="2026-10-01T10:00:00+08:00")
            git("add", "idle-skill")
            git("commit", "-q", "-m", "new", when="2026-11-20T10:00:00+08:00")
            out = tmp / "out"
            code, _, err = run_cli(["scan", "--start", "2026-11-02", "--end", "2026-11-09", "--claude-root", str(root / "claude"),
                                    "--codex-root", str(root / "codex"), "--skills-root", str(skills), "--own-skills-root", str(skills),
                                    "--out", str(out)])
            self.assertEqual(code, 0, err)
            result = json.loads((out / "sessions.json").read_text(encoding="utf-8"))
            self.assertEqual(result["unused_own"], ["excel-aura"])
            self.assertEqual(result["built_after_window"], ["idle-skill"])
            self.assertIn("窗口结束之后才建的：`idle-skill`", (out / "sessions.md").read_text(encoding="utf-8"))
        finally:
            shutil.rmtree(str(tmp), ignore_errors=True)


class WindowCase(unittest.TestCase):
    def test_plain_python_does_not_cache_weekly(self):
        with tempfile.TemporaryDirectory() as tmp:
            for script in ("skill_evolution.py", "weekly.py"):
                shutil.copy(HERE.parent / "scripts" / script, tmp)
            subprocess.run([sys.executable, "-E", "-S", "skill_evolution.py", "--help"],
                           cwd=tmp, check=True, capture_output=True)
            self.assertFalse((Path(tmp) / "__pycache__").exists())

    def test_last_week_is_previous_monday_to_sunday(self):
        self.assertEqual(se.last_week(date(2026, 11, 30)), (date(2026, 11, 23), date(2026, 11, 30)))  # 周一跑
        self.assertEqual(se.last_week(date(2026, 11, 28)), (date(2026, 11, 16), date(2026, 11, 23)))  # 周六跑
        self.assertEqual(se.last_week(date(2026, 11, 29)), (date(2026, 11, 16), date(2026, 11, 23)))  # 周日跑

    def test_project_of(self):
        self.assertEqual(se.project_of("/Users/x/work/.worktrees/my-skills-77"), "my-skills")
        self.assertEqual(se.project_of("/Users/x/work/a/.claude/worktrees/9-b/sub"), "a")
        self.assertEqual(se.project_of("/Users/x/Library/Application Support/Claude/scratch-workspaces/1/2"), "临时会话")
        self.assertEqual(se.project_of("/Users/x/Sandbox/2026-11-07-try"), "Sandbox（试验）")
        self.assertEqual(se.project_of(None), "(未知目录)")

    def test_default_out_does_not_overwrite(self):
        home = tempfile.mkdtemp(prefix="skill-evolution-home-")
        try:
            old = os.environ.get("HOME")
            os.environ["HOME"] = home
            first = se.default_out(date(2026, 11, 2), date(2026, 11, 9))
            first.mkdir(parents=True)
            (first / "sessions.json").write_text("{}")
            self.assertEqual(se.default_out(date(2026, 11, 2), date(2026, 11, 9)).name, "2026-11-02_2026-11-09-2")
        finally:
            os.environ["HOME"] = old
            shutil.rmtree(home, ignore_errors=True)

    def test_missing_session_retro_says_so(self):
        loaded = sys.modules.pop("session_retro", None)
        try:
            with self.assertRaises(SystemExit) as caught:
                se.load_retro(Path("/nonexistent/session_retro.py"))
            self.assertIn("找不到 session-retro 的脚本", str(caught.exception))
        finally:
            if loaded is not None:
                sys.modules["session_retro"] = loaded


class RepeatsCase(Base):
    """按钮回复开头的会话、首条一字不差的会话、同一模板的单句会话。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="skill-evolution-test-"))
        cls.root = make_fixture.build(cls.tmp / "week", repeats=True)
        cls.out = cls.tmp / "out"
        cls.code, cls.stdout, cls.stderr = run_cli(cls.argv(cls.out))
        cls.result = json.loads((cls.out / "sessions.json").read_text(encoding="utf-8"))
        cls.markdown = (cls.out / "sessions.md").read_text(encoding="utf-8")
        cls.by_sid = {s["session_id"]: s for s in cls.result["sessions"]}

    def test_button_reply_gets_the_assistant_reply(self):
        button = self.by_sid["button-1"]
        self.assertEqual(button["first"]["text"], "都按推荐")
        self.assertEqual(button["first_reply"]["text"], "好的，我来做。")
        self.assertIn("AI 接着说：「好的，我来做。」", self.markdown)
        self.assertIsNone(self.by_sid["push-1"]["first_reply"])  # 首条说得清的不补

    def test_short_first_does_not_quote_a_reply_at_next_monday_midnight(self):
        out = self.tmp / "out-midnight"
        session = make_fixture.Claude("midnight", "/work/midnight")
        session.say("2026-11-08T23:59:00+08:00", "都按推荐")
        session.tool("2026-11-09T00:00:00+08:00", "Read", {}).write(self.root)
        code, _, err = run_cli(self.argv(out))
        self.assertEqual(code, 0, err)
        result = json.loads((out / "sessions.json").read_text(encoding="utf-8"))
        row = next(s for s in result["sessions"] if s["session_id"] == "midnight")
        self.assertIsNone(row["first_reply"])

    def test_identical_first_messages_are_marked(self):
        first, second = sorted((self.by_sid["same-1"], self.by_sid["same-2"]), key=lambda s: s["id"])
        self.assertIsNone(first["same_first_as"])
        self.assertEqual(second["same_first_as"], first["id"])
        self.assertIn("（和 %s 同一天、首条一字不差）" % first["id"], self.markdown)
        # 隔天再说同一句不算重复：push-1、push-2、push-3 三天各发了同一句，是三次
        self.assertEqual([self.by_sid["push-%d" % n]["same_first_as"] for n in (1, 2, 3)], [None, None, None])

    def test_long_session_lists_twenty_later_messages(self):
        long = self.by_sid["long-1"]
        self.assertEqual((len(long["later"]), long["later_more"]), (20, 3))
        self.assertIn("中途第 20 件事", self.markdown)
        self.assertNotIn("中途第 21 件事", self.markdown)
        self.assertIn("（另有 3 条，用 context 看）", self.markdown)

    def test_single_message_template_is_folded(self):
        (group,) = self.result["templates"]
        self.assertEqual(sorted(group["ids"]), sorted(self.by_sid["tpl-%d" % n]["id"] for n in range(1, 5)))
        self.assertIn("### 同一模板的单句会话（已折叠）", self.markdown)
        self.assertNotIn("- **%s**" % self.by_sid["tpl-1"]["id"], self.markdown)  # 不再逐条列
        self.assertIn(self.by_sid["tpl-1"]["id"], self.markdown)  # 但编号还在，能引用
        self.assertNotIn("template", self.by_sid["same-1"])  # 只有两个的不折
