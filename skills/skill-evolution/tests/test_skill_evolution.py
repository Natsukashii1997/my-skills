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
        self.assertEqual(self.result["unused_own"], ["excel-aura", "idle-skill"])
        self.assertEqual(self.result["built_after_window"], [])  # 样例目录不在 git 里，查不到建立时间就都算窗口前已有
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


GOOD = """# skill 进化提案

- 覆盖：10 个会话
- 缺口：无
- 结论：新候选 1 条、改进 1 条

## 一、先推进的

无。

## 二、新 skill 候选

### N1 项目推进说明（project-push）

- **做什么**：收集飞书需求、拉最新进度、按三个维度写推进说明。
- **依据**：H01、H02、H03 三次走法一致。
- **成熟度**：可立项
- **为什么是 skill**：有判断点，不是固定脚本。
- **和现有 skill 的分工**：business-notice 只管成稿语气。
- **怎么做**：先开立项 issue。
- **怎么算见效**：说「推进一下某项目」算一次机会；预计每周一次；调用过且没被纠正漏项算见效。
- **推荐**：做

## 三、现有 skill 改进与退役

### E1 excel-aura 该触发没触发

- **skill**：excel-aura
- **问题**：该触发没触发
- **依据**：H05、H06
- **改法**：description 加「美化一下」。
- **怎么算见效**：说「美化表格」算一次机会；预计每周一次；这类请求调用了它算见效。
- **推荐**：做

## 四、上线后的效果

无

## 五、转交（不适合做成 skill 的）

无

## 六、筛掉的

无
"""
THREE = "H01、H02、H03 三次走法一致"


class CheckCase(unittest.TestCase):
    IDS = set("H%02d" % n for n in range(1, 11))

    def problems(self, text, gaps=()):
        return se.check_proposal(text, self.IDS, gaps)

    def test_good_proposal_passes(self):
        self.assertEqual(self.problems(GOOD), [])

    def test_unknown_session_id(self):
        self.assertTrue(any("H77" in p for p in self.problems(GOOD.replace("H05、H06", "H05、H77"))))

    def test_retro_group_ids_are_not_session_ids(self):
        # session-retro 的「重复」分组叫 S1、S2……，写进依据不算会话编号
        self.assertTrue(any("E1：「依据」里没有会话编号" in p for p in self.problems(GOOD.replace("H05、H06", "S12、S13"))))

    def test_ready_needs_two_sessions(self):
        once = GOOD.replace(THREE, "H01 一次")
        self.assertTrue(any("至少真做过两次" in p for p in self.problems(once)))
        self.assertEqual(self.problems(once.replace("成熟度**：可立项", "成熟度**：继续观察").replace("- **推荐**：做\n\n## 三", "- **推荐**：观察\n\n## 三")), [])

    def test_ready_counts_candidate_issue_as_one(self):
        self.assertEqual(self.problems(GOOD.replace(THREE, "H01，加上候选 #70 里记的那次")), [])

    def test_maturity_and_advice_must_agree(self):
        text = GOOD.replace("- **推荐**：做\n\n## 三", "- **推荐**：观察（同一天的一批）\n\n## 三")
        self.assertTrue(any("成熟度是「可立项」，推荐只能以「做」或「不做」开头" in p for p in self.problems(text)))
        text = GOOD.replace("成熟度**：可立项", "成熟度**：继续观察")
        self.assertTrue(any("成熟度是「继续观察」，推荐只能以「观察」或「不做」开头" in p for p in self.problems(text)))

    def test_missing_field_and_bad_maturity(self):
        self.assertTrue(any("E1：缺「改法」" in p for p in self.problems(GOOD.replace("- **改法**：description 加「美化一下」。\n", ""))))
        self.assertTrue(any("只能以「可立项」或「继续观察」开头" in p for p in self.problems(GOOD.replace("成熟度**：可立项", "成熟度**：很成熟"))))

    def test_evidence_needs_session_id(self):
        self.assertTrue(any("E1：「依据」里没有会话编号" in p for p in self.problems(GOOD.replace("H05、H06", "上周两次"))))

    def test_sections_present_and_ordered(self):
        self.assertTrue(any("缺这几节" in p and "五、转交" in p for p in self.problems(GOOD.replace("## 五、转交（不适合做成 skill 的）\n\n无\n\n", ""))))
        swapped = GOOD.replace("## 五、转交（不适合做成 skill 的）", "## X").replace("## 六、筛掉的", "## 五、转交").replace("## X", "## 六、筛掉的")
        self.assertTrue(any("顺序不对" in p for p in self.problems(swapped)))

    def test_gaps_must_be_mentioned(self):
        self.assertTrue(any("codex_zst_unread" in p for p in self.problems(GOOD, ["codex_zst_unread"])))
        self.assertEqual(self.problems(GOOD.replace("- 缺口：无", "- 缺口：codex_zst_unread=3"), ["codex_zst_unread"]), [])

    def test_too_many(self):
        extra = "".join("\n### E%d x\n\n- **skill**：a\n- **问题**：b\n- **依据**：H01\n- **改法**：c\n- **推荐**：不做\n" % n for n in range(2, 9))
        self.assertTrue(any("超过上限 7 条" in p for p in self.problems(GOOD.replace("\n## 四、", extra + "\n## 四、"))))

    def test_due_items_need_a_verdict_in_section_four(self):
        ledger = {"push": [], "due": ["2026-10-19/E1"]}
        self.assertTrue(any("2026-10-19/E1 该回量了" in p for p in se.check_proposal(GOOD, self.IDS, (), ledger)))
        judged = GOOD.replace("## 四、上线后的效果\n\n无", "## 四、上线后的效果\n\n- **2026-10-19/E1 doc-polish**：没触发。H05 该用没用。")
        self.assertEqual(se.check_proposal(judged, self.IDS, (), ledger), [])
        vague = GOOD.replace("## 四、上线后的效果\n\n无", "## 四、上线后的效果\n\n- **2026-10-19/E1 doc-polish**：还行，继续放着。")
        self.assertTrue(any("该回量了" in p for p in se.check_proposal(vague, self.IDS, (), ledger)))
        elsewhere = GOOD.replace("## 六、筛掉的\n\n无", "## 六、筛掉的\n\n- **2026-10-19/E1 doc-polish**：没触发。")  # 写错地方不算
        self.assertTrue(any("该回量了" in p for p in se.check_proposal(elsewhere, self.IDS, (), ledger)))

    def test_pushed_items_need_their_stage_name(self):
        """这次要治的毛病：写完没交被写成「还没做」，原来的 check 只看编号在不在。"""
        ledger = {"push": ["2026-10-19/N1", "2026-10-19/N3"], "due": [], "items": [
            {"id": "2026-10-19/N1", "stage": "做了没交"}, {"id": "2026-10-19/N3", "stage": "已批未动"}]}
        wrong = GOOD.replace("## 一、先推进的\n\n无。", "## 一、先推进的\n\n1. **2026-10-19/N1 访谈入库**：还没做，批了之后没人动。\n"
                             "2. **2026-10-19/N3 竞品日报**：已批未动，批了 9 天。")
        problems = se.check_proposal(wrong, self.IDS, (), ledger)
        self.assertEqual(len(problems), 1)
        self.assertIn("2026-10-19/N1 在「做了没交」这一站", problems[0])  # N3 那条的「已批未动」不能替 N1 顶数
        self.assertEqual(se.check_proposal(wrong.replace("还没做，批了之后没人动", "做了没交，分支停了 13 天"), self.IDS, (), ledger), [])

    def test_verdicts_need_the_data_to_back_them(self):
        def ledger(hook, scan, windows, gaps=(), missing=()):
            return {"push": [], "due": ["2026-10-19/E1"], "items": [{"id": "2026-10-19/E1", "stage": "该回量", "usage": {
                "hook": hook, "scan": scan, "scan_windows": windows, "scan_gaps": list(gaps), "scan_missing": list(missing)}}]}
        def says(verdict, book):
            text = GOOD.replace("## 四、上线后的效果\n\n无", "## 四、上线后的效果\n\n- **2026-10-19/E1 doc-polish**：%s。H05。" % verdict)
            return se.check_proposal(text, self.IDS, (), book)
        self.assertTrue(any("却判了「见效」" in p for p in says("见效", ledger(0, 0, 1))))
        self.assertEqual(says("见效", ledger(0, 2, 1)), [])   # 斜杠命令调用的，钩子记不到
        self.assertEqual(says("没触发", ledger(0, 0, 1)), [])
        for hook in (None, 0, 3):  # 上线后没有完整一期的清单：钩子有没有数都一样，只能判数据不足或被纠正
            for verdict in ("见效", "没触发", "没机会"):
                self.assertTrue(any("还没有完整一期的会话清单" in p for p in says(verdict, ledger(hook, 0, 0))), (hook, verdict))
            self.assertEqual(says("数据不足", ledger(hook, 0, 0)), [])
            self.assertEqual(says("被纠正", ledger(hook, 0, 0)), [])
        for holes in ({"gaps": ["codex_zst_unread"]}, {"missing": ["2026-10-27 至 2026-11-01"]}):  # 清单有缺口，或中间有几段没有清单
            for verdict in ("见效", "没机会"):  # 看不全就说不了「没被纠正」「没遇到场景」
                self.assertTrue(any("没看全" in p for p in says(verdict, ledger(1, 2, 1, **holes))), (holes, verdict))
            self.assertEqual(says("没触发", ledger(0, 0, 1, **holes)), [])  # 看到了一次该用没用的机会，这是看到了的事
            self.assertEqual(says("被纠正", ledger(1, 2, 1, **holes)), [])
        self.assertEqual(says("没机会", ledger(0, 0, 1)), [])

    def test_resumed_items_must_say_so(self):
        ledger = {"push": ["2026-10-19/N1"], "due": [], "resume": ["2026-10-19/N1"], "items": [{"id": "2026-10-19/N1", "stage": "做了没交"}]}
        text = GOOD.replace("## 一、先推进的\n\n无。", "## 一、先推进的\n\n1. **2026-10-19/N1 访谈入库**：做了没交，分支停了 13 天。")
        self.assertTrue(any("要写明「这次接着做」" in p for p in se.check_proposal(text, self.IDS, (), ledger)))
        self.assertEqual(se.check_proposal(text.replace("停了 13 天。", "停了 13 天。这次接着做。"), self.IDS, (), ledger), [])

    def test_hold_takes_no_new_proposals(self):
        """之前的提案还有没回话的：这期一条新的都不收（新候选、改进、退役都算）。"""
        ledger = {"push": [], "due": [], "hold": True, "unanswered": ["2026-10-19/N2"], "items": []}
        problems = se.check_proposal(GOOD, self.IDS, (), ledger)
        self.assertEqual(sum("这期不出新提案" in p for p in problems), 2)  # GOOD 里的 N1 和 E1
        follow = GOOD.replace("- **改法**：description 加「美化一下」。\n", "- **改法**：description 加「美化一下」。\n- **接续**：2026-10-19/E1\n")
        self.assertEqual(sum("这期不出新提案" in p for p in se.check_proposal(follow, self.IDS, (), ledger)), 2)  # 带接续的也不收
        empty = GOOD[:GOOD.index("### N1")] + "无（之前的提案还有没回话的，这期不出新提案）。\n\n## 三、现有 skill 改进与退役\n\n无（同上）。\n\n" + GOOD[GOOD.index("## 四、"):]
        self.assertEqual([p for p in se.check_proposal(empty, self.IDS, (), ledger) if "这期不出新提案" in p], [])
        self.assertEqual(se.check_proposal(GOOD, self.IDS, (), dict(ledger, hold=False)), [])

    def test_recommending_do_needs_effect_criterion(self):
        text = GOOD.replace("- **怎么算见效**：说「美化表格」算一次机会；预计每周一次；这类请求调用了它算见效。\n", "")
        self.assertTrue(any("E1：推荐「做」但缺「怎么算见效」" in p for p in self.problems(text)))
        self.assertEqual(self.problems(text.replace("description 加「美化一下」。\n- **推荐**：做", "description 加「美化一下」。\n- **推荐**：不做")), [])

    def test_retire_items(self):
        retire = "\n### R1 idle-skill 建成 60 天没人用\n\n- **skill**：idle-skill\n- **依据**：90 天两个口径都是 0 次。\n- **处置**：退役\n- **推荐**：做\n"
        self.assertEqual(self.problems(GOOD.replace("\n## 四、", retire + "\n## 四、")), [])  # 退役的依据是次数，不要求会话编号
        self.assertTrue(any("R1：「处置」只能以" in p for p in self.problems(GOOD.replace("\n## 四、", retire.replace("处置**：退役", "处置**：先放着") + "\n## 四、"))))

    def test_cli(self):
        folder = Path(tempfile.mkdtemp(prefix="skill-evolution-check-"))
        try:
            (folder / "sessions.json").write_text(json.dumps({"sessions": [{"id": i} for i in sorted(self.IDS)], "gaps": ["files_unreadable"]}))
            (folder / "提案.md").write_text(GOOD.replace("- 缺口：无", "- 缺口：files_unreadable=1"), encoding="utf-8")
            self.assertEqual(run_cli(["check", str(folder / "提案.md")])[0], 2)  # 没有 ledger.json 又没说 --no-ledger
            code, out, _ = run_cli(["check", str(folder / "提案.md"), "--no-ledger"])
            self.assertEqual((code, out.strip()), (0, "通过：2 条提案，六个节齐全，会话编号都对得上；没对总账。"))
            (folder / "ledger.json").write_text(json.dumps({"gaps": ["ledger_prs_missing"], "push": ["2026-10-19/N1"], "due": []}))
            code, out, _ = run_cli(["check", str(folder / "提案.md")])
            self.assertEqual(code, 1)
            self.assertIn("ledger_prs_missing", out)  # 总账的缺口也要写进提案开头
            self.assertIn("2026-10-19/N1 卡住了", out)
            fixed = GOOD.replace("- 缺口：无", "- 缺口：files_unreadable=1、ledger_prs_missing").replace(
                "## 一、先推进的\n\n无。", "## 一、先推进的\n\n1. **2026-10-19/N1**：做了没交。")
            (folder / "提案.md").write_text(fixed, encoding="utf-8")
            code, out, _ = run_cli(["check", str(folder / "提案.md")])
            self.assertEqual((code, out.strip()), (0, "通过：2 条提案，六个节齐全，会话编号都对得上；总账里先推进的 1 条、该回量的 0 条都写到了。"))
            (folder / "提案.md").write_text(GOOD, encoding="utf-8")  # 缺口没写
            self.assertEqual(run_cli(["check", str(folder / "提案.md"), "--no-ledger"])[0], 1)
            self.assertEqual(run_cli(["check", str(folder / "没有.md")])[0], 2)
        finally:
            shutil.rmtree(str(folder), ignore_errors=True)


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


class LedgerCase(unittest.TestCase):
    TODAY = "2026-11-10"

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="skill-evolution-ledger-"))
        cls.root = make_fixture.build_ledger_case(make_fixture.build(cls.tmp / "week"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(str(cls.tmp), ignore_errors=True)

    def ledger(self, today=None, base=None, **paths):
        root = self.root
        book = se.build_ledger(base or root / "base", root / "repo", today or self.TODAY, paths.get("issues", root / "issues.json"),
                               paths.get("prs", root / "prs.json"), paths.get("usage", root / "usage.jsonl"), paths.get("scan_dir"))
        return book, dict((item["id"], item) for item in book["items"])

    def copy_base(self):
        base = Path(tempfile.mkdtemp(prefix="base-", dir=str(self.tmp)))
        shutil.copytree(str(self.root / "base"), str(base), dirs_exist_ok=True)
        return base

    def add_proposal(self, base, start, end, body):
        folder = base / ("%s_%s" % (start, end))
        folder.mkdir()
        (folder / "提案.md").write_text(body, encoding="utf-8")
        self.add_scan(folder)

    @staticmethod
    def add_scan(folder, zone="Asia/Shanghai"):
        """那一期的会话清单（只有窗口）：总账靠它认这一期是哪个时区跑的。"""
        folder.mkdir(parents=True, exist_ok=True)
        window = {"start": folder.name[:10], "end_exclusive": folder.name[11:21]}
        if zone:
            window["timezone"] = zone
        (folder / "sessions.json").write_text(json.dumps({"window": window, "usage": [], "gaps": []}), encoding="utf-8")

    def test_written_but_not_handed_in_is_pushed(self):
        book, items = self.ledger()
        item = items["2026-10-19/N1"]
        self.assertEqual((item["stage"], item["group"]), ("做了没交", "push"))
        self.assertIn("claude/11-interview-intake", item["evidence"])
        self.assertIn("13 天前", item["evidence"])
        self.assertEqual(book["push"], ["2026-10-19/N1"])
        self.assertEqual(book["gaps"], [])

    def test_open_pull_request_wins_over_branch(self):
        prs = self.tmp / "prs-open.json"
        prs.write_text(json.dumps([{"number": 15, "title": "interview-intake 1.0.0（#11）"}], ensure_ascii=False))
        _, items = self.ledger(prs=prs)
        self.assertEqual((items["2026-10-19/N1"]["stage"], items["2026-10-19/N1"]["group"]), ("待合并", "going"))

    def test_open_pull_request_is_found_by_branch_name(self):
        """标题没带任务单号的合并请求，靠分支名认：不能把正在审的分支当成做了没交再接一遍。"""
        prs = self.tmp / "prs-head.json"
        prs.write_text(json.dumps([{"number": 15, "title": "interview-intake 1.0.0：访谈纪要入库", "state": "OPEN",
                                    "headRefName": "claude/11-interview-intake", "createdAt": "2026-11-08T02:00:00Z"}], ensure_ascii=False))
        book, items = self.ledger(prs=prs)
        self.assertEqual((items["2026-10-19/N1"]["stage"], items["2026-10-19/N1"]["group"]), ("待合并", "going"))
        self.assertEqual(book["resume"], [])

    def test_pull_request_open_too_long_is_pushed(self):
        prs = self.tmp / "prs-old.json"
        prs.write_text(json.dumps([{"number": 15, "title": "interview-intake 1.0.0（#11）", "state": "OPEN", "createdAt": "2026-11-01T02:00:00Z"}], ensure_ascii=False))
        book, items = self.ledger(prs=prs)
        item = items["2026-10-19/N1"]
        self.assertEqual((item["stage"], item["group"]), ("待合并", "push"))
        self.assertIn("开了 9 天还没合", item["evidence"])
        self.assertEqual((book["push"], book["resume"], book["backlog"]), (["2026-10-19/N1"], [], ["2026-10-19/N1"]))  # 催，不自动接

    def test_merged_on_github_but_not_pulled(self):
        """合并发生在 GitHub 上、本机主干没拉、任务单还开着：不算没做（不接、不占名额），也不算上线。"""
        prs = self.tmp / "prs-merged.json"
        prs.write_text(json.dumps([{"number": 15, "title": "interview-intake 1.0.0（#11）", "state": "MERGED", "mergedAt": "2026-11-06T02:00:00Z"},
                                   {"number": 16, "title": "别的（#99）", "state": "CLOSED"}], ensure_ascii=False))
        book, items = self.ledger(prs=prs)
        item = items["2026-10-19/N1"]
        self.assertEqual((item["stage"], item["group"]), ("已合并，本机没拉", "push"))
        self.assertIn("#15（2026-11-06）在 GitHub 上已合并", item["evidence"])
        self.assertEqual((book["resume"], book["backlog"], book["gaps"]), ([], [], []))

    def test_numbers_in_notes_are_not_this_items_issue(self):
        """备注和「接手」行里提到的 #号 是别的事：不能把别的条目的任务单、合并请求算到这一条头上。"""
        base = self.copy_base()
        run_cli(["decide", "2026-10-19/N1", "接手", "--note", "没接：等 #13 那条回量的结论", "--date", "2026-11-03", "--base", str(base)])
        run_cli(["decide", "2026-10-19/N2", "观察", "--note", "先等 #11 做完", "--date", "2026-11-03", "--base", str(base)])
        book, items = self.ledger(base=base)
        self.assertEqual((items["2026-10-19/N1"]["stage"], items["2026-10-19/N1"]["issues"]), ("做了没交", ["11"]))
        self.assertEqual(items["2026-10-19/N2"]["issues"], ["12"])
        self.assertEqual((book["resume"], items["2026-10-19/N1"]["resume_tries"]), (["2026-10-19/N1"], 1))  # 接过 1 次，还剩 1 次

    def test_two_items_sharing_an_issue_are_not_resumed(self):
        root = make_fixture.build_ledger_case(make_fixture.build(self.tmp / "shared"), hold=True)
        with (root / "base" / "decisions.md").open("a", encoding="utf-8") as handle:
            handle.write("| 2026-11-03 | 2026-10-19 周 N2 竞品周扫 | 做 | 推进；先等 my-skills#11 做完 |\n")  # 手写的一行，没走 decide
        book = se.build_ledger(root / "base", root / "repo", self.TODAY, root / "issues.json", root / "prs.json", root / "usage.jsonl")
        self.assertEqual((book["resume"], sorted(book["resume_shared"])), ([], ["2026-10-19/N1", "2026-10-19/N2"]))
        self.assertIn("任务单号记重了、这次不接的", se.render_ledger(book))

    def test_unparsed_decision_row_stops_auto_resume(self):
        base = self.copy_base()
        with (base / "decisions.md").open("a", encoding="utf-8") as handle:
            handle.write("| 2026-11-09 | N1 访谈纪要入库 | 关闭 | 常浩：不做了 |\n")  # 手写、没写窗口开始日：认不出是哪一条
        book, items = self.ledger(base=base)
        self.assertEqual((book["resume"], book["gaps"]), ([], ["ledger_decisions_unparsed"]))
        self.assertIn("认不出来（可能是手写的决定），认不准谁真的卡住，这次不自动接", book["resume_off"])

    def test_branch_found_by_commit_subject_and_started_branch(self):
        """分支名没带任务单号的，靠提交标题里的（#号）认；开了分支还没提交的，写出分支和 worktree，不当成没人动。"""
        repo = self.tmp / "repo-renamed"
        shutil.copytree(self.root / "repo", repo)
        subprocess.run(["git", "-C", str(repo), "branch", "-q", "-m", "claude/11-interview-intake", "claude/interview-intake"], check=True)
        book = se.build_ledger(self.root / "base", repo, self.TODAY, self.root / "issues.json", self.root / "prs.json", self.root / "usage.jsonl")
        item = dict((i["id"], i) for i in book["items"])["2026-10-19/N1"]
        self.assertEqual((item["stage"], item["branch"]), ("做了没交", "claude/interview-intake"))
        fresh = self.tmp / "repo-fresh"
        shutil.copytree(self.root / "repo", fresh)
        subprocess.run(["git", "-C", str(fresh), "branch", "-q", "-f", "claude/11-interview-intake", "main"], check=True)
        tree = self.tmp / "tree-11"
        subprocess.run(["git", "-C", str(fresh), "worktree", "add", "-q", str(tree), "claude/11-interview-intake"], check=True)
        book = se.build_ledger(self.root / "base", fresh, self.TODAY, self.root / "issues.json", self.root / "prs.json", self.root / "usage.jsonl")
        item = dict((i["id"], i) for i in book["items"])["2026-10-19/N1"]
        self.assertEqual((item["stage"], item["branch"]), ("已批未动", "claude/11-interview-intake"))
        self.assertIn("开了但还没有提交", item["evidence"])
        self.assertTrue(item["worktree"].endswith("tree-11"))
        self.assertIn("（worktree：", se.render_ledger(book))

    def test_calls_before_the_merge_do_not_count(self):
        """上线前的调用不算上线后的效果：钩子按合并时刻比，跨着上线那天的一期清单不算。"""
        base, hook = self.tmp / "usage-base", self.tmp / "hook.jsonl"
        for start, end, calls, gaps in (("2026-10-26", "2026-11-02", 2, []), ("2026-11-02", "2026-11-09", 1, ["codex_zst_unread"])):
            (base / ("%s_%s" % (start, end))).mkdir(parents=True)
            (base / ("%s_%s" % (start, end)) / "sessions.json").write_text(json.dumps(
                {"window": {"start": start, "end_exclusive": end}, "usage": [{"skill": "doc-polish", "calls": calls}], "gaps": gaps}), encoding="utf-8")
        hook.write_text("".join(json.dumps({"time": stamp, "skill": "doc-polish"}) + "\n" for stamp in (
            "2026-10-26T03:00:00.000Z", "2026-10-27T01:00:00.000Z", "2026-10-27T05:00:00.000Z", "2026-11-03T02:00:00.000Z")), encoding="utf-8")
        used = se.Usage(hook, base).since("doc-polish", "2026-10-27T10:00:00+08:00", "2026-11-10")  # 合并在 10-27 02:00 UTC
        self.assertEqual((used["hook"], used["scan"], used["scan_windows"], used["scan_straddle"], used["scan_gaps"]),
                         (2, 1, 1, 2, ["codex_zst_unread"]))  # 前一天和当天合并前的两次不算；10-26 那一期跨着上线日，不算
        self.assertIn("跨着上线那天的一期记了 2 次，分不清上线前后，不算", se._usage_text({"usage": used}))
        self.assertIn("清单有缺口：codex_zst_unread", se._usage_text({"usage": used}))
        by_day = se.Usage(hook, base).since("doc-polish", "2026-10-27", "2026-11-10")  # 只知道日期：上线当天的都不算
        self.assertEqual(by_day["hook"], 1)

    def test_ship_day_follows_the_scan_timezone(self):
        """合并时刻和清单窗口换到同一个时区再比：UTC 的前一天晚上合并，按北京时间是第二天凌晨，那一期跨着上线日。"""
        def used(shipped, zone, start="2026-10-27", end="2026-11-03", hook=()):
            base = self.tmp / ("tz-%d" % len(list(self.tmp.iterdir())))
            (base / ("%s_%s" % (start, end))).mkdir(parents=True)
            window = {"start": start, "end_exclusive": end}
            if zone:
                window["timezone"] = zone
            (base / ("%s_%s" % (start, end)) / "sessions.json").write_text(json.dumps(
                {"window": window, "usage": [{"skill": "doc-polish", "calls": 5}]}), encoding="utf-8")
            (base / "hook.jsonl").write_text("".join(json.dumps({"time": t, "skill": "doc-polish"}) + "\n" for t in hook), encoding="utf-8")
            return se.Usage(base / "hook.jsonl", base).since("doc-polish", shipped, "2026-11-10")
        late = used("2026-10-26T20:00:00+00:00", "Asia/Shanghai")  # 北京时间 10-27 04:00 合并：10-27 开始的一期含合并前的 4 小时
        self.assertEqual((late["scan"], late["scan_windows"], late["scan_straddle"]), (0, 0, 5))
        self.assertEqual(used("2026-10-26T20:00:00+00:00", None)["scan_straddle"], 5)  # 清单没记时区的，按默认的北京时间
        early = used("2026-10-27T10:00:00+08:00", "America/Los_Angeles")  # 洛杉矶时间 10-26 19:00 合并：10-27 开始的一期整期在后
        self.assertEqual((early["scan"], early["scan_windows"], early["scan_straddle"], early["scan_missing"]), (5, 1, None, ["2026-10-26 至 2026-10-26"]))
        day_only = used("2026-10-27", "Asia/Shanghai")  # 只有日期的旧记录：上线当天开始的一期一律当跨上线日
        self.assertEqual((day_only["scan_windows"], day_only["scan_straddle"]), (0, 5))
        stamps = ("2026-10-26T19:00:00.000Z", "2026-10-26T21:00:00.000Z", "2026-11-10T15:00:00.000Z", "2026-11-10T17:00:00.000Z")
        self.assertEqual(used("2026-10-26T20:00:00+00:00", "Asia/Shanghai", hook=stamps)["hook"], 2)  # 合并前 1 次不算；北京时间已到 11-11 的 1 次超出截止日
        self.assertEqual(used("2026-10-27", "Asia/Shanghai", hook=stamps)["hook"], 1)  # 只有日期：北京时间 10-27 当天的两次都不算

    def test_gaps_between_scans_are_reported(self):
        base = self.tmp / "holes"
        for start, end in (("2026-10-26", "2026-11-02"), ("2026-11-09", "2026-11-16")):
            (base / ("%s_%s" % (start, end))).mkdir(parents=True)
            (base / ("%s_%s" % (start, end)) / "sessions.json").write_text(json.dumps(
                {"window": {"start": start, "end_exclusive": end}, "usage": [], "gaps": ["codex_zst_unread"] if start < "2026-11" else []}), encoding="utf-8")
        used = se.Usage(self.tmp / "none.jsonl", base).since("doc-polish", "2026-10-27T10:00:00+08:00", "2026-11-20")
        self.assertEqual((used["scan_missing"], used["scan_gaps"]), (["2026-11-02 至 2026-11-08"], ["codex_zst_unread"]))  # 跨上线日那期的缺口也算

    def test_windows_are_told_apart_by_both_dates(self):
        """窗口的身份是开始日加结束日：同一窗口重跑只认最新；同一天开始、结束日不同的不能互相顶替，也不能互相豁免。"""
        def book(folders, current, decided=()):
            base = self.tmp / ("win-%d" % len(list(self.tmp.iterdir())))
            for name, title in folders:
                self.add_scan(base / name)
                (base / name / "提案.md").write_text(GOOD.replace("### N1 项目推进说明", "### N1 %s" % title), encoding="utf-8")
            self.add_scan(base / current)
            for key in decided:
                run_cli(["decide", key, "不做", "--date", "2026-11-03", "--base", str(base)])
            return se.build_ledger(base, self.root / "repo", "2026-11-17", self.root / "issues.json", self.root / "prs.json",
                                   self.root / "usage.jsonl", scan_dir=base / current)
        rerun = book([("2026-10-19_2026-10-26", "旧"), ("2026-10-19_2026-10-26-2", "新")], "2026-10-19_2026-10-26-3")
        self.assertEqual((dict((i["id"], i["title"]) for i in rerun["items"])["2026-10-19/N1"][:1], rerun["hold"], rerun["gaps"]), ("新", False, []))
        other_end = book([("2026-10-19_2026-11-02", "两周")], "2026-10-19_2026-10-26")  # 同一天开始、结束日不同：不是同一个窗口，不豁免
        self.assertEqual((other_end["unanswered"], other_end["hold"]), (["2026-10-19/E1", "2026-10-19/N1"], True))
        clash = book([("2026-10-19_2026-10-26", "一周"), ("2026-10-19_2026-11-02", "两周")], "2026-11-09_2026-11-16",
                     decided=("2026-10-19/N1", "2026-10-19/E1"))  # 编号相撞：认到的那份都回过话了也照样停
        self.assertEqual((clash["unanswered"], clash["hold"], clash["resume"]), ([], True, []))
        self.assertIn("ledger_window_conflict", clash["gaps"])
        self.assertIn("2026-10-19_2026-10-26 与 2026-10-19_2026-11-02", se.render_ledger(clash))
        self.assertTrue(any("这期不出新提案" in p for p in se.check_ledger(GOOD, clash)))
        two = book([("2026-10-19_2026-10-26", "甲"), ("2026-10-26_2026-11-02", "乙")], "2026-11-09_2026-11-16", decided=("2026-10-19/N1", "2026-10-19/E1"))
        self.assertEqual(len(two["items"]), 4)  # 两个不同窗口的提案都进总账
        self.assertEqual((two["unanswered"], two["hold"]), (["2026-10-26/E1", "2026-10-26/N1"], True))  # 其中一份没回话：停

    def test_same_dates_in_another_timezone_is_another_window(self):
        """起止日一样、时区不同，复盘的会话不是同一批：不算同一个窗口的重跑，不能豁免，也不能互相顶替。"""
        def book(folders, current, current_zone=None):
            base = self.tmp / ("zone-%d" % len(list(self.tmp.iterdir())))
            for name, where, proposal in list(folders) + [(current, current_zone, False)]:
                (base / name).mkdir(parents=True)
                window = {"start": name[:10], "end_exclusive": name[11:21]}
                if where:
                    window["timezone"] = where
                (base / name / "sessions.json").write_text(json.dumps({"window": window, "usage": []}), encoding="utf-8")
                if proposal:
                    (base / name / "提案.md").write_text(GOOD, encoding="utf-8")
            return se.build_ledger(base, self.root / "repo", "2026-11-17", self.root / "issues.json", self.root / "prs.json",
                                   self.root / "usage.jsonl", scan_dir=base / current)
        same = book([("2026-10-19_2026-10-26", "Asia/Shanghai", True)], "2026-10-19_2026-10-26-2", "Asia/Shanghai")
        self.assertEqual((same["unanswered"], same["hold"]), ([], False))  # 真的是同一个窗口重跑
        unset = book([("2026-10-19_2026-10-26", None, True)], "2026-10-19_2026-10-26-2", "Asia/Shanghai")
        self.assertFalse(unset["hold"])  # 旧清单没记时区：按默认的北京时间
        moved = book([("2026-10-19_2026-10-26", "Asia/Shanghai", True)], "2026-10-19_2026-10-26-2", "America/Los_Angeles")
        self.assertEqual((moved["unanswered"], moved["hold"]), (["2026-10-19/E1", "2026-10-19/N1"], True))  # 换了时区：旧提案照样算没回话
        clash = book([("2026-10-19_2026-10-26", "Asia/Shanghai", True), ("2026-10-19_2026-10-26-2", "America/Los_Angeles", True)], "2026-11-09_2026-11-16")
        self.assertEqual((clash["hold"], clash["resume"]), (True, []))
        self.assertIn("ledger_window_conflict", clash["gaps"])

    def test_unreadable_scan_of_an_old_window_is_not_exempted(self):
        """历史那一期的清单没有、读不了或坏了：认不出它是哪个时区跑的，不能被这次同起止日的窗口豁免，也不自动接。"""
        def book(damage):
            base = self.tmp / ("lost-%d" % len(list(self.tmp.iterdir())))
            old = base / "2026-10-19_2026-10-26"
            self.add_scan(old, "America/Los_Angeles")  # 当初是洛杉矶时间跑的，有没回话的提案
            (old / "提案.md").write_text(GOOD, encoding="utf-8")
            damage(old / "sessions.json")
            self.add_scan(base / "2026-10-19_2026-10-26-2", "Asia/Shanghai")  # 这次用北京时间重跑同样的起止日
            ledger = se.build_ledger(base, self.root / "repo", "2026-11-17", self.root / "issues.json", self.root / "prs.json",
                                     self.root / "usage.jsonl", scan_dir=base / "2026-10-19_2026-10-26-2")
            if (old / "sessions.json").exists():
                (old / "sessions.json").chmod(0o600)
            return ledger
        ways = {"没有": lambda f: f.unlink(), "不是 JSON": lambda f: f.write_text("{坏了", encoding="utf-8"),
                "没有 window": lambda f: f.write_text("{}", encoding="utf-8"), "window 不是对象": lambda f: f.write_text('{"window": "x"}', encoding="utf-8")}
        if os.geteuid() != 0:
            ways["没有读权限"] = lambda f: f.chmod(0)
        for name, damage in ways.items():
            ledger = book(damage)
            self.assertEqual((ledger["unanswered"], ledger["hold"], ledger["resume"]), (["2026-10-19/E1", "2026-10-19/N1"], True, []), name)
            self.assertIn("ledger_window_unknown", ledger["gaps"], name)
            self.assertIn("2026-10-19_2026-10-26 的 sessions.json 没有、读不了或对不上", se.render_ledger(ledger), name)
        def window(**fields):  # 清单是 JSON、有 window，但 window 不是这一期完整的样子
            return lambda f: f.write_text(json.dumps({"window": fields, "usage": []}), encoding="utf-8")
        dates = {"start": "2026-10-19", "end_exclusive": "2026-10-26"}
        broken = {"window 是空的": window(), "缺结束日": window(start="2026-10-19"), "缺开始日": window(end_exclusive="2026-10-26"),
                  "起止日和目录名对不上": window(start="2026-10-12", end_exclusive="2026-10-19"), "日期不是日期": window(start="x", end_exclusive="y"),
                  "时区写成 null": window(timezone=None, **dates), "时区是空的": window(timezone="", **dates),
                  "时区不认得": window(timezone="Mars/Olympus", **dates), "时区不是字符串": window(timezone=8, **dates)}
        for name, damage in broken.items():
            ledger = book(damage)
            self.assertEqual((ledger["unanswered"], ledger["hold"], ledger["resume"]), (["2026-10-19/E1", "2026-10-19/N1"], True, []), name)
            self.assertIn("ledger_window_unknown", ledger["gaps"], name)
        fine = book(lambda f: f.write_text(json.dumps({"window": {"start": "2026-10-19", "end_exclusive": "2026-10-26"}, "usage": []}), encoding="utf-8"))
        self.assertEqual((fine["unanswered"], fine["hold"], fine["gaps"]), ([], False, []))  # 清单读得到、只是没记时区：按默认的北京时间，算同一个窗口

    def test_impossible_window_stops_auto_resume(self):
        """目录名和清单一致、时区也对，但日期不是真日期，或结束日不晚于开始日：一样认不出。
        那一期里有批过「做」、写完没交的条目时，这次不自动接（不只是没有可接的）。"""
        def book(name, moved=None):
            base = self.copy_base()
            (base / "2026-10-19_2026-10-26").rename(base / name)
            self.add_scan(base / name)
            if moved:
                decisions = base / "decisions.md"
                decisions.write_text(decisions.read_text(encoding="utf-8").replace("2026-10-19", moved), encoding="utf-8")
            return self.ledger(base=base)
        normal, items = book("2026-10-19_2026-10-26")  # 正常日期、正常时区：照常认，照常接
        self.assertEqual((normal["gaps"], normal["resume"], items["2026-10-19/N1"]["stage"]), ([], ["2026-10-19/N1"], "做了没交"))
        for name, moved in (("2026-10-19_2026-10-12", None), ("2026-10-19_2026-10-19", None), ("2026-10-19_2026-02-30", None),
                            ("2026-02-30_2026-03-06", "2026-02-30"), ("2026-13-01_2026-13-08", "2026-13-01")):
            ledger, items = book(name, moved)
            key = "%s/N1" % name[:10]
            self.assertEqual((items[key]["stage"], items[key]["decision"]), ("做了没交", "做"), name)  # 有可接的
            self.assertEqual((ledger["resume"], ledger["gaps"]), ([], ["ledger_window_unknown"]), name)  # 但这次不接
            self.assertIn("这次不自动接", ledger["resume_off"], name)
            self.assertIsNone(se.window_zone(Path(ledger["base"]) / name, "Asia/Shanghai"), name)

    def test_incomplete_scan_of_this_run_exempts_nothing(self):
        """这次输出目录自己的清单不完整：认不出这次是哪个窗口，历史提案一条都不豁免。"""
        for name, fields in (("空的", {}), ("缺结束日", {"start": "2026-10-19", "timezone": "Asia/Shanghai"}),
                             ("时区是空的", {"start": "2026-10-19", "end_exclusive": "2026-10-26", "timezone": ""}),
                             ("起止日对不上", {"start": "2026-10-26", "end_exclusive": "2026-11-02", "timezone": "Asia/Shanghai"})):
            base = self.tmp / ("now-%d" % len(list(self.tmp.iterdir())))
            self.add_scan(base / "2026-10-19_2026-10-26")
            (base / "2026-10-19_2026-10-26" / "提案.md").write_text(GOOD, encoding="utf-8")
            out = base / "2026-10-19_2026-10-26-2"
            out.mkdir()
            (out / "sessions.json").write_text(json.dumps({"window": fields, "usage": []}), encoding="utf-8")
            ledger = se.build_ledger(base, self.root / "repo", "2026-11-17", self.root / "issues.json", self.root / "prs.json",
                                     self.root / "usage.jsonl", scan_dir=out)
            self.assertEqual((ledger["unanswered"], ledger["hold"]), (["2026-10-19/E1", "2026-10-19/N1"], True), name)

    def test_mixed_scan_timezones_count_as_a_gap(self):
        """各期清单时区不一致时，按日期看是接上的，实际中间可能有空档：报成缺口，check 不让判「见效」「没机会」。"""
        def used(zones):
            base = self.tmp / ("mix-%d" % len(list(self.tmp.iterdir())))
            for (start, end), where in zip((("2026-10-27", "2026-11-03"), ("2026-11-03", "2026-11-10")), zones):
                (base / ("%s_%s" % (start, end))).mkdir(parents=True)
                (base / ("%s_%s" % (start, end)) / "sessions.json").write_text(json.dumps(
                    {"window": {"start": start, "end_exclusive": end, "timezone": where}, "usage": [{"skill": "doc-polish", "calls": 1}]}), encoding="utf-8")
            return se.Usage(self.tmp / "none.jsonl", base).since("doc-polish", "2026-10-26T20:00:00+00:00", "2026-11-12")
        for zones in (("Asia/Shanghai", "America/Los_Angeles"), ("America/Los_Angeles", "Asia/Shanghai")):
            mixed = used(zones)
            self.assertIn("scan_timezones_mixed", mixed["scan_gaps"], zones)
            book = {"push": [], "due": ["2026-10-19/E1"], "items": [{"id": "2026-10-19/E1", "stage": "该回量", "usage": mixed}]}
            for verdict in ("见效", "没机会"):
                text = GOOD.replace("## 四、上线后的效果\n\n无", "## 四、上线后的效果\n\n- **2026-10-19/E1 doc-polish**：%s。H05。" % verdict)
                self.assertTrue(any("没看全" in p for p in se.check_proposal(text, CheckCase.IDS, (), book)), (zones, verdict))
        self.assertEqual(used(("Asia/Shanghai", "Asia/Shanghai"))["scan_gaps"], [])

    def test_bad_scan_after_shipping_is_a_gap_not_a_crash(self):
        """已上线的技能（样例里的 2026-10-19/E1，10-27 合并）回量时，上线之后某一期的清单没有、读不了或对不上：
        总账照样出得来，那一期的次数不算进去，留缺口 scan_window_unknown，不能拿来判「见效」「没机会」。"""
        def scan(folder, usage=3, **window):
            folder.mkdir(parents=True, exist_ok=True)
            fields = dict({"start": folder.name[:10], "end_exclusive": folder.name[11:21], "timezone": "Asia/Shanghai"}, **window)
            rows = usage if isinstance(usage, list) else [{"skill": "doc-polish", "calls": usage}]
            (folder / "sessions.json").write_text(json.dumps(
                {"window": dict((k, v) for k, v in fields.items() if v != "去掉"), "usage": rows, "gaps": []}), encoding="utf-8")

        def book(damage, today="2026-11-17"):
            base = self.copy_base()
            scan(base / "2026-10-27_2026-11-03", 0)  # 跨着上线那天的一期
            scan(base / "2026-11-03_2026-11-10")  # 上线后第一期：好的，记了 3 次（damage 可以改写它）
            damage(base)
            ledger, items = self.ledger(today=today, base=base)  # 不能在这里报错退出
            return ledger, items["2026-10-19/E1"]

        def verdict(ledger, word):
            text = GOOD.replace("## 四、上线后的效果\n\n无", "## 四、上线后的效果\n\n- **2026-10-19/E1 doc-polish**：%s。H05。" % word)
            return [p for p in se.check_proposal(text, CheckCase.IDS, (), ledger) if "2026-10-19/E1" in p and "「## 四" in p]

        second = "2026-11-10_2026-11-17"
        ledger, item = book(lambda base: scan(base / second, 2))  # 两期都好：照常数、照常判
        self.assertEqual((item["stage"], item["shipped"]), ("该回量", "2026-10-27"))
        self.assertEqual([item["usage"][k] for k in ("scan", "scan_windows", "scan_gaps", "scan_unknown")], [5, 2, [], []])
        self.assertEqual(verdict(ledger, "见效"), [])
        ledger, item = book(lambda base: scan(base / second, 2, timezone="去掉"))  # 没有时区那一栏的旧清单：按默认时区，照常数
        self.assertEqual([item["usage"][k] for k in ("scan", "scan_windows", "scan_gaps")], [5, 2, []])

        bad = {
            "时区不认得": lambda base: scan(base / second, 9, timezone="Mars/Olympus"),
            "时区是空的": lambda base: scan(base / second, 9, timezone=""),
            "window 缺结束日": lambda base: scan(base / second, 9, end_exclusive="去掉"),
            "起止日和目录名对不上": lambda base: scan(base / second, 9, start="2026-11-11"),
            "调用数不是整数": lambda base: scan(base / second, [{"skill": "doc-polish", "calls": "9"}]),
            "调用数是负的": lambda base: scan(base / second, -9),
            "usage 缺 skill": lambda base: scan(base / second, [{"calls": 9}]),
            "同一个 skill 两行": lambda base: scan(base / second, [{"skill": "doc-polish", "calls": 0}, {"skill": "doc-polish", "calls": 9}]),
            "清单不是 JSON": lambda base: (scan(base / second, 9), (base / second / "sessions.json").write_text("{坏了", encoding="utf-8")),
            "目录在、清单没有": lambda base: (base / second).mkdir(),
            "目录名是不存在的日期": lambda base: scan(base / "2026-11-31_2026-12-05", 9),
            "目录名的月份不存在": lambda base: scan(base / "2026-13-01_2026-13-08", 9),
            "目录名起止颠倒": lambda base: scan(base / "2026-11-17_2026-11-10", 9),
        }
        for name, damage in bad.items():
            ledger, item = book(damage)
            used = item["usage"]
            self.assertEqual((used["scan"], used["scan_windows"]), (3, 1), name)  # 坏的那一期的 9 次没算进去
            self.assertIn("scan_window_unknown", used["scan_gaps"], name)
            self.assertEqual(len(used["scan_unknown"]), 1, name)
            self.assertIn("那一期用没用过不知道", se.render_ledger(ledger), name)
            for word in ("见效", "没机会"):
                self.assertTrue(any("没看全" in p for p in verdict(ledger, word)), (name, word))
            self.assertEqual(verdict(ledger, "数据不足"), [], name)

        # usage、gaps 写成了别的东西（null、{}、""）：不能当成「0 次调用」「没有缺口」。上线后只有这一期时，它撑不起任何一期完整清单
        def only(**fields):
            def damage(base):
                scan(base / "2026-11-03_2026-11-10", 0)
                data = json.loads((base / "2026-11-03_2026-11-10" / "sessions.json").read_text(encoding="utf-8"))
                data.update(fields)
                for key in [k for k, v in data.items() if v == "去掉"]:
                    del data[key]
                (base / "2026-11-03_2026-11-10" / "sessions.json").write_text(json.dumps(data), encoding="utf-8")
            return book(damage, today="2026-11-10")
        for name, fields in (("usage 是 {}", {"usage": {}}), ("usage 是空字符串", {"usage": ""}), ("usage 是 null", {"usage": None}),
                             ("usage 是 0", {"usage": 0}), ("gaps 是 {}", {"gaps": {}}), ("gaps 是空字符串", {"gaps": ""}),
                             ("gaps 是 null", {"gaps": None}), ("gaps 里不是字符串", {"gaps": [1]})):
            ledger, item = only(**fields)
            used = item["usage"]
            self.assertEqual((used["scan_windows"], used["scan_gaps"], used["scan_unknown"]),
                             (0, ["scan_window_unknown"], ["2026-11-03_2026-11-10"]), name)
            for word in ("见效", "没触发", "没机会"):
                self.assertTrue(verdict(ledger, word), (name, word))
            self.assertEqual(verdict(ledger, "数据不足"), [], name)
        for name, fields in (("真的空列表", {"usage": [], "gaps": []}), ("旧清单没有这两栏", {"usage": "去掉", "gaps": "去掉"})):
            ledger, item = only(**fields)  # 合法：算一期完整清单、0 次调用，可以判「没触发」
            self.assertEqual((item["usage"]["scan"], item["usage"]["scan_windows"], item["usage"]["scan_gaps"]), (0, 1, []), name)
            self.assertEqual(verdict(ledger, "没触发"), [], name)

        # 坏清单整期在上线之前：和这条的回量无关，不留缺口
        ledger, item = book(lambda base: (scan(base / second, 2), scan(base / "2026-10-05_2026-10-12", 9, timezone="Mars/Olympus")))
        self.assertEqual([item["usage"][k] for k in ("scan", "scan_windows", "scan_gaps", "scan_unknown")], [5, 2, [], []])
        # 坏的那一期重跑过、同样起止日有一份好清单：好的那份照常数，但缺口照留（坏的那份是哪个时区跑的不知道，盖的未必是同一段时间）
        for name, first_run in (("目录在、清单没有", lambda base: (base / second).mkdir()),
                                ("时区不认得", lambda base: scan(base / second, 9, timezone="Mars/Olympus"))):
            for where in ("Asia/Shanghai", "America/Los_Angeles"):
                ledger, item = book(lambda base: (first_run(base), scan(base / (second + "-2"), 2, timezone=where)))
                self.assertEqual((item["usage"]["scan"], item["usage"]["scan_unknown"]), (5, [second]), (name, where))
                self.assertIn("scan_window_unknown", item["usage"]["scan_gaps"], (name, where))
                for word in ("见效", "没机会"):
                    self.assertTrue(any("没看全" in p for p in verdict(ledger, word)), (name, where, word))
        # ChatGPT 举的路径：同起止日的两份，一份时区不认得、一份洛杉矶时间的好清单，上线在 10-27 00:30 UTC
        twin = self.tmp / "twin"
        scan(twin / "2026-10-27_2026-11-03", 9, timezone="Mars/Olympus")
        scan(twin / "2026-10-27_2026-11-03-2", 2, timezone="America/Los_Angeles")
        used = se.Usage(self.tmp / "none.jsonl", twin).since("doc-polish", "2026-10-27T00:30:00+00:00", "2026-11-10")
        self.assertEqual((used["scan"], used["scan_windows"], used["scan_gaps"], used["scan_unknown"]),
                         (2, 1, ["scan_window_unknown"], ["2026-10-27_2026-11-03"]))
        # --out 指到别处的输出目录：没有清单的只是个输出位置，不留缺口；有清单但坏了的照样留
        def elsewhere(prepare):
            base, out = self.copy_base(), Path(tempfile.mkdtemp(prefix="out-", dir=str(self.tmp)))
            for name in ("2026-10-27_2026-11-03", "2026-11-03_2026-11-10"):
                scan(base / name, 3 if name > "2026-11" else 0)
            prepare(out)
            return self.ledger(today="2026-11-17", base=base, scan_dir=out)[1]["2026-10-19/E1"]["usage"]
        self.assertEqual((elsewhere(lambda out: None)["scan_gaps"], elsewhere(lambda out: None)["scan_unknown"]), ([], []))
        broken = elsewhere(lambda out: (out / "sessions.json").write_text("{坏了", encoding="utf-8"))
        self.assertEqual((broken["scan_gaps"], len(broken["scan_unknown"]), broken["scan"]), (["scan_window_unknown"], 1, 3))
        # ChatGPT 举的原路径：2 月 30 日的目录在上线之后，直接用 Usage 数
        lost = self.tmp / "feb"
        scan(lost / "2026-02-30_2026-03-06", 9)
        used = se.Usage(self.tmp / "none.jsonl", lost).since("doc-polish", "2026-02-01T10:00:00+08:00", "2026-03-10")
        self.assertEqual((used["scan"], used["scan_windows"], used["scan_gaps"], used["scan_unknown"]), (0, 0, ["scan_window_unknown"], ["2026-02-30_2026-03-06"]))

    def test_issue_numbers_of_other_repos_do_not_count(self):
        """决定里写的别的仓库的号（agent-kit#287）恰好和 my-skills 一张开着的任务单重号：不算这一条的任务单，不自动接。"""
        base = self.copy_base()
        text = (base / "decisions.md").read_text(encoding="utf-8").replace("| 做 | my-skills#11 |", "| 做 | PR #15；关联 agent-kit#287，另见 #288、other/my-skills#289 |")
        (base / "decisions.md").write_text(text, encoding="utf-8")
        issues, prs = self.tmp / "issues-287.json", self.tmp / "prs-15.json"
        issues.write_text(json.dumps([{"number": n, "title": "别的事"} for n in (287, 288, 289)], ensure_ascii=False))
        prs.write_text(json.dumps([{"number": 15, "title": "interview-intake", "state": "CLOSED", "headRefName": "claude/interview"}]))
        book, items = self.ledger(base=base, issues=issues, prs=prs)
        self.assertEqual((items["2026-10-19/N1"]["issues"], items["2026-10-19/N1"]["stage"], book["resume"]), ([], "已批，没登记任务单", []))
        own = text.replace("关联 agent-kit#287", "关联 Natsukashii1997/my-skills#287")
        (base / "decisions.md").write_text(own, encoding="utf-8")
        self.assertEqual(self.ledger(base=base, issues=issues, prs=prs)[1]["2026-10-19/N1"]["issues"], ["287"])

    def test_item_with_only_a_pull_request_number_is_not_resumed(self):
        """决定里只记了合并请求号、没有任务单号，那个合并请求又关了没合：不自动接，单列请补任务单号。"""
        base = self.copy_base()
        text = (base / "decisions.md").read_text(encoding="utf-8").replace("| 做 | my-skills#11 |", "| 做 | PR #15 |")
        (base / "decisions.md").write_text(text, encoding="utf-8")
        prs = self.tmp / "prs-closed.json"
        prs.write_text(json.dumps([{"number": 15, "title": "interview-intake", "state": "CLOSED", "headRefName": "claude/interview"}]))
        book, items = self.ledger(base=base, prs=prs)
        self.assertEqual((items["2026-10-19/N1"]["issues"], items["2026-10-19/N1"]["prs"]), ([], ["15"]))
        self.assertEqual((items["2026-10-19/N1"]["stage"], book["resume"]), ("已批，没登记任务单", []))
        self.assertIn("只记了合并请求 #15", items["2026-10-19/N1"]["evidence"])

    def test_adding_a_number_keeps_the_approval_date(self):
        """补登记任务单号、合并请求号不改批复日期；常浩又说了一次（不带号）才重新计。"""
        base = self.copy_base()
        (base / "decisions.md").write_text("", encoding="utf-8")
        for day, extra in (("2026-10-26", ["--issue", "99"]), ("2026-10-28", ["--pr", "15"]), ("2026-11-05", ["--issue", "98"])):
            run_cli(["decide", "2026-10-19/N1", "做", "--date", day, "--base", str(base)] + extra)
        item = self.ledger(base=base, issues=self.tmp / "none.json")[1]["2026-10-19/N1"]
        self.assertEqual((item["decided"], item["issues"], item["prs"]), ("2026-10-26", ["99", "98"], ["15"]))
        run_cli(["decide", "2026-10-19/N1", "做", "--note", "推进", "--date", "2026-11-06", "--base", str(base)])
        self.assertEqual(self.ledger(base=base)[1]["2026-10-19/N1"]["decided"], "2026-11-06")
        run_cli(["decide", "2026-10-19/N1", "观察", "--issue", "99", "--date", "2026-11-07", "--base", str(base)])  # 换了决定：照改
        self.assertEqual(self.ledger(base=base)[1]["2026-10-19/N1"]["decided"], "2026-11-07")

    def test_idle_strikes_must_be_consecutive(self):
        def stage(*verdicts):
            base = self.copy_base()
            for index, verdict in enumerate(verdicts):
                start = date(2026, 11, 2) + timedelta(days=7 * index)
                self.add_proposal(base, start.isoformat(), (start + timedelta(days=7)).isoformat(),
                                  GOOD.replace("## 四、上线后的效果\n\n无", "## 四、上线后的效果\n\n- **2026-10-19/E1 doc-polish**：%s。" % verdict))
            return self.ledger(base=base, today="2026-11-24")[1]["2026-10-19/E1"]["stage"]
        self.assertEqual(stage("没机会", "没机会"), "两次没机会")
        self.assertNotEqual(stage("没机会", "被纠正", "没机会"), "两次没机会")  # 中间真用过一次，不算连续

    def test_unreadable_repo_beats_watching(self):
        book = se.build_ledger(self.root / "base", self.tmp / "not-a-repo", "2026-11-24", None, None, self.root / "usage.jsonl")
        item = dict((i["id"], i) for i in book["items"])["2026-10-19/N2"]  # 决定是「观察」，仓库读不了：不推算观察到期
        self.assertEqual(item["stage"], "已批，状态未核对")

    def test_merge_found_through_the_pull_request_list(self):
        """主干的合并提交标题里没有任务单号、决定里也没记合并请求号：靠合并请求列表里认到的号去主干上找。"""
        base = self.copy_base()
        text = (base / "decisions.md").read_text(encoding="utf-8").replace("my-skills#13；PR #14", "my-skills#77")
        (base / "decisions.md").write_text(text, encoding="utf-8")
        repo = self.tmp / "repo-body"
        shutil.copytree(self.root / "repo", repo)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty",
                        "-m", "doc-polish 1.2.0 (#31)\n\nCloses #77"], check=True, env=dict(os.environ, GIT_COMMITTER_DATE="2026-11-01T10:00:00+08:00"))
        prs = self.tmp / "prs-31.json"
        prs.write_text(json.dumps([{"number": 31, "title": "doc-polish 1.2.0", "state": "MERGED", "headRefName": "claude/77-doc-polish"}]))
        book = se.build_ledger(base, repo, self.TODAY, self.root / "issues.json", prs, self.root / "usage.jsonl")
        self.assertEqual(dict((i["id"], i) for i in book["items"])["2026-10-19/E1"]["shipped"], "2026-11-01")

    def test_ledger_leaves_no_bytecode_in_the_repo(self):
        """仓库只读：跑 ledger 不在 skills 目录里留 __pycache__。"""
        skills = self.tmp / "clean" / "skills"
        for name in ("skill-evolution", "session-retro"):
            shutil.copytree(HERE.parents[1] / name / "scripts", skills / name / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        done = subprocess.run([sys.executable, str(skills / "skill-evolution" / "scripts" / "skill_evolution.py"), "ledger", "--base", str(self.root / "base"),
                               "--repo", str(self.root / "repo"), "--issues", str(self.root / "issues.json"), "--prs", str(self.root / "prs.json"),
                               "--usage", str(self.root / "usage.jsonl"), "--today", self.TODAY, "--out", str(self.tmp / "clean-out")],
                              capture_output=True, text=True, env=dict((k, v) for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([str(path) for path in skills.rglob("__pycache__")], [])

    def test_rebase_is_not_progress(self):
        """接手后只变基、没有新提交：提交时间变了，作者时间没变，照样算一次没进展。"""
        base, repo = self.copy_base(), self.tmp / "repo-rebased"
        shutil.copytree(self.root / "repo", repo)
        env = dict(os.environ, GIT_COMMITTER_DATE="2026-11-04T10:00:00+08:00")
        subprocess.run(["git", "-C", str(repo), "checkout", "-q", "claude/11-interview-intake"], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--amend", "--no-edit"], check=True, env=env)
        subprocess.run(["git", "-C", str(repo), "checkout", "-q", "main"], check=True)
        for day in ("2026-11-03", "2026-11-08"):
            run_cli(["decide", "2026-10-19/N1", "接手", "--note", "每周运行", "--date", day, "--base", str(base)])
        book = se.build_ledger(base, repo, self.TODAY, self.root / "issues.json", self.root / "prs.json", self.root / "usage.jsonl")
        self.assertEqual((book["resume"], book["resume_spent"]), ([], ["2026-10-19/N1"]))

    def test_shipped_item_is_due_after_two_weeks(self):
        book, items = self.ledger()
        item = items["2026-10-19/E1"]
        self.assertEqual((item["stage"], item["shipped"], item["review_due"]), ("该回量", "2026-10-27", "2026-11-10"))
        self.assertEqual(item["usage"]["hook"], 0)  # 上线前那 1 次不算
        self.assertEqual(book["due"], ["2026-10-19/E1"])
        _, earlier = self.ledger(today="2026-11-09")
        self.assertEqual((earlier["2026-10-19/E1"]["stage"], earlier["2026-10-19/E1"]["group"]), ("上线观察期", "going"))

    def test_verdicts_move_a_shipped_item_on(self):
        section = "# x\n\n## 四、上线后的效果\n\n- **2026-10-19/E1 doc-polish**：%s。依据略。\n"
        base = self.copy_base()
        self.add_proposal(base, "2026-11-02", "2026-11-09", section % "见效")
        self.assertEqual(self.ledger(base=base)[1]["2026-10-19/E1"]["group"], "closed")
        base = self.copy_base()
        self.add_proposal(base, "2026-11-02", "2026-11-09", section % "没触发")
        self.assertEqual(self.ledger(base=base)[1]["2026-10-19/E1"]["stage"], "上线后没触发")
        self.add_proposal(base, "2026-11-09", "2026-11-16", "# x\n\n### E1 doc-polish 再改触发\n\n- **skill**：doc-polish\n- **接续**：2026-10-19/E1\n- **推荐**：做\n")
        self.assertEqual(self.ledger(base=base)[1]["2026-10-19/E1"]["stage"], "已并入 2026-11-09/E1")
        base = self.copy_base()
        self.add_proposal(base, "2026-11-02", "2026-11-09", section % "没机会")
        _, items = self.ledger(base=base, today="2026-11-20")
        self.assertEqual((items["2026-10-19/E1"]["stage"], items["2026-10-19/E1"]["review_due"]), ("上线观察期", "2026-12-07"))
        self.add_proposal(base, "2026-11-30", "2026-12-07", section % "没机会")
        self.assertEqual(self.ledger(base=base, today="2026-12-08")[1]["2026-10-19/E1"]["stage"], "两次没机会")

    def test_not_triggered_has_three_ways_out(self):
        """判了「没触发」之后不能周周原样挂着：接续、等一等再量、关闭，三条路都要走得通。"""
        base = self.copy_base()
        self.add_proposal(base, "2026-11-02", "2026-11-09", "# x\n\n## 四、上线后的效果\n\n- **2026-10-19/E1 doc-polish**：没触发。依据略。\n")
        item = self.ledger(base=base)[1]["2026-10-19/E1"]
        self.assertEqual((item["stage"], item["group"]), ("上线后没触发", "push"))
        self.assertIn("「2026-10-19/E1 观察」", item["next"])
        self.assertIn("「关闭 2026-10-19/E1」", item["next"])
        decide = ["decide", "2026-10-19/E1", "观察", "--note", "说明已写清，转规则", "--date", "2026-11-10", "--base", str(base)]
        self.assertEqual(run_cli(decide)[0], 0)
        item = self.ledger(base=base, today="2026-11-17")[1]["2026-10-19/E1"]  # 等一等：不再催，也没丢掉「已上线」
        self.assertEqual((item["stage"], item["group"], item["shipped"], item["review_due"]), ("上线观察期", "going", "2026-10-27", "2026-12-08"))
        item = self.ledger(base=base, today="2026-12-08")[1]["2026-10-19/E1"]
        self.assertEqual((item["stage"], item["group"]), ("该回量", "due"))
        self.assertEqual(run_cli(["decide", "2026-10-19/E1", "关闭", "--date", "2026-12-08", "--base", str(base)])[0], 0)
        self.assertEqual(self.ledger(base=base, today="2026-12-09")[1]["2026-10-19/E1"]["group"], "closed")
        # 从没上线过的候选记「观察」，还是原来的观察中
        self.assertEqual(self.ledger(base=base)[1]["2026-10-19/N2"]["stage"], "观察中")

    def test_scan_count_needs_a_session_list(self):
        """周扫描口径：上线后没有任何一期清单时是没数据，不是 0 次；这次的输出目录不在 base 下也要算进去。"""
        book, items = self.ledger()
        self.assertEqual(items["2026-10-19/E1"]["usage"]["scan_windows"], 0)
        self.assertIn("这个口径没数据（不是 0 次）", se.render_ledger(book))
        out = self.tmp / "elsewhere"
        out.mkdir()
        (out / "sessions.json").write_text(json.dumps({"window": {"start": "2026-11-02", "end_exclusive": "2026-11-09"},
                                                         "usage": [{"skill": "doc-polish", "calls": 2}]}), encoding="utf-8")
        book, items = self.ledger(scan_dir=out)
        self.assertEqual((items["2026-10-19/E1"]["usage"]["scan"], items["2026-10-19/E1"]["usage"]["scan_windows"]), (2, 1))
        self.assertEqual(items["2026-10-19/E1"]["usage"]["scan_missing"], ["2026-10-27 至 2026-11-01"])  # 10-27 上线，头一周没有清单
        self.assertIn("周扫描记 2 次（上线后 1 期，这几段没有清单：2026-10-27 至 2026-11-01）", se.render_ledger(book))

    def test_watching_expires_but_unanswered_proposals_never_do(self):
        _, items = self.ledger()
        self.assertEqual((items["2026-10-19/N2"]["stage"], items["2026-10-19/N2"]["group"]), ("观察中", "going"))
        self.assertEqual(self.ledger(today="2026-11-24")[1]["2026-10-19/N2"]["stage"], "观察到期")
        base = self.copy_base()
        (base / "decisions.md").write_text("", encoding="utf-8")
        for today in ("2026-10-27", "2026-11-10", "2027-03-01"):  # 提出多久都一样：等到常浩回话为止
            item = self.ledger(base=base, today=today)[1]["2026-10-19/N1"]
            self.assertEqual((item["stage"], item["group"]), ("待批", "push"))
            self.assertIn("回复「做 2026-10-19/N1」「2026-10-19/N1 观察」或「不做 2026-10-19/N1」", item["next"])

    def test_approved_but_untouched(self):
        base = self.copy_base()
        (base / "decisions.md").write_text("| 2026-10-26 | 2026-10-19 周 N1 访谈纪要入库 | 做 | my-skills#99 |\n", encoding="utf-8")
        issues = self.tmp / "issues-99.json"
        issues.write_text(json.dumps([{"number": 99, "title": "立项"}]))
        item = self.ledger(base=base, issues=issues)[1]["2026-10-19/N1"]
        self.assertEqual((item["stage"], item["group"]), ("已批未动", "push"))
        item = self.ledger(base=base)[1]["2026-10-19/N1"]  # #99 不在开着的任务单里，主干上又找不到
        self.assertEqual(item["stage"], "已批，状态未核对")

    def test_real_decision_row_shapes(self):
        base = self.copy_base()
        (base / "decisions.md").write_text(
            "| 日期 | 提案 | 决定 | 后续 |\n|---|---|---|---|\n"
            "| 2026-10-26 | 2026-10-19 周 N1 访谈纪要入库 | 做 | 立项 my-skills#11，PR #14 合并；skill 名改为 doc-polish（重名） |\n"
            "| 2026-10-26 | 2026-10-19 周 E1 doc-polish | 做（待改动确认） | — |\n"
            "| 2026-10-27 | 2026-10-19 周 E1 doc-polish | 改动确认回「都按推荐」 | 和上一行同一个 PR |\n"
            "| 2026-10-27 | 随手记的一行 | 做 | — |\n", encoding="utf-8")
        book, items = self.ledger(base=base)
        self.assertEqual((items["2026-10-19/N1"]["issues"], items["2026-10-19/N1"]["prs"], items["2026-10-19/N1"]["skill"]), (["11"], ["14"], "doc-polish"))
        self.assertEqual((items["2026-10-19/E1"]["decision"], items["2026-10-19/E1"]["decided"]), ("做", "2026-10-26"))
        self.assertEqual(book["decisions_unparsed_lines"], [6])
        self.assertIn("ledger_decisions_unparsed", book["gaps"])

    def test_missing_inputs_are_gaps(self):
        book, items = self.ledger(issues=None, prs=None, usage=self.tmp / "nope.jsonl")
        self.assertEqual(book["gaps"], ["ledger_issues_missing", "ledger_prs_missing", "ledger_usage_missing"])
        self.assertEqual(items["2026-10-19/N1"]["stage"], "做了没交")  # 分支是本机读的，没网也认得出
        empty = se.build_ledger(self.root / "base", self.tmp / "not-a-repo", self.TODAY, None, None, self.root / "usage.jsonl")
        self.assertIn("ledger_repo_unreadable", empty["gaps"])
        self.assertEqual([i["stage"] for i in empty["items"] if i["decision"] == "做"], ["已批，状态未核对"] * 2)

    def test_cli_writes_private_files_and_reports(self):
        out = self.tmp / "ledger-out"
        argv = ["ledger", "--base", str(self.root / "base"), "--repo", str(self.root / "repo"), "--issues", str(self.root / "issues.json"),
                "--prs", str(self.root / "prs.json"), "--usage", str(self.root / "usage.jsonl"), "--today", self.TODAY]
        code, stdout, _ = run_cli(argv + ["--out", str(out)])
        self.assertEqual(code, 0)
        self.assertIn("先推进的 1 条（2026-10-19/N1），该回量的 1 条（2026-10-19/E1）", stdout)
        self.assertEqual(os.stat(str(out / "ledger.json")).st_mode & 0o777, 0o600)
        text = (out / "ledger.md").read_text(encoding="utf-8")
        self.assertIn("| 2026-10-19/N1 | 访谈纪要入库（interview-intake） | 做了没交 |", text)
        self.assertIn("钩子记 0 次", text)
        self.assertEqual(run_cli(argv + ["--out", str(self.root / "repo" / "x")])[0], 2)  # 不往 git 仓库里写
        self.assertEqual(run_cli(argv[:-1] + ["不是日期"])[0], 2)

    def test_stuck_approved_items_are_resumed(self):
        book, items = self.ledger()
        self.assertEqual((book["backlog"], book["hold"], book["resume"], book["resume_spent"]), (["2026-10-19/N1"], False, ["2026-10-19/N1"], []))
        text = se.render_ledger(book)
        self.assertIn("之前的提案都回过话了：照常找新候选", text)
        self.assertIn("## 这次接着做的（1 条", text)
        self.assertIn("- 2026-10-19/N1 访谈纪要入库（interview-intake）：做了没交。任务单 #11；分支 claude/11-interview-intake", text)

    def test_unanswered_proposal_holds_new_ones(self):
        root = make_fixture.build_ledger_case(make_fixture.build(self.tmp / "hold"), hold=True)
        args = (root / "base", root / "repo", self.TODAY, root / "issues.json", root / "prs.json", root / "usage.jsonl")
        book = se.build_ledger(*args)
        items = dict((item["id"], item) for item in book["items"])
        self.assertEqual((items["2026-10-19/N2"]["stage"], items["2026-10-19/N2"]["group"]), ("待批", "push"))
        self.assertEqual((book["unanswered"], book["hold"], book["resume"]), (["2026-10-19/N2"], True, ["2026-10-19/N1"]))  # 批过卡住的照样接着做
        self.assertIn("有 1 条提案还没回话（2026-10-19/N2）：这期不出新提案", se.render_ledger(book))
        first = "## 一、先推进的\n\n1. **2026-10-19/N2 y**：待批。%s\n2. **2026-10-19/N1 x**：做了没交。这次接着做。\n"
        text = GOOD[:GOOD.index("## 一、")] + first + "\n" + GOOD[GOOD.index("## 二、"):]
        self.assertTrue(any("要写清回哪句话" in p for p in se.check_ledger(text % "提出 15 天了。", book)))
        self.assertFalse(any("要写清回哪句话" in p for p in se.check_ledger(text % "回复「做 2026-10-19/N2」或「不做 2026-10-19/N2」。", book)))
        again = se.build_ledger(*args, find_new=True)
        self.assertFalse(again["hold"])
        self.assertIn("用户说了这次照常找新候选", se.render_ledger(again))
        self.add_scan(self.tmp / "2026-10-19_2026-10-26-2")
        rerun = se.build_ledger(*args, scan_dir=self.tmp / "2026-10-19_2026-10-26-2")  # 同一个窗口重跑：它自己上一版的提案不算没回话
        self.assertEqual((rerun["unanswered"], rerun["hold"]), ([], False))
        blind = se.build_ledger(*args, scan_dir=self.tmp / "2026-10-19_2026-10-26-3")  # 这次的清单没有：认不出是不是同一个窗口，不豁免
        self.assertEqual((blind["unanswered"], blind["hold"]), (["2026-10-19/N2"], True))

    def test_approved_but_only_recommended_to_watch_is_not_started(self):
        base = self.copy_base()
        text = (base / "decisions.md").read_text(encoding="utf-8").replace("N2 竞品周扫 | 观察 |", "N2 竞品周扫 | 做 |")
        (base / "decisions.md").write_text(text, encoding="utf-8")
        issues = self.tmp / "issues-12.json"
        issues.write_text(json.dumps([{"number": 11, "title": "立项"}, {"number": 12, "title": "立项：rival-scan"}], ensure_ascii=False))
        book, items = self.ledger(base=base, issues=issues)
        self.assertEqual((book["resume"], book["resume_manual"], book["hold"]), (["2026-10-19/N1"], ["2026-10-19/N2"], False))
        self.assertIn("不自动开工：请常浩在任务单里定边界和「怎么算见效」，定了回「推进 2026-10-19/N2」", items["2026-10-19/N2"]["next"])
        self.assertIn("不自动开工、等常浩定边界的：2026-10-19/N2", se.render_ledger(book))
        first = "## 一、先推进的\n\n1. **2026-10-19/N1 x**：做了没交。这次接着做。\n2. **2026-10-19/N2 y**：已批未动。%s\n"
        text = GOOD[:GOOD.index("## 一、")] + first + "\n" + GOOD[GOOD.index("## 二、"):]
        self.assertTrue(any("标的是「不自动开工」" in p for p in se.check_ledger(text % "这次接着做。", book)))
        self.assertFalse(any("标的是「不自动开工」" in p for p in se.check_ledger(text % "不自动开工，请常浩定边界。", book)))

    def test_resume_stops_after_two_tries_without_progress(self):
        base = self.copy_base()
        for day in ("2026-11-03", "2026-11-08"):
            self.assertEqual(run_cli(["decide", "2026-10-19/N1", "接手", "--note", "每周运行", "--date", day, "--base", str(base)])[0], 0)
        book, items = self.ledger(base=base)
        self.assertEqual(items["2026-10-19/N1"]["decision"], "做")  # 「接手」不是决定，不改它
        self.assertEqual((book["resume"], book["resume_spent"], items["2026-10-19/N1"]["resume_tries"]), ([], ["2026-10-19/N1"], 2))
        self.assertIn("自动接了 2 次（2026-11-03、2026-11-08）都没有新提交，不再自动接", items["2026-10-19/N1"]["next"])
        self.assertIn("不再自动接、要常浩看的：2026-10-19/N1", se.render_ledger(book))
        self.assertEqual(book["backlog"], ["2026-10-19/N1"])  # 还是算批了没上线
        run_cli(["decide", "2026-10-19/N1", "做", "--note", "推进", "--date", "2026-11-09", "--base", str(base)])  # 常浩又说了一次：重新数
        book, items = self.ledger(base=base)
        self.assertEqual((book["resume"], items["2026-10-19/N1"]["resume_tries"]), (["2026-10-19/N1"], 0))

    def test_closed_issue_with_a_local_branch_is_not_resumed(self):
        """合并发生在 GitHub 上、本机主干没拉：任务单已关，本机分支还在。不能当成做了没交再接一遍。"""
        issues = self.tmp / "issues-closed.json"
        issues.write_text(json.dumps([{"number": 12, "title": "候选：rival-scan"}]))
        book, items = self.ledger(issues=issues)
        self.assertEqual(items["2026-10-19/N1"]["stage"], "已批，状态未核对")
        self.assertEqual((book["resume"], book["backlog"]), ([], []))

    def test_approved_without_a_recorded_issue_is_not_resumed(self):
        """批的时候没记号：总账认不出它上没上线，不自动接、不占名额，请补号。"""
        base = self.copy_base()
        text = (base / "decisions.md").read_text(encoding="utf-8").replace("my-skills#13；PR #14", "—")
        (base / "decisions.md").write_text(text, encoding="utf-8")
        book, items = self.ledger(base=base)
        self.assertEqual((items["2026-10-19/E1"]["stage"], items["2026-10-19/E1"]["group"]), ("已批，没登记任务单", "push"))
        self.assertIn("decide 2026-10-19/E1 做 --issue", items["2026-10-19/E1"]["next"])
        self.assertEqual((book["resume"], book["backlog"], book["hold"]), (["2026-10-19/N1"], ["2026-10-19/N1"], False))

    def test_no_resume_when_inputs_are_missing(self):
        book, items = self.ledger(issues=None, prs=None)
        self.assertEqual(items["2026-10-19/N1"]["stage"], "做了没交")
        self.assertEqual(book["resume"], [])
        self.assertIn("这次不自动接", book["resume_off"])
        self.assertIn("这次不自动接", se.render_ledger(book))
        self.assertIsNone(self.ledger()[0]["resume_off"])

    def test_follow_up_does_not_close_an_approved_unshipped_item(self):
        base = self.copy_base()
        follow = GOOD.replace("- **改法**：description 加「美化一下」。\n", "- **改法**：description 加「美化一下」。\n- **接续**：2026-10-19/N1\n")
        self.add_proposal(base, "2026-11-02", "2026-11-09", follow)
        book, items = self.ledger(base=base)
        self.assertEqual(items["2026-10-19/N1"]["stage"], "做了没交")  # 还在总账上，照样接着做
        self.assertEqual(book["resume"], ["2026-10-19/N1"])

    def test_resume_word_only_for_approved_items(self):
        base = self.copy_base()
        code, _, stderr = run_cli(["decide", "2026-10-19/N2", "接手", "--base", str(base)])  # N2 批的是「观察」
        self.assertEqual(code, 2)
        self.assertIn("没有批过「做」，不能接手", stderr)
        self.assertNotIn("接手", (base / "decisions.md").read_text(encoding="utf-8"))

    def test_plan_picks_at_most_two_and_skips_what_is_moving(self):
        def row(key, stage, group, decided, **more):
            return dict(more, id=key, stage=stage, group=group, decision="做", decided=decided, progress=decided, issues=[key])
        rows = [row("2026-10-05/N1", "已批未动", "push", "2026-10-06"), row("2026-10-12/E1", "做了没交", "push", "2026-10-20"),
                row("2026-10-12/N2", "做了没交", "push", "2026-10-13"), row("2026-10-19/N1", "已批未动", "going", "2026-11-08"),
                row("2026-10-19/E2", "待合并", "going", "2026-10-26"), row("2026-09-01/E1", "上线观察期", "going", "2026-09-02", shipped="2026-11-01"),
                dict(id="2026-10-19/N3", stage="观察到期", group="push", decision="观察", decided="2026-10-01")]
        plan = se.plan_run(rows)
        self.assertEqual(plan["resume"], ["2026-10-12/N2", "2026-10-12/E1"])  # 写完没交的先接，其中批得早的在前；刚批的、开着合并请求的不接
        self.assertEqual(len(plan["backlog"]), 5)  # 上线了的和只是观察的不算
        self.assertEqual(se.plan_run(rows, verified=False)["resume"], [])
        no_issue = [dict(r, issues=[]) if r["id"] == "2026-10-12/N2" else r for r in rows]  # 不管判成哪一站，没有任务单号的不接
        self.assertNotIn("2026-10-12/N2", se.plan_run(no_issue)["resume"])
        self.assertFalse(plan["hold"])  # 批了没上线的再多，也不拦新提案
        waiting = rows + [dict(id="2026-10-26/E1", stage="待批", group="push", decision=None, proposed="2026-11-02")]
        self.assertEqual((se.plan_run(waiting)["hold"], se.plan_run(waiting)["unanswered"]), (True, ["2026-10-26/E1"]))
        self.assertFalse(se.plan_run(waiting, find_new=True)["hold"])
        self.assertFalse(se.plan_run(waiting, current=("2026-10-26", "2026-11-02", None))["hold"])
        self.assertTrue(se.plan_run(waiting, current=("2026-10-26", "2026-11-09", None))["hold"])  # 结束日不同就不是同一个窗口

    def test_decide_appends_a_row_the_ledger_reads(self):
        base = self.copy_base()
        (base / "decisions.md").unlink()
        self.assertEqual(run_cli(["decide", "2026-10-19/N9", "做", "--base", str(base)])[0], 2)  # 没有这条提案
        self.assertEqual(run_cli(["decide", "N1", "做", "--base", str(base)])[0], 2)
        code, stdout, _ = run_cli(["decide", "2026-10-19/N1", "做", "--issue", "11", "--skill", "intake", "--note", "先做这条", "--date", "2026-10-26", "--base", str(base)])
        self.assertEqual(code, 0)
        self.assertIn("| 2026-10-26 | 2026-10-19 周 N1 访谈纪要入库 | 做 | my-skills#11；skill：intake；备注：先做这条 |", stdout)
        run_cli(["decide", "2026-10-19/N2", "关闭", "--base", str(base), "--date", "2026-11-01"])
        self.assertEqual(os.stat(str(base / "decisions.md")).st_mode & 0o777, 0o600)
        _, items = self.ledger(base=base)
        self.assertEqual((items["2026-10-19/N1"]["decision"], items["2026-10-19/N1"]["issues"], items["2026-10-19/N1"]["skill"]), ("做", ["11"], "intake"))
        self.assertEqual(items["2026-10-19/N1"]["stage"], "做了没交")
        self.assertEqual(items["2026-10-19/N2"]["group"], "closed")


if __name__ == "__main__":
    unittest.main()
