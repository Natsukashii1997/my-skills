#!/usr/bin/env python3
"""造一套合成的会话样例，给单元测试和 evals 盲测用。内容全是编的，没有真实会话。

用法：python3 make_fixtures.py <目录>
      python3 make_fixtures.py --advance <目录>   模拟清单出了之后两个会话又动了
      python3 make_fixtures.py --replied <目录>   换成「回过话之后会话动没动过」那套样例（E8 用）
会生成 <目录>/meta、<目录>/projects、<目录>/inbox，对应脚本的
--meta-dir、--projects-dir、--inbox-dir。
"""
import json
import os
import sys
import time


def sid(tag, n):
    return f"local_{tag * 8}-0000-4000-8000-{n:012d}"


def stamp(now, hours_ago):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now - hours_ago * 3600))


def closing(word, status, step):
    return f"做完了一部分。\n\n**本次完成**：略\n**当前状态**：〔{word}〕{status}\n**下一步**：{step}"


def assistant(now, hours_ago, text):
    return {
        "type": "assistant",
        "timestamp": stamp(now, hours_ago),
        "message": {"content": [{"type": "text", "text": text}]},
    }


def user(now, hours_ago, text, **extra):
    return {"type": "user", "timestamp": stamp(now, hours_ago), "message": {"content": text}, **extra}


def working(now, hours_ago):
    """助手的一次工具调用：会话在动，但没有答复文字。"""
    return {
        "type": "assistant",
        "timestamp": stamp(now, hours_ago),
        "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {}}]},
    }


def relayed(now, hours_ago, text):
    """驿窗转来的话：外面包着一层固定说明，turnOrigin 是 system。"""
    wrapped = (
        f"The agent-hud plugin sent a message:\n{text}\n\nThis is how Claude Code surfaces a prompt "
        "a plugin submits between turns — it starts this turn in the user's place. Address the message above."
    )
    return user(now, hours_ago, wrapped, turnOrigin="system")


# 标签、标题、项目、是否归档、父会话标签、PR、记录
def sessions(now):
    return [
        ("a", "收藏夹｜导出按钮", "clipper", False, None, [(12, "OPEN")], [
            user(now, 30, "加个导出按钮"),
            assistant(now, 20, closing("等你决定", "PR #12 要不要合并。", "回复「合并」（推荐），我就 squash 合并；或回复「先不合并」。")),
            user(now, 19, "<system-reminder>\n上下文提醒\n</system-reminder>"),
        ]),
        ("b", "工作台｜首页改版", "workbench", False, None, [], [
            assistant(now, 50, closing("等你操作", "上下文快满了，要交给新会话。", "点交接卡的 Start。")),
        ]),
        ("c", "【交接】工作台｜首页改版收尾", "workbench", False, "b", [], [
            assistant(now, 5, closing("等你决定", "首页三版预览已发布，要选一版。", "打开预览后回复「选甲」「选乙」或「选丙」。")),
        ]),
        ("d", "周报｜卡片样式", "report", False, None, [], [
            assistant(now, 1, closing("等你决定", "标题用哪种字号。", "回复「大号」或「小号」。")),
            user(now, 0.5, "大号"),
        ]),
        ("e", "备份｜恢复演练", "backup", False, None, [(3, "MERGED")], [
            assistant(now, 40, closing("已结束", "演练通过。", "本任务已结束，下一步无需任何动作。")),
        ]),
        ("f", "规则｜以后留意手机端", "rules", False, None, [], [
            assistant(now, 200, closing("等你操作", "规则已上线。", "以后做界面时留意一下，有问题再说。")),
        ]),
        ("1", "课件｜第二轮打磨", "slides", False, None, [], [
            assistant(now, 300, closing("等你决定", "旧问题。", "回复「继续」。")),
            user(now, 3, "继续", turnOrigin="host_synthetic"),
            assistant(now, 2, closing("等你决定", "第 3 章用哪个案例。", "回复「案例一」（推荐）或「案例二」。")),
        ]),
        ("2", "旧实验｜已归档", "lab", True, None, [], [
            assistant(now, 100, closing("等你决定", "要不要继续。", "回复「继续」。")),
        ]),
        ("3", "侧栏｜排序修复", "sidebar", False, None, [(7, "MERGED")], [
            assistant(now, 60, closing("等你操作", "代码已合并装机，只差实机看一眼。", "悬停侧栏看最新一条是不是在最上面，没问题回「没问题」。")),
        ]),
        ("4", "销售助手｜需求反馈汇总", "sales", False, None, [(31, "OPEN")], [
            assistant(now, 8, closing("等你决定", "两期需求反馈要不要合并并发到群里。", "回复「合并并发群」，我合并 PR #31 再把汇总发到销售群；或回复「只合并」。")),
        ]),
        ("5", "闲聊｜没有收尾", "misc", False, None, [], [
            assistant(now, 6, "好的，已经改好了。"),
        ]),
        ("7", "插件｜图标替换", "plugin", False, None, [], [
            assistant(now, 30, closing("等你决定", "图标用哪一版。", "回复「用甲」或「用乙」。")),
            user(now, 26, "用甲"),
        ]),
        ("8", "接口｜限流方案", "api", False, None, [], [
            assistant(now, 12, "先说别的会话的情况。那个会话当前状态：〔已结束〕早就做完了，下一步：无。\n\n"
                      + closing("等你决定", "限流阈值定多少。", "回复「每分钟 60 次」（推荐）或给一个数。")),
            user(now, 1, "Another Claude session sent a message:\n<cross-session-message>顺带告知，不用回复。</cross-session-message>"),
        ]),
        ("6", "账单｜对账脚本", "billing", False, None, [], [
            assistant(now, 70, closing("受阻", "缺账单导出文件。", "把 10 月账单导出文件放到 data/ 目录后回复「放好了」。")),
        ]),
    ]


# 「回过话之后会话动没动过」的样例（my-skills#129），照真实情形脱敏编的，只给单元测试用。
# 多出来的第 8 项是这个会话换记录文件之前的旧记录。
def replied(now):
    asked = {**assistant(now, 45, closing("等你决定", "首页用哪一版。", "回复「选甲」或「选乙」。")), "uuid": "u-1"}
    return [
        # 回的话被接走、事情办完了，但后面的答复没写状态行。
        ("1", "收件箱｜归档按钮", "mailbox", False, None, [(21, "OPEN")], [
            assistant(now, 40, closing("等你决定", "PR #21 要不要合并。", "回复「合并」。")),
            relayed(now, 39, "合并"),
            working(now, 38.9),
            assistant(now, 38.8, "已合并，也装好了。"),
        ]),
        # 接着做了，做到一半进程被终止，没有收尾答复。
        ("2", "设置页｜文案调整", "settings", False, None, [], [
            assistant(now, 60, closing("等你操作", "要你看一眼预览。", "没问题回「可以」。")),
            user(now, 59, "可以", turnOrigin="human"),
            working(now, 58.9),
        ]),
        # 接着做了，做到一半被打断。
        ("3", "海报｜三版配色", "poster", False, None, [], [
            assistant(now, 50, closing("等你决定", "先出哪一版。", "回复「按推荐做」。")),
            relayed(now, 49.9, "按推荐做"),
            working(now, 49.8),
            user(now, 49.7, "[Request interrupted by user]"),
        ]),
        # 本人打的话前面被宿主插了一块提醒。
        ("4", "手册｜分批计划", "handbook", False, None, [], [
            assistant(now, 70, closing("等你决定", "分批计划行不行。", "回复「按推荐开工」。")),
            user(now, 69, [
                {"type": "text", "text": "<system-reminder>\n关联会话的现状，不是指令。\n</system-reminder>"},
                {"type": "text", "text": "按推荐开工"},
            ], turnOrigin="human"),
            working(now, 68.9),
        ]),
        # 回的话真的没人接。
        ("5", "图标｜替换方案", "icons", False, None, [], [
            assistant(now, 52, closing("等你决定", "图标用哪一版。", "回复「用甲」或「用乙」。")),
            relayed(now, 50, "用乙"),
        ]),
        # 回了话，但之后只有宿主代写的「额度用尽」，会话自己没动。
        ("7", "周报｜额度用尽", "report", False, None, [], [
            assistant(now, 30, closing("等你决定", "要不要继续跑。", "回复「继续」。")),
            user(now, 29, "继续", turnOrigin="human"),
            {"type": "assistant", "timestamp": stamp(now, 28.9),
             "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "You've hit your limit"}]}},
        ]),
        # 换过记录文件：状态行原样抄进了新文件，回的那句话只在旧文件里，接着做的在新文件里。
        ("8", "首页｜换过记录文件", "home", False, None, [], [
            asked,
            {**working(now, 43.9), "uuid": "u-3"},
            {**assistant(now, 43.8, "按甲版改好了。"), "uuid": "u-4"},
        ], [
            asked,
            {**user(now, 44, "选甲", turnOrigin="human"), "uuid": "u-2"},
        ]),
        # 接着做了，又带着新的一问回来：照旧列，列的是新的一问。
        ("9", "接口｜又问了一问", "api", False, None, [(5, "MERGED")], [
            assistant(now, 80, closing("等你决定", "PR #5 要不要合并。", "回复「合并」。")),
            user(now, 79, "合并", turnOrigin="human"),
            working(now, 78.9),
            assistant(now, 78, closing("等你操作", "已合并，等你重新加载插件。", "重新加载后回「好了」。")),
        ]),
        # 回了话，之后只有一条只带思考的助手记录：没出答复也没调工具，不算接走。
        ("b", "相册｜只想了想", "album", False, None, [], [
            assistant(now, 33, closing("等你决定", "封面用哪张。", "回复「用第一张」。")),
            user(now, 32, "用第一张", turnOrigin="human"),
            {"type": "assistant", "timestamp": stamp(now, 31.9),
             "message": {"content": [{"type": "thinking", "thinking": "先看看封面……"},
                                     {"type": "redacted_thinking", "data": "xx"}]}},
        ]),
        # 回了话，之后只有一条内容为空的助手记录。
        ("c", "日历｜空记录", "calendar", False, None, [], [
            assistant(now, 34, closing("等你操作", "要你看一眼日程。", "没问题回「可以」。")),
            user(now, 33, "可以", turnOrigin="human"),
            {"type": "assistant", "timestamp": stamp(now, 32.9), "message": {"content": [{"type": "text", "text": "  "}]}},
        ]),
        # 本人回了话，之后连着来了三条别的会话的消息：本人那句不能被挤掉。
        ("d", "订单｜之后来了几条转话", "orders", False, None, [], [
            assistant(now, 36, closing("等你决定", "退款按哪种算。", "回复「按甲」。")),
            user(now, 35, "按甲", turnOrigin="human"),
            user(now, 34.9, "Another Claude session sent a message: 进度一"),
            user(now, 34.8, "Another Claude session sent a message: 进度二"),
            user(now, 34.7, "Another Claude session sent a message: 进度三"),
        ]),
        # 刚回的话，会话正在做：还是算「你已回复、还在做」。
        ("a", "备份｜刚回的话", "backup", False, None, [], [
            assistant(now, 1.5, closing("等你操作", "要你确认备份位置。", "没问题回「可以」。")),
            user(now, 1, "可以", turnOrigin="human"),
            working(now, 0.9),
        ]),
    ]


def calling(now, hours_ago, name, call_id, **given):
    """助手的一次工具调用，带编号，好和后面的 tool_result 对上。"""
    return {
        "type": "assistant",
        "timestamp": stamp(now, hours_ago),
        "message": {"content": [{"type": "tool_use", "id": call_id, "name": name, "input": given}]},
    }


def result(now, hours_ago, call_id, **extra):
    return {
        "type": "user",
        "timestamp": stamp(now, hours_ago),
        "message": {"content": [{"type": "tool_result", "tool_use_id": call_id, "content": "略", **extra}]},
    }


# 「回过话之后，会话又问了一问」和「驿窗送来的不是他的话」的样例（my-skills#129 第 2 轮审查），全是编的，只给单元测试用。
def reasked(now):
    def ask(hours_ago, call_id, question):
        return calling(now, hours_ago, "AskUserQuestion", call_id, questions=[{
            "question": question, "header": "选一个", "options": [{"label": "甲"}, {"label": "乙"}]}])

    def wrap(hours_ago, call_id, **given):
        return calling(now, hours_ago, "mcp__ccd_turn__wrap_up", call_id, **given)

    first = closing("等你决定", "先做哪一块。", "回复「按推荐」。")
    return [
        # 回了话，会话接着弹出选择题，还没人答。
        ("1", "日报｜弹了选择题", "daily", False, None, [], [
            assistant(now, 50, first),
            relayed(now, 49, "按推荐"),
            ask(48.9, "q1", "日报几点发？"),
        ]),
        # 同上，但中间干过活，提问的同一批里还有别的工具在跑。
        ("2", "周会｜边做边问", "weekly", False, None, [], [
            assistant(now, 50, first),
            user(now, 49, "按推荐", turnOrigin="human"),
            calling(now, 48.9, "Bash", "b1", description="看日程"),
            result(now, 48.8, "b1"),
            ask(48.7, "q2", "周会放哪天？"),
            calling(now, 48.7, "Bash", "b2", description="查会议室"),
            result(now, 48.6, "b2"),
        ]),
        # 选择题答了，会话又接着做：接走了。
        ("3", "相册｜选择题答过了", "photos", False, None, [], [
            assistant(now, 50, first),
            user(now, 49, "按推荐", turnOrigin="human"),
            ask(48.9, "q3", "封面用哪张？"),
            result(now, 48, "q3"),
            assistant(now, 47.9, "封面换好了。\n\n也同步到了相册首页。"),
        ]),
        # 收尾框里带着一问，答复没写状态行。
        ("4", "仓库｜收尾框带一问", "stock", False, None, [], [
            assistant(now, 50, first),
            user(now, 49, "按推荐", turnOrigin="human"),
            wrap(48.9, "w4", summary="略", ask="盘点表要不要归档？"),
            result(now, 48.9, "w4"),
            assistant(now, 48.8, "盘点做完了。"),
        ]),
        # 收尾框没带问题：照旧算接着做了。
        ("5", "菜谱｜收尾框没有问题", "recipes", False, None, [], [
            assistant(now, 50, first),
            user(now, 49, "按推荐", turnOrigin="human"),
            wrap(48.9, "w5", summary="略"),
            result(now, 48.9, "w5"),
        ]),
        # 收尾框带着一问，后面写了新的状态行：照状态行列，不再另提。
        ("d", "地图｜收尾框后有状态行", "maps", False, None, [], [
            assistant(now, 50, first),
            user(now, 49, "按推荐", turnOrigin="human"),
            wrap(48.9, "wd", summary="略", ask="底图用哪套？"),
            result(now, 48.9, "wd"),
            assistant(now, 48.8, closing("等你决定", "底图用哪套。", "回复「浅色」或「深色」。")),
        ]),
        # 没点选择题，直接打字回了，会话接着做。
        ("7", "天气｜打字回了选择题", "weather", False, None, [], [
            assistant(now, 50, first),
            user(now, 49, "按推荐", turnOrigin="human"),
            ask(48.9, "q7", "用哪个城市？"),
            user(now, 48, "上海", turnOrigin="human"),
            calling(now, 47.9, "Bash", "b7", description="换成上海"),
        ]),
        # 刚回的话（2 小时内），但会话已经又问了一问：它不在做，在等他。
        ("8", "提醒｜刚回又被问", "remind", False, None, [], [
            assistant(now, 1.5, first),
            user(now, 1, "按推荐", turnOrigin="human"),
            ask(0.9, "q8", "提前几分钟提醒？"),
        ]),
        # 选择题被关掉（结果是出错），会话之后没动：不算接走。
        ("9", "字体｜选择题被关掉", "fonts", False, None, [], [
            assistant(now, 50, first),
            user(now, 49, "按推荐", turnOrigin="human"),
            ask(48.9, "q9", "正文用哪种字体？"),
            result(now, 48.8, "q9", is_error=True),
        ]),
        # 之后来的全是驿窗送的：审核意见、思维评审回信、接力出错、别的 agent 的话，没有一句是他打的。
        ("a", "发票｜只收到驿窗转话", "invoice", False, None, [], [
            assistant(now, 50, first),
            relayed(now, 49, "ChatGPT 对「发票｜第 1 轮」的审核意见：\n需要返修。"),
            working(now, 48.9),
            relayed(now, 48, "驿窗接力「发票｜第 2 轮」出错：页面没打开。"),
            relayed(now, 47, "[Agent HUD · 来自 Codex] 进度同步。"),
        ]),
        # 他回了话，之后来了一条驿窗转话：他那句还在，会话没动。
        ("b", "合同｜回话后来了审核意见", "contract", False, None, [], [
            assistant(now, 50, first),
            user(now, 49, "按推荐", turnOrigin="human"),
            relayed(now, 48, "ChatGPT 对「合同｜第 1 轮」的审核意见：\n通过。"),
        ]),
        # 他自己打的字提到驿窗，不带外壳：还是他的话。
        ("c", "手表｜自己打的字", "watch", False, None, [], [
            assistant(now, 50, first),
            user(now, 49, "ChatGPT 对「手表」的意见你看着办", turnOrigin="human"),
        ]),
    ]


def build(root, now=None, cases=None):
    now = now or time.time()
    meta = os.path.join(root, "meta", "workspace")
    projects = os.path.join(root, "projects")
    inbox = os.path.join(root, "inbox")
    for path in (meta, inbox):
        os.makedirs(path, exist_ok=True)
    order = {}
    for index, (tag, title, project, archived, parent, prs, log, *older) in enumerate(cases or sessions(now), 1):
        order[tag] = index
        session_id = sid(tag, index)
        cli = f"cli-{tag * 4}"
        record = {
            "sessionId": session_id,
            "cliSessionId": cli,
            "title": title,
            "cwd": f"/work/{project}",
            "isArchived": archived,
            "prs": [{"prNumber": number, "state": state} for number, state in prs],
        }
        if parent:
            record["spawnedFrom"] = {"sessionId": sid(parent, order[parent])}
        files = [(cli, log)]
        if older:
            record["priorCliSessionIds"] = [cli + "-old"]
            files.append((cli + "-old", older[0]))
        with open(os.path.join(meta, session_id + ".json"), "w") as handle:
            json.dump(record, handle, ensure_ascii=False)
        folder = os.path.join(projects, f"-work-{project}")
        os.makedirs(folder, exist_ok=True)
        for name, entries in files:
            path = os.path.join(folder, name + ".jsonl")
            with open(path, "w") as handle:
                for entry in entries:
                    handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
            os.utime(path, (now - 3600, now - 3600))
    # 上一份清单里列过「账单」那个会话；「规则」那个在忽略名单里，状态没变。
    with open(os.path.join(inbox, "拍板清单-2026-01-01.md"), "w") as handle:
        handle.write(f"# 拍板清单\n\n- B1 放账单导出文件。账单｜对账脚本 `{sid('6', 14)}`\n")
    ignored = [{"id": sid("f", 6), "title": "规则｜以后留意手机端", "statusAt": stamp(now, 200),
                "addedOn": "2026-01-01", "by": "合成样例"},
               {"id": sid("1", 7), "title": "课件｜第二轮打磨", "statusAt": stamp(now, 300),
                "addedOn": "2026-01-01", "by": "合成样例"}]
    with open(os.path.join(inbox, "ignore.json"), "w") as handle:
        json.dump({"version": 1, "items": ignored}, handle, ensure_ascii=False, indent=1)
    return {"meta": os.path.join(root, "meta"), "projects": projects, "inbox": inbox}


def advance(root, now=None):
    """模拟清单出了之后会话又动了：a 出了新状态，c 收到了回复。"""
    now = now or time.time()
    moves = {
        ("clipper", "a"): assistant(now, 0, closing(
            "等你操作", "PR #12 已合并，等你重新加载浏览器插件。", "在扩展程序页重新加载插件，好了回「好了」。")),
        ("workbench", "c"): user(now, 0, "选乙"),
    }
    for (project, tag), entry in moves.items():
        path = os.path.join(root, "projects", f"-work-{project}", f"cli-{tag * 4}.jsonl")
        with open(path, "a") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--advance":
        advance(sys.argv[2])
        raise SystemExit(print("已模拟：两个会话在清单出了之后又动了") or 0)
    if len(sys.argv) == 3 and sys.argv[1] == "--replied":
        stamp_now = time.time()
        made = build(sys.argv[2], stamp_now, replied(stamp_now))
    elif len(sys.argv) != 2:
        raise SystemExit(__doc__)
    else:
        made = build(sys.argv[1])
    print(f"--meta-dir {made['meta']} --projects-dir {made['projects']} --inbox-dir {made['inbox']}")
