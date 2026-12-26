"""工作单这条路：collect 出工作单，list 查完才出清单，relay 复核完才给消息，readback 记回清单。只用合成样例。"""
import contextlib
import glob
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import decision_inbox as inbox  # noqa: E402
import make_fixtures  # noqa: E402
from test_decision_inbox import run  # noqa: E402

ALL = ("--bulk", "A1", "A2", "A3", "C1", "F1")  # 他回「都按推荐」
LOOKED = ("--checked", "D1=PR #31 开着")


def read(path):
    with open(path) as handle:
        return handle.read()


def answers():
    """样例 8 个候选的一份填对了的答案，各条测试在它上面改坏一处。

    编号按停下的时间排：A1 课件(1)、A2 工作台(c)、A3 接口(8)、A4 收藏夹(a，前提未核)、
    B1 插件(7)、C1 侧栏(3)、D1 销售助手(4)、F1 账单(6)。
    """
    unseen = "代价不明，要先看两个案例"
    return {
        "1": dict(组="A", 要定什么="第 3 章用哪个案例", 推荐="案例一", 依据="会话自己推荐，我没看过两个案例",
                  风险="低：之后还能换", 回这句话="案例一", 不在内="别的章节不改",
                  选项=[{"名": "案例一", "代价": unseen}, {"名": "案例二", "代价": unseen}]),
        "c": dict(组="A", 要定什么="首页改版选哪一版", 推荐="选甲，先看预览再定", 依据="甲改动最小，三版我都没看过",
                  风险="低：选错了还能换", 回这句话="选甲",
                  选项=[{"名": f"选{name}", "代价": "代价不明，要先看预览"} for name in "甲乙丙"]),
        "8": dict(组="A", 要定什么="限流阈值定多少", 推荐="每分钟 60 次", 依据="会话自己推荐",
                  风险="低：改配置就能调回来", 回这句话="每分钟 60 次", 之后的消息="别的会话问进度，不改这一问"),
        "a": dict(组="A", 要定什么="PR #12（导出按钮）要不要合并", 推荐="合并", 依据="会话自己推荐，PR 还开着",
                  风险="低：合错了能退回", 回这句话="合并", 前提未核="查不到 CI 和审查结论"),
        "7": dict(组="B", 要定什么="插件图标用哪一版"),
        "6": dict(组="F", 依据="停了很久的路标，通读过"),
        "3": dict(组="C", 看到什么="通过：最新一条在最上面", 依据="12-26 10:20 悬停侧栏看的，截图在证据目录"),
        "4": dict(组="D", 要定什么="两期需求反馈合并后要不要发到销售群", 推荐="只合并", 风险="中：发出去的消息撤不回来",
                  选项=[{"名": "合并并发群", "代价": "群里的人马上看到"}, {"名": "只合并", "代价": "销售晚点才知道"}]),
    }


class Flow(unittest.TestCase):
    """一套样例走到底；换样例的子类改 cases()。"""

    def cases(self):
        return make_fixtures.sessions(self.now)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.now = tmp.name, time.time()
        made = self.cases()
        self.dirs = make_fixtures.build(self.root, self.now, made)
        self.ids = {case[0]: make_fixtures.sid(case[0], n) for n, case in enumerate(made, 1)}
        self.logs = {case[0]: os.path.join(self.dirs["projects"], f"-work-{case[2]}", f"cli-{case[0] * 4}.jsonl")
                     for case in made}
        self.path = os.path.join(self.root, "a run", "工作单.json")
        _, self.collected = run(self.dirs, "collect", "--out", os.path.dirname(self.path))
        self.blank = self.load()

    def load(self):
        return json.loads(read(self.path))

    def store(self, sheet):
        with open(self.path, "w") as handle:
            json.dump(sheet, handle, ensure_ascii=False, indent=1)

    def fill(self, *changes):
        """从空白工作单填起，后面的盖过前面的。"""
        sheet = json.loads(json.dumps(self.blank))
        for entry in sheet["条目"]:
            for change in changes:
                entry.update(change.get(entry["id"][6], {}))
        self.store(sheet)

    def files(self):
        """工作单、清单、忽略名单现在的内容：被拒绝的命令一个字都不许动。"""
        return {path: read(path) for path in glob.glob(os.path.join(self.dirs["inbox"], "*.*")) + [self.path]}

    def rejects(self, change, *words):
        """list 该拦的：退出码 1，说得出哪条、缺什么，什么都没写。"""
        self.fill(answers(), change)
        before = self.files()
        code, said = run(self.dirs, "list", self.path)
        self.assertEqual(code, 1, said)
        for word in words:
            self.assertIn(word, said)
        self.assertEqual(self.files(), before)

    def accepts(self, *change):
        self.fill(answers(), *change)
        code, said = run(self.dirs, "list", self.path)
        self.assertEqual(code, 0, said)
        return said

    def archive(self):
        return read(self.load()["清单"]["文件"])

    def relay(self, told, said, *argv, code=0):
        """他说了 said，这样转：只该给 told 这几个会话消息，一个不多一个不少。返回打印的全文。"""
        got, out = run(self.dirs, "relay", self.path, "--said", said, "--from", "清存量", *argv)
        self.assertEqual((got, "".join(sorted(re.findall(r"发给 local_(.)", out)))), (code, told), out)
        return out

    def refuses(self, said, *argv):
        """relay 该整个拒绝的：退出码 2，一条消息都不给，什么都没写。"""
        before = self.files()
        out = self.relay("", said, *argv, code=2)
        self.assertEqual(self.files(), before)
        return out

    def told(self, tag, out):
        """发给这个会话的那一条消息。"""
        return out.split(f"发给 {self.ids[tag]}")[1].split("```")[1]

    def append(self, tag, entry):
        with open(self.logs[tag], "a") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


class Collect(Flow):
    def test_sheet_has_every_candidate_and_what_the_script_knows(self):
        rows = {entry["id"][6]: entry for entry in self.blank["条目"]}
        self.assertEqual("".join(rows), "1c48a736")
        self.assertEqual((rows["1"]["id"], rows["1"]["标题"], rows["1"]["项目"]), (self.ids["1"], "课件｜第二轮打磨", "slides"))
        self.assertEqual(rows["1"]["问的是"], "回复「案例一」（推荐）或「案例二」。")
        self.assertIn("第 3 章用哪个案例", rows["1"]["停在"])
        self.assertIn("回了「用甲」，之后会话没有动过", rows["7"]["提示"])
        for name in "组 并入 假等待 要定什么 推荐 依据 风险 回这句话 选项 前提未核 不在内 看到什么 下一批".split():
            self.assertFalse(rows["1"][name], name)
        head = self.blank["快照"]
        self.assertEqual((head["文件"], head["等你"]), (os.path.join(self.root, "a run", "waiting.json"), 11))
        self.assertEqual((head["筛掉"]["已交给下游会话"], head["没看"]["没写状态行"]), (1, 1))
        self.assertLessEqual(len(self.blank["说明"]), 12)

    def test_output_only_gains_the_next_command(self):
        lines = self.collected.splitlines()
        self.assertEqual((len(lines), lines[1]), (3, os.path.join(self.root, "a run", "candidates.md")))
        # 默认目录在 Application Support 下，照抄命令不能断成两截。
        self.assertEqual(shlex.split(lines[2].split("再跑 ")[1]), ["list", self.path])


class CollectReasked(Flow):
    def cases(self):
        return make_fixtures.reasked(self.now)

    def test_the_new_question_replaces_the_old_step(self):
        self.assertEqual({entry["id"][6]: entry["问的是"] for entry in self.blank["条目"]}["1"], "日报几点发？")


class ListUnadvised(Flow):
    """会话说清了自己不推荐，或没有推荐：清单可以写「不给推荐」。"""

    def cases(self):
        made, steps = make_fixtures.sessions(self.now), {"1": "回复「案例一」或「案例二」，我不推荐，你来定。", "8": "没有推荐，给一个数。"}
        return [(tag, *rest[:-1], [make_fixtures.assistant(self.now, 2, make_fixtures.closing("等你决定", "用哪个。", steps[tag]))])
                if tag in steps else (tag, *rest) for tag, *rest in made]

    def test_no_advice_may_be_written_as_none(self):
        self.accepts({tag: {"推荐": "不给推荐：它自己也没推荐", "之后的消息": ""} for tag in "18"})


class ListChecks(Flow):
    def test_exactly_one_place(self):
        self.rejects({"1": {"组": ""}}, "课件｜第二轮打磨", "恰好填一个", "零个")
        self.rejects({"1": {"假等待": "已经做完了"}}, "恰好填一个", "组、假等待")
        self.rejects({"1": {"组": "G"}}, "A～F")
        self.accepts({"1": {"组": "", "假等待": "已经做完了"}, "8": {"组": "E"}})

    def test_a_reply_that_was_not_picked_up_is_not_asked_again(self):
        """盲测 E8：他回过、会话没接走的，写成了「在本会话重说一遍，我替你转」。去哪做、发哪句由脚本写。"""
        for group in "ACD":
            with self.subTest(group):
                self.rejects({"7": {**answers()["4"], **answers()["3"], **answers()["1"], "组": group}}, "插件｜图标替换", "放 B 组")
        for change in ({"组": "B"}, {"组": "", "假等待": "已经换好了"}, {"组": "F", "依据": "不做了"}):
            with self.subTest(change=change):
                self.accepts({"7": change})
        for target in "134":        # 并进要他定的，等于又替他定一遍
            with self.subTest(target=target):
                self.rejects({"7": {"组": "", "并入": self.ids[target]}}, "插件｜图标替换", "放 B 组")
        self.accepts({"7": {"组": "", "并入": self.ids["6"]}, "6": {"组": "B", "要定什么": "放账单文件", "回这句话": "放好了"}})
        self.rejects({"7": {"要定什么": ""}}, "「要定什么」没写")
        self.assertIn("做完回「放好了」", self.accepts({"6": {"组": "B", "要定什么": "放账单文件", "回这句话": "放好了"}}))
        self.assertIn("清单上写的是：他做完了回「放好了」。", self.told("6", self.relay("6", "B2 弄好了", "--each", "B2=弄好了")))
        self.rejects({"6": {"组": "B", "要定什么": "放账单文件"}}, "「回这句话」没写")

    def test_the_words_to_send_again_are_all_there(self):
        """要他再发一次的那句，一个字都不能截。"""
        said = "用甲，不过边框要细一点，弄完先截图给我看，我点头了再合并，别的图标这一轮都先不要动，等下一轮再说"
        path = self.blank["快照"]["文件"]
        text = read(path).replace('"用甲"', json.dumps(said, ensure_ascii=False)).replace(json.dumps("用甲"), json.dumps(said))
        with open(path, "w") as handle:
            handle.write(text)
        self.assertIn(f"就在那里再发一次「{said}」。", self.accepts())

    def test_merging_needs_a_real_target(self):
        for target in ("local_99999999", self.ids["8"], self.ids["6"]):
            with self.subTest(target=target):
                self.rejects({"8": {"组": "", "并入": target}, "6": {"组": "", "假等待": "过期了"}}, "接口｜限流方案", "并入")
        said = self.accepts({"8": {"组": "", "并入": self.ids["1"]}})
        self.assertIn(f"[课件｜第二轮打磨](#{self.ids['1']})、[接口｜限流方案](#{self.ids['8']})", said)
        self.assertEqual([entry["编号"] for entry in self.load()["条目"] if entry["id"][6] in "18"], ["A1", "A1"])

    def test_candidates_cannot_vanish_repeat_or_appear(self):
        for change, word in (
            (lambda rows: rows.pop(), "没有这一条"),
            (lambda rows: rows.append(dict(rows[0])), "写了两遍"),
            (lambda rows: rows.append({"id": "local_99999999-0000"}), "第 9 条"),
            (lambda rows: rows.append({"id": self.ids["d"], "组": "E"}), "第 9 条"),  # 他刚回过、还在做的
            (lambda rows: rows.append("乱写"), "第 9 条"),
        ):
            self.fill(answers())
            sheet = self.load()
            change(sheet["条目"])
            self.store(sheet)
            code, said = run(self.dirs, "list", self.path)
            self.assertEqual((code, word in said), (1, True), said)

    def test_required_fields_of_each_group(self):
        for need in "1要定什么 1推荐 1依据 1风险 1回这句话 7要定什么 3看到什么 3依据 4要定什么 4推荐 4风险 6依据".split():
            with self.subTest(need=need):
                self.rejects({need[0]: {need[1:]: "  "}}, f"「{need[1:]}」没写：")
        self.rejects({"1": {"风险": ""}, "8": {"推荐": "无"}}, "有 2 处", "课件｜第二轮打磨", "接口｜限流方案")

    def test_a_bare_opening_is_not_enough(self):
        for tag, name, words in (("1", "风险", "低"), ("1", "风险", "低风险"), ("1", "风险", "还能换"), ("1", "推荐", "不给推荐"),
                                 ("1", "推荐", "拿不准："), ("3", "看到什么", "通过"), ("3", "看到什么", "最新一条在最上面")):
            with self.subTest(words=words):
                self.rejects({tag: {name: words}}, f"「{name}」写的「{words}」不够")
        self.accepts({"1": {"风险": "中风险，换了要重录", "推荐": "拿不准：两个都没看过"}, "3": {"看到什么": "没验：它要看的不是这一页"}})

    def test_what_the_session_advised_is_not_dropped(self):
        """它写了推荐、没说理由，也照它的写：写成「不给推荐」，他回「都按推荐」就管不到，得再回一遍。"""
        for tag in "18":
            with self.subTest(tag=tag):
                self.rejects({tag: {"推荐": "不给推荐：它没说理由，我没看过，先看预览"}}, "这个会话自己写了推荐", "拿不准：理由")
        self.assertIn("A1（清单没给推荐，要单独回）", self.accepts({"1": {"推荐": "拿不准：两个案例都和第 2 章重复"}}))
        self.assertIn("A2（清单没给推荐，要单独回）", self.accepts({"c": {"推荐": "不给推荐：它没说推荐哪版，先看预览"}}))
        self.accepts({"8": {**answers()["4"], "要定什么": "限流阈值定多少", "推荐": "不给推荐：没量过"}})  # D 组本来就要他单独回

    def test_every_option_has_a_cost(self):
        for options in ([{"名": "案例一", "代价": ""}], [{"名": "案例一"}], ["案例一"], "案例一、案例二", {"名": "案例一", "代价": "要重画"}):
            with self.subTest(options=options):
                self.rejects({"1": {"选项": options}}, "课件｜第二轮打磨", "「选项」")
        self.rejects({"4": {"选项": answers()["4"]["选项"][:1]}}, "至少写两个")

    def test_not_picking_the_other_is_not_a_cost(self):
        def options(cost, name="案例一", *others):
            rest = [{"名": other, "代价": "代价不明，要先看预览"} for other in others or ["案例二"]]
            return {"1": {"要定什么": "讲义放哪个案例", "选项": [{"名": name, "代价": cost}, *rest]}}

        how = "这没说代价：写选了它会丢掉什么；没看到内容写「代价不明，要先看…」"
        for cost, *names in (("不用案例二",), ("第 3 章不用案例二",), ("讲义不用案例二",), ("不选乙",), ("用不了另外两版",), ("不选其他的",),
                             ("不用别的方案",), ("不按会话的推荐走",), ("不要「案例二」了。", "案例一", "案例二（推荐）"),
                             ("不选乙和丙", "选甲", "选乙", "选丙"), ("不用模板", "不用模板", "用模板"),
                             ("不用每分钟 60 次", "给一个数", "每分钟 60 次")):
            with self.subTest(cost=cost):
                self.rejects(options(cost, *names), "有 1 处", "课件｜第二轮打磨", f"「{cost}」", how)
        # 宁可漏拦：后面带了内容的、说不清是不是废话的，都放行。
        for cost, *names in (("不用案例二，少一张对比图",), ("看不出一个人整月的排班",), ("每次都得解释为什么不用案例二",), ("用不了快捷键",),
                             ("不改就得每次手动点", "不改", "改"), ("不用模板就得自己排版", "不用模板", "用模板"),
                             ("不选会议室就只能线上开", "不选会议室", "选会议室"), ("不稳定", "尝鲜", "稳定"), ("讲义用不了", "换一个", "用")):
            with self.subTest(cost=cost):
                self.accepts(options(cost, *names))
        self.assertIn("别写「不用另一个」这种", "".join(self.blank["说明"]))

    def test_merging_and_shipping_name_the_missing_check(self):
        for words in ("合并", "装机", "发布 1.2.0", "今晚上线", "Merge"):
            with self.subTest(words=words):
                self.rejects({"8": {"回这句话": words}}, "接口｜限流方案", "前提未核", "假等待")
        # 还要发群的，不能再劝它「改填假等待，由会话自己做」。
        self.rejects({"4": {"组": "A", "依据": "会话说的", "回这句话": "合并并发群"}}, "有 1 处", "对外发消息")
        self.accepts({"a": {"组": "", "假等待": "CI 和审查都过了，会话按工程流程自己合并"}})
        self.assertIn("A4（会合并，前提未核：查不到 CI 和审查结论）", self.accepts())

    def test_a_high_or_irreversible_risk_goes_to_d(self):
        for words in ("高：换了要重录", "中：删了就撤不回", "低：旧稿找不回", "中：是不可逆的", "低：原稿不能恢复", "低：发了就收不回",
                      "中：旧稿很难恢复", "低：发出去撤回不了", "中：错过就不好挽回", "低：没法再找回"):
            with self.subTest(words=words):
                self.rejects({"1": {"风险": words}}, "有 1 处", "课件｜第二轮打磨", "整条改放 D 组")
        for words in ("中：换了要重录，十分钟", "低：不难恢复，改回去就行"):
            self.accepts({"1": {"风险": words}})

    def test_messages_that_came_later_are_spelled_out(self):
        # 盲测 E8：只写了「之后收到过几条」，没说那几条是什么、会不会改变判断。
        self.assertEqual([entry["id"][6] for entry in self.blank["条目"] if "之后的消息" in entry], ["8"])
        for place in ({}, {"组": "E"}, {"组": "", "并入": self.ids["1"]}):
            with self.subTest(place=place):
                self.rejects({"8": {**place, "之后的消息": " "}}, "有 1 处", "接口｜限流方案", "「之后的消息」没写：", "只看了最后 2 条")
        self.accepts({"8": {"组": "", "假等待": "那条消息里已经定了", "之后的消息": ""}})
        for text in (self.accepts(), self.archive()):
            self.assertIn("之后收到过 1 条别的会话的消息：别的会话问进度，不改这一问。", text)

    def test_choosing_a_version_says_look_at_the_preview_first(self):
        self.rejects({"c": {"推荐": "选甲"}}, "首页改版收尾", "先看预览")
        self.accepts({"c": {"推荐": "选甲", "依据": "会话推荐的，要先打开预览看过再定"}})

    def test_no_new_list_after_relaying(self):
        self.accepts()
        self.relay("138c", "都按推荐", *ALL)
        code, said = run(self.dirs, "list", self.path)
        self.assertEqual((code, "已经转达过" in said), (1, True), said)


class ListTaken(Flow):
    def cases(self):
        return make_fixtures.replied(self.now)

    def test_only_a_taken_session_can_be_added_back(self):
        sheet = self.load()
        for entry in sheet["条目"]:
            entry.update({"组": "E", **({"之后的消息": "都是问进度的"} if "之后的消息" in entry else {})})
        added = {"id": self.ids["2"], "组": "A", "要定什么": "按钮写哪个词", "推荐": "保存", "依据": "会话自己推荐",
                 "风险": "低：能改回来", "回这句话": "用保存"}
        for question, expected in (("", 1), ("按钮写「保存」还是「确定」", 0)):
            self.store({**sheet, "条目": sheet["条目"] + [{**added, "问的是": question}]})
            code, said = run(self.dirs, "list", self.path)
            self.assertEqual(code, expected, said)
            self.assertIn("设置页｜文案调整", said)
        self.assertRegex(self.archive(), "- E.*订单｜之后来了几条转话.*之后收到过 3 条别的会话的消息.*：都是问进度的。")
        self.assertIn("这一问：按钮写「保存」还是「确定」。", self.relay("2", "A1 用保存", "--each", "A1=用保存"))

    def test_both_notes_say_half_done_ones_stay_off(self):
        # 盲测 E8：回过话、做到一半被打断的，被当成还在等他补进了 B 组。两处说明要是同一个口径。
        taken = read(os.path.join(os.path.dirname(self.path), "candidates.md")).split("## 你已回复、会话已接着做的")[1]
        for text in (taken, self.blank["说明"][-1]):
            self.assertRegex(text, "确实又问了新的一问、还没人答，才.*补.*只是做到一半停住，或被.打断的，不进清单.*提一句")


class HardList(Flow):
    def test_each_kind_is_kept_out_of_the_batch(self):
        for kind, words in (("删数据", "删掉旧库里的记录"), ("停服", "先把网关服务停掉"), ("花钱", "续费一年"),
                            ("对外发消息", "发到销售群"), ("对外发消息", "写进飞书文档"), ("密钥", "换一个新的 API Key"),
                            ("转公开", "把仓库设成 PUBLIC"), ("业务数据", "改线上数据"), ("已定内容", "改全局规则")):
            for name in ("要定什么", "推荐", "回这句话"):
                with self.subTest(words=words, name=name):
                    self.rejects({"8": {name: words}}, "接口｜限流方案", kind, "D 组")

    def test_saying_it_another_way_is_still_caught(self):
        for kind, words, risk in (("删数据", "旧文件要不要清一下", "高：清了找不回来"), ("删数据", "把旧缓存清掉", "低：能撤"),
                                  ("对外发消息", "推给客户群", "低：能撤"), ("对外发消息", "推到销售大群", "低：能撤"), ("对外发消息", "推给销售同事", "低：能撤"),
                                  ("删数据", "清除旧缓存", "低：能撤"), ("删数据", "移除旧账号", "低：能撤"), ("删数据", "直接覆盖原来那份", "低：能撤"),
                                  ("对外发消息", "群发一遍", "低：能撤"), ("对外发消息", "推送给老客户", "低：能撤"), ("对外发消息", "推给 5 个人", "低：能撤"),
                                  ("转公开", "开放给所有人", "低：能撤"), ("转公开", "对外开放预约入口", "低：能撤"),
                                  ("转公开", "改成对外可见", "低：能撤"), ("转公开", "公布结果", "低：能撤")):
            with self.subTest(words=words):
                self.rejects({"8": {"要定什么": words, "风险": risk}}, "接口｜限流方案", kind, "D 组")

    def test_everyday_questions_go_through(self):
        for words in ("标题用哪种字号", "开发时先做哪一块", "停在第几步合适", "封面用哪张", "清一下思路再写", "看清掉了哪几帧",
                      "推给下一版做", "推给我看", "推给 Codex 审一遍", "推到下周再拉群", "方法开放给子类用", "接口开放给另外一个模块", "对外开放时间写几点",
                      "测试覆盖率定多少", "说明覆盖范围写多大", "推到人数统计那页"):
            with self.subTest(words=words):
                self.accepts({"8": {"要定什么": words}})

    def test_every_way_around_it_is_closed(self):
        # 写得含糊、换个组、并进别条、留到下一批、改掉问的是：认的是会话自己问的那句。
        vague = {"要定什么": "按哪个办", "推荐": "前一个", "依据": "会话说的", "回这句话": "可以", "选项": [], "看到什么": "通过：看过了"}
        for change in ({"组": "A"}, {"组": "C"}, {"组": "F"}, {"组": "", "并入": self.ids["1"]}, {"组": "", "下一批": "是"},
                       {"组": "F", "问的是": "随便问问"}):
            with self.subTest(change=change):
                self.rejects({"4": {**vague, **change}}, "销售助手｜需求反馈汇总", "对外发消息")

    def test_a_written_reason_lets_it_through_and_shows(self):
        reason = "只定阈值，不发消息"
        for text in (self.accepts({"8": {"要定什么": "先不发群，阈值定多少", "没碰硬清单": reason}}), self.archive()):
            self.assertIn(f"没碰硬清单：{reason}", text)
            self.assertIn("A3（有硬清单上的词，要单独回）", text)  # 放得过，但他得单独看一眼


class StatusLine(Flow):
    def cases(self):
        asked = make_fixtures.closing("等你决定", "要不要删掉线上旧库。", "回复「可以」。")
        return [("1", "网站｜旧库", "site", False, None, [], [make_fixtures.assistant(self.now, 5, asked)])]

    def test_what_only_the_status_line_says_counts_too(self):
        # 转给它的话引的是状态行加下一步，硬清单也得查这两样。
        self.rejects({"1": {"要定什么": "按会话推荐的办", "推荐": "可以", "回这句话": "可以", "选项": []}}, "网站｜旧库", "删数据：「删」")


class Crowd(Flow):
    def cases(self):
        closing = make_fixtures.closing
        return [(tag, f"小事｜第 {n:02} 件", "small", False, None, [],
                 [make_fixtures.assistant(self.now, n, closing("等你决定", f"第 {n} 件怎么办。", "回复「照旧」。"))])
                for n, tag in enumerate("123456789abcde", 1)]

    def plan(self, later):
        now = dict(组="A", 要定什么="照不照旧", 推荐="照旧", 依据="会话推荐", 风险="低：能撤回", 回这句话="照旧", 选项=[])
        return {tag: dict(组="", 下一批="是", 选项=[]) if tag in later else now for tag in self.ids}

    def test_twelve_at_most_and_the_oldest_wait(self):
        self.rejects(self.plan(""), "14 条", "小事｜第 13 件、小事｜第 14 件", "下一批")
        self.rejects(self.plan("cde"), "没满 12 条")
        for text in (self.accepts(self.plan("de")), self.archive()):
            self.assertIn("留到下一批 2 个：小事｜第 13 件、小事｜第 14 件。", text)

    def test_a_long_run_of_false_waits_is_only_counted_in_chat(self):
        """假等待一多，光名单就占满一屏，他还没看到第一问。清单文件里照旧逐个写。"""
        fake = lambda tags: {**self.plan("de"), **{tag: dict(组="", 下一批="", 假等待="已经办完", 选项=[]) for tag in tags}}
        for tags, short in (("12345", False), ("123456", True)):
            with self.subTest(tags):
                plan = {**fake(tags), **{tag: self.plan("")[tag] for tag in "de"}}
                said = self.accepts(plan)
                self.assertEqual("没放进清单的 6 个：名单和原因写在清单文件里。" in said, short, said[:300])
                self.assertEqual("小事｜第 01 件" in said, not short)
                self.assertIn("小事｜第 01 件", self.archive())


class ListWrites(Flow):
    SCOPE = ("回「都按推荐」管到：A1、A2、A3 按表里那句话转达，C1 转达代验结果，F1 记忽略。"
             "不管：A4（前提未核，要单独回）、B1（要亲手做）、D1（要单独回）。")

    def test_archive_is_private_numbered_and_recognised_next_time(self):
        self.accepts()
        self.accepts()
        names = [os.path.join(self.dirs["inbox"], f"拍板清单-{time.strftime('%F')}{tail}.md") for tail in ("", "-2")]
        self.assertEqual([os.stat(name).st_mode & 0o777 for name in names], [0o600, 0o600])
        self.assertEqual(self.load()["清单"]["文件"], names[1])
        self.assertEqual(" ".join(entry["id"][6] + entry["编号"] for entry in self.load()["条目"]),
                         "1A1 cA2 4D1 8A3 aA4 7B1 3C1 6F1")
        self.assertEqual(inbox.listed_before(self.dirs["inbox"]),
                         (os.path.basename(names[1]), {self.ids[tag][6:14] for tag in "1c48a736"}))

    def test_the_newest_list_goes_by_its_name(self):
        """转达和回读会往旧清单里添字，修改时间比新的还晚。"""
        for n, name in enumerate(("2026-12-25-10", "2026-12-25-9", "2026-12-25", "2026-12-24-30")):
            path = os.path.join(self.dirs["inbox"], f"拍板清单-{name}.md")
            with open(path, "w") as handle:
                handle.write(f"local_{n}{'0' * 7}")
            os.utime(path, (self.now + n, self.now + n))
        self.assertEqual(inbox.listed_before(self.dirs["inbox"]), ("拍板清单-2026-12-25-10.md", {"00000000"}))

    def test_archive_follows_the_format(self):
        self.accepts({"8": {"组": "", "假等待": "等的是后台任务"}, "c": {"推荐": "拿不准：三版我都没看过，建议先看预览"}})
        text = self.archive()
        for words in (
            f"# 拍板清单 · {time.strftime('%F')}\n",
            "扫 14 天内未归档的 Claude 桌面会话 13 个，其中 11 个停在「等你」。脚本筛掉 3 个（已交给下游会话 1、",
            f"没放进清单的 1 个：接口｜限流方案 `{self.ids['8']}`（等的是后台任务）",
            "| 编号 | 要定什么 | 推荐和依据 | 风险 | 你回这句话 | 会话 |",
            "| A1 | 第 3 章用哪个案例 | 推荐：案例一。依据：会话自己推荐，我没看过两个案例。案例一：代价不明，要先看两个案例；",
            f"| 低：之后还能换 | 「案例一」 | 课件｜第二轮打磨 `{self.ids['1']}` |",
            "| 拿不准：三版我都没看过，建议先看预览。", "「选甲」（单独回，不在「都按推荐」内）",
            "「合并」（单独回，不在「都按推荐」内）",
            "- B1 插件图标用哪一版：去那个会话看一眼，没接走就在那里再发一次「用甲」。",
            "你回「转达代验结果」，我把下面每条原样发给对应会话；末尾写了「不管」的，要你单独回。",
            "- C1 通过：最新一条在最上面。依据：12-26 10:20",
            "- D1 两期需求反馈合并后要不要发到销售群。推荐：只合并。",
            "风险：中：发出去的消息撤不回来。可回：合并并发群：群里的人马上看到；只合并：销售晚点才知道。",
            f"- F1 账单｜对账脚本 `{self.ids['6']}`｜停在：把 10 月账单导出文件",
            "## 批量答复范围",
        ):
            self.assertIn(words, text)

    def test_the_chat_version_and_what_a_bulk_reply_covers(self):
        said = self.accepts()
        counts = ("脚本筛掉 3 个（已交给下游会话 1、你已回复还在做 1、在忽略名单里 1）。我判为假等待、没放进清单的 0 个。"
                  "没看的：已归档 1、没写状态行 1。剩 8 个：今天要你回 6 条，要你动手 1 件，留到下一批 0 个。")
        self.assertTrue(said.startswith("11 个会话停在「等你」。" + counts), said)
        self.assertIn(counts, self.archive())
        self.assertIn(f"没放进清单的 1 个：[接口｜限流方案](#{self.ids['8']})（等的是后台任务）。",
                      self.accepts({"8": {"组": "", "假等待": "等的是后台任务"}}))
        said = self.accepts()
        self.assertIn(f"| A1 | [课件｜第二轮打磨](#{self.ids['1']})：第 3 章用哪个案例 |", said)
        self.assertLess(said.index("## D 组"), said.index("## B 组"))
        self.assertIn("逐条写在清单文件里）1 个", said)
        self.assertNotIn("账单｜对账脚本", said)
        self.assertIn(self.SCOPE, said)
        self.assertIn(self.SCOPE, self.archive())
        self.assertIn("停下等他回；他回之前不给任何会话发消息", said)
        self.assertIn(f"「都按推荐」就是 {' '.join(ALL)}", said)
        self.assertIn("单独点到编号的不放进 --bulk", said)


class Relay(Flow):
    def setUp(self):
        super().setUp()
        self.accepts()

    def test_only_the_list_he_saw(self):
        self.fill(answers())
        self.assertIn("先跑 list", self.refuses("都按推荐", *ALL))
        self.accepts()
        sheet = self.load()
        sheet["条目"][0]["回这句话"] = "案例二"
        self.store(sheet)
        self.assertIn("又改过", self.refuses("都按推荐", *ALL))

    def test_bulk_carries_a_c_f_and_nothing_else(self):
        self.assertEqual(self.relay("138c", "都按推荐", *ALL).splitlines()[0],
                         "范围：转达 A1、A2、A3、C1；记忽略 F1；不动 A4（前提未核，要单独回）、B1（要亲手做）、D1（要单独回）。")

    def test_bulk_takes_only_the_numbers_written_down(self):
        # 清单教他回「F 组记忽略」：光写 --bulk 要是等于全部，A 组的推荐也会跟着转出去。
        with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()):
            self.relay("", "F 组记忽略", "--bulk")
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("A2（这次没选）", self.relay("18", "都按推荐", "--bulk", "A1", "a 3"))

    def test_the_ones_asked_alone_never_go_in_bulk(self):
        for code in ("D1", "d1", "Ｄ１", "D 1", "A4", "B1"):
            with self.subTest(code=code):
                self.assertIn("单独", self.refuses("都按推荐", "--bulk", "A1", code))
                self.assertIn("单独", self.refuses("D1 只合并", "--bulk", code, "--each", f"{code}=只合并"))
                self.assertIn("不跟着批量走", self.refuses("都按推荐", *ALL, "--each", f"{code}=都按推荐"))
        self.accepts({"8": {"组": "", "并入": self.ids["4"]}})  # 并进 D 的跟着 D 走
        self.relay("13c", "都按推荐", "--bulk", "A1", "A2", "C1", "F1")

    def test_what_bulk_must_leave_to_him(self):
        for change, code, why in (
            ({"1": {"推荐": "拿不准：两个都没看过"}}, "A1", "清单没给推荐"),
            *(({"8": {"要定什么": "发到销售群", "没碰硬清单": reason}}, "A3", "有硬清单上的词") for reason in ("是", "1", "。", "碰了，但只是发个群")),
            ({"a": {"组": "", "并入": self.ids["8"]}}, "A3", "前提未核"),
            ({"4": {"组": "", "并入": self.ids["1"], "没碰硬清单": "只定合不合并"}}, "A1", "有硬清单上的词"),
        ):
            with self.subTest(change=change):
                for text in (self.accepts(change), self.archive()):
                    self.assertRegex(text, f"不管：.*{code}（{why}，要单独回）")
                self.assertIn(f"不能批量带走（{why}", self.refuses("都按推荐", "--bulk", code))

    def test_a_gap_in_a_merged_one_is_shown_checked_and_passed_on(self):
        gap = "查不到 CI 和审查结论（收藏夹｜导出按钮）"
        self.assertIn(f"| A3（会合并，前提未核：{gap}） |", self.accepts({"a": {"组": "", "并入": self.ids["8"]}}))
        said = ("A3 按推荐", "--each", "A3=按推荐")
        self.assertIn("A3「收藏夹｜导出按钮」（没查现状）", self.relay("8", *said, code=4))
        out = self.relay("a", *said, "--checked", "A3=PR #12 还开着")
        self.assertIn(f"出清单时没核到的前提：{gap}。", self.told("a", out))

    def test_what_he_usually_says_goes_through(self):
        for said, told, *argv in (
            ("全部按推荐", "138c", *ALL), ("都按推荐，D1 只合并", "1348c", *ALL, "--each", "D1=只合并", *LOOKED),
            ("A1 可以，A2 用乙，其余按推荐", "138c", "--each", "A1=可以", "A2=用乙", "--bulk", "A3", "C1", "F1"),
            ("除了 D1 都按推荐", "138c", *ALL), ("除了 D1，都按推荐", "138c", *ALL), ("D1 除外，其余按推荐吧", "138c", *ALL),
            ("d1 只合并 其余按推荐", "1348c", *ALL, "--each", "D1=只合并", *LOOKED),
            ("都按推荐，但 D1 先不动", "1348c", *ALL, "--each", "D1=先不动", *LOOKED), ("都按推荐，但 D1 先不动", "138c", *ALL, "--aside", "D1 先不动"),
            ("A1 和 a3 都按推荐", "18", "--each", "A1=都按推荐", "a3=都按推荐"), ("A1、3 都按推荐", "18", "--each", "A1=都按推荐", "a3=都按推荐"),
            ("A 组都按推荐，F 组记忽略", "18c", "--bulk", "A1", "A2", "A3", "F1", "--agree", "A 组都按推荐", "F 组记忽略"),
            ("A 组先不动，其余按推荐", "3", "--bulk", "C1", "F1", "--aside", "A 组先不动"), ("代验结果都转", "3", "--bulk", "C1", "--agree", "代验结果都转"),
            ("照清单办", "138c", *ALL, "--agree", "照清单办"), ("OK", "138c", *ALL, "--agree", "OK"),
            ("D1 只合并，别发群", "4", "--each", "D1=只合并，别发群", *LOOKED), ("D1，我想了想，只合并吧", "4", "--each", "D1=D1，我想了想，只合并吧", *LOOKED),
            ("A1 到 a3 按推荐", "18c", "--each", "A1=按推荐", "A2=按推荐", "A3=按推荐"),
            ("A1-A2 按推荐，A3 改成 30", "18c", "--each", "A1=按推荐", "A2=按推荐", "A3=改成 30"),
            ("合并 A4，D1 先放着", "a", "--each", "A4=合并", "--aside", "先放着", "--checked", "A4=PR #12 开着"),
            ("首页用乙，谢谢，其余按推荐", "138c", "--each", "A2=首页用乙", "--aside", "谢谢", "--bulk", "A1", "A3", "C1", "F1"),
        ):
            with self.subTest(said=said, argv=argv):
                self.relay(told, said, *argv)
                self.accepts()

    def test_quotes_must_be_his_words(self):
        for flag, words in (("--each", "D1=合并并发群"), ("--each", "D1=只合并了"), ("--aside", "先放放"), ("--agree", "都按推荐吧")):
            with self.subTest(flag=flag, words=words):
                self.assertIn("一字不差照抄", self.refuses("都按推荐，D1 只合并", *ALL, "--each", *(["D1=只合并"] if flag != "--each" else []), *([flag] if flag != "--each" else []), words))
        self.relay("4", "Ｄ 1 只 合并\n谢谢", "--each", "D1=只合并", "--aside", "谢谢！", *LOOKED)      # 全半角、空格、标点不计
        self.relay("8", "A3 改成 30", "--each", "A3=改成３０")
        self.assertIn("一字不差照抄", self.refuses("都按推荐", *ALL, "--aside", "。"))

    def test_every_clause_must_be_placed(self):
        """程序不猜哪句是叫停、哪句是客气话：没写明归谁的，一条都不转，把那几小句原样列出来。"""
        for said, stray, *argv in (
            ("都按推荐，先别发", ["先别发"], *ALL), ("A 组按推荐，先别发，其余按推荐", ["A 组按推荐", "先别发"], *ALL), ("都按推荐，弄好给我审过才能发", ["弄好给我审过才能发"], *ALL),
            ("A2 和限流先不动，其余按推荐", ["A2 和限流先不动"], "--bulk", "A1", "A3", "C1", "F1"), ("第二条先不动，其余按推荐", ["第二条先不动"], *ALL), ("除了限流都按推荐", ["除了限流都按推荐"], *ALL),
            ("都按推荐？", ["都按推荐"], *ALL), ("都按推荐吗", ["都按推荐吗"], *ALL), ("不要都按推荐", ["不要都按推荐"], *ALL), ("先都按推荐", ["先都按推荐"], *ALL), ("都按推荐的反着来", ["都按推荐的反着来"], *ALL),
            ("照清单办", ["照清单办"], *ALL), ("都按推荐，D12 也行", ["D12 也行"], *ALL), ("都按推荐，D1 只合并", ["都按推荐"], "--each", "D1=只合并"),
            ("A4 先别合并", ["A4 先别合并"], "--each", "A4=合并"), ("D1 不要合并并发群", ["D1 不要合并并发群"], "--each", "D1=合并并发群"), ("A1 可以，A2 用乙，图标换一下", ["图标换一下"], "--each", "A1=可以", "A2=用乙"),
            ("A1 2 3 都按推荐", ["A1 2 3 都按推荐"], "--each", "A1=都按推荐"), ("先看 A1 再定，其余按推荐", ["先看 A1 再定"], "--bulk", "A2", "A3", "C1", "F1"),
        ):
            with self.subTest(said=said):
                out = self.refuses(said, *argv)
                self.assertEqual([line[3:-1] for line in out.splitlines() if line.startswith("- 「")], stray, out)
        self.assertIn("先问他，别替他猜", out)

    def test_numbers_typed_without_a_gap(self):
        """手快的时候这样打：「A1A3A4还有后面的全按推荐」。"""
        items = {code: {} for code in ("A1", "A2", "A3", "A12", "B1", "C1")}
        for said, codes in (("A1A3都按推荐", "A1 A3"), ("a1a2a3 可以", "A1 A2 A3"), ("A12B1", "A12 B1"), ("A2C1、3", "A2 C1"), ("A1B", ""), ("BA1", ""), ("A1.5", ""), ("A123", ""), ("3A1", ""), ("PR1A2", ""),
                            ("A2PR 先别合", "A2"), ("A1demo", "A1"), ("B1B", ""), ("A1x3", ""), ("A1——A3", "A1 A2 A3"), ("A 2 可以", "A2"), ("选 A 2 天内弄完", ""), ("选 A\n2 可以", "")):
            with self.subTest(said):
                self.assertEqual(" ".join(inbox.pointed(said, items)), codes)
        self.accepts()
        self.relay("18", "A1A3按推荐", "--each", "A1=A1A3按推荐", "A3=A1A3按推荐")

    def test_words_right_after_a_number_do_not_hide_it(self):
        for said in ("D1 月底再发", "D1 分两次发", "D1 人少的群先发", "D1. 只合并", "D1ok", "D1 3 天后再发", "D1：只合并", "D1。只合并"):
            with self.subTest(said):
                self.accepts()
                self.assertNotIn("没写编号", self.relay("4", said, "--each", f"D1={said}", *LOOKED))
        self.accepts()
        self.assertIn("他单独点到了 A2", self.refuses("A2 版式再想想，其余按推荐", *ALL, "--aside", "A2 版式再想想"))
        items = {code: {} for code in ("A1", "A2", "A3")}
        for said, codes in (("A1、2 号发", "A1"), ("A1、2", "A1 A2"), ("A1、3 个都行", "A1"), ("a1b2c3d", ""), ("A1.5 倍", ""), ("A1%", ""), ("A2不要", "A2")):
            with self.subTest(said):
                self.assertEqual(" ".join(inbox.pointed(said, items)), codes)

    def test_numbers_he_wrote_are_not_part_of_the_batch(self):
        for said, code in (("除了 A2，其余按推荐", "A2"), ("A1-3 都按推荐，除了 A2", "A2"), ("都按推荐，a1-A3 除外", "A2"), ("除了 A2 到 C1，都按推荐", "A3"), ("A1、2 除外，其余按推荐", "A2"), ("Ａ１ 用案例二，其余按推荐", "A1")):
            with self.subTest(said=said):
                self.assertIn(f"他单独点到了 {code}，不算批量", self.refuses(said, "--bulk", code))
        for said in ("都按推荐，A3 改成 30", "都按推荐，A3 改成 2 次", "都按推荐，A3、2 天内弄完"):      # 数字不是编号
            with self.subTest(said=said):
                self.relay("138c", said, "--bulk", "A1", "A2", "C1", "F1", "--each", f"A3={said[8:].strip('、')}")
                self.accepts()

    def test_words_about_another_one_do_not_count(self):
        for said, each, near in (("都按推荐，D1 只合并", "A4=只合并", "D1"), ("A1 可以，D1 只合并", "D1=可以", "A1"), ("C1 看过了，没问题", "B1=看过了", "C1"), ("A1 可以，A2 用乙", "A1=用乙", "A2")):
            with self.subTest(said=said, each=each):
                self.assertIn(f"挨着的编号是 {near}，不是 {each[:2]}", self.refuses(said, "--each", each))

    def test_one_line_or_one_space_apart(self):
        """手机上他常一行一条，或者只用空格隔开：每截话归离它最近的编号。"""
        rest = ("--bulk", "A3", "C1", "F1")
        self.assertIn("选甲", self.told("c", self.relay("138c", "A1 可以\n选甲吧\n其余按推荐", "--each", "A1=可以", "A2=选甲吧", *rest)))
        self.accepts()
        self.relay("18c", "A2 用乙 A1 可以 其余按推荐", "--each", "A1=可以", "A2=用乙", "--bulk", "A3")
        self.accepts()
        for gap in "\n ":
            with self.subTest(gap=gap):
                self.assertIn("挨着的编号是 A1，不是 D1", self.refuses(gap.join(("A1 可以", "D1 我再想想", "其余按推荐")), "--each", "A1=可以", "D1=可以", *ALL[:1], "A2", "A3", "--aside", "我再想想"))
        said = ("A1 可以 首页用乙 其余按推荐", "--each", "A1=可以", "A2=首页用乙", *rest)
        self.assertIn("加 --named A2=他指它用的那个词", self.refuses(*said))
        self.accepts()
        self.assertIn("用「首页」指的你这条", self.told("c", self.relay("138c", *said, "--named", "A2=首页")))
        self.accepts()
        self.relay("8", "先别动 A3", "--each", "A3=先别动")      # 话在编号前面
        self.accepts()
        self.relay("18", "A1\nA3，按推荐", "--each", "A1=按推荐", "A3=按推荐")      # 光写了编号的，和后一句算一句
        self.assertIn("挨着的编号是 D1，不是 A1", self.refuses("A1 可以 D1 只合并", "--each", "A1=只合并"))
        self.assertIn("挨着的编号是 A3，不是 A1", self.refuses("先别动 A3 用案例二 A1", "--each", "A1=先别动"))
        for told, said, each in (("4", "只合并\nD1", "D1=只合并 D1"), ("4", "A1 可以 先别发 D1", "D1=先别发 D1"), ("c", "除了 A1，首页用乙", "A2=首页用乙")):
            with self.subTest(said):
                self.accepts()
                self.relay(told, said, "--each", each, *LOOKED, *(("--aside", "可以") if "可以" in said else ()))

    def test_what_he_says_twice_about_one_goes_as_both(self):
        out = self.relay("1348c", "D1 只合并，其余按推荐，对了 D1 别发群", "--each", "D1=只合并", "D1=对了 D1 别发群", *ALL, *LOOKED)
        self.assertIn("回了「只合并」和「对了 D1 别发群」（他的整句：", self.told("4", out))
        self.assertIn("他的话里没有", self.refuses("D1 只合并", "--each", "D1=只合并", "D1=别发群", *LOOKED))
        self.accepts()
        self.relay("4", "D1 只合并，对了，别发群", "--each", "D1=只合并", "D1=对了，别发群", *LOOKED)       # 有一处写了编号就行

    def test_the_ones_asked_alone_need_his_number_or_your_question(self):
        for said, words in (("都按推荐，D1 先不动", "都按推荐"), ("可以", "可以"), ("那个会话只合并", "那个会话只合并")):
            with self.subTest(said=said):
                self.assertIn("D1 不跟着批量走", self.refuses(said, "--each", f"D1={words}"))
        for tag, code, said, word in (("4", "D1", "销售那个只合并", "销售"), ("4", "D1", "汇总那个只合并", "汇总"), ("a", "A4", "pr 合了吧", "pr"), ("a", "A4", "导出按钮合并", "导出按钮")):
            with self.subTest(said=said):
                self.assertIn("加 --named", self.refuses(said, "--each", f"{code}={said}"))
                out = self.relay(tag, said, "--each", f"{code}={said}", "--named", f"{code}={word}", "--checked", f"{code}=PR 开着")
                self.assertIn(f"「{said}」没写编号，凭「{word}」认作 {code}。", out.splitlines()[0])
                self.assertIn(f"他没写编号，用「{word}」指的你这条。", self.told(tag, out))
                self.accepts()
        ask = "D1 销售助手：只合并，还是也发群？我建议只合并"
        out = self.relay("4", "可以", "--each", "D1=可以", "--asked", f"D1={ask}", *LOOKED)
        self.assertNotIn("没写编号", out)
        self.assertIn(f"他答的是我单独问他的这句：「{ask}」", self.told("4", out))
        self.accepts()
        for said, words in (("D1 按推荐", "按推荐"), ("d1按推荐", "按推荐"), ("Ｄ 1：按推荐", "按推荐")):
            with self.subTest(said=said):
                self.relay("4", said, "--each", f"D1={words}", *LOOKED)
                self.accepts()

    def test_the_word_he_used_is_his_and_only_about_this_one(self):
        """「都可以」的「可以」、「还是按推荐吧」的「还是」也会写在问题里：程序不猜哪个词算数，会话指出来，这里只核对。"""
        for said, named in (("都可以，别再问了", "D1=可以"), ("只合并", "D1=销售"), ("销售那个只合并", "D1=售"), ("合并吧", "D1=合并"), ("还是按推荐吧", "D1=推荐"), ("那个事先别弄", "D1=那个事")):
            with self.subTest(said=said, named=named):
                self.assertIn(f"--named {named} 对不上", self.refuses(said, "--each", f"D1={said}", "--named", named))
        self.assertIn("对不上", self.refuses("销售那个只合并，其余按推荐", *ALL, "--aside", "销售那个只合并", "--named", "D1=销售"))
        for said in ("都按推荐", "可以", "还是可以吧"):       # 要定什么里写着这几个字，也不算他在说这一条
            with self.subTest(said):
                self.accepts({"4": {"要定什么": "旧库可以删了吗，按会话推荐的办，还是再等等"}})
                self.assertIn("D1 不跟着批量走", self.refuses(said, "--each", f"D1={said}", *LOOKED))
                self.assertIn("谁都能说的不算", self.refuses(said, "--each", f"D1={said}", "--named", f"D1={said.strip('还是都按吧')}", *LOOKED))
        self.accepts()
        self.assertIn("用「合并并发群」指的你这条", self.relay("4", "合并并发群", "--each", "D1=合并并发群", "--named", "D1=合并并发群", *LOOKED))      # 清单上教他回的
        for word in ("压成一个", "截图"):
            with self.subTest(word):
                self.accepts({"a": {"推荐": "合并，压成一个提交", "回这句话": "合并，合完给我截图"}})
                self.assertIn(f"用「{word}」指的你这条", self.relay("a", f"{word}就行", "--each", f"A4={word}就行", "--named", f"A4={word}", "--checked", "A4=CI 过了"))
        self.accepts({"8": {"组": "", "并入": self.ids["4"]}})      # 并进来的那个会话的标题也算
        self.assertIn("用「限流」指的你这条", self.relay("48", "限流先不管", "--each", "D1=限流先不管", "--named", "D1=限流", *LOOKED))

    def test_words_without_a_number_are_marked_as_read(self):
        out = self.relay("138c", "首页用乙，A1 可以，其余按推荐", "--each", "A2=首页用乙", "A1=可以", "--bulk", "A3", "C1", "F1")
        self.assertIn("「首页用乙」没写编号，读成说 A2 的", out.splitlines()[0])
        self.assertIn("他没写编号，是我读成说你这条的", self.told("c", out))
        for tag in "138":
            self.assertNotIn("没写编号", self.told(tag, out))

    def test_bulk_needs_him_to_agree_to_the_batch(self):
        self.assertIn("要有他整批同意的一句", self.refuses("A1 可以", "--each", "A1=可以", "--bulk", "A2"))
        self.assertIn("要有他整批同意的一句", self.refuses("都先放着", *ALL, "--aside", "都先放着"))
        self.assertIn("没写 --bulk", self.refuses("A1 可以，别的也行", "--each", "A1=可以", "--agree", "别的也行"))

    def test_agreeing_to_one_is_not_agreeing_to_the_batch(self):
        """「A1-4 ok 按推荐」只说了那几条，F1、C1 不能跟着走。"""
        left = ("--bulk", "A2", "A3", "C1", "F1")
        for said, stray, *argv in (("A1 按推荐，其余先不动", "A1 按推荐", "--aside", "其余先不动"), ("A1，按推荐", "A1,按推荐"), ("A1\n按推荐", "A1\n按推荐"), ("A1 ok 按推荐", "A1 ok 按推荐", "--each", "A1=ok")):
            with self.subTest(said):
                self.assertIn(f"- 「{stray}」", self.refuses(said, *left, *argv))
        for said, agree in (("A1 可以", "A1 可以"), ("A1 可以", "可以"), ("A1 和 A2 都可以", "都可以"), ("A1，可以", "可以")):
            with self.subTest(said=said, agree=agree):
                self.assertIn("不是整批同意", self.refuses(said, "--bulk", "A3", "C1", "F1", "--agree", agree))
        self.assertIn("不是整批同意", self.refuses("A1 可以，其余可以", "--each", "A1=可以", *left, "--agree", "可以"))      # 分不清是哪一处，抄长一点
        self.relay("138c", "A1 可以，其余可以", "--each", "A1=可以", *left, "--agree", "其余可以")
        for said, *argv in (("除了 A1 都按推荐",), ("除 A1 外都按推荐",), ("A1 以外都按推荐",), ("A1 除外，都按推荐",), ("A1 先别动 其余按推荐", "--aside", "先别动"),
                            ("A1 先别动 其余都行", "--aside", "先别动", "--agree", "其余都行"), ("除了 A1 都可以", "--agree", "都可以"), ("都行 A1 先别动", "--aside", "先别动", "--agree", "都行"), ("都按推荐 A1 先别动", "--aside", "先别动"), ("先别动 A1，都行", "--aside", "先别动", "--agree", "都行"), ("A1 先别动 都行", "--aside", "先别动", "--agree", "都行"), ("先别动 A1 其余都行", "--aside", "先别动", "--agree", "其余都行")):
            with self.subTest(said):
                self.accepts()
                self.relay("38c", said, *left, *argv)
        for said, agree in (("除了课件那个 A1 都按推荐", ("--agree", "除了课件那个 A1 都按推荐")), ("排除 A1 都按推荐", ()), ("除了 D1，A1，都按推荐", ("--agree", "除了 D1，A1，都按推荐"))):
            with self.subTest(said):
                self.accepts()
                self.relay("38c", said, *left, *agree)
        self.accepts()
        self.relay("38c", "A1 先别动，但其余按推荐", *left, "--aside", "A1 先别动")
        self.accepts()
        self.assertIn("前面有「除了」的连着一起抄", self.refuses("除了 D1，A1，都按推荐", *left, "--agree", "都按推荐"))
        self.assertIn("- 「按推荐」", self.refuses("A1-A3 ok，按推荐", "--each", "A1=ok", "A2=ok", "A3=ok", "--bulk", "C1", "F1"))      # 前面刚点过编号，可能只说它们
        self.relay("138c", "A1-A3 ok，按推荐", "--each", "A1=ok", "A2=ok", "A3=ok", "--bulk", "C1", "F1", "--agree", "按推荐")
        self.accepts()
        self.relay("38c", "按推荐，A1 先别动", *left, "--aside", "A1 先别动")
        self.accepts()
        self.assertIn("- 「按推荐 A1 先别动」", self.refuses("按推荐 A1 先别动", *left, "--aside", "先别动"))      # 没说「都」，说的可能就是 A1
        self.assertIn("- 「A1 删除可以」", self.refuses("A1 删除可以", "--bulk", "A2", "--aside", "可以"))      # 「删除」不是「除了」
        self.assertIn("不是整批同意", self.refuses("删除 A1 可以", "--bulk", "A2", "--agree", "可以", "--aside", "删除"))

    def test_only_an_emoji_can_be_a_yes(self):
        self.assertIn("要有他整批同意的一句", self.refuses("👌", *ALL))
        self.assertIn("整批同意凭的是「👌」", self.relay("138c", "👌", *ALL, "--agree", "👌"))

    def test_not_ok_is_not_a_connective(self):
        self.assertIn("- 「C1 不过」", self.refuses("A1 可以，C1 不过", "--each", "A1=可以"))
        self.relay("1", "A1 可以，不过 A2 先别动", "--each", "A1=可以", "--aside", "先别动")
        self.accepts()
        self.relay("1", "A1 可以但是 A2 先别动", "--each", "A1=可以", "--aside", "先别动")
        self.accepts()
        self.relay("18c", "A1 可以，另外 A2 用乙，然后 A3 改 30", "--each", "A1=可以", "A2=用乙", "A3=改 30")

    def test_the_first_line_says_how_each_clause_was_read(self):
        out = self.relay("18", "A1 可以，A2 再想想，别的照办，辛苦", "--each", "A1=可以", "--bulk", "A3", "--agree", "别的照办", "--aside", "A2 再想想", "辛苦")
        self.assertTrue(out.splitlines()[0].endswith("；整批同意凭的是「别的照办」；「A2 再想想」没转给谁；「辛苦」没转给谁；他还点到 A2，这次没转。"), out.splitlines()[0])

    def test_his_whole_sentence_always_goes_along(self):
        """会话读错了，收消息的那边还有一次机会看出来。"""
        said = "都按推荐，弄好给我审过才能发，A2 用乙"
        out = self.relay("138c", said, "--bulk", "A1", "A3", "C1", "F1", "--each", "A2=用乙", "--aside", "弄好给我审过才能发")
        for tag in "138c":
            self.assertIn(said, self.told(tag, out))
            self.assertIn("里面还有管着你这条的保留、条件或叫停，照整句办", self.told(tag, out))

    def test_wrong_numbers_and_empty_choices(self):
        self.assertIn("没有 A9", self.refuses("A9 可以", "--each", "A9=可以"))
        self.assertIn("没有 A9", self.refuses("都按推荐", "--bulk", "A9"))
        self.assertIn("没有 A9", self.refuses("都按推荐", *ALL, "--checked", "A9=查过"))
        self.assertIn("没有 A9", self.refuses("都按推荐", *ALL, "--asked", "A9=选哪个"))
        self.assertIn("编号=内容", self.refuses("可以", "--each", "可以"))
        self.assertIn("只写一遍", self.refuses("可以", "--each", "A1=可以", "--asked", "A1=用案例一吗", "A1=用案例二吗"))
        self.assertIn("什么都没选", self.refuses("都按推荐"))
        self.assertIn("什么都没选", self.refuses(" ", *ALL))

    def test_merging_needs_a_fresh_look_and_nothing_goes_twice(self):
        said, each = "都按推荐，D1 只合并", (*ALL, "--each", "D1=只合并")
        out = self.relay("138c", said, *each, code=4)
        self.assertIn("D1「销售助手｜需求反馈汇总」（没查现状）", out.splitlines()[0])
        self.assertIn("--checked D1=", out)
        out = self.relay("4", said, *each, "--checked", "D1=PR #31 还开着，CI 过了")
        self.assertIn("查过现状：PR #31 还开着，CI 过了。动手前请你自己再确认一次", out)
        self.assertIn("A1（之前办过）", out)

    def bulk_command(self):
        folders = [part for name in ("meta", "projects", "inbox") for part in (f"--{name}-dir", self.dirs[name])]
        return [*folders, "relay", self.path, "--said", "都按推荐", "--from", "清存量", *ALL]

    def test_an_interrupted_relay_gives_them_again(self):
        """记账那一步断了：消息已经印出来，重跑会再给一遍，不会说「之前办过」。"""
        self.accepts()
        with mock.patch.object(inbox, "record", side_effect=OSError("磁盘满了")), contextlib.redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(OSError):
                inbox.main(self.bulk_command())
        self.assertEqual(out.getvalue().count("发给 local_"), 4)
        self.relay("138c", "都按推荐", *ALL)

    def test_two_at_once_still_send_only_one_round(self):
        self.accepts()
        jobs = [subprocess.Popen([sys.executable, "-B", inbox.__file__, *self.bulk_command()], stdout=subprocess.PIPE, text=True) for _ in range(5)]
        told = [job.communicate()[0].count("发给 local_") for job in jobs]
        self.assertEqual(sorted(told), [0, 0, 0, 0, 4])

    def test_the_message_says_all_four_things(self):
        out = self.relay("138c", "都按推荐，A3 改成 30", "--bulk", "A1", "A2", "C1", "F1", "--each", "A3=改成 30")
        today = time.strftime("%F")
        for words in (f"（拍板清单转达，{today}）常浩在「清存量」会话里对 {today} 的拍板清单回了「都按推荐，A3 改成 30」",
                      "拍板清单的 A1 就是你这一条", "最后问的这一问：第 3 章用哪个案例。回复「案例一」（推荐）或「案例二」。",
                      "推荐答复是：「案例一」。请按这句处理", "不在内：别的章节不改",
                      "对不上，或者你现在等的已经不是这一问，这句作废，照你最新的问题重新问他"):
            self.assertIn(words, self.told("1", out))
        # 单独说到的，也带上他的整句和清单给他看的推荐：哪一步弄错了，收消息的会话自己看得出来。
        for words in ("这一条回了「改成 30」（他的整句：「都按推荐，A3 改成 30」）", "拍板清单的 A3 就是你这一条",
                      "清单上写给他的推荐答复是：「每分钟 60 次」", "请按他的原话处理"):
            self.assertIn(words, self.told("8", out))
        self.assertNotRegex(self.told("8", out), "请按这句处理|「推荐」指")

    def test_a_bare_yes_says_what_he_said_yes_to(self):
        out = self.told("4", self.relay("4", "D1 可以", "--each", "D1=可以", *LOOKED))
        for words in ("这一条回了「可以」（他的整句：「D1 可以」）", "拍板清单的 D1 就是你这一条",
                      "推荐答复是：「只合并」。清单上的选项依次是：合并并发群、只合并。"):
            self.assertIn(words, out)
        self.accepts({"4": {"推荐": "不给推荐：要看群里现在乱不乱"}})
        self.assertIn("清单没给 D1 推荐", self.refuses("D1 按推荐", "--each", "D1=按推荐"))
        self.assertIn("清单没给推荐。清单上的选项依次是", self.relay("4", "D1 可以", "--each", "D1=可以", *LOOKED))
        self.accepts({"1": {"推荐": "拿不准：两个都没看过"}})
        self.assertIn("清单没给推荐，写给他照抄的是「案例一」。清单上的选项依次是：案例一、案例二。",
                      self.relay("1", "A1 用案例二", "--each", "A1=用案例二"))

    def test_a_verified_result_is_not_his_acceptance(self):
        out = self.relay("3", "转达代验结果", "--bulk", "C1", "--agree", "转达代验结果")
        for words in ("不是常浩本人的验收", "同意我把结果转给你", "通过：最新一条在最上面", "10:20 悬停侧栏看的",
                      "需要常浩本人确认才能登记为已定的，仍然要问他", "不要因为这条消息做新的改动", "这句作废",
                      "拍板清单的 C1 就是你这一条。清单上写给他的推荐答复是：「转达代验结果」。"):
            self.assertIn(words, out)

    def test_an_objection_is_not_turned_into_consent(self):
        self.assertIn("- 「C1 看过了」", self.refuses("C1 看过了，合并吧", "--each", "C1=合并吧"))
        self.assertIn("没查现状", self.relay("", "C1 看过了，合并吧", "--each", "C1=看过了，合并吧", code=4))
        out = self.relay("3", "C1 不行，字还是小", "--each", "C1=不行，字还是小")
        self.assertIn("这一条回了「不行，字还是小」（他的整句：「C1 不行，字还是小」）。", out)
        self.assertNotRegex(out, "同意我把结果|不要因为这条消息做新的改动")

    def test_what_the_check_found_decides_whether_it_may_wrap_up(self):
        """盲测 E4：代验看错了对象、写了「没验」，消息里照样有「可以据此结束的就结束」。"""
        for found, done in (("通过：最新一条在最上面", True), ("没验：看的是展开收起，不是排序", False), ("部分：只看了前三条", False), ("不对：最新一条在最下面", False)):
            for said, argv in (("转达代验结果", ("--bulk", "C1", "--agree", "转达代验结果")), ("C1 转给它，让它收尾", ("--each", "C1=C1 转给它，让它收尾"))):
                with self.subTest(found=found, said=said):
                    self.accepts({"3": {"看到什么": found}})
                    out = self.told("3", self.relay("3", said, *argv))
                    self.assertEqual(("可以据此结束的就结束" in out, "别据此收尾，继续等他本人看" in out), (done, not done))
                    self.assertIn(f"代验看到的是：{found}", out)

    def test_his_words_are_not_printed_twice(self):
        self.accepts()
        self.assertNotIn("（他的整句：", self.told("8", self.relay("8", "A3 改成 30。", "--each", "A3=A3 改成 30")))

    def test_every_merged_session_hears_about_its_own_question(self):
        self.accepts({"8": {"组": "", "并入": self.ids["1"]}})
        out = self.relay("18", "A1 按推荐", "--each", "A1=按推荐")
        self.assertRegex(self.told("1", out), "(?s)第 3 章用哪个案例.*「推荐」指清单上这一句：案例一")
        self.assertIn("限流阈值定多少", self.told("8", out))

    def test_forgotten_ones_go_to_the_ignore_list(self):
        self.relay("", "F 组记忽略", "--bulk", "F1", "--agree", "F 组记忽略")
        by = inbox.load_ignored(self.dirs["inbox"])[self.ids["6"]]["by"]
        self.assertEqual(by, f"常浩 {time.strftime('%F')} 回「F 组记忽略」")
        self.assertIn("'在忽略名单里': 2", run(self.dirs, "collect", "--out", os.path.join(self.root, "again"))[1])
        self.accepts({"6": {"要定什么": "旧 PR 合不合并"}})
        self.relay("", "F1 记忽略", "--bulk", "F1", "--agree", "F1 记忽略")  # 单独说到它，也只记名单，不用先查 PR

    def test_keep_it_never_ends_up_on_the_ignore_list(self):
        said, rest = "都按推荐，F1 先别忽略", ("--bulk", "A1", "A2", "A3", "C1")
        self.assertIn("F1 没有话要转", self.refuses(said, *rest, "--each", "F1=先别忽略"))
        self.assertIn("他说了忽略的，把点到 F1 的那句照抄进 --agree", self.refuses(said, *ALL, "--aside", "F1 先别忽略"))
        self.assertIn("「F1 先别忽略」没转给谁", self.relay("138c", said, *rest, "--aside", "F1 先别忽略"))
        self.assertNotIn(self.ids["6"], inbox.load_ignored(self.dirs["inbox"]))
        self.accepts()
        self.assertIn("--bulk 要有他整批同意的一句", self.refuses("F1 忽略吧", *ALL, "--agree", "F1 忽略吧"))      # 只说了 F1
        self.assertNotIn("还点到", self.relay("138c", "都按推荐，F1 也忽略", *ALL, "--agree", "F1 也忽略"))
        self.assertIn(self.ids["6"], inbox.load_ignored(self.dirs["inbox"]))
        self.accepts()
        self.assertIn("记忽略 F1", self.relay("1", "A1 和 F1 都行", "--each", "A1=A1 和 F1 都行", "--bulk", "F1", "--agree", "A1 和 F1 都行"))
        self.accepts()
        self.assertIn("要有他整批同意的一句", self.refuses("A1 和 F1 都行", "--bulk", "A3", "F1", "--agree", "A1 和 F1 都行"))
        self.assertIn("他单独点到了 A1", self.refuses("A1 和 F1 都行", "--bulk", "A1", "F1", "--agree", "A1 和 F1 都行"))

    def test_the_archive_keeps_the_record(self):
        before = self.archive()
        self.relay("138c", "都按推荐", *ALL)
        self.assertTrue(self.archive().startswith(before))
        added = self.archive()[len(before):]
        for words in ("## 转达记录（", "常浩回「都按推荐」）", "转达 A1、A2、A3、C1；记忽略 F1", f"- A1 `{self.ids['1']}`：待发",
                      f"- F1 `{self.ids['6']}`：记忽略"):
            self.assertIn(words, added)


class RelayLater(Flow):
    """转过以后他又说了别的：叫停的、改主意的，补一条过去。"""
    first = "D1 合并并发群，A4 合并，其余按推荐"
    argv = ("--each", "D1=合并并发群", "A4=合并", *ALL, *LOOKED, "A4=PR #12 开着")

    def setUp(self):
        super().setUp()
        self.accepts()
        self.relay("1348ac", self.first, *self.argv)

    def says(self, tag, word, status, step="无。", ago=0.0):
        self.append(tag, make_fixtures.assistant(self.now, ago, make_fixtures.closing(word, status, step)))

    def test_stopping_everything_reaches_everyone(self):
        """要单独回的、要先查现状的，叫停时都不拦：停只会少做。"""
        self.says("4", "后台进行中", "正在往销售群发汇总。")
        halt = [f"{code}=都先停一下" for code in ("A1", "A2", "A3", "A4", "C1", "D1")]
        out = self.relay("1348ac", "等等，都先停一下", "--stop", *halt, "--aside", "等等")
        for words in ("范围：叫停 A1、A2、A3、A4、C1、D1；不动 ", "；叫停凭的是「都先停一下」；「等等」没转给谁。"):
            self.assertIn(words, out.splitlines()[0])
        self.assertNotIn("没写编号，读成", out.splitlines()[0])
        self.assertIn("发完跑：readback", out)
        self.assertEqual(self.archive().count(f"- D1 `{self.ids['4']}`：待发"), 2)
        self.assertIn("回了「都先停一下」（他的整句：「等等，都先停一下」）", self.told("4", out))
        self.assertIn("前面替他转给你的是「合并并发群」，现在他叫停：马上停下，别再往下做；已经做了的，告诉他做到哪一步", self.told("4", out))
        self.assertNotRegex(out, "这句作废|按这句处理|可以据此结束")
        self.assertIn("A1、A2、A3、C1 前面转过了，他后来这句整批的话管不到：他叫停的，写 --stop", self.refuses("先都停了吧", *ALL, "--agree", "先都停了吧"))
        self.assertIn("A1 只写一样", self.refuses("A1 先停，改用案例二", "--stop", "A1=先停", "--each", "A1=改用案例二"))
        self.assertIn("挨着的编号是 A1，不是 A2", self.refuses("A1 先停", "--stop", "A2=先停"))
        self.accepts()
        self.assertIn("A1 还没转过，没什么可停的", self.refuses("A1 先停", "--stop", "A1=先停"))

    def test_a_merged_one_that_was_never_told_is_not_stopped(self):
        self.accepts({"8": {"组": "", "并入": self.ids["1"]}})
        self.says("1", "等你操作", "换了一问。", "看完回「可以」。")
        self.relay("8", "A1 可以", "--each", "A1=可以", code=4)
        self.relay("8", "A1 先停", "--stop", "A1=先停")

    def test_an_old_yes_does_not_answer_a_new_question(self):
        """转过以后它又问了新的一问：「可以」答的不知道是哪一问，不转，把新的一问报给他。"""
        asked = {"questions": [{"question": "旧的限流表删不删？"}]}
        for ask, words in ((lambda: self.says("8", "等你决定", "旧的限流表还留着，要不要删。", "回复「可以」我就删掉旧表。"), "回复「可以」我就删掉旧表"),
                           (lambda: self.append("8", make_fixtures.calling(self.now, 0, "AskUserQuestion", "q1", **asked)), "旧的限流表删不删？")):
            for said in ("可以", "删吧"):
                with self.subTest(words=words, said=said):
                    self.setUp()
                    ask()
                    out = self.relay("", f"A3 {said}", "--each", f"A3={said}", code=4)
                    self.assertIn("A3「接口｜限流方案」（变了，", out.splitlines()[0])
                    self.assertIn(f"它现在问的是：{words}", out)
        self.relay("8", "A3 先停", "--stop", "A3=先停")      # 叫停照发
        row = lambda at, word, asked=None: {"statusAt": at, "word": word, "asking": asked and {"at": asked}}
        for old, new, anew in ((row(1, "等你决定"), row(2, "受阻"), True), (row(1, "等你决定"), row(2, "已结束"), False),
                               (row(1, "等你决定", 5), row(1, "等你决定", 5), False), (row(1, "等你决定", 5), row(1, "等你决定", 6), True)):
            self.assertEqual(inbox.asks_anew(old, new), anew)      # 出清单时就在问的那一问还挂着，不算新的
        os.remove(self.logs["1"])
        for how in ("--each", "--stop"):
            self.assertIn("找不到了", self.relay("", "A1 先停", how, "A1=先停", code=4))

    def test_what_he_wrote_there_himself_is_not_hidden(self):
        self.append("1", make_fixtures.user(self.now, 0, "算了，用案例二"))
        out = self.relay("1", "A1 就这样吧", "--each", "A1=就这样吧")
        self.assertIn("A1 之前转过「案例一」，这次补一句；他自己在 A1 那边回过「算了，用案例二」", out.splitlines()[0])
        self.assertIn("前面替他转给你的是「案例一」，他自己又在你这边回过「算了，用案例二」，几句对不上的先问他。", self.told("1", out))

    def test_a_change_of_mind_says_everything_the_first_one_did(self):
        self.says("4", "后台进行中", "正在合并。")
        said, *argv = "D1 还是按推荐吧", "--each", "D1=还是按推荐吧"
        self.assertIn("他这句是让它停下的，改写成 --stop，不用查", self.relay("", said, *argv, code=4))
        out = self.relay("4", said, *argv, *LOOKED)
        self.assertIn("D1 之前转过「合并并发群」，它后来写的是〔后台进行中〕正在合并。这次补一句", out.splitlines()[0])
        self.assertIn("转过上一句以后，你最新写的是：〔后台进行中〕正在合并。他这句说的可能是它：和上面那一问对不上的，先问他。", self.told("4", out))      # 「可以」说的可能是它后来写的，不是清单上那一问
        for words in ("「推荐」指清单上这一句：只合并", "查过现状：PR #31 开着。", "范围只到这一问", "以他的整句为准：里面还有管着你这条的保留、条件或叫停",
                      "前面替他转给你的是「合并并发群」，这一句是后来说的，对不上的以这一句为准：要停的马上停"):
            self.assertIn(words, self.told("4", out))
        self.assertNotRegex(self.told("4", out), "这句作废|最后问的这一问")
        out = self.told("3", self.relay("3", "C1 颜色再浅点", "--each", "C1=颜色再浅点"))
        for words in ("这是代验结果，不是常浩本人的验收", "前面替他转给你的是「通过：最新一条在最上面」"):
            self.assertIn(words, out)

    def test_the_same_reply_again_sends_nothing_twice(self):
        self.assertIn("A1（之前办过）", self.relay("", self.first.replace("，", " ，") + "。", *self.argv))
        self.assertEqual(self.relay("", self.first, *self.argv).count("之前办过"), 7)
        out = self.relay("4", self.first, "--each", "D1=D1 合并并发群", *LOOKED, "--aside", "A4 合并", "其余按推荐")      # 上回抄短了，重抄
        self.assertIn("前面替他转给你的是「合并并发群」，对不上的以这一句为准", self.told("4", out))
        self.accepts({"8": {"组": "", "并入": self.ids["1"]}})
        self.relay("18", "A1 可以", "--each", "A1=可以")
        self.assertEqual(self.relay("18", "A1 用案例二", "--each", "A1=用案例二").splitlines()[0].count("这次补一句"), 1)      # 并在一起的两个，说一遍就够

    def test_an_earlier_sentence_run_again_does_not_undo_a_later_one(self):
        """头一句里有一条没查现状，要重跑补它。这中间他又说了别的：后来的话管到的，重跑时一个都不动。"""
        first, argv = "A1 可以，D1 只合并", ("--each", "A1=可以", "D1=只合并")
        for later, how in (("A1 先停", "--stop"), ("A1 用案例二", "--each")):
            with self.subTest(later):
                self.accepts()
                self.assertIn("原样重跑，只会补这一条", self.relay("1", first, *argv, code=4))
                self.relay("1", later, how, f"A1={later}")
                out = self.relay("4", first, *argv, *LOOKED)
                self.assertIn(f"A1（他后来又说了「{later}」，不拿前面这句盖过去）", out.splitlines()[0])
                self.assertNotIn("--again", out)
                self.assertIn("A1（他后来又说了", self.relay("", first, *argv, *LOOKED, code=4))
                self.assertEqual(self.relay("14", first, *argv, *LOOKED, "--again").count("这次补一句"), 2)      # 他真的又说了一遍
        self.accepts()      # 三句里前两句都没转完：重跑第二句时少写了 A1，再重跑头一句，也不能拿头一句盖过第二句
        oldest, more = "A1 用案例二，D1 合并并发群", ("--each", "A1=用案例二", "D1=合并并发群")
        self.relay("1", oldest, *more, code=4)
        self.relay("1", first, *argv, code=4)
        self.relay("4", first, "--each", "D1=只合并", "--aside", "A1 可以", *LOOKED)
        self.relay("", oldest, *more, *LOOKED, code=4)
        self.accepts()      # 一字不差的话他说了两遍，第二遍也有没查现状的：补查重跑，补的是第二遍；带不带 --again 都一样
        self.relay("14", first, *argv, *LOOKED)
        for again in ((), ("--again",)):
            self.relay("1", first, *argv, "--again", code=4)
            self.relay("4", first, *argv, *LOOKED, *again)
        self.accepts()      # 头一句里夹着叫停，补查重跑时他已经改口让它接着做了：不再把旧的叫停发一遍
        self.relay("8", "A3 可以", "--each", "A3=可以")
        mixed = ("--each", "D1=只合并", "--stop", "A3=先停")
        self.relay("8", "D1 只合并，A3 先停", *mixed, code=4)
        self.relay("8", "A3 按 30 次来", "--each", "A3=按 30 次来")
        self.assertIn("A3（他后来又说了「A3 按 30 次来」，不拿前面这句盖过去）", self.relay("4", "D1 只合并，A3 先停", *mixed, *LOOKED))
        self.relay("48", "D1 只合并，A3 先停", *mixed, *LOOKED, "--again")
        self.accepts()      # 三条里两条没查现状，分两次补：补第二条时，那句叫停还是旧的
        self.relay("8", "A3 可以", "--each", "A3=可以")
        said, rest = "D1 只合并，A2 合并，A3 先停", ("--checked", "A2=PR #41 开着")
        self.relay("8", said, "--each", "D1=只合并", "A2=合并", "--stop", "A3=先停", code=4)
        self.assertIn("A3（之前办过）", self.relay("", said, "--each", "D1=只合并", "A2=合并", "--stop", "A3=先停", code=4))
        self.relay("8", "A3 按 30 次来", "--each", "A3=按 30 次来")
        self.relay("4", said, "--each", "D1=只合并", "--aside", "A2 合并", "A3 先停", *LOOKED)
        self.relay("c", said, "--each", "A2=合并", "--stop", "A3=先停", "--aside", "D1 只合并", *rest)
        self.accepts()      # 同一句叫停说了两遍，中间夹着一句没转完的：补查重跑时，最新的是第二遍叫停
        self.relay("8", "A3 可以", "--each", "A3=可以")
        self.relay("8", "A3 先停", "--stop", "A3=先停")
        self.relay("", "D1 只合并，A3 合并", "--each", "D1=只合并", "A3=合并", code=4)
        self.relay("8", "A3 先停", "--stop", "A3=先停")
        self.relay("4", "D1 只合并，A3 合并", "--each", "D1=只合并", "A3=合并", *LOOKED, "A3=PR #40 开着")
        self.accepts()      # 还没转的那条也叫停了：重跑不能再把它转出去
        self.relay("1", first, *argv, code=4)
        out = self.relay("1", "都先停一下", "--stop", "A1=都先停一下", "D1=都先停一下")
        self.assertIn("D1（还没转过，他叫停了，前面那句不再补转）", out.splitlines()[0])
        self.assertIn("他要是刚刚又说了一遍这句，加 --again 重跑", self.relay("", first, *argv, *LOOKED, code=4))
        self.relay("1", first, *argv, "--again", code=4)      # 他真的又说了一遍：这一遍也缺现状，补查以后两条都算新的
        self.relay("4", first, *argv, *LOOKED)
        self.accepts()      # 整批的、记忽略的也一样；只重抄没转的那条，不催着把别的再转一遍
        first, argv = "D1 只合并，F1 忽略，其余按推荐", ("--each", "D1=只合并", "--bulk", "A2", "A3", "F1", "--agree", "F1 忽略")
        self.relay("8c", first, *argv, code=4)
        self.relay("8", "F1 先别忽略了，A3 停一下", "--stop", "F1=先别忽略了", "A3=停一下")
        self.assertNotIn("他这句还没转过去", self.relay("", first, "--each", "D1=只合并", "--aside", "F1 忽略", "其余按推荐", code=4))
        self.relay("4", first, *argv, *LOOKED)
        self.assertNotIn(self.ids["6"], inbox.load_ignored(self.dirs["inbox"]))

    def test_the_same_short_yes_to_its_next_question_is_not_done_already(self):
        """D1 转过「可以」，它办完又问下一问、写着「回复可以我就发」，他照着回：答的是新的一问，写一句「之前办过」就漏了。"""
        self.accepts()
        ask = lambda **more: self.relay(more.pop("to", ""), "可以", "--asked", "D1=只合并、先不发群，可以吗", "--each", "D1=可以", *LOOKED, **more)
        ask(to="4")
        out = ask()
        self.assertIn("D1（之前办过）", out.splitlines()[0])
        self.assertIn("他要是刚刚又说了一遍这句，加 --again 重跑", out.splitlines()[0])      # 一条都没转，总要说一声怎么办
        self.says("4", "后台进行中", "正在合并。")
        self.assertIn("D1（之前办过）", ask().splitlines()[0])      # 它还在干活，没问新的
        card = lambda: self.append("4", make_fixtures.calling(self.now, 0, "AskUserQuestion", "q9", questions=[{"question": "要不要发到群里？"}]))
        for steps in ((card,), (lambda: self.says("4", "后台进行中", "正在合并。"), card), (lambda: self.says("4", "等你决定", "已经合并了。要不要发到群里。", "回复「可以」我就发。"),)):
            with self.subTest(len(steps)):      # 弹了选择题没写状态的、写了状态又弹的、只写状态的，都算又在问他
                self.setUp()
                self.accepts()
                ask(to="4")
                for step in steps:
                    step()
                out = ask(code=4)
                self.assertIn("（变了，", out.splitlines()[0])
                self.assertRegex(out, "它现在问的是：.*(我就发|发到群里)")
        os.remove(self.logs["4"])
        self.assertIn("D1（之前办过）", ask().splitlines()[0])      # 归档了，看不到了
        self.setUp()
        card()      # 出清单时就挂着的那道选择题，转过以后他在那边点掉了：没有新的一问，不重发
        run(self.dirs, "collect", "--out", os.path.dirname(self.path))
        self.blank = self.load()
        self.accepts()
        ask(to="4")
        self.assertIn("D1（之前办过）", ask().splitlines()[0])      # 还挂着，也还是原来那道
        self.append("4", make_fixtures.result(self.now, 0, "q9"))
        self.assertIn("D1（之前办过）", ask().splitlines()[0])
        self.setUp()
        self.accepts()      # 还有没查现状的要补：转过的那条就算又问了新的，也不在这一趟里报
        first, argv = "A1 可以，D1 只合并", ("--each", "A1=可以", "D1=只合并")
        self.relay("1", first, *argv, code=4)
        self.says("1", "等你决定", "做好了。要不要推送。", "回复「可以」我就推。")
        self.assertIn("A1「课件｜第二轮打磨」（变了，", self.relay("", first, *argv, "--again", code=4).splitlines()[0])      # 他真的又说了一遍，就要报
        self.assertIn("A1（之前办过）", self.relay("4", first, *argv, *LOOKED).splitlines()[0])

    def test_said_again_while_something_was_left_unchecked(self):
        self.accepts()
        first, argv = "A3 先停，D1 只合并", ("--stop", "A3=先停", "--each", "D1=只合并")
        self.relay("8", "A3 可以", "--each", "A3=可以")
        self.relay("8", first, *argv, code=4)
        self.relay("8", "A3 继续", "--each", "A3=继续")
        self.relay("8", first, *argv, "--again", code=4)      # 他又喊停了，D1 还没查现状，也得停
        self.accepts()      # 「可以」答过 D1（没查现状），后来又拿「可以」答 A2：加了 --again 就转，不用等 D1
        self.relay("", "可以", "--asked", "D1=只合并、先不发群，可以吗", "--each", "D1=可以", code=4)
        self.relay("c", "A2 用第二个", "--each", "A2=用第二个")
        yes = ("可以", "--asked", "A2=首页按推荐的来，可以吗", "--each", "A2=可以")
        self.assertIn("加 --again 重跑", self.relay("", *yes, code=4).splitlines()[0])
        self.relay("c", *yes, "--again")
        self.relay("4", "可以", "--asked", "D1=只合并、先不发群，可以吗", "--each", "D1=可以", *LOOKED)
        self.accepts()      # 又说了一遍、D1 还没查现状；补查之前他叫停了 A1。照提示去掉 --again 补查，旧的「可以」不盖过那句叫停
        first, argv = "A1 可以，D1 只合并", ("--each", "A1=可以", "D1=只合并")
        self.relay("1", first, *argv, code=4)
        self.assertIn("再把这条命令去掉 --again、加上 --checked D1=查到的现状", self.relay("", first, *argv, "--again", code=4))
        self.relay("1", "A1 先停", "--stop", "A1=先停")
        out = self.relay("4", first, *argv, *LOOKED)
        self.assertIn("A1（他后来又说了「A1 先停」，不拿前面这句盖过去）", out.splitlines()[0])
        first, argv = "A3 先停，D1 只合并", ("--stop", "A3=先停", "--each", "D1=只合并")
        self.accepts()      # 前面那句还有没查现状的，他又说了一遍而没写 --again：提示一声
        self.relay("8", "A3 可以", "--each", "A3=可以")
        self.assertNotIn("去掉 --again", self.relay("8", first, *argv, code=4))
        self.assertIn("加 --again 重跑", self.relay("", first, *argv, code=4).splitlines()[0])
        self.assertNotIn("加 --again 重跑", self.relay("4", first, *argv, *LOOKED).splitlines()[0])      # 这一趟是来补查的，不是又说了一遍
        self.accepts()      # 没查现状的那条后来被叫停了，就没有要补查的了：再说一遍头一句，是真的又喊停
        self.relay("8", "A3 可以", "--each", "A3=可以")
        self.relay("8", first, *argv, code=4)
        self.relay("", "D1 先别合", "--stop", "D1=先别合")
        self.relay("8", first, *argv, code=4)
        self.accepts()      # 又说了一遍头一句：叫停的照发，另一条被后来的话管着没转，要说出来
        self.relay("8", "A3 可以", "--each", "A3=可以")
        self.relay("48", first, *argv, *LOOKED)
        self.relay("48", "A3 继续，D1 合并并发群", "--each", "A3=继续", "D1=合并并发群", *LOOKED)
        out = self.relay("8", first, *argv, *LOOKED, code=4).splitlines()[0]
        self.assertIn("D1（他后来又说了「A3 继续，D1 合并并发群」，不拿前面这句盖过去）", out)
        self.assertIn("加 --again 重跑", out)
        self.relay("48", first, *argv, *LOOKED, "--again")
        self.accepts()      # 补查第一句的时候，第二句管着 A3；再去补第二句，A3 还是办过的
        self.relay("8", "A3 可以", "--each", "A3=可以")
        self.relay("8", first, *argv, code=4)
        more = ("A3 继续，A2 合并", "--each", "A3=继续", "A2=合并")
        self.relay("8", *more, code=4)
        self.relay("4", first, *argv, *LOOKED)
        self.assertIn("A3（之前办过）", self.relay("c", *more, "--checked", "A2=PR #41 开着").splitlines()[0])
        self.accepts()      # 没转过的那条先叫停、又改口要合并（没查现状）：补查头一句时，说的是他后来那句
        self.relay("", "A3 可以合并", "--each", "A3=可以合并", code=4)
        self.relay("", first, *argv, code=4)
        self.relay("", "A3 合并", "--each", "A3=合并", code=4)
        self.assertIn("A3（他后来又说了「A3 合并」，不拿前面这句盖过去）", self.relay("4", first, *argv, *LOOKED).splitlines()[0])
        self.accepts()      # 加过 --again 了，就别再叫他加
        first, argv = "A1 可以，D1 只合并", ("--each", "A1=可以", "D1=只合并")
        self.relay("1", first, *argv, code=4)
        self.assertNotIn("--again", self.relay("", first, "--each", "A1=可以", "--aside", "D1 只合并", "--again").splitlines()[0])

    def test_a_repeated_stop_also_holds_what_was_never_sent(self):
        """「都先停一下」说第二遍时，D1 还没转过：照中间那句的提示补查，不能把 D1 转出去。"""
        stop = lambda *codes: ("都先停一下", "--stop", *(f"{code}=都先停一下" for code in codes))
        self.accepts()
        self.relay("8c", "A2 和 A3 可以", "--each", "A2=可以", "A3=可以")
        self.relay("8c", *stop("A2", "A3"))
        go = ("继续吧，D1 只合并", "--each", "A2=继续吧", "A3=继续吧", "D1=只合并")
        self.relay("8c", *go, code=4)
        out = self.relay("8c", *stop("A2", "A3", "D1")).splitlines()[0]
        self.assertIn("D1（还没转过，他叫停了，前面那句不再补转）", out)
        self.assertNotIn("--again", out)
        self.assertIn("D1（他后来又说了「都先停一下」", self.relay("", *go, *LOOKED, code=4).splitlines()[0])

    def test_the_same_stop_again_is_sent_again(self):
        """没送达、没停下、又被接着做了：他再喊一遍停，照发。"""
        for _ in range(2):
            self.relay("8", "A3 先停", "--stop", "A3=先停")
        self.relay("8", "A3 按 30 次来", "--each", "A3=按 30 次来")
        self.relay("8", "A3 先停", "--stop", "A3=先停")
        self.assertIn("回了「除了 A1 都先停」", self.told("c", self.relay("8c", "除了 A1 都先停", "--stop", "A2=除了 A1 都先停", "A3=除了 A1 都先停")))
        self.relay("8c", "A1 继续 其他都停", "--stop", "A2=其他都停", "A3=其他都停", "--aside", "A1 继续")

    def test_forgetting_can_be_taken_back(self):
        ignored = lambda: self.ids["6"] in inbox.load_ignored(self.dirs["inbox"])
        self.assertTrue(ignored())
        self.assertIn("要撤回的，写 --stop", self.refuses("F1 先别忽略了", "--each", "F1=先别忽略了"))
        out = self.relay("1", "A1 停一下，F1 别忽略了", "--stop", "A1=停一下", "--aside", "F1 别忽略了")
        self.assertIn("F1 之前办过了，他这句还没转过去：叫停、撤回忽略的用 --stop 补", out.splitlines()[0])
        self.assertIn("撤回忽略 F1", self.relay("", "F1 先别忽略了", "--stop", "F1=先别忽略了").splitlines()[0])
        self.assertFalse(ignored())
        self.relay("", "F1 还是忽略吧", "--bulk", "F1", "--agree", "F1 还是忽略吧")
        self.assertTrue(ignored())
        self.assertEqual((run(self.dirs, "ignore", "remove", "--ids", self.ids["6"])[0], ignored()), (0, False))

    def test_a_state_from_before_is_not_an_answer(self):
        """回读：转那句之前就写着的状态，不算它听见了。"""
        back = lambda *sent: run(self.dirs, "readback", "--sheet", self.path, *sent)[1]
        self.assertIn(f"- D1 `{self.ids['4']}`：已送达；", back("--sent", "D1=已送达") and self.archive())
        self.says("4", "后台进行中", "正在往销售群发汇总。")
        self.assertIn("已出新状态 1 / 6", back())
        self.relay("4", "D1 先别发群", "--stop", "D1=先别发群")
        out = back()
        self.assertIn("已出新状态 0 / 6", out)
        self.assertIn("补的那句之后还没出新状态", out)
        self.assertIn(f"- D1 `{self.ids['4']}`：没写送达结果；补的那句之后还没出新状态", self.archive())
        self.append("4", make_fixtures.calling(self.now, -0.001, "AskUserQuestion", "q9", questions=[{"question": "已经发的两个群撤不撤回？"}]))
        out = back()      # 停下以后弹选择题问他，也是回应
        self.assertIn("已出新状态 1 / 6", out)
        self.assertIn("现在问的：已经发的两个群撤不撤回？", out)
        self.relay("4", "D1 先别动", "--stop", "D1=先别动")
        self.assertIn("已出新状态 0 / 6", back())      # 转之前就挂着的那一问，不算回应
        self.says("4", "等你决定", "停了，发了两个群。", "撤不撤回？", ago=-0.002)
        self.assertIn("已出新状态 1 / 6", back())
        self.relay("3", "C1 先停", "--stop", "C1=先停")
        self.assertIn("没送达：不重发，列给他，请他去那个会话自己回「先停」", back("--sent", "C1=没送达"))

    def test_a_slow_readback_does_not_speak_for_a_later_message(self):
        """头一轮回读在后台等着，这中间又转了一句叫停：它收尾时写的「已送达」说的是头一句。"""
        again = iter([lambda: (self.relay("4", "D1 先停", "--stop", "D1=先停"), run(self.dirs, "readback", "--sheet", self.path, "--sent", "D1=没送达"))])
        with mock.patch.object(inbox.time, "sleep", lambda _: next(again, lambda: None)()):
            run(self.dirs, "readback", "--sheet", self.path, "--sent", "D1=已送达", "A1=已送达", "--wait", "0.3")
        marks = self.load()["转达"]
        self.assertEqual((marks[self.ids["4"]]["送达"], marks[self.ids["1"]]["送达"]), ("没送达", "已送达"))


class RelayChanged(Flow):
    def test_a_changed_question_never_gets_a_message(self):
        moved = make_fixtures.closing("等你操作", "换了一问。", "看完回「可以」。")
        asked = {"questions": [{"question": "日报几点发？"}]}
        for name, entry, words in (
            ("出了新状态", lambda: make_fixtures.assistant(self.now, 0, moved), "看完回「可以」"),
            ("又问了", lambda: make_fixtures.calling(self.now, 0, "AskUserQuestion", "q1", **asked), "日报几点发？"),
            ("有人回过", lambda: make_fixtures.user(self.now, 0, "案例二"), "收到了新消息（他在那边回了「案例二」），还没出新状态"),
            ("别的会话说话", lambda: make_fixtures.user(self.now, 0, "Another Claude session sent a message:\n<cross-session-message>\n顺带告知</cross-session-message>"), "收到了新消息，还没出新状态"),
        ):
            for said, *argv in (("都按推荐", "--bulk", "A1"), ("A1 按推荐", "--each", "A1=按推荐")):
                with self.subTest(name=name, argv=argv):
                    self.setUp()
                    self.accepts({"8": {"组": "", "并入": self.ids["1"]}})
                    self.append("1", entry())
                    out = self.relay("8", said, *argv, code=4)  # 并在一起、没变的那个照发
                    self.assertIn("A1「课件｜第二轮打磨」（变了", out.splitlines()[0])
                    self.assertIn(words, out)
                    self.assertIn(f"- A1 `{self.ids['1']}`：没转：变了", self.archive())

    def test_one_he_already_answered_there_is_not_asked_again(self):
        """没转的也看一眼变了没有：他在那个会话里自己回过了，就别再列出来问他。"""
        self.accepts({"c": {"推荐": "拿不准：三版都没看过，先看预览"}})
        said = "没转的里也有变了的：A2「【交接】工作台｜首页改版收尾」（收到了新消息（他在那边回了「选乙 就这版」），还没出新状态）"
        self.assertNotIn("没转的里也有变了的", self.relay("8", "都按推荐", "--bulk", "A3"))
        self.append("c", make_fixtures.user(self.now, 0, "选乙\n就这版"))
        self.assertIn(said, self.relay("1", "都按推荐", "--bulk", "A1"))

    def test_an_old_reply_is_not_taken_for_a_new_one(self):
        self.accepts()
        self.append("7", make_fixtures.user(self.now, 0, "Another Claude session sent a message:\n<cross-session-message>顺带告知</cross-session-message>"))
        self.assertIn("B1「插件｜图标替换」（收到了新消息，还没出新状态）", self.relay("1", "都按推荐", "--bulk", "A1"))

    def test_both_ways_at_once_is_refused(self):
        self.accepts()
        for said, words in (("A1 按推荐", "按推荐"), ("都按推荐", "都按推荐")):
            self.assertIn("只写 --each A1=", self.refuses(said, "--bulk", "A1", "--each", f"A1={words}"))

    def test_an_archived_or_answered_one_is_left_alone(self):
        self.accepts()
        os.remove(self.logs["1"])
        self.append("6", make_fixtures.user(self.now, 0, "放好了"))
        self.assertIn("找不到了", self.relay("38c", "都按推荐", *ALL, code=4))
        self.assertNotIn(self.ids["6"], inbox.load_ignored(self.dirs["inbox"]))


class Readback(Flow):
    def test_results_go_into_the_archive(self):
        self.accepts()
        self.assertEqual(run(self.dirs, "readback", "--sheet", self.path)[0], 2)  # 还没转达过
        self.relay("138c", "都按推荐", *ALL)
        self.append("1", make_fixtures.assistant(self.now, 0, make_fixtures.closing("已结束", "按案例一改好了。", "无。")))
        for bad in ("A1=发了", "A9=已送达", "A1"):
            self.assertEqual(run(self.dirs, "readback", "--sheet", self.path, "--sent", bad)[0], 2, bad)
        code, said = run(self.dirs, "readback", "--sheet", self.path, "--sent", "A1=已送达", "a3=排队", "--sent", "C1=没送达")
        self.assertEqual(code, 0, said)
        self.assertIn("已出新状态 1 / 4", said)
        for words in ("排队：不重发，列给他，请他去那个会话自己回「每分钟 60 次」", "没送达：不重发，列给他，请他去那个会话自己看过再回，代验结果不能当成他说的。"):
            self.assertIn(words, said)
        self.assertEqual(said.count("不重发"), 2)
        self.assertNotIn("不重发", run(self.dirs, "readback", "--sheet", self.path, "--sent", "A2=已送达")[1])      # 送到了，还没动静而已
        added = self.archive().split("## 回读（")[1]
        for words in (f"- A1 `{self.ids['1']}`：已送达；〔已结束〕按案例一改好了。", f"- A2 `{self.ids['c']}`：没写送达结果；还没动静",
                      f"- A3 `{self.ids['8']}`：排队；", f"- C1 `{self.ids['3']}`：没送达；"):
            self.assertIn(words, added)

    def test_what_did_not_arrive_is_his_own_words(self):
        self.accepts()
        self.relay("8", "A3 改成 30", "--each", "A3=改成 30")
        self.assertIn("自己回「改成 30」", run(self.dirs, "readback", "--sheet", self.path, "--sent", "A3=没送达")[1])

    def test_a_slow_readback_keeps_what_relay_wrote_meanwhile(self):
        self.accepts()
        self.relay("138c", "都按推荐", *ALL)
        late = ("D1 只合并", "--each", "D1=只合并", *LOOKED)

        def meanwhile(_):
            """回读等着的时候：他又回了一句，D1 转出去了；先前那几个也都做完了。"""
            self.relay("4", *late)
            for tag in "138c":
                self.append(tag, make_fixtures.assistant(self.now, 0, make_fixtures.closing("已结束", "做完了。", "无。")))

        with mock.patch.object(inbox.time, "sleep", meanwhile):
            code, said = run(self.dirs, "readback", "--sheet", self.path, "--sent", "A1=已送达", "--wait", "600")
        self.assertEqual((code, "已出新状态 4 / 4" in said), (0, True), said)
        marks = self.load()["转达"]
        self.assertEqual([[marks[self.ids[tag]].get(name) for name in ("编号", "那句话", "整句", "送达")] for tag in "14"], [["A1", "案例一", "都按推荐", "已送达"], ["D1", "只合并", "D1 只合并", None]])
        self.assertEqual(run(self.dirs, "readback", "--sheet", self.path, "--sent", "D1=排队")[0], 0)
        self.assertIn("D1（之前办过）", self.relay("", *late))  # 还在排队，也不给第二遍

    def test_the_old_way_still_works(self):
        since = ("--since", self.blank["快照"]["文件"])
        self.assertEqual(run(self.dirs, "readback", *since, "--ids", self.ids["1"])[0], 0)
        for argv in (since, ("--ids", self.ids["1"])):
            with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()) as said:
                run(self.dirs, "readback", *argv)
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn("the following arguments are required", said.getvalue())


class BrokenSheet(Flow):
    def broken(self, old, new, *words):
        """把填好的工作单改坏一处：list 要说清第几行、哪一栏，relay 也不许往下走，都不抛栈。"""
        self.fill(answers())
        text = read(self.path).replace(old, new)
        with open(self.path, "w") as handle:
            handle.write(text)
        code, said = run(self.dirs, "list", self.path)
        self.assertEqual(code, 1, said)
        for word in (f"第 {text[: text.index(new)].count(chr(10)) + 1} 行", *words):
            self.assertIn(word, said)
        self.relay("", "好", *ALL, code=2)

    def test_broken_json_names_the_line_and_the_field(self):
        self.broken("低：改配置就能调回来", '低："改"配置', "「风险」")

    def test_a_misspelled_field_names_the_line(self):
        self.broken('"风险": "低：改', '"风脸": "低：改', "接口｜限流方案", "「风脸」不是工作单的栏", "没碰硬清单、之后的消息\n")

    def test_not_a_sheet(self):
        for sheet, word in (([1, 2], "不是 collect 写的工作单"), ({"快照": {"文件": self.path + ".gone"}, "条目": []}, "打不开")):
            self.store(sheet)
            code, said = run(self.dirs, "list", self.path)
            self.assertEqual(code, 1, said)
            self.assertIn(word, said)


if __name__ == "__main__":
    unittest.main()
