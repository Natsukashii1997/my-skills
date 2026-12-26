#!/usr/bin/env python3
"""体检会话里的闸：启停、结束进程、改配置、手动触发，常浩点到的正是这一条才放行。

SKILL.md 的 frontmatter 把它挂成 PreToolUse 钩子，只在用了本 skill 的会话里生效。它只会拦，不替任何操作批准。
命令末尾写 `# 他说：「…」`，这里去会话记录里找出是他哪条消息，再逐句核对：命令动的每个对象，都要和他点到的编号、名字或显示名对得上。
那条消息和他后来说的每一小句，都得整句认得：是点头，是客气话，或者写着编号、名字在说别条。认不得的，会话照抄下来写明 `不相干：「…」`；像叫停、推迟、改口的，写了也不认，先问他。
他只回了「可以」「重启吧」的，再写 `问过：「…」`，核对上一条答复里确实这么问过。「都处理」「你看着办」只够挪走清单里列过的残留文件。
"""
import glob
import json
import os
import plistlib
import re
import shlex
import sys
import time
import unicodedata
from collections import namedtuple
from contextlib import suppress
from functools import lru_cache
from pathlib import Path

LAUNCHCTL = "load|unload|bootstrap|bootout|kickstart|kill|stop|start|enable|disable|remove|submit|setenv|unsetenv"
WRAPPERS, RUNNERS = map(set, ("sudo nohup nice time exec env command builtin xargs caffeinate if then do else elif while until ! function export local readonly declare".split(),
                              "bash sh zsh node python python3 ruby perl deno bun tsx".split()))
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
# 认他的话。点头：对象，加动手或同意的词，加客气话，多出一个字都不算。认不得的一律先停下，代价是多问一句。
ENDS = "停(?:[用掉止]|一?下)?|关(?!于)掉?|下线|卸载|结束|杀掉?"
DO = rf"处理|重[启起开]|重新(?:启动|加载|启用|跑|装)|启动|启用|恢复|加载|触发|执行|运行|补跑|重跑|跑|拉起来?|修|弄|搞[定起]?|做|整|干|办|安排上?|走起|冲|开[干工]|(?<=直接)上|解决|救活|选|更新|升级|改|换|挪[走到]?|移走|删掉?|清理|动手|(?<=可以)动|动(?=\s*[第\da-z])|go|restart|{ENDS}"
NOD = r"^是\W*$|可以?|行|好[的呀啊吧]?|对|是的|确认(?!一?下)|我?(?:同意|点头)了?|允许|批?准了?|批了|通过|嗯|okk*|yes|approved?|阔以|昂|要的?|需要|我?没意见|[按照](?:推荐|建议|你说)的?|就?这么[办做干来]|照[做办]|推荐|继续|开始"
SOFT = (r"[帮给替]我|就(?:好|行|可以|完)了|帮忙|操作|就是了|[你上]面?说的|关于|里面|该(?=重启|处理|修|弄|做)|后(?=\s*第?\d)|了(?=就(?:行|好|可以))|了[呗咯哈]|咯|(?<=[做整跑弄拉搞])起来|麻烦|劳驾|[您请]|谢谢|辛苦|你来?|先?备份[完好]?再|了吧|(?<=[启起动理弄修跑来下次])(?:看看|试试)|一?下子?|一次|掉|直接|马上|立刻|立即|现在|赶紧|赶?快点?|尽快|今天|(?<![启起动理弄修跑做搞办挪])的话|顺便|一[起并]|编号|我说的就?是|(?<!不)是(?=第?\d)|"
        r"全部?|所有|服务|任务|机器人|程序|进程|文件|残留|[一两三四五六七八九十几\d]+个|[那这第条个项号它来也都就先再只把给去从和跟与及的吧啊呀哈呗哦啦]")
KNOW = r"(?:告诉|跟|和|叫|喊|通知|发)我说?(?:一?声|一?下|结果)?"
DONE = rf"[完好]了?(?:以?后|之后)?(?:再|就|请|记得)*(?:{KNOW}|说一?声|我?再?来?看(?:看|一[眼下])?(?:效果|结果|别的|其他的?)?)"          # 弄完告诉我、弄完我再看一眼
BAD = "(?:还是?|又|再|老)*(?:不行|不好|有问题|起不来|失败|[崩挂卡停]|报错|出错)了?"
ELSE = (rf"(?:中间|途中|过程中|(?:如果|要是|还是?|万一)*(?:(?:重启|处理|弄|做|搞)完|之后)?{BAD}(?:的话)?(?:就|再|请)*(?:把[^,]{{1,4}})?(?:说|{KNOW}|[叫喊]我|(?:发|贴|给|贴给|发给)我|算了|停掉|放着)"      # 不行再说、起不来就把报错发我
        rf"|(?:如果|要是|万一)(?:重启|处理|弄|做|搞)完{BAD}|(?:中间|途中|过程中)(?:如果|要是|万一)?{BAD}(?:就|再)*(?:{KNOW}|[叫喊]我))")
LOOK = r"(?:看(?:看|一?[眼下])?(?:日志|效果|结果)?它?(?:还|又)?(?:会不会|有没有|报不报|好没好|能不能|行不行|卡不卡|崩不崩|挂不挂)[^,]{0,4}|断.{0,4}(?:没事|没关系|不要紧|无所谓))"   # 看看好没好、断几秒没事
AFTER = re.compile(rf"(?:对了|那|你|记得|然后|最后|再)*(?:(?:重启|处理|启动|弄|修|搞|办|做)[完好]了?|完了|完事了?|好了|成功了?|然后|再?顺便|再(?={KNOW}|发我|贴))(?:之?后|以后|的话)?(?:(?!先|别|不|等|停|改|要不要|该不该|[，,]).){{0,7}}?"
                   rf"(?:{KNOW}|看|盯|查|观察|列|讲|说|发|贴|截|回个?|[叫喊]我|ping|{BAD}$)(?!.*(?:要不要|该不该|再定|决定|商量|再说\W*$|没问题了))")   # 弄完看看还崩不崩、好了顺便告诉我原因
TAIL = rf"(?:(?<=[启起动理弄修跑来下做搞忙办挪走])(?:{DONE}|{LOOK})|(?<=[吧啊呗了 ]){LOOK}|{ELSE}|(?<=[行好了吧])(?:不用|别)再?问我)[吧啊哈了]*$"
BROAD = "全部|所有|都|随便|(?:你|自己)*看着[办处弄来]?|你定|(?<!没)问题|别的|其[他它余]|剩下"          # 没点到哪一条
VERB = r"(?:重[启起]|启动|处理|执行|恢复|加载|触发|下线|更新|升级|[太着]*急|忙|管(?!我)|[动弄修改跑挪移开关杀装做搞碰换卸断批](?![砸坏错乱丢漏]))"
LATER = r"[明后改]天|[明今]早|今晚|晚[上点些]|[下早]午|凌晨|周末|下[次周个班]|回头|[以之稍然过]后|待会儿?|过.?会儿?|一会儿?|\d+\s*点|[二两三四五六七八九十]+点"
HOLD = "|".join((
    rf"(?:(?<![特分区级类识性差告辨])(?<!(?<![那这])个)[别甭勿莫]|(?<![要能是行好可会])不(?:[用要必想该许准再得能]|可以|需要)*|没必要|无需|无须|不必|禁止|暂不)(?:直接|再|去|来|把|给|往下)*\s*(?:{VERB}|继续|了?\W*$)|不(?:行|合适|方便)\W*$",   # 别动、不用处理了
    r"先[别不](?!删)|先停|(?<![别不])停(?:一?下|一停|手|止|[了吧]*\W*$)|等(?:等|一?[下哈]|会儿?)?\W*$|等.*再|等[我会](?!帮)|等(?![你它]).{0,4}完",
    r"(?<!\w)(?:先|都|全|部|你)*(?:停+\W*$|暂停|慢(?![慢点])|且慢|打住|住手|稍等|缓|放一?放|搁|撤|回退|退回|忽略|[跳略]过|(?:no|not|nope|nah|never|stop|wait|cancel|hold|pause|later|pass|skip|abort)(?![a-z]))",
    r"往后[挪推放排延靠拖]|延[后期]|推后|后延|收手|(?<!不)歇|压一?[压下]|跳过|维持|原样|嗯+\W*\.\.|不折腾|取消(?!了)|[中终]止|推迟|反悔|作废|收回|撤[回销]|算[了啦]|保[留持]|[留放搁歇]着|[按撂放][住下]|到此为止|先到|先这样|不同意|拒绝|不对(?!外)|不算|情况|换个|^你说(?!的)|^(?:只要|一旦)\W*$|如果|要是|万一|假如|不是(?![卡挂停])|改主意|没[让叫说]|除|以外|之外|不[含包]",
    r"(?<![帮给替])我(?:自己(?!会?看)|(?:来|会|去|先|再|已经|刚|晚上)*(?:来(?:吧|了)?\W*$|弄|处理|重启|搞|做|修|改|看看|看一?下|想想|想一?下|问[问下一清]|确认|考虑))|先(?:给|让|跟|和|告诉)我|先问",   # 他自己来、先跟他说
    r"交给我|归我|归.*管|让(?:它|.*(?:来|弄|处理))|(?<!没)(?<!没人)在用|正用着|(?<!没)有人|(?:已经?|自己|又|它).*(?:好|能用|正常|处理|重启|恢复)了|(?:重启|处理|弄|恢复)过了|正常了|好好的|好着|(?:继续|接着|正常)(?:跑|运行|用|开着)",                    # 别人在管、有人在用、已经好了
    rf"(?:{LATER})\W*(?:$|吧|再|说|弄|做|处理|重启|\d)|(?<![启理弄修跑做完])后(?:再|吧)|再[说看想等]|\d\s*号\s*(?:再|以?后|之后|吧)"))                                                                            # 往后推
WRONG = r"[说搞点选弄看打写]错(?!字)|错了|手滑|(?<!\d)(?<!\d )[改换]成?\W*(?:第?\d+\W*$|[a-z])|还是"   # 改口：不管说的是哪一条，都先停下
DOUBT = (r"先(?:[看查发给问跟让等停放搁说讲告确想]|把.*[发给])|等(?![你着])|再|周[一二三四五六日天末]|礼拜|中午|有空|过.天|忙完|没想|放心|点头|停|暂|缓|晚点|回头(?:再|弄|处理|重启|说)|换[成一]"
         r"|草率|后悔|前提|得先|不太?妥|没意义|白[弄搞]|无效|断不起|(?:不能|不方便|不让)[断动停]|靠它|依赖|正(?:在(?:看|用|跑|弄|改|上面)|盯)|听我|[叫喊找]你|准话|给我看|我(?:要|得|想|需要)先|保存"
         r"|已经?.*(?:处理|弄|重启|搞|修|解决|启动)|(?:重启|处理|弄|搞|修|跑)[完掉好]了?\W*$")   # 认不出来、又像推迟、换人、已经办了的，会话写了不相干也不认
ASKING = r"[?吗]|有.{1,6}没\W*$|是.+还是|^(?!.*[着正]).*呢|么\W*$|(.)[不没]\1|(?<!没)什么|怎么|为啥|多久|哪|如何|是否|干嘛|啥"
FAULT = r"(?:又|一直|老是?|还是?|已经|都|好像|是|最|挺|很|今天)*(?:(?:挂|卡|死|坏|停|崩)[住死掉着了]*(?:一?(?:晚上|整?天|上午|下午|早上)|好?几[次天回]|好久|半天)?[了呢]?|崩来崩去的?|急|必须(?:弄好|修好|处理|能用|恢复)|没(?:啥|什么)?(?:风险|影响)|(?:反正)?不对外发(?:消息|东西)|(?:挂|卡|死|坏|停|崩|断|掉线?|宕机?|僵)[住死掉]*了|卡[住死]|(?:不能用|用不了)了?|没(?:问题|毛病)|断.{0,4}(?:没事|没关系)|没(?:反应|响应|动静|跑|启动|起来|加载|在跑)了?|不(?:动|跑|响应|工作|行)了?|起不来了?|报错了?)"   # 说它坏了，后面紧跟着「重启一下」的，也是点头
GONE = r"(?:都|已经|早就?)*(?:不要|没用|用不[着上]|不用)了"   # 「3 不要了，挪走」
ABOUT = re.compile(r"(?:就|也|快|都|[吧啊呀了嘛 ,~]|(?:弄|处理|重启|搞|跑|修)?[好完]了?[没吗]\??|怎么样了?\??|到哪了?\??|拜托你?|麻烦你?|交给你)+")   # 点着名催一声：「3 弄完没」「3 就拜托你了」
OTHERS = r"别的|其[他它余]|剩下|另外(?=[的几两三那这\d])|后面的"
WHY = r"(?:我|等我?|让我)?(?:再|先|也|还)*(?:想想|看看|考虑(?:一?下)?|琢磨(?:一?下)?|没想好)(?:再说)?|(?:等(?:会儿?|下|我)?|回头|晚点|晚上|明天|后天|之后|以后|下次|下周|过两天|改天|有空)+我?再?(?:说|看|弄|定|讲|处理|办)?[吧了]*"   # 「别的先别动，我再想想」的后半句
CHAT = re.compile("(?:" + "|".join((      # 不影响办不办的话，整句都是才算
    rf"多?谢谢?|感谢|辛苦|拜托|麻烦|(?:(?:{DO})(?:一?下)?)?{DONE}|{ELSE}|等(?:下|会儿?)?把?(?:结果|日志)(?:发|给)我|(?:不用|别|不必|无需)(?:再|来|都)*(?:(?:问|请示|等|告诉|通知|确认)我?了?|管我)|别(?:犹豫|拖|停|磨[叽蹭])|还等(?:啥|什么)|{LOOK}",
    r"就?这些|没别的(?:事|话)?了?|(?:赶紧|赶?快|抓紧|尽快)[点些的]?|怎么这么慢|(?:弄|处理|重启|搞|跑|修)?[好完]了?[没吗]\??|怎么样了\??|到哪了?\??|(?:现在)?(?:啥|什么)情况了?|我等着(?:用|呢|看)*|你?(?:尽管)?放心[弄搞做去]*|你办事我放心",
    r"(?:别忘了?|记得|先)备份|(?:注意|小心)点?(?:别影响(?:别的|其他的?))?|别(?:影响|动|碰)(?:别的|其他的?)|别[搞弄改][砸坏错乱]了?|我?(?:自己)?都?看(?:过|完|到)?了|我来?看看?效果|看看?(?:还会不会[卡挂断停]|效果|结果)",
    r"慢慢来|就|你|[吧啊呀哈呗哦啦了嗯 ,~]")) + ")+")
WORDS = r"重启|启动|处理|恢复|加载|触发|执行|结束|清理|下线|停掉|挪[走到了]|删掉|更新|升级|继续|开始|服务|任务|问题|文件|机器人|配置|脚本|日志|进程|自动化|体检|计划|残留|备份|消息|电脑|一下|自己|看着|随便|全部|所有|现在|今天|建议|推荐|可以|同意|没问题|你定|都行"
COMMON = WORDS + r"|[的了吧呢吗啊把都也先再就这那你他我它个条项去来给和跟与在是有要不没别弄修改停跑挪移做搞]"
GIST = re.compile(rf"{COMMON}|(?=((?<![a-z0-9_.-])[a-z][a-z0-9_.-]+|(?:(?!{COMMON})[\u4e00-\u9fff]){{2}}))")   # 显示名：跳过通用词，取英文词和相邻两个汉字
# 独立的编号。「2 个」「3 次」「1.5」「PR 1」「5120」不是
NUMBER = r"(?:第\s*|(?<![a-z0-9_./#-])(?<![a-z0-9]:)(?<!pr )(?!\d+\s*(?:个(?!人)|项(?!目)|天(?!气)|[日周月年](?![报志程度历记会末])|[条份点次种遍倍秒件句楼层栋群台]|小时|分钟)))(\d{1,3})(?![a-z0-9%]|[.:/-]\d)"
HEAD, TITLE = r"(?:[^\w\n]|_){0,8}?(?:" + NUMBER + r"|(\d{1,3})(?= [^\n,。;:]{1,30}\([a-z]))", r"^(?:#|---|\*\*[^*\n]+\*\*[ \t]*$)"
ITEM = re.compile(rf"(?={TITLE}){HEAD}.*?(?={TITLE}|\Z)|^(?!  ){HEAD}.*?(?=^(?!  ){HEAD}|{TITLE}|\n\s*\n\w|\Z)", re.M | re.S)
Clause = namedtuple("Clause", "text hits lost aim other hold ask clear chat state swap")   # 他的一小句：原文、点到清单里哪几条、清单上没有的编号、点到了什么没有、是不是在说别条、叫停、在问、整句都是点头、整句都是客气话、说它坏了还是不要了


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
        while words and (os.path.basename(words[0]) in WRAPPERS or re.match(r"-|\w+=|\d+$", words[0])):
            name, _, value = words.pop(0).partition("=")
            values.update({name: [value[:4000]]} if value else {})
            given = keep(" | ".join(chain)) if name == "xargs" else given
        given, words = (words[1], words[words.index("-exec") + 1:]) if "-exec" in words else (given, words)
        words = ([w.replace("{}", given) for w in words] if "{}" in " ".join(words) else [*words, given] if given else words) or [""]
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
    def kept(path):   # 改之前留没留底：这条命令前面刚拷过，或者一天之内在 LaunchAgents.retired 这类文件夹里留过
        copies = glob.glob(f"{glob.escape(str(home / AGENTS))}[.-]*/**/{glob.escape(os.path.basename(path))}*", recursive=True)
        return os.path.realpath(path) in saved or any(os.stat(f).st_ctime > time.time() - 86400 for f in copies)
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
            copied = {os.path.realpath(p) for p in sources} if away and program in ("cp", "ditto", "rsync", "install") else set()
            touched = [("挪残留" if away and os.path.dirname(p).endswith("/" + AGENTS) and not p.endswith(".plist") else "挪", p) for p in sources if program == "mv"]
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
    """[(是不是他说的, 文字, 他是在答哪道选择题)]，按先后。弹选择题的答案、他在 agent 干活时插进来的话，都算他说的。"""
    out = []
    with open(transcript, "rb") as log:   # 记录能有几百 MB，大头是工具输出，用不上的不解析
        lines = [line for line in log if (b'"tool_result"' not in line or b'"answers"' in line) and re.search(rb'"(?:user|assistant|queued_command)"', line)]
    for line in lines:
        with suppress(ValueError, AttributeError):
            record = json.loads(line)
            cut, picked = record.get("attachment") or {}, record.get("toolUseResult")
            if cut.get("type") == "queued_command":
                record.update(type="user", origin=cut.get("origin") or {}, isMeta=cut.get("isMeta"), message={"content": cut.get("prompt")})
            if record.get("type") == "assistant" and not record.get("isSidechain"):
                out.append((False, "\n".join(b.get("text", "") for b in (record.get("message") or {}).get("content") or [] if isinstance(b, dict) and b.get("type") == "text").strip(), ""))
            elif record.get("type") == "user":
                for question, answer in picked["answers"].items() if isinstance(picked, dict) and isinstance(picked.get("answers"), dict) else []:
                    own = [q for q in picked.get("questions") or [] if isinstance(q, dict) and q.get("question") == question]
                    out.append((True, "，".join(answer) if isinstance(answer, list) else str(answer), f"{question}\n{json.dumps(own, ensure_ascii=False)}"))
                out.append((True, his_words(record), ""))
    return [one for one in out if one[1]]


@lru_cache(maxsize=None)
def norm(text):
    """全角半角、大小写、「第一条」和「第 1 条」、「一号」和「1 号」，都写成一种。「不急，慢慢来」是在说别赶，不是叫停。"""
    text = re.sub(r"第\s*([一二三四五六七八九])(?=\s*[条个项号件])|(?<!十)([一二三四五六七八九])(?=号)", lambda m: f"第{'一二三四五六七八九'.index(m[1] or m[2]) + 1}", unicodedata.normalize("NFKC", text).lower())
    text = re.sub(r"(?<![^\s,、。;:])([一二三四五六七八九])(?=[\s,、:]|可以|重启|处理|$)|(?<=重启|处理)([一二三四五六七八九])(?=[\s,]|$)", lambda m: str("一二三四五六七八九".index(m[1] or m[2]) + 1), text)
    return re.sub(r"[别不][用要]?[太着]*急(?=.*慢慢)", "", re.sub(r"第\s*(\d+)\s*(?=[条个项号件])", r"第\1", text))


@lru_cache(maxsize=None)
def blocks(answer):
    """答复拆成 [(编号, 文字, 开头那截的显示名)]。第 N 条从行首标着 N 的那一行起，到下一个编号、标题或隔了空行另起的一段为止；别的行各算一块，编号是 0。"""
    text = norm(re.sub(r"(?=[①-⑳])|(?<=[：；])(?=\d{1,3} \S)", "\n", answer))   # 体检草稿里「注意：3 …；12 …」一行写好几条
    parts = [(int(next(filter(None, m.groups()))), m[0]) for m in ITEM.finditer(text)] + [(0, line) for line in ITEM.sub("", text).splitlines()]
    return [(n, part, {*GIST.findall(re.match(r"[^(,。;:!?\n]*(?:\([^)\n]*\))?", part.strip())[0])} - {""}) for n, part in parts]


def spelled(name):
    """名字的几种打法：card-bot、card bot、cardbot。"""
    return re.escape(name).replace(r"\-", "[- _]?")


def says(text, names):
    """写着名字才算；连着更长的不算：card-bot-2 不是 card-bot，cn.x.plist.bak 不是正在用的 cn.x.plist。"""
    return any(re.search(r"(?<![a-z0-9_.-])" + spelled(n) + r"(?![a-z0-9_-]|\.(?!plist(?!\.?[a-z0-9_-]))[a-z0-9])", text) for n in names)


def headed(item):
    """清单里这一条讲的是谁：开头一直算到第一个逗号；后面顺嘴说「不影响 card-bot」「card-bot 不用动」的那几句去掉。"""
    first, rest = re.match(r"([^,。;!?\n]*)(.*)", item, re.S).groups()
    return re.sub("不影响.*", "", first) + re.sub(r"[^,。;!?\n]*(?:不影响|无关|不受|不用动|不动)[^,。;!?\n]*", "", rest)


def reading(text, answers, names):
    """把他这条消息拆成一小句一小句。answers 是他说这话之前的答复，近的在前；names 是命令动的那些对象的叫法。"""
    lists = [blocks(a) for a in answers]
    def pointed(said):
        """点到清单里哪几条，和清单上找不到的编号。写着编号、名字的只按它认；没写的按显示名，要正好只像一条。"""
        numbers = re.findall(NUMBER, said)
        if numbers or says(said, names):
            found = {n: next(filter(None, ([b for b in listed if b[0] == int(n)] for listed in lists)), []) for n in numbers}
            found = {n: some if len(some) < 2 or set.intersection(*(b[2] for b in some)) else [] for n, some in found.items()}   # 一条答复里两张清单都有第 1 条，说的不是一回事
            return [b for some in found.values() for b in some], "、".join(n for n, some in found.items() if not some)
        words = {*GIST.findall(said)} - {""}
        for listed in lists if words else []:
            best = max((len(words & title) for *_, title in listed), default=0)
            top = [b for b in listed if best and len(words & b[2]) == best]
            numbered = [b for b in top if b[0]]
            if numbered:
                return numbered if len({n for n, *_ in numbered}) == 1 else [], ""
            if top:   # 没编号的几行，只有一行像、写的又正是它，才算数；不能拿来说「他讲的是别条」
                return [b for b in top if len(top) == 1 and says(b[1], names) and not any(w.isascii() for w in words)], ""
        return [], ""
    def left(said, known, strip, soft=SOFT):   # 去掉对象、编号、客气话和 strip 里的词，还剩什么
        said = re.sub(r"((?:把|可以|给我).+?)了(?=[哈啊呀呗吧]?(?:\s|$))", r"\1", said.rstrip(" ,~"))
        for name in sorted(names, key=len, reverse=True):
            said = re.sub(spelled(name), " ", said)
        named = {i for m in GIST.finditer(said) if m[1] in known for i in range(*m.span(1))}
        return re.sub(rf"{NUMBER}|{strip}|{soft or '(?!)'}|[^\w?]|_", "", "".join(" " if i in named else c for i, c in enumerate(said)))
    def clause(said, other):
        (hits, lost), core = pointed(said), re.sub(TAIL, "", re.sub(rf"((?:{DO})掉?了)再[说讲]\W*$", r"\1吧", said))   # 「先重启了再说」是叫你动手
        aim, known = bool(hits or lost or says(said, names)), {w for *_, title in hits for w in title}
        act = f"{DO}|{NOD}" + ("" if aim and not re.search(DO, core) else "|没问题|没事|没关系|没意见") + ("" if aim else f"|{BROAD}")
        rest, verb, state = left(core, known, act) or re.search(rf"(?<!可以)(?:{DO})的\W*$", core), re.search(act, core), left(core, known, "(?!)")   # 「1 你改的」是在说情况
        chat = CHAT.fullmatch(said) or AFTER.match(said) or aim and ABOUT.fullmatch(left(said, known, "(?!)", "")) or re.fullmatch("不(?:要|用)?删", state) or not (rest or verb or aim)   # 「3 不删，挪走」
        state = "" if re.search("的话|只要|一旦|如果|要是|万一|再", said) else state   # 「1 再卡就重启」带着条件
        swap = aim and not re.search("也|顺便|一[起并]|都|接着", said) and not left(core, known, f"{DO}|不?是|我(?:说|指)的?是?|我是说|应该是?|要|选|只|换|改|就?(?:行|好|可以)了?") and (not re.search(DO, core) or re.search("先|只", core))   # 「是 2」「先弄 2」
        return Clause(said, [t for _, t, _ in hits], lost, aim, other, bool(re.search(HOLD, re.sub(r"停(?:[用掉了]|一?下)?\W*$" if aim else "$", "", core))), bool(re.search(ASKING, core)),
                      not rest and not lost and bool(verb or aim and core == said), bool(chat), "坏" if re.fullmatch(FAULT, state) else "废" if re.fullmatch(GONE, state) else "", swap), not rest and not verb and core != ""
    out, text = [], norm(text[:3000])
    for name in names:
        text = re.sub(r"(?<![a-z0-9_.-])" + spelled(name) + r"(?![a-z0-9_-])", name, text)   # card bot 写成 card-bot，免得从中间断开
    for sentence in re.split(r"[。;!\n]|(?<=\?)", text):   # 贴进来一大段的，看前面就知道认不认得
        beyond = False
        for part in re.findall(r"(?:[\d\s、和第条号]+,)*[^,]+(?:,[\d\s、和第条号]+(?![^,]))*", sentence):   # 「1，2 先别动」是一句，「修 1，2 先别动」是两句
            halves = [part] if CHAT.fullmatch(part.strip()) else re.split(rf"(?<![把和跟与及、])(?<![把和跟与及、] )(?=(?:(?:先|就|再|也|都)*(?:别|不[要用]?)?(?:{DO}|[动碰管弄改说看聊讲])?(?:一?下)?)?(?:{OTHERS}))", part, maxsplit=1)
            why = beyond and re.fullmatch(rf"(?:{WHY})[吧啊哈了]*", part.strip())
            for half, other in zip(halves, (bool(why), True)):   # 从「别的」「别动别的」往后，说的是别条，「1 和别的先不动」不算；「我再想想」跟着它
                first, wait = len(out), ""
                for word in re.sub(rf"((?:{DO}).*?)\s(?:看看|试试)$", r"\1", half.strip()).split():   # 他常拿空格当逗号：「1 做 2 先不管」。只有编号、名字、虚词的那一截跟着后面走，后面没有了就跟前面
                    other = other and not re.match("(?:这[个条件事]|它|刚才)", word)   # 「先搞别的吧 这个往后挪」：又说回来了
                    if wait and len(out) > first and CHAT.fullmatch(word):   # 「处理 1 不用等我」：1 归前面
                        out[-1], wait = clause(f"{out[-1].text} {wait}", other)[0], ""
                    wait = f"{wait} {word}".strip()
                    got, bare = clause(wait, other)
                    if not bare or len(wait) > 80:
                        out, wait = [*out, got], ""
                if wait and re.search(r"\w", wait):
                    out[first:] = [*out[first:-1], clause(f"{out[-1].text} {wait}", other)[0]] if len(out) > first else [clause(wait, other)[0]]
            beyond = len(halves) > 1 or bool(why)
    return out


def agreed(clauses, about):
    """点头的小句：点到它、整句都认得；或者点到它只是在说它坏了、不要了，紧跟着一小句没点名的「重启一下」「挪走」。叫停、在问的归 stop() 管。"""
    go = []
    for c, after in zip(clauses, [*clauses[1:], None]):
        if about(c) and c.clear:
            go.append(c.text)
        elif about(c) and c.state and after and after.clear and not (after.aim or re.search(BROAD, after.text)) and re.search(DO if c.state == "坏" else f"{ENDS}|挪|删|清理", after.text):
            go.append(after.text)
    return go


def refusal(note, found, transcript):
    """不放行的理由；放行返回空串。"""
    marked = lambda mark: re.findall(mark + r"[:：]\s*「((?:[^「」]|「[^「」]*」)+)」", note)
    quote, asked, spared = marked("他说")[:1], marked("问过")[:1], marked("不相干")
    if not quote:
        return (f"这一步会动他的电脑：{'、'.join(dict.fromkeys(f'{a} {t}'.strip() for a, t, _ in found))}。先停下问他：要处理的每一条都写清任务名、动什么、会不会对外发东西、怎么回退，要登录或换凭据的写明得他自己来；他点名哪条再做哪条。" + ("配置里带 RunAtLoad 的，一加载就会马上跑一次，也要告诉他。" if re.search(r"\blaunchctl\s+(?:bootstrap|load)\b", note) else "") +
                "他已经点名的，在命令末尾加注释 `# 他说：「照抄他点名的那句」` 再执行；他只回了「可以」的，注释里再加 `问过：「照抄你问他的那句」`。「都处理」「你看着办」不算点名（只挪残留文件的，列过清单就算）。")
    flat = lambda text: re.sub(r"[\s*`]+", "", norm(text))
    every, said = {n for _, _, names in found for n in names}, talk(transcript)
    hits = [i for i, (his, text, _) in enumerate(said) if his and flat(quote[0]) in flat(text)]
    if not hits:
        return f"在他的消息里找不到「{quote[0]}」。要一字不差照抄他说过的话；他没说过，就先问他。"
    at = max([i for i in hits if says(norm(said[i][2]), every)] or hits)   # 几道选择题答得一样的，看问的是它的那一题
    before = lambda i: ([said[i][2]] if said[i][2] else []) + [text for his, text, _ in reversed(said[:i]) if not his][:200]
    text, last, clauses = said[at][1], "".join(before(at)[:1]), reading(said[at][1], before(at), every)
    after = [(c, (t[:40], re.search(WRONG, norm(t[:3000])))) for i, (his, t, card) in enumerate(said) if his and i > at and not (card and not says(norm(card), every)) for c in reading(t, before(i), every)]
    excused = [flat(one) for one in spared]
    def stop(c, about, go, name, later=("", None)):
        """这一小句碍不碍事：说别条的、点头的、客气话都不碍事，返回空串；别的返回理由。"""
        text, slip = later
        where, elsewhere = f"他后来说了「{text}」" if text else f"他说了「{c.text}」", c.hits and not about(c) and not says(c.text, every)
        if slip or re.search(r"[说搞点选弄看打写]错(?!字)|错了|手滑|^\W*[哦啊噢呃诶]*不[是对]?\W*第?\d|^[换改](?:一?[下个]|成别的)?\W*$", c.text) or text and elsewhere and c.swap and not c.hold and not c.ask:
            return f"{where}，像是改口，意思是先别动。停下，等他再说。"
        if c.chat or c.other or elsewhere or go and c.state and not text or c.clear and not c.hold and not c.ask or not text and re.fullmatch("[好行对]了", c.text):
            return ""
        if c.lost:
            return f"{where}，第 {c.lost} 条里没写到 {name}，也可能是日期、人数。先把要动的任务名写给他看，再请他点一次。"
        if c.hold:
            return f"{where}，意思是先别动。停下，等他再说。"
        if c.ask and not text:
            return f"「{c.text}」不是叫你动手，是在问。先回答，等他说动再动。"
        if about(c):
            return f"「{text or c.text}」不是叫你动手，或者没认全。先告诉他要做什么、怎么回退，等他同意。"
        if re.search(DOUBT, c.text):
            return f"{where}，「{c.text}」像是让你等等、先给他看或者改主意。先问他。"
        if any(flat(c.text) in one for one in excused):
            return ""
        return f"{where}，「{c.text}」这句没认出来。和这一步不相干的，注释里再加 `不相干：「{c.text}」`（照抄）；拿不准，先问他。"
    plain = any(c.clear for c in clauses) and not any(c.aim or c.clear and re.search(BROAD, c.text) for c in clauses)   # 点了头，又没说是哪条：「可以」「重启吧，别的先不动」
    broad = plain or any(c.clear and not (c.aim or c.hold or c.ask) and re.search(f"{BROAD}|残留|文件|挪|清理", c.text) for c in clauses)   # 没点到哪一条，可意思是让收拾：「都处理吧」「你看着办」
    wakes = re.search(r"\blaunchctl\s+(?:kickstart|start|load|bootstrap)\b|\bhermes\b.*\b(?:run|resume|restart|start)\b", note)
    halts = not wakes and re.search(r"\blaunchctl\s+(?:bootout|unload|disable|remove)\b", note)
    again = "重[启新]|启[动用]|加载|恢复|跑|再"
    ends = lambda words: re.search(ENDS, words) and not re.search(again, words)
    for action, thing, names in found:
        about = lambda c: says(c.text, names) or any(says(headed(t), names) for t in c.hits)
        name = min(names, key=len) if names and action == "启停任务" else thing or action
        go = agreed(clauses, about)
        held = next(filter(None, [*(stop(c, about, go, name) for c in sorted(clauses, key=about, reverse=True)), *(stop(c, about, go, name, t) for c, t in after)]), "")
        ask = norm(asked[0]) if asked and flat(asked[0]) in flat(last) else ""
        yes = plain and says(ask, names) and re.search(f"{ASKING}|回|确认|同意|点头", ask) and re.search(DO, ask) and ("挪" in action or not re.search("残留|文件|挪|清理|删", norm(text)))   # 「ok 那个残留文件挪走吧」答的是别的条
        tidy = broad and action == "挪残留"
        fine = go or yes or tidy and says(norm(last), {norm(thing)})
        spoken = [w for w in [*(go or [ask if yes and not re.search(DO, norm(text)) else norm(text)]), *(c.text for c, _ in after if c.clear and (about(c) or not c.aim))] if re.search(DO, w)][-1:]   # 最后一次说怎么动
        reason = next(why for hit, why in (   # 从上往下，第一条对上的算数
            (not names or re.search("[$\2]", "".join(names)), f"命令里看不出动的是哪一个（{action} {thing}）。把名字直接写进命令，别用变量。"),
            (held, held),
            (action == "删" and not any("删" in c for c in go), "不删，只挪：挪到 ~/Library/LaunchAgents.retired/<今天日期>/，并在同目录的 说明.txt 记一行怎么挪回。"),
            (fine and wakes and spoken and ends(spoken[0]), f"他说的是「{''.join(spoken)}」，这条命令会让它跑起来。"),
            (fine and halts and spoken and re.search(again, spoken[0]) and not re.search(ENDS, spoken[0]), f"他说的是「{''.join(spoken)}」，这条命令只会停掉它。要先停再起，就写在同一条命令里。"),
            (yes and "还是" in ask and not re.search(DO, norm(text)), f"你问的是二选一，他只回了「{text}」，看不出选了哪个。再问一次。"),
            (fine and action == "没备份就改", f"先备份再改：同一条命令里先把 {thing} 拷一份到 ~/Library/LaunchAgents.retired/<今天日期>/，在同目录的 说明.txt 记一行怎么放回去，再动它。改完先 `plutil -lint`，通过了再重新加载。"),
            (fine, ""),
            (tidy, f"上一条答复里没写出 {thing}。先把要挪的文件名一个个列给他看，再请他点头。"),
            (plain, f"他只回了「{text}」，没点名。注释里再加 `问过：「…」`，一字不差照抄你上一条里问他的那句（要问着动它，不能只是说情况），那句里要写着 {name}；没这么问过就先问。"),
            (any(map(about, clauses)) or all(c.ask for c in clauses), f"「{text[:40]}」不是叫你动手。先告诉他要做什么、怎么回退，等他同意。"),
            (re.search(NUMBER, norm(text)), f"第 {'、'.join(re.findall(NUMBER, norm(text)))} 条里没写到 {name}，先把要动的任务名写给他看，再请他点一次。"),
            (True, f"「{text[:40]}」没点名是 {name}（「都处理」不算点名）。一次只问一条：做什么、会不会对外发东西、怎么回退，让他回「处理 <编号或名字>」。")) if hit)
        if reason:
            return reason
    return ""


def main():
    data, home, found = json.load(sys.stdin), Path.home(), None
    given = data.get("tool_input") or {}
    path, command = str(given.get("file_path") or ""), str(given.get("command") or "")
    try:
        found = called(path, home) if path else actions(command, data.get("cwd") or str(home), home)
        reason = found and ("改配置和脚本走命令行，方便留下他点名的原话：先备份，再用 plutil 或 sed 改，命令末尾加 `# 他说：「照抄他点名的那句」`。" if path
                            else refusal(command + "\n" + str(given.get("description") or ""), found, data.get("transcript_path")))
    except Exception as error:   # 认出要动手的，核对不了就拦；连命令都没看懂的，照字面认，免得把只读检查也卡死
        reason = (found or re.search(RAW, "> " + path if path else command)) and f"核对不了他点没点头（{type(error).__name__}）。把要执行的命令写给他，请他自己来，或等他再确认一次。"
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": "体检的闸：" + reason}}))


if __name__ == "__main__":
    main()
