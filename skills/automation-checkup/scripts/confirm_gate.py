#!/usr/bin/env python3
"""体检会话里的闸：启停、结束进程、改配置、手动触发，常浩点名了这一个才放行。

SKILL.md 的 frontmatter 把它挂成 PreToolUse 钩子，只在用了本 skill 的会话里生效。它只会拦，不替任何操作批准。
他那句话是同意、叫停还是带条件，他说的编号指的是清单上哪一条，都由会话读；这里不猜，也不去认会话写的清单怎么排、第几条是谁。这里只核对程序查得准的五件事：
命令末尾 `# 他说：「…」` 抄的真是他的话，整句没掐头去尾；命令动的每一个，他都点到了；他后来又说过话的，会话看过；改配置之前留了底；不删，只挪。
点到了，是他话里就写着任务名、文件名、进程号；或者会话写 `叫它：「3」`，指出他用的编号、叫法：它原样在他这句话里，不是文件名，也不是别的登记任务的名字；不是编号的，还得是他看过的某一行里和这个对象的名字写在一起的词，不能是「都处理」「没问题」这种谁都指不出的话。一个编号、一个叫法只指一个。
只回了「可以」的，再写 `问过：「…」`：他答的那次答复里有这句问话（带问号或「吗」），问话里写着这一个（任务名、「第 N 条」，或者会话指出的叫法），没并着写别的登记过的任务，也没有第二个「第 N 条」。问话里只有编号、叫法的，一句只放行一个对象。
多拦只是多问一句。
"""
import filecmp
import glob
import json
import os
import plistlib
import re
import shlex
import signal
import sys
import time
import unicodedata
from contextlib import suppress
from functools import lru_cache
from pathlib import Path

PATIENCE = 12      # 秒。全局那道钩子 20 秒超时，超时等于放行，所以闸自己先掐表，到点没核对完就拦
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
# 能当编号的数字。「2 个」「3 条都处理」「1.5」「PR#1」不是；「第 3 条」「1、3 条」「#3」是，norm 里先换成光秃秃的数字
COUNTED = ("(?:个(?!人|性)|项(?!目)|处(?!理|置|方)|批(?!准|量|改)|版(?!本|权)|步(?!骤|数)|分(?!析|开|享|类|发|组|店|销|账|流)|月(?!报|度|结|会)|日(?!报|程|历|志|常|记|结|更)|年(?!报|度|会)|人(?!工|员|事|才|脸)|时间|小时|台(?!账)|"
           "周(?!报|会|刊|年)|天(?!气)|点(?!名|评|赞|播)|条(?!件|目|码)|件|份(?!额)|封(?!面)|张|套(?!餐|利)|页(?!面)|轮(?!询|播)|次(?!日|要)|遍(?!历)|秒(?!杀)|层|组(?!织|件|合)|场(?!地|馆|景|次)|号(?=[店盘机线楼库仓站])|家(?![里目])|单(?![独号子据价位])|位(?!置)|名(?![字称])|种(?!子)|笔(?!记)|只(?=[都全也的吧了\\d]|一起|\\s*$))")
NUMBER = rf"(?<![a-z0-9_.:/#-])(\d{{1,3}})(?![a-z0-9_%]|[.:/-]\d|\s*{COUNTED})"
# 收尾的状态行。收尾检查会逼着会话补发一条只有这几行的，他答的不是那条
SIGN_OFF = re.compile(r"(?m)^\W*(?:当前状态|下一步|主线)\W.*$")
# 动作词、语气词：光是这些字的，不能当成谁的叫法
PLAIN = ("重新加载|重新启动|重启|补跑|重跑|停掉|停用|启动|启用|加载|处理|解决|搞定|修复|修好|恢复|挪走|移走|归档|批准|删掉|清理|清掉|整理|下线|关掉|打开|更新|残留|文件|那个|这个|那条|这条|全部|帮我|麻烦|一下|一起|"
         "直接|现在|马上|赶紧|任务|可以|同意|没问题|谢谢|按你说的|照你说的|按推荐|按建议|照做|以及|还有|好的|一次|起来|再起|ok|[跑停修挪删清关开装弄搞做改请你先就只把也都全再下吧呗啊呀哈哦嗯啦了嘛的掉好行和跟与及那这第条号项个两几哪]")
# 说的是残留文件；光说「都挪走」「你看着办」的，去掉这些字以后不能再剩别的
LEFTOVER = re.compile(r"残留|旧(?:的|文件|配置|备份)|(?:没用|不用|多余|废弃)的?(?:文件|配置|备份)|没在用|备份文件(?!夹)|(?<![a-z0-9])bak(?![a-z0-9])|\.disabled|(?:挪|移|清|收|整理|归档)[^,。;:!?]{0,8}文件(?!夹)")
BLANKET = re.compile(r"你?看着[办来弄]|你来?[定决]定?|随你|听你的|没意见|剩下|其[他余]|备份文件夹|[一二两几这那]个?|收起来?|[移到走来嗯对的]")
OTHERWISE = re.compile("重启|重新|重跑|补跑|加载|停|启|修|装|打开|关|跑|更新|恢复")      # 说的是别的动作，不是「都处理」
A_FILE = re.compile(r"(?=[\d.]*[^\W\d])[\w-]+(?:\.[\w-]+)+")
NUMERALS = "一二三四五六七八九"
WORDS, CHARS = PLAIN.rsplit("|", 1)
# 只在判断「叫它」是不是笼统话时多认的几个词。不放进上面两张表：挪残留那条路也用它们，「先看着吧」不是让挪
LOOSE = "按你的|照办|这么办|交给你|继续|随便|统统|所有|都行|看着"
# 整词先认，再去零碎的字：先去掉「没」「一」，「没问题」「一起」就认不出了。数量（「三个」「五个都」）也指不出是谁
EMPTY = re.compile(rf"{WORDS}|{LOOSE}|{BLANKET.pattern}|{CHARS}|[要吗还是不没会能有在等已么呢{NUMERALS}十百两几]|\d+|[\W_]+")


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
            argv = shlex.join([got.program, *map(str, (task.get("ProgramArguments") or [])[1:])])
            runs = [f for words, _, here, run, _ in walk(argv, got.workdir or "/", home, {}) for f in [run, *(os.path.join(here, w) for w in words if re.search(r"\.(?:sh|py|rb|pl|[cm]?[jt]s)$", w))]]
            out.append((names_of(str(task["Label"])), [path, got.script or "", *runs]))
    return [(names, [os.path.realpath(f) for f in files if os.path.isfile(f) and not re.match("/(usr|s?bin|System|opt/homebrew)/", str(f))]) for names, files in out]


def called(path, home):
    """要点名才能动的东西，返回它在话里能怎么叫：LaunchAgents 里的、Hermes 的任务表、登记的脚本、装着这些脚本的目录。别的返回空集。"""
    base, real, agent = os.path.basename(path), os.path.realpath(path), INSIDE.search(path) or path.endswith("/cron/jobs.json")
    owners = [names for names, files in tasks(home, base) if any(f == real or not agent and f.startswith(real + "/") for f in files)]
    live = re.sub(r"\.plist[^/]*$", ".plist", path)
    spare = path != live and os.path.exists(path) and os.path.exists(live)   # 正在用的 cn.x.plist 旁边那份 .bak：要写全名，说「cn.x」指的是那个任务
    owners += [names_of(base) if ".plist" in base and not spare else {base}] if agent else []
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
        if words[:1] + words[2:3] == ["for", "in"]:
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
        words = ([w.replace(hole, given) for w in words] if hole in " ".join(words) else [*words, given] if given else words) or [""]
        program, plain = os.path.basename(words[0]), [a for a in words[1:] if a[:1] != "-"]
        run = next((a for a in words[1:] if a == "-" or a[:1] != "-"), "") if program in RUNNERS else words[0] if "/" in words[0] else ""   # python3 - 的代码从标准输入来
        fed = [[x for w in ws for x in expand(w)] for i in re.findall("\2(\\d+)\2", " ".join(words)) for ws, _, _ in pieces(hidden[int(i)]) if ws]
        yield words, [os.path.join(here, f) for file in files for f in expand(file)], here, os.path.join(here, run), fed
        values.update(dict.fromkeys(plain, [keep(" | ".join(chain))]) if program == "read" else {})   # … | while read f
        if program == "cd":
            here = os.path.join(here, *(plain[:1] or [str(home)]))
        for i in [0] if program == "eval" else [i for i, a in enumerate(words) if re.fullmatch(r"-[a-z]*c[a-z]*", a)][:1] if program in ("bash", "sh", "zsh") else []:      # bash -euo pipefail -c "…"
            yield from walk(" ".join(words[i + 1:]), here, home, values)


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
        paths = lambda: [p for w in plain for p in glob.glob(full(w)) or [full(w)]]
        if re.match(rf"launchctl (?:{LAUNCHCTL})\b", line):
            targets = [a for a in plain[1:] if not re.fullmatch(r"(?:gui|user|pid|login)/[^/]+/?|system/?", a)][plain[0] == "kill":]   # kill 后面先写信号
            found += [("启停任务", os.path.basename(t).removesuffix(".plist"), ".plist" in t and called(os.path.join(here, t), home) or names_of(os.path.basename(t)) | hunted(fed)) for t in targets or [""]]
        elif program == "kill" and args[:1] not in (["-0"], ["-l"], ["-L"]):
            pids = [p.lstrip("-") for p in re.sub(r"^kill(?: -[sn] \w+| -\w+)?", "", line).split() if p != "--" and not re.match(r"-?(?:\$!|%)", p)]   # $! 和 %1 是它自己刚起的
            found += [("结束进程", pid, ({pid} if pid.isdecimal() else hunted(fed)) or {show(pid)}) for pid in pids]
        elif program in ("pkill", "killall"):
            found.append(("结束进程", " ".join(plain), hunted([words]) or {program}))
        elif program == "crontab" and "-l" not in args:
            found.append(("改", "crontab", {"crontab"}))
        elif program == "hermes":      # 看看也算：它一跑就触发自己的启动维护，SKILL.md 写了体检时不跑
            what = " ".join(["hermes", *plain[:1]])
            gate = [n for ns, _ in tasks(home) if what == "hermes gateway" and any(re.search("hermes.*gateway", n) for n in ns) for n in ns]
            found += [("运行 hermes 命令", " ".join(plain), names) for names in ([ns for ns, _ in tasks(home) if ns & set(plain)] or [{plain[-1]}] if "cron" in plain else [{what, *gate}])]
        elif program in ("rm", "unlink", "trash") or program == "find" and "-delete" in args:
            touched = [("删", p) for p in paths()]
        elif program in MOVES.split("|") and plain:
            *sources, target = paths()
            files += [os.path.join(target, os.path.basename(s)) for s in sources] if os.path.isdir(target) else [target]
            away = not re.search("(?m)^\2|\\$|^(?:/private)?/tmp/|/" + AGENTS + "/", f"{plain[-1]}\n{target}/")   # 去处没写明、是 /tmp、还在 LaunchAgents 里的，不算整理残留
            trashed = "/.Trash/" in f"{target}/"   # 挪进废纸篓就是删
            copied = {os.path.realpath(p) for p in sources} if away and program != "ln" else set()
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
                out.append((False, "\n".join(b.get("text", "") for b in record.get("message").get("content") or [] if isinstance(b, dict) and b.get("type") == "text").strip(), "", n))
            elif record.get("type") == "user":
                for question, answer in picked["answers"].items() if isinstance(picked, dict) and isinstance(picked.get("answers"), dict) else []:
                    own = [q for q in picked.get("questions") or [] if isinstance(q, dict) and q.get("question") == question]
                    out.append((True, "，".join(answer) if isinstance(answer, list) else str(answer), f"{question}\n{json.dumps(own, ensure_ascii=False)}", n))
                out.append((True, his_words(record), "", n))
    return [one for one in out if one[1]]


@lru_cache(maxsize=None)
def digits(text):
    """全角半角、大小写、「第十二条」「第一条」「一号」和「12」「1」，都写成一种。"""
    text = re.sub(rf"第\s*([{NUMERALS}]?)十([{NUMERALS}]?)", lambda m: f"第{(NUMERALS.index(m[1]) + 1) * 10 + (NUMERALS.index(m[2]) + 1 if m[2] else 0)}", unicodedata.normalize("NFKC", text).lower())
    return re.sub(rf"(?<=第)[{NUMERALS}]|(?<![十{NUMERALS}])[{NUMERALS}](?=[条号项、,和跟\s]|$)", lambda m: str(NUMERALS.index(m[0]) + 1), text)


@lru_cache(maxsize=None)
def norm(text):
    """「第 1 条」「1、3 条」「#1」只留数字。「这一条」「第一批」换成数字后面还跟着量词，NUMBER 不认。"""
    text = re.sub(r"(?<=\d)(\s*[、,和跟]\s*\d{1,3})\s*[条项]", r"\1 ", digits(text))
    return re.sub(r"第\s*(\d{1,3})\s*[条个项号件]?|(?<![a-z0-9])(?<![a-z0-9] )#(\d{1,3})(?!\d)", lambda m: f" {m[1] or m[2]} ", text)


@lru_cache(maxsize=None)
def plain(text):
    """只有数字、动作词和语气词。"""
    return not re.sub(rf"{PLAIN}|\d+|[\W_]+", "", text)


def common(name):
    """push、server、daily 这种平常词，行文里随便就会写到。"""
    return not re.search(r"[-.\d\s]|[^\x00-\x7f]", name)


def meant(nick):
    """会话指的是编号，就是哪几个：「12」「第 12 条」「1、3」；「1-3」「1 到 3」是一段；「2345」是连着写的几个。不是编号的返回空。"""
    out = []
    for one in re.split(r"[、,/和跟与及\s]+", re.sub(r"\s*([-–—~到至])\s*", r"\1", re.sub(r"[#条项号]", " ", norm(nick))).strip()):
        span = re.fullmatch(r"(\d{1,3})(?:[-–—~到至](\d{1,3}))?", one)
        if not span:
            return [*map(int, one)] if one in "123456789" else []
        out += [*map(int, one)] if len(one) > 2 and one in "123456789" else range(int(span[1]), int(span[2] or span[1]) + 1)
    return out


@lru_cache(maxsize=None)
def spelled(word):
    """在话里找这个叫法：空白不计；数字、英文不能是更长的一截里的；数字收尾的，后面不能跟着量词（从「这 3 条都重启」里截出「这 3」，是数量）。"""
    core = re.findall(r"\d+|\S", norm(word)) or [r"\0"]
    tail = (r"(?![a-z0-9_%]|[.:/-]\d" + (rf"|\s*{COUNTED}" if core[-1].isdigit() else "") + ")") if re.match(r"[a-z0-9]", core[-1]) else ""
    return re.compile((r"(?<![a-z0-9_.:/#-])" if re.match(r"[a-z0-9]", core[0]) else "") + r"\s*".join(map(re.escape, core)) + tail)


def heard(nick, text):
    """会话指出来的编号、叫法，真在这段话里。单个数字不能是数量、时间、日期里的。"""
    alone = re.fullmatch(r"\s*(\d{1,2})\s*", norm(nick))
    return int(alone[1]) in map(int, re.findall(NUMBER, norm(text))) if alone else bool(spelled(nick).search(norm(text)))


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
    for i in range(len(bits)):
        got = ""
        for j in range(i, len(bits)):
            got += bits[j]
            if not want.startswith(got):
                break
            if got == want:
                return "，".join(sentences(text)[i:j + 1])
    return ""


@lru_cache(maxsize=None)
def pattern(names):
    """这几个名字，长的先认；英文名不能是更长的一截里的，中文名边上挨着字母不要紧。"""
    left, right = r"(?<![a-z0-9_.-])", r"(?![a-z0-9_-]|\.(?!plist(?!\.?[a-z0-9_-]))[a-z0-9])"
    return re.compile("|".join(left * n[0].isascii() + re.escape(n).replace(r"\-", "[- _]?") + right * n[-1].isascii() for n in sorted(names, key=len, reverse=True)))


def spot(names):
    """在文字里认这些任务名：平常词要写在反引号、括号、路径里才算。"""
    return pattern(frozenset(one for n in names for one in ((f"\1{n}", f"`{n}`", f"({n})", f"~/{n}") if common(n) else (n,))))


def says(text, names):
    """写着名字才算，card bot、cardbot 也是 card-bot。连着更长的不算：card-bot-2 不是 card-bot，cn.x.plist.bak 不是正在用的 cn.x.plist。"""
    return bool(names) and bool(pattern(frozenset(names)).search(text))


def vague(word):
    """谁都指不出的词：「重启」「都处理」「没问题」「你看着办」「剩下的」。笼统话列不全，所以不是编号的叫法还要对得上他看过的东西，见 covers。"""
    return len(re.sub(r"[\W_]", "", word)) < 2 or not EMPTY.sub("", norm(word))


def numbers(nick):
    """会话指的是编号，就是哪几个；不是编号返回空。「3 个都弄」「三个都处理」「先处理一个」是数量。
    汉字数字写成「第三条」「三号」「一、三」才是编号，norm 已经换成了数字；到这里还是汉字的（后面跟着「个」「只」的），不是。"""
    rest = re.sub(PLAIN, " ", norm(nick))
    return [] if re.search(rf"\d\s*{COUNTED}", norm(nick)) or re.search(rf"[{NUMERALS}十百两]", rest) else [*dict.fromkeys(meant(rest))]


def covers(nick, words, names, others, lines):
    """会话写的「叫它」算不算点到了这一个。这个词要原样在 words（他这句话，或者问他的那句）里，不是文件名，不是别的登记任务的名字。
    是编号的：它对的是清单上哪一条，由会话读，这里不核对。
    不是编号的：是这个对象自己的短名（push、gateway 这种平常词，光写在话里不算点名）；或者是照着给他看过的东西叫的，也就是他看过的某一行里，这个词和这个对象的名字写在一起。
    「都处理」「没问题」这类话怎么说的都有，列不全，靠这一条挡。"""
    if not heard(nick, words) or A_FILE.search(norm(nick)) or any(says(norm(nick), some) for some in others):
        return False
    return bool(numbers(nick)) or not vague(nick) and (says(norm(nick), names) or any(spelled(nick).search(line) and spot(frozenset(names)).search(line) for line in lines))


def share(groups, names, keys):
    """任务、它的配置、它的脚本算同一个对象。记下这个对象，返回每个对象各配得上什么。"""
    for group in groups:
        if group[0] & names:
            group[0].update(names)
            group[1].update(keys)
            break
    else:
        groups.append([set(names), set(keys)])
    return [list(keys) for _, keys in groups]


def seats(wants):
    """一个编号、一个叫法只给一个对象，够不够分。wants：每个对象配得上的几个。"""
    taken = {}

    def sit(i, tried):
        for seat in wants[i]:
            if seat not in tried:
                tried.add(seat)
                if seat not in taken or sit(taken[seat], tried):
                    taken[seat] = i
                    return True
        return False
    return all(sit(i, set()) for i in range(len(wants)))


def cleared(words, message, names, others, last):
    """他让挪残留文件：说了残留、旧文件、挪文件，那一小句没写别的任务的，挪列过清单的；光说「都处理」「你看着办」的，只挪他正在答的那份里列着的（last）。整条消息里点了别的文件，就只挪他点的。
    带编号的（「处理 2」「3 挪走」）不是「都处理」：第几条是不是残留，要会话用「叫它」指出来。"""
    known = names.union(*others)
    if any(m[0] not in known for m in A_FILE.finditer(norm(message))):
        return False
    for one in sentences(words):
        said = norm(one)
        if not any(says(said, some) for some in others) and (LEFTOVER.search(said) or last and plain(BLANKET.sub("", said)) and not OTHERWISE.search(said) and not re.search(NUMBER, said)):
            return True
    return False


def refusal(note, found, transcript, home):
    """不放行的理由；放行返回空串。"""
    marked = lambda mark: next(iter(re.findall(mark + r"[:：]\s*「((?:[^「」]|「[^「」]*」)+)」", note)), "")
    quote, asked, latest = marked("他说"), marked("问过"), marked("后来")
    nicks = re.findall(r"叫它[:：]\s*「([^「」]+)」", note)
    if not quote:
        return (f"这一步会动他的电脑：{'、'.join(dict.fromkeys(f'{a} {t}'.strip() for a, t, _ in found))}。先停下问他：要处理的每一条都写清编号、任务名、动什么、会不会对外发东西、怎么回退；要挪的残留文件把文件名一个个列出来，他没看过文件名的不能挪；配置里带 RunAtLoad 的，一加载就会马上跑一次；要登录或换凭据的，得他自己来。他点名哪条再做哪条。"
                "他已经点名的，用 Bash 执行，在命令末尾加注释 `# 他说：「照抄他点名的那句」`；那句里没写任务名、文件名的，再加 `叫它：「3」`，写他用的那个编号或叫法；他只回了「可以」的，再加 `问过：「照抄你问他的那句」`。「都处理」「你看着办」不算点名，只够挪列过文件名的残留文件。"
                "这里只核对原话，和点名的词在不在他话里；他是同意、叫停还是带条件，编号指的是清单上哪一条，都由你读，拿不准就问。")
    said, listed = talk(transcript), [{norm(n) for n in names if n.strip()} for names, _ in tasks(home)]
    hits = [i for i, (his, text, *_) in enumerate(said) if his and whole(quote, text)]
    if not hits:
        cut = next((text for his, text, *_ in reversed(said) if his and "".join(clauses(quote)) in "".join(clauses(text))), "")
        return f"抄整句，别掐头去尾。他那条的原文：{shown(cut)}。" if cut else f"在他的消息里找不到「{quote}」。要一字不差照抄他说过的话；他没说过，就先问他。"
    slots = {}      # 「叫它」指出来的编号、叫法。同一个编号换个写法再写一遍，还是那一个
    for nick in nicks:
        for key in [("#", n) for n in numbers(nick)] or [("", "".join(clauses(nick)))]:
            slots.setdefault(key, nick)
    several = sorted(set(map(int, re.findall(r"第\s*(\d{1,3})\s*[条项]", digits(asked)))))      # 问话里写着第几条
    leaning, posing, seen = [], [], {}      # 这条命令里靠「叫它」点名的、靠问话里的编号或叫法问过的；他看过的每一行
    for action, thing, names in found:
        at = max([i for i in hits if says(norm(said[i][2]), names) or any(heard(nick, said[i][2]) for nick in nicks)] or hits)   # 几道选择题答得一样的，看问的是它的那一题
        words = whole(quote, said[at][1])
        answers = [text for text in (said[at][2], *(text for his, text, *_ in reversed(said[:at]) if not his)) if SIGN_OFF.sub("", text).strip()]
        newer = [text for his, text, _, n in said[at + 1:] if his and n > said[at][3]]
        others = [ns for ns in listed if not ns <= names]
        names = names.difference(*others)   # 几个任务都能这么叫的，不算点名
        if not names or re.search("[$\2]", "".join(names)):
            return f"命令里看不出动的是哪一个（{action} {thing}）。把名字直接写进命令，别用变量。"
        last = answers[0] if answers else ""
        lines = seen[at] if at in seen else seen.setdefault(at, [norm(line) for text in answers for line in text.split("\n")])
        named = says(norm(words), {n for n in names if not common(n)})
        mine = {key for key, nick in slots.items() if covers(nick, words, names, others, lines)}
        unlisted = action == "挪残留" and not named and not mine and not any(says(norm(a), {norm(thing)}) for a in answers)
        tidy = action == "挪残留" and not named and cleared(words, said[at][1], names, others, says(norm(last), {norm(thing)}))
        fine = named or tidy or bool(mine)
        short = bool(mine) and not named and not tidy and not seats(share(leaning, names, mine))      # 一个编号、一个叫法只指一个
        ask = norm(asked)
        about = says(ask, names)
        posed = ("".join(clauses(asked)) in "".join(clauses(last)) and bool(re.search("[?？吗]", asked))
                 and (about or bool(several) or any(covers(nick, asked, names, others, lines) for nick in nicks)))
        crowd = not fine and posed and not about and len(share(posing, names, ())) > 1      # 问话里的编号、叫法只问了一个
        mixed = sorted(max(sorted(some), key=len) for some in others if spot(frozenset(some)).search(ask)) if thing not in ("jobs.json", "crontab") else []   # 几个任务共用的表，本来就该写明改的是哪一个
        mixed = mixed if action != "结束进程" or len(mixed) > 1 else []      # 命令里只有进程号的，问话里写着的那一个任务就是它的主人
        mixed = mixed or [f"第 {n} 条" for n in several if len(several) > 1]      # 一句问话问了不止一条
        how = ("你写的「叫它」在这里不算数：" if nicks else "他用的是编号或别的叫法，注释里再加 `叫它：「3」`、`叫它：「他用的那个词」`：") + "这个词要原样在他这句话里；不是编号的，还得是给他看过的某一行里和这个任务的名字写在一起的词，不能是「没问题」这类笼统话、文件名、别的任务的名字。"
        reason = next(why for hit, why in (   # 从上往下，第一条对上的算数
            (newer and not whole(latest, newer[-1]), f"他后来又说了{'、'.join(map(shown, newer))}。逐句看有没有叫停、换一条、带条件：有就照他后来说的；都不影响这一步的，注释里再加 `后来：「照抄他最后那条里的一整句」`。"),
            (action == "删" and "删" not in quote, "不删，只挪：挪到 ~/Library/LaunchAgents.retired/<今天日期>/，并在同目录的 说明.txt 记一行怎么挪回。"),
            (unlisted, f"他看过的清单里没写出 {thing}。先把要挪的文件名一个个列给他看，再请他点头。"),
            (action == "挪残留" and not fine and not asked, f"他这句里看不出是让你挪 {thing}：没提残留、旧文件，或者点的是别的文件、别的任务。他用的是编号，注释里再加 `叫它：「7」`；不是在说它，就先问他。"),
            (not fine and not asked, f"「{quote[:40]}」没点名是 {thing or action}（「都处理」「你看着办」不算点名）。{how}编号指的是不是这一个，你对着给他看过的清单核准了再写，闸不替你核。他是在答你单独问的这一条，就加 `问过：「照抄你问他的那句」`。拿不准就先问，一次只问一条：任务名、做什么、会不会对外发东西、怎么回退，让他回「处理 <编号或名字>」。"),
            (short, f"「叫它」指出来的编号、叫法不够分：没点名是 {thing or action}。一个编号、一个叫法，一条命令里只算一个对象；它下面真有几个的（比如一条里列着几个残留文件），拆开，一条命令动一个。他没点到的先问他。"),
            (not fine and not posed, f"「问过」要照抄他答的那条消息里你问他的那句问话（带问号或「吗」），里面要写着 {thing or action}，或者「第 N 条」；写的是别的叫法，再加 `叫它：「那个叫法」`。没这么问过就先问。"),
            (not fine and mixed, f"你问他的那句里还写着 {'、'.join(mixed[:3])}，他只回了「{quote[:40]}」，看不出是哪一个。一次只问一条：单独问这一条，或者请他回「处理 <编号或名字>」。"),
            (crowd, f"你问他的那句只问了一个，这条命令靠它放行的不止一个：没问过的是 {thing or action}。一次只问一条，问到哪条做哪条，一条命令只做问过的那一个。"),
            (action == "没备份就改", f"先备份再改：同一条命令里先把 {thing} 拷一份到 ~/Library/LaunchAgents.retired/<今天日期>/，在同目录的 说明.txt 记一行怎么放回去，用 && 接着改。改完先 `plutil -lint`，通过了再重新加载；`bootout` 之后等它卸完再 `bootstrap`。"),
            (True, "")) if hit)
        if reason:
            return reason
    return ""


def leave_note(session, home):
    """Claude Code 把 skill 自带的挂钩记在进程里，会话退出重开就没了，他隔天回「处理 3」时闸已经不在。
    所以头一回跑就按会话号留张条子，写明闸在哪；agent-kit 的 skill-gate.sh 看见条子，接着叫它把关。"""
    note = home / "Library/Application Support/my-skills/gates" / session
    with suppress(OSError):
        if re.fullmatch(r"[\w-]+", session) and not note.exists():
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_text(os.path.abspath(__file__), encoding="utf-8")


def main():
    data, home, found = json.loads(getattr(sys.stdin, "buffer", sys.stdin).read()), Path.home(), None   # 按字节读：语言环境设成 ASCII 时也不能崩，崩了就等于放行
    leave_note(str(data.get("session_id") or ""), home)
    given = data.get("tool_input") or {}
    path, command = str(given.get("file_path", "")), str(given.get("command", ""))
    signal.signal(signal.SIGALRM, signal.default_int_handler)
    signal.setitimer(signal.ITIMER_REAL, PATIENCE)
    try:
        found = called(path, home) if path else actions(command, data.get("cwd") or str(home), home)
        reason = found and ("改配置和脚本走命令行，方便留下他点名的原话：先备份，再用 plutil 或 sed 改，命令末尾加 `# 他说：「照抄他点名的那句」`。" if path
                            else refusal(command + "\n" + str(given.get("description", "")), found, data.get("transcript_path"), home))
        signal.setitimer(signal.ITIMER_REAL, 0)
    except (Exception, KeyboardInterrupt) as error:   # 认出要动手的，核对不了就拦；连命令都没看懂的，照字面认，免得把只读检查也卡死
        signal.setitimer(signal.ITIMER_REAL, 0)
        why = "会话太长，没来得及看完，一次少动几个再试" if isinstance(error, KeyboardInterrupt) else type(error).__name__
        reason = (found or re.search(RAW, "> " + path if path else command)) and f"核对不了他点没点头（{why}）。把要执行的命令写给他，请他自己来，或等他再确认一次。"
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": "体检的闸：" + reason}}))


if __name__ == "__main__":
    main()
