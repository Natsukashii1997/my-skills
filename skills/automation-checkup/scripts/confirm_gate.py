#!/usr/bin/env python3
"""体检会话里的闸：启停、结束进程、改配置、手动触发，常浩点名了这一个才放行。

SKILL.md 的 frontmatter 把它挂成 PreToolUse 钩子，只在用了本 skill 的会话里生效。它只会拦，不替任何操作批准。
他那句话是同意、叫停还是带条件，一条里写着几个任务时他说的是哪个，都由会话读，这里不猜。这里只核对程序查得准的五件事：
命令末尾 `# 他说：「…」` 抄的真是他的话，整句没掐头去尾；命令动的每一个，他都点到了；他后来又说过话的，会话看过；改配置之前留了底；不删，只挪。
点到了，是他话里就写着任务名、文件名、进程号；或者会话写 `叫它：「3」`，指出他用的编号、叫法：这个词在他话里，清单上这个编号的那一条、叫这个名字的，写的就是命令动的这一个。
编号看最近列它的那份清单；又排了先后又写着原来编号的（「1. 修 2」），按原来的算。
只回了「可以」的，再写 `问过：「…」`：他答的那次答复里，问的那句写着这一个，没并着问别的任务（认得出的是任务名、清单上的编号和显示名）。
同一个编号写在两条不同的任务上、同一个叫法叫着两个任务的，不放，先问他。多拦只是多问一句。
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
from functools import cached_property, lru_cache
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
# 能当清单编号的数字。「2 个」「3 条都处理」「1.5」「PR#1」不是；「第 3 条」「1、3 条」「#3」是，norm 里先换成光秃秃的数字
COUNTED = ("(?:个(?!人|性)|项(?!目)|处(?!理|置|方)|批(?!准|量|改)|版(?!本|权)|步(?!骤|数)|分(?!析|开|享|类|发|组|店|销|账|流)|月(?!报|度|结|会)|日(?!报|程|历|志|常|记|结|更)|年(?!报|度|会)|人(?!工|员|事|才|脸)|时间|小时|台(?!账)|"
           "周(?!报|会|刊|年)|天(?!气)|点(?!名|评|赞|播)|条(?!件|目|码)|件|份(?!额)|封(?!面)|张|套(?!餐|利)|页(?!面)|轮(?!询|播)|次(?!日|要)|遍(?!历)|秒(?!杀)|层|组(?!织|件|合)|场(?!地|馆|景|次)|号(?=[店盘机线楼库仓站])|家(?![里目])|单(?![独号子据价位])|位(?!置)|名(?![字称])|种(?!子)|笔(?!记))")
NUMBER = rf"(?<![a-z0-9_.:/#-])(\d{{1,3}})(?![a-z0-9_%]|[.:/-]\d|\s*{COUNTED})"
# 会话自己写的话里，这些数字不是在提清单的哪一条
ASIDE = re.compile(r"\d+\s*月\s*\d+\s*[日号]?|(?:python|node|macos|ios)\s*\d+|(?:码|code|exit|status|版本)\s*(?:是|为|[:=])?\s*\d+|\d+\s*行")
# 收尾的状态行。收尾检查会逼着会话补发一条只有这几行的，他答的不是那条
SIGN_OFF = re.compile(r"(?m)^\W*(?:当前状态|下一步|主线)\W.*$")
# 动作词、语气词：光是这些字的，不能当成谁的叫法
PLAIN = ("重新加载|重新启动|重启|补跑|重跑|停掉|停用|启动|启用|加载|处理|解决|搞定|修复|修好|恢复|挪走|移走|归档|批准|删掉|清理|清掉|整理|下线|关掉|打开|更新|残留|文件|那个|这个|那条|这条|全部|帮我|麻烦|一下|一起|"
         "直接|现在|马上|赶紧|任务|可以|同意|没问题|谢谢|按你说的|照你说的|按推荐|按建议|照做|以及|还有|好的|一次|起来|再起|ok|[跑停修挪删清关开装弄搞做改请你先就只把也都全再下吧呗啊呀哈哦嗯啦了嘛的掉好行和跟与及那这第条号项个两几哪]")
# 说办完了的话：「第 1 条好了」「词卡已重启」。说现状的不算：「没在跑」「已经停了三天」「已启动 214 次还是起不来」
DONE = re.compile(r"(?!.*(?:[没未不等先再要会能才若]|如果))(?:.*(?:[好完]了|完成|搞定了?|成功|恢复正常|恢复了|在跑了)\s*$|.*已(?:经)?(?:把.*)?(?:重启|重新|处理|完成|办|做|修|装|挪|停[用掉]|加载|恢复|补跑|启动)(?!了?\s*(?:过|还|但|又|很|多|好[几多]|[\d一二两三四五六七八九十几])))")
# 说状态、轻重、种类的词，写在一条开头也不是名字
STATE = re.compile(r"昨[晚天]|今[天早]|上次|一直|反复|运行|登录|失败|报错|出错|出问题|对外发?|过期|功能|异常|正常|崩溃|错过|触发|执行|动静|缺|依赖|推荐|建议|紧急|优先级?|定时|常驻|服务|hermes|launchd|cron(?:tab)?|\bp\d\b|[没未不还能在卡挂断坏漏住高中低]")
ASKING = re.compile(r"[?]\s*(?:这|说的|指的)是[^,。;!?\n]+|[?]|吗|行不行|好不好|同意")      # 「要不要重启？这是第 1 条的」也算在问它
# 说的是残留文件；光说「都挪走」「你看着办」的，去掉这些字以后不能再剩别的
LEFTOVER = re.compile(r"残留|旧(?:的|文件|配置|备份)|(?:没用|不用|多余|废弃)的?(?:文件|配置|备份)|没在用|备份文件(?!夹)|(?<![a-z0-9])bak(?![a-z0-9])|\.disabled|(?:挪|移|清|收|整理|归档)[^,。;:!?]{0,8}文件(?!夹)")
BLANKET = re.compile(r"你?看着[办来弄]|你来?[定决]定?|随你|听你的|没意见|剩下|其[他余]|备份文件夹|[一二两几这那]个?|收起来?|[移到走来嗯对的]")
OTHERWISE = re.compile("重启|重新|重跑|补跑|加载|停|启|修|装|打开|关|跑|更新|恢复")      # 说的是别的动作，不是「都处理」
A_FILE = re.compile(r"(?=[\d.]*[^\W\d])[\w-]+(?:\.[\w-]+)+")
# 看着像任务名的：cn.x.y、括号反引号里的 price-watch
LIKE_A_NAME = re.compile(r"(?:(?<=[(`])(?=[\d.-]*[a-z])[a-z0-9_]+(?:[-.][a-z0-9_]+)+(?=[)`])|(?<![\w./~-])(?!v?\d+\.)[a-z0-9_-]+(?:\.[a-z0-9_-]+){2,}(?![\w/-]|\.(?!plist(?!\.?[\w-]))\w))(?<!json)(?<!plist)(?<!\.log)(?<!\.[cm]js)(?<!\.js)(?<!\.py)(?<!\.sh)(?<!\.md)(?<!\.txt)(?<!\.bak)(?<!disabled)")
A_LABEL = re.compile(r"(?:cn|com|ai|org|io|net|me|dev|app|local|homebrew)\.")
# 两个名字中间只隔着括号、反引号的，是同一个；隔着「、」「和」的，是并着写的两个，后面跟着「抢端口」的不是
WRAP = re.compile(r"[\s`*()\[\]|:/~]*")
JOINED = re.compile(r"[\s`*)\]]*(?:[、和与及/+&]|以及|还有)[\s`*(]*")
RIVAL = re.compile(r"(?![\s`*」]*[跟和与](?!它))[^,。;:!?()\n]{0,6}(?:抢|占|冲突|撞|争)")      # 「盯价没跑，card-bot 占了端口」：card-bot 是顺带提到的；「card-bot 跟提醒抢端口」说的是 card-bot
# 行首的编号：「3 …」「**3. …**」「| 3 | …」。「3 个任务没跑」是数量，「2024」「9:30」不是
MARK = re.compile(r"[^\w\n]{0,8}(\d{1,2})(?=[^\w.%:]|[.:)](?!\d)|$)" + rf"(?![-/,]\d|\s*{COUNTED})")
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


@lru_cache(maxsize=None)
def squash(text):
    return re.sub(r"[\W_]+", "", norm(text))


def pending(text):
    """去掉已经办完的那几小句。"""
    return "，".join(one for one in sentences(text) if not DONE.match(one))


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
    """在话里找这个叫法：空白不计；数字、英文不能是更长的一截里的。"""
    core = re.findall(r"\d+|\S", norm(word)) or [r"\0"]
    return re.compile((r"(?<![a-z0-9_.:/#-])" if re.match(r"[a-z0-9]", core[0]) else "") + r"\s*".join(map(re.escape, core)) + (r"(?![a-z0-9_%]|[.:/-]\d)" if re.match(r"[a-z0-9]", core[-1]) else ""))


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


@lru_cache(maxsize=None)
def bland(text):
    """只有动作词、语气词，和说状态、轻重、种类的词。"""
    return plain(STATE.sub("", text))


def opening(line):
    """一条的开头那截，到头一个有实在内容的小句为止：「处理 2，订单推送：…」「昨晚没跑：订单推送」都取到「订单推送」。"""
    end = 0
    for m in re.finditer(r"(?:[^,。;:!?|]|(?<=\d):(?=\d))*[,。;:!?|]*", line):
        end = m.end()
        if not bland(m[0]):
            break
    return line[:end]


def template(text):
    """教他「回「修 2」」的，这句也是那一条的叫法；一句里教了好几个编号的不算。"""
    return "".join(re.findall(r"回\W*(「[^」\d]*\d{1,3}[^」\d]*)」", text))


@lru_cache(maxsize=None)
def items(answer):
    """答复里的一条条：(行首的编号, 是不是清单里的一行, 开头那截, 整条)。比它缩进得多的行、编了号的标题下面紧跟着的一段，算上一条的；别的每行自成一条，一行里写了几条的拆开。"""
    out, heading, depth = [], False, 0
    for raw in re.sub(r"(?<=[;:])(?<!\d:)[^\S\n]*(?=\d{1,3}[^\w.%:])", "\n", ASIDE.sub(" ", digits(answer))).splitlines():
        line, deep = norm(raw), len(raw.expandtabs(4)) - len(raw.expandtabs(4).lstrip())
        named = re.match(r"\W*第[^条项]*[条项]([\s*]*[(:|]|\s+)?", raw)
        mark = None if named and not named[1] else MARK.match(line)      # 「第 1 条要重启」是在提那一条，不是列它
        if not line.strip():
            heading = heading and "\n" not in out[-1][3]      # 标题下面先空一行再写的，也是它的
        elif out and not (mark and out[-1][0] is None) and (deep > depth + 1 or heading and not mark and not re.match(r"#" if labels(tuple(out[-1])) else r"\s*[-*#|]", raw)):
            out[-1][2] += template(line) if out[-1][0] is not None else ""
            out[-1][3] += "\n" + line
        else:
            rest = "第" * bool(named) + re.sub(r"^([\W\d]*)(?<![(`])(?=[a-z])", "\\1\1", line[mark.end():] if mark else line)      # 「2 server 没跑」：开头头一个词打个记号，是平常词也算任务名
            head = opening(rest)
            out.append([int(mark[1]) if mark else None, bool(mark or re.match(r"\W*[-*|#]", line)), head + (template(rest[len(head):]) if mark else ""), rest])
            heading, depth = bool(re.match(r"\s*(?:#|\*\*)", raw)), deep
    return [tuple(item) for item in out]


class Seen:
    """他看过的答复（从新到旧）里，每一条写的是哪个任务，每个显示名叫的是哪个任务。0 是命令动的这一个，别的是别的任务。"""

    def __init__(self, answers, names, others, action):
        self.loose, self.goal, self.pages = action in ("结束进程", "挪残留"), pattern(names), [items(answer) for answer in answers]      # 进程号、残留文件，写在哪一条里就是哪一条的
        self.literal, self.numbered = lru_cache(maxsize=None)(self.literal), lru_cache(maxsize=None)(self.numbered)
        self.tasks, self.titles = {}, [max(sorted(some), key=len, default="") for some in (names, *others)]
        for i, some in enumerate((names, *others)):
            for name in some:
                self.tasks.setdefault(squash(name), i)
        self.known = spot(names.union(*others))
        for one in sorted({m[0] for page in self.pages for item in page for m in LIKE_A_NAME.finditer(item[3])}, key=lambda one: (-len(one), one)):      # 没登记过、看着像任务名的：cn.x.backup-db 和 backup-db 是同一个
            for name in names_of(one):
                self.tasks.setdefault(squash(name), one)
        self.beside, self.under, self.after = {}, {}, {}      # 显示名：紧挨在任务名前面、括号里的；写在标题里、那一条说的是它的；跟在任务名后面的，也可能是在说情况
        for _, row, head, text in (item for page in self.pages for item in page):
            past = 0
            for start, end, who in self.literal(text):
                before = re.sub(r"[\s`*(|:~/]+$", "", text[:start])
                run, back = re.split(r"[,。;:!?|()\[\]【】\n]", before)[-1], re.match(r"[\s`*]*\(([^(),。;:!?|]*)", text[end:])
                inside = text[start] == "(" or "(" in text[len(before):start] and re.match(r"(?:\.plist)?[\s`*]*(?:[),;:/|、]|$)", text[end:])      # 「盯价没跑（card-bot 占了端口）」不是
                gap = text[len(before):start]
                first = row and not re.search(r"[(\n]", gap) and (bland(text[:len(before) - len(run)]) or "|" in gap and not bland(run)) and past <= len(before) - len(run) and not RIVAL.match(text[end:])      # 「盯价（…）连累了 card-bot」：「连累了」不是名字，名字写在一条的开头
                if (inside or first) and text[start:end].isascii() and not re.search("[、/+&跟和与及等把被是让给从在用向]$", run):
                    self.learn(self.beside, run, who, inside)
                if back:
                    self.learn(self.beside, back[1], who)
                after = re.match(r"[\s`*]+([^(),。;:!?|`*\n]+)(?=[(),。;:!?|*\n]|$)", text[end:])      # 「`card-bot` 词卡机器人，卡住了」
                if row and after and plain(before):
                    self.learn(self.after, after[1], who, False)
                past = end
        heads = {}      # 几条开头是同一个词，写的却是不同的任务：是店铺、种类，不是名字
        for page in self.pages:
            same = {}
            for item in page:
                same.setdefault(squash(title(item)), []).append(item) if labels(item) else None
            for head, rows in same.items():
                unknown = [item for item in rows if not self.told(item)]
                heads.setdefault(head, set()).update(*(self.told(item)[:1] for item in rows), ["?"] * any(not labels(item) & labels(one) for item in unknown for one in rows))
        for i, page in reversed([*enumerate(self.pages)]):      # 「2 订单推送」没写任务名的，看更早那份里 2 是谁
            for item in page:
                own, named = self.own(item), not self.firm(item[3], self.literal(item[3])) and self.told(item)      # 已经认得出显示名的，不用再从开头学
                found = own or self.inside(item) or {who for n in (() if fresh(item) or strange(item, self.pages[i + 1:]) else labels(item)) for some in self.numbered(n, i + 1) for who in some}
                for who in found if len(found) == 1 and len(heads.get(squash(title(item)), ())) < 2 and (own or labels(item) and not named and not self.written(item[2])) else ():
                    self.learn(self.under, title(item), who)
        # 没登记过、清单上却当任务列着的 `backup-db`，往后不加反引号也认得出
        self.listed = {who for page in self.pages for item in page if item[1] for who in (self.about(item) if labels(item) else self.written(item[2])) if isinstance(who, str)}
        self.known = spot(names.union(*others, *map(names_of, self.listed)))
        self.literal.cache_clear()      # 名字认全了，从头再认一遍
        self.numbered.cache_clear()
        # 命令动的这一个；是进程号的，加上哪个任务那一条里写着它，「盯价：要结束进程 5120」也算
        self.mine = {0, *(who for page in self.pages for _, row, head, text in page if action == "结束进程" and (row or head.endswith(":")) and self.goal.search(text) for who in self.written(head))}

    @staticmethod
    def learn(book, run, who, sure=True):
        """记下一个显示名。「修 订单推送」「停掉学习备份」去掉前面的动作词；「下单」「开票提醒」本来就带着动作字，原样也记一份。sure：写在括号边上、标题里的，准是名字。"""
        bare = squash(re.sub(rf"^(?:{PLAIN}|\d+|[\W_])+", "", run))
        for one in {bare, *re.findall(r"(?<=[a-z0-9])[^\W\da-z_]{3,}$|^[^\W\da-z_]{3,}(?=[a-z0-9])", bare), *([squash(run).removeprefix("第")] if sure or not vague(bare) else [])}:      # 「TallyBook 记账本」，只说「记账本」也是它
            if not vague(one):
                book.setdefault(one, set()).add(who)

    def literal(self, text):
        """写着任务名的地方：(从哪, 到哪, 哪个任务)。没登记过、看着像任务名的，也是别的任务。"""
        known = [(m.start(), m.end(), self.tasks.get(squash(m[0]), m[0])) for m in self.known.finditer(text)]
        return tuple(sorted(known + [(m.start(), m.end(), m[0]) for m in LIKE_A_NAME.finditer(text) if not any(a < m.end() and m.start() < b for a, b, _ in known)], key=lambda hit: hit[:2]))

    def who(self, word):
        """这个叫法叫的是哪几个任务：整个对上的优先，再看它是谁名字里的一截。"""
        word, books = squash(word), (self.beside, self.under, self.after)
        if word in self.tasks:
            return {self.tasks[word]}
        parts = (set().union(*(who for one, who in book.items() if word in one)) for book in books)
        return next(filter(None, (*(book.get(word) for book in books), *parts)), set()) if not vague(word) else set()

    def written(self, text, every=False, strict=True):
        """这段话写着哪几个任务，任务名、显示名都认。清单上一条的开头，头一个算，并着写的也算，顺带提到的不算。every：都算。strict：显示名前面贴着别的字的不算。"""
        out, end, hits = set(), 0, self.hits(text, every, strict)
        while hits and not every and not self.firm(text, hits[:1]):
            hits.pop(0)
        for start, stop, who in hits:
            if out and not every and not WRAP.fullmatch(text[end:start]) and not (JOINED.fullmatch(text[end:start]) and not RIVAL.match(text[stop:])):
                break
            out.add(who)
            end = stop
        return out

    def names(self, text, after=True):
        """这段话里可能写着的显示名：只指一个任务的在前，长的在前，先后不能随集合的顺序变，不然同一段话这回放、下回拦。先粗筛一遍，几百条的清单才不会拖到钩子超时。"""
        flat = re.sub(r"[\W_]+", "", text)
        return sorted((pair for pair in {**(self.after if after else {}), **self.under, **self.beside}.items() if pair[0] in flat), key=lambda pair: (len(pair[1]) > 1, -len(pair[0]), pair[0]))

    def hits(self, text, every=False, strict=True):
        """这段话里写着任务名、显示名的地方，从前往后，互相不重叠。"""
        hits = [*self.literal(text)]
        for one, some in self.names(text, not every):
            for m in spelled(one).finditer(text) if len(some) == 1 or not some & {who for *_, who in hits} else ():      # 两个任务都叫这个名字的，看旁边写的任务名
                before = re.search(r"[^\W\d_]*$", text[:m.start()])[0]      # 「照片备份」里带着「备份」，不是在说备份那个
                if not strict or plain(re.split("[和与及跟把给让]", before)[-1]):
                    hits.append((m.start(), m.end(), *some) if len(some) == 1 else (m.start(), m.end(), "?"))
        out = []
        for hit in sorted(hits, key=lambda hit: (hit[0], -hit[1], str(hit[2]))):
            if not out or hit[0] >= out[-1][1]:
                out.append(hit)
        return out

    @staticmethod
    def firm(text, hits):
        """去掉顺带提到的：「跟 card-bot 抢端口」「连累了 card-bot」「card-bot 也受影响」。"""
        return [who for start, end, who in hits if not re.search(r"(?:[跟和与等被让]|连累了?|影响了?)[\s`*(]*$", text[:start]) and not RIVAL.match(text[end:]) and not re.match(r"[\s`*)]*(?:也|跟着)", text[end:])]

    def guess(self, text):
        """只写了简称的：「处理 2，推送：…」。写着任务名却没算上的，是顺带提到的，不看。"""
        for start, end, _ in reversed(self.literal(text)):
            text = text[:start] + "|" + text[end:]
        runs = (self.who(re.sub(rf"^(?:{PLAIN}|\d+|[\W_])+", "", run)) for run in re.split(r"[,。;:!?|()`*]+", text))
        return next(({*some} if len(some) == 1 else {"?"} for some in runs if some), set())

    def own(self, item):
        """写明「任务：`card-bot`」「任务是 `card-bot`」的，就是它。"""
        return {self.tasks.get(squash(name), name) for name in re.findall(r"(?:\n\W*|[,。;(]\s*)(?:任务名?|名称|标签|label)[\s*:是]*`?([\d.-]*[a-z][a-z0-9_.-]*?)(?:\.plist)?`?[\s*]*(?=[\n,。;)]|$)", item[3]) if not bland(name)}

    def inside(self, item):
        """整条只写了一个任务的，说的就是它。"""
        found = {*self.told(item)}
        return found if len(found) == 1 else set()

    def told(self, item):
        """整条里写着的任务名，顺带提到的不算；一个都没写的，看头一行里单占一小句的显示名：「店铺：盯价，没跑」。"""
        runs = re.split(r"[,。;:!?|()\[\]【】]", item[3].strip().split("\n")[0])
        return self.firm(item[3], self.literal(item[3])) or [who for run in runs for who in self.written(run) if any(squash(run) in book for book in (self.beside, self.under, self.after))]

    def about(self, item):
        """清单上这一条写着哪几个任务。"""
        if self.loose and self.goal.search(item[3]):
            return {0}
        found = self.own(item) or self.written(item[2]) or self.guess(item[2])
        return found if found and "?" not in found else self.inside(item) or found      # 几个任务都叫这个名字的，看这一条里写的任务名

    def numbered(self, n, start=0, nick="0"):
        """从第 start 份往前，最近一份写着这个编号的清单里，它的那几条各写着哪些任务。他说的「修 2」原样写在哪一条的开头，就是哪一条；认不出是谁的，要是新排的号、换了内容，当成别的任务。会话自己列的几点观察，一条任务都没写，不算清单。"""
        for i, page in enumerate(self.pages[start:], start):
            rows = [item for item in page if n in labels(item)]
            rows = [item for item in rows if re.search(r"\D", nick) and spelled(nick).search(item[2])] or rows
            unknown = [item for item in rows if not self.about(item)]
            found = [self.about(item) for item in rows if item not in unknown]
            if any(fresh(item) and not plain(item[2]) for item in unknown) and any(labels(item) and self.about(item) for item in page) or not found and any(strange(item, self.pages[i + 1:]) for item in unknown):
                found.append({"?"})
            # 「1. 修 2」：他说 1，是第 1 步还是 1 号？第 1 步说的是谁、更早那份的 1 号是谁，都得是它
            step = [self.about(item) or {who for m in labels(item) for some in self.numbered(m, i + 1) for who in some} for item in page if n == item[0]] if not rows else []
            if found or step:
                return found or [*filter(None, step), *self.numbered(n, i + 1, nick)]
        return []

    def number(self, n, nick="0"):
        found = self.numbered(n, 0, nick)
        return bool(found) and all(self.mine & some for some in found)

    def leads(self, nick, words):
        """会话写的「叫它」：这个编号、这个叫法真在他话里，写的就是命令动的这一个。"""
        said = norm(words)
        for one, some in self.names(said):      # 「照片备份」里带着「备份」，说的不是备份那个任务
            said = spelled(one).sub(" ", said) if squash(nick) in one and not self.mine & some else said
        numbers = [] if re.search(rf"\d\s*{COUNTED}", norm(nick)) else meant(re.sub(PLAIN, " ", norm(nick)))      # 「3 个都弄」是数量
        return heard(nick, said) and (any(self.number(n, norm(nick).strip()) for n in numbers) if numbers else bool(self.who(nick)) and self.who(nick) <= self.mine)

    def besides(self, text):
        """他回「可以」，答的是带问句的那几段，到最后一个问号为止；问句那段没写是哪一个的（「都可以吗？」），前面几段一起算。里面还写着哪些别的任务。"""
        rest, before = set(), set()
        parts = re.split(r"\n\s*\n", unicodedata.normalize("NFKC", text))
        for part in parts:
            end = max((m.end() for m in ASKING.finditer(part)), default=0)
            some = self.every(pending(part[:end] if end else part))
            before |= some
            if end or not any(map(ASKING.search, parts)):
                rest |= some or before
        return sorted("别的任务" if who == "?" else who if isinstance(who, str) else self.titles[who] for who in rest - self.mine)

    def every(self, text):
        """这段话里写着的任务，名字、显示名、「第 2 条」「2 也补跑」都算，「1. 停掉 2. 再起」「第一，停掉」是步骤，不算。「第 5 条里的盯价」：那一条里有它，不算别的。"""
        bare = norm(re.sub(r"(?<!\d)\d{1,3}[.)](?!\d)|第\s*\d{1,3}(?=\s*[,:])", " ", digits(text)))
        for one in sorted(self.beside, key=len, reverse=True):      # 「词卡 1 号机」：名字里自带的数字
            bare = spelled(one).sub(" ", bare)
        numbers = mentioned(bare)
        rows = [self.numbered(n) for n in numbers]
        text = re.sub(rf"((?:{OTHERWISE.pattern})\s*)(?=[a-z])|(?=(?<![\w.-])(?<![a-z0-9] )[a-z][\w.-]*\s*[也都要再先]*(?:{OTHERWISE.pattern}))", r"\1" + "\1", norm(text))      # 「重启 reminder」：平常词挨着动作的，是任务名
        return {who for who in self.written(text, every=True, strict=False) if not isinstance(who, str) or who == "?" or A_LABEL.match(who) or who in self.listed}.union(*({0} if len(rows) == 1 and any(self.mine & one for one in found) else some for found in rows for some in found))      # 只提了一个编号，说的可能就是它的，不算在问别的

    def cleared(self, words, message, last):
        """他让挪残留文件：说了残留、旧文件、挪文件，那一小句没点别的任务的，挪列过清单的；光说「都处理」「你看着办」的，只挪他正在答的那份里列着的。整条消息里点了哪个文件，就只挪那个。"""
        if any(squash(m[0]) not in self.tasks for m in A_FILE.finditer(norm(message))):
            return False
        for one in sentences(words):
            said = norm(one)
            if self.written(said, every=True) <= self.mine and all(map(self.number, mentioned(one))) and (LEFTOVER.search(said) or last and plain(BLANKET.sub("", said)) and not OTHERWISE.search(said)):
                return True
        return False


@lru_cache(maxsize=None)
def labels(item):
    """这一条的编号：「1. 修 2」是 2，「2 订单推送」是 2，「5、6、8」三个都是。"""
    mark, listed, head, _ = item
    if mark is not None and not ordinal(item):
        return {mark, *map(int, re.findall(r"\d+", re.match(rf"第?(?:\s*[、,和与及/&|]\s*\d{{1,3}}(?!\d|[.:]\d|\s*{COUNTED}))*", head)[0]))}      # 表格里挨着两格都是数字的，分不清哪个是编号，两个都算
    return {int(n) for n in re.findall(NUMBER, head) if listed} or {mark} - {None}


def ordinal(item):
    """「1. 盯价」「1、盯价」：挨着排的号。"""
    return bool(re.match(r"[.)]|、(?!\s*\d)", item[2]))


def fresh(item):
    """新排的号，又没写原来是第几条。"""
    return ordinal(item) and not re.search(NUMBER, item[2])


@lru_cache(maxsize=None)
def bits(text):
    """里面的词，中文两个字一截，比两处写的是不是一回事。"""
    runs = re.findall(r"[a-z]{2,}|[^\W\da-z_]{2,}", re.sub(PLAIN, " ", norm(text)))
    return {run if run.isascii() else run[i:i + 2] for run in runs for i in range(len(run) - 1)}


@lru_cache(maxsize=None)
def title(item):
    """一条的标题：头一个有字的词，「处理 2」和光说状态的跳过。「1 的功能正常」是在说 1，不是标题。"""
    return next((run for run in re.split(r"[,。;:!?|()]", item[2]) if run.strip()[:1] != "的" and re.search(r"[^\W\d]", run) and not (plain(run) and re.search(r"\d", run)) and (plain(run) or not bland(run))), "")


def strange(item, older):
    """没写任务名的一条，标题跟更早那份里同一个编号的一个词都对不上：换了内容。「2 要修吗？」没写标题，「盯价（2）」「1. 修 2，盯价」「第 2 条：…」指明了是原来那一条，不算。"""
    topic = bits(title(item))
    return item[0] is not None and not ordinal(item) and bool(topic) and not any(topic & bits(old[3].strip().split("\n")[0]) for page in older for old in page if labels(old) & labels(item))


def mentioned(text):
    """这段话里能当清单编号的数字。"""
    return {int(n) for n in re.findall(NUMBER, norm(ASIDE.sub(" ", digits(text))))}


def vague(word):
    """太短、太平常的词，指不出是哪一个：「重启」「没跑」「要修吗」。"""
    return len(re.sub(r"[\W_]", "", word)) < 2 or plain(re.sub("[要吗还是不没会能有在等已么呢]", "", word))


def refusal(note, found, transcript, home):
    """不放行的理由；放行返回空串。"""
    marked = lambda mark: next(iter(re.findall(mark + r"[:：]\s*「((?:[^「」]|「[^「」]*」)+)」", note)), "")
    quote, asked, latest = marked("他说"), marked("问过"), marked("后来")
    nicks = re.findall(r"叫它[:：]\s*「([^「」]+)」", note)
    if not quote:
        return (f"这一步会动他的电脑：{'、'.join(dict.fromkeys(f'{a} {t}'.strip() for a, t, _ in found))}。先停下问他：要处理的每一条都写清编号、任务名、动什么、会不会对外发东西、怎么回退；配置里带 RunAtLoad 的，一加载就会马上跑一次；要登录或换凭据的，得他自己来。他点名哪条再做哪条。"
                "他已经点名的，用 Bash 执行，在命令末尾加注释 `# 他说：「照抄他点名的那句」`；那句里没写任务名、文件名的，再加 `叫它：「3」`，写他用的那个编号或叫法；他只回了「可以」的，再加 `问过：「照抄你问他的那句」`。「都处理」「你看着办」不算点名，只够挪列过清单的残留文件。"
                "这里只核对原话和点名；他是同意、叫停还是带条件，由你读，拿不准就问。")
    said, listed = talk(transcript), [{*map(norm, names)} for names, _ in tasks(home)]
    hits = [i for i, (his, text, *_) in enumerate(said) if his and whole(quote, text)]
    if not hits:
        cut = next((text for his, text, *_ in reversed(said) if his and "".join(clauses(quote)) in "".join(clauses(text))), "")
        return f"抄整句，别掐头去尾。他那条的原文：{shown(cut)}。" if cut else f"在他的消息里找不到「{quote}」。要一字不差照抄他说过的话；他没说过，就先问他。"
    for action, thing, names in found:
        at = max([i for i in hits if says(norm(said[i][2]), names) or any(heard(nick, said[i][2]) for nick in nicks)] or hits)   # 几道选择题答得一样的，看问的是它的那一题
        words = whole(quote, said[at][1])
        answers = [text for text in (said[at][2], *(text for his, text, *_ in reversed(said[:at]) if not his)) if SIGN_OFF.sub("", text).strip()]
        newer = [text for his, text, _, n in said[at + 1:] if his and n > said[at][3]]
        others = [ns for ns in listed if not ns <= names]
        names = names.difference(*others)   # 几个任务都能这么叫的，不算点名
        if not names or re.search("[$\2]", "".join(names)):
            return f"命令里看不出动的是哪一个（{action} {thing}）。把名字直接写进命令，别用变量。"
        seen, last = Seen(answers, names, others, action), answers[0] if answers else ""
        fine = says(norm(words), {n for n in names if not common(n)}) or any(seen.leads(nick, words) for nick in nicks)
        unlisted = action == "挪残留" and not fine and not any(says(norm(a), {norm(thing)}) for a in answers)
        fine = fine or action == "挪残留" and seen.cleared(words, said[at][1], says(norm(last), {norm(thing)}))
        ask = unicodedata.normalize("NFKC", asked)
        ask = pending(ask[:max((m.end() for m in ASKING.finditer(ask)), default=len(ask))])      # 办完的不算：「第 1 条好了。第 2 条要补跑，可以吗？」；问号后面的也不算：「第 1 条先不动」
        posed = "".join(clauses(asked)) in "".join(clauses(last)) and (says(norm(ask), names) or any(seen.leads(nick, ask) for nick in [*nicks, *re.findall(r"第\s*\d{1,3}\s*[条项]", digits(ask))]))
        mixed = seen.besides(last) if thing not in ("jobs.json", "crontab") else []   # 几个任务共用的表，本来就该写明改的是哪一个
        mixed = mixed if action != "结束进程" or len(seen.mine) > 1 or len(mixed) > 1 else []      # 哪儿都没写明进程是谁的，消息里写着的那一个就是它
        reason = next(why for hit, why in (   # 从上往下，第一条对上的算数
            (newer and not whole(latest, newer[-1]), f"他后来又说了{'、'.join(map(shown, newer))}。逐句看有没有叫停、换一条、带条件：有就照他后来说的；都不影响这一步的，注释里再加 `后来：「照抄他最后那条里的一整句」`。"),
            (action == "删" and "删" not in quote, "不删，只挪：挪到 ~/Library/LaunchAgents.retired/<今天日期>/，并在同目录的 说明.txt 记一行怎么挪回。"),
            (unlisted, f"他看过的清单里没写出 {thing}。先把要挪的文件名一个个列给他看，再请他点头。"),
            (action == "挪残留" and not fine and not asked, f"他这句里看不出是让你挪 {thing}：没提残留、旧文件，或者点的是别的文件、别的任务。他用的是编号，注释里再加 `叫它：「7」`；不是在说它，就先问他。"),
            (not fine and not asked, f"「{quote[:40]}」没点名是 {thing or action}（「都处理」不算点名）。他用的是编号或别的叫法，注释里再加 `叫它：「3」`、`叫它：「他用的那个词」`：这个词要在他话里，清单上这个编号的那一条、叫这个名字的，写的正是它。同一个编号写在两条上的，照抄他话里更长的叫法，像「处理 3」。他是在答你单独问的这一条，就加 `问过：「照抄你问他的那句」`。都对不上就先问，一次只问一条：任务名、做什么、会不会对外发东西、怎么回退，让他回「处理 <编号或名字>」。"),
            (not fine and not posed, f"「问过」要照抄他答的那条消息里你问他的话，里面要写着 {thing or action}，或者「第 N 条」；写的是清单上的显示名，再加 `叫它：「显示名」`。没这么问过就先问。"),
            (not fine and mixed, f"他答的那条消息里还写着 {'、'.join(mixed[:3])}，他只回了「{quote[:40]}」，看不出是哪一个。单独问这一条，消息里只写它，或者请他回「处理 <编号或名字>」。"),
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
