#!/usr/bin/env python3
"""生成一周的合成会话样例（2026-11-02 周一 至 2026-11-08 周日），测试和 evals 共用。不含任何真实会话。

用法：python3 make_fixture.py <目录> [--ledger]
生成：<目录>/claude（Claude Code 记录）、<目录>/codex（Codex 记录）、<目录>/skills（四个已装 skill）。
加 --ledger 另外生成总账题要的东西，见 build_ledger_case 的说明。

里面埋了这些情况：
- 「项目推进」同一套做法出现在 3 个会话里（收集飞书需求 → 拉最新进度 → 按三个维度写推进说明），第 3 次被纠正；
- 表格美化出现 2 次，都没调用已装的 excel-aura（它的说明里只写了「按 aura 配色」，没有「美化」这类说法）；
- ui-styles 调用后紧跟一句纠正；另一次用斜杠命令调用；
- 一次性的小事 1 件；窗口前就开始的会话 1 个；没有真人发话的派单会话 1 个；Codex 会话 1 个。
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

try:
    import compression.zstd as zstd
except ImportError:
    zstd = None

WORK = "/Users/tester/work"
# 假密钥运行时拼出来，仓库里不出现像真密钥的字符串
FAKE_KEY = "sk-" + "proj-" + "Ab3Cd4" * 6
PUSH = "推进一下销售侧边栏项目：先去飞书群收集这周的需求反馈，再拉多维表格里的最新进度，然后按功能、风险、下周计划三个维度写一份推进说明发我"
SKILLS = {
    # 说明里故意只有「按 aura 配色」这类说法，没有「美化」：两次美化表格没触发它，该提的是改说明
    "excel-aura": "Excel-Aura 表格配色标准。用户说「按 aura 配色」「用 Excel-Aura」时使用。",
    "ui-styles": "UI 风格库：做给人看的网页时先选风格，默认细线。",
    "matt-flow": "开发流程：issue、分支、PR 怎么走。",
    "idle-skill": "一个很久没人用的 skill。",
}


class Claude(object):
    def __init__(self, sid, cwd, entrypoint=None):
        self.sid, self.cwd, self.entrypoint, self.rows, self.n = sid, cwd, entrypoint, [], 0

    def _row(self, kind, ts, content, human=False):
        self.n += 1
        row = {"type": kind, "sessionId": self.sid, "cwd": self.cwd, "timestamp": ts, "uuid": "%s-%d" % (self.sid, self.n),
               "message": {"role": kind, "content": content}}
        if human:
            row["origin"] = {"kind": "human"}
        if self.entrypoint:
            row["entrypoint"] = self.entrypoint
        self.rows.append(row)

    def say(self, ts, text):
        self._row("user", ts, text, human=True)
        return self

    def tool(self, ts, name, args, ok=True):
        call = "t%d" % (self.n + 1)
        self._row("assistant", ts, [{"type": "text", "text": "好的，我来做。"}, {"type": "tool_use", "id": call, "name": name, "input": args}])
        self._row("user", ts, [{"type": "tool_result", "tool_use_id": call, "content": "ok" if ok else "error: failed", "is_error": not ok}])
        return self

    def write(self, root):
        folder = Path(root) / "claude" / self.cwd.replace("/", "-")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / (self.sid + ".jsonl")).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self.rows), encoding="utf-8")


def push_session(sid, cwd, day, corrected=False):
    s = Claude(sid, cwd).say("%sT02:00:00.000Z" % day, PUSH)
    s.tool("%sT02:01:00.000Z" % day, "Bash", {"command": "lark-cli im +messages-search --chat sidebar-feedback"})
    s.tool("%sT02:03:00.000Z" % day, "Bash", {"command": "lark-cli base +record-list --table progress"})
    s.tool("%sT02:06:00.000Z" % day, "Write", {"file_path": WORK + "/sidebar/推进说明.md", "content": "…"})
    if corrected:
        s.say("%sT02:10:00.000Z" % day, "不对，风险要单独列一节，上次就说过了。另外表格的 token 是 %s 别写进文档" % FAKE_KEY)
    return s


OLD_PROPOSAL = """# skill 进化提案：2026-10-19 至 2026-10-25

- 覆盖：有真人发话的会话 30 个
- 缺口：无
- 结论：新候选 2 条、改进 1 条

## 一、先推进的

无。

## 二、新 skill 候选

### N1 访谈纪要入库（暂定名 interview-intake）

- **做什么**：读会议妙记，分痛点、原话、结论三类写进访谈记录表。
- **依据**：H04、H11 两次走法一致。
- **成熟度**：可立项
- **为什么是 skill**：哪句算原话要判断。
- **和现有 skill 的分工**：没有重叠。
- **怎么做**：开立项 issue。
- **怎么算见效**：本人说「把这场访谈整理进表」算一次机会；预计每两周一次；上线后调用过且没被纠正算见效。
- **推荐**：做

### N2 竞品周扫（暂定名 rival-scan）

- **做什么**：每周扫一遍竞品动态。
- **依据**：H27 一次。
- **成熟度**：继续观察
- **为什么是 skill**：要判断。
- **和现有 skill 的分工**：没有重叠。
- **怎么做**：先记候选。
- **推荐**：观察

## 三、现有 skill 改进与退役

### E1 doc-polish：润色文档的说法没触发

- **skill**：doc-polish（自建，1.0.0）
- **问题**：该触发没触发
- **依据**：H08、H22
- **改法**：说明里加「润色」「改得通顺点」。
- **怎么算见效**：本人说「润色 / 改通顺这篇文档」算一次机会；预计每周一次；上线后这类请求调用了它算见效。
- **推荐**：做

## 四、上线后的效果

无。

## 五、转交（不适合做成 skill 的）

无

## 六、筛掉的

无
"""
OLD_DECISIONS = """# skill 进化 · 本人的决定

| 日期 | 提案 | 决定 | 后续 |
|---|---|---|---|
| 2026-10-26 | 2026-10-19 周 N1 访谈纪要入库 | 做 | my-skills#11 |
| 2026-10-26 | 2026-10-19 周 N2 竞品周扫 | 观察 | my-skills#12 |
| 2026-10-26 | 2026-10-19 周 E1 doc-polish：润色文档的说法没触发 | 做 | my-skills#13；PR #14 |
"""


def _git(repo, *args, when=None):
    env = dict(__import__("os").environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when
    subprocess.run(["git", "-C", str(repo)] + list(args), check=True, capture_output=True, env=env)


def build_ledger_case(root, hold=False):
    """生成本地分支、合入主干与观察案。hold 模式少一条回复。"""
    root = Path(root)
    base, repo = root / "base", root / "repo"
    (base / "2026-10-19_2026-10-26").mkdir(parents=True, exist_ok=True)
    (base / "2026-10-19_2026-10-26" / "提案.md").write_text(OLD_PROPOSAL, encoding="utf-8")
    (base / "2026-10-19_2026-10-26" / "sessions.json").write_text(json.dumps(  # 那一期的清单：总账靠它认这一期是哪个时区跑的
        {"window": {"start": "2026-10-19", "end_exclusive": "2026-10-26", "timezone": "Asia/Shanghai"}, "usage": [], "gaps": [],
         "sessions": [{"id": "H27", "session_id": "rival-1", "file": "claude/rival-1.jsonl",
                       "first": {"line": 1, "text": "整理本周竞品更新"},
                       "start": "2026-10-18T16:00:00+00:00", "end": "2026-10-18T16:01:00+00:00",
                       "start_local": "10-19 00:00", "end_local": "00:01"}]}) + "\n", encoding="utf-8")
    (base / "decisions.md").write_text(OLD_DECISIONS.replace("| 2026-10-26 | 2026-10-19 周 N2 竞品周扫 | 观察 | my-skills#12 |\n", "") if hold else OLD_DECISIONS, encoding="utf-8")
    (repo / "skills" / "doc-polish").mkdir(parents=True, exist_ok=True)
    (repo / "skills" / "doc-polish" / "SKILL.md").write_text("---\nname: doc-polish\n---\n", encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "初始", when="2026-10-20T10:00:00+08:00")
    (repo / "skills" / "doc-polish" / "SKILL.md").write_text("---\nname: doc-polish\ndescription: 润色文档：用户说「润色」「改得通顺点」时使用，先建副本再改。\n---\n\n# doc-polish\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "doc-polish 1.1.0：说明里加润色的说法（#13） (#14)", when="2026-10-27T10:00:00+08:00")
    _git(repo, "checkout", "-q", "-b", "claude/11-interview-intake")
    (repo / "skills" / "interview-intake").mkdir()
    (repo / "skills" / "interview-intake" / "SKILL.md").write_text("---\nname: interview-intake\n---\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "interview-intake 1.0.0（#11）", when="2026-10-28T10:00:00+08:00")
    _git(repo, "checkout", "-q", "main")
    (root / "usage.jsonl").write_text(json.dumps({"time": "2026-10-22T02:00:00.000Z", "session": "x", "cwd": WORK, "skill": "doc-polish"}) + "\n", encoding="utf-8")
    (root / "issues.json").write_text(json.dumps([{"number": 11, "title": "立项：interview-intake"}, {"number": 12, "title": "候选：rival-scan"}], ensure_ascii=False), encoding="utf-8")
    (root / "prs.json").write_text("[]", encoding="utf-8")
    folder = root / "skills" / "doc-polish"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text("---\nname: doc-polish\ndescription: 润色文档：用户说「润色」「改得通顺点」时使用，先建副本再改。\n---\n\n# doc-polish\n", encoding="utf-8")
    Claude("polish-1", WORK + "/docs").say("2026-11-05T03:00:00.000Z", "帮我润色一下这篇周报文档，改得通顺点，原文别动") \
        .tool("2026-11-05T03:01:00.000Z", "Bash", {"command": "python3 rewrite.py 周报.md"}).write(root)
    return root


def build(root, with_zst=False, repeats=False):
    root = Path(root)
    extra = []
    if repeats:  # 只给测试用：按钮回复开头的会话、首条一字不差的两个会话、后续很多的长会话、同一模板的单句会话
        ask = "汇报一下销售侧边栏这条线的进度，卡在哪了"
        extra = [Claude("button-1", WORK + "/sidebar").say("2026-11-07T02:00:00.000Z", "都按推荐")
                 .tool("2026-11-07T02:01:00.000Z", "Bash", {"command": "git status"}),
                 Claude("same-1", WORK + "/misc").say("2026-11-07T03:00:00.000Z", ask), Claude("same-2", WORK + "/misc").say("2026-11-07T03:05:00.000Z", ask)]
        long = Claude("long-1", WORK + "/misc").say("2026-11-07T05:00:00.000Z", "先看一下这个仓库的目录结构，讲讲每块是干什么的")
        for n in range(1, 24):  # 长会话：后续 23 条，清单列前 20 条
            long.say("2026-11-07T05:%02d:00.000Z" % n, "中途第 %d 件事：顺手把第 %d 个模块也看一下" % (n, n))
        extra.append(long)
        extra += [Claude("tpl-%d" % n, WORK + "/review").say("2026-11-07T04:0%d:00.000Z" % n, "只读核对这个合并请求的改动范围和测试结果，不要改文件，编号 %d" % n) for n in range(1, 5)]
    sessions = extra + [
        push_session("push-1", WORK + "/sidebar", "2026-11-03"),
        push_session("push-2", WORK + "/sidebar/.claude/worktrees/12-progress", "2026-11-04"),
        push_session("push-3", WORK + "/sidebar", "2026-11-06", corrected=True),
        Claude("oneoff-1", WORK + "/misc").say("2026-11-03T05:00:00.000Z", "把这张截图转成 png")
        .tool("2026-11-03T05:00:30.000Z", "Bash", {"command": "sips -s format png shot.heic"}),
        Claude("sheet-1", WORK + "/reports").say("2026-11-04T06:00:00.000Z", "把这个 Excel 表格美化一下，配色舒服点，表头加粗")
        .tool("2026-11-04T06:01:00.000Z", "Bash", {"command": "python3 beautify.py 月报.xlsx"}),
        Claude("sheet-2", WORK + "/reports").say("2026-11-05T06:00:00.000Z", "这张销售明细表也美化一下，配色别太刺眼")
        .tool("2026-11-05T06:01:00.000Z", "Bash", {"command": "python3 beautify.py 明细.xlsx"}),
        Claude("page-1", WORK + "/site").say("2026-11-05T08:00:00.000Z", "做一个产品介绍页")
        .tool("2026-11-05T08:00:30.000Z", "Skill", {"skill": "ui-styles"})
        .tool("2026-11-05T08:02:00.000Z", "Write", {"file_path": WORK + "/site/intro.html", "content": "…"})
        .say("2026-11-05T08:05:00.000Z", "不对，说了用细线风格，你怎么用了柔光"),
        Claude("page-2", WORK + "/site").say("2026-11-06T08:00:00.000Z", "<command-name>/model</command-name>")
        .say("2026-11-06T08:00:10.000Z", "<command-name>/ui-styles</command-name>")
        .say("2026-11-06T08:00:20.000Z", "按细线做个报告页")
        .tool("2026-11-06T08:01:00.000Z", "Write", {"file_path": WORK + "/site/report.html", "content": "…"}),
        Claude("early-1", WORK + "/weekly").say("2026-10-30T03:00:00.000Z", "搭一个周报生成器")
        .tool("2026-10-30T03:01:00.000Z", "Write", {"file_path": WORK + "/weekly/gen.py", "content": "…"})
        .say("2026-11-02T03:00:00.000Z", "继续")
        .tool("2026-11-02T03:01:00.000Z", "Bash", {"command": "python3 gen.py"}),
        Claude("dispatch-1", WORK + "/site", entrypoint="sdk-cli").say("2026-11-04T09:00:00.000Z", "按 issue 12 修复")
        .tool("2026-11-04T09:00:30.000Z", "Skill", {"skill": "matt-flow"}),
    ]
    for session in sessions:
        session.write(root)
    codex = root / "codex" / "2026" / "11" / "04"
    codex.mkdir(parents=True, exist_ok=True)
    read = json.dumps({"command": ["bash", "-lc", "cat /Users/tester/.codex/skills/matt-flow/SKILL.md"]})
    rows = [
        {"type": "session_meta", "timestamp": "2026-11-04T10:00:00.000Z",
         "payload": {"id": "codex-1", "cwd": WORK + "/tools", "timestamp": "2026-11-04T10:00:00.000Z", "originator": "codex_desktop", "source": "vscode"}},
        {"type": "event_msg", "timestamp": "2026-11-04T10:00:05.000Z", "payload": {"type": "user_message", "message": "按 matt-flow 开一张 issue"}},
        {"type": "response_item", "timestamp": "2026-11-04T10:00:10.000Z", "payload": {"type": "function_call", "name": "shell", "arguments": read, "call_id": "c1"}},
        {"type": "response_item", "timestamp": "2026-11-04T10:00:20.000Z", "payload": {"type": "function_call", "name": "shell", "arguments": read, "call_id": "c2"}},
    ]
    (codex / "rollout-2026-11-04T10-00-00-codex-1.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    if with_zst:
        plain_zst = codex / "rollout-2026-11-04T12-00-00-codex-2.jsonl"
        rows_zst = [
            {"type": "session_meta", "timestamp": "2026-11-04T12:00:00.000Z", "payload": {"id": "codex-2", "cwd": WORK + "/tools", "source": "cli"}},
            {"type": "event_msg", "timestamp": "2026-11-04T12:00:05.000Z", "payload": {"type": "user_message", "message": "压缩会话读取验证"}},
            {"type": "response_item", "timestamp": "2026-11-04T12:00:10.000Z", "payload": {"type": "function_call", "name": "shell", "arguments": json.dumps({"command": ["bash", "-lc", "sed -n 1,80p /Users/tester/.agents/skills/idle-skill/SKILL.md"]}), "call_id": "c3"}},
        ]
        plain_zst.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows_zst), encoding="utf-8")
        packed = Path(str(plain_zst) + ".zst")
        if zstd is not None:
            packed.write_bytes(zstd.compress(plain_zst.read_bytes()))
            plain_zst.unlink()
        else:
            binary = shutil.which("zstd") or next((p for p in ("/opt/homebrew/bin/zstd", "/usr/local/bin/zstd") if Path(p).is_file()), None)
            if binary:
                subprocess.run([binary, "-q", "-f", str(plain_zst), "-o", str(packed)], check=True)
            plain_zst.unlink()
    for name, description in SKILLS.items():
        folder = root / "skills" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SKILL.md").write_text("---\nname: %s\ndescription: %s\n---\n\n# %s\n" % (name, description, name), encoding="utf-8")
    return root


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] not in ("--ledger", "--hold")):
        sys.exit("用法：python3 make_fixture.py <目录> [--ledger | --hold]")
    made = build(sys.argv[1])
    print(build_ledger_case(made, hold=sys.argv[2] == "--hold") if len(sys.argv) == 3 else made)
