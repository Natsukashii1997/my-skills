#!/usr/bin/env python3
"""skill 进化 · 总账、取数与提案检查。

ledger 把历次提案、decisions.md、本机 my-skills 仓库和调用记录对到一起，推出每条提案走到哪一站
       （ledger.md / ledger.json）。状态都是推算的，不手填。
decide 批复之后往 decisions.md 追加一行格式固定的决定。
scan   把一个时间窗口里的会话整理成「会话清单 + skill 使用表」（sessions.md / sessions.json）。
check  查提案：六个节齐不齐、缺口写没写、总账里要推进的和该回量的写没写、引用的会话编号对不对得上、
       每条必填项齐不齐、「可立项」有没有两次以上的依据、成熟度和推荐对不对得上、条数超没超。

只读本机会话记录，只用标准库，不联网。解析会话、脱敏、认真人原话都复用 session-retro 的脚本
（同一个仓库里的 skills/session-retro/scripts/session_retro.py），这里不另写一套。
脚本只整理事实；哪些流程值得做成 skill、现有 skill 该怎么改，由执行 skill 的 agent 判断。
"""

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True  # 加载 session-retro 的脚本时不在仓库里留 __pycache__：仓库只读

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    sys.stderr.write("需要 Python 3.9 及以上\n")
    raise

SCHEMA_VERSION = 3
HERE = Path(__file__).resolve()
SKILLS_DIR = HERE.parents[2]  # my-skills/skills
MAX_PROPOSALS = 7
FIRST_LIMIT, LATER_LIMIT, LATER_MAX, FOOTPRINT_MAX = 240, 90, 20, 6  # 长会话里中途才提的事也要进清单，后续列到 20 条
# 首条不超过这么多字的（「都按推荐」「合并」），看不出会话在做什么：补一句 AI 紧接着的回话
SHORT_FIRST, GIST_LIMIT = 12, 140
# 只发了一句话、开头一样的会话凑够这么多个，多半是同一个派单模板：清单里折成一行
TEMPLATE_PREFIX, TEMPLATE_MIN = 24, 4
COMMAND_NAME = re.compile(r"<command-name>/?([\w:.\-]+)</command-name>")
# 和 scripts/monthly-health.mjs 的 codexHitsInText 同一条规则：Codex 没有「调用 skill」事件，
# 以工具调用读取 skills/<名字>/SKILL.md 为准，同一会话只算一次。
CODEX_SKILL_READ = re.compile(r"skills/([A-Za-z0-9_\-]+)(?:/SKILL\.md|/?(?=\\*[\"']))")
CODEX_TOOL_CALLS = ("function_call", "custom_tool_call", "local_shell_call")
# 宿主自己的记账工具，不算干活的足迹
NOISE_TOOLS = re.compile(r"(?:update_plan|wrap_up|mark_chapter|read_me|ToolSearch|TodoWrite|TaskCreate|TaskUpdate|TaskList)$")
KEY_LIMIT = 48


def footprint_key(retro, event):
    """工具足迹里的一项：去掉记账工具，命令认不出来的归成「（其他）」，太长的截断。"""
    name = str(event.tool or "tool")
    if NOISE_TOOLS.search(name):
        return None
    key = re.sub(r"\s+", " ", retro.redact(event.key or name)).strip()
    if key.endswith(":") or key == name + ":":
        key = name + "（其他）"
    return key if len(key) <= KEY_LIMIT else key[:KEY_LIMIT].rstrip() + "…"


RETRO_SCRIPT = SKILLS_DIR / "session-retro" / "scripts" / "session_retro.py"


def load_retro(path=RETRO_SCRIPT):
    """加载 session-retro 的脚本当模块用。找不到就明说，不退回自己解析。"""
    if "session_retro" in sys.modules:
        return sys.modules["session_retro"]
    path = Path(path)
    if not path.is_file():
        raise SystemExit("找不到 session-retro 的脚本：%s\n本 skill 靠它解析会话和脱敏，请确认 my-skills 里有 skills/session-retro。" % path)
    spec = importlib.util.spec_from_file_location("session_retro", str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules["session_retro"] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- 时间窗口、项目名、已装 skill

def last_week(today):
    """上一个完整的自然周：上周一（含）到本周一（不含）。"""
    monday = today - timedelta(days=today.weekday())
    return monday - timedelta(days=7), monday


def resolve_window(args, zone, today=None):
    today = today or datetime.now(zone).date()
    if args.start:
        start_day = date.fromisoformat(args.start)
        end_day = date.fromisoformat(args.end) if args.end else start_day + timedelta(days=7)
    elif args.days:
        end_day = today + timedelta(days=1)
        start_day = end_day - timedelta(days=args.days)
    else:
        start_day, end_day = last_week(today)
    if start_day >= end_day:
        raise ValueError("结束日期必须晚于开始日期")
    start = datetime.combine(start_day, time.min, zone).astimezone(timezone.utc)
    end = datetime.combine(end_day, time.min, zone).astimezone(timezone.utc)
    return start, end, start_day, end_day


WORKTREE_INNER = re.compile(r"^(.*?)/\.claude/worktrees/")
WORKTREE_OUTER = re.compile(r"/\.worktrees/([^/]+?)(?:-\d+[^/]*)?(?:/|$)")


def project_of(cwd):
    """把工作目录归到项目：worktree 归回它的仓库，临时目录归成一类。"""
    if not cwd:
        return "(未知目录)"
    text = str(cwd).rstrip("/")
    if "/scratch-workspaces/" in text or re.search(r"/(?:tmp|T)/claude-", text):
        return "临时会话"
    inner = WORKTREE_INNER.match(text)
    if inner:
        return os.path.basename(inner.group(1)) or text
    outer = WORKTREE_OUTER.search(text)
    if outer:
        return outer.group(1)
    if "/Sandbox/" in text:
        return "Sandbox（试验）"
    return os.path.basename(text) or text


def created_at(skill_md):
    """这个 skill 的 SKILL.md 第一次提交的时间；不在 git 里、查不到都返回 None。只读 git log。"""
    try:
        done = subprocess.run(["git", "-C", str(skill_md.parent), "log", "--diff-filter=A", "--format=%aI", "--", skill_md.name],
                              capture_output=True, text=True, timeout=20)
        stamps = done.stdout.split()
        return datetime.fromisoformat(stamps[-1]) if done.returncode == 0 and stamps else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def known_skills(roots, own_root=SKILLS_DIR):
    """已装的 skill：名字 -> 自建 skill 的 SKILL.md 真实路径（不是自建的为 None）。自建 = 真实路径在 own_root 下，默认 my-skills/skills。"""
    own_root = str(Path(own_root).expanduser().resolve())
    found = {}
    for root in roots:
        root = Path(root).expanduser()
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            if not (entry / "SKILL.md").is_file():
                continue
            real = str(entry.resolve())
            own = Path(real) / "SKILL.md" if real.startswith(own_root + os.sep) else None
            found[entry.name] = found.get(entry.name) or own
    return found


# ---------------------------------------------------------------- 认 skill 调用

def skill_calls(retro, source, path, known, opener=None):
    """返回这份记录里的 skill 调用 [{name, ts, line, how}]，按行号排好。"""
    calls, scratch = [], Counter()
    if source == "claude":
        for number, record in retro.iter_jsonl(path, scratch, opener=opener):
            if record.get("isSidechain"):
                continue
            stamp = retro.parse_ts(record.get("timestamp"))
            message = record.get("message") if isinstance(record.get("message"), dict) else {}
            content = message.get("content")
            if stamp is None:
                continue
            if record.get("type") == "assistant" and isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Skill":
                        args = block.get("input") if isinstance(block.get("input"), dict) else {}
                        name = str(args.get("skill") or "").lstrip("/").strip()
                        if name:
                            calls.append({"name": name, "ts": stamp, "line": number, "how": "Skill 工具"})
            elif record.get("type") == "user":
                # 只认用户自己敲的斜杠命令：工具结果里出现同样的标签（比如 grep 到）不算
                blocks = [content] if isinstance(content, str) else (content if isinstance(content, list) else [])
                if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks):
                    continue
                text = "\n".join(b if isinstance(b, str) else str(b.get("text") or "") for b in blocks if isinstance(b, (str, dict)))
                for found in COMMAND_NAME.finditer(text):
                    name = found.group(1)
                    if name in known or ":" in name:
                        calls.append({"name": name, "ts": stamp, "line": number, "how": "斜杠命令"})
        return calls
    seen = set()
    for number, record in retro.iter_jsonl(path, scratch, lambda raw: b"SKILL.md" not in raw, opener):
        payload = record.get("payload") if isinstance(record.get("payload"), dict) else None
        if record.get("type") != "response_item" or not payload or payload.get("type") not in CODEX_TOOL_CALLS:
            continue
        stamp = retro.parse_ts(record.get("timestamp"))
        if stamp is None:
            continue
        body = json.dumps([payload.get("arguments"), payload.get("input"), payload.get("action")], ensure_ascii=False)
        for found in CODEX_SKILL_READ.finditer(body):
            name = found.group(1)
            if name in known and name not in seen:
                seen.add(name)
                calls.append({"name": name, "ts": stamp, "line": number, "how": "读 SKILL.md"})
    return calls


# ---------------------------------------------------------------- 扫描

class Scan(object):
    def __init__(self, retro, args, start, end, zone, known):
        self.retro, self.args, self.start, self.end, self.zone, self.known = retro, args, start, end, zone, known
        self.coverage = Counter()
        self.coverage["roots_missing"] = []
        self.sessions = []
        self.usage = defaultdict(lambda: {"calls": 0, "sessions": set(), "projects": Counter(), "how": Counter(), "after": []})
        self.seen_uids = set()
        self.exclude = set(s.lower() for s in (args.exclude_session or []))
        self.projects = [p.lower() for p in (args.project or [])]

    def local(self, stamp, fmt="%m-%d %H:%M"):
        return stamp.astimezone(self.zone).strftime(fmt)

    def in_window(self, stamp):
        return self.start <= stamp < self.end

    def wanted(self, session):
        if str(session["session_id"]).lower() in self.exclude:
            self.coverage["sessions_excluded"] += 1
            return False
        if self.projects:
            haystack = ((session["cwd"] or "") + " " + Path(session["path"]).parent.name).lower()
            if not any(p in haystack for p in self.projects):
                self.coverage["sessions_filtered_by_project"] += 1
                return False
        return True

    def run(self):
        retro = self.retro
        for item in retro.discover(self.args, self.start, self.end, self.coverage):
            source, path = item
            try:
                # 先固定所在目录再从它里面打开文件，两次读都读这一个（目录途中被换掉的记缺口、不读）
                with retro.open_pinned(item, self.coverage) as opener:
                    session = (retro.parse_claude if source == "claude" else retro.parse_codex)(path, self.coverage, opener)
                    calls = [] if session.get("subagent") else skill_calls(retro, source, path, self.known, opener)
            except retro.DirChanged:
                continue
            except OSError:
                self.coverage["files_unreadable"] += 1
                continue
            self.coverage["files_scanned"] += 1
            if session.get("subagent"):
                self.coverage["subagent_sessions_skipped"] += 1
                continue
            if not self.wanted(session):
                continue
            events = [e for e in session["events"] if self.in_window(e.ts)]
            if not events:
                continue
            self.one(source, session, events, [c for c in calls if self.in_window(c["ts"])])
        return self.report()

    def one(self, source, session, events, calls):
        retro = self.retro
        file = retro.short_path(session["path"])
        project = project_of(session["cwd"])
        every_user = [e for e in session["events"] if e.kind == "user"]
        users = []
        for event in events:
            if event.kind != "user":
                continue
            if event.uid:
                if event.uid in self.seen_uids:  # 恢复、分叉出来的会话会重复带上之前的消息
                    continue
                self.seen_uids.add(event.uid)
            users.append(event)
        strong = []
        for event in users:
            tags, strength, _ = retro.classify_user_text(event.text)
            if "纠正" in tags and strength == "强":
                strong.append(event)
        calls.sort(key=lambda c: c["line"])
        for index, call in enumerate(calls):
            entry = self.usage[call["name"]]
            entry["calls"] += 1
            entry["sessions"].add(session["session_id"])
            entry["projects"][project] += 1
            entry["how"][call["how"]] += 1
            upper = calls[index + 1]["line"] if index + 1 < len(calls) else float("inf")
            for event in strong:
                if call["line"] < event.line < upper:
                    entry["after"].append({"file": file, "line": event.line, "time": self.local(event.ts, "%Y-%m-%d %H:%M"),
                                           "text": retro.clip(retro.redact(event.text), LATER_LIMIT)})
        if not users:
            self.coverage["sessions_without_human"] += 1
            return
        self.coverage["sessions_" + source] += 1
        tool_calls = [e for e in events if e.kind == "tool_call"]
        footprint = Counter(k for k in (footprint_key(retro, e) for e in tool_calls) if k)
        first = every_user[0]  # 会话的起始请求；窗口前就开始的会话，窗口内第一句往往只是「继续」
        reply = None
        if len(first.text.strip()) <= SHORT_FIRST:
            reply = next((e for e in session["events"] if e.kind == "assistant" and e.line > first.line and e.text.strip()), None)
        self.sessions.append({
            "source": source, "session_id": session["session_id"], "file": file, "cwd": retro.short_path(session["cwd"] or ""),
            "project": project, "start": events[0].ts, "end": events[-1].ts, "began_before": first.ts < self.start,
            "user_messages": len(users), "tool_calls": len(tool_calls),
            "tool_failures": sum(1 for e in events if e.kind == "tool_result" and e.ok is False),
            "strong_corrections": [{"line": e.line, "text": retro.clip(retro.redact(e.text), LATER_LIMIT)} for e in strong],
            "skills": [c["name"] for c in calls],
            "skill_calls": [{"name": c["name"], "line": c["line"], "how": c["how"]} for c in calls],
            "first": {"line": first.line, "text": retro.clip(retro.redact(first.text), FIRST_LIMIT)},
            "first_reply": {"line": reply.line, "text": retro.clip(retro.redact(reply.text), GIST_LIMIT)} if reply else None,
            "later": [{"line": e.line, "text": retro.clip(retro.redact(e.text), LATER_LIMIT)} for e in users if e is not first][:LATER_MAX],
            "later_more": max(0, len([e for e in users if e is not first]) - LATER_MAX),
            "footprint": footprint.most_common(FOOTPRINT_MAX),
        })

    def report(self):
        per_project = defaultdict(list)
        for item in self.sessions:
            per_project[item["project"]].append(item)
        order = sorted(per_project, key=lambda p: (-sum(i["user_messages"] for i in per_project[p]), p))
        number = 0
        for project in order:
            per_project[project].sort(key=lambda i: i["start"])
            for item in per_project[project]:
                number += 1
                item["id"] = "H%02d" % number
                same_day = self.local(item["start"], "%m-%d") == self.local(item["end"], "%m-%d")
                item["start_local"], item["end_local"] = self.local(item["start"]), self.local(item["end"], "%H:%M" if same_day else "%m-%d %H:%M")
                item["start"], item["end"] = item["start"].isoformat(), item["end"].isoformat()
        ordered = [i for p in order for i in per_project[p]]
        self.mark_repeats(ordered)
        usage = []
        for name, entry in sorted(self.usage.items(), key=lambda kv: (-kv[1]["calls"], kv[0])):
            usage.append({"skill": name, "own": bool(self.known.get(name)), "known": name in self.known,
                          "calls": entry["calls"], "sessions": len(entry["sessions"]),
                          "projects": entry["projects"].most_common(), "how": entry["how"].most_common(), "after_corrections": entry["after"]})
        unused, newer = [], []
        for name, own in sorted(self.known.items()):
            if not own or name in self.usage:
                continue
            born = created_at(own)
            (newer if born and born >= self.end else unused).append(name)
        coverage = dict(self.coverage)
        # 缺口名单和 session-retro 共用（retro.GAP_KEYS），这里没有来源目录快照，另加扫描时不在的来源目录
        gaps = [k for k in self.retro.GAP_KEYS + ("roots_missing",) if coverage.get(k)]
        return {"schema": SCHEMA_VERSION, "projects": order, "sessions": ordered, "templates": self.templates,
                "usage": usage, "unused_own": unused, "built_after_window": newer, "coverage": coverage, "gaps": gaps}


def _mark_repeats(self, ordered):
    """标出两种重复，免得把一件事数成几次：同一天首条一字不差的（同一段话发进几个会话）；只发了一句、开头一样的一批
    （同一个派单模板）。隔天再说同一句不标：那正是「每次都从头讲一遍」。"""
    seen, groups = {}, defaultdict(list)
    for item in ordered:
        key = self.retro.norm_text(item["first"]["text"])
        same_day = (item["start_local"][:5], key)
        item["same_first_as"] = seen.get(same_day) if len(key) > SHORT_FIRST else None
        if len(key) > SHORT_FIRST:
            seen.setdefault(same_day, item["id"])
        if item["user_messages"] <= 1 and not item["skills"] and len(key) >= TEMPLATE_PREFIX:
            groups[(item["source"], key[:TEMPLATE_PREFIX])].append(item)
    self.templates = []
    for members in groups.values():
        if len(members) < TEMPLATE_MIN:
            continue
        number = len(self.templates) + 1
        for item in members:
            item["template"] = number
        self.templates.append({"number": number, "source": members[0]["source"], "ids": [i["id"] for i in members],
                               "sample": members[0]["first"]["text"][:GIST_LIMIT]})


Scan.mark_repeats = _mark_repeats


def render(result, start_day, end_day):
    cov = result["coverage"]
    sessions = result["sessions"]
    last = end_day - timedelta(days=1)
    lines = ["# skill 进化 · 会话清单（%s 至 %s）" % (start_day.isoformat(), last.isoformat()), "",
             "片段已脱敏并截断，只当线索；要看前后几轮，用 session-retro 的 `context <文件> --line <行号>`（行号都是所在会话文件里的行号）。",
             "会话编号是 H01、H02……；`retro/signals.md` 里的 S1、S2……是另一套编号（重复的话的分组），不要混用。",
             "数次数时：标了「和 Hxx 同一天、首条一字不差」的和 Hxx 算同一次（隔天再说同一句的不标，各算一次）；折进「同一模板的单句会话」的一批算一个来源，多半是派单，不是常浩手做的流程。", "",
             "- 有真人发话的会话 %d 个（Claude %d、Codex %d）；没有真人发话的 %d 个（派单、定时任务、应用代发）不列，它们的 skill 调用照算。"
             % (len(sessions), cov.get("sessions_claude", 0), cov.get("sessions_codex", 0), cov.get("sessions_without_human", 0)),
             "- 扫了 %d 个文件。缺口：%s" % (cov.get("files_scanned", 0), "、".join(
                 "%s=%s" % (k, cov[k]) for k in result["gaps"]) if result["gaps"] else "无"),
             "- `codex_zst_unread` 是窗口内有已被 Codex 压缩、但本机没有 zstd 解压工具而没读到的记录数；有这一项时，提案开头要写明 Codex 的活没看全。", "",
             "## 一、按项目的会话", ""]
    by_project = defaultdict(list)
    for item in sessions:
        by_project[item["project"]].append(item)
    for project in result["projects"]:
        items = by_project[project]
        folded = sum(1 for i in items if i.get("template"))
        lines.append("### %s（%d 个会话，发话 %d 条，强纠正 %d 条%s）" % (
            project, len(items), sum(i["user_messages"] for i in items), sum(len(i["strong_corrections"]) for i in items),
            "；其中 %d 个折进了本节末尾的模板" % folded if folded else ""))
        lines.append("")
        for item in items:
            if item.get("template"):
                continue
            skills, lines_of = Counter(item["skills"]), defaultdict(list)
            for call in item["skill_calls"]:
                lines_of[call["name"]].append(str(call["line"]))
            head = "- **%s** %s–%s %s｜发话 %d｜工具 %d｜失败 %d｜强纠正 %d" % (
                item["id"], item["start_local"], item["end_local"], "Claude" if item["source"] == "claude" else "Codex",
                item["user_messages"], item["tool_calls"], item["tool_failures"], len(item["strong_corrections"]))
            if skills:
                head += "｜skill：" + "、".join("%s×%d（行 %s%s）" % (
                    name, count, "、".join(lines_of[name][:3]), " 等" if count > 3 else "") for name, count in skills.most_common())
            lines.append(head)
            lines.append("  - %s：「%s」（%s:%d）%s" % ("起始请求（会话始于窗口前）" if item["began_before"] else "首条",
                                                   item["first"]["text"], item["file"], item["first"]["line"],
                                                   "（和 %s 同一天、首条一字不差）" % item["same_first_as"] if item.get("same_first_as") else ""))
            if item.get("first_reply"):
                lines.append("  - AI 接着说：「%s」（行 %d）" % (item["first_reply"]["text"], item["first_reply"]["line"]))
            if item["later"]:
                more = "（另有 %d 条，用 context 看）" % item["later_more"] if item["later_more"] else ""
                lines.append("  - 后续：" + " / ".join("「%s」（行 %d）" % (m["text"], m["line"]) for m in item["later"]) + more)
            if item["strong_corrections"]:
                lines.append("  - 强纠正：" + " / ".join("「%s」（行 %d）" % (m["text"], m["line"]) for m in item["strong_corrections"][:3]))
            if item["footprint"]:
                lines.append("  - 工具足迹：" + "；".join("%s ×%d" % kv for kv in item["footprint"]))
        lines.append("")
    if result.get("templates"):
        by_id = dict((i["id"], i) for i in sessions)
        lines += ["### 同一模板的单句会话（已折叠）", "",
                  "只发了一句话、开头 %d 个字一样、凑够 %d 个的会话。每条在 sessions.json 里都有完整记录。" % (TEMPLATE_PREFIX, TEMPLATE_MIN), ""]
        for group in result["templates"]:
            ids = group["ids"]
            where = Counter(by_id[i]["project"] for i in ids).most_common(3)
            lines.append("- 模板 %d：%s %d 个（%s）｜%s｜样例：「%s」" % (
                group["number"], "Claude" if group["source"] == "claude" else "Codex", len(ids),
                "、".join(ids),
                "、".join("%s×%d" % kv for kv in where), group["sample"]))
        lines.append("")
    lines += ["## 二、skill 使用", ""]
    if result["usage"]:
        lines += ["| skill | 归属 | 调用 | 会话 | 项目 | 调用后的强纠正 |", "|---|---|---:|---:|---|---:|"]
        for row in result["usage"]:
            kind = "自建" if row["own"] else ("已装" if row["known"] else "插件或内置")
            lines.append("| %s | %s | %d | %d | %s | %d |" % (
                row["skill"], kind, row["calls"], row["sessions"],
                "、".join("%s×%d" % kv for kv in row["projects"][:4]), len(row["after_corrections"])))
        after = [(row["skill"], item) for row in result["usage"] for item in row["after_corrections"]]
        if after:
            lines += ["", "调用后的强纠正（同一会话里，这次调用之后、下一次 skill 调用之前，用户说的纠正话；不一定是这个 skill 的问题，要看上下文）：", ""]
            lines += ["- `%s`：「%s」（%s:%d，%s）" % (name, item["text"], item["file"], item["line"], item["time"]) for name, item in after]
    else:
        lines.append("窗口内没有认到 skill 调用。")
    lines += ["", "## 三、窗口内没调用的自建 skill", "",
              ("、".join("`%s`" % n for n in result["unused_own"]) if result["unused_own"] else "无"), "",
              "一周没用不说明该退役，去留看月度体检（`node scripts/monthly-health.mjs --days 30`）。这一节只用来对照「该触发没触发」。", "",
              "窗口结束之后才建的：" + ("、".join("`%s`" % n for n in result["built_after_window"]) if result["built_after_window"] else "无")
              + "。窗口里还没有它，不算没用上；建它之前的会话只能拿来对照它现在的写法。", ""]
    return "\n".join(lines)


def default_out(start_day, end_day):
    base = Path.home() / "skill-evolution" / ("%s_%s" % (start_day.isoformat(), end_day.isoformat()))
    out, number = base, 1
    while (out / "sessions.json").exists():
        number += 1
        out = base.with_name("%s-%d" % (base.name, number))
    return out


def cmd_scan(args):
    retro = load_retro()
    try:
        zone = ZoneInfo(args.timezone)
        if args.days is not None and args.days < 1:
            raise ValueError("--days 至少 1")
        start, end, start_day, end_day = resolve_window(args, zone)
    except (ValueError, ZoneInfoNotFoundError) as error:
        sys.stderr.write("参数错误：%s\n" % error)
        return 2
    args.claude_root, args.codex_root = retro.default_roots(args)
    roots = args.skills_root or [SKILLS_DIR, "~/.claude/skills", "~/.agents/skills", "~/.codex/skills"]
    out = Path(args.out).expanduser() if args.out else default_out(start_day, end_day)
    repo = retro.inside_git_repo(out if out.exists() else out.parent)
    if repo and not args.allow_in_repo:
        sys.stderr.write("拒绝写入：%s 在 git 仓库 %s 里，结果可能被误提交。换一个目录，或加 --allow-in-repo。\n" % (out, repo))
        return 2
    scan = Scan(retro, args, start, end, zone, known_skills(roots, args.own_skills_root or SKILLS_DIR))
    result = scan.run()
    result["window"] = {"start": start_day.isoformat(), "end_exclusive": end_day.isoformat(), "timezone": args.timezone}
    out.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(str(out), 0o700)
    except OSError:
        pass
    retro.write_private(out / "sessions.json", json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    retro.write_private(out / "sessions.md", render(result, start_day, end_day))
    cov = result["coverage"]
    sys.stdout.write("已写入 %s\n窗口 %s 至 %s（不含）；有真人发话的会话 %d 个（Claude %d、Codex %d），没有真人发话的 %d 个；"
                     "skill 调用 %d 次、涉及 %d 个 skill；缺口：%s\n" % (
                         out, start_day, end_day, len(result["sessions"]), cov.get("sessions_claude", 0), cov.get("sessions_codex", 0),
                         cov.get("sessions_without_human", 0), sum(r["calls"] for r in result["usage"]), len(result["usage"]),
                         "、".join(result["gaps"]) or "无"))
    return 3 if result["gaps"] else 0


# ---------------------------------------------------------------- 提案的格式（总账和 check 共用）

ITEM_HEAD = re.compile(r"(?m)^#{2,4}\s*([NER])(\d+)\b.*$")  # N 新候选、E 改进、R 退役
ANY_HEAD = re.compile(r"(?m)^#{1,4}\s")
SESSION_ID = re.compile(r"\bH\d{2,}\b")
ISSUE_REF = re.compile(r"#\d+")  # 跨周累计：之前记过的候选 issue 顶一次
FIELDS = {"N": ("做什么", "依据", "成熟度", "为什么是 skill", "和现有 skill 的分工", "怎么做", "推荐"),
          "E": ("skill", "问题", "依据", "改法", "推荐"),
          "R": ("skill", "依据", "处置", "推荐")}
EFFECT_FIELD = "怎么算见效"  # 推荐「做」的 N、E 必填：上线后拿什么判它有没有用
DISPOSALS = ("退役", "改成只手动调用", "并入")
MATURITY = ("可立项", "继续观察")
ALLOWED_ADVICE = {"可立项": ("做", "不做"), "继续观察": ("观察", "不做")}
SECTIONS = ("一、先推进的", "二、新 skill 候选", "三、现有 skill 改进与退役", "四、上线后的效果", "五、转交", "六、筛掉的")


def field_value(block, name):
    found = re.search(r"(?m)^\s*[-*]\s*\*\*%s\*\*\s*[：:]\s*(.*(?:\n(?!\s*[-*]\s*\*\*).*)*)" % re.escape(name), block)
    return found.group(1).strip() if found else None


# ---------------------------------------------------------------- 总账：每条提案走到哪一站
#
# 只存推不出来的东西：提案本身（历次 提案.md）和常浩的决定（decisions.md）。走到哪一站每次现推：
# 合没合看本机仓库主干的提交标题，写没写看本机分支，用没用看调用记录。这样总账不会和任务单各说各的。

OUT_DIR = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})(?:-(\d+))?$")
TENTATIVE = re.compile(r"[（(]\s*暂定名\s*([A-Za-z0-9_\-]+)\s*[）)]")
ITEM_REF = re.compile(r"(\d{4}-\d{2}-\d{2})\s*(?:周\s*|/)\s*([NER]\d+)")
ITEM_ID = re.compile(r"^\d{4}-\d{2}-\d{2}/[NER]\d+$")
VERDICTS = ("见效", "没触发", "没机会", "被纠正", "数据不足")
VERDICT_LINE = re.compile(r"(?m)^\s*[-*]\s*\*\*\s*(\d{4}-\d{2}-\d{2}/[NER]\d+)\b[^*\n]*\*\*\s*[：:]\s*(%s)" % "|".join(VERDICTS))
DECISION_ROW = re.compile(r"^\|\s*(\d{4}-\d{2}-\d{2})\s*\|(.*)\|(.*)\|(.*)\|\s*$")
DECISIONS = ("做", "观察", "不做", "关闭")
RESUME_WORD = "接手"   # 不是常浩的决定：每周运行自己接着做一条已批的之前记一行，总账靠它数接了几次
DECISION_HEADER = ("# skill 进化 · 常浩的决定\n\n每行一条：日期｜提案（哪一周的哪一条）｜决定｜后续。只用 `skill_evolution.py decide` 追加，"
                   "`ledger` 靠这张表把提案和任务单、合并请求对上。\n\n| 日期 | 提案 | 决定 | 后续 |\n|---|---|---|---|\n")
PR_REF = re.compile(r"(?i)\bPR\s*#(\d+)")
ISSUE_REF = re.compile(r"([A-Za-z0-9_.\-/]*)#(\d+)")
OWN_REPOS = ("my-skills", "natsukashii1997/my-skills")  # 任务单号只认写明是这个仓库的；别的仓库的号、没写仓库的号都不算
SKILL_REF = re.compile(r"(?i)skill\s*名?\s*(?:改为|[:：])\s*([A-Za-z0-9_\-]+)")
BRANCH_OWNER = r"(?:^|/)(?:claude|codex|hermes)/%s-"
DEFAULT_USAGE = Path.home() / "Library" / "Application Support" / "agent-kit" / "skill-usage.jsonl"
# 各站停多久算卡住（天）
STALL_UNSTARTED, STALL_UNSHIPPED, WATCH_LIMIT = 7, 3, 28
STALL_UNMERGED = 7  # 合并请求开了这么多天还没合，算卡住，排进先推进的
REVIEW_AFTER, REVIEW_AGAIN_IDLE, REVIEW_AGAIN_NODATA, IDLE_STRIKES = 14, 28, 14, 2
# 常浩 2026-12-12、12-13 定（my-skills#217，见 docs/DECIDED.md）：之前的提案没逐条回话（同意、不同意都算），这期不出新提案；
# 批过卡住的每次自动接着做最多 RESUME_MAX 条，同一条连接 RESUME_TRIES 次没有新提交就不再自动接。
RESUME_MAX, RESUME_TRIES = 2, 2
RESUMABLE = ("做了没交", "已批未动")
NOTE_MARK = "备注："  # decide 写 --note 时加的前缀；它后面的文字不找任务单号
BACKLOG_STAGES = RESUMABLE + ("待合并",)  # 批了还没上线的（只是统计，不拦新提案）：状态没核对的、没登记任务单号的认不准，不算
UNNUMBERED = "已批，没登记任务单"
RESUME_MARK = "这次接着做"
LEDGER_GAPS = ("ledger_decisions_unparsed", "ledger_issues_missing", "ledger_prs_missing", "ledger_repo_unreadable", "ledger_usage_missing")


def _block(text, head):
    following = ANY_HEAD.search(text, head.end())
    return text[head.end(): following.start() if following else len(text)]


def read_scan(folder, default):
    """一期的会话清单，核过才给：(开始日, 结束日, 时区, {skill: 调用数}, 缺口)。总账认窗口和数调用都走这一处，两边认的是同一份。
    要求：window 里的起止日是真日期、结束日晚于开始日，目录名是「开始_结束」的要和目录名一致；时区那一栏没写的按默认，写了的要是认得的时区；
    usage、gaps 写了的要是列表，usage 每行有 skill 和不小于 0 的整数 calls、同一个 skill 只有一行。清单没有、读不了或对不上的返回 None。"""
    named = OUT_DIR.match(Path(folder).name)
    try:
        data = json.loads((Path(folder) / "sessions.json").read_text(encoding="utf-8"))
        window = data["window"]
        start, end = window["start"], window["end_exclusive"]
        if named and (start, end) != named.group(1, 2):
            return None
        if (date.fromisoformat(start).isoformat(), date.fromisoformat(end).isoformat()) != (start, end) or start >= end:
            return None  # 不是真日期的在上一行报错；结束日不晚于开始日的不算窗口
        zone = window["timezone"] if "timezone" in window else default
        ZoneInfo(zone)  # 空的、不是字符串的、不认得的都在这里报错
        calls, rows, holes = {}, data.get("usage", []), data.get("gaps", [])  # 旧清单没有这两栏的按空的算；写了的就得是列表，写成 null、{}、"" 的不认
        if not isinstance(rows, list) or not isinstance(holes, list) or not all(isinstance(hole, str) for hole in holes):
            return None
        for row in rows:
            if not isinstance(row["skill"], str) or type(row["calls"]) is not int or row["calls"] < 0 or row["skill"] in calls:
                return None
            calls[row["skill"]] = row["calls"]
        return start, end, zone, calls, holes
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ZoneInfoNotFoundError):
        return None


def window_zone(folder, default):
    """这一期复盘用的时区。目录名要是「开始_结束」，清单要过得了 read_scan；过不了的返回 None：认不出这一期是哪个时区跑的。"""
    scan = read_scan(folder, default) if OUT_DIR.match(Path(folder).name) else None
    return scan[2] if scan else None


def read_proposals(base, zone="Asia/Shanghai"):
    """历次提案里的每一条、历次的效果结论、撞了编号的窗口、认不出时区的目录。同一个窗口重跑过的（-2、-3）只认最新一份。"""
    runs, unknown = {}, []
    for entry in sorted(base.iterdir()) if base.is_dir() else []:
        found = OUT_DIR.match(entry.name)
        if not found or not (entry / "提案.md").is_file():
            continue
        where = window_zone(entry, zone)
        if where is None:  # 清单读不了：这一期的提案照样进总账，但不当成哪个窗口的重跑，也不会被当前窗口豁免
            unknown.append(entry.name)
        window, rank = (found.group(1), found.group(2), where or "?" + entry.name), int(found.group(3) or 1)
        if window not in runs or rank > runs[window][0]:  # 同一个窗口（起止日、时区都一样）重跑过的只认最新一份
            runs[window] = (rank, entry)
    latest, conflicts = {}, []
    for window in sorted(runs):  # 编号只带开始日：同一天开始、结束日或时区不同的两个窗口编号会撞，只能认排在后面的那份，并报出来
        start, end, where = window
        if start in latest:
            conflicts.append("%s 与 %s" % (latest[start][1].name, runs[window][1].name))
        latest[start] = (runs[window][0], runs[window][1], end, None if where.startswith("?") else where)
    items, verdicts = {}, defaultdict(list)
    for start in sorted(latest):
        _, entry, end, where = latest[start]
        try:
            text = (entry / "提案.md").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for head in ITEM_HEAD.finditer(text):
            kind, label, block = head.group(1), head.group(1) + head.group(2), _block(text, head)
            title = re.sub(r"^#{2,4}\s*[NER]\d+\s*", "", head.group(0)).strip()
            named = TENTATIVE.search(title)
            target = re.match(r"\s*`?([A-Za-z0-9_\-:]+)", field_value(block, "skill") or "")
            follows = ITEM_REF.search(field_value(block, "接续") or "")
            items["%s/%s" % (start, label)] = {
                "id": "%s/%s" % (start, label), "kind": kind, "title": TENTATIVE.sub("", title).strip() or label,
                "skill": (target.group(1) if target else None) if kind in "ER" else (named.group(1) if named else None),
                "proposed": end, "zone": where, "advice": (field_value(block, "推荐") or "").strip()[:2].rstrip("（( ，,"),
                "expect": field_value(block, "怎么算见效"), "follows": "%s/%s" % follows.groups() if follows else None,
                "decision": None, "decided": None, "issues": [], "prs": [], "notes": []}
        for found in VERDICT_LINE.finditer(text):
            verdicts[found.group(1)].append({"date": end, "verdict": found.group(2)})
    return items, verdicts, conflicts, unknown


def normal_decision(text):
    text = re.sub(r"^[\s*`「]+", "", text or "")
    for prefix, value in (("不做", "不做"), ("都不要", "不做"), ("做", "做"), ("退役", "做"), ("继续观察", "观察"), ("观察", "观察"), ("关闭", "关闭")):
        if text.startswith(prefix):
            return value
    return None


def read_decisions(path, items):
    """把 decisions.md 的每一行并进 items。返回认不出来的行号。"""
    unparsed, previous_prs = [], []
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return unparsed
    for number, line in enumerate(lines, 1):
        row = DECISION_ROW.match(line.strip())
        if not row:
            continue
        day, what, decision, follow = (part.strip() for part in row.groups())
        refs = ITEM_REF.findall(what)
        if not refs:
            unparsed.append(number)
            continue
        resumed = re.sub(r"^[\s*`「]+", "", decision).startswith(RESUME_WORD)
        follow = "" if resumed else follow.split(NOTE_MARK)[0]  # 备注和「接手」行里提到的 #号 是别的事，不是这一条的任务单
        prs = PR_REF.findall(follow) or (previous_prs if "同一个 PR" in follow else [])
        issues = [n for repo, n in ISSUE_REF.findall(PR_REF.sub("", follow)) if repo.lower() in OWN_REPOS]
        renamed, verdict, previous_prs = SKILL_REF.search(follow), normal_decision(decision), prs
        for start, label in refs:
            key = "%s/%s" % (start, label)
            item = items.setdefault(key, {
                "id": key, "kind": label[0], "title": ITEM_REF.sub("", what).strip() or label, "skill": None, "proposed": day,
                "advice": "", "expect": None, "follows": None, "decision": None, "decided": None, "issues": [], "prs": [],
                "notes": ["历次提案里没找到这一条，只有 decisions.md 第 %d 行" % number]})
            if verdict and not (verdict == item["decision"] and (issues or prs or renamed)):  # 同一个决定、只是补号或补名字的行，不改批复日期
                item["decision"], item["decided"] = verdict, day
            if resumed:
                item["resumed"] = (item.get("resumed") or []) + [day]
            item["issues"] += [n for n in issues if n not in item["issues"]]
            item["prs"] += [n for n in prs if n not in item["prs"]]
            if renamed:
                item["skill"] = renamed.group(1)
    return unparsed


def git_lines(repo, *args):
    try:
        done = subprocess.run(["git", "-C", str(repo)] + list(args), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.splitlines() if done.returncode == 0 else None


def repo_facts(repo):
    """只读本机仓库：主干的提交标题、各分支的最后提交时间。不 fetch，所以主干是本机上次拉到的样子。"""
    main = next((ref for ref in ("origin/main", "main", "HEAD") if git_lines(repo, "rev-parse", "--verify", "--quiet", ref)), None)
    log = git_lines(repo, "log", main, "--format=%cI%x09%s", "-n", "5000") if main else None
    refs = git_lines(repo, "for-each-ref", "--format=%(refname:short)%09%(committerdate:iso-strict)%09%(authordate:iso-strict)", "refs/heads", "refs/remotes")
    if log is None or refs is None:
        return None
    ahead = git_lines(repo, "log", "--branches", "--remotes", "--not", main, "--source", "--format=%S%x09%s", "-n", "3000") or []
    trees, where = [], None
    for line in git_lines(repo, "worktree", "list", "--porcelain") or []:
        if line.startswith("worktree "):
            where = line[len("worktree "):]
        elif line.startswith("branch ") and where:
            trees.append((where, line[len("branch "):].replace("refs/heads/", "", 1)))
    return {"repo": str(repo), "main": main, "log": [tuple(line.split("\t", 1)) for line in log if "\t" in line],
            "ahead": [tuple(line.split("\t", 1)) for line in ahead if "\t" in line], "worktrees": trees,
            "refs": [tuple(line.split("\t")[:2]) for line in refs if "\t" in line],
            "authored": dict((line.split("\t")[0], line.split("\t")[2]) for line in refs if line.count("\t") >= 2)}


def merged_commit(facts, item, more_prs=()):
    """主干上对应这条提案的合并提交（最早的一个）。squash 合并的标题惯例是「……（#任务单） (#合并请求)」；
    标题里没带任务单号的，靠记过的合并请求号、或合并请求列表里认到的号（more_prs）。"""
    patterns = [r"\(#%s\)\s*$" % n for n in list(item["prs"]) + list(more_prs)] + [r"[（(]#%s[）)]" % n for n in item["issues"]]
    hits = [(stamp, subject) for stamp, subject in facts["log"] if any(re.search(p, subject) for p in patterns)]
    return min(hits) if hits else None


def unmerged_branch(facts, item):
    """名字带任务单号、比主干多出提交的分支（最近动过的一个）：做了没交。"""
    best = None
    by_subject = set(re.sub(r"^refs/(?:heads|remotes)/", "", ref) for ref, subject in facts.get("ahead") or ()
                     if any(re.search(r"[（(]#%s[）)]" % n, subject) for n in item["issues"]))
    for name, stamp in facts["refs"]:
        if not any(re.search(BRANCH_OWNER % n, name) for n in item["issues"]) and name not in by_subject:
            continue
        ahead = git_lines(facts["repo"], "rev-list", "--count", "%s..%s" % (facts["main"], name))
        if ahead and ahead[0].strip().isdigit() and int(ahead[0]) > 0 and (best is None or stamp > best[1]):
            best = (name, stamp, int(ahead[0]))
    return best


def started_branch(facts, item):
    """名字带任务单号、还没有提交的分支：有人开了工，第一笔还没提交。"""
    return next((name for name, _ in facts["refs"] if any(re.search(BRANCH_OWNER % n, name) for n in item["issues"])), None)


def worktree_of(facts, branch):
    return next((short_home(path) for path, name in facts.get("worktrees") or () if branch and (name == branch or branch.endswith("/" + name))), None)


def load_listing(path):
    """gh 列表存下来的 [{number, title, …}]，按编号存整行；没给或读不了返回 None。"""
    if not path:
        return None
    try:
        rows = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        return dict((str(row["number"]), row) for row in rows)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def load_open(path):
    """开着的那些：{编号: 标题}。行里没有 state 的（只取了开着的旧取法）都算开着。"""
    rows = load_listing(path)
    return None if rows is None else dict((n, str(row.get("title") or "")) for n, row in rows.items() if str(row.get("state") or "OPEN").upper() == "OPEN")


def prs_of(item, listing, state):
    """合并请求列表里属于这条提案的：记过的号、标题带任务单号、分支名带任务单号，三样认一样。"""
    def mine(number, row):
        if str(row.get("state") or "OPEN").upper() != state:
            return False
        return (number in item["prs"] or any(re.search(r"#%s(?!\d)" % i, str(row.get("title") or "")) for i in item["issues"])
                or any(re.search(BRANCH_OWNER % i, str(row.get("headRefName") or "")) for i in item["issues"]))
    return sorted((n for n, row in (listing or {}).items() if mine(n, row)), key=int)


class Usage(object):
    """上线之后用了几次，两个口径分开数：钩子只记 Claude 里的 Skill 工具调用；周扫描还认斜杠命令和读 SKILL.md。
    钩子只能添调用数，证明不了「没调用」；没调用、没机会、没被纠正这类结论要靠周扫描的清单看全了才成立。"""

    def __init__(self, hook_path, base, extra=None, zone="Asia/Shanghai"):
        self.zone = zone
        self.hook = None
        try:
            self.hook = []
            for line in Path(hook_path).read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                    self.hook.append((str(row["time"]), str(row["skill"])))
                except (ValueError, KeyError, TypeError):
                    continue
        except OSError:
            self.hook = None
        self.scans, self.unknown = [], []  # unknown：清单没有、读不了或对不上的目录，连同目录名里认得出的起止日
        folders = [entry for entry in sorted(base.iterdir()) if OUT_DIR.match(entry.name)] if base.is_dir() else []
        if extra is not None and Path(extra).resolve() not in [folder.resolve() for folder in folders]:
            folders.append(Path(extra))  # 这次的输出目录不在 base 下（--out 指到别处）时，它的清单也要算
        for entry in folders:
            scan = read_scan(entry, zone)
            if scan:
                start, end, where, calls, holes = scan
                self.scans.append((start, end, calls, holes, where))
                continue
            named, span = OUT_DIR.match(entry.name), None
            if not named and not (entry / "sessions.json").exists():
                continue  # --out 指到一个不是「开始_结束」的目录、里面也没有清单：只是个输出位置，不是哪一期
            try:
                if named and date.fromisoformat(named.group(1)) < date.fromisoformat(named.group(2)):
                    span = named.group(1, 2)
            except ValueError:
                pass
            self.unknown.append((entry.name, span))

    def since(self, skill, shipped, until):
        """shipped：合并的时刻（带时区的完整时间）或只有日期。日期一律换到同一个时区再比：清单的窗口用它自己记的时区，
        钩子和 until 用 self.zone。只有日期时，上线当天的调用分不清前后，不算。"""
        moment = _moment(shipped) if len(shipped) > 10 else None

        def after(stamp):
            when = _moment(stamp)
            day = _local_day(when, self.zone) if when else stamp[:10]
            if when and moment:
                return when >= moment and day <= until
            return (_local_day(moment, self.zone) if moment else shipped[:10]) < day <= until

        windows, straddle, gaps, covered, zones = {}, {}, set(), {}, set()
        for start, end, calls, holes, zone in self.scans:  # 同一个窗口重跑过的只算一份
            day = _local_day(moment, zone) if moment else shipped[:10]  # 上线那天，按这份清单自己的时区算
            if end <= day or start > until:
                continue
            if start > day:  # 整期都在上线之后
                windows[start] = max(windows.get(start, 0), calls.get(skill, 0))
            else:  # 这一期跨着上线那天：清单只有整期的次数，分不清上线前后
                straddle[start] = max(straddle.get(start, 0), calls.get(skill, 0))
            gaps.update(holes)
            zones.add(zone)
            covered[start] = (max(covered.get(start, (end, day))[0], end), day)
        day = _local_day(moment, self.zone) if moment else shipped[:10]
        lost = sorted(name for name, span in self.unknown  # 认不出的清单：日子认不出的、可能盖着上线之后的都算缺口。
                      if span is None or (span[1] >= day and span[0] <= _plus(until, 1)))  # 同样起止日另有一份好清单也不抵：不知道它是哪个时区跑的，盖的未必是同一段时间
        if lost:  # 那一期用了没用不知道：不支持「见效」「没机会」
            gaps.add("scan_window_unknown")
        if len(zones) > 1:  # 各期的日期不是同一个时区的，按日期接起来会漏掉中间的空档：当缺口，不支持「见效」「没机会」
            gaps.add("scan_timezones_mixed")
        missing, cursor = [], None
        for start in sorted(covered):  # 上线那天起到最后一期清单，中间哪几段没有清单
            end, day = covered[start]
            cursor = day if cursor is None else cursor
            if start > cursor:
                missing.append("%s 至 %s" % (cursor, _plus(start, -1)))
            cursor = max(cursor, end)
        return {"hook": None if self.hook is None else sum(1 for stamp, name in self.hook if name == skill and after(stamp)),
                "scan": sum(windows.values()), "scan_windows": len(windows), "scan_gaps": sorted(gaps), "scan_missing": missing,
                "scan_straddle": sum(straddle.values()) if straddle else None, "scan_unknown": lost}


def _moment(text):
    try:
        value = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo else None


def _local_day(moment, zone):
    try:
        return moment.astimezone(ZoneInfo(zone)).date().isoformat()
    except (ZoneInfoNotFoundError, ValueError):
        return moment.date().isoformat()


def _days(later, earlier):
    return (date.fromisoformat(str(later)[:10]) - date.fromisoformat(str(earlier)[:10])).days


def _plus(day, days):
    return (date.fromisoformat(str(day)[:10]) + timedelta(days=days)).isoformat()


def place(item, today, facts, open_issues, open_prs, verdicts, successors, prs=None):
    """这条提案现在在哪一站。返回 {stage, group, evidence, next, ...}；group 是 push（卡住，先推）、due（该回量）、
    going（在途，不用催）、closed。"""
    def at(stage, group, evidence, then, **more):
        return dict(more, stage=stage, group=group, evidence=evidence, next=then)

    links = "、".join(["#" + n for n in item["issues"]] + ["PR #" + n for n in item["prs"]]) or "没有登记任务单或合并请求"
    decision = item["decision"]
    landed = prs_of(item, prs, "MERGED") if decision not in (None, "不做", "关闭") else []
    merged = merged_commit(facts, item, landed) if facts is not None and decision not in (None, "不做", "关闭") else None
    if item["id"] in successors and not (decision == "做" and not merged):  # 批过「做」还没上线的，不因为被接续就关账
        return at("已并入 " + successors[item["id"]], "closed", "后来的提案接续了它", "看 " + successors[item["id"]])
    if decision is None:
        waited = _days(today, item["proposed"])  # 不会自己过期：每条提案都要等到常浩回话
        return at("待批", "push", "提出 %d 天，推荐「%s」，还没回话" % (waited, item["advice"] or "—"),
                  "请常浩回复「做 %s」「%s 观察」或「不做 %s」" % (item["id"], item["id"], item["id"]))
    if decision in ("不做", "关闭"):
        return at("已关闭（%s）" % decision, "closed", "%s 定的" % item["decided"], "无")
    if facts is None and decision in ("做", "观察"):
        return at("已批，状态未核对", "push", "读不了本机 my-skills 仓库（%s）" % links, "先修好仓库路径再跑一次 ledger")
    if decision == "观察" and not merged:
        waited = _days(today, item["decided"])
        if waited >= WATCH_LIMIT:
            return at("观察到期", "push", "观察了 %d 天（%s）" % (waited, links),
                      "这期定一个：再出现过就按「可立项」重提并写接续；没再出现就提关闭，连同候选任务单")
        return at("观察中", "going", "观察了 %d 天（%s）" % (waited, links), "同类会话再出现时按「可立项」重提并写接续")
    if merged:
        shipped, history = merged[0][:10], [v for v in verdicts.get(item["id"], []) if v["date"] >= merged[0][:10]]
        more = {"shipped": shipped, "shipped_at": merged[0], "verdicts": history}
        evidence = "%s 合进主干：%s" % (shipped, merged[1] if len(merged[1]) <= 90 else merged[1][:90] + "…")
        if not history:
            due = _plus(shipped, REVIEW_AFTER)
            if today >= due:
                return at("该回量", "due", evidence, "这期第四节给结论", review_due=due, **more)
            return at("上线观察期", "going", evidence, "%s 回量" % due, review_due=due, **more)
        last = history[-1]
        idle = next((n for n, v in enumerate(reversed(history)) if v["verdict"] != "没机会"), len(history))  # 末尾连续几次
        if last["verdict"] == "见效":
            return at("见效", "closed", evidence + "；%s 判见效" % last["date"], "无", **more)
        if last["verdict"] in ("没触发", "被纠正"):
            judged = evidence + "；%s 判%s" % (last["date"], last["verdict"])
            if decision == "观察" and item["decided"] >= last["date"]:  # 问题不在 skill 上，常浩定了等一等再量
                due = _plus(item["decided"], WATCH_LIMIT)
                if today >= due:
                    return at("该回量", "due", judged + "，%s 定了等一等再量" % item["decided"], "这期第四节再给一次结论", review_due=due, **more)
                return at("上线观察期", "going", judged + "，%s 定了等一等再量" % item["decided"], "%s 再回量" % due, review_due=due, **more)
            return at("上线后%s" % last["verdict"], "push", judged,
                      "三选一：提一条改进（E）并写接续；问题不在这个 skill 上的（说明已经写清是 AI 没照做、说明在技能清单里被截断），"
                      "转交后请常浩回「%s 观察」，%d 天后再量；不值得再追的请他回「关闭 %s」" % (item["id"], WATCH_LIMIT, item["id"]), **more)
        if last["verdict"] == "没机会" and idle >= IDLE_STRIKES:
            return at("两次没机会", "push", evidence + "；连续 %d 次回量都没遇到该用它的场景" % idle,
                      "提一条退役（R）：退役、改成只手动调用或并入别的 skill", **more)
        due = _plus(last["date"], REVIEW_AGAIN_IDLE if last["verdict"] == "没机会" else REVIEW_AGAIN_NODATA)
        if today >= due:
            return at("该回量", "due", evidence + "；上次（%s）判%s" % (last["date"], last["verdict"]), "这期第四节再给一次结论", review_due=due, **more)
        return at("上线观察期", "going", evidence + "；上次（%s）判%s" % (last["date"], last["verdict"]), "%s 再回量" % due, review_due=due, **more)
    if landed:  # GitHub 上合了、本机主干还没有：不是没做，也还不算上线（装着的还是旧版）
        when = str(prs[landed[-1]].get("mergedAt") or "")[:10]
        return at("已合并，本机没拉", "push", "合并请求 #%s%s在 GitHub 上已合并，本机主干上还没有这个提交" % (landed[-1], "（%s）" % when if when else " "),
                  "到 my-skills 主目录拉主干、跑 link.sh，再跑一次 ledger；拉完才开始算上线和回量")
    mine = prs_of(item, prs, "OPEN")
    if mine:
        opened = max(str(prs[n].get("createdAt") or "")[:10] for n in mine)
        age = _days(today, opened) if opened else None
        names = "、".join("#" + n for n in mine)
        if age is not None and age >= STALL_UNMERGED:
            return at("待合并", "push", "合并请求 %s 开了 %d 天还没合" % (names, age),
                      "看它卡在审查、检查还是等常浩：开它的会话还在的，催它照工程流程返修、交合并；没人管了的请常浩回「推进 %s」" % item["id"])
        return at("待合并", "going", "合并请求 %s 开着" % names, "开它的会话照工程流程交合并")
    waited = _days(today, item["decided"])
    if not item["issues"]:  # 只记了合并请求号的也算：接着做要靠任务单里的交接，没有任务单就没有授权对象
        return at(UNNUMBERED, "push", "批了 %d 天，决定里没记任务单号%s，总账认不出它做没做" % (
            waited, "（只记了合并请求 %s，它现在不是开着也没合并）" % "、".join("#" + n for n in item["prs"]) if item["prs"] else "和合并请求号"),
                  "补记一行：decide %s 做 --issue <号>；已经上线的把合并请求号也记上（--pr <号>）" % item["id"])
    closed = [n for n in item["issues"] if open_issues is not None and n not in open_issues]
    if closed:  # 先于分支判：合并发生在 GitHub 上、本机主干没拉时，本机分支还在，不能当成「做了没交」再接一遍
        return at("已批，状态未核对", "push", "任务单 %s 不在开着的列表里，但本机主干上没找到对应的合并提交（本机主干可能旧了）" % "、".join("#" + n for n in closed),
                  "到 my-skills 主目录拉一次主干再跑 ledger；拉了还是这样的，任务单是没做完就关的，请常浩回「关闭 %s」或重开任务单" % item["id"])
    branch = unmerged_branch(facts, item)
    if branch:
        idle_days = _days(today, branch[1])
        return at("做了没交", "push" if idle_days >= STALL_UNSHIPPED else "going",
                  "分支 %s 比主干多 %d 个提交，最后一次提交 %s（%d 天前），没有开着的合并请求" % (branch[0], branch[2], branch[1][:10], idle_days),
                  "接着做完：先看任务单 %s 里的交接，变基到最新主干、跑测试和准入、开合并请求" % ("、".join("#" + n for n in item["issues"]) or "（没登记）"),
                  branch=branch[0], worktree=worktree_of(facts, branch[0]),
                  progress=max((facts.get("authored") or {}).get(branch[0], branch[1])[:10], item["decided"]))  # 作者时间：变基不算新进展
    if item["advice"].startswith("观察"):  # 提的时候推荐的是先观察：没到可立项，边界和见效标准没定，不能没人看着就开工
        return at("已批未动", "push", "批了 %d 天（%s），没有分支也没有合并请求；当初的提案推荐的是「观察」" % (waited, links),
                  "不自动开工：请常浩在任务单里定边界和「怎么算见效」，定了回「推进 %s」，不做了回「关闭 %s」" % (item["id"], item["id"]), manual=True)
    opened = started_branch(facts, item)
    if opened:  # 分支开了、一笔都没提交：可能有会话刚开工
        return at("已批未动", "push" if waited >= STALL_UNSTARTED else "going",
                  "批了 %d 天（%s），分支 %s 开了但还没有提交，没有合并请求" % (waited, links, opened),
                  "先看这个分支的 worktree 里有没有人在做，没有再照 references/after-approval.md 第 2 节开工",
                  progress=item["decided"], branch=opened, worktree=worktree_of(facts, opened))
    return at("已批未动", "push" if waited >= STALL_UNSTARTED else "going",
              "批了 %d 天（%s），没有分支也没有合并请求" % (waited, links), "照 references/after-approval.md 第 2 节开工", progress=item["decided"])


def plan_run(rows, find_new=False, verified=True, why="开着的任务单、合并请求或本机仓库没读到", current=None, conflicts=()):
    """这次运行怎么排。之前的提案还有没回话的，这期不出新提案（find_new：用户明说照常找；current：这次复盘窗口的起止日和时区，
    同一个窗口重跑时它自己上一版的提案不算；conflicts：历次目录里编号相撞的窗口，有就认不全之前的提案，一律不出新的）；卡住的已批条目里挑最多 RESUME_MAX 条这次接着做，接过 RESUME_TRIES 次还没有
    新进展的不再自动接。verified：开着的任务单、合并请求和本机仓库都读到了；缺一样就认不准谁真的卡住，这次不自动接。"""
    unanswered = [r["id"] for r in rows if r["stage"] == "待批" and (r["id"].split("/")[0], r.get("proposed"), r.get("zone")) != tuple(current or ())]
    backlog = [r["id"] for r in rows if r.get("decision") == "做" and r["stage"] in BACKLOG_STAGES]
    stuck = [r for r in rows if r["group"] == "push" and r["stage"] in RESUMABLE and r.get("decision") == "做" and not r.get("manual")
             and r.get("issues")]  # 再拦一道：没有任务单号的，不管上面判成哪一站都不接
    resume, spent, shared = [], [], []
    for row in sorted(stuck, key=lambda r: (RESUMABLE.index(r["stage"]), r.get("decided") or "", r["id"])):  # 离交付近的先接
        tries = [day for day in row.get("resumed") or () if day > (row.get("progress") or "")]  # 有了新提交或常浩又说了一次，重新数
        row["resume_tries"] = len(tries)
        if len(tries) >= RESUME_TRIES:
            spent.append(row["id"])
            row["next"] = "自动接了 %d 次（%s）都没有新提交，不再自动接。请常浩看任务单里的交接：回「推进 %s」再接，或「关闭 %s」" % (
                len(tries), "、".join(tries), row["id"], row["id"])
        elif any(other is not row and other["group"] != "closed" and set(other.get("issues") or ()) & set(row.get("issues") or ()) for other in rows):
            twin = next(other["id"] for other in rows if other is not row and other["group"] != "closed" and set(other.get("issues") or ()) & set(row.get("issues") or ()))
            shared.append(row["id"])  # 两条记了同一个任务单号：认不准分支是谁的
            row["next"] = "任务单号和 %s 记重了，认不准是哪一条的，这次不自动接：请常浩看一眼 decisions.md，改对了再接" % twin
        elif len(resume) < RESUME_MAX and verified:
            resume.append(row["id"])
    return {"backlog": backlog, "unanswered": unanswered, "window_conflicts": list(conflicts),
            "hold": bool(conflicts) or (bool(unanswered) and not find_new), "find_new": bool(find_new),
            "resume": resume, "resume_spent": spent,
            "resume_manual": [r["id"] for r in rows if r.get("manual")], "resume_shared": shared,
            "resume_off": None if verified or not stuck else "%s，认不准谁真的卡住，这次不自动接" % why}


def build_ledger(base, repo, today, issues_path=None, prs_path=None, usage_path=DEFAULT_USAGE, scan_dir=None, find_new=False, zone="Asia/Shanghai"):
    base = Path(base).expanduser()
    items, verdicts, conflicts, unknown = read_proposals(base, zone)
    unparsed = read_decisions(base / "decisions.md", items)
    facts, open_issues, open_prs, prs = repo_facts(repo), load_open(issues_path), load_open(prs_path), load_listing(prs_path)
    usage = Usage(Path(usage_path).expanduser(), base, Path(scan_dir).expanduser() if scan_dir else None, zone)
    gaps = []
    if unparsed:
        gaps.append("ledger_decisions_unparsed")
    if conflicts:
        gaps.append("ledger_window_conflict")
    if unknown:
        gaps.append("ledger_window_unknown")
    if open_issues is None:
        gaps.append("ledger_issues_missing")
    if open_prs is None:
        gaps.append("ledger_prs_missing")
    if facts is None:
        gaps.append("ledger_repo_unreadable")
    if usage.hook is None:
        gaps.append("ledger_usage_missing")
    successors = dict((i["follows"], i["id"]) for i in items.values() if i["follows"] and i["follows"] in items)
    rows = []
    for key in sorted(items):
        item = dict(items[key])
        item.update(place(item, today, facts, open_issues, open_prs, verdicts, successors, prs))
        if item.get("shipped"):
            if facts and item["kind"] == "N":  # 新 skill 上线时可能改过名：合并提交标题开头就是 skill 名
                lead = re.match(r"([A-Za-z0-9_\-]+)\s", merged_commit(facts, item)[1])
                if lead and (Path(repo) / "skills" / lead.group(1) / "SKILL.md").is_file():
                    item["skill"] = lead.group(1)
            item["usage"] = usage.since(item["skill"], item.get("shipped_at") or item["shipped"], today) if item["skill"] else None
        rows.append(item)
    readable = facts is not None and open_issues is not None and open_prs is not None
    window = OUT_DIR.match(Path(scan_dir).name) if scan_dir else None
    why = ("开着的任务单、合并请求或本机仓库没读到" if not readable else
           "decisions.md 第 %s 行认不出来（可能是手写的决定）" % "、".join(str(n) for n in unparsed) if unparsed else
           "历次提案目录里有编号相撞的窗口（%s），之前的提案认不全" % "；".join(conflicts) if conflicts else
           "历次目录 %s 的 sessions.json 没有、读不了或对不上，认不出那一期是哪个时区跑的" % "、".join(unknown))
    here = window_zone(scan_dir, zone) if window else None  # 这次的清单也读不了时，谁都不豁免
    plan = plan_run(rows, find_new, verified=readable and not unparsed and not conflicts and not unknown, why=why,
                    current=(window.group(1), window.group(2), here) if here else None, conflicts=conflicts)
    return dict(plan, schema=SCHEMA_VERSION, today=today, base=str(base), repo=str(repo), main=facts["main"] if facts else None,
                gaps=gaps, decisions_unparsed_lines=unparsed, window_unknown=unknown, items=rows,
                push=[r["id"] for r in sorted(rows, key=lambda r: r["stage"] != "待批") if r["group"] == "push"],  # 等常浩回话的排最前
                due=[r["id"] for r in rows if r["group"] == "due"])


def _hold_text(ledger):
    waiting = ledger["unanswered"]
    if ledger.get("window_conflicts"):
        return "历次提案目录里有同一天开始、结束日或时区不同的窗口（%s），编号相撞，总账只认得结束日晚的那份，之前的提案认不全：这期不出新提案，先请常浩把目录理清" % "；".join(ledger["window_conflicts"])
    if ledger["hold"]:
        return "有 %d 条提案还没回话（%s）：这期不出新提案，先请常浩逐条回话（同意、不同意都算）；总账和回量照做" % (len(waiting), "、".join(waiting))
    if waiting:
        return "有 %d 条提案还没回话（%s）；用户说了这次照常找新候选" % (len(waiting), "、".join(waiting))
    return "之前的提案都回过话了：照常找新候选"


def _usage_text(row):
    used = row.get("usage")
    if not used:
        return "不知道对应哪个 skill，没法数"
    hook = "钩子没读到" if used["hook"] is None else "钩子记 %d 次" % used["hook"]
    cross = "；跨着上线那天的一期记了 %d 次，分不清上线前后，不算" % used["scan_straddle"] if used.get("scan_straddle") is not None else ""
    if used.get("scan_unknown"):
        cross += "；%s 的 sessions.json 没有、读不了或对不上，那一期用没用过不知道" % "、".join(used["scan_unknown"])
    if not used["scan_windows"]:
        return "%s；周扫描没有上线后完整一期的清单，这个口径没数据（不是 0 次）%s" % (hook, cross)
    late = "，这几段没有清单：%s" % "、".join(used["scan_missing"]) if used.get("scan_missing") else ""
    holes = "，清单有缺口：%s" % "、".join(used["scan_gaps"]) if used.get("scan_gaps") else ""
    return "%s；周扫描记 %d 次（上线后 %d 期%s%s）%s" % (hook, used["scan"], used["scan_windows"], late, holes, cross)


def render_ledger(ledger):
    rows = ledger["items"]
    pick = lambda group: sorted((r for r in rows if r["group"] == group), key=lambda r: r["stage"] != "待批")  # 等常浩回话的排最前
    name = lambda r: "%s%s" % (r["title"], "（%s）" % r["skill"] if r.get("skill") and r["skill"] not in r["title"] else "")
    lines = ["# skill 进化 · 总账（截至 %s）" % ledger["today"], "",
             "每条提案走到哪一站。状态是现推的：提案和决定来自 `%s`，合没合看本机 my-skills 仓库 `%s` 的提交标题（没有 fetch），"
             "写没写看本机分支，用没用看调用记录。" % (short_home(ledger["base"]), ledger["main"] or "读不了"),
             "- 缺口：%s" % ("、".join(ledger["gaps"]) if ledger["gaps"] else "无"),
             "- 这期出不出新提案：%s。" % _hold_text(ledger)]
    if ledger.get("window_unknown"):
        lines.append("- 历次目录 %s 的 sessions.json 没有、读不了或对不上，认不出那一期是哪个时区跑的：它的提案不算这次窗口的重跑，这次也不自动接着做。" % "、".join(ledger["window_unknown"]))
    lines.append("")
    by_id = dict((r["id"], r) for r in rows)
    lines += ["## 这次接着做的（%d 条，提案写完后照 SKILL.md 第 7 节做）" % len(ledger["resume"]), ""]
    lines += ["- %s %s：%s。任务单 %s%s%s" % (
        key, name(by_id[key]), by_id[key]["stage"], "、".join("#" + n for n in by_id[key]["issues"]) or "没登记",
        "；分支 %s%s" % (by_id[key]["branch"], "（worktree：%s）" % by_id[key]["worktree"] if by_id[key].get("worktree") else "") if by_id[key].get("branch") else "",
        "；之前自动接过 %d 次" % by_id[key]["resume_tries"] if by_id[key].get("resume_tries") else "") for key in ledger["resume"]] or ["无。"]
    if ledger["resume_spent"]:
        lines.append("- 不再自动接、要常浩看的：%s。" % "、".join(ledger["resume_spent"]))
    if ledger["resume_shared"]:
        lines.append("- 任务单号记重了、这次不接的：%s。" % "、".join(ledger["resume_shared"]))
    if ledger["resume_manual"]:
        lines.append("- 不自动开工、等常浩定边界的：%s。" % "、".join(ledger["resume_manual"]))
    if ledger["resume_off"]:
        lines.append("- %s。" % ledger["resume_off"])
    lines += ["", "## 先推进的（%d 条，逐条写进提案第一节）" % len(pick("push")), ""]
    if pick("push"):
        lines += ["| 编号 | 名称 | 在哪一站 | 证据 | 下一步 |", "|---|---|---|---|---|"]
        lines += ["| %s | %s | %s | %s | %s |" % (r["id"], name(r), r["stage"], r["evidence"], r["next"]) for r in pick("push")]
    else:
        lines.append("无。")
    lines += ["", "## 该回量的（%d 条，逐条在提案第四节给结论）" % len(pick("due")), ""]
    if pick("due"):
        lines += ["| 编号 | 名称 | 上线 | 上线后的调用 | 当初写的「怎么算见效」 | 证据 |", "|---|---|---|---|---|---|"]
        lines += ["| %s | %s | %s | %s | %s | %s |" % (r["id"], name(r), r["shipped"], _usage_text(r), r.get("expect") or "当时没写，按「做什么」里的场景判",
                                                 r["evidence"]) for r in pick("due")]
    else:
        lines.append("无。")
    lines += ["", "## 在途，不用催（%d 条）" % len(pick("going")), ""]
    lines += ["- %s %s：%s。%s%s。下一步：%s" % (r["id"], name(r), r["stage"], r["evidence"],
                                            "；" + _usage_text(r) if r.get("shipped") else "", r["next"]) for r in pick("going")] or ["无。"]
    lines += ["", "## 已关闭（%d 条）" % len(pick("closed")), ""]
    lines += ["- %s %s：%s。%s%s" % (r["id"], name(r), r["stage"], r["evidence"], "；" + _usage_text(r) if r.get("shipped") else "")
              for r in pick("closed")] or ["无。"]
    notes = ["- %s：%s" % (r["id"], "；".join(r["notes"])) for r in rows if r.get("notes")]
    if ledger["decisions_unparsed_lines"]:
        notes.append("- decisions.md 第 %s 行认不出是哪条提案，没算进来。" % "、".join(str(n) for n in ledger["decisions_unparsed_lines"]))
    if notes:
        lines += ["", "## 对不上的", ""] + notes
    return "\n".join(lines) + "\n"


def short_home(path):
    home = str(Path.home())
    return "~" + str(path)[len(home):] if str(path).startswith(home + os.sep) else str(path)


def default_repo():
    return SKILLS_DIR.parent


def cmd_ledger(args):
    retro = load_retro()
    try:
        today = date.fromisoformat(args.today).isoformat() if args.today else datetime.now(ZoneInfo(args.timezone)).date().isoformat()
    except (ValueError, ZoneInfoNotFoundError) as error:
        sys.stderr.write("参数错误：%s\n" % error)
        return 2
    ledger = build_ledger(args.base, Path(args.repo).expanduser() if args.repo else default_repo(), today,
                          args.issues, args.prs, args.usage or DEFAULT_USAGE, args.out, args.find_new, args.timezone)
    text = render_ledger(ledger)
    if args.out:
        out = Path(args.out).expanduser()
        repo = retro.inside_git_repo(out if out.exists() else out.parent)
        if repo and not args.allow_in_repo:
            sys.stderr.write("拒绝写入：%s 在 git 仓库 %s 里，结果可能被误提交。换一个目录，或加 --allow-in-repo。\n" % (out, repo))
            return 2
        out.mkdir(parents=True, exist_ok=True)
        retro.write_private(out / "ledger.json", json.dumps(ledger, ensure_ascii=False, indent=2) + "\n")
        retro.write_private(out / "ledger.md", text)
        sys.stdout.write("已写入 %s\n总账 %d 条：先推进的 %d 条（%s），该回量的 %d 条（%s）；缺口：%s\n%s。这次接着做：%s\n" % (
            out, len(ledger["items"]), len(ledger["push"]), "、".join(ledger["push"]) or "无",
            len(ledger["due"]), "、".join(ledger["due"]) or "无", "、".join(ledger["gaps"]) or "无",
            _hold_text(ledger), "、".join(ledger["resume"]) or "无"))
    else:
        sys.stdout.write(text)
    return 3 if ledger["gaps"] else 0


def cmd_decide(args):
    retro = load_retro()
    base = Path(args.base).expanduser()
    if not ITEM_ID.match(args.item):
        sys.stderr.write("编号要写成「窗口开始日/编号」，如 2026-11-16/N1。\n")
        return 2
    items = read_proposals(base)[0]
    if args.item not in items and not args.force:
        sys.stderr.write("历次提案里没有 %s。确认编号；确实要记，加 --force。\n" % args.item)
        return 2
    try:
        day = date.fromisoformat(args.date).isoformat() if args.date else datetime.now(ZoneInfo(args.timezone)).date().isoformat()
    except (ValueError, ZoneInfoNotFoundError) as error:
        sys.stderr.write("参数错误：%s\n" % error)
        return 2
    if args.decision == RESUME_WORD:
        decided = dict((key, dict(value)) for key, value in items.items())
        read_decisions(base / "decisions.md", decided)
        if (decided.get(args.item) or {}).get("decision") != "做":
            sys.stderr.write("%s 在 %s 里没有批过「做」，不能接手。只接常浩批过的；--base 要和这次 ledger 用的是同一个。\n" % (args.item, short_home(base / "decisions.md")))
            return 2
    start, label = args.item.split("/")
    title = items[args.item]["title"] if args.item in items else ""
    follow = ["my-skills#%s" % n for n in args.issue or []] + ["PR #%s" % n for n in args.pr or []]
    follow += ["skill：%s" % args.skill] if args.skill else []
    follow += [NOTE_MARK + args.note.replace("|", "｜").replace("\n", " ")] if args.note else []
    row = "| %s | %s 周 %s %s | %s | %s |\n" % (day, start, label, title.replace("|", "｜"), args.decision, "；".join(follow) or "—")
    path = base / "decisions.md"
    try:
        old = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        old = DECISION_HEADER
    base.mkdir(parents=True, exist_ok=True)
    retro.write_private(path, old + ("" if old.endswith("\n") else "\n") + row)
    sys.stdout.write("已记：%s" % row)
    return 0


# ---------------------------------------------------------------- 查提案


def section_text(text, name):
    start = text.find("\n## " + name)
    if start < 0:
        return ""
    end = text.find("\n## ", start + 1)
    return text[start: end if end >= 0 else len(text)]


def check_ledger(text, ledger):
    """总账里卡住的每一条都要在第一节露面、站名照总账写，该回量的每一条都要在第四节有结论，两个口径都是 0 次的不能判见效。"""
    problems = []
    first, fourth = section_text(text, SECTIONS[0]), section_text(text, SECTIONS[3])
    rows = dict((row["id"], row) for row in ledger.get("items") or ())
    pushed = list(ledger.get("push") or ())
    for key in pushed:
        at = first.find(key)
        if at < 0:
            problems.append("总账里 %s 卡住了（见 ledger.md「先推进的」），提案「## %s」没写到它：写明它卡在哪一站、下一步谁做什么。" % (key, SECTIONS[0]))
            continue
        ends = [first.find(other, at + len(key)) for other in pushed if other != key]  # 这一条写到下一条开头为止
        own, stage = first[at: min([e for e in ends if e >= 0] or [len(first)])], (rows.get(key) or {}).get("stage")
        if stage and stage not in own:
            problems.append("总账里 %s 在「%s」这一站，提案「## %s」里它那一条没写这个站名：照 ledger.md 写，别写成别的状态（写完没交的不是「还没做」）。" % (
                key, stage, SECTIONS[0]))
        if stage == "待批" and "回复" not in own:
            problems.append("总账里 %s 还在等常浩回话，提案「## %s」里它那一条要写清回哪句话：「做 %s」「%s 观察」或「不做 %s」。" % (key, SECTIONS[0], key, key, key))
        if key in (ledger.get("resume_manual") or ()) and "不自动开工" not in own:
            problems.append("总账里 %s 标的是「不自动开工」（当初推荐观察，边界和见效标准没定），提案「## %s」里它那一条要照写，并给常浩「推进」「关闭」两句。" % (key, SECTIONS[0]))
        if key in (ledger.get("resume") or ()) and RESUME_MARK not in own:
            problems.append("总账里 %s 列在「这次接着做的」，提案「## %s」里它那一条要写明「%s」：提案交付后照 SKILL.md 第 7 节接着做，不用等常浩再说一次。" % (
                key, SECTIONS[0], RESUME_MARK))
    if ledger.get("hold"):
        waiting = "、".join(ledger.get("unanswered") or ()) or "历次目录里有编号相撞的窗口，认不全"
        for head in ITEM_HEAD.finditer(text):
            problems.append("第 %d 行 %s：之前的提案还有没回话的（%s），这期不出新提案（见 ledger.md 开头）。删掉这一条，第二、三节写「无」并说明原因；"
                            "等常浩回话的那几条写在第一节最前面。" % (text.count("\n", 0, head.start()) + 1, head.group(1) + head.group(2), waiting))
    judged = dict((found.group(1), found.group(2)) for found in VERDICT_LINE.finditer(fourth))
    for key in ledger.get("due") or ():
        if key not in judged:
            problems.append("总账里 %s 该回量了，提案「## %s」没给结论：写一行「- **%s 名字**：结论。依据」，结论只能是%s之一。" % (
                key, SECTIONS[3], key, "、".join("「%s」" % v for v in VERDICTS)))
            continue
        used = (rows.get(key) or {}).get("usage") or {}
        seen = used.get("scan_windows")  # 上线后完整的清单有几期
        holes = "；".join(part for part in (
            "清单有缺口（%s）" % "、".join(used["scan_gaps"]) if used.get("scan_gaps") else "",
            "这几段没有清单（%s）" % "、".join(used["scan_missing"]) if used.get("scan_missing") else "") if part)
        if key not in rows or judged[key] in ("数据不足", "被纠正"):
            continue  # 「被纠正」是看到了的事，清单不全也成立
        if not seen:
            problems.append("总账里 %s 上线后还没有完整一期的会话清单，提案「## %s」判了「%s」：钩子只记 Claude 里的 Skill 工具调用，单凭它证明不了没调用、没机会；"
                            "判「数据不足」并写明缺什么（确有冲着它的纠正的判「被纠正」）。" % (key, SECTIONS[3], judged[key]))
        elif judged[key] == "见效" and not (used.get("hook") or used.get("scan")):
            problems.append("总账里 %s 上线后没有记到一次调用，提案「## %s」却判了「见效」：没用过的不能判见效，有机会没调用是「没触发」，没遇到场景是「没机会」。" % (
                key, SECTIONS[3]))
        elif judged[key] in ("见效", "没机会") and holes:
            problems.append("总账里 %s 上线后的会话没看全：%s。提案「## %s」却判了「%s」：看不全就说不了「没遇到场景」或「没被纠正」，判「数据不足」并写明缺什么。" % (
                key, holes, SECTIONS[3], judged[key]))
    return problems


def check_proposal(text, known_ids, gaps=(), ledger=None):
    problems = []
    if ledger is not None:
        problems += check_ledger(text, ledger)
    at = [text.find("\n## " + name) for name in SECTIONS]
    missing = [name for name, index in zip(SECTIONS, at) if index < 0]
    if missing:
        problems.append("缺这几节（没有内容也要留着标题、写「无」）：%s。" % "、".join("「## %s」" % m for m in missing))
    elif at != sorted(at):
        problems.append("六个节的顺序不对，应依次是：%s。" % "、".join(SECTIONS))
    for gap in gaps:
        if gap not in text:
            problems.append("取数有缺口 %s，提案开头的「缺口」一行没写到它。" % gap)
    heads = list(ITEM_HEAD.finditer(text))
    if len(heads) > MAX_PROPOSALS:
        problems.append("N、E、R 三类加起来 %d 条，超过上限 %d 条：按「再做一遍的代价 × 出现频率」留最值的，其余写进「筛掉的」。" % (len(heads), MAX_PROPOSALS))
    for head in heads:
        kind, label = head.group(1), head.group(1) + head.group(2)
        following = ANY_HEAD.search(text, head.end())
        block = text[head.end(): following.start() if following else len(text)]
        line = text.count("\n", 0, head.start()) + 1
        values = {}
        for name in FIELDS[kind]:
            values[name] = field_value(block, name)
            if not values[name]:
                problems.append("第 %d 行 %s：缺「%s」，应写成一行「- **%s**：……」。" % (line, label, name, name))
        cited = set(SESSION_ID.findall(values.get("依据") or ""))
        advice = values.get("推荐") or ""
        if kind in "NE" and advice.startswith("做") and not field_value(block, EFFECT_FIELD):
            problems.append("第 %d 行 %s：推荐「做」但缺「%s」，应写成一行「- **%s**：哪类请求算一次该用它的机会；预计多久遇到一次；上线后看到什么算有用」。" % (
                line, label, EFFECT_FIELD, EFFECT_FIELD))
        if kind == "R" and values.get("处置") and not values["处置"].startswith(DISPOSALS):
            problems.append("第 %d 行 %s：「处置」只能以%s开头。" % (line, label, "、".join("「%s」" % d for d in DISPOSALS)))
        if kind != "R" and values.get("依据") and not cited:
            problems.append("第 %d 行 %s：「依据」里没有会话编号，应写出 sessions.md 里的编号（如 H03、H11）。" % (line, label))
        if kind == "N" and values.get("成熟度"):
            level = next((m for m in MATURITY if values["成熟度"].startswith(m)), None)
            if not level:
                problems.append("第 %d 行 %s：「成熟度」只能以「可立项」或「继续观察」开头。" % (line, label))
            elif values.get("推荐") and not any(values["推荐"].startswith(a) for a in ALLOWED_ADVICE[level]):
                problems.append("第 %d 行 %s：成熟度是「%s」，推荐只能以「%s」开头。拿不准够不够立项，成熟度就写「继续观察」。" % (
                    line, label, level, "」或「".join(ALLOWED_ADVICE[level])))
            elif level == "可立项" and len(cited) + (1 if ISSUE_REF.search(values.get("依据") or "") else 0) < 2:
                problems.append("第 %d 行 %s：写了「可立项」，但依据里只有 %d 个会话。至少真做过两次才能立项（my-skills 闸 1），"
                                "应改成「继续观察」，或补上第二个会话编号、之前记过的候选 issue 号（#123）。" % (line, label, len(cited)))
    for found in SESSION_ID.finditer(text):
        if found.group(0) not in known_ids:
            problems.append("第 %d 行：会话编号 %s 在 sessions.json 里没有。" % (text.count("\n", 0, found.start()) + 1, found.group(0)))
    return problems


def cmd_check(args):
    path = Path(args.proposal).expanduser()
    data = Path(args.sessions).expanduser() if args.sessions else path.parent / "sessions.json"
    try:
        text = path.read_text(encoding="utf-8")
        scanned = json.loads(data.read_text(encoding="utf-8"))
        known_ids = set(item["id"] for item in scanned["sessions"])
    except (OSError, ValueError, KeyError) as error:
        sys.stderr.write("读不了：%s\n" % error)
        return 2
    ledger = None
    if not args.no_ledger:
        book = Path(args.ledger).expanduser() if args.ledger else path.parent / "ledger.json"
        try:
            ledger = json.loads(book.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            sys.stderr.write("读不了总账 %s：%s\n先跑 ledger --out <提案所在目录>；这次确实没跑总账的（比如只验合成样例），加 --no-ledger 并在缺口里写明。\n" % (book, error))
            return 2
    gaps = list(scanned.get("gaps") or ()) + list((ledger or {}).get("gaps") or ())
    problems = check_proposal(text, known_ids, gaps, ledger)
    if not problems:
        sys.stdout.write("通过：%d 条提案，六个节齐全，会话编号都对得上%s。\n" % (
            len(ITEM_HEAD.findall(text)),
            "；总账里先推进的 %d 条、该回量的 %d 条都写到了%s" % (
                len(ledger.get("push") or ()), len(ledger.get("due") or ()),
                "，这期不出新提案" if ledger.get("hold") else "") if ledger else "；没对总账"))
        return 0
    sys.stdout.write("\n".join(problems) + "\n")
    return 1


def build_parser():
    parser = argparse.ArgumentParser(description="skill 进化：推总账、记决定、整理会话清单和 skill 使用表、查提案。")
    sub = parser.add_subparsers(dest="command")
    ledger = sub.add_parser("ledger", help="推出每条提案走到哪一站；给 --out 就写 ledger.md 与 ledger.json，不给就打印")
    ledger.add_argument("--base", default="~/skill-evolution", help="历次提案和 decisions.md 所在目录，默认 ~/skill-evolution")
    ledger.add_argument("--repo", help="my-skills 仓库目录，默认本脚本所在的仓库；只读，不 fetch")
    ledger.add_argument("--issues", help="gh issue list --state open --json number,title 存下来的文件")
    ledger.add_argument("--prs", help="gh pr list --state all --limit 300 --json number,title,state,headRefName,createdAt,mergedAt 存下来的文件")
    ledger.add_argument("--usage", help="Claude 的 skill 调用记录，默认 agent-kit 的 skill-usage.jsonl")
    ledger.add_argument("--today", help="按哪一天算，YYYY-MM-DD，默认今天")
    ledger.add_argument("--timezone", default="Asia/Shanghai")
    ledger.add_argument("--out", help="输出目录（和这次的 sessions.json 放一起）")
    ledger.add_argument("--allow-in-repo", action="store_true", help="允许输出到 git 仓库里（默认拒绝）")
    ledger.add_argument("--find-new", action="store_true", help="用户明说这次照常找新候选：之前的提案还有没回话的也照常找")
    ledger.set_defaults(func=cmd_ledger)
    decide = sub.add_parser("decide", help="常浩批复之后，往 decisions.md 追加一行")
    decide.add_argument("item", help="提案编号：窗口开始日/编号，如 2026-11-16/N1")
    decide.add_argument("decision", choices=DECISIONS + (RESUME_WORD,),
                        help="做、观察、不做、关闭（观察到期或不再跟的）；接手：每周运行自己接着做一条已批的之前记一行，不改决定")
    decide.add_argument("--issue", action="append", help="对应的 my-skills 任务单号，可重复")
    decide.add_argument("--pr", action="append", help="对应的合并请求号，可重复")
    decide.add_argument("--skill", help="最终的 skill 名（和提案里的暂定名不一样时）")
    decide.add_argument("--note", help="一句备注")
    decide.add_argument("--date", help="决定的日期，默认今天")
    decide.add_argument("--base", default="~/skill-evolution")
    decide.add_argument("--timezone", default="Asia/Shanghai")
    decide.add_argument("--force", action="store_true", help="历次提案里没有这个编号也记")
    decide.set_defaults(func=cmd_decide)
    scan = sub.add_parser("scan", help="整理时间窗口里的会话清单和 skill 使用表，写 sessions.md 与 sessions.json")
    scan.add_argument("--start", help="开始日期 YYYY-MM-DD（含）。不给 --start 和 --days 时，默认上一个完整自然周（周一到周日）")
    scan.add_argument("--end", help="结束日期 YYYY-MM-DD（不含），默认开始日期后 7 天")
    scan.add_argument("--days", type=int, help="最近几天（含今天），和 --start 二选一")
    scan.add_argument("--timezone", default="Asia/Shanghai", help="IANA 时区，默认 Asia/Shanghai")
    scan.add_argument("--source", choices=("all", "claude", "codex"), default="all")
    scan.add_argument("--project", action="append", help="只看工作目录包含这段文字的会话，可重复，不区分大小写")
    scan.add_argument("--claude-root", action="append", help="Claude Code 会话根目录，默认 ~/.claude/projects")
    scan.add_argument("--codex-root", action="append", help="Codex 会话根目录，默认 ~/.codex/sessions 和 ~/.codex/archived_sessions")
    scan.add_argument("--skills-root", action="append", help="已装 skill 的目录，可重复；默认 my-skills/skills、~/.claude/skills、~/.agents/skills、~/.codex/skills")
    scan.add_argument("--own-skills-root", help="自建 skill 的目录，真实路径在它下面的算自建；默认 my-skills/skills")
    scan.add_argument("--exclude-session", action="append", help="排除的会话 ID（比如正在做复盘的这个会话），可重复")
    scan.add_argument("--out", help="输出目录，默认 ~/skill-evolution/<开始>_<结束>/；已有结果时自动写到 -2、-3")
    scan.add_argument("--allow-in-repo", action="store_true", help="允许输出到 git 仓库里（默认拒绝，防止误提交）")
    scan.set_defaults(func=cmd_scan)
    check = sub.add_parser("check", help="查提案：六个节、缺口、总账里要推进和该回量的、会话编号、必填项、「可立项」的依据、成熟度和推荐、条数上限")
    check.add_argument("proposal", help="提案.md 的路径")
    check.add_argument("--sessions", help="sessions.json 的路径，默认和提案同目录")
    check.add_argument("--ledger", help="ledger.json 的路径，默认和提案同目录")
    check.add_argument("--no-ledger", action="store_true", help="这次没跑总账（只验合成样例时用），不查第一节和第四节有没有写到总账")
    check.set_defaults(func=cmd_check)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
