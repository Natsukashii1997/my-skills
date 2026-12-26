#!/usr/bin/env python3
"""体检会话里的闸：启停、结束进程、改配置、手动触发，常浩点名了这一个才放行。

SKILL.md 的 frontmatter 把它挂成 PreToolUse 钩子，只在用了本 skill 的会话里生效。它只会拦，不替任何操作批准。
他那句话是同意、叫停还是带条件，由会话读，这里不猜。这里只核对程序查得准的五件事：
命令末尾 `# 他说：「…」` 抄的真是他的话，整句没掐头去尾；那句话点到了命令动的每一个；他后来又说过话的，会话看过；改配置之前留了底；不删，只挪。
只回了「可以」的，再写 `问过：「…」`：他答的那条消息里要写着这个任务，而且只写了这一个。他用别的叫法说的，再写 `叫它：「…」`：那个词要在他话里，清单上只有这一条这么叫。
话里的数字是编号、日期还是份数，写得明白的（「处理 1、3」「第 2 条」）才自动算编号，别的也由会话用 `叫它：「1」` 指出来。
"""
import filecmp
import glob
import json
import os
import plistlib
import re
import shlex
import sys
import time
import unicodedata
from contextlib import suppress
from functools import lru_cache
from pathlib import Path

LAUNCHCTL = "load|unload|bootstrap|bootout|kickstart|kill|stop|start|enable|disable|remove|submit|setenv|unsetenv"
# 套在命令外面的壳：后面写着哪些选项要多带一个词
WRAPPERS = {**dict.fromkeys("nohup nice time command builtin caffeinate if then do else elif while until ! function export local readonly declare".split(), ""),
            "sudo": "ughpCDRTUrt", "env": "uCP", "xargs": "IJEd", "timeout": "sk", "gtimeout": "sk", "exec": "a"}
RUNNERS = set("bash sh zsh node python python3 ruby perl deno bun tsx".split())
AGENTS, MOVES = "Library/LaunchAgents", "mv|cp|ln|install|rsync|ditto"
EDITS = r"(?:tee|chmod|chown|touch|truncate|(?:sed|perl) (?:.* )?-[a-zE]*i|plutil (?!(?:.* )?-o (?!\S*LaunchAgents/))(?:.* )?-(?:replace|insert|remove|convert)|defaults (?:write|delete|import)|PlistBuddy .*-c \W?(?!\W|Print))\b"
# 命令整个没看懂时的退路：照字面认，像动手的就算
RAW = rf"\blaunchctl\s+(?:{LAUNCHCTL})\b|\b(?:kill|pkill|killall|hermes)\b|\bcrontab\b(?!\s+-l\b)|(?:>|\b(?:(?:rm|unlink|trash|{MOVES})\b|{EDITS}))[^\n]*{AGENTS}(?![\w.-])"
INSIDE = re.compile(rf"{AGENTS}(?![\w.-])")   # 正在用的那个文件夹；LaunchAgents.retired、LaunchAgents-备份 不是
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"\\]?)(\w+)['\"]?([^\n]*)\n(?:.*?\n)??[ \t]*\2[ \t]*(?=\n|$)", re.S)
INNER = re.compile(r"(?:\$|(?<!\S)[<>])\(((?:[^()]|\([^()]*\))*)\)|`([^`]*)`")
QUOTED = re.compile(r"'([^']*)'|\"((?:\\.|[^\"\\])*)\"|\\(.)", re.S)
SCAN = re.compile(r"(?<![^\s;&|()])\#[^\n]*|(?P<to>(?:&|(?<![^\s;&|()])\d+)?(?:>[>|]?(?!\()|<<<|<(?![<(]))(?:(?P<fd>&[\d-]+)|&(?!&))?)"      # 词首的注释；重定向
                  r"|(?P<end>[;&|()\n]+|(?<![^\s;&|()])[{}](?![^\s;&|()]))|(?P<word>(?:'[^']*'|\"(?:\\.|[^\"\\])*\"|\\.|[^\s;&|()<>])+)", re.S)
# 他话里能当编号的数字。「2 个」「3 条都处理」「1.5」「PR#1」不是；「第 3 条」「1、3 条」是，norm 里先把「条」去掉
COUNTED = "(?:个(?!人)|项(?!目)|处(?!理|置)|批(?!准)|版(?!本)|步(?!骤)|分(?!析|开)|月(?!报)|年(?!报)|人(?!工)|时间|小时|台(?!账)|[条件份轮次遍天周点秒层组场])"
NUMBER = rf"(?<![a-z0-9_.:/#-])(\d{{1,3}})(?![a-z0-9_%]|[.:/-]\d|\s*{COUNTED})"
# 动作词、语气词。一小句里除了数字只有这些，数字才一看就是编号：「处理 1、3」「先弄 2 吧」；「最晚周一」「方案 1」「1 张截图」都还有别的字
PLAIN = ("重新加载|重新启动|重启|补跑|重跑|停掉|停用|启动|启用|加载|处理|解决|搞定|修复|修好|恢复|挪走|移走|归档|批准|删掉|清理|清掉|整理|下线|关掉|打开|更新|残留|文件|那个|这个|那条|这条|全部|帮我|麻烦|一下|一起|"
         "直接|现在|马上|赶紧|可以|同意|没问题|谢谢|按你说的|照你说的|按推荐|按建议|照做|以及|还有|好的|ok|[跑停修挪删清关开装弄搞做改请你先就只把也都全再下吧呗啊呀哈哦嗯啦了嘛的掉好行和跟与及那这]")
# 清单里的一条从这里起：行首的编号；一行写好几条的（「注意：3 …；12 …」），分号、冒号后面的编号也算。「3 个任务没跑」是数量
ITEM = re.compile(r"(?:^(?!  )|(?<=[;:]))[^\w\n]{0,8}(\d{1,3})(?=[^\w.%:]|[.:)](?!\d)|$)(?![-/,]\d|\s*(?:个(?!人)|项(?!目)|条(?!目)))", re.M)
NUMERALS = "一二三四五六七八九"


def names_of(base):
    """任务和配置文件在话里的叫法：全名、去掉 .plist 以后的主干、主干最后一段。"""
    stem = re.sub(r"\.plist.*", "", base)
    return {base, stem, stem.rsplit(".", 1)[-1]}


@lru_cache(maxsize=None)
def tasks(home, hint=""):
    """登记的任务：[(在话里能怎么叫, 它的配置文件和脚本)]。给了文件名就只细认提到过它的，免得每条命令都去导入体检脚本。"""
    out, hermes = [], home / ".hermes"
    raws = {p: p.read_bytes() for p in [*(home / AGENTS).glob("*.plist"), *hermes.glob("cron/jobs.json"), *hermes.glob("profiles/*/cron/jobs.json")] if p.is_file()}
    raws = {p: raw for p, raw in raws.items() if raw[:6] == b"bplist" or re.search(rb"(?<![\w.-])" + re.escape(hint.encode()) + rb"(?![\w.-])", raw + p.name.encode())}
    if raws:
        sys.dont_write_bytecode = True   # 体检只读，别往仓库里写缓存
        import checkup   # 认路径和体检脚本用同一份办法
    for path, raw in raws.items():
        with suppress(Exception):   # 坏的配置，体检自己会报
            if path.suffix == ".json":
                out += [({str(j["id"]), str(j.get("name")), re.split(r"\s*[(（]", str(j.get("name")))[0]}, [path.parents[1] / "scripts" / (j.get("script") or "")]) for j in json.loads(raw)["jobs"]]
                continue
            task = plistlib.loads(raw)
            got = checkup.check_program(task, home)
            argv = shlex.join([got.program or "", *map(str, (task.get("ProgramArguments") or [])[1:])])
            runs = [f for words, _, here, run, _ in walk(argv, got.workdir or "/", home, {}) for f in [run, *(os.path.join(here, w) for w in words if re.search(r"\.(?:sh|py|rb|pl|[cm]?[jt]s)$", w))]]
            out.append((names_of(str(task.get("Label") or "")), [path, got.script or "", *runs]))
    return [(names, [os.path.realpath(f) for f in files if os.path.isfile(f) and not re.match("/(usr|s?bin|System|opt/homebrew)/", str(f))]) for names, files in out]


def called(path, home):
    """要点名才能动的东西，返回它在话里能怎么叫：LaunchAgents 里的、Hermes 的任务表、登记的脚本、装着这些脚本的目录。别的返回空集。"""
    base, real, agent = os.path.basename(path), os.path.realpath(path), INSIDE.search(path) or path.endswith("/cron/jobs.json")
    owners = [names for names, files in tasks(home, base) if any(f == real or not agent and f.startswith(real + "/") for f in files)]
    owners += [names_of(base) if ".plist" in base else {base}] if agent else []
    return {base}.union(*owners) if owners else set()


def pieces(command):
    """拆成一段段简单命令：[(词, 写到哪些文件, 是不是接在管道后面)]。注释去掉，重定向单拿出来，引号里的不拆。"""
    out, to = [([], [], False)], ""
    for m in SCAN.finditer(command):
        words, files, piped = out[-1]
        if m["word"]:
            word = QUOTED.sub(lambda q: (q[1] or "") + re.sub(r"\\(.)", r"\1", q[2] or "", flags=re.S) + (q[3] or ""), m["word"])
            (files if ">" in to else [] if to else words).append(word)
        elif m["end"]:
            pipe = m["end"].strip() in ("|", "|&")
            out[-1:] = [out[-1], ([], [], pipe)] if words or files else [([], [], piped or pipe)]
        to = "" if m["fd"] else m["to"] or ""
    return [piece for piece in out if piece[0] or piece[1]]


def walk(command, here, home, values):
    """一条条给出简单命令：(词, 写到哪些文件, 当时的目录, 跑的是哪个文件, $(…) 和管道里喂给它的那几段)。变量、for、cd、bash -c 都先展开。"""
    hidden, words, chain = values.setdefault("$(", []), [], []
    keep = lambda text: hidden.append(text) or f"\2{len(hidden) - 1}\2"   # 要跑了才知道的值，原地留个占位符
    def expand(word):   # for 循环的变量有几个值，就出几个词
        word = re.sub(r"(?:^|(?<==))~(?=/|$)", str(home), word)
        m = next((m for m in re.finditer(r"\$(?:(\w+)|\{(\w+)[^}]*\})", word) if values.get(m[1] or m[2])), None)
        return [word[:m.start()] + value + tail for tail in expand(word[m.end():]) for value in values[m[1] or m[2]]][:500] if m else [word]
    command = re.sub(r"\$\(which ([\w.-]+)[^()|;]*\)", r"\1", HEREDOC.sub(r"\3", command).replace("\\\n", " ").replace("command -v ", "which "))   # heredoc 的正文是数据；$(command -v node) 就是 node
    while INNER.search(command):
        command = INNER.sub(lambda m: keep(m[1] or m[2] or ""), command)
    for raw, files, piped in pieces(command):
        chain, given = [*chain, shlex.join(words)] if piped else [], ""
        for i in re.findall("\2(\\d+)\2", " ".join(raw + files)):
            yield from walk(hidden[int(i)], here, home, values)
        words = [w for word in raw for w in expand(word)]
        if words[:1] == ["for"] and words[2:3] == ["in"]:
            values[words[1]] = words[3:]
        shell, hole = "", "{}"
        while words and (os.path.basename(words[0]) in WRAPPERS or re.match(r"-|\w+=|[\d.]+[smhd]?$", words[0])):
            name, _, value = words.pop(0).partition("=")
            values.update({name: [value[:4000]]} if value else {})
            given = keep(" | ".join(chain)) if name == "xargs" else given
            shell = os.path.basename(name) if os.path.basename(name) in WRAPPERS else shell
            if len(name) == 2 and name[0] == "-" and name[1] in WRAPPERS.get(shell, "") and words:
                hole = words.pop(0) if name in ("-I", "-J") else words.pop(0) and hole
        given, words = (words[1], words[words.index("-exec") + 1:]) if "-exec" in words else (given, words)
        words = ([w.replace(hole, given) for w in words] if given and hole in " ".join(words) else [*words, given] if given else words) or [""]
        program, plain = os.path.basename(words[0]), [a for a in words[1:] if a[:1] != "-"]
        run = next((a for a in words[1:] if a == "-" or a[:1] != "-"), "") if program in RUNNERS else words[0] if "/" in words[0] else ""   # python3 - 的代码从标准输入来
        fed = [[x for w in ws for x in expand(w)] for i in re.findall("\2(\\d+)\2", " ".join(words)) for ws, _, _ in pieces(hidden[int(i)]) if ws]
        yield words, [os.path.join(here, f) for file in files for f in expand(file)], here, run and os.path.join(here, run), fed
        values.update(dict.fromkeys(plain, [keep(" | ".join(chain))]) if program == "read" else {})   # … | while read f
        if program == "cd" and plain:
            here = os.path.join(here, plain[0])
        elif program == "eval" or program in ("bash", "sh", "zsh") and any(re.fullmatch(r"-[a-z]*c", a) for a in words):
            yield from walk(" ".join(plain), here, home, values)


def actions(command, cwd, home):
    """这条命令会动什么：[(动作, 对象, 对象在话里能怎么叫)]。只读的返回空。"""
    found, values, saved = [], {"HOME": [str(home)]}, set()
    def kept(path):   # 改之前留没留底：这条命令前面刚拷过，或者 LaunchAgents.retired 这类文件夹里有一份。那份要么和现在一模一样，要么是今天留的、留完又改过；都不是的，是别的旧文件
        copies = glob.glob(f"{glob.escape(str(home / AGENTS))}[.-]*/**/{glob.escape(os.path.basename(path))}*", recursive=True)
        return os.path.realpath(path) in saved or any(os.path.isfile(f) and (filecmp.cmp(f, path, shallow=False) or time.time() - 86400 < os.stat(f).st_ctime <= os.stat(path).st_mtime) for f in copies)
    show = lambda thing: re.sub("\2(\\d+)\2", lambda m: f"$({show(values['$('][int(m[1])])})", thing)
    hunted = lambda segs: {re.sub(r".*:(?=\d+$)|[\[\]\\^$]", "", w) for s in segs if re.search("grep|kill|lsof", s[0]) for w in s[1:] if w[:1] != "-" or re.search(r":\d+$", w)}   # 找进程时写明的端口、匹配词
    for words, files, here, run, fed in walk(command, str(cwd), home, values):
        program, args, plain = os.path.basename(words[0]), words[1:], [a for a in words[1:] if a[:1] not in ("", "-")]
        line, touched, copied = " ".join([program, *args]), [], set()
        full = lambda w: os.path.normpath(os.path.join(here, home / AGENTS if w[:1] == "\2" and INSIDE.search(show(w)) else "", w))   # $(ls ~/Library/LaunchAgents/…) 算出来的，也是那里面的
        paths = lambda: [p for w in plain for p in (glob.glob(full(w)) if re.search(r"[*?\[]", w) else []) or [full(w)]]
        if re.match(rf"launchctl (?:{LAUNCHCTL})\b", line):
            targets = [a for a in plain[1:] if not re.fullmatch(r"(?:gui|user|pid|login)/[^/]+/?|system/?", a)][plain[0] == "kill":]   # kill 后面先写信号
            found += [("启停任务", os.path.basename(t).removesuffix(".plist"), ".plist" in t and called(os.path.join(here, t), home) or names_of(os.path.basename(t)) | hunted(fed)) for t in targets or [""]]
        elif program == "kill" and args[:1] not in (["-0"], ["-l"], ["-L"]):
            pids = [p.lstrip("-") for p in re.sub(r"^kill(?: -[sn] \w+| -\w+)?", "", line).split() if p != "--" and not re.match(r"-?(?:\$!|%)", p)]   # $! 和 %1 是它自己刚起的
            found += [("结束进程", pid, {"进程", *re.findall(r"^\d+$", pid)} | hunted(fed)) for pid in pids]
        elif program in ("pkill", "killall"):
            found.append(("结束进程", " ".join(plain), {"进程"} | hunted([words])))
        elif program == "crontab" and "-l" not in args:
            found.append(("改", "crontab", {"crontab"}))
        elif program == "hermes":
            found += [("运行 hermes 命令", " ".join(plain), names) for names in ([ns for ns, _ in tasks(home) if ns & set(plain)] or [{plain[-1]}] if "cron" in plain else [{"hermes"}])]
        elif program in ("rm", "unlink", "trash") or program == "find" and "-delete" in args:
            touched = [("删", p) for p in paths()]
        elif program in MOVES.split("|") and plain:
            *sources, target = paths()
            files += [os.path.join(target, os.path.basename(s)) for s in sources] if os.path.isdir(target) else [target]
            away = not re.search("(?m)^\2|\\$|^(?:/private)?/tmp/|/" + AGENTS + "/", f"{plain[-1]}\n{target}/")   # 去处没写明、是 /tmp、还在 LaunchAgents 里的，不算整理残留
            trashed = "/.Trash/" in f"{target}/"   # 挪进废纸篓就是删
            copied = {os.path.realpath(p) for p in sources} if away and program in ("cp", "ditto", "rsync", "install") else set()
            touched = [("删" if trashed else "挪残留" if away and os.path.dirname(p).endswith("/" + AGENTS) and not p.endswith(".plist") else "挪", p) for p in sources if program == "mv"]
        elif re.match(EDITS, line):
            files += [p for p in paths() if ".plist" in show(p) or os.path.exists(p)]   # 别把 's/a/b/' 当成文件
        elif re.match(r"(?:npm|pnpm|yarn|bun|pip3?|uv|poetry) (?:.* )?(?:install|i|add|ci|remove|uninstall|update|upgrade|sync)(?: |$)", line):
            touched = [("改项目依赖", p) for p in dict.fromkeys([here, *paths()]) if not f"{home}/".startswith(p.rstrip("/") + "/")]
        elif os.path.isfile(run) and not {"--check", "-n", "-m"} & set(args):
            touched = [("手动跑一次任务", run)]
        unsaved = [("没备份就改", f) for f in files if program not in ("chmod", "chown", "touch") and re.search(rf"/{AGENTS}/|/cron/jobs\.json$", f) and os.path.isfile(f) and not kept(f)]
        found += [(action, os.path.basename(path), called(path, home)) for action, path in touched + [("改配置或脚本", f) for f in files if not f.startswith("/dev/")] + unsaved]
        saved |= copied
    return list(dict.fromkeys((action, show(thing), frozenset(norm(n) for n in names if len(n) > 1)) for action, thing, names in found if names))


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
    if record.get("entrypoint") == "sdk-cli" or record.get("turnOrigin") == "sdk":     # claude -p 派的单不是他；盲测时命令行加 --trust-sdk 放开
        return text if "--trust-sdk" in sys.argv else ""
    return text if record.get("turnOrigin") in (None, "human") and not re.match(r"<[a-z-]+>|Another Claude session sent|This session is being continued|\[Request interrupted", text) else ""


def talk(transcript):
    """[(是不是他说的, 文字, 他是在答哪道选择题, 第几条记录)]，按先后。弹选择题的答案、他在 agent 干活时插进来的话，都算他说的。"""
    out = []
    with open(transcript, "rb") as log:   # 记录能有几百 MB，大头是工具输出，用不上的不解析
        lines = [line for line in log if (b'"tool_result"' not in line or b'"answers"' in line) and re.search(rb'"(?:user|assistant|queued_command)"', line)]
    for n, line in enumerate(lines):
        with suppress(ValueError, AttributeError):
            record = json.loads(line)
            cut, picked = record.get("attachment") or {}, record.get("toolUseResult")
            if cut.get("type") == "queued_command":
                record.update(type="user", origin=cut.get("origin") or {}, isMeta=cut.get("isMeta"), message={"content": cut.get("prompt")})
            if record.get("type") == "assistant" and not record.get("isSidechain"):
                out.append((False, "\n".join(b.get("text", "") for b in (record.get("message") or {}).get("content") or [] if isinstance(b, dict) and b.get("type") == "text").strip(), "", n))
            elif record.get("type") == "user":
                for question, answer in picked["answers"].items() if isinstance(picked, dict) and isinstance(picked.get("answers"), dict) else []:
                    own = [q for q in picked.get("questions") or [] if isinstance(q, dict) and q.get("question") == question]
                    out.append((True, "，".join(answer) if isinstance(answer, list) else str(answer), f"{question}\n{json.dumps(own, ensure_ascii=False)}", n))
                out.append((True, his_words(record), "", n))
    return [one for one in out if one[1]]


@lru_cache(maxsize=None)
def digits(text):
    """全角半角、大小写、「第一条」「一号」和「1」，都写成一种。"""
    return re.sub(rf"(?<=第)\s*[{NUMERALS}](?!十)|(?<![十{NUMERALS}])[{NUMERALS}](?=[条号项、,和跟\s]|$)", lambda m: str(NUMERALS.index(m[0].strip()) + 1), unicodedata.normalize("NFKC", text).lower())


@lru_cache(maxsize=None)
def norm(text):
    """「第 1 条」「1、3 条」只留数字。「这一条」「第一批」换成数字后面还跟着量词，NUMBER 不认。"""
    return re.sub(r"第\s*(\d{1,3})\s*[条个项号件]?", r" \1 ", re.sub(r"(?<=\d)(\s*[、,和跟]\s*\d{1,3})\s*[条项]", r"\1 ", digits(text)))


def plain(text):
    """只有数字、动作词和语气词。"""
    return not re.sub(rf"{PLAIN}|\d+|[\W_]+", "", text)


@lru_cache(maxsize=None)
def numbers(text):
    """话里一看就是清单编号的数字：「第 N 条」，或者整小句只有编号、动作词和语气词。「1 行」「1 下」分不清是编号还是数量，不算。"""
    ones = [one for one in map(norm, sentences(text)) if plain(one) and not re.search(r"\d\s*[行下]", one)]
    return [*dict.fromkeys(map(int, re.findall(r"第\s*(\d{1,3})\s*[条项]", digits(text)) + [n for one in ones for n in re.findall(NUMBER, one)]))]


def pointed(nicks, said):
    """会话用 `叫它：「1」` 指出来的编号，话里要真有这个数字。「1-3」是一段，「2345 都做」是连着写的几个。"""
    for nick in (re.sub(r"\s|[条项号]$", "", norm(one).strip()) for one in nicks):
        span = re.fullmatch(r"(\d{1,3})[-–—~到至](\d{1,3})", nick)
        if span and re.search(rf"(?<![\w.:/#-]){span[1]}\s*[-–—~到至]\s*{span[2]}(?![\w%]*[\d%])", said):
            yield from range(int(span[1]), int(span[2]) + 1)
        elif len(nick) > 2 and nick in "123456789" and re.search(rf"(?<![\w.:/#-]){nick}(?![a-z0-9_%.:/-])", said):
            yield from map(int, nick)
        elif nick.isdecimal():
            yield from {int(nick)} & {int(n) for n in re.findall(NUMBER, said)}


def sentences(text):
    """按逗号、句号、换行拆成一小句一小句。"""
    return [one for one in re.split(r"[,。;!?\n]+", unicodedata.normalize("NFKC", text)) if one.strip()]


def clauses(text):
    """一小句一小句，空白和标点不计，核对是不是照抄时用。"""
    return [re.sub(r"[\W_]+", "", one.lower()) or one for one in sentences(text)]


def shown(text, most=400):
    """把他的话给会话看。太长就截，截了多少要写明：「先别重启」正好在后半截，不说就漏了。"""
    return f"「{text[:most]}」" + (f"（后面还有 {len(text) - most} 字，回去看原话）" if len(text) > most else "")


def whole(quote, text):
    """抄的是他这条消息里的整句就返回他的原文，断句照他的；连着几句也行。掐头去尾不算：「先别重启 1」抄成「重启 1」，意思就反了。"""
    want, bits = "".join(clauses(quote)), clauses(text)
    if quote.strip() == text.strip():
        return text
    return next(("，".join(sentences(text)[i:j]) for i in range(len(bits)) for j in range(i + 1, min(len(bits), i + len(want)) + 1) if "".join(bits[i:j]) == want), "") if want else ""


def says(text, names):
    """写着名字才算，card bot、cardbot 也是 card-bot。连着更长的不算：card-bot-2 不是 card-bot，cn.x.plist.bak 不是正在用的 cn.x.plist。"""
    return any(re.search(r"(?<![a-z0-9_.-])" + re.escape(n).replace(r"\-", "[- _]?") + r"(?![a-z0-9_-]|\.(?!plist(?!\.?[a-z0-9_-]))[a-z0-9])", text) for n in names)


@lru_cache(maxsize=None)
def items(answer):
    """答复里编了号的几条：[(编号, 文字)]。一条到下一个编号为止；隔了空行另起一段的不算它的，标题下面的算。「第 1 条要重启」是在提那一条，不是列它。"""
    text, out = norm(re.sub(rf"第\s*[\d{NUMERALS}]+\s*[条个项](?=\w)", "", answer)), []
    marks = [*ITEM.finditer(text)]
    for m, end in zip(marks, [*(m.start() for m in marks[1:]), len(text)]):
        body = text[m.start():end]
        out.append((int(m[1]), body if re.match(r"\s*(?:#|\*\*[^*\n]+\*\*[ \t]*\n)", body) else re.split(r"\n\s*\n(?=[^\s*|-])", body)[0]))
    return out


def label(text):
    """一条开头那截，任务名和显示名都在这里。"""
    return re.split(r"[,。;:!?|\n]", re.sub(r"^\W*(?:\d{1,3}\W+)?", "", text), maxsplit=1)[0]


@lru_cache(maxsize=None)
def parts(text):
    """一条里的显示名：开头那截按括号隔开，各算一个。最后一个括号后面写的是情况（「盯价（price-watch）没跑」），不算；只是动作词的也不算。"""
    bits = re.split(r"[()\[\]`*]+", label(text))
    return {one.strip() for one in bits[:-1] or bits if len(one.strip()) > 1 and not plain(one)}


def numbered(numbers, answers):
    """这些编号指的是哪几条：最近一份有这个编号的清单说了算；同一份里编了两遍的，两处都给。"""
    return [next(filter(None, ([text for n, text in items(answer) if n == number] for answer in answers)), []) for number in numbers]


def named(quote, names, answers, others, nicks=(), full=False):
    """他这句点到它没有：写着名字；或者写着编号、别的叫法，而最近一份有这个编号、这个叫法的清单里，那一条写的正是它。
    nicks 是会话指出来的叫法：清单那一行里还有「还是」「每天」这些词，哪个词是在叫它，程序不猜。full：会话自己问的话，要写「第 N 条」或者完整的显示名。"""
    said, every = norm(quote), set().union(*others)
    if says(said, names):
        return True
    for same in numbered([*numbers(quote), *(() if full else pointed(nicks, said))], answers):
        mine = [says(text, names) for text in same]
        if any(mine) and not any(says(text, every) for text, own in zip(same, mine) if not own):   # 两张清单都有第 1 条、说的不是一回事，不算
            return True
    words = {w for w in map(norm, nicks) if len(re.sub(r"\W", "", w)) > 1 and not plain(w) and w in said}
    called = lambda w, text: w in (parts(text) if full else label(text))
    for answer in (a for a in answers if any(w in norm(a) for w in words)):   # 没提这个叫法的不用细看：任务多、答复长时，全看一遍要二十几秒
        own = {n for n, text in items(answer) if says(text, names)}
        known = [(text, n in own) for n, text in items(answer)] + [(line, says(line, names)) for line in norm(answer).splitlines() if says(line, names | every)]
        mine, rest = ({w for text, his in known if his == side for w in words if called(w, text)} for side in (True, False))
        if mine or any(says(text, every) for text, his in known if not his and any(called(w, text) for w in words)):   # 单独问的那条只写了显示名，不知道是谁：往前找列过名字的
            return bool(mine - rest)
    return False


def elsewhere(text, names, answers, others, nicks=()):
    """话里用编号、显示名提到了别的哪几个任务。只拿来多拦：问他的那句并着说了几条，或者他点的是别的，都要认得出。"""
    said = norm(text)
    found = [one for same in numbered(numbers(text), answers) for one in same]
    words = {w for w in map(norm, nicks) if len(w) > 1 and not plain(w) and w in said}
    for answer in answers:
        if norm(answer) != said:
            found += [one for one in {*(one for _, one in items(answer)), *norm(answer).splitlines()} if any(p in said for p in parts(one)) or any(w in label(one) for w in words)]
    return [ns for ns in others if any(says(one, ns) and not says(one, names) for one in found)]


def refusal(note, found, transcript, home):
    """不放行的理由；放行返回空串。"""
    marked = lambda mark: next(iter(re.findall(mark + r"[:：]\s*「((?:[^「」]|「[^「」]*」)+)」", note)), "")
    quote, asked, latest = marked("他说"), marked("问过"), marked("后来")
    nicks = re.findall(r"叫它[:：]\s*「([^「」]+)」", note)
    if not quote:
        return (f"这一步会动他的电脑：{'、'.join(dict.fromkeys(f'{a} {t}'.strip() for a, t, _ in found))}。先停下问他：要处理的每一条都写清任务名、动什么、会不会对外发东西、怎么回退；配置里带 RunAtLoad 的，一加载就会马上跑一次；要登录或换凭据的，得他自己来。他点名哪条再做哪条。"
                "他已经点名的，用 Bash 执行，在命令末尾加注释 `# 他说：「照抄他点名的那句」`；他只回了「可以」的，注释里再加 `问过：「照抄你问他的那句」`；他用的是别的叫法，再加 `叫它：「他用的那个词」`。「都处理」「你看着办」不算点名（只挪残留文件的，列过清单就算）。"
                "这里只核对原话和点名；他是同意、叫停还是带条件，由你读，拿不准就问。")
    said, listed = talk(transcript), [{norm(n) for n in names if len(n) > 1} for names, _ in tasks(home)]
    hits = [i for i, (his, text, *_) in enumerate(said) if his and whole(quote, text)]
    if not hits:
        cut = next((text for his, text, *_ in reversed(said) if his and "".join(clauses(quote)) in "".join(clauses(text))), "")
        return f"抄整句，别掐头去尾。他那条的原文：{shown(cut)}。" if cut else f"在他的消息里找不到「{quote}」。要一字不差照抄他说过的话；他没说过，就先问他。"
    for action, thing, names in found:
        at = max([i for i in hits if says(norm(said[i][2]), names)] or hits)   # 几道选择题答得一样的，看问的是它的那一题
        words = whole(quote, said[at][1])
        answers = [text for text in (said[at][2], *(text for his, text, *_ in reversed(said[:at]) if not his)) if text][:50]
        newer = [text for his, text, _, n in said[at + 1:] if his and n > said[at][3]]
        others, last = [ns for ns in listed if not ns <= names], norm(answers[0]) if answers else ""
        names = names.difference(*others)   # 几个任务都能这么叫的，不算点名
        listed_it = action == "挪残留" and any(says(norm(a), {norm(thing)}) for a in answers)
        fine, mixed = named(words, names, answers, others, nicks), []
        if listed_it and not fine:   # 列过清单的残留，笼统点头就算。他还点了别的任务的，看会话指的是哪一小句，那一小句里不能有别的任务
            bits = sentences(words)
            free = [one for one in bits if not numbers(one) and not says(norm(one), set().union(*others)) and not elsewhere(one, names, answers, others, nicks)]
            fine = len(free) == len(bits) or any(clauses(one) == clauses(nick) for one in free for nick in nicks)
        elif not fine and asked and thing not in ("jobs.json", "crontab"):   # 几个任务共用的表，本来就该写明改的是哪一个
            also = elsewhere(answers[0], names, answers, others) if answers else []
            mixed = [max(ns, key=len) for ns in others if ns in also or says(last, {n for n in ns if re.search(r"[-.\d]|[^\x00-\x7f]", n)})][action == "结束进程":]   # 进程号看不出是谁的，消息里写着的那一个就是它
        reason = next(why for hit, why in (   # 从上往下，第一条对上的算数
            (not names or re.search("[$\2]", "".join(names)), f"命令里看不出动的是哪一个（{action} {thing}）。把名字直接写进命令，别用变量。"),
            (newer and not (latest and whole(latest, newer[-1])), f"他后来又说了{'、'.join(map(shown, newer))}。逐句看有没有叫停、换一条、带条件：有就照他后来说的；都不影响这一步的，注释里再加 `后来：「照抄他最后那条里的一整句」`。"),
            (action == "删" and "删" not in quote, "不删，只挪：挪到 ~/Library/LaunchAgents.retired/<今天日期>/，并在同目录的 说明.txt 记一行怎么挪回。"),
            (action == "挪残留" and not fine and not listed_it, f"之前的答复里没写出 {thing}。先把要挪的文件名一个个列给他看，再请他点头。"),
            (listed_it and not fine, f"他这句里点了别的任务，看不出 {thing} 也在内。哪一小句是让你挪它的，注释里再加 `叫它：「照抄那一小句」`；没有就先问他。"),
            (not fine and not asked, f"「{quote[:40]}」没点名是 {thing or action}（「都处理」不算点名）。他用的是别的叫法，注释里再加 `叫它：「他用的那个词」`，要在他话里，清单上只有这一条这么叫；他话里的数字就是清单编号的，写那个数字，像 `叫它：「1」`；他是在答你单独问的这一条，就加 `问过：「照抄你问他的那句」`；没单独问过就先问，一次只问一条：做什么、会不会对外发东西、怎么回退，让他回「处理 <编号或名字>」。"),
            (not fine and ("".join(clauses(asked)) not in "".join(clauses(answers[0] if answers else "")) or not named(asked, names, answers, others, nicks, full=True)), f"「问过」要照抄他答的那条消息里你问他的话，里面要写着 {thing or action}，或者「第 N 条」；写的是清单上完整的显示名，再加 `叫它：「显示名」`。没这么问过就先问。"),
            (not fine and mixed, f"他答的那条消息里还写着 {'、'.join(mixed[:3])}，他只回了「{quote[:40]}」，看不出是哪一个。单独问这一条，消息里只写它，再等他点头。"),
            (action == "没备份就改", f"先备份再改：同一条命令里先把 {thing} 拷一份到 ~/Library/LaunchAgents.retired/<今天日期>/，在同目录的 说明.txt 记一行怎么放回去，用 && 接着改。改完先 `plutil -lint`，通过了再重新加载；`bootout` 之后等它卸完再 `bootstrap`。"),
            (True, "")) if hit)
        if reason:
            return reason
    return ""


def leave_note(session, home):
    """Claude Code 把 skill 自带的挂钩记在进程里，会话退出重开就没了，他隔天回「处理 3」时闸已经不在。
    所以头一回跑就按会话号留张条子，写明闸在哪；agent-kit 的 skill-gate.sh 看见条子，接着叫它把关。两个月前的条子清掉。"""
    folder = home / "Library/Application Support/my-skills/gates"
    if re.fullmatch(r"[\w-]+", session):
        with suppress(OSError):
            if (folder / session).exists():
                return os.utime(folder / session)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / session).write_text(os.path.abspath(__file__), encoding="utf-8")
            for old in folder.iterdir():
                if old.stat().st_mtime < time.time() - 60 * 86400:
                    old.unlink()


def main():
    data, home, found = json.loads(getattr(sys.stdin, "buffer", sys.stdin).read()), Path.home(), None   # 按字节读：语言环境设成 ASCII 时也不能崩，崩了就等于放行
    leave_note(str(data.get("session_id") or ""), home)
    given = data.get("tool_input") or {}
    path, command = str(given.get("file_path") or ""), str(given.get("command") or "")
    try:
        found = called(path, home) if path else actions(command, data.get("cwd") or str(home), home)
        reason = found and ("改配置和脚本走命令行，方便留下他点名的原话：先备份，再用 plutil 或 sed 改，命令末尾加 `# 他说：「照抄他点名的那句」`。" if path
                            else refusal(command + "\n" + str(given.get("description") or ""), found, data.get("transcript_path"), home))
    except Exception as error:   # 认出要动手的，核对不了就拦；连命令都没看懂的，照字面认，免得把只读检查也卡死
        reason = (found or re.search(RAW, "> " + path if path else command)) and f"核对不了他点没点头（{type(error).__name__}）。把要执行的命令写给他，请他自己来，或等他再确认一次。"
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": "体检的闸：" + reason}}))


if __name__ == "__main__":
    main()
