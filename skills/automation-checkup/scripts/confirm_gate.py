#!/usr/bin/env python3
"""体检会话里的闸：启停、结束进程、改配置、手动触发，要带上常浩点名这一条的原话才放行。

SKILL.md 的 frontmatter 把它挂成 PreToolUse 钩子，只在用了本 skill 的会话里生效。它只会拦，不替任何操作批准。
命令末尾写 `# 他说：「…」`，这里去会话记录里核对：真是他说的、点了名、不是「先别动」。
他只回了「可以」的，再写 `问过：「…」`，核对上一条答复里确实这么问过。
「都处理」「你看着办」不算点名，只够挪残留文件用。这句话指的是不是这一条，由 agent 判断。
"""
import json
import os
import plistlib
import re
import shlex
import sys
from pathlib import Path

LAUNCHCTL = {"load", "unload", "bootstrap", "bootout", "kickstart", "kill", "stop", "start", "enable", "disable", "remove", "submit", "setenv", "unsetenv"}
WRAPPERS = {"sudo", "nohup", "time", "exec", "env", "command", "builtin", "xargs", "caffeinate", "if", "then", "do", "else", "elif", "while", "until", "!"}
SHELLS = {"bash", "sh", "zsh"}
RUNNERS = SHELLS | {"node", "python", "python3", "ruby", "perl", "deno", "bun", "tsx"}
PACKAGE = {"npm", "pnpm", "yarn", "bun", "pip", "pip3", "uv", "poetry"}
CHANGE_PACKAGE = {"install", "i", "add", "ci", "remove", "uninstall", "update", "upgrade", "sync"}
AGENTS = "Library/LaunchAgents"

# 去掉动作词和虚词还剩东西，才算点了名
EMPTY_WORDS = re.compile(
    r"\d+\s*[个条项件]|[一二两三四五六七八九十几]+[个条项件]|你?看着办|没问题|按推荐|都|全部|所有|一起|统统|随便|决定|处理|重启|启动|触发|加载|恢复|结束|清理|下线|执行|"
    r"继续|开始|可以|同意|批准|确认|推荐|问题|任务|服务|东西|毛病|出错|报错|自动化?|帮忙|直接|马上|现在|好的|是的|一下|一次|OK|ok|[停跑挪移走改修弄搞装换清关开杀掉做行好嗯对是吧了的啊呀哈哦请帮给我你他把就也先再这那它些个条来去要全定坏挂和]")
DO = re.compile(r"处理|重启|启动|触发|加载|恢复|结束|清理|下线|执行|继续|可以|同意|批准|更新|升级|[停跑挪移改修弄搞装换清关开杀做行好删卸]")
NOT_DO = re.compile(r"好像|好几|运行|进行|停了|挂了|坏了|[没漏]跑|开着|关着|改过|修过")
HOLD = re.compile(r"别(?!的|人)|先不|不要(?!了)|不用(?!了)|不动|不行|不可以|再想|等等|等会|先放")
ASKING = re.compile(r"[?？]|吗|什么|怎么|为何|有没有|是不是")
BLANKET = re.compile(r"都|全部|所有|一起|统统|看着办|随便|你定|你决定")


def scripts_of(home):
    """登记在 launchd 里的脚本：直接跑它们，等于手动触发一次任务。"""
    found = set()
    for path in (home / AGENTS).glob("*.plist"):
        try:
            data = plistlib.loads(path.read_bytes())
        except Exception:
            continue
        for part in [data.get("Program"), *(data.get("ProgramArguments") or [])]:
            for word in str(part or "").split():
                if word.startswith("/") and "/bin/" not in word and not word.startswith(("/usr/", "/System/")):
                    found.add(os.path.normpath(word))
    return found


def pieces(command):
    """拆成一段段简单命令（列表）。引号里的不拆；拆不动就按符号硬切。"""
    command = re.sub(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n\s*\2(?=\n|$)", r"\3", command, flags=re.S)
    command = re.sub(r"\$\(id -u\)|\$\{?UID\}?", "501", command.replace("\\\n", " "))
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>\n")
        lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
        words = list(lexer)
    except ValueError:
        words = re.sub(r"([;&|()\n]+)", r" \1 ", command).replace("\n", " ; ").split(" ")
    out = [[]]
    for word in words:
        if word and set(word) <= set(";&|()\n"):
            out.append([])
        elif word:
            out[-1].append(word)
    return [p for p in out if p]


def actions(command, cwd, home):
    """这条命令会动什么：[(动作, 对象)]。只读的返回空。"""
    scripts, found, here, values = scripts_of(home), [], cwd, {"HOME": str(home)}
    full = lambda word: os.path.normpath(os.path.join(here, re.sub(r"^~(?=/|$)", str(home), word)))
    mine = lambda word: AGENTS in full(word) or full(word) in scripts
    for words in pieces(command):
        words = [re.sub(r"\$\{?(\w+)\}?", lambda m: values.get(m[1], m[0]), w) for w in words]
        for word in words:
            for inner in re.findall(r"\$\(([^()]*)\)|`([^`]*)`", word):
                found += actions(inner[0] or inner[1], here, home)
        while words and (words[0] in WRAPPERS or re.match(r"\w+=", words[0]) or (words[0].startswith("-") and len(words) > 1)):
            if "=" in words[0]:
                name, value = words[0].split("=", 1)
                values[name] = value
            words = words[1:]
        if "-exec" in words:
            words = words[words.index("-exec") + 1:] + words[1:2]
        if not words:
            continue
        program, args = os.path.basename(words[0]), words[1:]
        plain = [a for a in args if not a.startswith("-")]
        owned = [a for a in plain if mine(a)]
        if program == "cd" and plain:
            here = full(plain[0])
        elif program in SHELLS and "-c" in args or program == "eval":
            found += actions(" ".join(plain), here, home)
        elif program == "launchctl" and plain and plain[0] in LAUNCHCTL:
            found.append(("启停任务", os.path.basename(plain[-1]).removesuffix(".plist")))
        elif program == "kill" and plain and not {"-0", "-l", "-L"} & set(args) and not all(re.match(r"\$!|%", a) for a in plain):
            found.append(("结束进程", ""))
        elif program in ("pkill", "killall"):
            found.append(("结束进程", ""))
        elif program == "crontab" and "-l" not in args:
            found.append(("改 crontab", ""))
        elif program == "hermes":
            found.append(("运行 hermes 命令", ""))
        elif program in ("rm", "unlink", "trash") and owned or program == "find" and "-delete" in args and owned:
            found.append(("删", os.path.basename(owned[0])))
        elif program == "mv" and owned:
            found.append(("挪", os.path.basename(owned[0])))
        elif owned and (program in ("tee", "chmod", "chown", "touch", "truncate")
                        or program in ("cp", "ln", "install", "rsync", "ditto") and AGENTS + "." not in full(plain[-1]) and mine(plain[-1])
                        or program in ("sed", "perl") and any(re.match(r"-\w*i", a) for a in args)
                        or program == "plutil" and {"-replace", "-insert", "-remove", "-convert"} & set(args)
                        or program == "defaults" and plain[0] in ("write", "delete", "import")
                        or program == "PlistBuddy" and re.search(r"\b(Set|Add|Delete|Merge|Import|Clear|Copy)\b", " ".join(args))):
            found.append(("改配置或脚本", os.path.basename(owned[0])))
        elif program in RUNNERS and plain and full(plain[0]) in scripts and not {"--check", "-n", "-m"} & set(args) or "/" in words[0] and full(words[0]) in scripts:
            found.append(("手动跑一次任务", os.path.basename(plain[0] if program in RUNNERS else words[0])))
        elif program in PACKAGE and CHANGE_PACKAGE & set(plain) and any(os.path.dirname(s) == full(d) for s in scripts for d in [here, *plain]):
            found.append(("改项目依赖", os.path.basename(here)))
    for target in re.findall(r">>?\s*[\"']?([^\s\"';|&<>]*" + AGENTS + r"/[^\s\"';|&]*)", command):
        found.append(("改配置或脚本", os.path.basename(target)))
    return found


def his_words(record):
    """这条记录是常浩亲手发的话就返回文字。来源字段的规则和 session-retro 的 claude_channel 一致，改一处要改两处。"""
    if record.get("isSidechain") or record.get("isMeta") or record.get("isCompactSummary") or record.get("isVisibleInTranscriptOnly"):
        return ""
    content = (record.get("message") or {}).get("content")
    text = content if isinstance(content, str) else "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")
    text = re.sub(r"<system-reminder>.*?</system-reminder>|<pasted_content[^>]*>.*?</pasted_content[^>]*>", "", text, flags=re.S).strip()
    origin = record.get("origin")
    if isinstance(origin, dict) and origin.get("kind") == "plugin" and origin.get("name") == "agent-hud":
        text = str((record.get("pluginPrompt") or {}).get("text") or "").strip()
        return "" if re.match(r"(?s)ChatGPT 对「.*?」的|驿窗接力「.*?」出错|\[Agent HUD · 来自 ", text) else text
    if origin is not None:
        return text if isinstance(origin, dict) and origin.get("kind") == "human" else ""
    if record.get("entrypoint") == "sdk-cli" or record.get("turnOrigin") == "sdk":     # claude -p 派的单不是他；盲测时用环境变量放开
        return text if os.environ.get("CHECKUP_GATE_TRUST_SDK") == "1" else ""
    return text if record.get("turnOrigin") in (None, "human") and not re.match(r"<[a-z-]+>|Another Claude session sent|This session is being continued|\[Request interrupted", text) else ""


def talk(transcript):
    """[(他说的话, 他说之前 agent 的那条答复)]，按先后。弹选择题的答案也算他说的。"""
    said, answer = [], ""
    for line in open(transcript, encoding="utf-8", errors="replace"):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if record.get("type") == "assistant" and not record.get("isSidechain"):
            text = "\n".join(b.get("text", "") for b in record["message"].get("content") or [] if isinstance(b, dict) and b.get("type") == "text").strip()
            answer = text or answer
        elif record.get("type") == "user":
            picked = record.get("toolUseResult")
            if isinstance(picked, dict) and isinstance(picked.get("answers"), dict):
                said += [(str(a), str(q)) for q, a in picked["answers"].items()]
            text = his_words(record)
            if text:
                said.append((text, answer))
    return said


def squeeze(text):
    return re.sub(r"[\s*`]+", "", text)


def refusal(command, note, found, transcript):
    """不放行的理由；放行返回空串。"""
    what = "、".join(dict.fromkeys(f"{a} {t}".strip() for a, t in found))
    tidy = all(a == "挪" for a, _ in found)
    quote = re.search(r"他说[:：]\s*「(.+?)」", note)
    asked = re.search(r"问过[:：]\s*「(.+?)」", note)
    if len({t for a, t in found if a == "启停任务"} - {""}) > 2:
        return f"一次一条。这条命令要动好几个任务（{what}），拆开，一条一条跟他确认。"
    if not quote:
        return (f"这一步会动他的电脑：{what}。先用一两句话告诉他要做什么、会不会对外发东西、怎么回退，等他点名这一条再做。"
                "他已经点名的，在命令末尾加注释 `# 他说：「照抄他点名的那句」` 再执行；他只回了「可以」的，注释里再加 `问过：「照抄你问他的那句」`。"
                "「都处理」「你看着办」不算点名（只挪残留文件的，列过清单就算）。")
    said, words = talk(transcript), squeeze(quote[1])
    match = next(((text, answer) for text, answer in reversed(said) if words and words in squeeze(text)), None)
    if not match:
        return f"在他的消息里找不到「{quote[1]}」。要一字不差照抄他说过的话；他没说过，就先问他。"
    text, answer = match
    clause = "".join(c for c in re.split(r"(?<=[，,。；;！!？?\n])", text) if squeeze(c).strip("，,。；;！!？?") and (words in squeeze(c) or squeeze(c).strip("，,。；;！!？?") in words)) or quote[1]
    if any(a == "删" for a, _ in found) and "删" not in clause:
        return "不删，只挪：挪到 ~/Library/LaunchAgents.retired/<今天日期>/，并在同目录的 说明.txt 记一行怎么挪回。"
    if HOLD.search(clause):
        return f"他说的是「{clause.strip()}」，意思是先别动。停下，等他再说。"
    if re.search(r"第\s*\d", clause) or len(EMPTY_WORDS.sub("", re.sub(r"[^\w\u4e00-\u9fff]", "", clause))) >= (1 if re.search(r"\d", EMPTY_WORDS.sub("", clause)) else 2):
        if ASKING.search(clause) or (re.search(r"[\u4e00-\u9fff]", re.sub(r"[和跟、与]", "", clause)) and not DO.search(NOT_DO.sub("", clause))):
            return f"「{clause.strip()}」不是叫你动手。先告诉他要做什么、怎么回退，等他同意。"
        return ""
    if BLANKET.search(clause) and not tidy:
        return f"「{clause.strip()}」没点名是哪一条，不能拿来{found[0][0]}。一次只问一条：做什么、会不会对外发东西、怎么回退，让他回「{found[0][0][:2]} <编号或名字>」。"
    if not asked or squeeze(asked[1]) not in squeeze(answer):
        return f"「{clause.strip()}」没点名。注释里再加 `问过：「…」`，一字不差照抄你上一条里问他的那句；没问过就先问。"
    return ""


def main():
    data = json.load(sys.stdin)
    given, home = data.get("tool_input") or {}, Path(os.environ.get("HOME") or Path.home())
    path = str(given.get("file_path") or "")
    try:
        if path:
            found = [("改配置或脚本", os.path.basename(path))] if AGENTS + "/" in path or os.path.normpath(path) in scripts_of(home) else []
            reason = found and "改配置和脚本走命令行，方便留下他点名的原话：先备份，再用 plutil 或 sed 改，命令末尾加 `# 他说：「照抄他点名的那句」`。"
        else:
            command = str(given.get("command") or "")
            found = actions(command, data.get("cwd") or str(home), home)
            reason = found and refusal(command, command + "\n" + str(given.get("description") or ""), found, data["transcript_path"])
    except Exception as error:
        # 只有认出要动手的命令才拦；连命令都没看懂的放过，免得把只读检查也卡死
        if not re.search(r"launchctl\s+(" + "|".join(LAUNCHCTL) + r")|\b(kill|pkill|killall)\s", str(given.get("command") or "")):
            return
        reason = f"核对不了他点没点头（{type(error).__name__}）。把要执行的命令写给他，请他自己来，或等他再确认一次。"
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": "体检的闸：" + reason}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
