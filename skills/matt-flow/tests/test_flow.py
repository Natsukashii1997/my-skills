#!/usr/bin/env python3
"""flow.py 的测试：临时目录里造仓库，gh 用 PATH 里的假脚本，HOME 指到临时目录。卡和原话都是合成的。

  python3 -m unittest discover -s skills/matt-flow/tests -v
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "flow.py"
SPEC = importlib.util.spec_from_file_location("flow", SCRIPT)
FLOW = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FLOW)
# macOS 的 /usr/bin/git 是个转接壳，每次多花一倍时间；--exec-path 里的是真身。
GIT = shutil.which("git", path=os.pathsep.join(
    [subprocess.check_output(["git", "--exec-path"], text=True).strip(), os.environ["PATH"]]))

FAKE_GH = r'''
import json, os, sys, time
here, args = sys.argv[1], sys.argv[2:]
with open(os.path.join(here, "gh.log"), "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\n")
with open(os.path.join(here, "gh.json"), encoding="utf-8") as f:
    state = json.load(f)
what = " ".join(args[:2])
if state["sleep"]:
    time.sleep(30)
for key, (code, text) in state["fail"].items():
    if " ".join(args).startswith(key):
        sys.exit(print(text, file=sys.stderr) or code)

def pick(row):
    # 只给它要过的字段：脚本用了没要的，这里就会露馅。
    return {field: row[field] for field in args[args.index("--json") + 1].split(",")}

if what == "repo view":
    if args[2] not in state["repos"]:
        sys.exit("GraphQL: Could not resolve to a Repository with the name '%s'. (repository)" % args[2])
    data = {field: {"nameWithOwner": args[2], "visibility": state["repos"][args[2]]}[field]
            for field in args[args.index("--json") + 1].split(",")}
elif what == "pr list":
    data = [pick(row) for row in state[args[args.index("--state") + 1]][:int(args[args.index("--limit") + 1])]]
elif what == "issue view":
    if args[2] not in state["issues"]:
        sys.exit("GraphQL: Could not resolve to an issue or pull request with the number of %s. (repository.issue)" % args[2])
    data = pick(state["issues"][args[2]])
elif args[0] == "api":
    data = state["native"].get(args[1].rsplit("/", 1)[1], 0)
else:
    sys.exit("假 gh 不认识：" + " ".join(args))
sys.stdout.buffer.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))
'''

GH_BROKEN = {  # 名字 → (假 gh 怎么坏, 输出里该写的原因)
    "没登录": ({"fail": {"": (4, "To get started with GitHub CLI, please run:  gh auth login")}},
            "To get started with GitHub CLI, please run:  gh auth login"),
    "报错": ({"fail": {"": (1, "error connecting to api.github.com\ncheck your internet connection")}},
           "error connecting to api.github.com"),
    "报错没写原因": ({"fail": {"": (1, "")}}, "gh 退出码 1"),
    "超时": ({"sleep": True}, "gh 超过 2 秒没回"),
    "没装": ({}, "gh 没装或跑不起来"),  # 放最后：假 gh 删了就不放回去
}

SKILLS_SECTION = """\
# 协作约定

| 开需求、拆任务 | 下面「Agent skills」一节 |

## Agent skills

看板见 `docs/agents/issue-tracker.md`，标签见 `docs/agents/triage-labels.md`，领域文档见 `docs/agents/domain.md`。
"""
TRACKER = """\
# Issue 看板：GitHub

标签见 `triage-labels.md`。
地图用法照 `~/.agents/skills/setup-matt-pocock-skills/issue-tracker-github.md`，指针写进 `map.md`。
"""
LOCAL_TRACKER = "# Issue tracker: Local Markdown\n\nStatus 的写法见 `triage-labels.md`，指针写进 `map.md`。\n"
LABELS = """\
# 分流标签

| 规范角色 | 仓库标签 |
|---|---|
| `needs-info` | `缺信息` |
| ready-for-agent | 可以开工 |
| wontfix | |
"""
KEEP_LOCAL = "  他不同意公开的，原话写进主目录 .scratch/<功能>/原话.md（先确认没进 git），issue 里写「原话在本机」，实现和审查照样对照它\n"
QUOTES = "## 常浩原话\n\n- 「不要弹窗」—— 2026-12-26，问透想法\n"
CARD = f"""\
## What to build

能用邮箱登录。

## 验收标准

- [ ] 输错密码有提示

## 被谁挡着

无，可以直接开始

{QUOTES}"""
LOCAL_CARD = f"""\
# 03: 登录页

**What to build:** 能用邮箱登录。

**Blocked by:** 01

**Status:** ready-for-agent

- [ ] 输错密码有提示

{QUOTES}"""


def issue(number, **more):
    return {"number": number, "title": "登录页", "state": "OPEN", "assignees": [], "body": CARD,
            "labels": [{"name": "ready-for-agent"}], "url": f"https://github.com/me/proj/issues/{number}", **more}


def pull(number, branch, **more):
    return {"number": number, "title": "改一处", "body": "", "headRefName": branch, "headRefOid": "0" * 40,
            "isDraft": False, "author": {"login": "me"}, "updatedAt": "2026-12-20T12:00:00Z", **more}


def setUpModule():
    """假的 gh 和 git 只写一份，各测试放软链：macOS 头一次跑新写的脚本要先检查，每个多花一百多毫秒。"""
    global FAKES
    FAKES = pathlib.Path(tempfile.mkdtemp(prefix="flow 假命令-"))
    (FAKES / "gh.py").write_text(FAKE_GH, encoding="utf-8")
    for name, body in {  # ${0%/*} 是软链所在的目录，调用记录和假数据都在那
        # -B：苹果的 Python 3.9 会把字节码缓存写进 HOME，下面查「有没有写东西」时会误报。
        "gh": f'exec "{sys.executable}" -ISB "{FAKES}/gh.py" "${{0%/*}}" "$@"',
        # 环境变量 FAIL_GIT=remote 时，git remote 那条就报错。
        "git": 'echo "$*" >> "${0%/*}/git.log"\n'
               'case " $* " in *" ${FAIL_GIT:-不坏} "*) echo "fatal: 假装坏了" >&2; exit 128;; esac\n'
               f'exec "{GIT}" "$@"',
    }.items():
        (FAKES / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (FAKES / name).chmod(0o755)


def tearDownModule():
    shutil.rmtree(FAKES)


class FlowTest(unittest.TestCase):
    """每个测试一个新仓库，路径里带空格和中文。"""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="flow 测试-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home, self.bin, self.repo = self.tmp / "home", self.tmp / "bin", self.tmp / "项目 甲"
        self.write(self.home / ".gitconfig", "[user]\nname = t\nemail = t@example.com\n[init]\ndefaultBranch = main\n"
                                             "[gc]\nauto = 0\n[maintenance]\nauto = false\n")
        self.bin.mkdir()
        for name in ("gh", "git"):
            (self.bin / name).symlink_to(FAKES / name)
        keep = {name: os.environ[name] for name in ("TMPDIR", "DEVELOPER_DIR") if name in os.environ}
        patch = mock.patch.dict(os.environ, {**keep, "PATH": str(self.bin), "HOME": str(self.home),
                                             "GIT_CONFIG_NOSYSTEM": "1"}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.state = {"sleep": False, "fail": {}, "open": [], "merged": [], "issues": {}, "native": {},
                      "repos": {"me/proj": "PRIVATE", "up/proj": "PUBLIC"}}
        self.gh()

    # ---- 搭环境 ----

    def write(self, path, text):
        path = self.repo / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def git(self, *args, cwd=None, **env):
        done = subprocess.run([GIT, *map(str, args)], cwd=cwd or self.repo, env={**os.environ, **env},
                              capture_output=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def gh(self, **changes):
        self.state.update(changes)
        self.write(self.bin / "gh.json", json.dumps(self.state))

    def config(self, tracker=TRACKER):
        """2、3 档用的配置齐全的目录，还不是 git 仓库：和 git 无关的检查用它就够，快很多。"""
        self.write("AGENTS.md", SKILLS_SECTION)
        self.write("docs/agents/issue-tracker.md", tracker)
        self.write("docs/agents/domain.md", "# 领域文档\n")
        self.write("docs/agents/triage-labels.md", "| 规范角色 | 仓库标签 |\n|---|---|\n")

    def make(self, github=True):
        """有一个提交的仓库。远端写的是 github.com，靠 insteadOf 实际连本地裸仓库，所以 git remote -v 里看不出 GitHub。"""
        self.config(TRACKER if github else LOCAL_TRACKER)
        self.git("init", "-q")
        self.save()
        if github:
            self.remote = self.tmp / "远端.git"
            self.git("clone", "-q", "--bare", self.repo, self.remote)
            self.git("config", f"url.{self.remote}.insteadOf", "https://github.com/me/proj.git")
            self.git("remote", "add", "origin", "https://github.com/me/proj.git")
            self.git("fetch", "-q", "origin")

    def save(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "存一下")

    def branch(self, name, day=1):
        """比 main 多一个提交的分支，不切过去，返回提交号。"""
        when = f"2026-12-{day:02d}T12:00:00Z"
        oid = self.git("commit-tree", "-p", "main", "-m", name, "main^{tree}", GIT_COMMITTER_DATE=when)
        self.git("branch", name, oid)
        return oid

    def tree(self, name):
        """新分支，开在自己的 worktree 里，返回目录。"""
        path = self.tmp / "工作树" / name.replace("/", " ")
        self.git("worktree", "add", "-q", "-b", name, path)
        return path

    # ---- 跑和看 ----

    def flow(self, command, *args, at=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = FLOW.main([command, "--dir", str(at or self.repo), *map(str, args)])
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue()

    def expect(self, result, code, *has, no=()):
        self.assertEqual(result[0], code, result[1])
        for text in has:
            self.assertIn(text, result[1])
        for text in no:
            self.assertNotIn(text, result[1])

    def each_broken_gh(self, check):
        for name, (change, why) in GH_BROKEN.items():
            with self.subTest(gh=name), mock.patch.object(FLOW, "TIMEOUT", 2 if name == "超时" else FLOW.TIMEOUT):
                self.gh(**{"sleep": False, "fail": {}, **change})
                if name == "没装":
                    (self.bin / "gh").unlink()
                check(why)

    def calls(self, name):
        log = self.bin / f"{name}.log"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


class Start(FlowTest):
    def plugin(self, *versions, name="mattpocock-skills@某市场"):
        self.write(self.home / ".claude/plugins/installed_plugins.json",
                   json.dumps({"version": 2, "plugins": {"别的@某市场": [{"version": "9"}], name: [{"version": v} for v in versions]}}))

    def test_all_good_reports_nothing(self):
        self.make()
        self.plugin("1.3.2")
        self.expect(self.flow("start"), 0, f"仓库：{self.repo}，主目录", "分支：main，没有没提交的改动", "GitHub：me/proj，私有",
                    "任务卡放：GitHub Issues\n", "2、3 档用的配置（0、1 档不用管）：齐了",
                    "Matt 插件：1.3.2，和 matt-flow 依据的版本一致", "记着进度的流程：没有", "没收尾的分支和 PR：没有",
                    "下一步：判档。别等做完，现在就跟他说一句「〈几〉档，因为〈…〉」，他好当场纠正，最后的答复开头也带上。0、1 档直接做；2、3 档从第一站开始", no=["没查", "都会公开", "原话", "  - "])

    def test_where_it_runs(self):
        self.make()
        self.write("新文件.md", "x")
        self.write("AGENTS.md", SKILLS_SECTION + "改了")
        self.expect(self.flow("start", at=self.repo / "docs"), 0, f"仓库：{self.repo}，主目录", "分支：main，有 2 处没提交的改动")
        path = self.tree("claude/12-登录")
        self.expect(self.flow("start", at=path), 0, f"仓库：{path}，worktree，主目录是 {self.repo}",
                    "分支：claude/12-登录，没有没提交的改动", "claude/12-登录（你在这里）")
        self.git("checkout", "-q", "--detach", cwd=path)
        self.expect(self.flow("start", at=path), 0, "分支：不在分支上（游离 HEAD）", no=["你在这里"])

    def test_public_repo_warns_before_publishing(self):
        self.make()
        for visibility in ("PUBLIC", "INTERNAL"):  # INTERNAL 是整个组织都能看
            self.gh(repos={"me/proj": visibility})
            self.expect(self.flow("start"), 0, "GitHub：me/proj，公开", "都会公开", "他同意才发\n" + KEEP_LOCAL)

    def test_every_remote_is_checked(self):
        """代码会发到的地方有一个公开，就按公开算：只看一个远端，会把公开的报成私有。"""
        self.make()
        up = "https://github.com/up/proj.git"
        for change, undo, names in [
            (("remote", "add", "github", up), ("remote", "remove", "github"), "github"),
            (("remote", "add", "upstream", up), ("remote", "remove", "upstream"), "upstream"),
            (("config", "remote.origin.pushurl", up), ("config", "--unset", "remote.origin.pushurl"), "origin"),
            (("config", "--add", "remote.origin.url", up), ("config", "--unset", "remote.origin.url", up), "origin"),
        ]:
            with self.subTest(change):
                self.git(*change)
                self.expect(self.flow("start"), 0, "GitHub：me/proj（远端 origin），私有；", f"up/proj（远端 {names}），公开\n", "都会公开", KEEP_LOCAL)
                self.git(*undo)
        self.expect(self.flow("start"), 0, "GitHub：me/proj，私有\n", no=["都会公开"])
        self.git("remote", "add", "upstream", up)  # 公开的排在前面，也不能让后面那个私有的盖过去
        self.gh(repos={"me/proj": "PUBLIC", "up/proj": "PRIVATE"})
        self.expect(self.flow("start"), 0, "GitHub：me/proj（远端 origin），公开；up/proj（远端 upstream），私有\n", "都会公开", KEEP_LOCAL)

    def test_where_the_code_goes(self):
        """认不出的不能当成没接，也不能把地址里的口令印出来。"""
        self.make()
        self.git("config", "url.https://github.com/.insteadOf", "gh:")
        self.git("config", "url.git@github.com:.pushInsteadOf", "gh:")
        self.git("config", "url.git@github.com:up/proj.insteadOf", "work:proj")
        for address, want in {
            "gh:me/proj": "me/proj，私有", "work:proj": "up/proj，公开", "git@github.com:me/proj.git": "me/proj，私有",
            "ssh://git@ssh.github.com:443/me/proj.git": "me/proj，私有", "https://甲:口令@GitHub.com/me/proj/": "me/proj，私有",
            "https://proxy.example/https://github.com/up/proj": "up/proj，公开",
            "git@work:me/proj.git": "", "https://甲:口令@git.example/me/proj.git": "", "https://notgithub.com/me/proj": "",
            "https://github.com.example/me/proj": "", "ssh://git@example:22/me/proj": "", "https://gitee.example/mirrors/github.com/me/proj": "",
            "/别处/proj.git": "没接", "../proj.git": "没接", "file:///别处/proj.git": "没接",
        }.items():
            with self.subTest(address):
                self.git("remote", "set-url", "origin", address)
                self.expect(self.flow("start"), 0, "GitHub：" + (want or "远端 origin 认不出是不是 GitHub，公开与否没查到，按公开算") + "\n",
                            *[] if "私有" in want or want == "没接" else ["都会公开"], no=["口令"])

    def test_a_rewrite_that_leaves_github_counts_as_public(self):
        """写的是 GitHub 上的私有仓库，git 改写后其实推到别处：不能照着写的报私有。"""
        self.make()
        for key in ("insteadOf", "pushInsteadOf"):
            with self.subTest(key):
                self.git("config", f"url.https://gitee.example/me/.{key}", "https://github.com/me/")
                self.git("remote", "set-url", "origin", "https://github.com/me/other.git")
                self.gh(repos={"me/other": "PRIVATE"})
                self.expect(self.flow("start"), 0, "GitHub：me/other（远端 origin），私有；远端 origin 认不出是不是 GitHub", "按公开算\n", "都会公开", KEEP_LOCAL)
                self.git("config", "--unset", f"url.https://gitee.example/me/.{key}")

    def test_unknown_visibility_counts_as_public(self):
        self.make()
        self.each_broken_gh(lambda why: self.expect(
            self.flow("start"), 0, f"GitHub：me/proj，公开与否没查到，按公开算（{why}）", "都会公开", KEEP_LOCAL, f"PR 没查全（{why}）"))

    def test_merged_list_alone_failing_is_told(self):
        self.make()
        self.gh(issues={"12": issue(12)}, fail={"pr list --state merged": (1, "HTTP 502")})
        self.expect(self.flow("start"), 0, "GitHub：me/proj，私有", "PR 没查全（HTTP 502）")
        self.expect(self.flow("claim", 12), 4, "没查到：PR（HTTP 502）")

    def test_remote_rewritten_by_insteadof_is_still_github(self):
        self.make()
        self.gh(issues={"12": issue(12)})
        self.assertNotIn("github.com", self.git("remote", "-v"))
        self.expect(self.flow("start"), 0, "GitHub：me/proj，私有\n任务卡放：GitHub Issues\n", no=[".scratch"])
        self.expect(self.flow("claim", 12), 0, "卡：#12「登录页」，开着", no=[".scratch"])

    def test_not_a_git_repo(self):
        self.repo.mkdir()
        self.expect(self.flow("start"), 0, f"仓库：{self.repo}，不是 git 仓库；1 档起要先问常浩要不要 git init", "GitHub：没接\n",
                    "任务卡放：本地 .scratch/；还没接 GitHub", "没收尾的分支和 PR：没有", no=["分支：", "没查到（", "原话"])
        self.assertEqual(self.calls("gh"), [])

    def test_git_trouble_stops_instead_of_saying_nothing_found(self):
        self.make()
        for command in ("config", "worktree", "for-each-ref", "status"):
            with self.subTest(command), mock.patch.dict(os.environ, FAIL_GIT=command):
                self.expect(self.flow("start"), 4, "没查到：fatal: 假装坏了\n下一步：先让 git 能跑", no=["没接", "没有没提交"])
        (self.bin / "git").unlink()
        for args in (["start"], ["claim", 12], ["cards", 12]):
            self.expect(self.flow(*args), 4, "没查到：git 没装或跑不起来")

    def test_unreadable_repo_is_not_called_no_repo(self):
        """git 各版本的报错文字不一样（CI 上的和本机的就不同），只认「fatal:」照抄了出来。"""
        self.make()
        path = self.tree("claude/12-甲")
        (self.repo / ".git/config").write_text("[remote\n", encoding="utf-8")
        self.expect(self.flow("start", at=self.repo / "docs"), 4, "没查到：fatal: ", "先让 git 能跑", no=["git init"])
        self.repo.rename(self.tmp / "搬走了")
        self.expect(self.flow("start", at=path), 4, "没查到：fatal: ", "先让 git 能跑", no=["git init"])

    def test_config_gaps(self):
        self.config()
        docs = "docs/agents/"
        cases = [  # (改哪份, 改成什么, 该报的)；改成 None 是删掉
            (docs + "issue-tracker.md", None, "没有 docs/agents/issue-tracker.md"),
            (docs + "domain.md", None, "没有 docs/agents/domain.md"),
            (docs + "domain.md", "放在 {{目录}}", "docs/agents/domain.md 里还有没填的 {{ 占位"),
            (docs + "triage-labels.md", None, "issue-tracker.md 引用的 docs/agents/triage-labels.md 不在"),
            (docs + "issue-tracker.md", TRACKER + "[历史](历史.md)", "issue-tracker.md 引用的 docs/agents/历史.md 不在"),
            (docs + "issue-tracker.md", TRACKER + "[历史](./历史.md)", "issue-tracker.md 引用的 docs/agents/历史.md 不在"),
            (docs + "issue-tracker.md", TRACKER + "`docs/agents/规矩.md`", "issue-tracker.md 引用的 docs/agents/规矩.md 不在"),
            ("AGENTS.md", "| 开需求 | 下面「Agent skills」一节，issue-tracker.md、domain.md |", "AGENTS.md（或 CLAUDE.md）没有「Agent skills」一节指向"),
            ("AGENTS.md", "## Agent skills\n\n见 `docs/agents/issue-tracker.md`", "AGENTS.md（或 CLAUDE.md）没有「Agent skills」一节指向"),
        ]
        for name, text, want in cases:
            with self.subTest(name, text=text):
                before = (self.repo / name).read_text(encoding="utf-8")
                (self.repo / name).unlink() if text is None else self.write(name, text)
                self.expect(self.flow("start"), 0, "：缺 1 样，第一站走 setup-matt-pocock-skills，只补缺的\n", f"  - {want}",
                            "2、3 档第一站走 setup-matt-pocock-skills")
                self.write(name, before)

    def test_without_agents_md(self):
        self.config()
        (self.repo / "AGENTS.md").rename(self.repo / "CLAUDE.md")
        self.expect(self.flow("start"), 0, "：齐了")
        (self.repo / "CLAUDE.md").unlink()
        self.expect(self.flow("start"), 0, "第一站走 project-starter（没有 AGENTS.md）", no=["setup-matt-pocock-skills"])

    def test_board(self):
        self.make()
        (self.repo / "docs/agents/triage-labels.md").unlink()  # 本地看板缺这份不算缺
        for tracker in (LOCAL_TRACKER, "从 GitHub 搬过来的。\n\n# 看板：本地文件\n\n标签见 [标签表](triage-labels.md)。\n"):
            self.write("docs/agents/issue-tracker.md", tracker)
            self.expect(self.flow("start"), 0, "任务卡放：本地 .scratch/\n", "：齐了")
        self.write("docs/agents/issue-tracker.md", "# GitHub\n\n照 `~/.agents/skills/setup/triage-labels.md` 写\n")  # 别处的同名文件
        self.expect(self.flow("start"), 0, "任务卡放：GitHub Issues\n", "：齐了")
        (self.repo / "docs/agents/issue-tracker.md").unlink()
        self.expect(self.flow("start"), 0, "任务卡放：GitHub Issues\n")
        self.git("remote", "remove", "origin")
        self.expect(self.flow("start"), 0, "GitHub：没接\n任务卡放：本地 .scratch/；还没接 GitHub")
        self.write("docs/agents/issue-tracker.md", TRACKER)
        self.expect(self.flow("start"), 0, "GitHub：没接\n任务卡放：GitHub Issues；还没接 GitHub")

    def test_plugin_version(self):
        self.repo.mkdir()
        self.expect(self.flow("start"), 0, "Matt 插件：没查到版本")
        self.plugin("1.4.0")
        self.expect(self.flow("start"), 0, "Matt 插件：1.4.0，matt-flow 是按 1.3.2 写的", "matt-flow 需要复核")
        self.plugin("1.3.2", "1.4.0")
        self.expect(self.flow("start"), 0, "Matt 插件：1.3.2、1.4.0，matt-flow 是按 1.3.2 写的")
        self.plugin("1.3.2", name="mattpocock-skills-别人改的@某市场")
        self.expect(self.flow("start"), 0, "Matt 插件：没装")
        for broken in ("不是 JSON", "[]", '{"plugins": {"mattpocock-skills@x": [{}]}}', '{"plugins": []}'):
            with self.subTest(broken):
                self.write(self.home / ".claude/plugins/installed_plugins.json", broken)
                self.expect(self.flow("start"), 0, "Matt 插件：没查到版本")

    def test_flows_in_progress_come_from_main_folder(self):
        self.make()
        path = self.tree("别处")
        self.write("CURRENT.md", "档位说明：2 档是标准。\n- 2 档 · 第 3 站 拆任务卡 已完成 · 下一站 实现 · 需求 #7\n")
        self.write(".scratch/登录/flow.md", "3 档 · 第 1 站 画地图 已完成\n")
        self.write(path / "CURRENT.md", "1 档 · 第 9 站 旧样子\n")
        self.expect(self.flow("start", at=path), 0, "记着进度的流程：2 条\n",
                    "  - CURRENT.md：- 2 档 · 第 3 站 拆任务卡 已完成 · 下一站 实现 · 需求 #7\n",
                    "  - .scratch/登录/flow.md：3 档 · 第 1 站 画地图 已完成\n",
                    "下一步：他要接着做的，先在上面对上号",
                    no=["旧样子", "档位说明"])

    def test_unfinished_branches(self):
        self.make()
        fresh = self.tree("claude/12-登录")
        self.tree("随手看看")
        self.git("branch", "claude/13-合完了")
        self.branch("codex/没卡号", day=9)
        self.branch("change-review/2026")
        squashed = self.branch("claude/14-压缩合并")
        self.branch("claude/15-合并后又改")
        self.gh(open=[pull(50, "claude/16-只在远端", isDraft=True), pull(51, "codex/没卡号")],
                merged=[*(pull(n, "后来合并的") for n in range(100, 600)),  # 早合并的排在几百个后面，也要认得出
                        pull(40, "claude/14-压缩合并", headRefOid=squashed), pull(41, "claude/15-合并后又改", headRefOid=squashed)])
        code, out = self.flow("start")
        self.expect((code, out), 0, "没收尾的分支和 PR：4 条\n", f"  - claude/12-登录 · worktree {fresh} · ",
                    "  - codex/没卡号 · PR #51 · 2026-12-09 ", "  - claude/16-只在远端 · PR #50（草稿） · 2026-12-20 ",
                    "  - claude/15-合并后又改 · 2026-12-01 ", no=["随手看看", "13-合完了", "14-压缩合并", "change-review"])
        self.assertLess(out.index("16-只在远端"), out.index("codex/没卡号"))

    def test_only_latest_ten_listed(self):
        self.make()
        for day in range(1, 12):
            self.branch(f"claude/{day}00-活", day)
        self.expect(self.flow("start"), 0, "没收尾的分支和 PR：11 条，只列最近 10 条", "claude/1100-活", "claude/200-活",
                    no=["claude/100-活"])

    def test_remote_not_named_origin(self):
        self.make()
        self.git("remote", "rename", "origin", "github")
        self.branch("claude/14-没合")
        self.gh(issues={"12": issue(12)})
        self.expect(self.flow("start"), 0, "没收尾的分支和 PR：1 条\n  - claude/14-没合", no=["的分支没查到"])
        self.expect(self.flow("claim", 12), 0, "从 github/main 开 worktree 分支", no=["没查到"])

    def test_no_main_branch(self):
        self.make(github=False)
        self.git("branch", "-m", "trunk")
        self.expect(self.flow("start"), 0, "没并进 main 的分支没查到（fatal: ")


class Claim(FlowTest):
    def setUp(self):
        super().setUp()
        self.gh(issues={"12": issue(12)})

    def test_nobody(self):
        self.make()
        self.expect(self.flow("claim", 12), 0, "卡：#12「登录页」，开着，没有指派人",
                    "下一步：没人在做，从 origin/main 开 worktree 分支 claude/12-<短名>", no=["有人在做：", "没查到", "你自己"])

    def test_number_matches_exactly(self):
        self.make()
        for name in ("claude/112-a", "codex/120-b", "claude/1200", "claude/12a-c", "claude/修-12-d", "12-e", "甲/乙/12-f"):
            self.branch(name)
        self.git("branch", "claude/512-f", "main", cwd=self.remote)
        self.gh(open=[pull(60, "a", title="改（#112）"), pull(61, "b", title="改（#120）", body="Closes #120"),
                      pull(62, "c", title="跟进 other#12", body="Closes me/other#12")])
        self.expect(self.flow("claim", 12), 0, no=["有人在做：", "不算在做"])

    def test_each_sign_alone_counts(self):
        self.make()
        self.branch("claude/21-甲", day=3)
        self.branch("claude/22")
        self.git("branch", "codex/23-乙", "main", cwd=self.remote)
        self.gh(open=[pull(60, "claude/24-丙", isDraft=True), pull(61, "x", title="登录（#25）"),
                      pull(62, "y", body="说明\nCloses #11, #26"), pull(63, "z", body="Part of #27")],
                issues={**{str(n): issue(n) for n in range(21, 28)}, "28": issue(28, assignees=[{"login": "甲"}, {"login": "乙"}])})
        for number, want in {21: "Claude 的分支 claude/21-甲 · 最后提交 2026-12-03 ", 22: "Claude 的分支 claude/22 · 最后提交 ",
                             23: "Codex 的分支 codex/23-乙 · 只在远端",
                             24: "Claude 的分支 claude/24-丙 · PR #60「改一处」草稿，me 开的 · 只在远端",
                             25: "PR #61「登录（#25）」me 开的，写明做这张卡，分支 x", 26: "PR #62", 27: "PR #63",
                             28: "issue 指派给了 甲、乙"}.items():
            with self.subTest(want):
                result = self.flow("claim", number)
                self.expect(result, 3, f"有人在做：{want}", "下一步：停下", "三选一", no=["没查到", "你自己", "不算在做"])
                self.assertEqual(result[1].count("有人在做："), 1, result[1])

    def test_says_which_worktree(self):
        self.make()
        path = self.tree("claude/12-甲")
        self.expect(self.flow("claim", 12), 3, f"有人在做：Claude 的分支 claude/12-甲 · worktree {path} · ")
        shutil.rmtree(path)  # 目录没了的 worktree 不再报位置，分支还算
        self.expect(self.flow("claim", 12), 3, "有人在做：Claude 的分支 claude/12-甲 · 最后提交", no=["worktree /"])

    def test_yourself_is_not_somebody_else(self):
        self.make()
        path = self.tree("claude/12-甲")
        self.gh(issues={"12": issue(12, assignees=[{"login": "me"}])}, open=[pull(60, "claude/12-甲", title="登录（#12）")])
        self.expect(self.flow("claim", 12, at=path), 0, "你自己：Claude 的分支 claude/12-甲", "PR #60",
                    "你自己：issue 指派给了 me", "下一步：只有你自己在做，接着做", no=["有人在做："])
        self.branch("codex/12-乙")
        self.expect(self.flow("claim", 12, at=path), 3, "你自己：Claude 的分支 claude/12-甲", "有人在做：Codex 的分支 codex/12-乙")

    def test_your_pull_request_from_an_unnumbered_branch(self):
        self.make()
        path = self.tree("随手")
        self.gh(open=[pull(60, "随手", title="登录（#12）")])
        self.expect(self.flow("claim", 12, at=path), 0, "你自己：PR #60", no=["有人在做："])

    def test_mention_and_merged_leftovers_do_not_count(self):
        self.make()
        oid = self.branch("claude/12-旧的")
        self.gh(open=[pull(60, "x", body="和 #12 有点像")], merged=[pull(50, "claude/12-旧的", headRefOid=oid)])
        self.expect(self.flow("claim", 12), 0, "不算在做：已经合并、没删的旧分支 claude/12-旧的",
                    "不算在做：PR #60「改一处」me 开的，正文提到 #12", "下一步：没人在做", no=["有人在做："])
        self.git("push", "-q", "origin", f"{self.branch('临时', day=5)}:refs/heads/claude/12-旧的")
        self.expect(self.flow("claim", 12), 3, "有人在做：Claude 的分支 claude/12-旧的")

    def test_branches_not_named_our_way_are_told(self):
        self.make()
        self.branch("agent/12-登录")
        self.expect(self.flow("claim", 12), 0, "不算在做：分支 agent/12-登录 也带这个卡号，名字不是照约定起的，打开看一眼", "没人在做")

    def test_merged_once_but_open_again(self):
        """同一个提交在别处合并过，又开了 PR 往这边合：还在做。"""
        self.make()
        oid = self.branch("claude/12-甲")
        self.gh(open=[pull(61, "claude/12-甲", headRefOid=oid)], merged=[pull(50, "claude/12-甲", headRefOid=oid)])
        self.expect(self.flow("claim", 12), 3, "有人在做：Claude 的分支 claude/12-甲 · PR #61", no=["已经合并、没删"])

    def test_every_remote_is_asked(self):
        self.make()
        other = self.tmp / "另一个.git"
        self.git("clone", "-q", "--bare", self.repo, other)
        self.git("branch", "codex/12-乙", "main", cwd=other)
        self.git("config", f"url.{other}.insteadOf", "https://github.com/up/proj.git")
        self.git("remote", "add", "upstream", "https://github.com/up/proj.git")
        self.expect(self.flow("claim", 12), 3, "有人在做：Codex 的分支 codex/12-乙 · 只在远端")
        shutil.rmtree(other)
        self.expect(self.flow("claim", 12), 4, "没查到：远端分支（没连上 upstream）")

    def test_unrecognised_remote_is_not_nobody(self):
        """卡在 GitHub 上，远端却认不出或没接：PR 和远端分支都没查过，不能说没人在做。"""
        self.make()
        self.git("remote", "set-url", "origin", "git@work:me/proj.git")  # PATH 里没有 ssh，连不上
        why = "none of the git remotes configured for this repository point to a known GitHub host."
        self.gh(fail={"pr list": (1, why)})
        self.expect(self.flow("claim", 12), 4, "没查到：远端分支（没连上 origin）", f"没查到：PR（{why}）", no=["没人在做，"])
        self.git("remote", "remove", "origin")
        self.expect(self.flow("claim", 12), 4, "没查到：远端分支和 PR（卡在 GitHub 上，这个目录却没有远端）", no=["没人在做，"])

    def test_documents_left_uncommitted(self):
        self.make()
        self.expect(self.flow("claim", 12), 0, no=["先办"])
        path = self.tree("随手")
        self.write("GLOSSARY.md", "# 行话\n")
        self.write("docs/adr/0001-存哪.md", "# 存哪\n")
        self.expect(self.flow("claim", 12, at=path), 0, "先办：主目录的 GLOSSARY.md、docs/adr 有没提交的改动",
                    "这次前几站改的，随这张卡的分支一起提交，不直接进 main；不是这次改的别动\n下一步：没人在做")

    def test_closed_card(self):
        self.make()
        self.gh(issues={"12": issue(12, state="CLOSED")})
        self.expect(self.flow("claim", 12), 3, "卡：#12「登录页」，已经关了", "别重做")

    def test_unreachable_things_are_named(self):
        self.make()
        with mock.patch.dict(os.environ, FAIL_GIT="ls-remote"):
            self.expect(self.flow("claim", 12), 4, "没查到：远端分支（没连上 origin）", no=["PR（", "issue #12（"])
            self.branch("claude/12-甲")
            self.expect(self.flow("claim", 12), 3, "有人在做：Claude 的分支 claude/12-甲", "没查到：远端分支")
        self.gh(issues={"13": issue(13)})
        self.each_broken_gh(lambda why: self.expect(
            self.flow("claim", 13), 4, f"没查到：PR（{why}）", f"没查到：issue #13（{why}）", "「没查到」不等于没人在做"))

    def test_wrong_number(self):
        self.make()
        self.gh(issues={"12": issue(12, url="https://github.com/me/proj/pull/12")})
        self.expect(self.flow("claim", 12), 4, "没查到：#12 是 PR，不是卡，核对卡号")
        self.expect(self.flow("claim", 99), 4, "没查到：issue #99（GraphQL: Could not resolve to an issue", "卡号不对的先核对")
        for bad in ("登录", "0", "12-登录"):
            self.expect(self.flow("claim", bad), 2, "卡号写数字")

    def test_not_a_git_repo(self):
        self.write(".scratch/登录/issues/03-页面.md", LOCAL_CARD)
        self.expect(self.flow("claim", 3), 4, "没查到：分支和 worktree（不是 git 仓库）")

    def test_local_card_uses_pull_requests_but_not_their_issue_numbers(self):
        self.make()
        self.write(".scratch/登录/issues/03-页面.md", LOCAL_CARD)
        oid = self.branch("claude/登录-03-旧的")
        self.gh(open=[pull(60, "x", title="别的事（#3）")], merged=[pull(50, "claude/登录-03-旧的", headRefOid=oid)])
        self.expect(self.flow("claim", "登录-3"), 0, "不算在做：已经合并、没删的旧分支 claude/登录-03-旧的",
                    "从 origin/main 开 worktree 分支 claude/登录-03-<短名>", no=["PR #60"])
        self.gh(open=[pull(61, "codex/登录-03-页面")])
        self.expect(self.flow("claim", "登录-3"), 3, "有人在做：Codex 的分支 codex/登录-03-页面 · PR #61")


class ClaimLocalBoard(FlowTest):
    def setUp(self):
        super().setUp()
        self.make(github=False)
        self.card = self.write(".scratch/登录/issues/03-页面.md", LOCAL_CARD)

    def status(self, text):
        self.write(self.card, LOCAL_CARD.replace("**Status:** ready-for-agent", text))

    def test_nobody(self):
        self.write(".scratch/登录/issues/13-别的.md", LOCAL_CARD.replace("ready-for-agent", "claimed"))
        for number in ("3", "03", "#3", "登录-03"):
            self.expect(self.flow("claim", number), 0, f"卡：{self.card}，Status 是 ready-for-agent",
                        "先办：主目录的 .scratch/登录 有没提交的改动，新开的 worktree 里看不到。这次前几站改的，先提交进本地 main；不是这次改的别动\n",
                        "没人在做，从 本地 main 开 worktree 分支 claude/登录-03-<短名>", "把验收项打勾、Status 改成 done\n",
                        no=["有人在做：", "没查到"])
        self.assertEqual(self.calls("gh"), [])

    def test_status_line(self):
        for text, code, want in [
            ("**Status:** claimed", 3, "有人在做：卡上 Status 写着 claimed"),
            ("状态：进行中（甲）", 3, "有人在做：卡上 Status 写着 进行中"),
            ("**Status:** needs-info", 0, "没人在做"),
            ("Status: `ready-for-agent`", 0, "没人在做"),
            ("**Status:** done", 3, "别重做"), ("Status: completed-local", 3, "别重做"), ("Status: resolved", 3, "别重做"),
            ("状态：已完成", 3, "别重做"), ("Status: wontfix", 3, "别重做"),
            ("", 4, f"没查到：{self.card} 里的 Status"),
        ]:
            with self.subTest(text):
                self.status(text)
                self.expect(self.flow("claim", 3), code, want)

    def test_project_label_names(self):
        self.write("docs/agents/triage-labels.md", LABELS)
        for text, code, want in [("Status: 可以开工", 0, "没人在做"), ("Status: ready-for-agent", 3, "有人在做"),
                                 ("Status: wontfix", 3, "别重做")]:
            with self.subTest(text):
                self.status(text)
                self.expect(self.flow("claim", 3), code, want)

    def test_branches_of_this_feature_only(self):
        self.branch("claude/导出-03-文件")
        self.branch("claude/登录-13-别的")
        self.expect(self.flow("claim", 3), 0, no=["有人在做："])
        path = self.tree("codex/登录-03-页面")
        self.expect(self.flow("claim", 3), 3, f"有人在做：Codex 的分支 codex/登录-03-页面 · worktree {path}")
        self.expect(self.flow("claim", 3, at=path), 0, "你自己：Codex 的分支 codex/登录-03-页面")

    def test_same_number_in_two_features(self):
        self.write(".scratch/导出/issues/3-文件.md", LOCAL_CARD.replace("ready-for-agent", "claimed"))
        self.expect(self.flow("claim", 3), 4, "没查：导出、登录 都有 3 号卡", "claim 导出-3")
        self.expect(self.flow("claim", "登录-3"), 0, "没人在做")
        self.expect(self.flow("claim", "导出-3"), 3, "写着 claimed")

    def test_no_such_card(self):
        self.write(".scratch/登录/issues/18-别的.md", LOCAL_CARD)
        self.expect(self.flow("claim", 8), 4, "没查到：.scratch/*/issues/ 里没有 8 号卡，核对卡号")
        self.expect(self.flow("claim", "导出-3"), 4, "没查到：.scratch/导出/issues/ 里没有 3 号卡，核对卡号")

    def test_main_folder_wins_over_old_copy(self):
        self.save()
        path = self.tree("别处")
        self.status("**Status:** claimed")
        self.expect(self.flow("claim", 3, at=path), 3, f"卡：{self.card}，Status 是 claimed")
        self.write(path / ".scratch/新功能/issues/05.md", LOCAL_CARD)
        self.expect(self.flow("claim", 5, at=path), 0, "claude/新功能-05-<短名>")



class Cards(FlowTest):
    def setUp(self):
        super().setUp()
        self.repo.mkdir()
        self.draft = self.write(self.tmp / "草稿 目录/01-登录.md", CARD)

    def draft_says(self, text, code, *has, labels=("ready-for-agent",), no=()):
        self.write(self.draft, text)
        self.expect(self.flow("cards", "--draft", self.draft, *(["--labels", *labels] if labels else [])), code, *has, no=no)

    def test_good_cards(self):
        self.draft_says(CARD, 0, f"{self.draft}：没问题", "下一步：查了 1 张，可以发")
        self.draft_says(CARD, 0, labels=["enhancement, Ready-For-Agent"])
        self.draft_says(LOCAL_CARD, 0, labels=())  # 本地看板的草稿，标签就是 Status 那行
        self.gh(issues={"12": issue(12), "13": issue(13)})
        self.expect(self.flow("cards", 12, "#13"), 0, "#12「登录页」：没问题", "#13「登录页」：没问题", "查了 2 张，都没问题",
                    "claim <卡号>")
        self.assertFalse(any('"api"' in call for call in self.calls("gh")))  # 正文写了就不多查一次
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.write("12/说明.md", "当前目录里正好有个文件夹叫 12\n").parents[1])
        self.expect(self.flow("cards", 12), 0, "#12「登录页」：没问题")

    def test_exactly_one_triage_label(self):
        self.draft_says(CARD, 1, "没有分流标签，现在是 bug → 加一个", labels=["bug"])
        self.draft_says(CARD, 1, "没有分流标签 → 加一个", "照上面改完再查一遍", labels=())
        self.draft_says(CARD, 1, "分流标签有 2 个（needs-info、ready-for-agent）→ 只留一个", labels=["ready-for-agent", "needs-info"])
        self.draft_says(LOCAL_CARD.replace("ready-for-agent", "done"), 1, "没有分流标签，现在是 done", labels=())

    def test_project_label_names(self):
        self.make(github=False)
        self.write("docs/agents/triage-labels.md", LABELS)
        self.draft_says(CARD, 1, "现在是 ready-for-agent → 加一个", "默认 可以开工，可选 needs-triage、缺信息、可以开工、ready-for-human、wontfix")
        self.expect(self.flow("cards", "--draft", self.draft, "--labels", "可以开工", at=self.repo / "docs"), 0)

    def test_decision_cards_use_their_type_label(self):
        self.draft_says(CARD, 0, labels=["wayfinder:grilling"])
        self.draft_says(CARD, 1, "类型标签有 2 个", labels=["wayfinder:grilling", "wayfinder:task"])

    def test_acceptance_criteria(self):
        part = "## 验收标准\n\n- [ ] 输错密码有提示\n"
        self.assertIn(part, CARD)
        want = "1 处要改\n  - 没写验收标准，或者是空的 → 加一节"
        for text in ["", "## 做法\n\n- [ ] 先写测试\n", "```\n## 验收标准\n- [ ] 示例\n```\n",
                     "<!-- ## 验收标准\n- [ ] 示例 -->\n", "## 验收标准\n", "## 验收标准\n\n- [ ] \n1. \n\n---\n",
                     "## 验收标准\n\n（待补）\n", "## 验收标准\n\n### 桌面\n", "## 验收标准\n\n<!-- 逐条写 -->\n",
                     "**验收标准：**\n"]:
            with self.subTest(text):
                self.draft_says(CARD.replace(part, text), 1, want)
        for text in ["## Acceptance criteria\n\n- [x] ok\n", "## 验收\n\n### 桌面\n\n1. 不换行\n", "## 怎样算做到\n\n```sh\nnpm test\n```\n",
                     "## 验收标准\n\n## 验收命令\n\nnpm test\n", "**验收标准：** 输错密码有提示\n", "**验收：**\n- 输错密码有提示\n"]:
            with self.subTest(text):
                self.draft_says(CARD.replace(part, text), 0)
        self.draft_says("# 验收页改版\n\n说明\n\n" + CARD.replace(part, ""), 1, want)  # 卡名里有「验收」不算
        check = "- [ ] 输错密码有提示\n"  # 本地看板的卡没有这个标题，勾选项直接写在开头，代码块里的不算
        self.draft_says(LOCAL_CARD.replace(check, f"```\n{check}```\n"), 1, want, labels=())

    def test_blocked_by(self):
        part = "## 被谁挡着\n\n无，可以直接开始\n"
        self.assertIn(part, CARD)
        for text, ok in [("", False), ("## 被谁挡着\n", False), ("**Blocked by:**\n\n别的话\n", False), ("新增依赖 d3\n", False),
                         ("## Blocked by\n\n- #45\n", True), ("Blocked by: #3\n", True), ("依赖：#141 合并后再做\n", True),
                         ("**Blocked by:**\n- 01\n", True)]:
            with self.subTest(text):
                self.draft_says(CARD.replace(part, text), 0 if ok else 1, *([] if ok else ["没写被谁挡着 → 加一节"]))
        self.gh(issues={"12": issue(12, body=CARD.replace(part, ""))}, native={"12": 2})
        self.expect(self.flow("cards", 12), 0, "没问题")
        self.gh(native={})
        self.expect(self.flow("cards", 12), 1, "没写被谁挡着 → 加一节")
        self.gh(fail={"api": (1, "HTTP 502")})
        self.expect(self.flow("cards", 12), 1, "没写被谁挡着，GitHub 原生阻塞关系也没查到（HTTP 502）")

    def test_quotes(self):
        for text, code in [("", 1), ("常浩原话：「不要弹窗」\n", 1), ("## 常浩原话\n", 1), ("## 常浩原话\n\n- 无\n", 1),
                           ("## 常浩原话\n\n原话在本机\n", 0), ("## 常浩原话（2026-12-26）\n\n> 不要弹窗\n", 0)]:
            with self.subTest(text):
                self.draft_says(CARD.replace(QUOTES, text), code, *["1 处要改\n  - 没有「## 常浩原话」一节，或者是空的 →"] * code)

    def test_unreadable_cards(self):
        for ref in ("没有这个.md", self.tmp / "bin"):
            self.expect(self.flow("cards", ref), 2, f"{ref}：读不到（没有这个文件，或读不了）", "有 1 份读不到，读到之前不算查过")
        self.gh(issues={"12": issue(12, url="https://github.com/me/proj/pull/12"), "13": issue(13, labels=[])})
        self.expect(self.flow("cards", 12, 13, 99), 2, "#12：读不到（这是 PR，不是卡）", "#13「登录页」：1 处要改",
                    "#99：读不到（GraphQL: Could not resolve", "查了 3 张，有 2 份读不到")
        self.each_broken_gh(lambda why: self.expect(self.flow("cards", 13), 2, f"#13：读不到（{why}）"))

    def test_read_back_same_text(self):
        self.gh(issues={"12": issue(12, body="\r\n" + CARD.replace("\n", "  \r\n") + "\r\n\r\n")})
        self.expect(self.flow("cards", 12, "--against", self.draft), 0, "没问题", no=["对不上", "对上"])
        self.write(self.draft, "# 登录页\n\n" + CARD)  # 草稿带着标题行，正文里没有
        self.expect(self.flow("cards", 12, "--against", self.draft.parent), 0, "没问题")
        self.gh(issues={"12": issue(12, body="# 登录页\n\n" + CARD)})
        self.expect(self.flow("cards", 12, "--against", self.draft.parent), 0, "没问题")

    def test_read_back_tells_which_lines_differ(self):
        self.write(self.draft, "\n# 登录页\n\n" + CARD)
        self.gh(issues={"12": issue(12, body=CARD.replace("能用邮箱登录。", "能用邮箱登录？") + "多了\n两行\n")})
        self.expect(self.flow("cards", 12, "--against", self.draft), 1, "2 处要改",
                    f"和 {self.draft} 对不上：草稿第 6 行「能用邮箱登录。」，卡上第 3 行「能用邮箱登录？」",
                    f"和 {self.draft} 对不上：草稿没有，卡上第 16–17 行「多了」", "改回确认时的样子直接改")
        self.gh(issues={"12": issue(12, body=CARD.replace("能用邮箱登录。\n", ""))})
        self.expect(self.flow("cards", 12, "--against", self.draft), 1, "草稿第 6 行「能用邮箱登录。」，卡上没有")
        long = "很长的一句话" * 20
        self.write(self.draft, CARD + long + "甲\n")
        self.gh(issues={"12": issue(12, body=CARD + long + "乙\n")})
        self.expect(self.flow("cards", 12, "--against", self.draft), 1, "话很长的一句话甲」", "话很长的一句话乙」")

    def test_empty_body_is_all_missing(self):
        self.gh(issues={"12": issue(12, body="")})
        self.expect(self.flow("cards", 12, "--against", self.draft), 1, "草稿第 1–15 行「## What to build」，卡上没有")
        self.write(self.draft, "")
        self.gh(issues={"12": issue(12)})
        self.expect(self.flow("cards", 12, "--against", self.draft), 1, "草稿没有，卡上第 1–15 行")

    def test_pairs_by_content_and_spots_the_lost_draft(self):
        other = CARD.replace("能用邮箱登录。", "能把表格导出成文件，给财务用。")
        second = self.write(self.draft.parent / "02-导出.md", other)
        self.gh(issues={"12": issue(12, body=other), "13": issue(13)})
        self.expect(self.flow("cards", 12, 13, "--against", self.draft.parent), 0, no=["对不上", "没有卡和它对上"])
        self.expect(self.flow("cards", 13, "--against", self.draft.parent), 1, f"{second}：没有卡和它对上")
        self.gh(issues={"12": issue(12), "13": issue(13)})  # 同一份发了两遍，另一份没发
        self.expect(self.flow("cards", 12, 13, "--against", self.draft.parent), 1, f"{second}：没有卡和它对上")

    def test_unreadable_draft_is_not_skipped(self):
        self.gh(issues={"12": issue(12)})
        self.expect(self.flow("cards", 12, "--against", self.tmp / "bin"), 2, f"{self.tmp / 'bin'}：读不到草稿")

    def test_local_card_against_draft(self):
        path = self.write(".scratch/登录/issues/03-页面.md", LOCAL_CARD.replace("邮箱", "手机"))
        self.write(self.draft, LOCAL_CARD)
        self.expect(self.flow("cards", path, "--against", self.draft), 1, f"{path}：1 处要改", "草稿第 3 行", "卡上第 3 行")

    def test_cards_or_drafts_not_both(self):
        for args in ([], [12, "--draft", self.draft]):
            self.expect(self.flow("cards", *args), 2, "--draft")


class Find(FlowTest):
    def setUp(self):
        super().setUp()
        self.repo.mkdir()

    def skill(self, path):
        return self.write(self.home / path / "SKILL.md", "# x\n")

    def test_order(self):
        market = ".claude/plugins/marketplaces"
        self.skill(f"{market}/甲/别的插件/skills/engineering/tdd")
        self.expect(self.flow("find", "tdd"), 1, "没找到 tdd 的原文，停在这一站，不凭记忆做")
        draft = self.skill(f"{market}/甲/mattpocock-skills/skills/in-progress/tdd")
        self.expect(self.flow("find", "tdd"), 0, f"原文：{draft}（插件里的未发布草稿）\n", "下一步：读原文照做", no=["还有一份"])
        plugin = self.skill(f"{market}/甲/mattpocock-skills/skills/misc/tdd")
        self.expect(self.flow("find", "tdd"), 0, f"原文：{plugin}\n", f"还有一份，不用：{draft}\n")
        own = self.skill(".claude/skills/tdd")
        self.expect(self.flow("find", "tdd"), 0, f"原文：{own}\n", f"还有一份，不用：{plugin}\n", f"还有一份，不用：{draft}\n")

    def test_codex_has_its_own_place(self):
        self.skill(".claude/skills/tdd")
        self.expect(self.flow("find", "tdd", "--codex"), 1, "没找到 tdd 的原文", no=[".claude"])
        path = self.skill(".agents/skills/tdd")
        self.expect(self.flow("find", "tdd", "--codex"), 0, f"原文：{path}\n")

        self.skill(".claude/skills/tdd")  # 脚本从 ~/.agents/skills/ 里跑的，就是 Codex 在用
        with mock.patch.object(FLOW, "__file__", str(self.home / ".agents/skills/matt-flow/scripts/flow.py")):
            self.expect(self.flow("find", "tdd"), 0, f"原文：{path}\n", no=[".claude"])

    def test_what_only_this_station_needs(self):
        for name, want in {"teach": "~/Sandbox/", "improve-codebase-architecture": "先问他一句"}.items():
            self.skill(f".claude/skills/{name}")
            self.expect(self.flow("find", name), 0, "下一步：读原文照做", want)

    def test_name_is_checked(self):
        for bad in ("../tdd", "TDD", "mattpocock-skills:tdd", "*"):
            self.expect(self.flow("find", bad), 2, "技能名只能有小写字母、数字、连字符")


class Whole(FlowTest):
    def snapshot(self):
        files = {(str(p), hashlib.sha256(p.read_bytes()).hexdigest())
                 for top in (self.repo, self.remote, self.home) for p in top.rglob("*") if p.is_file()}
        return files | {("git status", self.git("--no-optional-locks", "status", "--porcelain"))}

    def test_nothing_is_written(self):
        self.make()
        card = self.write(".scratch/登录/issues/03-页面.md", LOCAL_CARD)
        self.write(self.home / ".claude/skills/tdd/SKILL.md", "# x\n")
        self.tree("claude/12-甲")
        self.gh(issues={"12": issue(12, body="什么都没写")})
        os.utime(self.repo / "AGENTS.md", (1, 1))  # 平常的 git status 这时会改写 .git/index
        before = self.snapshot()
        for args, code in [(["start"], 0), (["claim", 12], 3), (["claim", "登录-3"], 0), (["cards", 12, card, "--against", card], 1),
                           (["cards", "--draft", card], 0), (["find", "tdd"], 0)]:
            self.expect(self.flow(*args), code)
        self.assertEqual(self.snapshot() ^ before, set())

        asked = [json.loads(line) for line in self.calls("gh")]
        self.assertEqual({" ".join(call[:2]) if call[0] != "api" else "api" for call in asked},
                         {"repo view", "pr list", "issue view", "api"})
        for call in asked:  # gh api 带这些参数就不再是 GET
            self.assertFalse({"-X", "--method", "-f", "-F", "--field", "--raw-field", "--input"} & set(call), call)
        self.assertEqual({line.replace("--no-optional-locks ", "").split()[0] for line in self.calls("git")},
                         {"rev-parse", "config", "remote", "worktree", "for-each-ref", "status", "ls-remote"})
        self.assertEqual({line for line in self.calls("git") if line.startswith(("worktree", "config", "remote"))},
                         {"worktree list --porcelain", r"config --get-regexp ^remote\..*\.(push)?url$",
                          "remote get-url --all origin", "remote get-url --push --all origin"})

    def test_command_line(self):
        """真的起一个进程：退出码传得出来，终端不是 UTF-8 也不崩。"""
        def run(*args):
            return subprocess.run([sys.executable, "-B", SCRIPT, *args], cwd=self.home, capture_output=True,
                                  env={**os.environ, "PYTHONIOENCODING": "ascii"})
        done = run("find", "tdd")
        self.assertEqual((done.returncode, done.stdout.decode("utf-8")), (1, "没找到 tdd 的原文，停在这一站，不凭记忆做\n"))
        self.assertEqual(run("start").returncode, 0)
        self.expect(self.flow("start", at=self.tmp / "没有"), 2, "没有这个目录")


if __name__ == "__main__":
    unittest.main()
