#!/usr/bin/env python3
"""拍板清单：找出 Claude 桌面应用里停在「等你」的会话，转达前复核，转达后回读。

只读本机文件，只用标准库，不联网，不给任何会话发消息。
子命令：collect（收集，出工作单）、list（查工作单，出清单）、relay（复核，出转达消息）、
readback（转达后回读）、recheck（单独复核）、ignore（忽略名单）。
"""
import argparse
import contextlib
import fcntl
import glob
import hashlib
import itertools
import json
import os
import re
import shlex
import sys
import time
import unicodedata
from datetime import datetime

HOME = os.path.expanduser("~")
META_DIR = HOME + "/Library/Application Support/Claude/claude-code-sessions"
PROJECTS_DIR = HOME + "/.claude/projects"
INBOX_DIR = HOME + "/Library/Application Support/agent-kit/decision-inbox"

WAITING = ("等你决定", "等你操作", "受阻")
STATUS = re.compile(r"当前状态\*{0,2}[：:]\s*\*{0,2}〔(.+?)〕(.*)")
NEXT = re.compile(r"下一步\*{0,2}[：:]\s*(.+)")
# 不是用户本人打的字：宿主注入的提醒、后台任务通知、压缩续接说明等。
NOT_USER = (
    "<system-reminder>",
    "<task-notification>",
    "<side-sessions-event>",
    "<ci-monitor-event>",
    "This session is being continued",
    "[Request interrupted",
    "The app was quit",
)
BUSY_SECONDS = 180
# 别的会话发来的消息：可能是转达的答复，也可能只是通知，不能当作常浩已经回复。
PEER = "Another Claude session sent a message"
# 回复过了这么久会话还没动过，多半是没被接走，要重新列出来。
STALE_REPLY_HOURS = 2
# 驿窗转来的话外面包着一层固定说明，给人看时只留里面那句。
RELAYED = re.compile(r"The \S+ plugin sent a message:\n(.*?)(?:\n\nThis is how Claude Code.*)?$", re.S)
# 驿窗送来的不全是他打的字：ChatGPT 回送（审核意见、思维评审回信）、接力出错通知、别的 agent 的消息都不是。
# 和 session-retro 的 AGENT_HUD_RELAYS 同一条规则，改一处要改两处。
HUD_RELAYS = re.compile(r"ChatGPT 对「.*?」的|驿窗接力「.*?」出错|\[Agent HUD · 来自 ", re.S)

# 工作单：前六栏脚本填，后面的 agent 填；「没碰硬清单」误拦时才加，「之后的消息」收到过才有，「编号」由 list 写回。
FILLED = ("id", "标题", "项目", "问的是", "停在", "提示")
PLACES = ("组", "并入", "假等待", "下一批")
BLANKS = PLACES + ("要定什么", "推荐", "依据", "风险", "回这句话", "选项", "前提未核", "不在内", "看到什么")
EXTRAS = ("没碰硬清单", "之后的消息", "编号")
GUIDE = [
    "先读 candidates.md 再逐条填；前六栏是脚本填的，别改；用不上的栏空着。填完跑 list，哪条不对会说怎么改。",
    "每条只写一个去处：「组」填 A～F；「并入」填另一条的 id（同一件事）；「假等待」写原因（已办完、只是以后留意、等的是别的会话"
    "或后台、前提都满足的常规合并由会话自己做），拿不准就照样列；「下一批」填「是」（A 组超过 12 条时，停得最久的那几条）。",
    "A 一句话能定、做错能撤回。B 要他亲手做：「要定什么」写做什么、在哪做，「回这句话」写做完回哪句。"
    "他回过话、会话没动的只能放 B：「要定什么」只写是哪件事，「回这句话」空着，去哪做、发哪句由脚本写。",
    "C 你已替他看过的实机检查：「看到什么」写「通过：…」「部分：…」「不对：…」或「没验：…」，「依据」写什么时候怎么看的、证据在哪。"
    "先和它的验收句逐字对：看的不是同一件事，或它的前提没满足，写「没验」。",
    "D 单独问：删数据、停服、花钱、对外发消息、建或换密钥、转公开或改权限、写真实业务数据、改已定内容或全局规则，沾一点就整条放 D。",
    "E 他说过先停着的，别的不用填。F 建议忽略：「依据」写为什么可以忽略、有没有通读。",
    "「推荐」：会话自己推荐了的照它写，没说理由的在「依据」里注明。它没推荐、你也没依据的写「不给推荐：原因」，不确定写「拿不准：原因」，"
    "这两种他要单独回。「依据」写会话里哪句话、哪个事实。",
    "「风险」写「低：…」「中：…」或「高：…」，说照推荐做会出什么事、能不能撤回；高的、撤不回的放 D。「回这句话」写那个会话能直接认的原话。",
    '「选项」写成 [{"名": "选甲", "代价": "选它会丢掉什么"}]，它给了几个写几个；别写「不用另一个」这种；自己推的标「（推断）」，看不到内容写「代价不明，要先看…」。',
    "合并、装机、发布、上线：CI 或审查查不到的放 A，「前提未核」写缺哪项，他要单独回；并进别条的也要写。选版、定稿：推荐或依据里写先看预览。",
    "有「之后的消息」这一栏的，写那几条说了什么、会不会改变判断（原文在 waiting.json 里它的 userAfter）；快照只带最后 2 条，"
    "超过 2 条的写明只看了最后 2 条。判为假等待、下一批的不用填。",
    "「不在内」写这次没授权的事。candidates.md 末尾「已接着做」的：去会话核过，它确实又问了新的一问、还没人答，才照样子补一条"
    "（id、问的是和该填的栏）；只是做到一半停住，或被他打断的，不进清单，给他看的那段后面提一句就行。",
]
# 组：清单上的标题；必填的栏；「都按推荐」拿它怎么办，或为什么不管它。
GROUPS = {
    "A": ("一句话能定（{} 条）", "要定什么 推荐 依据 风险 回这句话", "按表里那句话转达"),
    "B": ("要你亲手做（{} 件）", "要定什么 回这句话", "要亲手做"),
    "C": ("我已代验，等你同意后转给对应会话（{} 条）\n\n你回「转达代验结果」，我把下面每条原样发给对应会话；末尾写了「不管」的，要你单独回。", "看到什么 依据", "转达代验结果"),
    "D": ("单独问，不接受批量（{} 条）", "要定什么 推荐 风险", "要单独回"),
    "E": ("之前已暂停、仍停着（{} 个，不再问）", "", "先停着，不问"),
    "F": ("建议记进忽略名单（{} 个）\n\n你回「F 组记忽略」，我只记名单，以后不再列；不归档，不给这些会话发消息。", "依据", "记忽略"),
}
BATCH = ("A", "C", "F")
A_LIMIT = 12
# 必填的栏怎么才算写了，没写对时告诉 agent 怎么改。
HOW = {
    "要定什么": (r"\S", "一句话写清是哪件事的哪个决定；B 组写做什么、在哪做"),
    "推荐": (r"(?!不给推荐|拿不准)\S|.{3,4}[：:，, ]+\S{2}", "推荐哪个，会话自己推荐了的照它写；没依据写「不给推荐：原因」，不确定写「拿不准：原因」"),
    "依据": (r"\S", "会话里哪句话、哪个事实；C 组写什么时候怎么看的、证据在哪；F 组写为什么可以忽略"),
    "风险": (r"[低中高](?:风险)?[：:，, ]+\S{2}", "「低：…」「中：…」或「高：…」，说照推荐做会出什么事、能不能撤回"),
    "回这句话": (r"\S", "那个会话能直接认的原话；B 组写他做完回哪句"),
    "看到什么": (r"(?:通过|部分|不对|没验)[：:，, ]+\S{2}", "「通过：…」「部分：…」「不对：…」或「没验：…」，写具体看到了什么"),
    "之后的消息": (r"\S", "那几条说了什么、会不会改变判断；快照只带最后 2 条，超过 2 条的写明只看了最后 2 条"),
}
# 硬清单：每类一条，只认词，宁可多拦；误拦的写「没碰硬清单」放行，不往这里加词。
HARD = {
    "删数据": r"删|清空|清理|清库|清除|移除|覆盖(?!率|面|范围)|(?<![理厘看说问讲弄搞分算])清(?:一下(?!思路|头绪)|掉)|\b(?:delete|drop)\b",
    "停服或下线": r"停服|停机|停用|停掉|关停|下线|下架",
    "花钱": r"花钱|付费|付款|购买|充值|续费|订阅|下单|\d ?元",
    "对外发消息": r"发群|群里|群发|发[给到送]|发.{0,4}(?:邮件|通知|消息)|(?:写|发).{0,4}飞书|飞书文档|云文档"
    r"|推(?:送?[给到])(?![下明后我你]).{0,6}(?:群|人(?!数)|客户|用户|同事|大家)",
    "新建或轮换密钥": r"密钥|令牌|凭据|密码|轮换|\b(?:key|token|secret)\b",
    "转公开或改权限": r"公开|开源|权限|开放给.{0,6}(?:人|大家|客户|用户|同事|外部|公众)|对外(?:开放(?!时间)|可见|展示)|公布|\bpublic\b",
    "写真实业务数据": r"业务数据|(?:线上|生产|正式|真实).{0,2}(?:数据|库|表|环境)",
    "改已定内容或全局规则": r"已定|锁定|验收过|全局.{0,4}(?:规则|配置)|改.{0,4}规则|(?:CLAUDE|AGENTS)\.md",
}
SHIP = re.compile(r"合并(?!成)|装机|发布|上线|部署|\b(?:merge|deploy|release)\b", re.I | re.A)
PICK = re.compile(r"选版|定稿|哪一?版|[两三四]版|[选用][甲乙丙丁]")
# 「不用」「不选」后面跟的是别的选项（名字由 check_item 拼进来）：整句只有这个，等于没说代价。
ELSE = "(?:另外?[一两三几]?[个版种]|其他的?|别的)(?:案例|方案)?|[甲乙丙丁]版?|(?:会话)?的?推荐|[和或]"
UNSURE = re.compile("不给推荐|拿不准")
ADVISED = re.compile("(?<!没有)(?<![不没无未给])推荐")
GRAVE = re.compile(
    "^高|(?:不能|无法|没法|不可|不好|(?<!不)难以?)再?(?:撤|恢复|找回|挽回)|不可逆|[撤收找救]不回|(?:撤回|恢复|挽回)不了"
)


def texts(message):
    content = message.get("content")
    if isinstance(content, str):
        return [content]
    return [
        block.get("text", "")
        for block in content or []
        if isinstance(block, dict) and block.get("type") == "text"
    ]


def acted(message):
    """这条助手记录算不算会话动过：要有答复文字或工具调用。只有思考、空的、宿主代写的都不算。

    弹选择题（AskUserQuestion）也不算：那是在等他答，等结果回来了才算（见 read_log）。
    """
    if message.get("model") == "<synthetic>":
        return False
    content = message.get("content")
    if isinstance(content, str):
        return bool(content.strip())
    return any(
        isinstance(block, dict)
        and (
            (block.get("type") == "tool_use" and block.get("name") != "AskUserQuestion")
            or (block.get("type") == "text" and str(block.get("text") or "").strip())
        )
        for block in content or []
    )


def blocks(message, kind):
    content = message.get("content")
    return [
        block
        for block in (content if isinstance(content, list) else [])
        if isinstance(block, dict) and block.get("type") == kind
    ]


def asked(block):
    """这次工具调用是不是在问他：是就返回问的内容，不是返回 None。"""
    given = block.get("input") if isinstance(block.get("input"), dict) else {}
    name = str(block.get("name") or "")
    if name == "AskUserQuestion":
        questions = given.get("questions")
        words = [
            str(item.get("question") or "")
            for item in (questions if isinstance(questions, list) else [])
            if isinstance(item, dict)
        ]
        return " ".join(" ".join(words).split())[:400] or "（没读到问题内容）"
    if name.endswith("wrap_up") and isinstance(given.get("ask"), str):
        return " ".join(given["ask"].split())[:400] or None
    return None


def step_of(message):
    """这条助手记录做了什么，一句话：答复的开头，或调用了哪个工具。"""
    tools = blocks(message, "tool_use")
    if tools:
        given = tools[-1].get("input") if isinstance(tools[-1].get("input"), dict) else {}
        about = " ".join(str(given.get("description") or "").split())[:60]
        return f"调用 {tools[-1].get('name')}" + (f"（{about}）" if about else "")
    words = " ".join(" ".join(texts(message)).split())
    return f"答复「{words[:80]}{'…' if len(words) > 80 else ''}」"


def user_words(entry):
    """这一行如果是用户本人（或别的会话代转）的话，返回文字；否则返回 None。"""
    if entry.get("type") != "user" or entry.get("isSidechain") or entry.get("isMeta"):
        return None
    if entry.get("turnOrigin") == "host_synthetic":
        return None
    # 逐块看：宿主会在本人的话前面插一块提醒，只丢掉注入的那几块。
    words = [text.strip() for text in texts(entry.get("message", {}))]
    return "\n".join(text for text in words if text and not text.startswith(NOT_USER)) or None


def read_log(paths):
    """按先后读同一会话的几份记录，返回（最后一次带「当前状态」的答复，其后的用户消息，读不了的行数）。

    答复里的 moved：最后一句本人的话之后，会话动过没有（助手答复或工具调用）。
    reply：状态行之后本人最后说的那句（别的会话转来的不算），peer：之后收到过几条别的会话的消息。
    relay：之后收到过几条驿窗转来的消息（审核意见、出错通知、别的 agent 的话），也不算他的回复。
    这几项看状态行之后的全部消息，不受只留最后两条的限制。
    asking：状态行之后会话又问了、还没人答的那一问。弹选择题的，有结果就算答了；收尾框（wrap_up）里带一问的，
    出了新状态行就照状态行算。两种都是他又说了话就不再算。
    step：会话最后动的那一步。
    """
    last, after, bad, moved, copied = None, [], 0, False, set()
    reply, peer, relay, asking, step = None, 0, 0, None, None
    for path in paths:
        seen = set()
        with open(path, errors="replace") as handle:
            for line in handle:
                try:
                    entry = json.loads(line)
                except ValueError:
                    bad += 1
                    continue
                if entry.get("isSidechain"):
                    continue
                # 换记录文件时，旧文件的内容会原样抄进新文件：前面的文件读过的行不再算一次。
                if entry.get("uuid") in copied:
                    continue
                seen.add(entry.get("uuid"))
                if entry.get("type") == "assistant":
                    # 宿主代写的答复（额度用尽之类）、只有思考或空的记录不算会话动过。
                    message = entry.get("message", {})
                    if acted(message):
                        moved = True
                        step = {"at": entry.get("timestamp") or "", "text": step_of(message)}
                    for text in texts(message):
                        # 取这条答复里最后一次出现的状态行：正文里可能先引用了别的会话的状态。
                        marks = list(STATUS.finditer(text))
                        if not marks:
                            continue
                        found = marks[-1]
                        then = NEXT.search(text, found.end())
                        last = {
                            "at": entry.get("timestamp") or "",
                            "word": found.group(1).strip(),
                            "status": found.group(2).strip()[:300],
                            "next": (then.group(1).strip() if then else "")[:400],
                        }
                        after, moved, reply, peer = [], False, None, 0
                        relay, asking, step = 0, None, None
                    for block in blocks(message, "tool_use"):
                        question = asked(block)
                        if question:
                            asking = {
                                "at": entry.get("timestamp") or "",
                                "text": question,
                                "call": block.get("id") if block.get("name") == "AskUserQuestion" else None,
                            }
                        elif str(block.get("name") or "").endswith("wrap_up"):
                            asking = None
                else:
                    for block in blocks(entry.get("message", {}), "tool_result"):
                        if asking and asking["call"] and block.get("tool_use_id") == asking["call"]:
                            # 他答了才算接着做；选择题被关掉或中断的（结果是出错）不算。
                            if not block.get("is_error"):
                                moved = True
                                step = {"at": entry.get("timestamp") or "", "text": "他答了会话弹的选择题"}
                            asking = None
                    words = user_words(entry)
                    if words and last:
                        shell = RELAYED.match(words)
                        relayed = bool(shell and HUD_RELAYS.match(shell.group(1).strip()))
                        after.append(
                            {
                                "at": entry.get("timestamp") or "",
                                "text": words[:160],
                                "peer": words.startswith(PEER),
                            }
                        )
                        if after[-1]["peer"]:
                            peer += 1
                        elif relayed:
                            relay += 1
                        else:
                            reply, moved, asking, step = after[-1], False, None, None
        copied |= seen - {None}
    if last:
        last.update(moved=moved, reply=reply, peer=peer, relay=relay, asking=asking, step=step)
    return last, after, bad


class Refused(Exception):
    """这一步不能做：把原因说清楚就停，不抛栈。"""


def short(session_id):
    return session_id.replace("local_", "")[:8]


def local_time(stamp):
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return stamp
    return moment.astimezone().strftime("%m-%d %H:%M")


def plain(text):
    """全半角统一、压成一行：认编号和认词用。"""
    return " ".join(unicodedata.normalize("NFKC", text).split())


def tidy(value):
    """工作单一栏填的内容，压成一行；「无」这类占位当没写。"""
    text = " ".join(str(value or "").split())
    return "" if text in ("无", "否", "略", "待定", "-") else text


def squash(text):
    """只留字：同一句话，多个标点、换个空格还是同一句。"""
    return "".join(filter(str.isalnum, plain(text))) or plain(text)


def stop(text):
    return text if text[-1:] in "。！？!?…" else text + "。"


def days_since(stamp, now):
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return round((now - moment.timestamp()) / 86400, 1)


def load_ignored(inbox_dir):
    path = os.path.join(inbox_dir, "ignore.json")
    if not os.path.exists(path):
        return {}
    with open(path) as handle:
        return {item["id"]: item for item in json.load(handle).get("items", [])}


def listed_before(inbox_dir):
    """最近一份清单里出现过的会话 id（前 8 位）。"""
    # 按文件名里的日期和序号取最新一份：转达、回读会往旧清单里添字，修改时间不准。
    lists = glob.glob(os.path.join(inbox_dir, "拍板清单-*.md"))
    lists.sort(key=lambda path: [int(number) for number in re.findall(r"\d+", os.path.basename(path))])
    if not lists:
        return None, set()
    with open(lists[-1], errors="replace") as handle:
        body = handle.read()
    return os.path.basename(lists[-1]), set(re.findall(r"local_([0-9a-f]{8})\b", body))


def scan(meta_dir, projects_dir, days, now, only=None):
    """读会话元数据和记录，返回（所有带状态行的会话，跳过的计数）。"""
    logs = {
        os.path.basename(path)[: -len(".jsonl")]: path
        for path in glob.glob(os.path.join(projects_dir, "*", "*.jsonl"))
    }
    metas = []
    for path in glob.glob(os.path.join(meta_dir, "**", "local_*.json"), recursive=True):
        try:
            with open(path) as handle:
                metas.append(json.load(handle))
        except (ValueError, OSError):
            continue
    children = {}
    for meta in metas:
        parent = (meta.get("spawnedFrom") or {}).get("sessionId")
        if parent and not meta.get("isArchived"):
            children.setdefault(parent, []).append(meta)
    rows = []
    skipped = {"已归档": 0, "太久没动": 0, "找不到记录": 0, "没写状态行": 0, "坏行": 0}
    for meta in metas:
        session_id = meta.get("sessionId", "")
        if only is not None and short(session_id) not in only:
            continue
        if meta.get("isArchived"):
            skipped["已归档"] += 1
            continue
        current = next(
            (
                meta[key]
                for key in ("lastAssistantCliSessionId", "cliSessionId")
                if meta.get(key) in logs
            ),
            None,
        )
        # 会话换过记录文件的，旧文件排在前面一起读：有的话只留在旧文件里。
        older = [
            name
            for name in meta.get("priorCliSessionIds") or []
            if isinstance(name, str) and name != current
        ]
        files = [logs[name] for name in older + [current] if name in logs]
        if not files:
            skipped["找不到记录"] += 1
            continue
        written = max(os.path.getmtime(file) for file in files)
        if now - written > days * 86400:
            skipped["太久没动"] += 1
            continue
        last, after, bad = read_log(files)
        skipped["坏行"] += bad
        if not last:
            skipped["没写状态行"] += 1
            continue
        cwd = meta.get("cwd") or ""
        rows.append(
            {
                "id": session_id,
                "id8": short(session_id),
                "title": meta.get("title") or "（无标题）",
                "project": "（无文件夹）"
                if "scratch-workspaces" in cwd
                else os.path.basename(cwd.rstrip("/")),
                "word": last["word"],
                "status": last["status"],
                "next": last["next"],
                "statusAt": last["at"],
                "stoppedDays": days_since(last["at"], now),
                "busy": (now - written) < BUSY_SECONDS,
                "userAfter": after[-2:],
                "movedAfter": last["moved"],
                "reply": last["reply"],
                "peerAfter": last["peer"],
                "relayAfter": last["relay"],
                "asking": last["asking"],
                "lastStep": last["step"],
                "prs": [
                    {"n": pr.get("prNumber"), "state": pr.get("state")}
                    for pr in meta.get("prs") or []
                ],
                "parent": short((meta.get("spawnedFrom") or {}).get("sessionId") or ""),
                "children": [
                    {"id8": short(child["sessionId"]), "title": child.get("title")}
                    for child in children.get(session_id, [])
                ],
            }
        )
    rows.sort(key=lambda row: row["statusAt"], reverse=True)
    return rows, skipped


def asked_at(row):
    return (row.get("asking") or {}).get("at")


def sift(rows, ignored, before, now=None):
    """去假：返回（留下的，筛掉的计数）。"""
    now = now or time.time()
    dropped = {"已交给下游会话": 0, "你已回复、还在做": 0, "你已回复、会话已接着做": 0, "在忽略名单里": 0}
    kept = []
    for row in rows:
        if row["word"] not in WAITING:
            continue
        if row["children"]:
            dropped["已交给下游会话"] += 1
            continue
        row["replyUnanswered"] = row["taken"] = False
        # 回过话、但会话又问了一问还没人答的，不管隔了多久都还在等他，不按回复筛。
        if row.get("reply") and not row.get("asking"):
            waited = days_since(row["reply"]["at"], now)
            if waited is None or waited * 24 < STALE_REPLY_HOURS:
                dropped["你已回复、还在做"] += 1
                continue
            # 回的话被接走了：之后会话动过，而且没有再出「等你」的状态行（出了的话，上面这句回复就不在状态行之后了）。
            if row.get("movedAfter"):
                dropped["你已回复、会话已接着做"] += 1
                row["taken"] = True
                continue
            row["replyUnanswered"] = True
        mark = ignored.get(row["id"])
        if mark and mark.get("statusAt") == row["statusAt"] and mark.get("askedAt") == asked_at(row):
            dropped["在忽略名单里"] += 1
            continue
        row["prDone"] = bool(row["prs"]) and all(
            pr["state"] in ("MERGED", "CLOSED") for pr in row["prs"]
        )
        row["listedBefore"] = row["id8"] in before
        kept.append(row)
    return kept, dropped


def render(kept, dropped, skipped, total_waiting, last_list, taken=()):
    lines = [
        f"# 拍板清单候选（{time.strftime('%Y-%m-%d %H:%M')}）",
        "",
        f"停在「等你」的会话 {total_waiting} 个；筛掉 "
        + "、".join(f"{name} {count}" for name, count in dropped.items())
        + f"；留下 {len(kept)} 个。",
        "没看的：" + "、".join(f"{name} {count}" for name, count in skipped.items()) + "。",
        f"上一份清单：{last_list or '没有'}。",
        "",
        "这是候选，不是清单：下面每条都要你自己看过，再填进同目录的 工作单.json（怎么填写在它开头）。",
        "",
        "## 上一份清单里没有的",
    ]
    fresh = [row for row in kept if not row["listedBefore"]]
    seen = [row for row in kept if row["listedBefore"]]
    for row in fresh:
        flags = flag_text(row)
        lines += [
            "",
            f"### {row['title']}",
            f"- 会话：`{row['id']}`｜项目：{row['project']}｜〔{row['word']}〕"
            f"｜停在 {local_time(row['statusAt'])}（{row['stoppedDays']} 天）{flags}",
            f"- 状态：{row['status']}",
            f"- 下一步：{row['next']}",
        ]
        if row.get("asking"):
            lines.append(f"- 又问的（{local_time(row['asking']['at'])}）：{row['asking']['text']}")
    lines += ["", "## 上一份清单里已经有的（只列一行）", ""]
    for row in seen:
        lines.append(
            f"- `{row['id']}` {row['title']}｜〔{row['word']}〕｜{row['stoppedDays']} 天"
            f"{flag_text(row)}｜"
            + (f"又问的：{row['asking']['text'][:70]}" if row.get("asking") else row["next"][:70])
        )
    if taken:
        lines += [
            "",
            "## 你已回复、会话已接着做的（已筛掉，列出来备查）",
            "",
            "脚本只看会话动过没有，看不出做完没有。去会话核过，它确实又问了新的一问、还没人答，才补进清单；"
            "只是做到一半停住，或被你打断的，不进清单，出清单时在后面提一句就行。",
            "",
        ]
        for row in taken:
            step = row.get("lastStep") or {}
            lines.append(
                f"- `{row['id']}` {row['title']}｜你回了「{quoted(row['reply']['text'])}」"
                f"｜最后一步（{local_time(step.get('at', ''))}）：{step.get('text') or '没读到'}"
            )
    return "\n".join(lines) + "\n"


def quoted(text, limit=40):
    """他回的那句话：去掉驿窗的外壳，压成一行。"""
    found = RELAYED.match(text)
    return " ".join((found.group(1) if found else text).split())[:limit]


def flag_text(row):
    flags = []
    if row.get("prDone"):
        flags.append("PR 都已合并或关闭，可能过期")
    if row["busy"]:
        flags.append("3 分钟内有写入，可能正在跑")
    if row.get("asking"):
        flags.append("会话又问了一问，还没人答")
    if row.get("replyUnanswered"):
        reply = row["reply"]
        flags.append(
            f"你 {days_since(reply['at'], time.time())} 天前回了「{quoted(reply['text'])}」，"
            "之后会话没有动过，可能没被接走"
        )
    if row.get("peerAfter"):
        more = "（快照里只带最后 2 条）" if row["peerAfter"] > 2 else ""
        what = f"：{row['peerSaid'].rstrip('。')}" if row.get("peerSaid") else ""  # 出清单的看过那几条之后写的
        flags.append(f"之后收到过 {row['peerAfter']} 条别的会话的消息{more}{what}")
    if row.get("relayAfter"):
        flags.append(f"之后收到过 {row['relayAfter']} 条驿窗转来的消息，不是他回的话")
    if row["prs"]:
        names = {"OPEN": "开着", "MERGED": "已合并", "CLOSED": "已关闭"}
        flags.append(
            "PR " + "、".join(f"#{pr['n']} {names.get(pr['state'], pr['state'])}" for pr in row["prs"])
        )
    return "｜" + "；".join(flags) if flags else ""


def step_asked(row):
    """它现在等的那一句：又问了新的一问就用新的，否则用下一步。"""
    return (row.get("asking") or {}).get("text") or row["next"] or row["status"]


def save(path, content):
    """只有本机这个账号能读。先写旁边再换上，写到一半断了原来那份还在。"""
    aside = f"{path}.{os.getpid()}.tmp"
    with open(os.open(aside, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
        handle.write(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=1))
    os.replace(aside, path)


@contextlib.contextmanager
def turn(path):
    """同一份工作单一次只让一个命令改：两边一起转，同一个会话会收到两遍。锁的是它所在的目录，不留锁文件。"""
    folder = os.open(os.path.dirname(os.path.abspath(path)) or ".", os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)
        yield
    finally:
        os.close(folder)


def cmd_collect(args):
    now = time.time()
    rows, skipped = scan(args.meta_dir, args.projects_dir, args.days, now)
    last_list, before = listed_before(args.inbox_dir)
    kept, dropped = sift(rows, load_ignored(args.inbox_dir), before, now)
    total = sum(1 for row in rows if row["word"] in WAITING)
    out = args.out or os.path.join(args.inbox_dir, "runs", time.strftime("%Y-%m-%d-%H%M"))
    os.makedirs(out, exist_ok=True)
    kept_ids = [row["id"] for row in kept]
    with open(os.path.join(out, "waiting.json"), "w") as handle:
        json.dump(
            {"generatedAt": time.strftime("%F %T"), "skipped": skipped, "kept": kept_ids, "rows": rows},
            handle,
            ensure_ascii=False,
            indent=1,
        )
    with open(os.path.join(out, "candidates.md"), "w") as handle:
        handle.write(render(kept, dropped, skipped, total, last_list, [row for row in rows if row.get("taken")]))
    where, sheet = (os.path.join(os.path.abspath(out), name) for name in ("waiting.json", "工作单.json"))
    entries = []
    for row in kept:
        stopped = f"〔{row['word']}〕{row['status']}（{row['stoppedDays']} 天）"
        filled = (row["id"], row["title"], row["project"], step_asked(row), stopped, flag_text(row).lstrip("｜"))
        entries.append({**dict(zip(FILLED, filled)), **{name: [] if name == "选项" else "" for name in BLANKS}})
        if row["peerAfter"]:
            entries[-1]["之后的消息"] = ""
    counts = {"文件": where, "天数": args.days, "等你": total, "筛掉": dropped, "没看": skipped}
    save(sheet, {"说明": GUIDE, "快照": counts, "条目": entries})
    print(f"等你 {total}｜筛掉 {dropped}｜留下 {len(kept)}｜没看 {skipped}")
    print(os.path.join(out, "candidates.md"))
    print(f"下一步：读完 candidates.md，按工作单里的「说明」逐条填好，再跑 list {shlex.quote(sheet)}")
    return 0


def load_snapshot(path):
    with open(path) as handle:
        return {row["id8"]: row for row in json.load(handle)["rows"]}


def wrote_there(old, new):
    """出清单以后，他自己在那个会话里回的话；没回过是空的。"""
    his = new and new["reply"] != old.get("reply") and new["reply"]
    return " ".join(his["text"].split())[:60] if his else ""


def asks_anew(old, new):
    """它又停下来等他了：问的可能已经不是原来那一问。"""
    return new["statusAt"] != old["statusAt"] and new["word"] in WAITING or bool(new["asking"]) and asked_at(new) != asked_at(old)


def compare(args, now):
    before = load_snapshot(args.since)
    ids = [short(item) for item in args.ids]
    unknown = [item for item in ids if item not in before]
    if unknown:
        raise SystemExit("快照里没有这些会话：" + " ".join(unknown))
    rows, _ = scan(args.meta_dir, args.projects_dir, 3650, now, only=set(ids))
    current = {row["id8"]: row for row in rows}
    result = []
    for item in ids:
        old, new = before[item], current.get(item)
        if new is None:
            result.append((item, old, None, "找不到了（可能已归档）"))
        elif new["statusAt"] != old["statusAt"]:
            result.append((item, old, new, "出了新状态"))
        elif new["asking"] and asked_at(new) != asked_at(old):
            result.append((item, old, new, "又问了新的一问"))
        elif old.get("asking") and not new["asking"]:
            result.append((item, old, new, "上次问的那一问已经不在等了"))
        elif new["userAfter"] and new["userAfter"][-1:] != old["userAfter"][-1:]:
            his = wrote_there(old, new)
            result.append((item, old, new, "收到了新消息" + (f"（他在那边回了「{his}」）" if his else "") + "，还没出新状态"))
        else:
            result.append((item, old, new, ""))
    return result


def load_sheet(path):
    """返回（工作单，原文，快照）；写坏了的说清第几行、哪一栏。"""
    try:
        with open(path) as handle:
            text = handle.read()
        sheet = json.loads(text)
        with open(sheet["快照"]["文件"]) as handle:
            snapshot = json.load(handle)
        sheet["条目"][:0] + snapshot["kept"][:0] + snapshot["rows"][:0]  # 三样都得是列表
        return sheet, text, snapshot
    except json.JSONDecodeError as error:
        name = (re.findall(r'"([^"\n]*)"\s*:', error.doc[: error.pos]) or ["开头"])[-1]
        hint = "常见的是少了逗号，或话里的英文双引号没换成「」"
        raise Refused(f"工作单第 {error.lineno} 行写坏了，在「{name}」这一栏附近（{error.msg}）。{hint}。")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Refused(f"{path} 打不开，或者不是 collect 写的工作单（{error!r}）。")


def read_items(sheet, snapshot):
    """工作单的条目对上快照里的会话。home：它在清单上归的那一条（并进别条的指那一条）；members：一条管着的几个会话。"""
    rows, items = {row["id"]: row for row in snapshot["rows"]}, []
    for entry in sheet["条目"]:
        row, item = rows[entry["id"]], {name: tidy(entry.get(name)) for name in BLANKS + EXTRAS}
        item.update(id=row["id"], row={**row, "peerSaid": item["之后的消息"]}, entry=entry)
        item["选项"] = [(tidy(one["名"]), tidy(one["代价"])) for one in entry.get("选项") or []]
        item["回这句话"] = re.sub(r"^「([^「」]*)」$", r"\1", item["回这句话"])
        # 会话的原话取快照里的，不认改写过的；补进来的，快照里那句已经答过了，才用填的。
        item["问的是"] = tidy(entry.get("问的是")) if row.get("taken") else step_asked(row)
        # 转给它时引的那一问。硬清单也查这一段：状态行里常写着下一步没写的事。
        item["原问"] = item["问的是"] if row.get("asking") or row.get("taken") else stop(row["status"]) + row["next"]
        items.append(item)
    for item in items:
        target = short(item["并入"])
        item["home"] = next((one for one in items if one["row"]["id8"] == target), None) if target else item
    for item in items:
        item["members"] = [one for one in items if one["home"] is item]
    return items


def check_item(item):
    """这一条填得对不对：逐个说缺什么、怎么改。"""
    own, home, places = item["组"], item["home"], [name for name in PLACES if item[name]]
    if len(places) != 1 or (own and own not in GROUPS):
        yield f"去处要在 {'／'.join(PLACES)} 里恰好填一个，组只能是 A～F；现在填了{'、'.join(places) or '零个'}"
        return
    if item["并入"] and not (home and home["组"]):
        yield "「并入」要填另一条的 id，而且那一条自己有组"
        return
    heard, stuck = item["row"].get("peerAfter") and (own or item["并入"]), item["row"].get("replyUnanswered")
    if stuck and (home or item)["组"] in ("A", "C", "D"):
        yield "他已经回过这一条，会话没接走：不用他再定一遍，放 B 组"
        return
    needs = [name for name in (GROUPS[own][1].split() if own else []) if not (stuck and name == "回这句话")]
    for name in needs + ["之后的消息"] * bool(heard):
        if not re.match(HOW[name][0], item[name]):
            yield f"「{name}」" + (f"写的「{item[name]}」不够" if item[name] else "没写") + f"：{HOW[name][1]}"
    if not item["问的是"]:
        yield "「问的是」没写：补进来的会话，写清它现在等的是哪一问"
    if own == "D" and len(item["选项"]) < 2:
        yield "「选项」至少写两个，各带代价"
    topic = re.sub(r"\W", "", item["要定什么"] + item["row"]["status"])
    others = "|".join([ELSE, *(re.sub(r"^[选用](?=.)|[（(].*|\W", "", name) for name, _ in item["选项"])])
    for name, cost in item["选项"]:
        # 前面只许带要定的那件事（「第 3 章」不用案例二），后面多一个字的内容都放行：宁可漏拦，不要误拦。
        idle = re.fullmatch(f"(.*?)(?:不[用选要按]|用不了)(?:{others})+[了走]?", re.sub(r"\W", "", cost))
        if idle and idle[1] in topic:
            yield f"「{name}」的代价「{cost}」，这没说代价：写选了它会丢掉什么；没看到内容写「代价不明，要先看…」"
    deal = f"{item['要定什么']}。{item['回这句话']}"
    # agent 写得含糊也拦得住：推荐、选项和会话自己的原话都认。
    words = plain("。".join([deal, item["推荐"], item["原问"], *(name for name, _ in item["选项"])]))
    hits = {kind: re.search(pattern, words, re.I | re.A) for kind, pattern in HARD.items()}
    hits = "、".join(f"{kind}：「{hit.group()}」" for kind, hit in hits.items() if hit)
    if hits and (home["组"] in BATCH or item["下一批"]) and not item["没碰硬清单"]:
        yield f"碰到硬清单（{hits}）：整条改放 D 组。确实没碰的，加一栏「没碰硬清单」写明理由，会写进清单给他看，他要单独回"
    elif own == "A" and GRAVE.search(item["风险"]):
        yield f"「风险」写的是「{item['风险']}」：风险高、撤不回的不能一句话定，整条改放 D 组"
    elif own == "A" and SHIP.search(deal) and not item["前提未核"]:
        yield "定的是合并、装机、发布或上线：前提都过的改填「假等待」，由会话自己做；CI 或审查查不到的，「前提未核」写缺哪项"
    if own == "A" and item["推荐"].startswith("不给推荐") and ADVISED.search(item["原问"]):
        yield ("这个会话自己写了推荐：照它的写，没说理由的在「依据」里注明。没说理由、没看过内容，都不算不给推荐的原因；"
               "你有反对它的理由，才写「拿不准：理由」")
    if own == "A" and PICK.search(deal + item["问的是"]) and not re.search("先.{0,6}预览", item["推荐"] + item["依据"]):
        yield "是选版或定稿：在「推荐」或「依据」里写明先看预览"


def check_sheet(sheet, text, snapshot):
    """工作单哪里不对，逐条列出来；空的就是可以出清单。先看栏和 id 写对没有，对了再看填得对不对。"""
    names = {row["id"]: f"「{row['title']}」（{row['id8']}）" for row in snapshot["rows"]}
    allowed = snapshot["kept"] + [row["id"] for row in snapshot["rows"] if row.get("taken")]
    ids, problems = [], []
    for n, entry in enumerate(sheet["条目"], 1):
        one = entry.get("id") if isinstance(entry, dict) else None
        if one not in allowed or one in ids:
            problems.append(f"「条目」第 {n} 条的 id 写了两遍，或不是候选：照 collect 写的抄；要补的只能是「已接着做」里的")
            continue
        ids.append(one)
        for name in (name for name in entry if name not in FILLED + BLANKS + EXTRAS):
            at = text.find(f'"{name}"', text.find(one))
            line = f"第 {text.count(chr(10), 0, at) + 1} 行" if at > 0 else ""
            problems.append(f"{names[one]}：{line}「{name}」不是工作单的栏，只能用 {'、'.join(BLANKS + EXTRAS[:2])}")
        options = entry.get("选项") or []
        for option in options if isinstance(options, list) else [f"{options}（外面要套一层 [ ]）"]:
            if not (isinstance(option, dict) and tidy(option.get("名")) and tidy(option.get("代价"))):
                problems.append(f"{names[one]}：「选项」里的 {option} 要有「名」和「代价」，看不到内容写「代价不明，要先看…」")
    problems += [f"{names[one]}：工作单里没有这一条，候选一个都不能少" for one in snapshot["kept"] if one not in ids]
    if problems:
        return problems
    items = read_items(sheet, snapshot)
    problems = [f"{names[item['id']]}：{words}" for item in items for words in check_item(item)]
    now = sorted((item["row"] for item in items if item["组"] == "A"), key=lambda row: row["statusAt"], reverse=True)
    if len(now) > A_LIMIT:
        oldest = "、".join(row["title"] for row in now[A_LIMIT:])
        problems.append(f"A 组有 {len(now)} 条，一次最多 {A_LIMIT} 条：停得最久的 {oldest} 清掉「组」，「下一批」填「是」")
    if len(now) < A_LIMIT and any(item["下一批"] for item in items):
        problems.append(f"A 组没满 {A_LIMIT} 条，不能留「下一批」")
    return problems


def alone(item):
    """「都按推荐」为什么管不到这一条；管得到的是空的。并进来的几个会话也算在内。"""
    if unchecked(item):
        return "前提未核，要单独回"
    if item["组"] not in BATCH:
        return GROUPS[item["组"]][2]
    if any(one["没碰硬清单"] for one in item["members"]):
        return "有硬清单上的词，要单独回"
    return "清单没给推荐，要单独回" if UNSURE.match(item["推荐"]) else ""


def unchecked(item):
    """没核到的前提；是并进来的那条的，写明是哪一条。"""
    gaps = [(one["前提未核"], "" if one is item else f"（{one['row']['title']}）") for one in item["members"]]
    return "；".join(gap + whose for gap, whose in gaps if gap)


def batch_of(items):
    """「都按推荐」管到的编号。清单末尾那句和 relay --bulk 都从这里算，两处不会说法不一。"""
    return [item["编号"] for item in items if item["组"] and not alone(item)]


def scope_line(items):
    covered = batch_of(items)
    codes = {group: "、".join(code for code in covered if code[0] == group) for group in BATCH}
    yes = "，".join(f"{codes[group]} {GROUPS[group][2]}" for group in BATCH if codes[group])
    left = sorted((item for item in items if item["组"] and item["编号"] not in covered), key=lambda item: item["组"])
    no = "、".join(f"{item['编号']}（{alone(item)}）" for item in left)
    return f"回「都按推荐」管到：{yes or '没有'}。不管：{no or '没有'}。"


def titled(row, chat):
    """会话在对话里做成链接，存档里写完整 id（下一次收集靠它认）。"""
    return f"[{row['title']}](#{row['id']})" if chat else f"{row['title']} `{row['id']}`"


def entry_line(item, chat):
    """清单上的一条；A 组是表格的一行。"""
    code, group, reply, gaps = item["编号"], item["组"], f"「{item['回这句话']}」", unchecked(item)
    where = "、".join(titled(one["row"], chat) for one in item["members"])
    costs = "；".join(f"{name}：{cost}" for name, cost in item["选项"])
    advice = item["推荐"] if UNSURE.match(item["推荐"]) else item["推荐"] and f"推荐：{item['推荐']}"
    notes = [advice, item["依据"] and f"依据：{item['依据']}", costs if group == "A" else gaps and f"前提未核：{gaps}"]
    for one in item["members"]:
        notes += [flag_text(one["row"]).lstrip("｜"), one["没碰硬清单"] and f"没碰硬清单：{one['没碰硬清单']}"]
    note = "".join(stop(words) for words in notes if words)
    if group == "A":
        if gaps:
            merging = any("合并" in one["要定什么"] + one["回这句话"] + one["问的是"] for one in item["members"] if one["前提未核"])
            code = f"{code}（{'会合并，' if merging else ''}前提未核：{gaps}）"
        if alone(item):
            reply = f"{reply}（单独回，不在「都按推荐」内）"
        cells = [code, f"{where}：{item['要定什么']}" if chat else item["要定什么"], note, item["风险"], reply]
        return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells + [where] * (not chat)) + " |"
    todo = f"，做完回{reply}。"
    if item["row"].get("replyUnanswered"):     # 不替他重发：那句话可能还排着队，两边各发一次就重了
        todo = f"：去那个会话看一眼，没接走就在那里再发一次「{quoted(item['row']['reply']['text'], None)}」。"
    return f"- {code} " + {
        "B": f"{item['要定什么']}{todo}{note}{where}",
        "C": f"{stop(item['看到什么'])}{note}{where}",
        "D": f"{stop(item['要定什么'])}{note}风险：{stop(item['风险'])}可回：{stop(costs)}{where}",
        "E": where + (f"｜{note}" if any(one["之后的消息"] for one in item["members"]) else ""),
        "F": f"{where}｜停在：{stop(item['问的是'][:70])}{note}",
    }[group]


def sections(items, groups, chat):
    """按组排开；没有的组不写。"""
    lines, heads = [], ["编号", "要定什么", "推荐和依据", "风险", "你回这句话"] + ["会话"] * (not chat)
    table = ["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads)]
    for group in groups:
        mine = [entry_line(item, chat) for item in items if item["组"] == group]
        if mine:
            lines += ["", f"## {group} 组：{GROUPS[group][0].format(len(mine))}", "", *(table * (group == "A")), *mine]
    return lines


def tally(items, snapshot, counts, chat):
    """开头那段数：筛掉的、判掉的、没看的、剩下的。两份清单都用这一段，不会说法不一。"""
    count = {group: sum(item["组"] == group for item in items) for group in GROUPS}
    dropped, unseen = (
        "、".join(f"{name.replace('、', '')} {n}" for name, n in counts[part].items() if n) for part in ("筛掉", "没看")
    )
    fake = [f"{titled(item['row'], chat)}（{item['假等待']}）" for item in items if item["假等待"]]
    names = "；".join(fake) if len(fake) <= 5 or not chat else "名单和原因写在清单文件里"   # 对话里那份要一屏以内
    # 留到下一批的只写标题：写了 id，下次收集会当成已经问过他。
    later, added = [item["row"]["title"] for item in items if item["下一批"]], len(items) - len(snapshot["kept"])
    return (
        f"脚本筛掉 {sum(counts['筛掉'].values())} 个{f'（{dropped}）' if dropped else ''}。"
        + (f"核过还在等、补进来 {added} 个。" if added else "")
        + f"我判为假等待、没放进清单的 {len(fake)} 个{'：' if fake else ''}{names}。没看的：{unseen or '没有'}。"
        + f"剩 {len(items) - len(fake)} 个：今天要你回 {count['A'] + count['C'] + count['D']} 条，要你动手 {count['B']} 件，"
        + f"留到下一批 {len(later)} 个{'：' if later else ''}{'、'.join(later)}。"
    )


def render_list(items, snapshot, counts):
    """存档的那一份：一组一段，每条都写全。"""
    head = (
        f"来源：扫 {counts['天数']:g} 天内未归档的 Claude 桌面会话 {len(snapshot['rows']) + counts['没看']['没写状态行']} 个，"
        f"其中 {counts['等你']} 个停在「等你」。{tally(items, snapshot, counts, False)}"
    )
    lines = [f"# 拍板清单 · {time.strftime('%F')}", "", head, "常浩还没回复，下面全部未转达。", *sections(items, "ABCDEF", False)]
    return "\n".join([*lines, "", "## 批量答复范围", "", scope_line(items), ""])


def render_chat(items, snapshot, counts):
    """给他在对话里看的那一份：先把数说清，一屏以内。"""
    paused, forget = (sum(item["组"] == group for item in items) for group in "EF")
    return "\n".join(
        [
            f"{counts['等你']} 个会话停在「等你」。{tally(items, snapshot, counts, True)}",
            *sections(items, "ADBC", True),
            "",
            f"E 组（之前暂停的，不再问）{paused} 个，F 组（建议忽略，逐条写在清单文件里）{forget} 个。",
            scope_line(items),
        ]
    )


def fingerprint(sheet):
    """出清单那一刻的条目。之后改过一个字，他看到的和要转达的就对不上了。"""
    return hashlib.sha256(json.dumps(sheet["条目"], sort_keys=True).encode()).hexdigest()


def cmd_list(args):
    sheet, text, snapshot = load_sheet(args.sheet)
    if sheet.get("转达"):
        raise Refused("这份工作单已经转达过，不能改了重出；第二轮重跑 collect。")
    problems = check_sheet(sheet, text, snapshot)
    if problems:
        print(f"工作单有 {len(problems)} 处要改，清单没有出：\n- " + "\n- ".join(problems))
        return 1
    items, count = read_items(sheet, snapshot), {group: itertools.count(1) for group in GROUPS}
    for item in items:
        item["编号"] = f"{item['组']}{next(count[item['组']])}" if item["组"] else ""
    for item in items:
        item["entry"]["编号"] = item["home"]["编号"]  # 并进别条的跟那一条同号
    stem = os.path.join(os.path.abspath(args.inbox_dir), f"拍板清单-{time.strftime('%F')}")
    names = (f"{stem}{f'-{n}' if n > 1 else ''}.md" for n in itertools.count(1))
    path = next(name for name in names if not os.path.exists(name))
    os.makedirs(args.inbox_dir, exist_ok=True)
    save(path, render_list(items, snapshot, sheet["快照"]))
    sheet["清单"] = {"文件": path, "日期": time.strftime("%F"), "指纹": fingerprint(sheet)}
    save(args.sheet, sheet)
    print(render_chat(items, snapshot, sheet["快照"]))
    print("\n（以下给你看，不用转述）\n把上面这段原样给他看，然后停下等他回；他回之前不给任何会话发消息。")
    print(f"清单存在 {path}。他回了再跑：relay {shlex.quote(args.sheet)} --said '他的整句原话' --from '本会话标题'")
    print(f"他整批同意的加 --bulk 编号（「都按推荐」就是 --bulk {' '.join(batch_of(items)) or '（没有能批量的）'}）；"
          "他单独点到编号的不放进 --bulk，用 --each 编号=说它的那一小句，照抄；一条说了两处的写两遍。F 组没有话要转：说了忽略的写进 --bulk，别忽略、先留着的抄进 --aside。\n"
          "逐句读他的回复，每一小句都要有归处：换个说法的整批同意，照抄进 --agree；说的是这次不转的、或只是客气话，抄进 --aside。叫停、带条件、看不出管哪几条的，先问他。\n"
          "要单独回的几条，他没写编号、说的是内容的，再加 --named 编号=他指它用的那个词。")
    return 0


def known(name, items):
    """d3、D 3 都认成 D3；清单上没有的不猜。"""
    code = plain(name).upper().replace(" ", "")
    if code not in items:
        raise Refused(f"没有 {code} 这一条，编号写错了？有的是 {'、'.join(items)}。")
    return code


def pairs(values, items, flag):
    """读「编号=内容」。"""
    found = {}
    for value in values:
        name, _, words = value.partition("=")
        if not words.strip() or known(name, items) in found:
            raise Refused(f"{flag} 每条写成 编号=内容，一个编号只写一遍；这个不行：{value}")
        found[known(name, items)] = " ".join(words.split())
    return found


# 他写的编号。带字母的，后面是字、标点、英文词、别的编号都算（「D1 月底再发」「A1A3」「A2PR 先别合」），「A1.5」「a1b2c3d」「B2B」不算；
# 光写数字的，跟在编号后面才算（「A1、2」），「3 个」「2 号」不算，「选 A 2 天内弄完」也不算。两个编号之间这样连着的算一串，连字符和「到」是从几到几
COUNT = r"\s?(?:个|次|天|点|分|秒|小时|号|月|年|人|条|版|章|倍)"
CODE = re.compile(r"(?:(?<![A-Z0-9])|(?<=[A-F]\d)|(?<=[A-F]\d\d))(?:([A-F])(?: (?!\d+" + COUNT + r"))?(\d{1,2})(?=(?:[A-F]\d{1,2})*(?:[A-Z]{2,})?(?![A-Z0-9%]|\.\d))"
                  r"|(\d{1,2})(?![A-Z0-9%]|\.\d|" + COUNT + "))", re.I)
LINK = re.compile(r"\s?(?:([-~—–]{1,2}|[到至])|[、,/&和跟与及])\s?")
# 清单上教他回的那句整批同意，和两句之间的连接词。别的说法一概不猜，由 agent 照抄写明归谁
ALL_AS_ADVISED = re.compile(r"(?:以外|之外|除外|外)?(?P<rest>其余|其他|其它|剩下)?(?:全部|全|都|的|就)*按推荐(?:来|办|吧)*")
GLUE = re.compile(r"(?:和|跟|与|及|到|至|排?除了?|除外|以外|之外|外|然后|另外|还有|以及|但是?)*")
TURN = re.compile(r"但是?|不过")
EXCEPT = re.compile("(?<![删清移解免拆])除(?:(?:了|开|去)[^\1\n]{0,12}|\\s*)\1|\1\\s*(?:除外|以外|之外|外)")      # \1 是编号占的位置
ANYONE = re.compile(r"(?:推荐|可以|同意|没问题|好的?|行|OK|按|都|全部|其余|其他|就|这样|办|来|的|不要|要不)+", re.I)   # 谁都能说，不算称呼


def spots(words, said):
    """照抄的这段话在他整句里的位置，出现几次给几处；不是他的原话就一处没有。全半角、大小写、空白和标点不计。"""
    have = [(ch.upper()[:1], at) for at, ch in enumerate(said) if ch.isalnum()]
    want = "".join(ch.upper()[:1] for ch in plain(words) if ch.isalnum())
    if not want:        # 只回了个表情
        return [m.span() for m in re.finditer(re.escape(plain(words)), said)] if plain(words) else []
    found = re.finditer(f"(?={re.escape(want)})", "".join(ch for ch, _ in have))
    return [(have[m.start()][1], have[m.start() + len(want) - 1][1] + 1) for m in found]


def pointed(said, items):
    """他点到的编号，各写在哪：{编号: [(起, 止)]}。「A1、2」「A1-3」「A1 到 A3」都展开；清单上没有的不算。"""
    found, order, last = {}, list(items), None
    for m in CODE.finditer(said):
        link = last and LINK.fullmatch(said, last[1], m.start())
        if not (m[1] or link):
            continue
        code = f"{(m[1] or last[0][0]).upper()}{int(m[2] or m[3])}"
        both = link and link[1] and last[0] in items and code in items
        for one in order[order.index(last[0]) : order.index(code) + 1] if both else [code]:
            if one in items:
                found.setdefault(one, []).append(m.span())
        last = code, m.end()
    return found


class Reply:
    """他的一句回复。只按位置看哪截话挨着哪个编号，不猜意思。"""

    def __init__(self, said, items):
        self.said = "\n".join(filter(None, map(plain, said.splitlines())))      # 他一行一条地回，换行就是断句
        self.codes = pointed(self.said, items)
        self.spans = sorted({span for spans in self.codes.values() for span in spans})
        self.masked = "".join("\1" if any(a <= at < b for a, b in self.spans) else ch for at, ch in enumerate(self.said))
        self.parts, start = [], None
        for m in re.finditer(r"[^,。;!?\n]+", self.said):
            start = m.start() if start is None else start
            if not EXCEPT.search(self.masked, start, m.end()) and self.bare(start, m.end()):
                continue        # 只写了编号：「A1、A3，按推荐」，和后一句算一句
            self.parts.append((start, m.end()))
            start = None
        if start is not None:
            self.parts.append((start, len(self.said)))

    def bare(self, a, b):
        """这一截除了编号和连接词，没有别的话。"""
        return bool(GLUE.fullmatch("".join(filter(str.isalnum, self.masked[a:b]))))

    def named_at(self, spans):
        return {code for code, at in self.codes.items() if not spans.isdisjoint(at)}

    def about(self, words):
        """这段话按位置说的是哪几条：里头写着编号的就是它们；没写的，是前面离得最近的那一串，前面没有就看后面。"""
        found = set()
        for a, b in spots(words, self.said):
            for x, y in (part for part in self.parts if part[0] < b and a < part[1]):
                mine = [span for span in self.spans if x <= span[0] < y]
                near = [span for span in mine if a <= span[0] < b]
                if not near and (ahead := [span for span in mine if span[0] < a]):
                    near = [span for span in ahead if self.bare(span[1], ahead[-1][0])]
                elif not near:
                    near = [span for span in mine if self.bare(mine[0][1], span[0])]
                found |= self.named_at(set(near))
        return found

    def only(self, words):
        """拿来当整批同意的这段话，其实紧跟着哪几个编号、只说了它们：「A1 可以」。「除了 A2 都按推荐」「加上 A2 其余可以」不算。"""
        found = set()
        for a, b in spots(words, self.said):
            x = max((part[0] for part in self.parts if part[0] <= a), default=a)
            if not EXCEPT.search(self.masked, x, b) and not re.match("其余|其他|其它|剩下|别的", self.said[a:b]):
                found |= self.named_at({span for span in self.spans if x <= span[0] < b and self.bare(span[1], a)})
        return found


def about(item):
    """清单上给他看的、说这一条是什么的字：它管着的几个会话的标题、要定什么、推荐、选项、写给他照抄的那句。"""
    return plain(" ".join(" ".join([one["row"]["title"], one["要定什么"], one["推荐"], one["回这句话"], *(name for name, _ in one["选项"])]) for one in item["members"]))


def choose(items, args):
    """他的话由 agent 读：哪句说哪几条、是同意还是叫停，照抄原话写明。这里不猜，只核对查得准的几样：抄的真是他的话；
    点到的编号对得上；要单独回的没混进批量；他说的每一小句都有归处。返回 {编号: 他对它说的原话，整批同意的是空的}。"""
    reply, bulk, each = Reply(args.said, items), [known(name, items) for name in args.bulk], {}
    args.halted = {code for value in args.stop for code in pairs([value], items, "--stop")}
    for value in [*args.each, *args.stop]:        # 一条他说了两处的，写两遍
        for code, words in pairs([value], items, "--each").items():
            each.setdefault(code, []).append(words)
    said, codes, sure = reply.said, reply.codes, set()
    args.asked, args.named = pairs(args.asked, items, "--asked"), pairs(args.named, items, "--named")
    if not said or not (bulk or each):
        raise Refused("什么都没选，或没写他的原话：整批同意的用 --bulk 编号，单独说到的用 --each 编号=原话，转过以后叫停的用 --stop 编号=原话。")
    if never := args.halted - set(args.relayed) - args.pending:
        raise Refused(f"{'、'.join(sorted(never))} 还没转过，没什么可停的：这次别转它，那句抄进 --aside。")
    if twice := args.halted & {code for value in args.each for code in pairs([value], items, "--each")}:
        raise Refused(f"{'、'.join(sorted(twice))} 只写一样：让它停下的写 --stop，让它改做法接着做的写 --each。")
    quotes = [*itertools.chain(*each.values()), *args.agree, *args.aside]
    for words in quotes:
        if not spots(words, said):
            raise Refused(f"他的话里没有「{words}」：一字不差照抄，别改写。")
    if stale := [code for code in bulk if code[0] != "F" and code not in args.passed and squash(args.said) not in args.relayed.get(code, {squash(args.said)})]:
        raise Refused(f"{'、'.join(stale)} 前面转过了，他后来这句整批的话管不到：他叫停的，写 --stop 编号='照抄那句'；改了主意的，写 --each 编号='照抄那句'；没说到的，别选。")
    batch = False
    for words in args.agree:
        only = reply.only(words)
        forget = {code for code in only if code[0] == "F" and code in bulk}
        sure |= forget
        if only and not forget:
            raise Refused(f"「{words}」说的是 {'、'.join(sorted(only))}，不是整批同意：管其余几条的那句另抄，前面有「除了」的连着一起抄；没有这样的话，就别选 --bulk。")
        batch = batch or not only
    for code in bulk:
        if alone(items[code]):
            raise Refused(f"{code} 不能批量带走（{alone(items[code])}）：他单独说到它，才用 --each 转。")
        if code in each or code in codes and code not in sure:
            raise Refused(f"他单独点到了 {code}，不算批量：" + (f"他说了忽略的，把点到 {code} 的那句照抄进 --agree；别忽略、先留着的，就别选它，那句抄进 --aside。" if code[0] == "F" else
                          f"看他是怎么说它的，要转就只写 --each {code}='照抄那句'，不转就别选它。"))
    for code, word in args.named.items():
        others = [about(one) for name, one in items.items() if name != code]
        if (sum(map(str.isalnum, word)) < 2 or ANYONE.fullmatch(plain(word)) or not any(spots(word, plain(words)) for words in each.get(code, []))
                or not spots(word, about(items[code])) or any(spots(word, one) for one in others)):
            raise Refused(f"--named {code}={word} 对不上：要两个字以上，在 --each {code} 抄的那句里，也写在清单上 {code} 那一条里，别的条都没有；「可以」「推荐」这种谁都能说的不算。找不出这样的词，就先问他说的是哪一条。")
    for code, found in each.items():
        if code[0] == "F" and code not in args.halted:
            raise Refused(f"{code} 没有话要转，只有记不记忽略：他说了忽略的，写进 --bulk，那句照抄进 --agree；别忽略、先留着的，抄进 --aside；已经记了忽略、他要撤回的，写 --stop。")
        whose = [reply.about(words) for words in found]
        for words, near in zip(found, whose):
            if near and code not in near and code not in args.named and not (code in args.halted and re.search("都|全|其余|其他|其它|剩下|别的", words)):      # 「除了 A1 都先停」
                raise Refused(f"「{words}」挨着的编号是 {'、'.join(sorted(near))}，不是 {code}。{code} 写在别处的，连那截一起照抄；他说的是 {code} 的内容，加 --named {code}=他指它用的那个词。")
        if code in args.halted:
            continue        # 叫停只会少做，不用单独问他
        if alone(items[code]) and not any(code in near for near in whose) and code not in args.asked and code not in args.named:
            raise Refused(f"{code} 不跟着批量走（{alone(items[code])}），这一小句没写 {code}。编号写在别处的，连那截一起照抄；他说的是内容，加 --named {code}=他指它用的那个词；"
                          f"他是在答你单独问的，加 --asked {code}='照抄你问他的那句'；都不是，就先单独问他。")
        if any("推荐" in words for words in found) and UNSURE.match(items[code]["推荐"]):
            raise Refused(f"清单没给 {code} 推荐，他说的「推荐」不知道指哪个：先问他。")
    placed = {at for words in quotes for a, b in spots(words, said) for at in range(a, b)} | {at for a, b in reply.spans for at in range(a, b)}
    left_over, stray = "".join("\0" if at in placed else ch for at, ch in enumerate(said)), []
    for a, b in reply.parts:
        for m in re.compile(r"[^\0]+").finditer(left_over, a, b):
            run = "".join(filter(str.isalnum, m[0]))
            run = TURN.sub("", run, 1) if m.start() == a and TURN.match(run) else run
            whole, every = ALL_AS_ADVISED.fullmatch(run), re.search("[都全]", run)
            # 前面点过编号的，「按推荐」可能只说它们：「A1、A3 按推荐」「A1-3 ok，按推荐」；「其余按推荐」「除了 A2 都按推荐」「都按推荐 A2 先别动」才是整批
            free = whole and (whole["rest"] or EXCEPT.search(reply.masked, a, m.end()) or not any((a if every else 0) <= x < (m.start() if every else b) for x, _ in reply.spans))
            if bulk and free and said[b : b + 1] != "?":
                batch = True
            elif not GLUE.fullmatch(run) and said[a:b].strip() not in stray:
                stray.append(said[a:b].strip())
    if stray:
        raise Refused("他的话里这几小句还没归处：" + "".join(f"\n- 「{one}」" for one in stray)
                      + "\n逐句读，照抄进参数，连同原来的一起重跑：说某一条的，抄进那条的 --each；整批同意的，抄进 --agree，管到哪几条就写进 --bulk；说的是这次不转的、或只是客气话，抄进 --aside。"
                        "叫停、带条件、在问你、看不出管哪几条的，先问他，别替他猜。")
    if not batch and set(bulk) - sure or args.agree and not bulk:
        raise Refused("--bulk 要有他整批同意的一句：照抄进 --agree。他没说过，就别选 --bulk。" if bulk else "写了 --agree，没写 --bulk：他整批同意的是哪几条？")
    each = {code: "」和「".join(found) for code, found in each.items()}
    args.left = [code for code in codes if code not in each and code not in bulk]
    args.unnamed = {code for code in each if code not in codes and code not in args.asked}
    args.taken = [f"整批同意凭的是「{words}」" for words in args.agree] + [f"「{each[code]}」没写编号，" + (f"凭「{args.named[code]}」认作 {code}" if code in args.named else f"读成说 {code} 的") for code in each if code in args.unnamed and code not in args.halted]
    args.taken += [f"叫停凭的是「{words}」" for words in dict.fromkeys(each[code] for code in each if code in args.halted)]
    args.taken += [f"「{words}」没转给谁" for words in args.aside] + ([f"他还点到 {'、'.join(args.left)}，这次没转"] if args.left else [])
    return {**dict.fromkeys(bulk, ""), **each}


def offered(item, words):
    """清单上给他看的推荐答复：他回「可以」「按推荐」「第二个」，收消息的会话靠它知道指什么。"""
    reply, given = item["回这句话"], item["推荐"]
    if UNSURE.match(given):
        text = "清单没给推荐" + (f"，写给他照抄的是「{reply}」。" if reply else "。")
    else:
        reply = reply or given or (GROUPS["C"][2] if item["组"] == "C" else "")
        text = (f"清单上写的是：他做完了回「{reply}」。" if item["组"] == "B" else f"清单上写给他的推荐答复是：「{reply}」。") if reply else "清单没给推荐。"
        if given and "推荐" in words:
            text += f"话里说的「推荐」指清单上这一句：{stop(given)}"
    names = "、".join(name for name, _ in item["选项"])
    return text + (f"清单上的选项依次是：{names}。" if words and names else "")


def message(item, one, words, checked, day, args, was=None, his="", now=""):
    """发给一个会话的整条消息。one 是收消息的会话，item 是它在清单上归的那一条；words 为空是照清单办。
    was 是上一次转给它的记录，his 是他自己在那边回的话，now 是它转过以后写的新状态：转过以后他又说了别的，补一条过去。

    编号、他的整句、清单给的推荐答复都写进去：前面哪一步弄错了，收消息的会话自己看得出来。
    """
    said, question = " ".join(args.said.split()), one["原问"]
    whole = f"（他的整句：「{said}」）" if plain(words).strip("。.!?,;、 ") != plain(said).strip("。.!?,;、 ") else ""
    reply = f"拍板清单的这一条回了「{words}」{whole}" if words else f"的拍板清单回了「{said}」"
    head, source = f"（拍板清单转达，{time.strftime('%F')}）", f"常浩在「{args.origin}」会话里对 {day} {reply}"
    code = item["编号"]
    mine = f"拍板清单的 {code} 就是你这一条。" + (f"他答的是我单独问他的这句：「{args.asked[code]}」。" if code in args.asked else f"他没写编号，用「{args.named[code]}」指的你这条。" if code in args.named else "他没写编号，是我读成说你这条的。" if code in args.unnamed else "")
    if code in args.halted:
        return "\n".join([f"{head}{source}。", f"{mine}你问过的是：{stop(question)}",
                          f"前面替他转给你的是「{was['那句话']}」，现在他叫停：马上停下，别再往下做；已经做了的，告诉他做到哪一步、怎么退回，等他再说。"])
    if item["组"] == "C":
        verdict = item["看到什么"].strip()[:2]
        lines = [
            f"{head}这是代验结果，不是常浩本人的验收；{source}" + ("。他这句里说了自己看过、验收了，才算他本人的验收。" if words else "，同意我把结果转给你。"),
            f"{mine}{offered(item, words)}",
            f"你在等的是：{stop(question)}",
            f"代验看到的是：{stop(item['看到什么'])}",
            f"什么时候、怎么看的、证据在哪：{stop(item['依据'])}",
            ("怎么收尾按你项目的规矩判断：需要常浩本人确认才能登记为已定的，仍然要问他；可以据此结束的就结束。" if verdict == "通过" else
             f"代验的结论是「{verdict}」，不是通过：你等的这一问还没有答案，别据此收尾，继续等他本人看；他的原话里说了自己看过、或不用再看也能收的，才照他的话收。")
            + ("他的原话里要你改的照做，没提到的不要动。" if words else "不要因为这条消息做新的改动。"),
        ]
    else:
        order = f"请按他的原话处理。{offered(item, words)}" if words else f"{offered(item, words)}请按这句处理。"
        lines = [f"{head}{source}。", f"{mine}{'你问过的是' if was else '这一条回答的是你最后问的这一问'}：{stop(question)}", order]
        lines.append(f"范围只到这一问；不在内：{stop(item['不在内'])}" if item["不在内"] else "范围只到这一问，别的事都没有授权。")
    if unchecked(item):
        lines.append(f"出清单时没核到的前提：{stop(unchecked(item))}")
    if checked:
        lines.append(f"我 {time.strftime('%H:%M')} 查过现状：{stop(checked)}动手前请你自己再确认一次。")
    if now:
        lines.append(f"转过上一句以后，你最新写的是：{now}他这句说的可能是它：和上面那一问对不上的，先问他。")
    last = "以他的整句为准：里面还有管着你这条的保留、条件或叫停，照整句办；"
    if not was:
        last += "对不上，或者你现在等的已经不是这一问，这句作废，照你最新的问题重新问他。"
    elif his:
        last += f"前面替他转给你的是「{was['那句话']}」，他自己又在你这边回过「{his}」，几句对不上的先问他。"
    else:
        last += (f"前面替他转给你的是「{was['那句话']}」，" + ("这一句是后来说的，" if squash(was["整句"]) != squash(said) else "")
                 + "对不上的以这一句为准：要停的马上停，已经做了的告诉他做到哪一步、怎么退回。")
    return "\n".join([*lines, last])


def record(path, changes, told=None):
    """把转达记录补进工作单，返回最新的全部记录。写之前重新读：等的这会儿，别的命令可能也写过。told 是他说过的每一句、各管到哪几个会话，按先后。"""
    sheet, _, _ = load_sheet(path)
    marks = sheet.setdefault("转达", {})
    for one, change in changes.items():
        marks[one] = {**({} if "那句话" in change else marks.get(one, {})), **change}      # 又转了一次的，送没送到重新记
    if told is not None:
        sheet["说过"] = told
    if changes or told is not None:
        save(path, sheet)
    return marks


def cmd_relay(args):
    """退出码：0 选中的都办了；4 有变了的或没查现状的，没给消息；2 整个拒绝，什么都没做。"""
    sheet, _, snapshot = load_sheet(args.sheet)
    listed, marks, fresh = sheet.get("清单"), sheet.get("转达", {}), {}
    if not listed:
        raise Refused("还没出过清单：先跑 list，给他看过、等他回了再转。")
    if listed["指纹"] != fingerprint(sheet):
        raise Refused("出清单之后工作单又改过，和他看到的对不上：重跑 list，给他看过再转。")
    items = sorted(read_items(sheet, snapshot), key=lambda item: item["组"])
    items = {item["编号"]: item for item in items if item["组"]}
    args.relayed = {code: {squash(marks[one["id"]]["整句"]) for one in item["members"] if one["id"] in marks} for code, item in items.items()}
    args.relayed = {code: said for code, said in args.relayed.items() if said}
    # 他说过的每一句、各管到哪几个会话，按先后记着。重跑前面那句（补没查现状的那几个），后来的话管到的会话不动，不拿旧话盖过叫停
    told, whose = sheet.get("说过", []), {code: {one["id"] for one in item["members"]} for code, item in items.items()}
    before, later, lacking = set(), {}, set()      # 这句前面管到过的；之后别的话又管到的，是哪句；上回没查现状、没转出去的
    for entry in told:
        if squash(entry["整句"]) == squash(args.said):
            before |= set(entry["管到"])
            later = {one: words for one, words in later.items() if one not in entry["管到"]}
            lacking = lacking - set(entry["管到"]) | set(entry["没查"])
        elif before:
            later.update(dict.fromkeys(entry["管到"], entry["整句"]))
    lacking -= later.keys()
    if args.again:      # 他真的又说了一遍：之后的话都不算，这句最新。上一遍还有没转完的，转过的不重发
        later, before = {}, before if lacking else set()
    args.pending = {code for code, ids in whose.items() if not ids & marks.keys() and any(ids & set(entry["管到"]) for entry in told)}
    args.passed = {code for code, ids in whose.items() if ids & later.keys()}
    chosen, checked = choose(items, args), pairs(args.checked, items, "--checked")
    # 同一条命令重跑，办过的跳过；转过的他又说了别的，补一条过去。整句都办过了又来一遍的叫停照发：多停一次不碍事，漏停才要命
    done = {one: ("", mark["那句话"]) for one, mark in marks.items() if one in before and squash(mark["整句"]) == squash(args.said)}
    held = set() if lacking else args.halted      # 这一遍是真叫停，不是补查重跑：转过的都再发一遍，没转过的停在这句上
    # 转过以后它又停下来问新的一问，他照着回了同样一句：答的是新的，不算办过。补没查现状的那几个时不这么看
    args.since, args.ids = sheet["快照"]["文件"], [] if lacking and not args.again else [one for one in done if any(one in whose[code] for code in chosen)]
    for _, old, new, _ in compare(args, time.time()) if args.ids else []:
        mark = marks[old["id"]]
        if new and asks_anew({"statusAt": mark["当时"], "asking": {"at": mark["当时问"]}}, new):
            del done[old["id"]]
    todo = [(code, one) for code in items if code in chosen for one in items[code]["members"] if (one["id"] in marks or code not in args.halted)
            and (code in held or one["id"] not in later and (one["id"] in lacking or chosen[code] not in done.get(one["id"], ())))]
    left = [(code, one) for code, item in items.items() if code not in chosen and code[0] in "ABCD"
            for one in item["members"] if one["id"] not in marks]
    args.since, args.ids = sheet["快照"]["文件"], [one["id"] for _, one in todo + left]
    found, scope, results = compare(args, time.time()), {"叫停": [], "转达": [], "记忽略": [], "撤回忽略": [], "不动": []}, []
    for (code, one), (_, old, new, why) in zip(todo, found):
        item, words, was, halt = items[code], chosen[code], marks.get(one["id"]), code in args.halted
        deal = [words, item["要定什么"], item["推荐"], item["回这句话"]]
        # 并进来的那个会话，等的可能正是合并：它自己问的也要看。
        deal = "。".join(deal + ([] if one["id"] == item["id"] else [one["要定什么"], one["回这句话"], one["问的是"]]))
        if new is None or why and not halt and (was is None or asks_anew(old, new)):      # 叫停只会少做，它在问什么都照发
            why, block = f"变了，{why}", f"它现在问的是：{step_asked(new) if new else '看不到了'}\n把这一问报给他：他这句答的就是它，请他去那个会话自己回；要替他转，重跑 collect 出一份新清单。"
        elif not halt and code[0] != "F" and (words or code[0] != "C") and code not in checked and (SHIP.search(deal) or "提交" in deal):
            why, block = "没查现状", f"先查 PR 或仓库的现状，再把这条命令{'去掉 --again、' if args.again else ''}加上 --checked {code}=查到的现状 原样重跑，只会补这一条。" + ("他这句是让它停下的，改写成 --stop，不用查。" if was else "")
        elif code[0] == "F":
            what, block, why = "撤回忽略" if halt else "记忽略", "不发消息。", ""
        else:
            his = wrote_there(old, new) if was else ""
            now = f"〔{new['word']}〕{stop(new['status'])}" if was and new["statusAt"] != was["当时"] else ""
            what, block, why = "叫停" if halt else "转达", f"```text\n{message(item, one, words, checked.get(code), listed['日期'], args, was, his, now)}\n```", ""
            if was and not halt:
                args.taken.append(f"{code} 之前转过「{was['那句话']}」，{f'它后来写的是{now[:60]}' if now else ''}这次补一句")
            if his:
                args.taken.append(f"他自己在 {code} 那边回过「{his}」")
        if why:
            what = f"没转：{why}"
        else:
            fresh[old["id"]] = {"编号": code, "那句话": words or item["回这句话"] or item["看到什么"] or item["推荐"], "整句": args.said, "叫停": halt, "当时": new["statusAt"], "当时问": asked_at(new)}
        scope["不动" if why else what].append(f"{code}「{old['title']}」（{why}）" if why else code)
        results.append((code, old, what, block))
    for code, item in items.items():
        if code not in [picked for picked, _ in todo]:
            over = next((later[one] for one in whose[code] if one in later), "") if code in chosen and code not in held else ""
            why = (f"他后来又说了「{over}」，不拿前面这句盖过去" if over else "还没转过，他叫停了，前面那句不再补转" if code in args.halted and code not in args.relayed else
                   "之前办过" if item["id"] in marks else alone(item) or "这次没选")
            scope["不动"].append(f"{code}（{why}）")
    line = "；".join(f"{what} {'、'.join(dict.fromkeys(codes))}" for what, codes in scope.items() if codes)
    late = [code for code in args.left if code in args.relayed and not whose[code] <= before]
    args.taken += [f"{'、'.join(late)} 之前办过了，他这句还没转过去：叫停、撤回忽略的用 --stop 补，改主意的用 --each 补，只是说它不在内的不用管"] if late else []
    stuck = bool(args.passed & chosen.keys() - held) and not (results and lacking)      # 没有要补查的，却有几条被后来的话管着没转：多半是他又说了一遍
    args.taken += ["他要是刚刚又说了一遍这句，加 --again 重跑"] if stuck or not args.again and (chosen and not results or lacking and not checked) else []
    line += "".join(f"；{how}" for how in dict.fromkeys(args.taken))
    print(f"范围：{line}。\n（先把这句说给他听，再用会话消息工具逐条发，一个会话一条。）")
    moved = [f"{code}「{old['title']}」（{why}）" for (code, _), (_, old, _, why) in zip(left, found[len(todo):]) if why]
    if moved:
        print(f"没转的里也有变了的：{'、'.join(moved)}。先去看它现在等什么，别照清单再问他一遍。")
    said = " ".join(args.said.split())
    for how, args.action in (("记忽略", "add"), ("撤回忽略", "remove")):
        args.ids, args.by = [old["id"] for _, old, what, _ in results if what == how], f"常浩 {time.strftime('%F')} 回「{said}」"
        if args.ids:
            cmd_ignore(args)
    for code, old, what, block in results:
        print(f"\n【{code}】{'发给' if what in ('转达', '叫停') else what} {old['id']}（{old['title']}）\n{block}")
    if results:  # 先印出来再记：中途断了，重跑会再给一遍，不会悄悄漏掉
        sys.stdout.flush()
        log = [f"- {code} `{old['id']}`：{'待发' if what in ('转达', '叫停') else what}" for code, old, what, _ in results]
        add_section(listed["文件"], f"## 转达记录（{time.strftime('%F %H:%M')}，常浩回「{said}」）", [f"授权范围：{line}。", "", *log])
    reach = {one for code in chosen for one in whose[code] if one not in later or code in held}
    record(args.sheet, fresh, [*told, {"整句": args.said, "管到": sorted(reach), "没查": [old["id"] for _, old, what, _ in results if what == "没转：没查现状"]}])
    if scope["转达"] or scope["叫停"]:
        print(f"\n发完跑：readback --sheet {shlex.quote(args.sheet)} --sent 编号=已送达 …（或 排队、没送达；这两种不重发）\n"
              "他后来又说了别的，再跑 relay 补过去：让它停下的写 --stop 编号='照抄那句'，改主意的写 --each。")
    return 4 if stuck or any(what.startswith("没转") for _, _, what, _ in results) else 0


def add_section(path, title, lines):
    """往清单文件末尾添一节，前面的不动。"""
    with open(path, "a") as handle:
        handle.write("\n".join(["", title, "", *lines, ""]))


def cmd_recheck(args):
    result = compare(args, time.time())
    changed = 0
    for item, old, new, why in result:
        if why:
            changed += 1
            print(f"变了 {old['id']} {old['title']}：{why}")
            if new and new["statusAt"] != old["statusAt"]:
                print(f"    现在〔{new['word']}〕{new['status'][:120]}")
                print(f"    下一步：{new['next'][:200]}")
            if new and new["asking"]:
                print(f"    现在问的：{new['asking']['text'][:200]}")
        else:
            print(f"没变 {old['id']} {old['title']}")
    print(f"共 {len(result)} 个，变了 {changed} 个。变了的不要转达，把新问题报给常浩。")
    return 4 if changed else 0


def cmd_readback(args):
    sent = {}
    if args.sheet:
        sheet, _, _ = load_sheet(args.sheet)
        marks = {key: mark for key, mark in sheet.get("转达", {}).items() if mark["编号"][0] != "F"}
        if not marks:
            raise Refused("这份工作单还没转达过：先跑 relay。")
        sent = pairs(args.sent, [mark["编号"] for mark in marks.values()], "--sent")
        if set(sent.values()) - {"已送达", "排队", "没送达"}:
            raise Refused("--sent 只写 已送达、排队 或 没送达。")
        args.since, args.ids = sheet["快照"]["文件"], list(marks)
    deadline = time.time() + args.wait
    while True:
        result = compare(args, time.time())
        if args.sheet:        # 补过一句的，转那句之前就有的状态不算回应
            result = [(item, old, new, "补的那句之后还没出新状态" if why == "出了新状态" and (new["statusAt"], asked_at(new)) == (marks[old["id"]]["当时"], marks[old["id"]]["当时问"]) else why) for item, old, new, why in result]
        moved = [entry for entry in result if entry[3] == "出了新状态"]
        if len(moved) == len(result) or time.time() >= deadline:
            break
        time.sleep(30)
    print(f"{time.strftime('%H:%M')} 已出新状态 {len(moved)} / {len(result)}")
    for item, old, new, why in result:
        if why == "出了新状态":
            print(f"\n{old['id']} {old['title']}\n  〔{new['word']}〕{new['status'][:200]}")
            print(f"  {'现在问的' if new['asking'] else '下一步'}：{step_asked(new)[:260]}")
        else:
            note = why or "还没动静"
            busy = "，3 分钟内有写入" if new and new["busy"] else ""
            print(f"\n{old['id']} {old['title']}\n  {note}{busy}")
            mark = marks[old["id"]] if args.sheet else {}
            if sent.get(mark.get("编号")) in ("排队", "没送达"):
                print(f"  {sent[mark['编号']]}：不重发，列给他，请他去那个会话" + ("自己看过再回，代验结果不能当成他说的。" if mark["编号"][0] == "C" and not mark["叫停"] else f"自己回「{mark['那句话']}」。"))
    if args.sheet:
        lines = []
        with turn(args.sheet):
            same = {one for one, mark in load_sheet(args.sheet)[0]["转达"].items() if one in marks and mark["整句"] == marks[one]["整句"]}      # 等的这会儿又转过一句的，送没送到说的是前一句
            latest = record(args.sheet, {one: {"送达": sent[was["编号"]]} for one, was in marks.items() if one in same and was["编号"] in sent})
        for (one, was), (_, old, new, why) in zip(marks.items(), result):
            now = f"〔{new['word']}〕{new['status']}" if why == "出了新状态" else why or "还没动静"
            lines.append(f"- {was['编号']} `{old['id']}`：{latest[one].get('送达', '没写送达结果')}；{now}")
        add_section(sheet["清单"]["文件"], f"## 回读（{time.strftime('%F %H:%M')}）", lines)
        print(f"\n送达和回读结果已记进 {sheet['清单']['文件']}")
    return 0


def cmd_ignore(args):
    path = os.path.join(args.inbox_dir, "ignore.json")
    items = list(load_ignored(args.inbox_dir).values())
    if args.action == "list":
        for item in items:
            print(f"{item['id']} {item.get('title')}｜{item.get('addedOn')}｜{item.get('by')}")
        print(f"共 {len(items)} 个")
        return 0
    if args.action == "remove":
        gone = {short(value) for value in args.ids or ()}
        kept = [entry for entry in items if short(entry["id"]) not in gone]
        save(path, {"version": 1, "items": kept})
        print(f"撤了 {len(items) - len(kept)} 个，名单里还有 {len(kept)} 个：{path}")
        return 0
    if not (args.since and args.ids and args.by):
        raise SystemExit("ignore add 需要 --since、--ids 和 --by（常浩哪天、原话是什么）")
    snapshot = load_snapshot(args.since)
    added = 0
    for item in dict.fromkeys(short(value) for value in args.ids):
        if item not in snapshot:
            raise SystemExit(f"快照里没有这个会话：{item}")
        row = snapshot[item]
        items = [entry for entry in items if entry["id"] != row["id"]]
        items.append(
            {
                "id": row["id"],
                "title": row["title"],
                "statusAt": row["statusAt"],
                "askedAt": asked_at(row),
                "addedOn": time.strftime("%Y-%m-%d"),
                "by": args.by,
            }
        )
        added += 1
    os.makedirs(args.inbox_dir, exist_ok=True)
    save(path, {"version": 1, "items": items})
    print(f"记了 {added} 个，名单里共 {len(items)} 个：{path}")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--meta-dir", default=META_DIR, help="桌面应用会话元数据目录")
    parser.add_argument("--projects-dir", default=PROJECTS_DIR, help="会话记录目录")
    parser.add_argument("--inbox-dir", default=INBOX_DIR, help="清单和忽略名单存放目录")
    commands = parser.add_subparsers(dest="command", required=True)

    collect = commands.add_parser("collect", help="收集停在「等你」的会话，出候选")
    collect.add_argument("--days", type=float, default=14, help="只看最近几天动过的会话")
    collect.add_argument("--out", help="输出目录，默认 <inbox-dir>/runs/<时间>")
    collect.set_defaults(run=cmd_collect)

    for name, run, text in (
        ("recheck", cmd_recheck, "转达前复核：这些会话的问题变了没有"),
        ("readback", cmd_readback, "转达后回读：这些会话出新状态了没有"),
    ):
        sub = commands.add_parser(name, help=text)
        # 回读给了 --sheet，这两样从工作单里取。
        needed = name == "recheck" or not any(word.startswith("--sheet") for word in argv)
        sub.add_argument("--since", required=needed, help="collect 写下的 waiting.json")
        sub.add_argument("--ids", nargs="+", required=needed, help="会话 id 或前 8 位")
        if name == "readback":
            sub.add_argument("--wait", type=float, default=0, help="最多等多少秒")
            sub.add_argument("--sheet", help="relay 过的工作单：回读结果追加进清单文件")
            sub.add_argument("--sent", nargs="+", action="extend", default=[], metavar="编号=结果", help="已送达、排队 或 没送达")
        sub.set_defaults(run=run)

    ignore = commands.add_parser("ignore", help="忽略名单：以后不再列，会话又动了会重新列")
    ignore.add_argument("action", choices=("add", "remove", "list"))
    ignore.add_argument("--since", help="collect 写下的 waiting.json")
    ignore.add_argument("--ids", nargs="+", help="会话 id 或前 8 位")
    ignore.add_argument("--by", help="谁、哪天、原话，例如：常浩 2026-11-20 回「F 组记忽略」")
    ignore.set_defaults(run=cmd_ignore)

    listing = commands.add_parser("list", help="查填好的工作单，全对了才出清单")
    listing.add_argument("sheet", help="collect 写下、填好的工作单.json")
    listing.set_defaults(run=cmd_list)

    relay = commands.add_parser("relay", help="他回复之后：复核，给出可以直接发的消息")
    relay.add_argument("sheet", help="list 过的工作单.json")
    relay.add_argument("--said", required=True, help="他的整句原话，照抄")
    relay.add_argument("--from", dest="origin", required=True, help="本会话的标题")
    relay.add_argument("--bulk", nargs="+", action="extend", default=[], metavar="编号", help="他整批同意的：只能是「都按推荐」管到的编号")
    relay.add_argument("--each", nargs="+", action="extend", default=[], metavar="编号=原话", help="他单独点到的：照抄说它的那一小句")
    relay.add_argument("--stop", nargs="+", action="extend", default=[], metavar="编号=原话", help="让它停下的：转过的、说过要转还没转成的都写这里，头一回就说别动的写 --aside；撤回忽略的 F 组也写这里：照抄那一小句")
    relay.add_argument("--agree", nargs="+", action="extend", default=[], metavar="原话", help="整批同意的那一小句，照抄；清单上教他的「都按推荐」不用写")
    relay.add_argument("--aside", nargs="+", action="extend", default=[], metavar="原话", help="说的是这次不转的几条、或只是客气话的那一小句，照抄")
    relay.add_argument("--asked", nargs="+", action="extend", default=[], metavar="编号=你问的那句", help="他没写编号、是在答你单独问的：照抄你问他的那句")
    relay.add_argument("--named", nargs="+", action="extend", default=[], metavar="编号=那个词", help="要单独回的几条，他没写编号、说的是内容：写他指它用的那个词")
    relay.add_argument("--again", action="store_true", help="和前面转过的一字不差，但他确实又说了一遍")
    relay.add_argument("--checked", nargs="+", action="extend", default=[], metavar="编号=现状", help="会合并、提交、发布的，转前查到的")
    relay.set_defaults(run=cmd_relay)

    args = parser.parse_args(argv)
    changes = args.command in ("list", "relay") and os.path.exists(args.sheet)
    try:
        with turn(args.sheet) if changes else contextlib.nullcontext():
            return args.run(args)
    except Refused as why:
        print(why)
        return 1 if args.command == "list" else 2


if __name__ == "__main__":
    sys.exit(main())
