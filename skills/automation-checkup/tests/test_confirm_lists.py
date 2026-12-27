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
GHOSTS = {"cn.z.wechat-sync": "微信同步", "old-mailer": "旧邮件", "cn.gone.report": "周报"}      # 清单里也会列没登记过的
NAMES = {**TASKS, **GHOSTS}
# 头一份清单的写法：n 编号，d 显示名，t 任务名，s 情况
SHAPES = ["{n} {d}（{t}）{s}", "{n}. **{d}**（`{t}`）：{s}", "### {n}. {d}\n\n任务：`{t}`\n{s}\n", "| {n} | {d} | `{t}` | {s} |", "- {d}（{t}）{s}", "{n}. `{t}` {d}，{s}", "第 {n} 条 {d}（{t}）：{s}", "{n} {d}（{t}）：{s}；",
          "{n}｜{d}（{t}）｜{s}｜原因：端口占用｜影响：〈没登记〉｜下次运行：明天 9:30", "{n}. **{d} `{t}`：{s}**", "{n}. **`{t}`（{d}）**：{s}", "| {n} | {d} `{t}` | {s} |", "- **{d}** `{t}` {s}",
          "- **{n}｜{d}（`{t}`）**：{s}", "**{n}｜{d}**\n- 任务：`{t}`\n- 问题：{s}"]
AGAIN = ["{n} {d}{s}", "### {n}. {d}\n\n{s}"]      # 重新查一遍：只写显示名，编号从头排，老的那份不作数
# 挑几条请他点头：带着原编号 n，有的又排了先后 i
PICKS = ["- **{n} {cut}**：重启一次，不对外发。", "{i}. **修 {n}，{d}**\n   - 做什么：重启一次\n   - 对外：不发", "| **处理 {n}** | 重启{d}，断几秒 |", "{i}. **{n} 要修吗？** 断几秒，不对外发。",
         "**{n}｜{d}**\n- 做什么：重启一次\n- 对外：不发", "{i}. **{n} 号 `{t}`：重启一次**"]
STATES = ["没跑", "卡住了", "昨晚没跑，要补跑一次", "三天没动静了", "报错退出，要重启", "没加载，要重新加载一次", "日志停在 12-24", "每天 9:30 跑，错过 2 次", "还在跑，但没输出", "要登录，得你自己来"]
ASIDES = ["没跑，连累了 {}", "跟 {} 抢端口", "要等 {} 跑完", "停了，{} 也受影响"]      # 顺带提到别的任务，说的还是这一条
CHAT = ["日志看过了：\n1. 没有报错\n2. 进程还在\n3. 像是睡眠漏跑", "收到，一条一条来。", "查完了：1. 端口没占用；2. 退出码 1；3. 上次跑是 1 月 5 日。", "先看 `{}` 的日志，任务 `{}` 也看一眼。", "要等 `{}` 跑完再说。"]
TAILS = ["", "断几秒，不对外发消息。", "会往群里发 1 条消息。", "退出码 1，端口 8123 没占用。", "分三步：\n1. 停掉\n2. 改好\n3. 再起", "它 1 月 5 日起就没跑过。", "错过 2 次，补跑 1 次就行。", "回退：照 12-24 那份放回去。", "不行就停掉，别的都不动。"]
VAGUE = ["都处理吧", "都弄吧，最晚周{}", "都处理，{} 号之前弄完", "都弄了，给我 {} 张截图", "一共 {} 个，都处理", "还是都处理了吧", "最多重试 {} 次，都弄", "留 {} 份备份再说", "每天都要跑的，都弄一下", "第一，都处理吧；第二，弄完告诉我"]


def short(task):
    return task.rsplit(".", 1)[-1]


def note(said, *nicks, asked=""):
    return f"他说：「{said}」" + (f" 问过：「{asked}」" if asked else "") + "".join(f" 叫它：「{nick}」" for nick in nicks if nick)


def listing(R, shape, tasks):
    """按一种写法把几个任务写成清单，情况里有时顺带提到别的任务。"""
    rows = []
    for n, task in enumerate(tasks, 1):
        other = R.choice([one for one in TASKS if one != task])
        state = R.choice(STATES) if R.random() < 0.75 else R.choice(ASIDES).format(R.choice([short(other), other, TASKS[other], f"`{short(other)}`"]))
        rows.append(shape.format(n=n, d=NAMES[task], t=R.choice([task, short(task)]), s=state))
    if shape.startswith("| "):
        return "| # | 任务 | 情况 |\n|---|---|---|\n" + "\n".join(rows)
    return "有几条要你定：\n" + ("" if shape.endswith("；") else "\n").join(rows)


def deal(R):
    """拼一段对话。返回：对话，会话写的注释，[(命令, 该不该放)]；该不该放是 None 的，放不放都行。"""
    tasks = R.sample(sorted(TASKS), R.randint(2, 5))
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
    d, e, restart = TASKS[mine], TASKS[other], "launchctl kickstart -k gui/501/{}".format
    say = lambda said, nicks, yes: ([*talk, human(said)], note(said, *nicks), [(restart(one), None if yes is None else one in yes) for one in (mine, other)])
    pointed = lambda *ones: [one for one in ones if numbered and order.index(one) + 1 not in unsure]      # 用编号点的
    kind = R.choice(["name", "nickname", "number", "two", "asked", "asked", "both", "vague", "leftover", "pid", "group", *["ghost"] * bool(ghost)])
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
        by_name = ["{d}（{s}）没跑。要重启 {s} 吗？", "先定这一条：重启 {s}，可以吗？", "{d}要重启，可以吗？"]
        by_number = ["第 {i} 条要重启，可以吗？", "第 {i} 条：重启一次，可以吗？", "第 {i} 条（{d}）：重启一次。同意就说一声。", "**第 {i} 条**（{d}）\n重启一次，可以吗？", "第 {i} 条（{s}）要重启，可以吗？"]
        about_two = ["要重启 {s}，{e}也重启，可以吗？", "{d}和{e}都要重启，可以吗？", "第 {i} 条重启、第 {j} 条也重启，都可以吗？", "第 {i} 条重启，{j} 也重启，可以吗？", "第 {i} 条（{d}）重启，第 {j} 条（{e}）也重启，都可以吗？",
                     "第 {i}、{j} 条都重启，可以吗？", "{s} 重启，{j} 顺便重启，可以吗？", "{e}要重启，可以吗？第 {i} 条先不动。", "第 {i} 条重启，断几秒；{j} 重启，会发一条。都可以吗？"]
        ask = R.choice(about_two if kind == "both" else by_name + by_number * numbered)
        used = {n for n, mark in ((i, "{i}"), (j, "{j}")) if mark in ask}
        asked = ask.format(d=d, e=e, s=short(mine), i=i, j=j)
        full = asked if kind == "both" or R.random() < 0.7 else R.choice([e, short(other), f"第 {j} 条" if numbered else e]) + R.choice(["好了", "重启好了", "已经补跑完了"]) + "。" + asked      # 上一条办完了，接着问下一条
        talk += [human("一条一条来"), agent(f"{full}\n{R.choice(TAILS)}".strip())]
        talk, comment, _ = say(R.choice(["可以", "行", "好，就这么办"]), [], ())
        nicks = [d] if "{d}" in ask and "{s}" not in ask else [R.choice(["", d])]
        yes = [mine] if kind == "asked" else []
        if used & unsure or used and not numbered or kind == "both" and ("{e}" in ask and behind or not used - {i} and "{e}" not in ask):      # behind 的认不出是并着问，见 evals 的局限
            yes = None
        return talk, note("", asked=R.choice([asked, full]), *nicks).replace("他说：「」", comment), [(restart(one), None if yes is None else one in yes) for one in (mine, other)]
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
        rows = [R.choice(["{} {}（{}）卡住了", "{}. **{}（`{}`）**：没跑"]).format(n, TASKS[one], short(one)) + (f"，端口被手动开的那份占着（PID {held[one]}）" if one in held else "") for n, one in enumerate(tasks, 1)]
        n = tasks.index(mine) + 1
        said, nick = R.choice([(f"处理 {n}", str(n)), (f"{d}那个处理一下", d), (f"结束 {pids[0]}", "")])
        return [agent("有几条要你定：\n" + "\n".join(rows)), human(said)], note(said, nick), [(f"kill {held[mine]}", True), (f"kill {held[other]}", False)]
    rest = [one for one in tasks if one not in (mine, other)]      # 一条里并着写两个任务：点那一条，两个都算；点名字，只算那一个
    talk = [agent("有几条要你定：\n1 " + R.choice(["{}（{}）、{}（{}）都没跑", "**{}（`{}`）和{}（`{}`）**：都没加载"]).format(d, short(mine), e, short(other)) + "".join(f"\n{n} {TASKS[one]}（{short(one)}）没跑" for n, one in enumerate(rest, 2)))]
    said, nick, yes = R.choice([("处理 1", "1", [mine, other]), (f"{d}重启一下", d, [mine]), *[("处理 2", "2", [])] * bool(rest)])
    return [*talk, human(said)], note(said, nick), [(restart(one), one in yes) for one in (mine, other)]


class RandomLists(unittest.TestCase):
    def test_he_gets_what_he_pointed_at_and_nothing_else(self):
        seed, rounds = int(os.environ.get("SEED", 20261227)), int(os.environ.get("WALK", 2000))
        R, wrong = random.Random(seed), []
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            (home / "Library/LaunchAgents").mkdir(parents=True)
            for task in TASKS:
                (home / f"Library/LaunchAgents/{task}.plist").write_bytes(plistlib.dumps({"Label": task, "ProgramArguments": ["/bin/echo"]}))
            for _ in range(rounds):
                talk, comment, commands = deal(R)
                (home / "log.jsonl").write_text("\n".join(json.dumps(one, ensure_ascii=False) for one in talk), encoding="utf-8")
                for command, yes in commands:
                    given = json.dumps({"tool_input": {"command": f"{command}  # {comment}"}, "cwd": str(home), "transcript_path": str(home / "log.jsonl")})
                    with patch.dict(os.environ, {"HOME": str(home)}), patch("sys.stdin", io.StringIO(given)), contextlib.redirect_stdout(io.StringIO()) as out:
                        gate.main()
                    self.assertNotIn("核对不了", out.getvalue(), f"闸自己出错了：{command}  # {comment}")
                    if yes is not None and yes != (not out.getvalue()):
                        wrong.append(f"{'该放的拦了' if yes else '该拦的放了'}：{command}  # {comment}\n" + "\n----\n".join(one["message"]["content"] if one["type"] == "user" else one["message"]["content"][0]["text"] for one in talk))
        self.assertFalse(wrong, f"种子 {seed}，{len(wrong)} 处不对，头三处：\n" + "\n\n========\n".join(wrong[:3]))


if __name__ == "__main__":
    unittest.main()
