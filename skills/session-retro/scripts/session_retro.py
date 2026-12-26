#!/usr/bin/env python3
"""session-retro：只读扫描本机 Claude Code / Codex 会话记录，用规则抽出复盘信号。

- 只用 Python 标准库，不联网、不调用任何外部服务或模型。
- 只读会话文件，不修改、不复制原始记录；输出只含截断后的片段，并统一脱敏。
- 六个子命令：scan（抽信号）、context（看某条出处的上下文）、match（拿提案草稿对照现有规则）、template（照一次扫描吐一份空提案）、
  check（查提案的写法、出处和原话）、decide（用户定完之后，把每条的结论写回提案）。
兼容 macOS 自带的 Python 3.9。
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time as clock
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

try:
    import compression.zstd as _zstd
except ImportError:  # Python < 3.14
    _zstd = None
_ZSTD_ERRORS = (OSError, EOFError) + ((_zstd.ZstdError,) if _zstd is not None and hasattr(_zstd, "ZstdError") else ())

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover - Python < 3.9
    sys.exit("需要 Python 3.9 或更新版本")

SCHEMA_VERSION = 1
MAX_LINE_BYTES = 8 * 1024 * 1024
TEXT_LIMIT = 300
CONTEXT_LIMIT = 160
HOME = str(Path.home())

# ---------------------------------------------------------------- 脱敏

_R = "[已脱敏]"
REDACTIONS = [
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)", re.S), "[已脱敏:私钥]"),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{8,}"), "[已脱敏:密钥]"),
    (re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_\-]{16,}"), "[已脱敏:密钥]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"), "[已脱敏:GitHub令牌]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "[已脱敏:GitHub令牌]"),
    (re.compile(r"\bglpat-[A-Za-z0-9_\-]{16,}"), "[已脱敏:令牌]"),
    (re.compile(r"\bxox[abposr]-[A-Za-z0-9\-]{10,}"), "[已脱敏:Slack令牌]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[已脱敏:AWS密钥]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), "[已脱敏:Google密钥]"),
    (re.compile(r"\bgk_(?:live|test)_[A-Za-z0-9._\-]{6,}"), "[已脱敏:密钥]"),
    (re.compile(r"\b(?:t|u)-[a-z0-9]{2}[A-Za-z0-9_\-]{30,}"), "[已脱敏:飞书令牌]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{6,}"), "[已脱敏:JWT]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._\-~+/]{12,}=*"), r"\1 " + _R),
    (re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://[^\s:/@]+):[^\s@/]+@"), r"\1:" + _R + "@"),
    (re.compile(r"(?i)([?&](?:token|access_token|refresh_token|key|api_key|apikey|sig|signature|secret|auth|code|password)=)[^&\s#\"']+"), r"\1" + _R),
    (re.compile(r"(?i)\b((?:[a-z0-9]+[_\-])*(?:api[_\-]?key|apikey|secret|token|password|passwd|pwd|access[_\-]?key|private[_\-]?key|client[_\-]?secret|app[_\-]?secret|auth)[\"']?\s*[:=]\s*[\"']?)([^\s\"',;&}]{6,})"), r"\1" + _R),
    (re.compile(r"((?:密码|口令|密钥|令牌|秘钥|验证码)\s*(?:是|为|:|：|=)\s*)\S{4,}"), r"\1" + _R),
    (re.compile(r"\b[\w.+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b"), "[已脱敏:邮箱]"),
    (re.compile(r"(?<![\d])(?:\+?86[\- ]?)?1[3-9]\d{9}(?![\d])"), "[已脱敏:手机号]"),
]
_OPAQUE = re.compile(r"(?<![A-Za-z0-9_\-+])[A-Za-z0-9_\-+]{40,}={0,2}")


def _opaque(match):
    token = match.group(0)
    if re.search(r"[a-z]", token) and re.search(r"[A-Z]", token) and re.search(r"\d", token):
        return "[已脱敏:疑似密钥]"
    return token


def redact(value):
    """递归脱敏：字符串里的密钥、令牌、口令、邮箱、手机号。"""
    if isinstance(value, str):
        for pattern, replacement in REDACTIONS:
            value = pattern.sub(replacement, value)
        return _OPAQUE.sub(_opaque, value)
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        # 出处路径是脚本自己生成的，不脱敏（会话文件名里的长 ID 会被误判成密钥）
        return {key: (item if key in PATH_KEYS else redact(item)) for key, item in value.items()}
    return value


PATH_KEYS = ("file", "rules_files_read")


# ---------------------------------------------------------------- 信号规则

CORRECTION_STRONG = [
    r"不对", r"错了", r"搞错", r"弄错", r"理解错", r"看错", r"重来", r"重新来", r"重做",
    r"我说的是", r"我的意思是", r"不是让你", r"没让你", r"谁让你", r"不是我要的",
    r"不是这个意思", r"别再", r"又错", r"又忘", r"又漏", r"还是不对", r"还是不行", r"还是错",
    r"撤回", r"回滚", r"改回", r"你漏了", r"漏掉了", r"答非所问", r"跑偏", r"擅自",
    r"说了多少次", r"跟你说过", r"我说过", r"前面说过", r"不要自作主张", r"为什么又",
    r"(?i)\bthat'?s (?:wrong|not (?:what|right|it))", r"(?i)\bnot what I (?:asked|wanted|meant)",
    r"(?i)\bI (?:said|told you|meant)\b", r"(?i)\byou (?:missed|forgot|ignored)\b",
    r"(?i)\brevert\b", r"(?i)\bstart over\b",
]
# 弱词只在两种情况下算：出现在句首；或整句很短（≤25 字）且命中「短句也算」那一组。单字「别」「停」只认句首，避免「特别」「不错」误报。
CORRECTION_WEAK = [
    r"不是", r"别", r"不要", r"不用", r"停", r"等等", r"等一下",
    r"(?i)no\b", r"(?i)nope\b", r"(?i)stop\b", r"(?i)don'?t\b", r"(?i)wait\b", r"(?i)actually\b", r"(?i)wrong\b",
]
CORRECTION_WEAK_SHORT = [r"不是这", r"不是那", r"不要这", r"不用了", r"别这样", r"别动", r"(?i)\bdon'?t\b", r"(?i)\bwrong\b"]
DECISION_STRONG = [
    r"定了", r"就按", r"就这么", r"以后都", r"以后一律", r"以后不要", r"以后别", r"以后(?:统一|默认|都用|就用)",
    r"今后", r"一律", r"统一用", r"统一改", r"默认用", r"我决定", r"决定了", r"拍板", r"按这个来",
    r"记住", r"记下来", r"永远不要", r"每次都要", r"(?i)from now on", r"(?i)going forward",
    r"(?i)let'?s go with", r"(?i)\bI(?:'ve)? decided\b",
]
DECISION_WEAK = [r"(?i)\balways\b", r"(?i)\bnever\b", r"就用", r"选\s*[A-Da-d1-4](?![A-Za-z0-9])", r"方案\s*[A-Da-d1-4一二三](?![A-Za-z0-9])"]

_C_STRONG = [re.compile(p) for p in CORRECTION_STRONG]
_C_WEAK = [re.compile(p) for p in CORRECTION_WEAK]
_D_STRONG = [re.compile(p) for p in DECISION_STRONG]
_D_WEAK = [re.compile(p) for p in DECISION_WEAK]
_C_WEAK_SHORT = [re.compile(p) for p in CORRECTION_WEAK_SHORT]
_D_WEAK_SHORT = _D_WEAK
_LEAD_JUNK = re.compile(r"^[\s，。,.!！?？:：;；、\-—~…\"'“”‘’（）()\[\]【】>]+")
WEAK_SHORT_LIMIT = 25

SYSTEM_PREFIXES = (
    "<command-name>", "<command-message>", "<command-args>", "<local-command-stdout>", "<local-command-stderr>",
    "<local-command-caveat>", "<system-reminder>", "<environment_context>", "<user_instructions>",
    "<user_shell_command>", "<task-notification>", "<bash-stdout>", "<bash-stderr>", "<turn_aborted>",
    "caveat: the messages below", "# agents.md instructions", "this session is being continued from a previous conversation",
)
INTERRUPT_RE = re.compile(r"^\[Request interrupted by user")
CLAUDE_REJECT_RE = re.compile(r"(?i)doesn'?t want to (?:proceed|take this action)|tool use was rejected|user rejected|permission (?:was )?denied by (?:the )?user")
CLAUDE_REASON_RE = re.compile(r"(?is)the user said:\s*(.+)$")
CODEX_REJECT_RE = re.compile(r"(?i)rejected by (?:the )?user|denied by (?:the )?user|user (?:rejected|denied|declined)|aborted by (?:the )?user|not approved by (?:the )?user")
STRIP_FOR_MATCH = [
    re.compile(r"```.*?(?:```|$)", re.S),
    re.compile(r"<pasted_content[^>]*>.*?(?:</pasted_content[^>]*>|$)", re.S),
    re.compile(r"<system-reminder>.*?(?:</system-reminder>|$)", re.S),
    re.compile(r"[「“\"‘][^」”\"’\n]{1,20}[」”\"’]"),  # 引号里的短词多是在引用，不是在纠正
]
LONG_MESSAGE = 800
# 「重复」信号：短话 ≤ SHORT_LIMIT 字、出现 ≥ SHORT_MIN 次列出；长消息按空行切段，段落归一化后 ≥ PARA_MIN 字、
# 在 ≥ PASTE_MIN 条消息里出现的列出
SHORT_LIMIT = 20
SHORT_MIN = 5
PARA_MIN = 20
PASTE_MIN = 3
CHANNEL_NAMES = {"input": "输入框", "agent-hud": "驿窗侧栏", "codex": "Codex"}


def _search(patterns, text):
    hits = []
    for pattern in patterns:
        found = pattern.search(text)
        if found:
            hits.append(found.group(0).strip())
    return hits


def classify_user_text(text):
    """返回 (tags, strength, keywords)。tags 里可有「纠正」「决定」。规则偏召回，最终由 agent 判断。"""
    body = text
    for pattern in STRIP_FOR_MATCH:
        body = pattern.sub(" ", body)
    body = body.strip()
    head = _LEAD_JUNK.sub("", body)
    short = len(head) <= WEAK_SHORT_LIMIT
    tags, keywords, strong = [], [], False

    def weak_hits(lead_patterns, short_patterns):
        found = []
        for pattern in lead_patterns:
            lead = pattern.match(head)
            if lead:
                found.append(lead.group(0).strip())
        if short and not found:
            found = _search(short_patterns, head)
        return found

    for tag, strong_patterns, weak_patterns, short_patterns in (
            ("纠正", _C_STRONG, _C_WEAK, _C_WEAK_SHORT), ("决定", _D_STRONG, _D_WEAK, _D_WEAK_SHORT)):
        hits = _search(strong_patterns, body)
        if hits:
            strong = True
        else:
            hits = weak_hits(weak_patterns, short_patterns)
        if hits:
            tags.append(tag)
            keywords.extend(hits)
    strength = "强" if strong else ("弱" if tags else None)
    return tags, strength, list(dict.fromkeys(keywords))


# ---------------------------------------------------------------- 通用工具

def parse_ts(value):
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(seconds, timezone.utc)
    if not isinstance(value, str) or not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    text = re.sub(r"(\.\d{6})\d+", r"\1", text)
    text = re.sub(r"\.(\d{1,5})(?=[+-]|$)", lambda m: "." + m.group(1).ljust(6, "0"), text)
    try:
        result = datetime.fromisoformat(text)
    except ValueError:
        return None
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def short_path(path):
    text = str(path)
    return "~" + text[len(HOME):] if HOME and text.startswith(HOME + os.sep) else text


def clip(text, limit=TEXT_LIMIT, focus=None):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    if focus:
        index = text.find(focus)
        if index > limit - 40:
            head = text[: limit // 2].rstrip()
            start = max(index - limit // 4, len(head))
            return head + " …… " + text[start:start + limit // 2].strip() + " ……"
    return text[:limit].rstrip() + " ……"


def norm_text(text):
    return re.sub(r"[\s\W_]+", "", (text or "").lower())


def flatten_content(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") in ("text", "input_text", "output_text") and isinstance(block.get("text"), str):
                parts.append(block["text"])
            elif isinstance(block, dict) and block.get("type") == "tool_result":
                parts.append(flatten_content(block.get("content")))
        return "\n".join(part for part in parts if part)
    if isinstance(content, dict):
        for key in ("text", "output", "content", "message"):
            if isinstance(content.get(key), str):
                return content[key]
    return ""


def is_system_text(text):
    head = (text or "").lstrip().lower()
    return not head or head.startswith(SYSTEM_PREFIXES)


# 新版 Codex（2026-11 本机实测）不再写 event_msg/user_message，用户的话只能从 role=user 的消息里取，
# 而这类消息里混着大量注入：应用状态、心跳、技能正文、别的 agent 的历史、计划模式的「开始实施」等。
# 整条以这些开头的都不算用户的话。
CODEX_INJECTED_PREFIXES = (
    "<external_codex_apps", "<in-app-browser-context", "<heartbeat", "<skill", "<recommended_plugins",
    "<codex_delegation",
    "the following is the codex agent history", "you are working inside orca", "please implement this plan:",
)
CODEX_HISTORY_LINE = re.compile(r"^\[\d+\]\s+(?:assistant|user|tool|system)\b")
# IDE / 引用对话附带的上下文：前面是文件清单或对话摘录，用户的话在「## My request:」之后
CODEX_CONTEXT_HEADS = ("# files mentioned by the user", "# files pasted by the user", "# context from my ide",
                       "## referenced chatgpt conversation")
CODEX_REQUEST_HEAD = re.compile(r"(?m)^##\s*My request(?: for Codex)?:[ \t]*$")
# 用户回答 agent 提问时，原话包在这个标签里
CODEX_WRAPPED_REPLY = re.compile(
    r"(?s)^<send_user_message_question_reply\b[^>]*>(.*)</send_user_message_question_reply>\s*$")


def codex_user_text(text):
    """从 Codex 的 user 消息里取出用户真正说的话；整条都是注入的返回空串。"""
    t = (text or "").strip()
    wrapped = CODEX_WRAPPED_REPLY.match(t)
    if wrapped:
        t = wrapped.group(1).strip()
    head = t.lower()
    if head.startswith(CODEX_CONTEXT_HEADS):
        parts = CODEX_REQUEST_HEAD.split(t, maxsplit=1)
        return parts[1].strip() if len(parts) == 2 else ""
    if head.startswith(CODEX_INJECTED_PREFIXES) or CODEX_HISTORY_LINE.match(t) or is_system_text(t):
        return ""
    return t


def _command_key(command):
    if isinstance(command, list):
        parts = [str(part) for part in command]
        if len(parts) >= 3 and parts[0].endswith(("bash", "sh", "zsh")) and parts[1] in ("-lc", "-c"):
            command = parts[2]
        else:
            command = " ".join(parts)
    command = str(command or "").strip()
    segments = [seg.strip() for seg in re.split(r"&&|;|\|\|", command) if seg.strip()]
    segments = [seg for seg in segments if not re.match(r"^(?:cd|export|source|set)\b", seg)] or segments
    tokens = []
    for token in (segments[0] if segments else "").split():
        if re.match(r"^[A-Z_][A-Z0-9_]*=", token) or token in ("sudo", "time", "env"):
            continue
        if token.startswith("-"):
            continue
        tokens.append(token.strip("'\""))
        if len(tokens) == 3:
            break
    return " ".join(tokens)[:80]


def tool_key(name, args):
    name = str(name or "tool")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except (ValueError, TypeError):
            args = {"input": args}
    if not isinstance(args, dict):
        args = {}
    command = args.get("command") or args.get("cmd")
    if command:
        return "%s: %s" % (name, _command_key(command))
    for field in ("file_path", "path", "notebook_path"):
        if isinstance(args.get(field), str):
            return "%s: %s" % (name, os.path.basename(args[field].rstrip("/")))
    patch = args.get("input")
    if isinstance(patch, str):
        found = re.search(r"\*\*\* (?:Update|Add|Delete) File: (\S+)", patch)
        if found:
            return "%s: %s" % (name, os.path.basename(found.group(1)))
    return name


@contextlib.contextmanager
def _session_stream(path, coverage, opener=None):
    """以二进制行流打开会话；压缩流读完后检查解压进程是否成功。opener 给了的（open_pinned 固定下来的文件），
    从它读，不再按路径打开；path 只用来认压缩格式、写报错。"""
    path = Path(path)
    if path.suffix != ".zst":
        with (opener() if opener else open(path, "rb")) as stream:
            yield stream
        return
    if _zstd is not None:
        try:
            stream = _zstd.open(opener() if opener else path, "rb")
        except _ZSTD_ERRORS as error:
            raise OSError("无法解压 %s: %s" % (path, error))
        with stream:
            yield stream
        return
    binary = _zstd_binary()
    if not binary:
        coverage["codex_zst_unread"] += 1
        yield None
        return
    if opener:
        with opener() as source:  # 固定下来的文件从标准输入交给 zstd，不再按路径打开
            process = subprocess.Popen([binary, "-dc"], stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    else:
        process = subprocess.Popen([binary, "-dc", "--", str(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        yield process.stdout
        process.stdout.close()
        stderr = process.stderr.read()
        code = process.wait()
        if code:
            raise OSError("zstd 解压失败（退出码 %d）：%s" % (code, stderr.decode("utf-8", "replace")))
    except Exception:
        process.kill()
        process.wait()
        raise
    finally:
        if process.stdout and not process.stdout.closed:
            process.stdout.close()
        if process.stderr:
            process.stderr.close()
        if process.poll() is None:
            process.kill()
            process.wait()


def _zstd_binary():
    """查找 zstd 命令行程序。"""
    binary = shutil.which("zstd")
    if binary:
        return binary
    return next((candidate for candidate in ("/opt/homebrew/bin/zstd", "/usr/local/bin/zstd")
                 if os.path.isfile(candidate) and os.access(candidate, os.X_OK)), None)


def iter_jsonl(path, coverage, skip_hint=None, opener=None):
    with _session_stream(path, coverage, opener) as stream:
        if stream is None:
            return
        number = 0
        lines = iter(stream)
        while True:
            try:
                raw = next(lines)
            except StopIteration:
                break
            except _ZSTD_ERRORS as error:
                raise OSError("无法解压或读取 %s: %s" % (path, error))
            number += 1
            if len(raw) > MAX_LINE_BYTES:
                coverage["oversized_lines_skipped"] += 1
                continue
            if skip_hint and skip_hint(raw):
                continue
            try:
                record = json.loads(raw)
            except (ValueError, UnicodeDecodeError):
                if raw.strip():
                    coverage["malformed_lines"] += 1
                continue
            if isinstance(record, dict):
                yield number, record


class Event(object):
    __slots__ = ("kind", "ts", "line", "text", "tool", "key", "ok", "call_id", "uid", "reason", "fallback", "channel", "labels")

    def __init__(self, kind, ts, line, text="", tool=None, key=None, ok=None, call_id=None, uid=None, reason=None, fallback=False,
                 channel=None, labels=None):
        self.kind, self.ts, self.line, self.text = kind, ts, line, text
        self.tool, self.key, self.ok, self.call_id = tool, key, ok, call_id
        self.uid, self.reason, self.fallback = uid, reason, fallback
        self.channel, self.labels = channel, labels  # channel：用户的话从哪来；labels：wrap_up 给的按钮文字


# ---------------------------------------------------------------- 谁说的话
# 两家都没有公开的格式说明。每个字段从哪看来的、哪些是假设，记在（1.x 的最后一版）
# https://github.com/Natsukashii1997/my-skills/blob/4cec780/skills/session-retro/references/session-formats.md

# 桌面应用会把提醒（关联会话状态、钩子注入等）作为文字块拼在真人消息前后
SYSTEM_REMINDER_BLOCK = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
AGENT_HUD_WRAPPER = re.compile(r"(?s)^The agent-hud plugin sent a message:\n(.*?)\n\nThis is how Claude Code surfaces")
# 驿窗侧栏这一路里不是常浩打的：ChatGPT 回送（审核意见、思维评审回信）、接力出错通知、别的 agent 经驿窗发来的消息
AGENT_HUD_RELAYS = re.compile(r"(?s)^(?:ChatGPT 对「.*?」的|驿窗接力「.*?」出错|\[Agent HUD · 来自 )")


def claude_channel(record):
    """这条 user 记录是不是常浩亲手发的：返回 "input"（桌面输入框）、"agent-hud"（驿窗侧栏）或 None（不是）。

    新版记录用 origin 标来源；没有 origin 的看 turnOrigin（host_synthetic 是应用代发的 side-session 任务和事件，
    sdk 是 claude -p 派单）。两个字段都没有的是旧版记录，按真人处理。
    """
    if record.get("entrypoint") == "sdk-cli":
        return None
    origin = record.get("origin")
    if isinstance(origin, dict):
        kind = origin.get("kind")
        if kind == "human":
            return "input"
        if kind == "plugin" and origin.get("name") == "agent-hud":
            return "agent-hud"
        return None
    if origin is not None:
        return None
    return "input" if record.get("turnOrigin") in (None, "human") else None


def agent_hud_text(record, text):
    prompt = record.get("pluginPrompt")
    if isinstance(prompt, dict) and isinstance(prompt.get("text"), str):
        return prompt["text"].strip()
    wrapped = AGENT_HUD_WRAPPER.match(text)
    return wrapped.group(1).strip() if wrapped else ""


def wrap_up_labels(block):
    """wrap_up 的按钮文字，按给出顺序（第一个是 AI 的推荐）。"""
    data = block.get("input") if isinstance(block.get("input"), dict) else {}
    actions = data.get("actions") if isinstance(data.get("actions"), list) else []
    return [a["label"].strip() for a in actions if isinstance(a, dict) and isinstance(a.get("label"), str) and a["label"].strip()]


# ---------------------------------------------------------------- Claude Code

def parse_claude(path, coverage, opener=None):
    """~/.claude/projects/<编码后的目录>/<会话>.jsonl。"""
    session = {"source": "claude", "path": str(path), "session_id": path.stem, "cwd": None, "events": []}
    events = session["events"]
    calls = {}
    for number, record in iter_jsonl(path, coverage, opener=opener):
        kind = record.get("type")
        if kind not in ("user", "assistant"):
            continue
        if record.get("isSidechain"):
            coverage["sidechain_records_skipped"] += 1
            continue
        if isinstance(record.get("sessionId"), str):
            session["session_id"] = record["sessionId"]
        if isinstance(record.get("cwd"), str) and not session["cwd"]:
            session["cwd"] = record["cwd"]
        stamp = parse_ts(record.get("timestamp"))
        if stamp is None:
            coverage["records_without_timestamp"] += 1
            continue
        message = record.get("message") if isinstance(record.get("message"), dict) else {}
        content = message.get("content")
        uid = record.get("uuid") if isinstance(record.get("uuid"), str) else None
        if kind == "assistant":
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and block.get("text"):
                    events.append(Event("assistant", stamp, number, block["text"]))
                elif block.get("type") == "tool_use":
                    key = tool_key(block.get("name"), block.get("input"))
                    calls[block.get("id")] = (block.get("name"), key)
                    labels = wrap_up_labels(block) if str(block.get("name", "")).endswith("__wrap_up") else None
                    events.append(Event("tool_call", stamp, number, tool=block.get("name"), key=key, call_id=block.get("id"), labels=labels))
            continue
        # user 记录：真人输入，或工具结果
        texts = []
        blocks = content if isinstance(content, list) else ([content] if isinstance(content, str) else [])
        decision = record.get("permissionDecision")
        denied_by_permission = isinstance(decision, dict) and str(decision.get("decision", "")).lower() in ("reject", "rejected", "deny", "denied", "block", "blocked")
        for block in blocks:
            if isinstance(block, str):
                texts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                texts.append(block.get("text") or "")
            elif isinstance(block, dict) and block.get("type") == "tool_result":
                output = flatten_content(block.get("content"))
                name, key = calls.get(block.get("tool_use_id"), (None, None))
                result_meta = record.get("toolUseResult")
                # 只认报错结果开头的拒绝文案，避免把「grep 到 rejected 字样」的普通输出当成被拒
                rejected = bool(block.get("is_error") and CLAUDE_REJECT_RE.search(output[:300])) or denied_by_permission or (
                    isinstance(result_meta, str) and "reject" in result_meta.lower())
                if rejected:
                    reason_match = CLAUDE_REASON_RE.search(output)
                    events.append(Event("rejection", stamp, number, output, tool=name, key=key, call_id=block.get("tool_use_id"),
                                        uid=block.get("tool_use_id"), reason=reason_match.group(1).strip() if reason_match else None))
                elif INTERRUPT_RE.match(output.strip()):
                    events.append(Event("interrupt", stamp, number, output, tool=name, key=key, uid=block.get("tool_use_id")))
                else:
                    events.append(Event("tool_result", stamp, number, output, tool=name, key=key,
                                        ok=not bool(block.get("is_error")), call_id=block.get("tool_use_id"), uid=block.get("tool_use_id")))
        text = "\n".join(t for t in texts if t).strip()
        if not text:
            continue
        if record.get("isMeta") or record.get("isCompactSummary") or record.get("isVisibleInTranscriptOnly"):
            continue
        channel = claude_channel(record)
        if channel == "agent-hud":
            text = agent_hud_text(record, text)
            if not text or AGENT_HUD_RELAYS.match(text):
                coverage["agent_hud_relays_skipped"] += 1
                continue
        else:
            # 先剥掉注入的提醒再判断：首块是提醒的真人消息以前整条被当成系统文字丢掉
            text = SYSTEM_REMINDER_BLOCK.sub("", text).strip()
            if not text:
                continue
        if channel is None:
            if not is_system_text(text) and not INTERRUPT_RE.match(text):
                coverage["non_human_messages_skipped"] += 1
            continue
        if INTERRUPT_RE.match(text):
            events.append(Event("interrupt", stamp, number, text, uid=uid))
        elif not is_system_text(text):
            events.append(Event("user", stamp, number, text, uid=uid, channel=channel))
    return session


# ---------------------------------------------------------------- Codex

CODEX_ITEM_TYPES = {"message", "function_call", "function_call_output", "custom_tool_call",
                    "custom_tool_call_output", "local_shell_call", "reasoning"}


def _codex_skip(raw):
    head = raw[:200]
    return b'"token_count"' in head or b'"type":"reasoning"' in head


def _codex_output(output):
    """返回 (文本, 退出码或 None, success 或 None)。兼容 JSON 包装和纯文本两种写法。"""
    success = None
    if isinstance(output, str):
        stripped = output.strip()
        if stripped.startswith("{"):
            try:
                output = json.loads(stripped)
            except ValueError:
                pass
    if isinstance(output, dict):
        success = output.get("success") if isinstance(output.get("success"), bool) else None
        meta = output.get("metadata") if isinstance(output.get("metadata"), dict) else {}
        code = meta.get("exit_code", output.get("exit_code"))
        text = flatten_content(output.get("output") if "output" in output else output.get("content"))
        return text, code if isinstance(code, int) else None, success
    text = output if isinstance(output, str) else flatten_content(output)
    # 新版 Codex 的 exec 工具（2026-11 本机实测占工具输出的大多数）：首行是脚本本身的结果。
    # 先看它，不让 Output 里内层命令的退出码盖过脚本级结论。
    first = (text or "").lstrip().split("\n", 1)[0]
    if first.startswith("Script failed"):
        return text, None, False
    if first.startswith("Script completed"):
        return text, None, True
    found = re.search(r"(?m)^(?:Exit code:\s*|Process exited with code\s+)(-?\d+)", text or "")
    return text or "", int(found.group(1)) if found else None, success


def parse_codex(path, coverage, opener=None):
    """~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl。"""
    session = {"source": "codex", "path": str(path), "session_id": path.stem, "cwd": None, "events": [], "subagent": False}
    events = session["events"]
    calls, pending, exit_codes = {}, {}, {}
    meta_ts = None
    has_event_user = False
    for number, record in iter_jsonl(path, coverage, _codex_skip, opener):
        kind = record.get("type")
        payload = record.get("payload") if isinstance(record.get("payload"), dict) else None
        if kind == "session_meta" and payload is not None:
            session["session_id"] = payload.get("id") or session["session_id"]
            session["cwd"] = payload.get("cwd") or session["cwd"]
            meta_ts = parse_ts(payload.get("timestamp")) or parse_ts(record.get("timestamp"))
            source = payload.get("source")
            if (isinstance(source, dict) and "subagent" in source) or payload.get("agent_path") not in (None, "/root"):
                session["subagent"] = True
                return session
            # codex exec 是脚本或别的 agent 派单，「用户消息」是派单内容；工具调用照常统计
            session["dispatched"] = payload.get("originator") == "codex_exec" or source == "exec"
            continue
        if number == 1 and payload is None and "id" in record and "type" not in record:  # 旧版首行
            session["session_id"] = record.get("id") or session["session_id"]
            meta_ts = parse_ts(record.get("timestamp"))
            continue
        if kind == "turn_context" and payload is not None:
            if isinstance(payload.get("cwd"), str) and not session["cwd"]:
                session["cwd"] = payload["cwd"]
            continue
        stamp = parse_ts(record.get("timestamp")) or meta_ts
        if stamp is None:
            coverage["records_without_timestamp"] += 1
            continue
        if kind == "event_msg" and payload is not None:
            sub = payload.get("type")
            if sub == "user_message":
                has_event_user = True
                text = codex_user_text(payload.get("message") if isinstance(payload.get("message"), str) else "")
                if text:
                    events.append(Event("user", stamp, number, text, channel="codex"))
            elif sub == "turn_aborted":
                events.append(Event("interrupt", stamp, number, "turn_aborted: %s" % payload.get("reason", "")))
            elif sub == "exec_command_end" and isinstance(payload.get("exit_code"), int):
                exit_codes[payload.get("call_id")] = payload["exit_code"]
            continue
        if kind == "response_item" and payload is not None:
            item = payload
        elif payload is None and kind in CODEX_ITEM_TYPES:  # 旧版：条目直接成行
            item = record
        else:
            continue
        item_type = item.get("type")
        if item_type == "message":
            text = flatten_content(item.get("content")).strip()
            if item.get("role") == "assistant" and text:
                events.append(Event("assistant", stamp, number, text))
            elif item.get("role") == "user":
                text = codex_user_text(text)
                if text:
                    events.append(Event("user", stamp, number, text, fallback=True, channel="codex"))
        elif item_type in ("function_call", "custom_tool_call", "local_shell_call"):
            name = item.get("name") or ("shell" if item_type == "local_shell_call" else "tool")
            args = item.get("arguments") if item_type == "function_call" else (
                item.get("input") if item_type == "custom_tool_call" else (item.get("action") or {}))
            key = tool_key(name, args)
            call_id = item.get("call_id") or item.get("id")
            calls[call_id] = (name, key)
            events.append(Event("tool_call", stamp, number, tool=name, key=key, call_id=call_id))
        elif item_type in ("function_call_output", "custom_tool_call_output"):
            call_id = item.get("call_id")
            name, key = calls.get(call_id, (None, None))
            text, code, success = _codex_output(item.get("output"))
            if len(text) < 400 and CODEX_REJECT_RE.search(text):  # 拒绝回执很短；长输出里出现这些字样多半是普通内容
                events.append(Event("rejection", stamp, number, text, tool=name, key=key, call_id=call_id, uid=call_id))
                continue
            if code is not None:
                ok = code == 0
            elif success is not None:
                ok = success
            elif re.search(r"(?i)^\s*(?:error|failed|fatal)\b|verification failed", text or ""):
                ok = False
            else:
                ok = None
            event = Event("tool_result", stamp, number, text, tool=name, key=key, ok=ok, call_id=call_id, uid=call_id)
            events.append(event)
            if ok is None:
                pending[call_id] = event
    for call_id, event in pending.items():
        if call_id in exit_codes:
            event.ok = exit_codes[call_id] == 0
    if has_event_user:
        session["events"] = [e for e in events if not (e.kind == "user" and e.fallback)]
    if session.get("dispatched"):
        dropped = sum(1 for e in session["events"] if e.kind == "user")
        coverage["dispatch_messages_skipped"] += dropped
        session["events"] = [e for e in session["events"] if e.kind != "user"]
    return session


# ---------------------------------------------------------------- 文件发现

ROLLOUT_DATE = re.compile(r"rollout-(\d{4})-(\d{2})-(\d{2})T")


# 覆盖缺口：有这些的扫描没读全，不能算完整复盘。skill-evolution 共用这份名单（它另加 roots_missing）
GAP_KEYS = ("malformed_lines", "oversized_lines_skipped", "files_unreadable", "records_without_timestamp", "codex_zst_unread",
            "dirs_unreadable")


def _unreadable(coverage, path):
    """列目录出错（读的时候没了、没权限、被换掉）记成缺口：这次没读全，不能当完整复盘。同一个目录只记一次。"""
    listed = coverage.setdefault("dirs_unreadable", [])
    if short_path(Path(path)) not in listed:
        listed.append(short_path(Path(path)))


class Found(tuple):
    """discover 找到的一个文件，拆开是 (来源, 路径)。dir_id 是上一层列出它所在目录时、列目录读到的那个目录的身份
    （设备号、inode）；文件直接在来源根目录下的，用快照记下的根目录身份，没有快照（skill-evolution）的为 None、按路径读。读的时候用 open_pinned。"""

    def __new__(cls, source, path, dir_id=None):
        item = tuple.__new__(cls, (source, path))
        item.dir_id = dir_id
        return item


class DirChanged(Exception):
    """文件所在目录已经不是列出时那个（被删掉、换掉过），这个文件这次不读；已记进 dirs_unreadable。"""


@contextlib.contextmanager
def open_pinned(item, coverage):
    """先把文件所在目录固定下来再从它里面打开文件，给出 opener（每调一次从头读一遍的文件对象），交给 parse_* / iter_jsonl。
    打开目录、核对身份、按目录描述符打开文件，三步都用同一个固定下来的目录，不再经过可变的路径：读之前、读的途中目录被
    换掉（包括换走又换回原来那个），读到的都还是列出时那个目录里的文件；打开时已经被换掉的，身份对不上，记缺口、抛
    DirChanged。打开文件出错照旧抛 OSError（调用方计 files_unreadable）。dir_id 为 None 的按路径读。"""
    dir_id = getattr(item, "dir_id", None)
    if dir_id is None:
        yield None
        return
    folder, name = item[1].parent, item[1].name
    try:
        dir_fd = os.open(str(folder), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        _unreadable(coverage, folder)
        raise DirChanged(str(folder))
    try:
        st = os.fstat(dir_fd)
        if (st.st_dev, st.st_ino) != dir_id:
            _unreadable(coverage, folder)
            raise DirChanged(str(folder))
        file_fd = os.open(name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), dir_fd=dir_fd)
    finally:
        os.close(dir_fd)

    def opener():
        os.lseek(file_fd, 0, os.SEEK_SET)
        return os.fdopen(os.dup(file_fd), "rb")
    try:
        yield opener
    finally:
        os.close(file_fd)


def _list_dir(path, coverage, expect=None):
    """列一层目录，返回 (子目录名, 其余条目名, {子目录名: 身份}, 本目录身份)，都排好序，不跟随链接；列不出返回 None。
    先打开目录、固定下来，核对身份（expect 是上一层列出它时记下的设备号、inode）再列：列出后被删掉、在原路径重建，
    或列的时候被换走又换回，列到的都不会是别的目录。本目录身份取自固定下来的目录描述符，直接放在本目录下的文件用它。
    子目录的身份要两次观测对得上才记（my-skills#191 第 4 轮 MS191-P1-03）：列目录时读到的条目（类型、inode）和随后相对
    固定目录做的 lstat（类型、inode）一致，而且和本目录在同一个设备上。对不上说明两次之间被换过，或者是挂载点（列目录
    读到的 inode 是挂载点下面那个目录的，认不准身份），都记缺口、不进入；设备号和 inode 都取同一次 lstat，不拼接。
    不用 Path.is_dir / os.walk 判断条目类型：它们遇到错误会悄悄当成「不是目录」跳过。这里打开、列目录出错，身份对不上，
    判断类型出错，条目列出后判断前就没了，都记进 dirs_unreadable。"""
    try:
        dir_fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        _unreadable(coverage, path)
        return None
    try:
        st = os.fstat(dir_fd)
        if expect is not None and (st.st_dev, st.st_ino) != expect:
            _unreadable(coverage, path)
            return None
        with os.scandir(dir_fd) as entries:
            entries = list(entries)
        dirs, others, identities = [], [], {}
        for entry in entries:
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                est = os.lstat(entry.name, dir_fd=dir_fd)  # DirEntry.is_dir 遇到 FileNotFoundError 返回 False，这里确认条目还在
            except OSError:
                _unreadable(coverage, Path(path) / entry.name)
                continue
            if is_dir != stat.S_ISDIR(est.st_mode):  # 列出时和 lstat 时类型不同：两次之间被换成了别的东西
                _unreadable(coverage, Path(path) / entry.name)
            elif not is_dir:
                others.append(entry.name)
            elif est.st_ino != entry.inode() or est.st_dev != st.st_dev:  # 被换过，或是挂载点、别的文件系统
                _unreadable(coverage, Path(path) / entry.name)
            else:
                dirs.append(entry.name)
                identities[entry.name] = (est.st_dev, est.st_ino)
        return sorted(dirs), sorted(others), identities, (st.st_dev, st.st_ino)
    except OSError:
        _unreadable(coverage, path)
        return None
    finally:
        os.close(dir_fd)


def discover(args, start, end, coverage):
    """按修改时间和文件名日期剪枝：最后修改早于窗口起点的文件不可能有窗口内事件。
    列目录出的错一律记进 dirs_unreadable（不静默跳过），扫描结果因此是 partial。"""
    start_epoch = start.timestamp()
    found = []
    # 来源根目录的身份：cmd_scan 快照时记下的（args.root_identities），列根目录时一样先固定、核对；没有快照的（skill-evolution）不核
    root_ids = getattr(args, "root_identities", None) or {}
    if args.source in ("all", "claude"):
        for root in args.claude_root:
            root = Path(root).expanduser()
            if not root.is_dir():
                coverage["roots_missing"].append(short_path(root))
                continue
            listed = _list_dir(root, coverage, root_ids.get(str(root)))
            for name in (listed[0] if listed else []):
                project = root / name
                inner = _list_dir(project, coverage, listed[2][name])  # 只取一层，子代理目录不进入
                if inner is None:
                    continue
                for file_name in inner[1]:
                    if file_name.endswith(".jsonl") and not file_name.startswith("."):
                        found.append(Found("claude", project / file_name, listed[2][name]))
    if args.source in ("all", "codex"):
        for root in args.codex_root:
            root = Path(root).expanduser()
            if not root.is_dir():
                coverage["roots_missing"].append(short_path(root))
                continue
            stack = [(root, root_ids.get(str(root)))]  # 先序深度优先，顺序和 os.walk 自顶向下一致
            while stack:
                folder, identity = stack.pop()
                listed = _list_dir(folder, coverage, identity)
                if listed is None:
                    continue
                dirs, names, identities, own = listed
                for name in names:
                    if name.startswith("rollout-") and (name.endswith(".jsonl") or name.endswith(".jsonl.zst")):
                        # 用固定下来的本目录身份：根目录没有快照身份（skill-evolution）时也不退回按路径读（MS191-P2-05）
                        found.append(Found("codex", folder / name, own))
                stack.extend((folder / d, identities[d]) for d in reversed([d for d in dirs if not d.startswith(".")]))
    kept = []
    latest_start_date = (end + timedelta(days=1)).date()
    for item in found:
        source, path = item
        coverage["files_found"] += 1
        try:
            if path.is_symlink():
                coverage["symlinks_skipped"] += 1
                continue
            if path.stat().st_mtime < start_epoch:
                coverage["files_skipped_older_than_window"] += 1
                continue
        except OSError:
            coverage["files_unreadable"] += 1
            continue
        named = ROLLOUT_DATE.search(path.name)
        if named:
            try:
                if date(int(named.group(1)), int(named.group(2)), int(named.group(3))) > latest_start_date:
                    coverage["files_skipped_started_after_window"] += 1
                    continue
            except ValueError:
                pass
        kept.append(item)
    codex_plain = set(str(path) for source, path in kept if source == "codex" and path.name.endswith(".jsonl"))
    selected = []
    for item in kept:
        source, path = item
        if source == "codex" and path.name.endswith(".jsonl.zst") and str(path)[:-4] in codex_plain:
            coverage["codex_zst_duplicates_skipped"] += 1
            continue
        selected.append(item)
    return selected


# ---------------------------------------------------------------- 规则对照

def grams(text):
    lowered = (text or "").lower()
    out = set()
    for run in re.findall(r"[\u4e00-\u9fff]+", lowered):
        out.update(run[i:i + 2] for i in range(len(run) - 1))
    for word in re.findall(r"[a-z0-9_]{3,}", lowered):
        if word not in ("the", "and", "you", "for", "this", "that", "with", "not", "are"):
            out.add(word)
    return out


def load_rule_units(paths, coverage=None, max_files=3000, max_bytes=30 * 1024 * 1024):
    units, used, total = [], [], 0
    files = []
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            files.extend(sorted(p for p in path.rglob("*.md") if not any(part.startswith(".") for part in p.parts[len(path.parts):])))
        elif path.is_file():
            files.append(path)
    for path in files[:max_files]:
        try:
            size = path.stat().st_size
            if total + size > max_bytes:
                break
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        total += size
        used.append(short_path(path))
        block, block_line = [], None

        def flush():
            if block:
                joined = " ".join(block).strip()
                for piece in re.split(r"(?<=[。；!?！？])", joined) if len(joined) > 300 else [joined]:
                    if len(piece.strip()) >= 6:
                        units.append({"file": short_path(path), "line": block_line, "text": piece.strip(), "grams": grams(piece)})
            del block[:]

        for number, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("```"):
                flush()
                continue
            if re.match(r"^(#{1,6}\s|[-*+]\s|\d+[.)]\s|\|)", stripped):
                flush()
            if not block:
                block_line = number
            block.append(stripped)
        flush()
    if coverage is not None:
        coverage["rules_files_read"] = used
    return units


def build_index(units):
    index = defaultdict(list)
    for number, unit in enumerate(units):
        for gram in unit["grams"]:
            index[gram].append(number)
    return index


def match_rules(text, units, index, top=3, threshold=0.35):
    query = grams(text)
    if len(query) < 4:
        return []
    hits = Counter()
    for gram in query:
        for number in index.get(gram, ()):
            hits[number] += 1
    results = []
    for number, count in hits.most_common(top * 4):
        score = count / float(len(query))
        if score >= threshold:
            unit = units[number]
            results.append({"file": unit["file"], "line": unit["line"], "score": round(score, 2),
                            "level": "很可能已有" if score >= 0.6 else "可能相关", "text": clip(unit["text"], 120)})
    results.sort(key=lambda item: -item["score"])
    return results[:top]


def default_rule_paths(cwds):
    paths = [Path.home() / ".claude" / "CLAUDE.md", Path.home() / ".codex" / "AGENTS.md",
             Path.home() / "Documents" / "ChatGPT" / "个人" / "work" / "agent-kit" / "LESSONS.md"]
    for cwd in sorted(c for c in cwds if c):
        base = Path(cwd)
        paths += [base / "CLAUDE.md", base / "AGENTS.md", base / "docs" / "LESSONS.md"]
    return paths


# ---------------------------------------------------------------- 扫描主体

class Scanner(object):
    def __init__(self, args, start, end, zone):
        self.args, self.start, self.end, self.zone = args, start, end, zone
        self.coverage = Counter()
        self.coverage["roots_missing"] = []
        self.user_signals, self.rejections, self.failures = [], [], []
        self.seen_text_time, self.repeat_index = set(), {}
        self.seen_tool_ids = set()
        self.seen_user_uids = set()
        self.short_index, self.paste_index = {}, {}
        self.short_total = Counter()
        self.projects = Counter()
        self.cwds = set()
        projects = [p.lower() for p in (args.project or [])]
        self.project_filter = projects
        self.exclude = set(s.lower() for s in (args.exclude_session or []))
        self.excluded_days = set()  # 被排除的会话在窗口里有消息的日子：这几天的数据没扫全

    def local(self, stamp):
        return stamp.astimezone(self.zone).strftime("%Y-%m-%d %H:%M")

    def cite(self, session, event):
        return {"file": short_path(session["path"]), "line": event.line, "time": self.local(event.ts)}

    def in_window(self, stamp):
        return self.start <= stamp < self.end

    def wanted(self, session):
        if str(session["session_id"]).lower() in self.exclude:
            self.coverage["sessions_excluded"] += 1
            self.excluded_days.update(e.ts.astimezone(self.zone).date().isoformat()
                                      for e in session["events"] if self.in_window(e.ts))
            return False
        if self.project_filter:
            haystack = ((session["cwd"] or "") + " " + Path(session["path"]).parent.name).lower()
            if not any(p in haystack for p in self.project_filter):
                self.coverage["sessions_filtered_by_project"] += 1
                return False
        return True

    def run(self):
        # 开始读文件之前记下：只有这时已经过完的日子，才能保证当天的消息都已写进文件、被这次扫描读到
        self.scan_started_at = datetime.now(self.zone).isoformat(timespec="seconds")
        files = discover(self.args, self.start, self.end, self.coverage)
        started = clock.monotonic()
        for number, item in enumerate(files, 1):
            source, path = item
            if number % 200 == 0:
                sys.stderr.write("已扫描 %d/%d 个文件，用时 %.0f 秒\n" % (number, len(files), clock.monotonic() - started))
            try:
                with open_pinned(item, self.coverage) as opener:
                    session = (parse_claude if source == "claude" else parse_codex)(path, self.coverage, opener)
            except DirChanged:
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
            if not any(self.in_window(e.ts) for e in session["events"]):
                continue
            self.coverage["sessions_in_window_" + source] += 1
            self.projects[session["cwd"] or "(未知目录)"] += 1
            self.cwds.add(session["cwd"])
            self.analyze(session)
        return self.report()

    def analyze(self, session):
        last_assistant, last_user, after_break = "", "", False
        buttons = []
        key_of_call = {}
        streaks = defaultdict(list)
        project = session["cwd"] or "(未知目录)"
        for event in session["events"]:
            inside = self.in_window(event.ts)
            if event.kind == "assistant":
                last_assistant = event.text
                continue
            if event.kind == "tool_call":
                key_of_call[event.call_id] = event.key
                if event.labels is not None:
                    buttons = event.labels
                continue
            if event.kind in ("rejection", "interrupt"):
                after_break = True
                if inside:
                    self.add_rejection(session, event, last_user, project)
                continue
            if event.kind == "tool_result":
                if not inside or event.ok is None:
                    continue
                if event.uid and (session["source"], event.uid) in self.seen_tool_ids:
                    continue
                if event.uid:
                    self.seen_tool_ids.add((session["source"], event.uid))
                key = event.key or key_of_call.get(event.call_id) or (event.tool or "tool")
                if event.ok:
                    self.close_streak(session, project, key, streaks.pop(key, []), resolved=True)
                else:
                    streaks[key].append(event)
                continue
            if event.kind == "user":
                # 分叉、续接的会话会把旧记录连同 uuid 复制进新文件，跨文件只算一次
                duplicate = bool(event.uid) and (session["source"], event.uid) in self.seen_user_uids
                if event.uid:
                    self.seen_user_uids.add((session["source"], event.uid))
                if duplicate:
                    if inside:
                        self.coverage["duplicate_messages_removed"] += 1
                elif inside:
                    self.add_user(session, event, last_assistant, after_break, project)
                    self.add_repeat(session, event, buttons, project)
                last_user, after_break, buttons = event.text, False, []
        for key, failed in streaks.items():
            self.close_streak(session, project, key, failed, resolved=False)

    def add_user(self, session, event, last_assistant, after_break, project):
        tags, strength, keywords = classify_user_text(event.text)
        if not tags:
            return
        normalized = norm_text(event.text)
        stamp_key = (normalized, event.ts.replace(microsecond=0))
        if stamp_key in self.seen_text_time:
            self.coverage["duplicate_messages_removed"] += 1
            return
        self.seen_text_time.add(stamp_key)
        citation = self.cite(session, event)
        if len(normalized) >= 12 and normalized in self.repeat_index:
            first = self.repeat_index[normalized]
            first["repeats"].append(citation)
            self.coverage["repeated_messages_merged"] += 1
            return
        signal = {
            "tags": tags, "strength": strength, "keywords": keywords,
            "text": clip(event.text, focus=keywords[0] if keywords else None),
            "source": session["source"], "channel": event.channel, "project": project, "session": session["session_id"],
            "citation": citation, "prev_assistant": clip(last_assistant, CONTEXT_LIMIT),
            "after_interrupt": after_break, "long_message": len(event.text) > LONG_MESSAGE, "repeats": [],
        }
        if len(normalized) >= 12:
            self.repeat_index[normalized] = signal
        self.user_signals.append(signal)

    def add_repeat(self, session, event, buttons, project):
        """第五类信号「重复」的原料：亲手短话按归一化文本聚类，长消息按段落聚类。"""
        text = event.text.strip()
        key = norm_text(text)
        if not key:
            return
        citation = self.cite(session, event)
        if len(text) <= SHORT_LIMIT:
            hit_button = any(norm_text(label) == key for label in buttons)
            hit_first = bool(buttons) and norm_text(buttons[0]) == key
            self.short_total["messages"] += 1
            self.short_total["equal_button"] += hit_button
            self.short_total["equal_recommended"] += hit_first
            item = self.short_index.setdefault(key, {
                "texts": Counter(), "count": 0, "equal_button": 0, "equal_recommended": 0,
                "channels": Counter(), "sessions": set(), "projects": Counter(), "citations": []})
            item["texts"][text] += 1
            item["count"] += 1
            item["equal_button"] += hit_button
            item["equal_recommended"] += hit_first
            item["channels"][CHANNEL_NAMES.get(event.channel, event.channel or session["source"])] += 1
            item["sessions"].add(session["session_id"])
            item["projects"][_project_name(project)] += 1
            if len(item["citations"]) < 5:
                item["citations"].append(citation)
            return
        seen = set()
        for para in re.split(r"\n\s*\n", text):
            pkey = norm_text(para)
            if len(pkey) < PARA_MIN or pkey in seen:
                continue
            seen.add(pkey)
            item = self.paste_index.setdefault(pkey, {"text": clip(para.strip(), 200), "count": 0, "sessions": set(), "citations": []})
            item["count"] += 1
            item["sessions"].add(session["session_id"])
            if len(item["citations"]) < 5:
                item["citations"].append(citation)

    def repeats(self):
        shorts = []
        for item in self.short_index.values():
            if item["count"] < self.args.short_min:
                continue
            shorts.append({
                "text": item["texts"].most_common(1)[0][0], "variants": [t for t, _ in item["texts"].most_common(5)],
                "count": item["count"], "equal_button": item["equal_button"], "equal_recommended": item["equal_recommended"],
                "channels": dict(item["channels"].most_common()), "sessions": len(item["sessions"]),
                "projects": dict(item["projects"].most_common(5)),
                "project_names": sorted(item["projects"]),  # 完整名单，check 判「按项目拆分」时用
                "citations": item["citations"]})
        shorts.sort(key=lambda x: (-x["count"], x["text"]))
        pastes = [{"text": item["text"], "count": item["count"], "sessions": len(item["sessions"]), "citations": item["citations"]}
                  for item in self.paste_index.values() if item["count"] >= PASTE_MIN]
        pastes.sort(key=lambda x: (-x["count"], x["text"]))
        for prefix, items in (("S", shorts), ("L", pastes)):
            for number, item in enumerate(items, 1):
                item["id"] = "%s%d" % (prefix, number)
        return {"short_limit": SHORT_LIMIT, "short_min": self.args.short_min, "paste_min": PASTE_MIN,
                "short_messages_total": self.short_total["messages"],
                "short_equal_button_total": self.short_total["equal_button"],
                "short_equal_recommended_total": self.short_total["equal_recommended"],
                "short_messages": shorts, "long_paragraphs": pastes}

    def add_rejection(self, session, event, last_user, project):
        uid = (session["source"], event.uid) if event.uid else (session["source"], event.kind, event.ts, event.key)
        if uid in self.seen_tool_ids:
            self.coverage["duplicate_rejections_removed"] += 1
            return
        self.seen_tool_ids.add(uid)
        self.rejections.append({
            "kind": "拒绝" if event.kind == "rejection" else "中断",
            "tool": event.key or event.tool or "", "reason": clip(event.reason or "", 200),
            "source": session["source"], "project": project, "session": session["session_id"],
            "citation": self.cite(session, event), "prev_user": clip(last_user, CONTEXT_LIMIT),
        })

    def close_streak(self, session, project, key, failed, resolved):
        if len(failed) < self.args.min_streak:
            return
        first, last = failed[0], failed[-1]
        error = next((line.strip() for line in (last.text or "").splitlines()
                      if re.search(r"(?i)error|fail|denied|not found|exception|traceback|错误|失败", line)), "")
        self.failures.append({
            "key": key, "count": len(failed), "resolved": resolved,
            "error": clip(error or last.text, 200), "source": session["source"], "project": project,
            "session": session["session_id"], "first": self.cite(session, first), "last": self.cite(session, last),
        })

    def report(self):
        coverage = self.coverage
        rule_paths = list(self.args.rules or [])
        if not self.args.no_default_rules:
            rule_paths = [str(p) for p in default_rule_paths(self.cwds)] + rule_paths
        units = load_rule_units(rule_paths, coverage)
        index = build_index(units)
        for signal in self.user_signals:
            signal["rule_matches"] = match_rules(signal["text"], units, index)
        for item in self.rejections:
            item["rule_matches"] = match_rules(item["reason"], units, index) if item["reason"] else []

        users = self.user_signals
        # 超上限时优先保留强信号和被重复说过的话，之后再按时间排回去
        users.sort(key=lambda s: (0 if s["strength"] == "强" else 1, -len(s["repeats"]), s["citation"]["time"]))
        cap = self.args.max_items
        truncated = {}
        for name, items in (("user_messages", users), ("rejections", self.rejections), ("repeated_failures", self.failures)):
            if len(items) > cap:
                truncated[name] = len(items) - cap
                del items[cap:]
        users.sort(key=lambda s: s["citation"]["time"])
        self.rejections.sort(key=lambda s: s["citation"]["time"])
        self.failures.sort(key=lambda s: s["first"]["time"])
        for prefix, items in (("U", users), ("R", self.rejections), ("F", self.failures)):
            for number, item in enumerate(items, 1):
                item["id"] = "%s%d" % (prefix, number)
        problems = [k for k in GAP_KEYS if coverage.get(k)]
        result = {
            "schema_version": SCHEMA_VERSION,
            "tool": "session-retro",
            "scan_started_at": self.scan_started_at,
            "generated_at": datetime.now(self.zone).isoformat(timespec="seconds"),
            "window": {"timezone": self.zone.key, "start": self.start.astimezone(self.zone).isoformat(),
                       "end_exclusive": self.end.astimezone(self.zone).isoformat()},
            "filters": {"source": self.args.source, "projects": self.args.project or [],
                        "exclude_sessions": self.args.exclude_session or [], "min_streak": self.args.min_streak},
            "coverage": dict((k, v) for k, v in coverage.items()),
            "coverage_status": "partial" if (problems or truncated) else "complete_for_found_files",
            "excluded_days": sorted(self.excluded_days),
            "projects": dict(self.projects.most_common()),
            "truncated": truncated,
            "signals": {"user_messages": users, "rejections": self.rejections, "repeated_failures": self.failures,
                        "repeats": self.repeats()},
        }
        return redact(result)


# ---------------------------------------------------------------- 输出

def _cite_text(citation):
    return "%s:%s（%s）" % (citation["file"], citation["line"], citation["time"])


def _project_name(path):
    return os.path.basename(str(path).rstrip("/")) or str(path)


def render_markdown(result):
    lines = []
    window = result["window"]
    signals = result["signals"]
    cov = result["coverage"]
    lines.append("# 会话复盘信号（规则初筛，未经判断）")
    lines.append("")
    lines.append("- 时间窗口：%s 至 %s（不含），时区 %s" % (window["start"][:16].replace("T", " "), window["end_exclusive"][:16].replace("T", " "), window["timezone"]))
    lines.append("- 覆盖：找到 %d 个会话文件，按时间跳过 %d 个，实际解析 %d 个；窗口内有活动的会话 Claude %d 个、Codex %d 个；状态 %s" % (
        cov.get("files_found", 0), cov.get("files_skipped_older_than_window", 0) + cov.get("files_skipped_started_after_window", 0),
        cov.get("files_scanned", 0), cov.get("sessions_in_window_claude", 0), cov.get("sessions_in_window_codex", 0), result["coverage_status"]))
    gaps = ["%s %s" % (k, v) for k, v in sorted(cov.items()) if k in (
        "malformed_lines", "oversized_lines_skipped", "files_unreadable", "codex_zst_unread", "records_without_timestamp", "subagent_sessions_skipped",
        "sidechain_records_skipped", "duplicate_messages_removed", "repeated_messages_merged", "duplicate_rejections_removed",
        "non_human_messages_skipped", "agent_hud_relays_skipped", "dispatch_messages_skipped") and v]
    if cov.get("roots_absent"):
        gaps.append("来源目录不存在（没纳入）：" + "、".join(cov["roots_absent"]))
    if cov.get("roots_missing"):
        gaps.append("来源目录扫描途中没了：" + "、".join(cov["roots_missing"]))
    if cov.get("dirs_unreadable"):
        gaps.append("目录读不了（途中被删、删后重建或没权限）：" + "、".join(cov["dirs_unreadable"]))
    if cov.get("roots_changed"):
        gaps.append("来源目录扫描途中被换掉：" + "、".join(cov["roots_changed"]))
    if gaps:
        lines.append("- 跳过与去重：" + "；".join(gaps))
    lines.append("- 已对照的规则文件：" + ("、".join(cov.get("rules_files_read", [])) or "无（没找到）"))
    if result["truncated"]:
        lines.append("- 注意：条目超出上限被截断 %s，可缩小窗口或按项目分批" % result["truncated"])
    if result["projects"]:
        lines.append("- 项目：" + "；".join("%s %d 个会话" % (_project_name(k), v) for k, v in list(result["projects"].items())[:15]))
    lines.append("")
    lines.append("## 一、用户原话：纠正 / 决定（%d 条）" % len(signals["user_messages"]))
    lines.append("")
    lines.append("强 = 命中明确词（如「不对」「以后都」）；弱 = 只在句首或短句里命中「不是」「别」等，误报多。")
    lines.append("")
    for item in signals["user_messages"]:
        flags = "/".join(item["tags"]) + "·" + item["strength"]
        extra = []
        if item["repeats"]:
            extra.append("同样的话又说了 %d 次：%s" % (len(item["repeats"]), "；".join(_cite_text(c) for c in item["repeats"][:5])))
        if item["after_interrupt"]:
            extra.append("紧跟在拒绝/中断之后")
        if item.get("long_message"):
            extra.append("长消息（可能是粘贴的材料或任务说明），命中词可能来自引用，需看上下文")
        lines.append("- **%s** [%s] %s · %s · 命中：%s" % (item["id"], flags, item["source"], _project_name(item["project"]), "、".join(item["keywords"])))
        lines.append("  - 原话：「%s」" % item["text"])
        if item["prev_assistant"]:
            lines.append("  - AI 上一句：%s" % item["prev_assistant"])
        lines.append("  - 出处：%s" % _cite_text(item["citation"]))
        for note in extra:
            lines.append("  - %s" % note)
        for match in item.get("rule_matches", []):
            lines.append("  - 现有规则%s（%.2f）：%s:%s「%s」" % (match["level"], match["score"], match["file"], match["line"], match["text"]))
    lines.append("")
    lines.append("## 二、被拒绝或被打断的工具调用（%d 条）" % len(signals["rejections"]))
    lines.append("")
    for item in signals["rejections"]:
        lines.append("- **%s** [%s] %s · %s · %s" % (item["id"], item["kind"], item["source"], _project_name(item["project"]), item["tool"] or "（整轮中断）"))
        if item["reason"]:
            lines.append("  - 用户给的理由：「%s」" % item["reason"])
        if item["prev_user"]:
            lines.append("  - 此前用户的要求：%s" % item["prev_user"])
        lines.append("  - 出处：%s" % _cite_text(item["citation"]))
    lines.append("")
    lines.append("## 三、同一操作连续失败（%d 组）" % len(signals["repeated_failures"]))
    lines.append("")
    for item in signals["repeated_failures"]:
        lines.append("- **%s** %s · %s · `%s` 连续失败 %d 次，%s" % (
            item["id"], item["source"], _project_name(item["project"]), item["key"], item["count"], "之后成功" if item["resolved"] else "窗口内未见成功"))
        lines.append("  - 末次报错：%s" % item["error"])
        lines.append("  - 出处：%s 至 %s" % (_cite_text(item["first"]), _cite_text(item["last"])))
    lines.append("")
    rep = signals.get("repeats") or {}
    shorts, pastes = rep.get("short_messages", []), rep.get("long_paragraphs", [])
    lines.append("## 四、重复（短话 %d 组，长段 %d 段）" % (len(shorts), len(pastes)))
    lines.append("")
    lines.append("只算用户亲手发的话（输入框、驿窗侧栏、Codex 桌面）。短话 ≤ %d 字，归一化（去空白和标点、不分大小写）后出现 ≥ %d 次的列出。"
                 "「等于按钮」= 和 AI 上一轮 wrap_up 给的按钮文字一致，「等于推荐」= 和第一个按钮（AI 的推荐）一致。" % (rep.get("short_limit", SHORT_LIMIT), rep.get("short_min", SHORT_MIN)))
    lines.append("")
    total = rep.get("short_messages_total", 0)
    if total:
        lines.append("- 窗口内短话共 %d 条，等于按钮 %d 条（%.0f%%），等于推荐 %d 条" % (
            total, rep.get("short_equal_button_total", 0), 100.0 * rep.get("short_equal_button_total", 0) / total,
            rep.get("short_equal_recommended_total", 0)))
    for item in shorts:
        channels = "、".join("%s %d" % (k, v) for k, v in item["channels"].items())
        lines.append("- **%s** 「%s」%d 次（%s），等于按钮 %d、等于推荐 %d，%d 个会话" % (
            item["id"], item["text"], item["count"], channels, item["equal_button"], item["equal_recommended"], item["sessions"]))
        if len(item["variants"]) > 1:
            lines.append("  - 写法：" + "、".join("「%s」" % v for v in item["variants"]))
        lines.append("  - 项目：" + "；".join("%s %d" % (k, v) for k, v in item["projects"].items()))
        lines.append("  - 出处（前 %d 条）：%s" % (len(item["citations"]), "；".join(_cite_text(c) for c in item["citations"])))
    lines.append("")
    lines.append("长消息按空行切段，同一段（归一化后 ≥ %d 字）出现在 ≥ %d 条消息里的列出，多半是在会话之间搬运。" % (PARA_MIN, rep.get("paste_min", PASTE_MIN)))
    lines.append("")
    for item in pastes:
        lines.append("- **%s** %d 条消息、%d 个会话：「%s」" % (item["id"], item["count"], item["sessions"], item["text"]))
        lines.append("  - 出处（前 %d 条）：%s" % (len(item["citations"]), "；".join(_cite_text(c) for c in item["citations"])))
    lines.append("")
    return "\n".join(lines)


def inside_git_repo(path):
    current = Path(path).resolve()
    for candidate in [current] + list(current.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def write_private(path, text):
    """整份写进同目录的临时文件，落盘后原子换上：读的人只会看到旧的整份或新的整份，看不到写了一半的。"""
    path = Path(path)
    temp = path.with_name(".%s.tmp-%d" % (path.name, os.getpid()))
    fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(str(temp), str(path))


# 一次扫描的两份结果都换上之后，最后才写这份清单：记下窗口、筛选条件、覆盖状态和两份结果的摘要。
# 「上次复盘以来」只认清单在、而且两份结果和清单里的摘要一致的目录，没写完、写坏、新旧混在一起的都不算。
COMPLETE_NAME = "complete.json"
RESULT_FILES = ("signals.json", "signals.md")


def file_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def scan_filters(source, projects, timezone_name, roots, identities=None):
    """一次复盘的范围身份：来源、项目、时区（定日界）、实际存在的来源目录。身份不同的复盘不能互相接上。
    来源目录连同身份（设备号、inode）一起记：路径一样、目录已经换过的（比如上次扫描写结果时被换掉），下次 --since-last
    也接不上（my-skills#191 第 4 轮 MS191-P1-04）。扫描时传快照取的 identities，不现取；没传的现取。"""
    ids = [[root] + list((identities or {}).get(root) or root_identity(root) or (None, None)) for root in sorted(roots)]
    return {"source": source, "projects": sorted(projects or []), "timezone": timezone_name, "roots": sorted(roots),
            "root_ids": ids}


def default_roots(args):
    """没给 --claude-root / --codex-root 时用本机默认的会话目录。"""
    claude = args.claude_root or [str(Path.home() / ".claude" / "projects")]
    codex = args.codex_root or [str(Path.home() / ".codex" / "sessions"), str(Path.home() / ".codex" / "archived_sessions")]
    return claude, codex


def snapshot_roots(args):
    """这次扫描要读的来源目录快照（按 --source 取），返回 (claude, codex, 身份, 没纳入的来源)。
    一次扫描只取一次：窗口接续、实际读取、完整性清单都用这一份，扫描途中新出现的目录这次不读、也不记进身份，
    留给下一次扫描按「来源目录变了」断开接续。是不是目录和身份（设备号、inode）出自同一次 stat，中间没有空档。
    没纳入的来源每个都有原因：{"absent": 不存在（照常，比如没用过 Codex）, "unreadable": 读不了（这次算缺口）,
    "not_dir": 不是目录或上级是文件（配置错了，扫描直接报错）}。"""
    claude, codex = default_roots(args)
    identities = {}
    skipped = {"absent": [], "unreadable": [], "not_dir": []}

    def pick(roots):
        kept = []
        for root in roots:
            path = str(Path(root).expanduser().resolve())
            try:
                st = os.stat(path)
            except NotADirectoryError:  # 上级路径是文件：路径配置坏了，和来源路径本身是文件一样按配置错误
                skipped["not_dir"].append(path)
                continue
            except FileNotFoundError:
                skipped["absent"].append(path)
                continue
            except OSError:
                skipped["unreadable"].append(path)
                continue
            if not stat.S_ISDIR(st.st_mode):
                skipped["not_dir"].append(path)
                continue
            kept.append(path)
            identities[path] = (st.st_dev, st.st_ino)
        return kept
    return (pick(claude) if args.source in ("all", "claude") else [],
            pick(codex) if args.source in ("all", "codex") else [], identities, skipped)


def root_identity(root):
    """来源目录是不是同一个目录：设备号加 inode。删掉后在原路径重建的，路径一样，这两个数不一样。"""
    try:
        st = os.stat(root)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def write_complete_manifest(out, start_day, end_day, filters, status, scan_started_at, generated_at, excluded_days):
    manifest = {
        "tool": "session-retro",
        "schema_version": SCHEMA_VERSION,
        "window": {"start_day": start_day.isoformat(), "end_day": end_day.isoformat()},
        "filters": filters,
        "coverage_status": status,
        "scan_started_at": scan_started_at,
        "generated_at": generated_at,
        "excluded_days": sorted(excluded_days),
        "files": dict((name, file_digest(out / name)) for name in RESULT_FILES),
    }
    write_private(out / COMPLETE_NAME, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


# ---------------------------------------------------------------- 命令行

RETRO_DIR_PATTERN = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})(.*)$")


def project_suffix(projects):
    return ("_" + re.sub(r"[^\w\-]+", "-", "-".join(projects))) if projects else ""


def read_complete_retro(entry, filters):
    """读一个输出目录的完整性清单。

    返回 None：没写完、和清单对不上、或清单结构不对（这些目录直接跳过，不报错）；
    返回 "mismatch"：写完了，但范围身份（来源、项目、时区、来源目录）和这次不同；
    否则返回 (开始日, 结束日, 覆盖状态, 开始扫描那天, 被排除会话的日子)。
    """
    try:
        with open(str(entry / COMPLETE_NAME), encoding="utf-8") as handle:
            manifest = json.load(handle)
        if not isinstance(manifest, dict) or manifest.get("tool") != "session-retro":
            return None
        files, window = manifest.get("files"), manifest.get("window")
        excluded = manifest.get("excluded_days")
        if not isinstance(files, dict) or not isinstance(window, dict) or not isinstance(excluded, list):
            return None
        if any(files.get(name) != file_digest(entry / name) for name in RESULT_FILES):
            return None
        start_day = date.fromisoformat(window["start_day"])
        end_day = date.fromisoformat(window["end_day"])
        started_day = datetime.fromisoformat(manifest["scan_started_at"]).date()
        excluded_days = set(date.fromisoformat(day) for day in excluded)
        status = manifest.get("coverage_status")
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        return None
    if not status or start_day >= end_day:
        return None
    if manifest.get("filters") != filters:
        return "mismatch"
    return start_day, end_day, status, started_day, excluded_days


def find_retros(retro_dir, suffix, filters):
    """列出以前每次有效复盘的 (开始日, 结束日, 覆盖状态, 开始扫描那天, 被排除会话的日子, 目录)，以及写完了但范围身份
    不同、接不上的目录个数。

    只认写完了的目录（见 COMPLETE_NAME）；目录名的后缀要和这次的项目后缀一致（可带 -2、-3 编号），手工改过名的
    目录（如 baseline-…、…-split-…）不认。
    """
    retro_dir = Path(retro_dir)
    if not retro_dir.is_dir():
        return [], 0
    allowed = re.compile("^" + re.escape(suffix) + r"(?:-\d+)?$")
    found, mismatched = [], 0
    for entry in sorted(retro_dir.iterdir()):
        match = RETRO_DIR_PATTERN.match(entry.name)
        if not match or not entry.is_dir() or not allowed.match(match.group(3)):
            continue
        retro = read_complete_retro(entry, filters)
        if retro == "mismatch":
            mismatched += 1
        elif retro is not None:
            found.append(retro + (entry,))
    return found, mismatched


def _days(start_day, end_day):
    return set(start_day + timedelta(days=n) for n in range((end_day - start_day).days))


def since_last_start(retro_dir, suffix, today, filters):
    """「上次复盘以来」的开始日和一句说明。

    一天算被盖住，要有一次完整复盘的窗口包含它、开始扫描时这天已经过完（开始扫描那天之前），而且那次没有排除这天
    有消息的会话。消息按自带时间分日，一天过完以后不会再有这天的新消息，所以「开始读文件时这天已过完」就说明那天的
    数据都在文件里、被读到了；只看生成（扫描结束）时间不够，跨午夜的扫描会漏掉开始读之后才追加的消息。
    最近 30 天内有效复盘的窗口里，没被盖住的日子从最早的一天重扫；都盖住了，就从完整复盘的最晚结束日接上。
    """
    horizon = today - timedelta(days=30)
    found, mismatched = find_retros(retro_dir, suffix, filters)
    retros = [item for item in found if item[1] > horizon]
    if not retros:
        if mismatched:
            return today - timedelta(days=6), ("找到 %d 次写完的复盘，但来源、项目、时区或来源目录和这次不同（比如新出现了来源目录，或来源目录被删掉重建过），"
                                               "不能接上，用最近 7 天；要补更早的用 --start" % mismatched)
        return today - timedelta(days=6), "没有找到最近 30 天内有效的上次复盘，用最近 7 天"
    covered = set()
    for start_day, end_day, status, started_day, excluded_days, _ in retros:
        if status == "complete_for_found_files":
            covered |= _days(start_day, min(end_day, started_day)) - excluded_days
    open_days = {}
    for start_day, end_day, status, started_day, excluded_days, entry in retros:
        for day in sorted(_days(start_day, end_day) - covered):
            if status != "complete_for_found_files":
                why = "覆盖有缺口"
            elif day in excluded_days:
                why = "排除了这天有消息的会话"
            else:
                why = "开始扫描时这天还没过完"
            open_days.setdefault(day, (why, entry.name))
    open_days = dict((day, value) for day, value in open_days.items() if day <= today)
    if open_days:
        first = min(open_days)
        start = max(first, horizon)
        why, name = open_days[first]
        reason = "上次复盘（%s）%s，%s 起没有被完整复盘盖住，从这天扫" % (name, why, first.isoformat())
        if start != first:
            reason += "（只往回补到 30 天前的 %s）" % start.isoformat()
        return start, reason
    last = max((item for item in retros if item[2] == "complete_for_found_files"), key=lambda item: (item[1], item[0]))
    return min(last[1], today), "从上次复盘（%s）的结束日开始" % last[5].name


def resolve_window(args, zone, roots):
    if getattr(args, "since_last", False) and not args.start:
        today = datetime.now(zone).date()
        start_day, reason = since_last_start(
            Path.home() / "session-retro", project_suffix(args.project), today,
            scan_filters(args.source, args.project, zone.key, roots, getattr(args, "root_identities", None)))
        sys.stderr.write("窗口：%s\n" % reason)
        args.start = start_day.isoformat()
    if args.start:
        start_day = date.fromisoformat(args.start)
        end_day = date.fromisoformat(args.end) if args.end else datetime.now(zone).date() + timedelta(days=1)
    else:
        end_day = datetime.now(zone).date() + timedelta(days=1)
        start_day = end_day - timedelta(days=args.days)
    start = datetime.combine(start_day, time.min, zone).astimezone(timezone.utc)
    end = datetime.combine(end_day, time.min, zone).astimezone(timezone.utc)
    if start >= end:
        raise ValueError("结束日期必须晚于开始日期")
    return start, end, start_day, end_day


def add_rule_args(parser):
    parser.add_argument("--rules", action="append", help="额外对照的规则文件或目录（目录读其中 .md），可重复；例如 Obsidian Vault 的决定目录")
    parser.add_argument("--no-default-rules", action="store_true", help="不读默认规则文件（~/.claude/CLAUDE.md、~/.codex/AGENTS.md、agent-kit/LESSONS.md、各项目 CLAUDE.md/AGENTS.md/docs/LESSONS.md）")


def reserve_out_dir(base):
    """从 base、base-2、base-3……里选第一个还不存在的目录，独占新建它。

    建目录本身是原子的：两个扫描同时跑，只有一个能建成同一个目录，另一个自动换下一个编号。
    已经存在的目录（上次的结果、别的扫描正在写、上次扫描失败留下的空目录）一律跳过，不覆盖也不删。
    """
    base.parent.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        out = base if number == 1 else base.with_name("%s-%d" % (base.name, number))
        number += 1
        try:
            out.mkdir(mode=0o700)
        except FileExistsError:
            continue
        return out


def cmd_scan(args):
    try:
        zone = ZoneInfo(args.timezone)
        # 来源目录在定窗口之前取一次快照，之后只读这几个目录，清单也只记它们（my-skills#182 第 8 轮审查 MS182-P1-05）
        args.claude_root, args.codex_root, identities, skipped = snapshot_roots(args)
        args.root_identities = identities
        roots = args.claude_root + args.codex_root
        if skipped["not_dir"]:
            raise ValueError("来源路径不是目录（或上级路径是文件）：%s" % "、".join(short_path(Path(x)) for x in skipped["not_dir"]))
        start, end, start_day, end_day = resolve_window(args, zone, roots)
        if args.min_streak < 2 or args.max_items < 1 or args.short_min < 1 or (args.days is not None and args.days < 1):
            raise ValueError("--min-streak 至少 2，--max-items、--short-min、--days 至少 1")
    except (ValueError, ZoneInfoNotFoundError) as error:
        sys.stderr.write("参数错误：%s\n" % error)
        return 2
    if args.out:
        out = Path(args.out).expanduser()
        check = out.parent if not out.exists() else out
    else:
        suffix = project_suffix(args.project)
        base = Path.home() / "session-retro" / ("%s_%s%s" % (start_day.isoformat(), end_day.isoformat(), suffix))
        check = base.parent
    # 先查仓库再建目录：拒绝写入时什么都没建，不用回头删
    repo = inside_git_repo(check if check.exists() else check.parent)
    if repo and not args.allow_in_repo:
        sys.stderr.write("拒绝写入：%s 在 git 仓库 %s 里，结果可能被误提交。换一个目录，或加 --allow-in-repo。\n" % (out if args.out else base, repo))
        return 2
    if not args.out:
        # 同一窗口复盘过的目录里有上次的信号和据此写的提案（引用行号），默认不覆盖，另起一个目录；
        # 独占新建目录来预留，两个扫描同时跑也不会选中同一个
        out = reserve_out_dir(base)
        if out != base:
            sys.stderr.write("%s 已存在（上次的扫描结果、别的扫描正在写，或上次扫描没写完），这次写到 %s（要覆盖请用 --out 指定）\n" % (short_path(base), short_path(out)))
    result = Scanner(args, start, end, zone).run()
    changed = [short_path(Path(root)) for root in roots if root_identity(root) != identities[root]]
    if changed:
        result["coverage"]["roots_changed"] = changed
    if skipped["absent"]:
        result["coverage"]["roots_absent"] = [short_path(Path(x)) for x in skipped["absent"]]  # 只说明，不算缺口
    if skipped["unreadable"]:
        result["coverage"].setdefault("dirs_unreadable", []).extend(short_path(Path(x)) for x in skipped["unreadable"])
    if result["coverage"].get("roots_missing") or changed or result["coverage"].get("dirs_unreadable"):
        # 快照里的目录都存在过：读的时候没了，或扫描途中被删掉又在原路径重建（不是同一个目录了），这次没读全
        result["coverage_status"] = "partial"
    out.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(str(out), 0o700)
    except OSError:
        pass
    write_private(out / "signals.json", json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    write_private(out / "signals.md", render_markdown(result))
    write_complete_manifest(out, start_day, end_day, scan_filters(args.source, args.project, zone.key, roots, identities),
                            result["coverage_status"], result["scan_started_at"], result["generated_at"], result["excluded_days"])
    signals = result["signals"]
    sys.stdout.write("已写入 %s\n用户原话 %d 条，拒绝/中断 %d 条，连续失败 %d 组；覆盖状态 %s\n" % (
        short_path(out), len(signals["user_messages"]), len(signals["rejections"]), len(signals["repeated_failures"]), result["coverage_status"]))
    sys.stdout.write("接着读 %s/signals.md\n写提案前先跑 template %s，写完跑 check %s/提案.md\n" % ((short_path(out),) * 3))
    return 3 if result["coverage_status"] == "partial" else 0


def cmd_context(args):
    path = Path(args.file).expanduser()
    coverage = Counter()
    if not path.is_file():
        sys.stderr.write("找不到文件：%s\n" % path)
        return 2
    if path.name.startswith("rollout-"):
        session = parse_codex(path, coverage)
    else:
        session = parse_claude(path, coverage)
    zone = ZoneInfo(args.timezone)
    events = session["events"]
    if coverage.get("codex_zst_unread"):
        sys.stderr.write("这是 Codex 压缩记录，本机既没有 Python 3.14 的 compression.zstd，也没有 zstd 命令，没能读取；可安装 zstd（例如 brew install zstd）。\n")
        return 2
    if not events:
        sys.stdout.write("这个文件里没有可显示的对话。\n")
        return 0
    anchor = next((i for i, e in enumerate(events) if e.line >= args.line), len(events) - 1)
    users = [i for i, e in enumerate(events) if e.kind in ("user", "assistant")]
    before = [i for i in users if i < anchor][-args.before:] if args.before else []
    after = [i for i in users if i > anchor][:args.after] if args.after else []
    lo = min(before + [anchor])
    hi = max(after + [anchor])
    labels = {"user": "用户", "assistant": "AI", "tool_call": "工具调用", "tool_result": "工具结果",
              "rejection": "被拒绝", "interrupt": "被中断"}
    out = []
    for index in range(lo, hi + 1):
        event = events[index]
        mark = " ←" if index == anchor else ""
        if event.kind == "tool_call":
            body = event.key or event.tool or ""
        elif event.kind == "tool_result":
            body = ("成功" if event.ok else "失败" if event.ok is False else "结果未知") + "：" + clip(event.text, 160)
        else:
            body = clip(event.text, args.width)
        out.append("- [%s 行%d %s]%s %s" % (labels.get(event.kind, event.kind), event.line,
                                          event.ts.astimezone(zone).strftime("%m-%d %H:%M"), mark, body))
    header = "# %s 第 %d 行附近（已脱敏）\n\n" % (short_path(path), args.line)
    sys.stdout.write(header + redact("\n".join(out)) + "\n")
    return 0


def cmd_match(args):
    texts = list(args.text or [])
    if args.file:
        content = Path(args.file).expanduser().read_text(encoding="utf-8")
        texts += [line.strip() for line in content.splitlines() if line.strip()]
    if not texts:
        sys.stderr.write("请用 --text 或 --file 给出要对照的提案文字\n")
        return 2
    paths = list(args.rules or [])
    if not args.no_default_rules:
        paths = [str(p) for p in default_rule_paths(set(args.project_dir or []))] + paths
    coverage = {}
    units = load_rule_units(paths, coverage)
    index = build_index(units)
    out = {"rules_files_read": coverage.get("rules_files_read", []), "results": []}
    for text in texts:
        out["results"].append({"text": text, "matches": match_rules(text, units, index, top=args.top, threshold=args.threshold)})
    sys.stdout.write(json.dumps(redact(out), ensure_ascii=False, indent=2) + "\n")
    return 0


SPLIT_PART = re.compile(r"(输入框|驿窗侧栏|Codex)\s*(\d+)")
SPLIT_ITEM = re.compile(r"(输入框|驿窗侧栏|Codex)\s*(\d+)\s*次?")


SPLIT_LIKE = re.compile(r"([^\d\s（）()]+?)\s*(\d+)\s*次?")
STAT_LABELS = ("等于按钮", "等于推荐")  # 统计说明，不是来源；只认这两个确切的词


def parse_split(paren, item=None):
    """括号里的来源拆分 → ({来源: 次数}, 问题)。不是拆分的说明（「（20 次等于推荐）」）返回 (None, None)。

    有三个合法来源名之一的，逐项解析，重复、认不出的都报。一个合法来源都没有时，只有同时满足这几条才当成写错的拆分：
    每一项都是「叫法 + 数字」、数字加起来正好等于这一组的全窗口次数、至少一个叫法既不是这一组出现过的项目名
    （完整名单 project_names）、也不是「等于按钮」「等于推荐」这两个统计说明（「（侧栏 5）」「（ChatGPT 3、网页端 2）」）；
    按项目拆的、和次数对不上的说明都不报。"""
    if not paren:
        return None, None
    parts = [x.strip() for x in re.split(r"[、，,；;]", paren.strip("（）() ")) if x.strip()]
    if not SPLIT_PART.search(paren):
        labels = [SPLIT_LIKE.fullmatch(x) for x in parts]
        if item and parts and all(labels) and sum(int(m.group(2)) for m in labels) == item["count"]:
            names = item.get("project_names")
            if names is None:  # 旧版 signals 只存了前 5 个项目，名单可能不全，不据此判
                names = list(item.get("projects", {}))
                if len(names) >= 5:
                    return None, None
            # 「等于按钮 2、等于推荐 3」是统计说明，不是来源；「等于浏览器」这类照样报
            if any(m.group(1) not in names and m.group(1) not in STAT_LABELS for m in labels):
                return None, "来源拆分里有认不出的来源「%s」" % "、".join(parts)
        return None, None
    got = {}
    for part in parts:
        m = SPLIT_ITEM.fullmatch(part)
        if not m:
            return None, "来源拆分里有认不出的部分「%s」" % part
        if m.group(1) in got:
            return None, "来源拆分里「%s」写了两次" % m.group(1)
        got[m.group(1)] = int(m.group(2))
    return got, None


def check_proposal(text, shorts):
    """查提案里 S 组的全窗口次数有没有带来源拆分：每组第一次写到全窗口次数的地方要带，带了的要和 signals 一致。
    只认「名字」紧跟次数的写法（中间只许空格、冒号、「共」）；次数和全窗口数不同的（分段次数、写错的总数）不查。"""
    problems, seen, strict, named = [], [], [], []
    for item in shorts:
        names = [item["text"]] + [v for v in item.get("variants", []) if v != item["text"]]
        alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        # 名字和次数之间只许空格、冒号和「共 / 合计」；数字（或「次」）后面要紧跟空白、标点、括号或行尾，
        # 「5 个会话」「5 条消息」「5 %」「5次以上」「5次/周」这类别的计量不是全窗口次数
        edge = "(?=[ \\t]|[（(，,、。；;:：|)）\\]\n]|$)"
        tail = "(?:共|合计|总共)?\\s*(\\d+)(?:\\s*次%s|(?=\\s*(?:[（(，,、。；;|)）\\]\n]|$)))\\s*([（(][^）)\n]*[）)])?" % edge
        quoted = re.compile("[「“\"『](?:%s)[」”\"』][ \\t：:]{0,2}" % alt + tail)
        bare = re.compile("(?<![\\w\u4e00-\u9fff])(?:%s)[ \\t：:]{0,2}" % alt + tail)  # 「合并 40」这种不加引号的写法
        # 每处写到次数的地方记成（位置、次数、括号），位置取数字处
        strict.append([(m.start(1), int(m.group(1)), m.group(2)) for m in list(quoted.finditer(text)) + list(bare.finditer(text))])
        named.append(re.compile("[「“\"『](?:%s)[」”\"』]" % alt))
    # 隔开写的次数：紧跟写法认过的位置不再分；只有一组认领的归它，几组都认领的只归和它在同一分句（中间没有逗号、顿号）
    # 的那一组，还分不出来就谁也不归，宁可少查也不错报
    taken = set(h[0] for hits in strict for h in hits)
    claims = {}
    for index, item in enumerate(shorts):
        for pos, count, paren, same_clause in loose_counts(text, named[index], item["count"], taken):
            claims.setdefault(pos, []).append((same_clause, index, (pos, count, paren)))
    loose = [[] for _ in shorts]
    for cands in claims.values():
        near = [c for c in cands if c[0]]
        winners = near if near else cands
        if len(winners) == 1:
            loose[winners[0][1]].append(winners[0][2])
    for index, item in enumerate(shorts):
        hits = sorted(strict[index] + loose[index])
        if not hits:
            continue
        seen.append(item["id"])
        full = [h for h in hits if h[1] == item["count"]]
        canon = "「%s」%d 次（%s）" % (item["text"], item["count"], "、".join("%s %d" % (k, v) for k, v in item["channels"].items()))
        line_of = lambda pos: text.count("\n", 0, pos) + 1
        if not full:
            continue  # 只提到、没写全窗口次数（比如只写分段次数），不强求
        first = full[0]
        if parse_split(first[2], item) == (None, None):  # 「（20 次等于推荐）」这种括号不算拆分
            problems.append({"id": item["id"], "line": line_of(first[0]), "problem": "第一次写全窗口次数没带来源拆分", "expected": canon})
        for pos, _, paren in full:
            got, problem = parse_split(paren, item)
            if problem:
                problems.append({"id": item["id"], "line": line_of(pos), "problem": problem, "expected": canon})
            elif got is not None and got != item["channels"]:
                problems.append({"id": item["id"], "line": line_of(pos), "problem": "来源拆分和 signals 对不上：%s" % paren, "expected": canon})
    return seen, problems


LOOSE_SPAN = 25  # 名字和次数隔开写时，两者之间最多隔几个字
SENTENCE_ENDS = "。！？；;!?\n"
# 句子边界只在这里定义一次：上面这些字符，加上后面跟空白或在行尾的英文句点。「a.md」里的点、常见英文缩写
# （e.g.、i.e.、etc.、vs.、U.S.、p.m. 等，不分大小写，前面可以紧贴汉字）末尾的点不算。
# 缩写正好在句末时：中文行文句末用「。」「；」或换行，这些照样是边界（「…etc.。」）；缩写后面什么标点都没有、直接接
# 下一句的，并成一句，宁可让隔开写的次数多看几个字（最多 LOOSE_SPAN），不把缩写里的点当句尾拆错
ABBREVIATIONS = ("e.g", "i.e", "etc", "vs", "cf", "mr", "mrs", "ms", "dr", "no", "prof", "jr", "sr", "st",
                 "u.s", "u.k", "a.m", "p.m", "approx", "fig", "inc", "ltd")
SENTENCE_BREAK = re.compile("[%s]|%s\\.(?=\\s|$)" % (
    re.escape(SENTENCE_ENDS), "".join("(?<!(?<![A-Za-z])(?i:%s))" % re.escape(a) for a in ABBREVIATIONS)))
CLAUSE_ENDS = "，,、"
QUOTES = "「」“”『』\""  # 和 check_proposal 里名字两边认的引号一致：不跨过别的带引号的名字
# S / L 编号：前后不能是英文字母、数字、下划线，可以紧贴汉字（「编号S1」「S3次」），不用 \b（汉字也算单词字符）
_GROUP_ID = "(?<![A-Za-z0-9_])%s\\d+(?![A-Za-z0-9_])"
S_ID, L_ID, ANY_ID = (re.compile(_GROUP_ID % x) for x in ("S", "L", "[SL]"))


def loose_counts(text, quoted_name, count, taken):
    """对话回复常把名字和次数隔开写：「你回「合并」放行，共 40 次」「40 次替 AI 回「合并」」。
    在同一句里（不跨句号、分号、换行，也不跨别的带引号的名字）找「N 次」，只收 N 等于这一组全窗口次数的；写在名字前面的
    次数还要和名字在同一分句（不跨逗号、顿号）。「等于按钮 / 等于推荐 N 次」是统计说明，「N 次以上」「N 次/周」是别的计量，
    都不算。taken 是所有组紧跟写法已经认过的数字位置。
    返回 [(位置, 次数, 括号, 是否和名字在同一分句)]，一个位置只出一条（同一分句的那次名字优先）。"""
    number = re.compile("(?:共|合计|总共)?\\s*(\\d+)\\s*次(?!以上|以下|左右|多|/|每)\\s*([（(][^）)\n]*[）)])?")
    found = {}
    for m in quoted_name.finditer(text):
        floor = max(m.start() - LOOSE_SPAN, 0)
        sentence_lo = max([b.end() for b in SENTENCE_BREAK.finditer(text, floor, m.start())] or [0])
        quote_lo = max(text.rfind(c, 0, m.start()) + 1 for c in QUOTES)
        clause_lo = max(text.rfind(c, 0, m.start()) + 1 for c in CLAUSE_ENDS)
        lo = max(floor, sentence_lo, quote_lo, clause_lo)
        ahead = SENTENCE_BREAK.search(text, m.end())
        hi_cands = [text.find(c, m.end()) for c in QUOTES] + [ahead.start() if ahead else -1]
        hi = min([m.end() + LOOSE_SPAN] + [x for x in hi_cands if x != -1])
        for side, span in enumerate(((lo, m.start()), (m.end(), hi))):
            for n in number.finditer(text, *span):
                pos = n.start(1)
                if pos in taken or int(n.group(1)) != count or "等于" in text[max(pos - 8, 0):pos]:
                    continue
                if n.start(1) > 0 and text[n.start(1) - 1].isdigit():
                    continue
                if re.search("[」”\"』][ \\t：:]{0,2}(?:共|合计|总共)?\\s*$", text[max(pos - 12, 0):pos]):
                    continue  # 紧跟在别的引号名字后面，是那一组的次数
                same_clause = not side or not any(c in text[m.end():n.start(1)] for c in CLAUSE_ENDS)
                if pos not in found or (same_clause and not found[pos][3]):
                    found[pos] = (pos, count, n.group(2), same_clause)
    return list(found.values())


D_FIELDS = ("重复信号", "常浩在替 AI 做什么", "建议做法", "落点", "怎么量")
D_HEADING = re.compile(r"(?m)^#{2,4}\s*(D\d+)\b")
SESSION_CITE = re.compile(r"\.jsonl(?:\.\w+)?:\d+")  # 会话出处「文件:行号」；应用日志、规则文件的行号不算


def d_items(text):
    """D 类各条：[(编号, 标题在第几行, 标题下面的正文)]。"""
    found = []
    for m in D_HEADING.finditer(text):
        end = re.compile(r"(?m)^#{1,4}\s").search(text, m.end())
        found.append((m.group(1), text.count("\n", 0, m.start()) + 1, text[m.end():end.start() if end else len(text)]))
    return found


def check_total(signal, shorts):
    """合组的「合计 N 次，其中等于按钮 X、等于推荐 Y」要等于它那一段列出的各 S 组相加，三个数都要写。
    一条里可以分几段小计，按出现顺序分段，一个编号只能算进一段：
    - 合计前面（上一段用完之后）写了编号的，加这些编号；这一段用到它这一句结束，这一句没结束就到了下一个合计的
      （「…等于推荐 82，S21、S27 合计 11 次」），用到它的等于推荐为止，后面的编号归下一个合计；
    - 前面没写的（「2 组合计 9 次」后面冒号接着列或分行列），加它的等于推荐之后的编号，到下一个合计为止；下一个
      合计所在那一句（从它前面最近的句子边界算起，见 SENTENCE_BREAK）里写了编号的，那一句归下一个合计。
    每个合计的等于按钮、等于推荐只在它自己这一句里、下一个合计之前找，不借后面合计的数；编号写在后面的，只找到
    第一个编号为止，不借子项自己的数。编号（S_ID、L_ID）可以紧贴汉字。
    段里混有 L 组（没有按钮数据）或 signals 里没有的编号的，报「核不了，拆开写」；只有 L 组的段不核。
    返回 [(问题说明, 应写成)]。"""
    by_id = dict((item["id"], item) for item in shorts)
    totals = list(re.finditer(r"合计\s*(\d+)\s*次?", signal))
    labels = ("合计", "等于按钮", "等于推荐")
    has_ids = lambda text: ANY_ID.search(text)
    problems, start, consumed = [], 0, set()
    for i, total in enumerate(totals):
        nxt = totals[i + 1].start() if i + 1 < len(totals) else len(signal)
        stop = SENTENCE_BREAK.search(signal, total.end(), nxt)
        end = stop.start() if stop else nxt
        segment = signal[start:total.start()]
        before = bool(has_ids(segment))
        # 等于按钮、等于推荐只在合计之后、这一句里、下一个合计之前找；编号写在后面的，再截在第一个编号之前，
        # 不借后面子项自己的数
        first_id = None if before else ANY_ID.search(signal, total.end(), end)
        window = signal[total.end():first_id.start() if first_id else end]
        found = [re.search(r"%s\s*[:：]?\s*(\d+)|(\d+)\s*次?\s*%s" % (label, label), window) for label in labels[1:]]
        label_end = total.end() + max([m.end() for m in found if m] or [0])
        bounds = [m.end() for m in SENTENCE_BREAK.finditer(signal, label_end, nxt)]
        if before:
            # 下一段从这一句结束处起；这一句没结束就到了下一个合计（逗号连写），从这一段的等于推荐之后起，
            # 紧跟在等于推荐后面的括注（「等于推荐 82（S7 等于按钮 0）」）是这一段的说明，一并算这一段的
            note = re.match(r"\s*[（(][^）)\n]*[）)]", signal[label_end:nxt])
            start = max(start, bounds[0] if bounds else label_end + (note.end() if note else 0))
        else:
            # 编号写在后面（冒号接在同一句，或分行列）：用到下一个合计为止；下一个合计那一句里写了编号的，那一句归它
            cut = len(signal)
            if i + 1 < len(totals):
                cut = bounds[-1] if bounds and has_ids(signal[bounds[-1]:nxt]) else nxt
            segment, start = signal[label_end:cut], max(start, cut)
        ids = list(dict.fromkeys(m.group() for m in S_ID.finditer(segment)))
        if not ids:
            continue
        unknown = [x for x in ids if x not in by_id]
        mixed = list(dict.fromkeys(m.group() for m in L_ID.finditer(segment)))
        repeated = [x for x in ids if x in consumed]
        consumed.update(ids)
        if mixed or unknown:
            why = "混有 L 组 %s（没有按钮数据）" % "、".join(mixed) if mixed else "signals 里没有 %s" % "、".join(unknown)
            problems.append(("合计 %d 次这一段%s，核不了" % (int(total.group(1)), why),
                             "S 组单独合计并写等于按钮、等于推荐；L 组单独写条数和会话数；编号照 signals 抄"))
            continue
        if repeated:
            problems.append(("%s 在前面的合计里已经算过，一个编号只能算进一段合计" % "、".join(repeated),
                             "每段合计只列自己的编号，不重复"))
            continue
        want = [sum(by_id[x][k] for x in ids) for k in ("count", "equal_button", "equal_recommended")]
        got = [int(total.group(1))] + [int(m.group(1) or m.group(2)) if m else None for m in found]
        wrong = ["%s写 %d、相加是 %d" % (labels[k], got[k], want[k]) for k in range(3) if got[k] is not None and got[k] != want[k]]
        lack = [labels[k] for k in (1, 2) if got[k] is None]
        if lack:
            wrong.append("合计 %d 次后面没写%s几次" % (got[0], "、".join(lack)))
        if wrong:
            problems.append(("合组的数加不出来或没写全（按 %s 相加）：%s" % ("、".join(ids), "；".join(wrong)),
                             "合计 %d 次，其中等于按钮 %d、等于推荐 %d" % tuple(want)))
    return problems


def check_d_items(text, shorts=()):
    """D 类每条要有五项；重复信号要列 S / L 编号，有 S 组的，等于按钮、等于推荐都要写出次数（为 0 也写）；
    合组的合计要能由列出的各组相加核对。"""
    problems = []
    for id_, line, body in d_items(text):
        fields = {}
        # 只认没有缩进的顶层字段；缩进子项里的「- 落点：」是说明，不算主字段
        found = list(re.finditer(r"(?m)^[-*][ \t]*\**(%s)\**[ \t]*[：:]" % "|".join(re.escape(x) for x in D_FIELDS), body))
        for i, f in enumerate(found):
            # 一项的内容含它下面缩进的子项，到下一个顶层字段为止（各组编号常分行列在子项里）
            fields.setdefault(f.group(1), body[f.end():found[i + 1].start() if i + 1 < len(found) else len(body)])
        missing = [x for x in D_FIELDS if x not in fields]
        if missing:
            problems.append({"id": id_, "line": line, "problem": "缺「%s」" % "」「".join(missing),
                             "expected": "五项都写：" + "、".join(D_FIELDS)})
        signal = fields.get("重复信号")
        if signal is None:
            continue
        if not ANY_ID.search(signal):
            problems.append({"id": id_, "line": line, "problem": "重复信号没列 S / L 编号",
                             "expected": "列出涉及的每个 S / L 编号"})
        elif S_ID.search(signal):
            # 等于按钮、等于推荐后面（或前面）要有数字，为 0 也写
            lack = [x for x in ("等于按钮", "等于推荐")
                    if not re.search(r"%s\s*[:：]?\s*\d+|\d+\s*次?\s*%s" % (x, x), signal)]
            if lack:
                problems.append({"id": id_, "line": line, "problem": "重复信号没写「%s」几次" % "」「".join(lack),
                                 "expected": "重复信号里写等于按钮几次、等于推荐几次，为 0 也写"})
            for problem, expected in check_total(signal, shorts):
                problems.append({"id": id_, "line": line, "problem": problem, "expected": expected})
    return problems


def check_d_sources(text):
    """D 类每条也要有会话出处，用户才能顺着找回原话。"""
    return [{"id": id_, "line": line, "problem": "没写会话出处",
             "expected": "加一行「- 依据：」，从 signals.md 第四节这几个编号下面照抄出处，文件:行号（时间）"}
            for id_, line, body in d_items(text) if not SESSION_CITE.search(body)]


# 提案的标题和结论怎么写。每周的「待决提案」卡（digital-twin hermes/scripts/proposal_digest.py）按同样的写法认：三级标题、
# 编号后面空一格的才是一条提案，标题下面有「- 结论：采纳 / 否决」的才算定了。改这里的写法，那边要一起改。
ITEM_HEAD = re.compile(r"^### ([A-Z]\d+) .")
# 像提案标题的写法：别的级别、编号后面没空格、一行粗体当标题。S、L、U、R、F 是信号自己的编号，不是提案
ITEM_LIKE = re.compile(r"^(?:#{2,6}\s*\**|\*\*)((?![SLURF])[A-Z]\d+)(?![A-Za-z0-9])")
NOT_ITEMS = ("已覆盖", "筛掉")  # 这两节里的不是提案
VERDICT_LINE = "- 结论："
VERDICTS = (("adopt", "采纳"), ("reject", "否决"), ("defer", "延期"))


def item_headings(text, pattern):
    """逐行找提案标题，返回 [(行下标, 编号)]。"""
    found, skip = [], False
    for index, line in enumerate(text.split("\n")):
        if line.startswith("## "):
            skip = any(word in line for word in NOT_ITEMS)
        match = pattern.match(line)
        if match and not skip:
            found.append((index, match.group(1)))
    return found


def verdict_lines(lines, head):
    """标题下面、下一个标题之前，以「- 结论：」开头的各行下标。"""
    found = []
    for index in range(head + 1, len(lines)):
        if lines[index].startswith("#"):
            break
        if lines[index].startswith(VERDICT_LINE):
            found.append(index)
    return found


def check_headings(text):
    """像提案标题、但写法认不出的：结论写不回去，「待决提案」卡也列不出这一条。已有正经标题的编号，别处再提到不算。"""
    good = {id_ for _, id_ in item_headings(text, ITEM_HEAD)}
    return [{"id": id_, "line": index + 1, "problem": "标题写法认不出，结论写不回去，「待决提案」卡也列不出这一条",
             "expected": "### %s 标题（三级标题，编号后面空一格；不是提案就别用编号开头）" % id_}
            for index, id_ in item_headings(text, ITEM_LIKE) if id_ not in good]


def cmd_decide(args):
    """用户定完之后，把每条的结论写到它的标题下面第一行。先全部核对，有一处不对就一条都不写。"""
    def refuse(why):
        sys.stderr.write("%s。一条都没写\n" % why)
        return 2

    path, picks = Path(args.proposal).expanduser(), {}
    for key, word in VERDICTS:
        for id_ in re.split(r"[\s,，、]+", " ".join(getattr(args, key) or []).upper()):
            if id_ and picks.setdefault(id_, word) != word:
                return refuse("%s 既写了%s又写了%s" % (id_, picks[id_], word))
    if not picks:
        return refuse("没给编号：--adopt、--reject、--defer 至少写一个")
    said = clip(redact(args.said)).replace("「", "『").replace("」", "』")
    if not said:
        return refuse("--said 要写用户的原话")
    try:
        day = (date.fromisoformat(args.day) if args.day else date.today()).isoformat()
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        return refuse("日期或文件不对：%s" % error)
    heads = item_headings(text, ITEM_HEAD)
    ids = [id_ for _, id_ in heads]
    wrong = [id_ for id_ in picks if ids.count(id_) != 1]
    if wrong:
        return refuse("提案里没有 %s，或同一编号出现了几次。认得出的编号：%s；标题要写成「### A1 标题」"
                      % ("、".join(wrong), "、".join(ids) or "无"))
    lines, replaced, state = text.split("\n"), [], []
    for index, id_ in reversed(heads):  # 从后往前写，前面的行号不变
        old = verdict_lines(lines, index)
        if id_ not in picks:
            now = lines[old[-1]][len(VERDICT_LINE):] if old else ""  # 和卡片一样：几行都有时看最后一行
            state.append((id_, next((word for _, word in VERDICTS if now.startswith(word)), "")))
            continue
        state.append((id_, picks[id_]))
        if len(old) > 1 or (old and not lines[old[0]].startswith(tuple(VERDICT_LINE + word for _, word in VERDICTS))):
            return refuse("%s 下面第 %s 行以「- 结论：」开头，但不是单独一行采纳、否决或延期，分不清是旧结论还是正文。"
                          "先看清楚改掉，再跑" % (id_, "、".join(str(number + 1) for number in old)))
        line = "%s%s（%s，常浩在会话里回「%s」）" % (VERDICT_LINE, picks[id_], day, said)
        if not old:
            lines.insert(index + 1, line)
        elif lines[old[0]] != line:
            replaced.append("%s 原来是：%s，已换掉" % (id_, lines[old[0]][len(VERDICT_LINE):]))
            lines[old[0]] = line
    try:
        write_private(path, "\n".join(lines))
    except OSError as error:
        return refuse("写不进 %s：%s" % (path, error))
    done = ["%s %s" % (word, "、".join(id_ for id_ in ids if picks.get(id_) == word)) for _, word in VERDICTS if word in picks.values()]
    out = ["已写回 %d 条：%s" % (len(picks), "；".join(done))] + replaced[::-1]
    for label, ids in (("还没有结论的 %d 条：%s", [id_ for id_, word in state[::-1] if not word]),
                       ("延期的 %d 条，还算没定：%s", [id_ for id_, word in state[::-1] if word == "延期"])):
        if ids:
            out.append(label % (len(ids), "、".join(ids)))
    sys.stdout.write("\n".join(out) + "\n")
    return 0


# 每类提案的小节名、标题后面跟什么、要写哪些字段和一句短提示。template 照它吐空格式，check 照它查 A、B、C 有没有写全
# （D 类的五项由 check_d_items 查）
_KIND = "〈新增／部分已有／已有但没被遵守〉"
_TIMES = "〈单次，待验证／多次 / 跨会话〉"
_CITED = ("依据", "「原话」— 文件:行号（时间）")
_KNOWN = ("现有规则对照", "哪个文件第几行；没有写「无」")
_NOTE = ("注意", "要改的是已定内容就写「已定内容，先单独确认」；不是就删掉这行")
_RULE = (("记录落点", "记在哪；只有〔文字〕才写进 CLAUDE.md"), ("建议原文", "规则本身怎么写"), _CITED, _KNOWN,
         ("建议层级", "〔结构〕〔机检〕〔体检〕〔文字〕〔提醒〕选一个"), ("理由", "更高的层级为什么做不到"),
         ("执行落点", "防错做在哪；〔文字〕〔提醒〕写「无」"), ("验证方式", "怎么看出它管用"))
FORMS = {
    "A": ("规则提案", (_KIND, _TIMES), _RULE + (_NOTE,)),
    "B": ("坑提案", (_KIND, _TIMES), _RULE),
    "C": ("决定", (_KIND,), (("落点", "Vault 哪个目录，或哪份文档"), ("记录内容", "哪天定了什么；会话里没说原因就写「未说明」"), _CITED, _KNOWN)),
    "D": ("自动化", ("〈多次 / 跨会话〉",), (
        ("重复信号", "S 编号「短话」几次（来源拆分），等于按钮几、等于推荐几，几个会话"), ("依据", "文件:行号（时间），1 到 3 条"),
        ("常浩在替 AI 做什么", "一句话"), ("建议做法", "〔改规则〕〔做成 skill〕〔做成钩子或定时任务〕选一个"),
        ("落点", "改哪个文件哪一段"), ("怎么量", "下一期同一句的次数"), _NOTE)),
}
LEVELS = ("结构", "机检", "体检", "文字", "提醒")
MAX_PROPOSALS = 10
GAP_WORDS = (("malformed_lines", "坏记录 %d 行"), ("oversized_lines_skipped", "超长记录跳过 %d 行"), ("files_unreadable", "读不了的会话文件 %d 个"),
             ("records_without_timestamp", "没有时间的记录 %d 条"), ("codex_zst_unread", "没解开的 Codex 压缩记录 %d 个"),
             ("dirs_unreadable", "读不了的目录 %d 个"), ("roots_missing", "扫描途中没了的来源目录 %d 个"), ("roots_changed", "扫描途中被换掉的来源目录 %d 个"))
TRUNCATED_WORDS = {"user_messages": "用户原话", "rejections": "拒绝/中断", "repeated_failures": "连续失败"}


def _first(names, limit, where=""):
    more = " 等 %d 个%s" % (len(names), where) if len(names) > limit else ""
    return "、".join(names[:limit]) + more if names else "无"


def render_template(result):
    """空提案：开头照这次扫描填好，A、B、C、D 各一条空格式，要填的地方用〈…〉标出来。"""
    window, cov, filters = result["window"], result["coverage"], result["filters"]
    last_day = date.fromisoformat(window["end_exclusive"][:10]) - timedelta(days=1)
    sessions = ["%s %s" % (label, "%d 个会话" % cov.get("sessions_in_window_" + key, 0) if filters["source"] in ("all", key) else "没扫")
                for key, label in (("claude", "Claude Code"), ("codex", "Codex"))]
    projects = Counter()
    for path, count in result["projects"].items():
        projects[_project_name(path.split("/.claude/worktrees/")[0])] += count  # 一个项目的几个工作树算一个
    gaps = [words % (len(cov[key]) if isinstance(cov[key], list) else cov[key]) for key, words in GAP_WORDS if cov.get(key)]
    gaps += ["%s超出上限少列 %d 条" % (TRUNCATED_WORDS[key], count) for key, count in result["truncated"].items()]
    lines = [
        "# 会话复盘提案：%s 至 %s" % (window["start"][:10], last_day.isoformat()), "",
        "- 覆盖：%s；%s项目 %s" % ("、".join(sessions), "只看路径里有 %s 的；" % "、".join(filters["projects"]) if filters["projects"] else "",
                              _first([name for name, _ in projects.most_common()], 8)),
        "- 缺口：%s" % ("扫描状态 %s：%s" % (result["coverage_status"], "；".join(gaps)) if gaps else "无"),
        "- 对照过的规则：%s" % _first(cov.get("rules_files_read", []), 3, "（全部列在 signals.md 开头）"),
        "- 结论：〈A、B、C、D 各几条；最值得批的是哪条、为什么。没有的那一类整节删掉〉", ""]
    for kind, (section, marks, form) in FORMS.items():
        lines += ["## %s %s" % (kind, section), "", "### %s1 〈标题〉 · %s" % (kind, " · ".join(marks))]
        lines += ["- %s：〈%s〉" % field for field in form] + [""]
    return "\n".join(lines + ["## 已覆盖（不出提案）", "- 〈哪条：哪个文件已有；没有写「无」〉", "", "## 筛掉的信号", "- 〈共几条、主要原因；改主意、一次性的修改、误报、当场改对不会再犯的归这里〉", ""])


def cmd_template(args):
    try:
        text = render_template(json.loads((Path(args.folder).expanduser() / "signals.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError) as error:
        sys.stderr.write("读不了 signals.json：%s\n" % error)
        return 2
    sys.stdout.write(text)
    return 0


_FIELD = re.compile(r"[-*][ \t]+\**(%s)\**[ \t]*(?:[（(].*?[）)])?\**[ \t]*[：:]" % "|".join(
    sorted({name for _, _, form in FORMS.values() for name, _ in form})))
# 交付时哪条都没有结论行。定完之后写回的（decide 写的、「待决提案」卡写的）都带日期、写明是常浩回的，靠这个和提前写的区分
WRITTEN_VERDICT = re.compile(r"%s(?:%s)（\d{4}-\d\d-\d\d，常浩" % (VERDICT_LINE, "|".join(word for _, word in VERDICTS)))
# 落点提到这些就是要改已定内容。紧跟在「按、照、走」后面的（「提交前照 AGENTS.md 检查」）是照着办，不是改它
SETTLED = re.compile(r"([按照走]\s*[`《「]*[\w.~/-]*)?(?:(?:CLAUDE|AGENTS|DECIDED)\.md|全局(?:指令|规则|第)|工程流程|合并策略"
                     r"|(?<![A-Za-z])(?:ADR|adr)(?![A-Za-z]))", re.A)


def _problem(id_, line, problem, expected):
    return {"id": id_, "line": line, "problem": problem, "expected": expected}


def proposal_items(text):
    """每条提案：[(编号, 标题在第几行, 正文)]。正文到下一个「#」开头的行为止，和 verdict_lines、「待决提案」卡一个规矩。"""
    lines = text.split("\n")
    stops = [index for index, line in enumerate(lines) if line.startswith("#")] + [len(lines)]
    return [(id_, head + 1, "\n".join(lines[head + 1:next(x for x in stops if x > head)]))
            for head, id_ in item_headings(text, ITEM_HEAD)]


def item_at(items, line):
    """第几行归哪条提案；不在哪一条里的写「全文」。"""
    return next((id_ for id_, head, body in reversed(items) if head <= line <= head + 1 + body.count("\n")), "全文")


def item_fields(body):
    """各个顶层字段的内容在正文里的起止位置，含下面缩进的子项，到下一个顶层条目为止；没写内容的不算。"""
    found = {}
    marks = [m.start() for m in re.finditer(r"(?m)^[-*][ \t]", body)] + [len(body)]
    for start, end in zip(marks, marks[1:]):
        m = _FIELD.match(body, start, end)
        if m and body[m.end():end].strip(" \t\n*>-"):
            found.setdefault(m.group(1), (m.end(), end))
    return found


def check_items(items):
    """总数、编号、字段写全没有、层级和两个落点配不配、有没有提前写结论。"""
    problems, counts = [], Counter()
    if len(items) > MAX_PROPOSALS:
        id_, line, _ = items[MAX_PROPOSALS]
        problems.append(_problem(id_, line, "一共 %d 条提案，超过 %d 条" % (len(items), MAX_PROPOSALS),
                                 "留最该批的 %d 条以内，其余在「筛掉的信号」里写一句" % MAX_PROPOSALS))
    for id_, line, body in items:
        kind, spans = id_[0], item_fields(body)
        fields = {name: body[start:end].strip(" \t\n*") for name, (start, end) in spans.items()}
        line_of = lambda name: line + 1 + body.count("\n", 0, spans[name][0])
        counts[kind] += 1
        right = "%s%d" % (kind, counts[kind])
        if id_ != right:
            problems.append(_problem(id_, line, "%s 类第 %d 条编成了 %s" % (kind, counts[kind], id_),
                                     "### %s 标题；每一类从 1 往下连着编，不跳号、不重复" % right))
        for number, row in enumerate(body.split("\n"), line + 1):
            if row.startswith(VERDICT_LINE) and not WRITTEN_VERDICT.match(row):
                problems.append(_problem(id_, number, "带着结论行，但不是定完之后写回的", "交付时删掉这一行，用户定了再用 decide 写"))
        need = [name for name, _ in FORMS[kind][2] if name != _NOTE[0]] if kind in "ABC" else []
        missing = [name for name in need if name not in fields]
        if missing:
            problems.append(_problem(id_, line, "缺「%s」" % "」「".join(missing), "%s 类每条都写：%s" % (kind, "、".join(need))))
        if kind not in "AB" or "建议层级" not in fields:
            continue
        level = next((x for x in LEVELS if fields["建议层级"].startswith("〔%s〕" % x)), None)
        if not level:
            problems.append(_problem(id_, line_of("建议层级"), "建议层级没写成五个里的一个", "〔%s〕选一个写在最前面" % "〕〔".join(LEVELS)))
        elif level != "文字" and re.search(r"CLAUDE\.md|\.codex/AGENTS\.md", fields.get("记录落点", "")):
            problems.append(_problem(id_, line_of("记录落点"), "层级是〔%s〕，记录落点却写了全局指令或 CLAUDE.md" % level,
                                     "记在项目的 LESSONS，或在项目的 AGENTS.md 里写明由什么执行；只有〔文字〕才把规则写进指令文件"))
        if level in ("文字", "提醒") and not fields.get("执行落点", "无").startswith("无"):
            problems.append(_problem(id_, line_of("执行落点"), "层级是〔%s〕，执行落点没写「无」" % level, "执行落点：无；真有东西在拦，就改层级"))
    return problems


def check_settled(text, items):
    """A、D 两类的落点碰到已定内容的，标题或正文要写明，常浩才知道批这一条还要单独确认。"""
    problems, lines = [], text.split("\n")
    for id_, line, body in items:
        spans = item_fields(body)
        where = [body[slice(*spans[name])] for name in ("落点", "记录落点", "执行落点") if name in spans]
        if id_[0] in "AD" and "已定内容" not in lines[line - 1] + body and any(not m.group(1) for x in where for m in SETTLED.finditer(x)):
            problems.append(_problem(id_, line, "落点碰到已定内容，没写明", "加一行「- 注意：要改的是已定内容，先单独确认」"))
    return problems


# check 的报错会印提案里的字。标签写在引号外面、写在上一行的口令，脱敏认不出里面的值，所以这一条提到这些词就不印引文
_SECRET_WORD = re.compile(r"密码|口令|密钥|秘钥|令牌|验证码|passw|pwd|secret|token|api.?key", re.I)


def shown(text, around):
    """报错里要印的一小段提案原文。around 是它所在的那一条。"""
    return "（这一条提到口令，不印）" if _SECRET_WORD.search(around) else clip(redact(text), 40)


def safe_name(name):
    """报错里要印的文件名或路径：有固定开头的令牌换掉。长 ID 不动，会话文件名就长那样。"""
    for pattern, replacement in REDACTIONS:
        name = pattern.sub(replacement, name)
    return name


# 出处「文件:行号」。文件名可以缩写（「…0001.jsonl」），「同文件 :N」接着上一个文件，「:4 至 :8」两头都算
CITE = re.compile(r"(?:([\w.…~/-]+\.[A-Za-z]\w*(?:\.\w+)?)|同一?文件)`?\s?:(\d+)((?:\s*[至到、~～–-]\s*:\d+)*)", re.A)
ELLIPSIS = re.compile(r"…+|\.{3,}")
SESSION_LIKE = re.compile(r"\.claude/projects/|\.codex/|rollout-|[0-9a-f]{8}-[0-9a-f]{4}-")  # 钩子、应用自己写的 .jsonl 日志不长这样


def signal_index(signals_path):
    """signals.json 里每处出处对应的片段：{会话文件名（不带后缀）: {行号: [片段]}}。
    窗口大的时候会分段补扫，结果放在提案目录下面一两层，提案引的也可能是那几份，一起算。"""
    index = defaultdict(lambda: defaultdict(list))
    for path in [signals_path] + sorted(signals_path.parent.glob("*/signals.json")) + sorted(signals_path.parent.glob("*/*/signals.json")):
        try:
            signals = json.loads(path.read_text(encoding="utf-8"))["signals"]
        except (OSError, ValueError, KeyError):
            continue
        repeats = signals.get("repeats") or {}
        for item in (signals.get("user_messages", []) + signals.get("rejections", []) + signals.get("repeated_failures", [])
                     + repeats.get("short_messages", []) + repeats.get("long_paragraphs", [])):
            texts = [item[key] for key in ("text", "prev_assistant", "reason", "prev_user", "tool", "key", "error") if item.get(key)]
            cites = [item[key] for key in ("citation", "first", "last") if item.get(key)]
            for cite in cites + item.get("repeats", []) + item.get("citations", []):
                index[os.path.basename(cite["file"]).split(".jsonl")[0]][cite["line"]] += texts + item.get("variants", [])
    return index


def read_cites(body, index):
    """一条提案里写到的「文件:行号」。skip 是不核的：标了（context），或者不是会话记录。"""
    found, token, marks = [], "", list(CITE.finditer(body))
    for m, following in zip(marks, marks[1:] + [None]):
        token = m.group(1) or token
        name = os.path.basename(token)
        shape = re.compile(".*".join(re.escape(part) for part in ELLIPSIS.split(name.split(".jsonl")[0])))
        files = [file for file in index if shape.fullmatch(file)]
        numbers = [int(m.group(2))] + [int(x) for x in re.findall(r"\d+", m.group(3))]
        session = ".jsonl" in name and bool(files or ELLIPSIS.search(name) or SESSION_LIKE.search(token))
        # 「（context）」只管它前面那一处；几处一起写在一个括号里的，括号里的 context 管这几处。路径里带这个词的不算
        rest = body[m.end():]
        label = (re.match(r"[^（）()\n]*[）)]", rest) or
                 re.match(r"[^（()\n；;。「」]*(?:[（(][^（）()\n]*[）)]\s*)*", rest[:following.start() - m.end()] if following else rest))
        context = re.search(r"(?<![\w/-])context(?![\w/-])", label.group(), re.A)
        found.append({"at": m.start(), "name": safe_name(name), "session": session, "skip": not session or bool(context),
                      "missing": [number for number in numbers if not any(number in index[file] for file in files)],
                      "texts": [text for file in files for number in numbers for text in index[file].get(number, [])],
                      "show": "%s:%d" % (name, numbers[0])})
    return found


def quotes(text):
    """最外层「」里的话：[(起始位置, 内容, 是不是写在括号里)]。里面可以再套引号；少写半边的，收到最后一个 」为止。"""
    found, depth, aside, start = [], 0, 0, 0
    for m in re.finditer("[「」（）()]", text):
        if m.group() == "「":
            start = start if depth else m.end()
            depth += 1
        elif m.group() == "」":
            if depth == 1:
                found.append((start, text[start:m.start()], aside > 0))
            depth = max(depth - 1, 0)
        elif not depth:
            aside = max(aside + (1 if m.group() in "（(" else -1), 0)
    if depth and "」" in text[start:]:
        found.append((start, text[start:text.rindex("」")], aside > 0))
    return found


def same_words(said, text):
    """said 是不是 text 里的原话：可以删短、用「……」断开，空白不计，里层引号换成『』也算；别的字都不能换。"""
    plain = lambda x: re.sub(r"\s+", "", x).replace("『", "「").replace("』", "」")
    parts = [re.escape(part) for part in ELLIPSIS.split(plain(said)) if part]
    return bool(parts and re.search(".*".join(parts), plain(text)))


def check_sources(items, index):
    """每条都有会话出处，出处在 signals.json 里找得到，依据里「」引的原话没改字。返回（问题, 核了多少）。"""
    problems, done = [], Counter()
    read = [(id_, line, body, read_cites(body, index)) for id_, line, body in items if id_[0] in "ABCD"]
    sourced = {id_ for id_, _, _, cites in read if any(cite["session"] for cite in cites)}
    for id_, line, body, cites in read:
        line_at = lambda position: line + 1 + body.count("\n", 0, position)
        start, end = item_fields(body).get("依据", (0, 0))
        # 同一句话两用时依据可以只写一次（「见 C1」）；D 类一处都没写的，check_d_sources 已经报了
        if not any(cite["session"] for cite in cites) and not sourced & set(re.findall(r"[A-D]\d+", body[start:end])) \
                and (id_[0] != "D" or SESSION_CITE.search(body)):
            problems.append(_problem(id_, line, "没写会话出处", "从 signals.md 照抄 文件:行号（时间）；应用日志、规则文件的行号代替不了"))
        for cite in cites:
            done["context" if cite["skip"] else "cites"] += cite["session"]
            if cite["missing"] and not cite["skip"]:
                problems.append(_problem(id_, line_at(cite["at"]), "出处 %s 在 signals.json 里找不到" % "、".join(
                    "%s:%d" % (cite["name"], number) for number in cite["missing"]), "照 signals.md 抄对文件名和行号；用 context 查到的行，后面标「（context）」"))
        given = [cite for cite in cites if cite["session"] and start <= cite["at"] < end]
        rows = [m.start() for m in re.finditer(r"(?m)^[ \t]*(?:[-*+]|\d+[.)、])[ \t]", body) if start < m.start() < end]
        for low, high in zip([start] + rows, rows + [end]):
            here = [cite for cite in cites if low <= cite["at"] < high]
            for offset, said, aside in quotes(body[low:high]):
                # 写法是「原话 — 出处」：归后面最近的出处，后面没有的归前面；这一行没有出处的，跟依据里的全部出处比
                after = [cite for cite in here if cite["at"] > low + offset][:1]
                near = after or here[-1:] or given
                if aside and not (after and not re.search("[）)]", body[low + offset + len(said):after[0]["at"]])):
                    continue  # 括号里的引语是说明，自己在括号里带了出处的除外
                same = any(same_words(said, text) for cite in here or given for text in cite["texts"])
                if not near or (not same and any(cite["skip"] or cite["missing"] for cite in near)):
                    continue  # 出处核不了的，原话也核不了
                done["quotes"] += 1
                if not same:
                    problems.append(_problem(id_, line_at(low + offset), "原话「%s」和出处 %s 的片段对不上" % (
                        shown(said, body), "、".join(cite["show"] for cite in near)),
                        "照抄「%s」，可以删短、用「……」断开，不能换字；signals 里没有的话，出处后面标「（context）」"
                        % clip(next((text for cite in near for text in cite["texts"]), ""), 80)))
    return problems, done


def cited_path(head):
    """行号前面那一截里，路径从哪个字开始：路径可以带空格、前面可以紧贴汉字，所以从左往右试，取最长的、真有这个文件的。"""
    for m in re.finditer(r"(?<![\w.~/-])[^\s`]", head, re.A):
        if os.path.isfile(os.path.expanduser(head[m.start():])):
            return head[m.start():]
    return re.search(r"[^\s`「」（）()；;，,、：:]*$", head).group()


def check_places(text, items):
    """体检提案没有 signals.json，每处「路径:行号「原文」」当场和那个文件的那一行比。返回（问题, 核了几处）。"""
    problems, placed = [], []
    for line, row in enumerate(text.split("\n"), 1):
        for start, said, _ in quotes(row):
            m = re.search(r"(?<=[^\d\s])`?:(\d+)`?\s*$", row[:start - 1])  # 「10:02「…」」是时刻，不是位置
            if not m:
                continue
            placed.append(line)
            path, number = cited_path(row[:m.start()]), int(m.group(1))
            name, words = safe_name(path), shown(said, next((body for _, head, body in reversed(items) if head < line), row))
            try:
                with open(os.path.expanduser(path), encoding="utf-8", errors="replace") as stream:
                    lines = list(stream)
            except OSError:
                problems.append(_problem(item_at(items, line), line, "读不到文件 %s" % name,
                                         "路径写全：可以用 ~；相对路径从当前目录 %s 算起" % short_path(os.getcwd())))
                continue
            if 0 < number <= len(lines):
                if same_words(said, lines[number - 1]):
                    continue
                # 不印那一行写的什么：规则和记忆文件里也可能有口令
                problem, expected = "%s:%d 那一行没有「%s」" % (name, number, words), "打开文件，照抄第 %d 行" % number
            else:
                problem, expected = "%s 只有 %d 行，没有第 %d 行" % (name, len(lines), number), "重新查「%s」在第几行" % words
            moved = "、".join(str(index) for index, content in enumerate(lines, 1) if same_words(said, content))
            problems.append(_problem(item_at(items, line), line, problem, "这句话在第 %s 行" % moved if moved else expected))
    for id_, line, body in items:
        if not any(line < x <= line + 1 + body.count("\n") for x in placed):
            problems.append(_problem(id_, line, "没有能核对的位置", "写成 rules.md:4「那一行的原文」，路径、行号、引文挨着写"))
    return problems, len(placed)


# 逐行查脱敏时先挖掉这两样：会话路径里的长 ID 会被误判成密钥；已经是占位符的（「令牌：[已脱敏:令牌]」）会被再换一次
_NOT_SECRET = re.compile(r"\[已脱敏[^\]]*\]|[\w.…~/-]*(?:\.claude/projects/|\.codex/|rollout-|\.jsonl)[\w.…~/-]*", re.A)


def check_lines(text, items, formal):
    """逐行查：提案.md 里没填的〈…〉；用扫描时那套规则再脱敏一遍还会变的，就是漏了，只报类型，不印内容。"""
    def leaks(row):
        return [kind or "口令" for part in _NOT_SECRET.split(row) for kind in re.findall(r"\[已脱敏:?([^\]]*)\]", redact(part))]

    problems, rows = [], text.split("\n")
    for line, row in enumerate(rows, 1):
        blank = re.search("〈[^〉]*〉", row) if formal else None
        if blank:
            problems.append(_problem(item_at(items, line), line, "%s没填" % shown(blank.group(), rows[max(line - 2, 0)] + row), "填上；用不着的整行删掉"))
        after = next((x for x in rows[line:] if x.strip()), "")
        kinds = leaks(row) or ([] if leaks(after) else leaks(row + "\n" + after))  # 「密码：」和值分在两行写的
        if kinds:
            problems.append(_problem(item_at(items, line), line, "有没脱敏的内容（%s）" % "、".join(dict.fromkeys(kinds)),
                                     "换成 [已脱敏] 或删掉；只是叙述写得像的，换个说法"))
    return problems


def tighten(path):
    """提案里有用户的原话，只留本人能读写。在 git 仓库里的不动：那是样例，或者别的项目的文件。"""
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode == 0o600 or inside_git_repo(path):
        return []
    try:
        os.chmod(str(path), 0o600)
    except OSError as error:
        return ["权限是 %o，没能改成 600：%s" % (mode, error)]
    return ["权限原来是 %o，已改成 600" % mode]


def cmd_check(args):
    proposal = Path(args.proposal).expanduser()
    signals = Path(args.signals).expanduser() if args.signals else proposal.parent / "signals.json"
    formal = proposal.name == "提案.md"  # 卡片只读这个文件；对话回复里的标题随便写，也不用带出处
    checkup = formal and not args.signals and not signals.exists() and proposal.resolve().parent.name.startswith("体检-")
    try:
        text = proposal.read_text(encoding="utf-8")
        shorts = [] if checkup else json.loads(signals.read_text(encoding="utf-8"))["signals"]["repeats"]["short_messages"]
    except (OSError, ValueError, KeyError) as error:
        sys.stderr.write("读不了提案或 signals.json：%s\n" % error)
        return 2
    items = proposal_items(text)
    if checkup:
        problems, count = check_places(text, items)
        lines = ["提案 %d 条；核对位置 %d 处" % (len(items), count)]
    else:
        seen, problems = check_proposal(text, shorts)
        problems += check_d_items(text, shorts)
        lines = ["提到的 S 组：%s" % ("、".join(seen) or "无")]
    if formal and not checkup:
        found, done = check_sources(items, signal_index(signals))
        problems += check_d_sources(text) + check_items(items) + found
        lines.append("提案 %d 条；核对出处 %d 处、原话 %d 句；标了 context 的 %d 处没核" % (len(items), done["cites"], done["quotes"], done["context"]))
    if formal:
        problems += check_headings(text) + check_settled(text, items)
        lines += tighten(proposal)
    problems += check_lines(text, items, formal)
    for item in sorted(problems, key=lambda x: x["line"]):
        lines.append("- 第 %d 行 %s：%s。应写成：%s" % (item["line"], item["id"], item["problem"], item["expected"]))
    lines.append("通过" if not problems else "共 %d 处要改" % len(problems))
    sys.stdout.write("\n".join(lines) + "\n")
    return 1 if problems else 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="session_retro.py",
        description="只读扫描本机 Claude Code / Codex 会话记录，抽出复盘信号；不联网、不改会话、不写规则文件。",
    )
    sub = parser.add_subparsers(dest="command")

    scan = sub.add_parser("scan", help="按时间窗口和项目抽取信号，写 signals.json 与 signals.md")
    scan.add_argument("--days", type=int, default=7, help="最近几天（含今天），默认 7")
    scan.add_argument("--start", help="开始日期 YYYY-MM-DD（含），与 --days 二选一")
    scan.add_argument("--end", help="结束日期 YYYY-MM-DD（不含），默认明天")
    scan.add_argument("--since-last", action="store_true",
                      help="从上次有效复盘以来：取 ~/session-retro/ 下最近一个有完整结果的输出目录的结束日；"
                           "上次有缺口就从它的开始日重扫；没有或超过 30 天用最近 7 天。与 --start 同时给时以 --start 为准")
    scan.add_argument("--timezone", default="Asia/Shanghai", help="IANA 时区，默认 Asia/Shanghai")
    scan.add_argument("--source", choices=("all", "claude", "codex"), default="all")
    scan.add_argument("--project", action="append", help="只看工作目录包含这段文字的会话，可重复，不区分大小写")
    scan.add_argument("--claude-root", action="append", help="Claude Code 会话根目录，默认 ~/.claude/projects")
    scan.add_argument("--codex-root", action="append", help="Codex 会话根目录，默认 ~/.codex/sessions 和 ~/.codex/archived_sessions")
    scan.add_argument("--exclude-session", action="append", help="排除的会话 ID（比如正在做复盘的这个会话），可重复")
    scan.add_argument("--min-streak", type=int, default=3, help="同一操作失败几次算「连续失败」，默认 3")
    scan.add_argument("--max-items", type=int, default=300, help="每类信号最多保留几条，默认 300")
    scan.add_argument("--short-min", type=int, default=SHORT_MIN, help="短话出现几次才列进「重复」，默认 %d；窗口短或想看长尾时调低" % SHORT_MIN)
    scan.add_argument("--out", help="输出目录，默认 ~/session-retro/<开始>_<结束>/")
    scan.add_argument("--allow-in-repo", action="store_true", help="允许输出到 git 仓库里（默认拒绝，防止误提交）")
    add_rule_args(scan)
    scan.set_defaults(func=cmd_scan)

    context = sub.add_parser("context", help="查看某条出处前后几轮对话（已脱敏），用于核实信号")
    context.add_argument("file", help="会话文件路径（信号里的出处）")
    context.add_argument("--line", type=int, required=True, help="出处行号")
    context.add_argument("--before", type=int, default=3, help="往前看几条用户/AI 消息，默认 3")
    context.add_argument("--after", type=int, default=2, help="往后看几条，默认 2")
    context.add_argument("--width", type=int, default=500, help="每条消息最多显示几个字，默认 500")
    context.add_argument("--timezone", default="Asia/Shanghai")
    context.set_defaults(func=cmd_context)

    match = sub.add_parser("match", help="拿提案草稿对照现有规则，看是否已经写过")
    match.add_argument("--text", action="append", help="一条提案文字，可重复")
    match.add_argument("--file", help="文本文件，每行一条提案")
    match.add_argument("--project-dir", action="append", help="一并对照这个项目的 CLAUDE.md、AGENTS.md、docs/LESSONS.md，可重复")
    match.add_argument("--top", type=int, default=3)
    match.add_argument("--threshold", type=float, default=0.35, help="相似度下限，默认 0.35")
    add_rule_args(match)
    match.set_defaults(func=cmd_match)

    template = sub.add_parser("template", help="照一次扫描的 signals.json 打印一份空提案：开头填好覆盖、缺口、对照过的规则，A、B、C、D 各一条空格式；只打印，不写文件")
    template.add_argument("folder", help="扫描输出目录（里面有 signals.json）")
    template.set_defaults(func=cmd_template)

    check = sub.add_parser("check", help="查提案或对话回复草稿：重复次数的来源拆分和合计、D 类五项、漏脱敏的内容。文件名是 提案.md 的，再查每类的字段、"
                                         "层级和落点、出处和原话跟 signals.json（含子目录里分段补扫的）对不对得上、条数、编号、结论行、没填的〈…〉、标题写法和"
                                         "已定内容的说明，并把权限改成 600。体检-<日期>/提案.md 没有 signals.json，改核对它引的每处 路径:行号「原文」")
    check.add_argument("proposal", help="提案.md 路径")
    check.add_argument("--signals", help="signals.json 路径，默认和提案同目录")
    check.set_defaults(func=cmd_check)

    decide = sub.add_parser("decide", help="用户定完之后，把每条的结论（采纳、否决、延期）写到提案.md 里它的标题下面")
    decide.add_argument("proposal", help="提案.md 路径")
    for key, word in VERDICTS:
        decide.add_argument("--" + key, action="append", metavar="编号", help="%s的编号，几条用逗号隔开，例如 A1,B2" % word)
    decide.add_argument("--said", required=True, help="用户的原话（照抄；会脱敏，太长的截断）")
    decide.add_argument("--day", help="用户回话那天 YYYY-MM-DD，默认今天")
    decide.set_defaults(func=cmd_decide)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    if args.command == "scan":
        if args.start and "--days" in (argv if argv is not None else sys.argv):
            sys.stderr.write("参数错误：--days 和 --start 只能用一个\n")
            return 2
        if args.start:
            args.days = None
        args.claude_root, args.codex_root = default_roots(args)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
