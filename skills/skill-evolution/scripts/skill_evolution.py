#!/usr/bin/env python3
"""复用 session-retro 取数。历史与提案检查在 weekly.py。"""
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

sys.dont_write_bytecode = True  # 加载 weekly 和 session-retro 前禁用仓库内的字节码缓存
import weekly

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    sys.stderr.write("需要 Python 3.9 及以上\n")
    raise

SCHEMA_VERSION = 4
HERE = Path(__file__).resolve()
SKILLS_DIR = HERE.parents[2]  # my-skills/skills
FIRST_LIMIT, LATER_LIMIT, LATER_MAX, FOOTPRINT_MAX = 240, 90, 20, 6  # 长会话里中途才提的事也要进清单，后续列到 20 条
# 首条不超过这么多字的（「都按推荐」「合并」），看不出会话在做什么：补一句 AI 紧接着的回话
SHORT_FIRST, GIST_LIMIT = 12, 140
# 只发了一句话、开头一样的会话凑够这么多个，多半是同一个派单模板：清单里折成一行
TEMPLATE_PREFIX, TEMPLATE_MIN = 24, 4
COMMAND_NAME = re.compile(r"<command-name>/?([\w:.\-]+)</command-name>")
# 和 scripts/monthly-health.mjs 的 codexHitsInText 同一条规则：Codex 没有「调用 skill」事件，
# 记录工具参数提及路径的线索，同一会话每技能每窗口一次。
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


def known_skills(roots, args, retro, coverage):
    """已装的 skill：名字 -> 自建 skill 的 SKILL.md 真实路径（不是自建的为 None）。自建 = 真实路径在 own_root 下，默认 my-skills/skills。"""
    own_dir = Path(args.own_skills_root or SKILLS_DIR).expanduser().absolute()
    own_root = str(own_dir.resolve())
    locations = {Path(root).expanduser().absolute(): True for root in roots}
    if args.own_skills_root:
        locations.setdefault(own_dir, False)  # 单独指定的归属目录只核可读性，不扩大已装技能范围
    found = {}
    for root, search in locations.items():
        try:
            entries = sorted(root.iterdir())
        except (FileNotFoundError, NotADirectoryError):
            if args.skills_root or (args.own_skills_root and root == own_dir):
                coverage["roots_missing"].append(retro.short_path(root))
            continue
        except OSError:
            coverage.setdefault("dirs_unreadable", []).append(retro.short_path(root))
            continue
        if not search:
            continue
        for entry in entries:
            if not (entry / "SKILL.md").is_file():
                continue
            real = str(entry.resolve())
            own = Path(real) / "SKILL.md" if real.startswith(own_root + os.sep) else None
            found[entry.name] = found.get(entry.name) or own
    return found


# ---------------------------------------------------------------- 认 skill 调用

def skill_calls(retro, source, path, known, opener=None, include=None):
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
            if name in known and name not in seen and (include is None or include(stamp)):
                seen.add(name)
                calls.append({"name": name, "ts": stamp, "line": number, "how": "路径线索，未证实采用"})
    return calls


# ---------------------------------------------------------------- 扫描

class Scan(object):
    def __init__(self, retro, args, start, end, zone, roots):
        self.retro, self.args, self.start, self.end, self.zone = retro, args, start, end, zone
        self.coverage = Counter()
        self.coverage["roots_missing"] = []
        self.known = known_skills(roots, args, retro, self.coverage)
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
                    calls = [] if session.get("subagent") else skill_calls(retro, source, path, self.known, opener, self.in_window)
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
            "first_reply": {"line": reply.line, "text": retro.clip(retro.redact(reply.text), GIST_LIMIT)} if reply and self.in_window(reply.ts) else None,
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
        unused, newer, undated = [], [], []
        for name, own in sorted(self.known.items()):
            if not own or name in self.usage:
                continue
            born = created_at(own)
            (undated if born is None else newer if born >= self.end else unused).append(name)
        coverage = dict(self.coverage)
        # 缺口名单和 session-retro 共用（retro.GAP_KEYS），这里没有来源目录快照，另加扫描时不在的来源目录
        gaps = [k for k in self.retro.GAP_KEYS + ("roots_missing",) if coverage.get(k)]
        return {"schema": SCHEMA_VERSION, "projects": order, "sessions": ordered, "templates": self.templates,
                "usage": usage, "unused_own": unused, "created_unknown": undated, "built_after_window": newer, "coverage": coverage, "gaps": gaps}


def _mark_repeats(self, ordered):
    """标出两种重复，免得把一件事数成几次：同一天首条一字不差的（同一段话发进几个会话）；只发了一句、开头一样的一批
    （同一个派单模板）。隔天再说同一句不标，独立性需另核。"""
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
             "数次数时：标了「和 Hxx 同一天、首条一字不差」的和 Hxx 算同一次（隔天同话不标，需另核是否独立）；折进「同一模板的单句会话」的一批算一个来源，多半是派单，不是本人手做的流程。", "",
             "- 有用户侧记录的会话 %d 个（Claude %d、Codex %d）；没有用户侧记录的 %d 个（派单、定时任务、应用代发）不列，它们的 skill 调用照算。"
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
    lines += ["", "## 三、窗口内未找到调用线索且能核建档时间的自建 skill", "",
              ("、".join("`%s`" % n for n in result["unused_own"]) if result["unused_own"] else "无"), "",
              "建档时间未知，不能判断当时是否已有：" + "、".join("`%s`" % n for n in result["created_unknown"]), "",
              "一周没用不说明该退役，去留看月度体检（`node scripts/monthly-health.mjs --days 30`）。这一节只用来对照「该触发没触发」。", "",
              "窗口结束之后才建的：" + ("、".join("`%s`" % n for n in result["built_after_window"]) if result["built_after_window"] else "无")
              + "。窗口里还没有它，不算没用上；建它之前的会话只能拿来对照它现在的写法。", ""]
    return "\n".join(lines)


def default_out(start_day, end_day):
    base = Path.home() / "skill-evolution" / ("%s_%s" % (start_day.isoformat(), end_day.isoformat()))
    out, number = base, 1
    while out.is_symlink() or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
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
    partial = bool(args.claude_root or args.codex_root or args.project or args.skills_root or
                   args.own_skills_root or args.source != "all")
    args.claude_root, args.codex_root = retro.default_roots(args)
    roots = args.skills_root or [SKILLS_DIR, "~/.claude/skills", "~/.agents/skills", "~/.codex/skills"]
    out = Path(args.out).expanduser() if args.out else default_out(start_day, end_day)
    repo = retro.inside_git_repo(out if out.exists() else out.parent)
    if repo:
        sys.stderr.write("拒绝写入：%s 在 git 仓库 %s 里，结果可能被误提交。换一个目录。\n" % (out, repo))
        return 2
    scan = Scan(retro, args, start, end, zone, roots)
    result = scan.run()
    result["scope"] = "filtered" if partial else ("default-excluding-session" if args.exclude_session else "default")
    result["footprint_scope"]="basename"
    result["usage_basis"] = "工具、斜杠和路径线索。操作者身份、实际采用和质量须另核。工具足迹仅显示文件名，同名不证明同一路径。"
    result["window"] = {"start": start_day.isoformat(), "end_exclusive": end_day.isoformat(), "timezone": args.timezone}
    if out.is_symlink() or (out.exists() and any(out.iterdir())):
        sys.stderr.write("已有材料或链接，换新的空目录。\n")
        return 2
    out.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(out, 0o700)
    def write(name, data):
        with (out / name).open("x", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
    write("index.md", weekly.index(result))
    write("sessions.md", "范围 %s。%s\n\n" % (result["scope"], result["usage_basis"]) + render(result, start_day, end_day))
    # 最后才交出供 check 使用的完整清单。中途退出时下次默认另选空目录。
    import tempfile
    with tempfile.NamedTemporaryFile(mode="w", dir=out, encoding="utf-8") as tmp:
        json.dump(result, tmp, ensure_ascii=False, indent=2)
        tmp.write("\n")
        tmp.flush()
        os.fsync(tmp.fileno())
        os.link(tmp.name, out / "sessions.json")
    cov = result["coverage"]
    sys.stdout.write("已写入 %s\n窗口 %s 至 %s（不含）；有用户侧记录的会话 %d 个（Claude %d、Codex %d），没有用户侧记录的 %d 个；"
                     "skill 线索 %d 条、涉及 %d 个 skill；缺口：%s\n" % (
                         out, start_day, end_day, len(result["sessions"]), cov.get("sessions_claude", 0), cov.get("sessions_codex", 0),
                         cov.get("sessions_without_human", 0), sum(r["calls"] for r in result["usage"]), len(result["usage"]),
                         "、".join(result["gaps"]) or "无"))
    return 3 if result["gaps"] else 0



def build_parser():
    parser = argparse.ArgumentParser(description="周复盘。scan 写本次清单，check --save 写新稿。")
    sub = parser.add_subparsers(dest="command", required=True)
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
    scan.set_defaults(func=cmd_scan)
    weekly.commands(sub)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        sys.stderr.write("未完成，勿推进。%s\n" % error)
        return 2


if __name__ == "__main__":
    sys.exit(main())
