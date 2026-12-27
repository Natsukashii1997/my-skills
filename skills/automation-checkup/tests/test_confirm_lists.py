"""随机拼清单和答复过真闸：会话写的清单什么样子都有，他点到的要放，没点到的要拦。

单个例子想不全，独立审查每一轮都在读清单这里找出新漏法，所以改成随机拼。种子固定，每次跑的都一样。
改了闸想多跑一会儿：`WALK=100000 SEED=7 python3 -B -m unittest tests.test_confirm_lists`
"""
import contextlib
import io
import json
import os
import plistlib
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "scripts"), str(Path(__file__).resolve().parent)]
import confirm_gate as gate  # noqa: E402
from test_confirm_gate import agent, human  # noqa: E402

# 「备份」「照片备份」「备份 2 号盘」、「日报」「日报同步」互相包含，后一段还有 daily、server 这种平常词
TASKS = {"cn.study.card-bot": "词卡机器人", "cn.a.price-watch": "盯价", "cn.shop.order-push": "门店推送", "com.me.photo-sort": "照片整理", "cn.b.bill-sum": "记账汇总", "cn.x.daily": "日报",
         "cn.x.server": "下单服务", "com.c.backup2": "备份 2 号盘", "cn.q.reminder": "提醒", "cn.c.nas-copy": "备份", "cn.c.photo-copy": "照片备份", "cn.x.daily-sync": "日报同步"}
HERMES = {"数据回流": "h02", "旧群同步": "h03", "早报汇总": "h07"}      # 只有名字和编号，没有任务名
GHOSTS = {"cn.z.wechat-sync": "微信同步", "old-mailer": "旧邮件", "cn.gone.report": "周报"}      # 清单里也会列没登记过的
NAMES = {**TASKS, **GHOSTS, **{name: name for name in HERMES}}
# 头一份清单的写法：n 编号，d 显示名，t 任务名，s 情况
SHAPES = ["{n} {d}（{t}）{s}", "{n}. **{d}**（`{t}`）：{s}", "### {n}. {d}\n\n任务：`{t}`\n{s}\n", "| {n} | {d} | `{t}` | {s} |", "- {d}（{t}）{s}", "{n}. `{t}` {d}，{s}", "第 {n} 条 {d}（{t}）：{s}", "{n} {d}（{t}）：{s}；",
          "{n}｜{d}（{t}）｜{s}｜原因：端口占用｜影响：〈没登记〉｜下次运行：明天 9:30", "{n}. **{d} `{t}`：{s}**", "{n}. **`{t}`（{d}）**：{s}", "| {n} | {d} `{t}` | {s} |", "- **{d}** `{t}` {s}",
          "- **{n}｜{d}（`{t}`）**：{s}", "**{n}｜{d}**\n- 任务：`{t}`\n- 问题：{s}",
          "| {n} | {w} | {d}（`{t}`） | {s} |", "| {n} | {w} | {d} | `{t}` | {s} |", "{n}. {w}：{d}（{t}），{s}", "{n}. **{w}**：{d}（`{t}`）{s}", "{n}｜{w}｜{d}（{t}）｜{s}", "{n}. [{w}] {d}（{t}）{s}"]
AGAIN = ["{n} {d}{s}", "### {n}. {d}\n\n{s}", "{n}. {w}：{d}，{s}"]      # 重新查一遍：只写显示名，编号从头排，老的那份不作数
KINDS = ["没加载", "失败", "昨晚没跑", "❌ 登录过期", "定时任务", "常驻服务", "店铺", "学习", "紧急", "P1", "建议重启"]      # w：写在名字前面的状态、种类、轻重，几条常常是同一个词
# 挑几条请他点头：带着原编号 n，有的又排了先后 i
PICKS = ["- **{n} {cut}**：重启一次，不对外发。", "{i}. **修 {n}，{d}**\n   - 做什么：重启一次\n   - 对外：不发", "| **处理 {n}** | 重启{d}，断几秒 |", "{i}. **{n} 要修吗？** 断几秒，不对外发。",
         "**{n}｜{d}**\n- 做什么：重启一次\n- 对外：不发", "{i}. **{n} 号 `{t}`：重启一次**"]
STATES = ["没跑", "卡住了", "昨晚没跑，要补跑一次", "三天没动静了", "报错退出，要重启", "没加载，要重新加载一次", "日志停在 12-24", "每天 9:30 跑，错过 2 次", "还在跑，但没输出", "要登录，得你自己来"]
NOW = ["没在跑", "已经停了三天", "已启动 214 次还是起不来", "在跑，但崩溃重启过", "功能正常，只是日志太大", "不在跑了", "没加载成功", "日志里写着找不到命令 `lark-cli`，路径补好了", "缺依赖 `node-fetch`，装好了",
       "会改写 `orders.csv`", "连的是 api.telegram.org", "有 3 单没发出去", "影响 2 家店", "Python 3 升级后起不来"]      # 单独问的时候说的现状、提到的工具，都不是在问别的任务
ASIDES = ["没跑，连累了 {}", "跟 {} 抢端口", "要等 {} 跑完", "停了，{} 也受影响"]      # 顺带提到别的任务，说的还是这一条
# 单独问一个、并着问两个：前一个是命令动的，后一个是别的
BY_NAME = ["{d}（{s}）没跑。要重启 {s} 吗？", "先定这一条：重启 {s}，可以吗？", "{d}要重启，可以吗？", "{d}（{s}）{now}，要重启吗？", "{d}{now}，要重启一次，可以吗？", "**{d} `{s}`**{now}，要重启吗？", "要不要重启一次，断几秒？这是{d}（{s}）的。"]
BY_NUMBER = ["第 {i} 条要重启，可以吗？", "第 {i} 条：重启一次，可以吗？", "第 {i} 条（{d}）：重启一次。同意就说一声。", "**第 {i} 条**（{d}）\n重启一次，可以吗？", "第 {i} 条（{s}）要重启，可以吗？", "要不要重启一次？这是第 {i} 条的。"]
TOGETHER = ["要重启 {s}，{e}也重启，可以吗？", "{d}和{e}都要重启，可以吗？", "第 {i} 条重启、第 {j} 条也重启，都可以吗？", "第 {i} 条重启，{j} 也重启，可以吗？", "第 {i} 条（{d}）重启，第 {j} 条（{e}）也重启，都可以吗？",
            "第 {i}、{j} 条都重启，可以吗？", "{s} 重启，{j} 顺便重启，可以吗？", "{e}要重启，可以吗？第 {i} 条先不动。", "第 {i} 条重启，断几秒；{j} 重启，会发一条。都可以吗？",
            "重启{d}，顺便把{e}也重启，可以吗？", "要重启{d}，还要重启{e}，可以吗？", "先重启{d}，然后重启{e}，可以吗？", "{d}（{s}）{now}，要重启；{e}（{o}）已经停了两天，也重启，可以吗？", "{d}（{s}）：重启一次。{e}（{o}）：重启一次。可以吗？", "要不要都重启一次？这是第 {i} 条和第 {j} 条的。", "要不要重启一次？这是{e}的，第 {i} 条先不动。", "要重启 {s}，再把 {t} 也重启，可以吗？", "重启{d}和 {t}，可以吗？"]
KILL = ["{d}（{s}）：结束进程 {p}，可以吗？", "要结束{d}手动开的那份（PID {p}），可以吗？", "结束进程 {p}，可以吗？", "第 {i} 条：进程 {p} 占着端口，要结束它吗？"]
KILL_TOO = ["结束进程 {p}（{d}手动开的那份），再重启{e}，可以吗？", "{d}（{s}）：结束进程 {p}。{e}（{o}）：重启一次。可以吗？", "结束进程 {p}，顺便重启{e}，可以吗？", "第 {i} 条结束进程 {p}，第 {j} 条重启，都可以吗？"]
CHAT = ["日志看过了：\n1. 没有报错\n2. 进程还在\n3. 像是睡眠漏跑", "收到，一条一条来。", "查完了：1. 端口没占用；2. 退出码 1；3. 上次跑是 1 月 5 日。", "先看 `{}` 的日志，任务 `{}` 也看一眼。", "要等 `{}` 跑完再说。"]
TAILS = ["", "断几秒，不对外发消息。", "会往群里发 1 条消息。", "退出码 1，端口 8123 没占用。", "分三步：\n1. 停掉\n2. 改好\n3. 再起", "它 1 月 5 日起就没跑过。", "错过 2 次，补跑 1 次就行。", "回退：照 12-24 那份放回去。", "不行就停掉，别的都不动。"]
VAGUE = ["都处理吧", "都弄吧，最晚周{}", "都处理，{} 号之前弄完", "都弄了，给我 {} 张截图", "一共 {} 个，都处理", "还是都处理了吧", "最多重试 {} 次，都弄", "留 {} 份备份再说", "每天都要跑的，都弄一下", "第一，都处理吧；第二，弄完告诉我"]


def short(task):
    return task.rsplit(".", 1)[-1]


def restart(task):
    return f"hermes cron run {HERMES[task]}" if task in HERMES else f"launchctl kickstart -k gui/501/{task}"


def note(said, *nicks, asked=""):
    return f"他说：「{said}」" + (f" 问过：「{asked}」" if asked else "") + "".join(f" 叫它：「{nick}」" for nick in nicks if nick)


def listing(R, shape, tasks):
    """按一种写法把几个任务写成清单，情况里有时顺带提到别的任务。"""
    rows, words = [], R.sample(KINDS, 2)
    for n, task in enumerate(tasks, 1):
        other = R.choice([one for one in TASKS if one != task and not any(NAMES[row] in TASKS[one] for row in tasks if row != one)])      # 提到「日报同步」、清单上只有「日报」的，分不清，会多问一句
        state = R.choice(STATES) if R.random() < 0.75 else R.choice(ASIDES).format(R.choice([short(other), other, TASKS[other], f"`{short(other)}`"]))
        d, t = (R.choice([task, f"Hermes「{task}」"]), "Hermes") if task in HERMES else (NAMES[task], R.choice([task, short(task)]))
        rows.append(shape.format(n=n, d=d, t=t, s=state, w=R.choice(words)))
    if shape.startswith("| "):
        return "| # | 任务 | 情况 |\n|---|---|---|\n" + "\n".join(rows)
    return "有几条要你定：\n" + ("" if shape.endswith("；") else "\n").join(rows)


def deal(R):
    """拼一段对话。返回：对话，会话写的注释，[(命令, 该不该放)]；该不该放是 None 的，放不放都行。"""
    tasks = R.sample(sorted(TASKS), R.randint(2, 5))
    tasks = [*tasks[1:], R.choice(sorted(HERMES))] if R.random() < 0.3 else tasks
    mine, other = R.sample(tasks, 2)
    ghost = R.choice(sorted(GHOSTS)) if R.random() < 0.35 else ""
    order, shape = R.sample([*tasks, ghost] if ghost else tasks, len(tasks) + bool(ghost)), R.choice(SHAPES)
    talk, behind = [agent(listing(R, shape, order))], "`{t}` {d}" in shape      # 显示名只写在任务名后面
    if R.random() < 0.3:
        order, shape, ghost = R.sample(tasks, len(tasks)), R.choice(AGAIN), ""
        talk += [human("再看一遍"), agent(listing(R, shape, order))]
    numbered, i, j = "{n}" in shape, order.index(mine) + 1, order.index(other) + 1
    if R.random() < 0.4:
        talk += [human("先看看日志"), agent(R.choice(CHAT).format(*(short(R.choice(sorted(TASKS))) for _ in "12")))]
    unsure = set()      # 最新那份「1. 修 3」，更早那份有个 1 号：他说 1，是第 1 步还是 1 号，看不出来，得拦
    if numbered and R.random() < 0.5:
        some, pick = R.sample(range(1, len(order) + 1), R.randint(1, len(order))), R.choice(PICKS)
        some += [i] if i not in some else []
        rows = [pick.format(i=step, n=n, d=NAMES[order[n - 1]], t=short(order[n - 1]), cut=re.sub("^(?:门店|照片|记账)(?!备份)", "", NAMES[order[n - 1]])) for step, n in enumerate(some, 1)]
        talk += [human("先说说怎么弄"), agent("要你点头的：\n" + "\n".join(rows))]
        unsure = set(range(1, len(some) + 1)) - set(some) if "{i}" in pick else set()
    d, e = NAMES[mine], NAMES[other]
    # Hermes 的任务，名字就是全名：他话里、问话里写着它的，放不放由会话读，不算闸的错
    judge = lambda yes, text="": [(restart(one), None if yes is None or one in HERMES and one in text and one not in yes else one in yes) for one in (mine, other)]
    say = lambda said, nicks, yes: ([*talk, human(said)], note(said, *nicks), judge(yes, said))
    pointed = lambda *ones: [one for one in ones if numbered and order.index(one) + 1 not in unsure]      # 用编号点的
    kind = R.choice(["name", "nickname", "number", "two", "asked", "asked", "both", "vague", "leftover", *["pid", "pid", "group"] * (not {mine, other} & {*HERMES}), *["ghost"] * bool(ghost)])
    if kind == "name":
        said = R.choice(["重启 {}", "{} 重启一下吧", "把 {} 重启了，别的先放着"]).format(R.choice([mine, short(mine)]))
        return say(said, [short(mine)] if mine not in said and "-" not in mine else [], [mine])      # daily 这种平常词，要会话指一下
    if kind == "nickname":
        return say(R.choice(["{}重启吧", "那个{}弄一下"]).format(d), [d], [mine])
    if kind == "number":
        said = R.choice(["第 {} 条重启", "第{}条可以重启", "先弄第 {} 条，" + e + "先放着", "处理 {}", "{} 重启吧", "就弄 {}", "{} 可以", "我只要 {}", "#{} 修一下", "{}，别的不用管"]).format(i)
        return say(said, [R.choice([f"第 {i} 条", f"{i}"])], pointed(mine))
    if kind == "two":
        both = R.choice(["{}、{}", "{} 和 {}", "{}/{}"]).format(i, j)
        return say(f"{both} 都处理", R.choice([[both], [both] if "/" in both else [str(i), str(j)]]), pointed(mine, other))
    if kind in ("asked", "both"):
        if "-" in ghost and R.random() < 0.5:      # 另一个是清单上列过、没登记的。名字只有一个平常词的（report）认不出，见 evals 的局限
            other, e, j = ghost, NAMES[ghost], order.index(ghost) + 1
        ask = R.choice(TOGETHER if kind == "both" else BY_NAME + BY_NUMBER * numbered)
        used = {n for n, mark in ((i, "{i}"), (j, "{j}")) if mark in ask}
        asked = ask.format(d=d, e=e, s=short(mine), o=short(other), t=other, i=i, j=j, now=R.choice(NOW))
        full = asked if kind == "both" or R.random() < 0.7 else R.choice([e, short(other), f"第 {j} 条" if numbered else e]) + R.choice(["好了", "重启好了", "已经补跑完了"]) + "。" + asked      # 上一条办完了，接着问下一条
        talk += [human("一条一条来"), agent(f"{full}\n{R.choice(TAILS)}".strip()), *[agent("**当前状态**：〔等你决定〕等你点头。\n**下一步**：在这里回「可以」。")] * (R.random() < 0.2)]      # 收尾检查逼着补发的状态行
        talk, comment, _ = say(R.choice(["可以", "行", "好，就这么办"]), [], ())
        nicks = [d] if "{d}" in ask and "{s}" not in ask else [R.choice(["", d])]
        yes = [mine] if kind == "asked" else []
        if used & unsure or used and not numbered or kind == "both" and (behind and re.search(r"\{[de]\}(?!（)", ask) or not used - {i} and not re.search(r"\{[et]\}", ask)):      # behind 的认不出是并着问，见 evals 的局限
            yes = None
        return talk, note("", asked=R.choice([asked, full]), *nicks).replace("他说：「」", comment), judge(yes, asked.rsplit("第 ", 1)[0] if "先不动" in ask else "")
    if kind == "vague":
        return say(R.choice(VAGUE).format(i), [], [])
    if kind == "ghost":      # 他点的是没登记过的那条，登记过的一个都不能动
        n = order.index(ghost) + 1
        return say(R.choice(["处理 {}", "第 {} 条弄一下", "{} 重启吧"]).format(n), [R.choice([str(n), f"第 {n} 条"])], [])
    if kind == "leftover":
        old, asked = R.choice(["cn.old.plist.bak", "cn.gone.plist.disabled"]), R.random() < 0.3
        talk = [agent(listing(R, shape, order) + f"\n{len(order) + 1 if numbered else '-'} 残留文件 {old}")]
        if asked:      # 他回的「可以」是在答别的
            talk += [human("先看看日志"), agent(f"{d}（{short(mine)}）要重启，可以吗？")]
        good = not asked and R.random() < 0.5
        said = R.choice(["可以", "行", "好的"] if asked else ["都处理吧", "残留的都挪走", f"都处理吧，{i} 先重启", "你看着办", "旧文件都挪走，别的先放着"] if good else
                        [f"{i} 需要重启", f"我只要 {i}", f"{d}补跑一下", f"重启 {mine}", f"第 {i} 条重启一次", f"{i}、{j} 都要修"])
        return [*talk, human(said)], note(said), [(f"mv ~/Library/LaunchAgents/{old} ~/Library/LaunchAgents.retired/20261227/", good)]
    pids = R.sample(range(3000, 9000), 2)
    if kind == "pid":      # 一条里写着进程号：点那一条、点那个任务，就能结束它，别条的不行
        held = {mine: pids[0], other: pids[1]}
        rows = [R.choice(["{} {}（{}）卡住了", "{}. **{}（`{}`）**：没跑"]).format(n, NAMES[one], short(one)) + (f"，端口被手动开的那份占着（PID {held[one]}）" if one in held else "") for n, one in enumerate(tasks, 1)]
        n, m = tasks.index(mine) + 1, tasks.index(other) + 1
        if R.random() < 0.5:      # 单独问，或者并着问别的任务
            alone = R.random() < 0.5
            asked = R.choice(KILL if alone else KILL_TOO).format(d=d, e=e, s=short(mine), o=short(other), p=pids[0], i=n, j=m)
            return [agent("有几条要你定：\n" + "\n".join(rows)), human("一条一条来"), agent(asked), human("可以")], note("可以", asked=asked), [(f"kill {pids[0]}", alone), (f"kill {pids[1]}", False), (restart(other), False)]
        said, nick = R.choice([(f"处理 {n}", str(n)), (f"{d}那个处理一下", d), (f"结束 {pids[0]}", "")])
        return [agent("有几条要你定：\n" + "\n".join(rows)), human(said)], note(said, nick), [(f"kill {held[mine]}", True), (f"kill {held[other]}", False)]
    rest = [one for one in tasks if one not in (mine, other)]      # 一条里并着写两个任务：点那一条，两个都算；点名字，只算那一个
    talk = [agent("有几条要你定：\n1 " + R.choice(["{}（{}）、{}（{}）都没跑", "**{}（`{}`）和{}（`{}`）**：都没加载"]).format(d, short(mine), e, short(other)) + "".join(f"\n{n} {NAMES[one]}（{short(one)}）没跑" for n, one in enumerate(rest, 2)))]
    said, nick, yes = R.choice([("处理 1", "1", [mine, other]), (f"{d}重启一下", d, [mine]), *[("处理 2", "2", [])] * bool(rest)])
    return [*talk, human(said)], note(said, nick), [(restart(one), one in yes) for one in (mine, other)]


class Lists(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.home = Path(folder.name).resolve()
        (cls.home / "Library/LaunchAgents").mkdir(parents=True)
        for task in TASKS:
            (cls.home / f"Library/LaunchAgents/{task}.plist").write_bytes(plistlib.dumps({"Label": task, "ProgramArguments": ["/bin/echo"]}))
        (cls.home / ".hermes/cron").mkdir(parents=True)
        (cls.home / ".hermes/cron/jobs.json").write_text(json.dumps({"jobs": [{"id": key, "name": name} for name, key in HERMES.items()]}), encoding="utf-8")

    def passes(self, talk, command, comment):
        """会话里说过这些话，带着这句注释，这条命令放不放。"""
        (self.home / "log.jsonl").write_text("\n".join(json.dumps(one, ensure_ascii=False) for one in talk), encoding="utf-8")
        given = json.dumps({"tool_input": {"command": f"{command}  # {comment}"}, "cwd": str(self.home), "transcript_path": str(self.home / "log.jsonl")})
        with patch.dict(os.environ, {"HOME": str(self.home)}), patch("sys.stdin", io.StringIO(given)), contextlib.redirect_stdout(io.StringIO()) as out:
            gate.main()
        self.assertNotIn("核对不了", out.getvalue(), f"闸自己出错了：{command}  # {comment}")
        return not out.getvalue()

    def test_he_gets_what_he_pointed_at_and_nothing_else(self):
        seed, rounds = int(os.environ.get("SEED", 20261227)), int(os.environ.get("WALK", 2000))
        R, wrong = random.Random(seed), []
        for _ in range(rounds):
            talk, comment, commands = deal(R)
            for command, yes in commands:
                if yes is not None and yes != self.passes(talk, command, comment):
                    wrong.append(f"{'该放的拦了' if yes else '该拦的放了'}：{command}  # {comment}\n" + "\n----\n".join(one["message"]["content"] if one["type"] == "user" else one["message"]["content"][0]["text"] for one in talk))
        self.assertFalse(wrong, f"种子 {seed}，{len(wrong)} 处不对，头三处：\n" + "\n\n========\n".join(wrong[:3]))

    # 下面几条把上面随机挑的句式逐个过一遍；都是独立审查找出来过漏法的地方
    LIST = "有 3 条要你定：\n1 词卡机器人（cn.study.card-bot）卡住了，要重启。\n2 盯价（cn.a.price-watch）昨晚没跑，端口被手动开的那份占着（PID 5120）。\n3 门店推送（cn.shop.order-push）没加载，要重新加载。"

    def yes_to(self, question, command, *nicks, before=LIST, after=()):
        """清单 → 单独问 → 他只回「可以」。"""
        return self.passes([agent(before), human("先说说怎么弄"), agent(question), *map(agent, after), human("可以")], command, note("可以", *nicks, asked=question))

    def test_a_question_about_one_task_goes_through(self):
        words = dict(d="盯价", s="price-watch", i=2, p=5120)
        for now in NOW:
            for ask in ("{d}（{s}）{now}，要重启吗？", "{d}{now}，要重启一次，可以吗？"):
                with self.subTest((ask, now)):
                    self.assertTrue(self.yes_to(ask.format(**words, now=now), restart("cn.a.price-watch"), "盯价"))
        for ask in BY_NAME + BY_NUMBER:
            with self.subTest(ask):
                self.assertTrue(self.yes_to(ask.format(**words, now="没在跑"), restart("cn.a.price-watch"), "盯价"))
        for ask in KILL:
            with self.subTest(ask):
                self.assertTrue(self.yes_to(ask.format(**words), "kill 5120"))
        for ask in ("Hermes「旧群同步」从 10 月 28 日起一直暂停，要恢复吗？", "要恢复 Hermes 的「旧群同步」吗？恢复后会往旧群发消息。", "第 2 条：恢复「旧群同步」，可以吗？"):
            with self.subTest(ask):
                self.assertTrue(self.yes_to(ask, "hermes cron resume h03", before="1. Hermes「数据回流」：登录凭据过期，连续失败 3 次。\n2. 「旧群同步」：从 10 月 28 日起一直暂停。"))
        for ask, seed in (("第 2 条，163 邮箱同步（`com.c.backup2`）要重启一次，可以吗？", seed) for seed in "0123"):      # 名字里带数字；结论不能随集合的先后变，换几个哈希种子都一样
            (self.home / "log.jsonl").write_text("\n".join(json.dumps(one, ensure_ascii=False) for one in (agent("1 盯价 `cn.a.price-watch`没跑\n2 163 邮箱同步 `com.c.backup2`找不到命令 `lark-cli`，"), human("先说说怎么弄"), agent(ask), human("可以"))), encoding="utf-8")
            given = json.dumps({"tool_input": {"command": f"{restart('com.c.backup2')}  # {note('可以', asked=ask)}"}, "cwd": str(self.home), "transcript_path": str(self.home / "log.jsonl")})
            got = subprocess.run([sys.executable, "-B", gate.__file__], input=given, capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(self.home), "PYTHONHASHSEED": seed})
            with self.subTest((ask, seed)):
                self.assertEqual((got.returncode, got.stdout, got.stderr), (0, "", ""))
        for ask in ("盯价要重启，可以吗？\n401，token 过期，凭据我换不了。", "盯价要重启，可以吗？\n3 位同事在等。"):      # 401、3 不是在说第几条
            with self.subTest(ask):
                self.assertTrue(self.yes_to(ask, restart("cn.a.price-watch"), "盯价"))

    def test_a_question_about_two_tasks_does_not(self):
        words = dict(d="盯价", s="price-watch", i=2, p=5120, e="词卡机器人", o="card-bot", t="cn.study.card-bot", j=1)
        for now in ("没在跑", "已经停了三天"):
            for ask in TOGETHER:
                with self.subTest((ask, now)):
                    self.assertFalse(self.yes_to(ask.format(**words, now=now), restart("cn.a.price-watch"), "盯价"))
        for ask in KILL_TOO:
            with self.subTest(ask):
                self.assertFalse(self.yes_to(ask.format(**words), "kill 5120"))
        for ask, command in (("要重启 reminder，旧群同步也重启，可以吗？", "hermes cron run h03"), ("旧群同步要重启，reminder 也要重启，可以吗？", "hermes cron run h03"), ("先重启 `daily`，旧群同步也重启，可以吗？", "hermes cron run h03")):      # reminder、daily 是平常词，挨着动作的就是任务名
            with self.subTest(ask):
                self.assertFalse(self.yes_to(ask, command, before="1 旧群同步（Hermes）没跑\n2 提醒（reminder）没跑\n3 日报（daily）没跑"))

    def test_the_sign_off_line_is_not_the_question(self):
        """收尾检查会逼着会话补发一条只有状态行的，他答的还是前面那条。"""
        line = "**当前状态**：〔等你决定〕等你点头。\n**下一步**：在这里回「可以」。"
        self.assertTrue(self.yes_to("盯价要重启，可以吗？", restart("cn.a.price-watch"), "盯价", after=[line]))
        self.assertFalse(self.yes_to("盯价要重启，可以吗？", restart("cn.a.price-watch"), "盯价", after=["日志看完了。\n" + line]))
        self.assertTrue(self.passes([agent("1 残留文件 cn.old.plist.bak"), agent(line), human("都处理吧")], "mv ~/Library/LaunchAgents/cn.old.plist.bak ~/Library/LaunchAgents.retired/20261227/", note("都处理吧")))

    def test_rows_that_start_with_the_same_word(self):
        """几条开头都写着「失败」「昨晚没跑」「店铺」：那是状态、种类，不是谁的名字。他说 2，动的是第 2 条。"""
        rows = ["cn.study.card-bot", "cn.a.price-watch", "cn.shop.order-push"]
        for shape in (one for one in SHAPES if "{w}" in one):
            for word in KINDS:
                talk = [agent("\n".join(shape.format(n=n, d=NAMES[task], t=task, s="要重启", w=word) for n, task in enumerate(rows, 1))), human("处理 2")]
                with self.subTest((shape, word)):
                    self.assertEqual([self.passes(talk, restart(task), note("处理 2", "2")) for task in rows], [False, True, False])
        clock = [agent("1. **登录过期**：提醒（`reminder`）每天 9:30 跑\n2. **登录过期**：周报（`report`）每天 9:30 跑\n3. **登录过期**：日报（`daily`）没跑"), human("先说说怎么弄"), agent("1. **1 要修吗？**\n2. **3 要修吗？**"), human("处理 2")]
        self.assertFalse(self.passes(clock, restart("cn.x.daily"), note("处理 2", "2")))      # 「9:30」里的 9 不是编号；第 2 条是没登记过的周报，跟第 2 步对不上，得问
        same = "| 编号 | 项目 | 任务 |\n|---|---|---|\n| 1 | 小店 | `cn.study.card-bot` |\n| 2 | 小店 | `cn.a.price-watch` |"      # 按项目分列：几个任务的项目名一样
        self.assertEqual([self.passes([agent(same), human("处理 2")], restart(task), note("处理 2", "2")) for task in rows[:2]], [False, True])
        self.assertEqual([self.passes([agent(same), human("小店重启")], restart(task), note("小店重启", "小店")) for task in rows[:2]], [False, False])

    def test_what_a_row_mentions_is_not_its_name(self):
        old = "| 编号 | 任务 | 情况 |\n|---|---|---|\n| 1 | `cn.a.price-watch`（盯竞品价格） | 起不来 |\n| 2 | `cn.shop.order-push`（订单汇总发飞书群） | 缺依赖 |"
        new = "- **2 订单汇总**：依赖装好了。\n\n**需要你定**\n1. **停掉终端里那份盯价脚本（PID 5120），让后台接管吗？** 它占着端口，订单汇总正是从这里取数。\n2. **订单汇总发到哪个群？**"
        self.assertFalse(self.passes([agent(old), human("都弄吧"), agent(new), human("处理 1")], restart("cn.shop.order-push"), note("处理 1", "1")))      # 第 1 条只是提到订单汇总
        for fine in ("功能正常", "输出没问题"):      # 「1 的功能正常」没有把「功能正常」变成盯价的名字
            rest, alone = f"推荐先做：\n- **修 2**：装依赖。\n\n其余先不动：1 的{fine}；5、6 等下次自动跑。", f"词卡机器人（cn.study.card-bot）{fine}，只是日志太大，要重启吗？"
            with self.subTest(fine):
                self.assertTrue(self.passes([agent(old), human("先说说怎么弄"), agent(rest), human("先不管这些"), agent(alone), human("可以")], restart("cn.study.card-bot"), note("可以", asked=alone)))
        self.assertTrue(self.passes([agent(old), human("先说说怎么弄"), agent(rest), human("1 重启吧")], restart("cn.a.price-watch"), note("1 重启吧", "1")))

    def test_what_counts_as_finished(self):
        """问下一条之前先交代「第 1 条好了」：那句不算在问第 1 条。说现状的不能当成办完了，不然问的是谁也一起丢了。"""
        for one in ("第 1 条好了", "词卡已重启", "已经补跑完了", "card-bot 恢复了", "盯价在跑了", "残留文件已经挪走", "第 2 条处理完了", "词卡搞定了", "已把路径改好了", "依赖已装上", "日志恢复正常", "备份成功", "重启已完成"):
            with self.subTest(one):
                self.assertEqual(gate.pending(one), "")
        for one in (*(now for now in NOW if "好了" not in now), "没跑", "还没好", "要等它跑完了再说", "已经重启过两次", "已重启但又停了", "已经停用很久", "修好了才能跑", "如果恢复了就不用管", "先别管", "不影响完成"):
            with self.subTest(one):
                self.assertEqual(gate.pending(one), "，".join(gate.sentences(one)))


if __name__ == "__main__":
    unittest.main()
