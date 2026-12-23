#!/usr/bin/env python3
"""按 references/writing-standards.md 自检飞书文档的版式与行文。

输入：组装好的 DocxXML 文件，或 `lark-cli docs +fetch --detail full` 保存的 JSON。

    python3 lint_docxml.py doc.xml
    python3 lint_docxml.py readback.json --compare doc.xml --key "关键段落片段"
    python3 lint_docxml.py doc.xml --profile refine      # 精修别人的文档：不要求文首块和核心问题
    python3 lint_docxml.py doc.xml --profile format      # 只美化：只查呈现，不查违规词（文字不许动）

退出码：0 无错误（可能有提醒），1 有错误，2 输入读不了。
只做确定性检查；通过不等于内容合格，正文仍要人读。--compare 是回读抽检（标题、文字块数、
画板/表格/分割线数、链接、关键段落），不是全文保真证明；全文差异用 diff_handedits.py。
"""

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

RED_VALUES = {"rgb(216,57,49)", "#d83931", "red"}
CALLOUTS = {
    "📖": ("定义", "rgb(240,244,255)", "rgb(130,167,252)"),
    "💡": ("提示", "rgb(245,246,247)", "rgb(222,224,227)"),
    "🤔": ("课前提问", "rgb(254,255,240)", "rgb(255,242,88)"),
    "🚫": ("红线与边界", "rgb(255,241,240)", "rgb(251,191,188)"),
    "🔍": ("分析或推断", "rgb(245,246,247)", "rgb(222,224,227)"),
    "📍": ("分部横幅", "rgb(240,244,255)", "rgb(130,167,252)"),
    "🧭": ("分部横幅（旧写法，飞书存成 💡）", "rgb(240,244,255)", "rgb(130,167,252)"),
    "💬": ("Prompt 示例", "rgb(245,246,247)", "rgb(222,224,227)"),
    "✅": ("对比案例：好", "rgb(240,251,239)", "rgb(142,224,133)"),
    "⛔": ("对比案例：差", "rgb(254,241,241)", "rgb(249,142,139)"),
}
# 违规词：(词, 说明)。只查正文可见文字，代码块除外。
BANNED = [
    ("见第", "章节跳转"), ("详见", "章节跳转"), ("下一章", "章节跳转"), ("上一章", "章节跳转"),
    ("本章将", "章节导读"), ("导读", "课程导读"), ("阅读说明", "阅读说明"),
    ("小结", "小结框或小结段"), ("分钟", "时长"),
    ("！", "感叹号"), ("!", "感叹号"), ("。。", "重复标点"), ("，，", "重复标点"),
]
# 飞书写入后的归一（2026-12-16 实测）：callout 不支持 🧭 等部分 emoji，存成 💡 且保留蓝底，
# 所以分部横幅改用 📍；🧭 写成的旧横幅回读为 💡 蓝底，仍视为分部横幅。
# 🚫 的底色与边框被归一成下面的值。回读时这些写法视为合规。
STORED_ALIASES = {
    "🚫": {("rgb(254,241,241)", "rgb(222,224,227)")},
}
PART_RE = re.compile(r"^第[一二三四五六七八九十0-9]+部分")


class Finding:
    def __init__(self):
        self.errors, self.warns = [], []

    def err(self, code, msg):
        self.errors.append("ERROR %s：%s" % (code, msg))

    def warn(self, code, msg):
        self.warns.append("WARN  %s：%s" % (code, msg))


def load(path):
    raw = Path(path).read_text(encoding="utf-8")
    s = raw.lstrip()
    if s.startswith("{"):
        d = json.loads(s)
        if d.get("ok") is False:
            raise ValueError("fetch 响应 ok=false")
        content = d.get("data", {}).get("document", {}).get("content")
        if content is None:
            raise ValueError("JSON 里没有 data.document.content")
        raw = content
    raw = re.sub(r'\s(id|comment-refs)="[^"]*"', "", raw)
    try:
        root = ET.fromstring("<root>%s</root>" % raw)
    except ET.ParseError as e:
        raise ValueError("XML 解析失败：%s" % e)
    return root


def norm_color(v):
    return re.sub(r"\s+", "", (v or "").lower())


def vis(node):
    return re.sub(r"\s+", " ", "".join(node.itertext())).strip()


def short(s, n=24):
    return s if len(s) <= n else s[:n] + "…"


def blocks(root):
    """顶层块序列（忽略空白文本）。"""
    return [c for c in list(root)]


def lint(root, profile, extra_banned=(), core_exempt=(), allow=()):
    f = Finding()
    top = blocks(root)
    tags = [b.tag for b in top]
    stats = Counter(n.tag for n in root.iter())
    links = [a.get("href") for a in root.iter("a") if a.get("href")]

    # 1 标题：主题｜副标题
    t = root.find("title")
    title = vis(t) if t is not None else ""
    if not title:
        f.warn("TITLE_MISSING", "没有 <title>；用 docs +create --title 传入时可忽略")
    elif "｜" not in title:
        f.warn("TITLE_NO_BAR", "标题「%s」没有「主题｜副标题」竖线结构" % title)

    body = [b for b in top if b.tag != "title"]

    # 2 文首信息块
    if profile == "full":
        if not body or body[0].tag != "blockquote":
            f.err("HEADER_MISSING", "文首第一块应是引用块（文档定位、目标、负责人、版本号、最近更新）")
        else:
            txt = vis(body[0])
            for k in ("文档定位", "负责人", "版本号", "最近更新"):
                if k not in txt:
                    f.err("HEADER_FIELD", "文首引用块缺「%s」" % k)
            if "目标" not in txt:
                f.err("HEADER_FIELD", "文首引用块缺「学习目标」或「目标」")
            if len(body) < 2 or body[1].tag != "hr":
                f.err("HEADER_HR", "文首引用块后应紧跟一条分割线")

    # 3、4 一级标题：前有分割线（或 hr＋分部横幅），后接核心问题
    for i, b in enumerate(body):
        if b.tag != "h1":
            continue
        name = vis(b)
        prev = body[i - 1] if i >= 1 else None
        prev2 = body[i - 2] if i >= 2 else None
        if prev is not None and prev.tag == "hr":
            if prev2 is not None and is_part(prev2):
                f.err("HR_BETWEEN_PART_H1", "「%s」：分割线夹在分部横幅和一级标题之间，应放在横幅前面" % name)
        elif prev is not None and is_part(prev):
            if prev2 is None or prev2.tag != "hr":
                f.err("PART_NO_HR", "「%s」前的分部横幅前面没有分割线" % name)
        else:
            f.err("H1_NO_HR", "一级标题「%s」前没有分割线" % name)
        if profile == "full" and name not in core_exempt:
            nxt = body[i + 1] if i + 1 < len(body) else None
            if nxt is None or nxt.tag != "blockquote" or not vis(nxt).startswith("核心问题"):
                f.err("CORE_MISSING", "一级标题「%s」下第一块不是「核心问题」引用块（可用 --core-exempt 豁免）" % name)
        if re.search(r"[？?]$", name):
            f.warn("H1_QUESTION", "章名「%s」是问句，应改成名词性全称" % name)
    for i, b in enumerate(body):
        if is_part(b) and (i == 0 or body[i - 1].tag != "hr"):
            f.err("PART_NO_HR", "分部横幅「%s」前没有分割线" % short(vis(b)))

    # 5、6 高亮块语义与配色
    for c in root.iter("callout"):
        e = c.get("emoji", "")
        bg, bd = norm_color(c.get("background-color")), norm_color(c.get("border-color"))
        if e not in CALLOUTS:
            f.warn("CALLOUT_UNKNOWN", "高亮块 %s「%s」不在语义表里" % (e or "(无 emoji)", short(vis(c))))
            continue
        label, want_bg, want_bd = CALLOUTS[e]
        if PART_RE.match(vis(c)) and e in ("📍", "🧭", "💡") and (bg, bd) == CALLOUTS["📍"][1:]:
            if e != "📍":
                f.warn("PART_EMOJI", "分部横幅「%s」用的是 %s，标准是 📍（旧文档可不改）" % (short(vis(c)), e))
            continue
        if (bg, bd) in STORED_ALIASES.get(e, set()):
            continue
        if bg != want_bg or bd != want_bd:
            f.warn("CALLOUT_COLOR", "%s %s「%s」配色 %s/%s，标准是 %s/%s"
                   % (e, label, short(vis(c)), bg, bd, want_bg, want_bd))
        if e == "📖":
            # 每段一个术语：「术语：一句话定义」，可附英文名或简称；不放列表和原理
            bad = any(k.tag != "p" for k in c)
            for k in c:
                if k.tag == "p":
                    t = vis(k)
                    head = t[:30]
                    n = len(re.findall(r"[。；]", t.rstrip("。；"))) + 1
                    if "：" not in head or n > 2:
                        bad = True
            if bad:
                f.warn("DEF_NOT_ONE_SENTENCE", "定义框「%s」应是「术语：一句话定义」，原理、列表写在框外" % short(vis(c)))
        if PART_RE.match(vis(c)) and e != "📍":
            f.warn("PART_EMOJI", "分部横幅「%s」用的是 %s，标准是 📍" % (short(vis(c)), e))

    # 7 红字：加粗；节制使用，一段超过一处时提醒（默认建议，不是硬性规则）
    for blk in list(root.iter("p")) + list(root.iter("li")):
        reds = [s for s in blk.iter("span") if norm_color(s.get("text-color")) in RED_VALUES]
        if len(reds) > 1:
            f.warn("RED_OVERUSE", "一段里有 %d 处红字，确认都是关键结论：「%s」" % (len(reds), short(vis(blk), 30)))
    parent = {ch: p for p in root.iter() for ch in p}
    for s in root.iter("span"):
        if norm_color(s.get("text-color")) in RED_VALUES:
            p = parent.get(s)
            if p is None or p.tag not in ("b", "strong") and not any(x.tag in ("b", "strong") for x in s):
                f.warn("RED_NOT_BOLD", "红字「%s」没有加粗" % short(vis(s)))

    # 8 表格
    for n, tb in enumerate(root.iter("table"), 1):
        if tb.find("colgroup") is None:
            f.warn("TABLE_NO_WIDTH", "第 %d 张表没有设列宽 colgroup" % n)
        ths = list(tb.iter("th"))
        if ths and any("gray" not in (th.get("background-color") or "") and
                       "245,246,247" not in norm_color(th.get("background-color")) for th in ths):
            f.warn("TABLE_HEAD", "第 %d 张表表头不是浅灰底" % n)
        tds = list(tb.iter("td"))
        if tds and any(td.get("vertical-align") != "top" for td in tds):
            f.warn("TABLE_VALIGN", "第 %d 张表有单元格没设 vertical-align=\"top\"" % n)

    # 9 代码块
    for pre in root.iter("pre"):
        if not pre.get("lang"):
            f.warn("CODE_NO_LANG", "代码块没标语言（如 plaintext）")
        if re.search(r"[<>&]", "".join(pre.itertext())):
            f.err("CODE_ENTITY", "代码块里有 < > &，飞书会原样显示实体：「%s」" % short(vis(pre)))

    # 10 画板：新写的画板必须是 SVG；回读里带 token 的是已写入的画板，不看 type
    for wb in root.iter("whiteboard"):
        if wb.get("token"):
            continue
        if (wb.get("type") or "").lower() != "svg":
            f.err("WB_NOT_SVG", "画板类型是 %s，标准是 SVG" % (wb.get("type") or "(未写)"))
        elif not wb.get("path"):
            f.err("WB_NO_SOURCE", "SVG 画板没有 path 指向源文件")

    # 11 违规词（代码块不查；只美化不改文字，所以 format 档不查）
    text = visible_text(root)
    for w, why in ([] if profile == "format" else list(BANNED) + [(w, "自定义") for w in extra_banned]):
        if w in allow:
            continue
        for m in re.finditer(re.escape(w), text):
            ctx = text[max(0, m.start() - 12): m.end() + 12].replace("\n", " ")
            f.err("BANNED_WORD", "「%s」（%s）：…%s…" % (w, why, ctx))

    summary = {
        "title": title,
        "h1": stats["h1"], "h2": stats["h2"], "h3": stats["h3"],
        "hr": stats["hr"], "whiteboard": stats["whiteboard"], "table": stats["table"],
        "callout": stats["callout"], "code": stats["pre"], "links": len(links),
        "chars": len(re.sub(r"\s", "", text)),
    }
    return f, summary


def is_part(b):
    return b.tag == "callout" and (b.get("emoji") in ("📍", "🧭") or bool(PART_RE.match(vis(b))))


def visible_text(root):
    out = []

    def walk(n):
        if n.tag == "pre":
            return
        if n.text:
            out.append(n.text)
        for c in n:
            walk(c)
            if c.tail:
                out.append(c.tail)
        if n.tag in ("p", "li", "h1", "h2", "h3", "h4", "title", "th", "td"):
            out.append("\n")
    walk(root)
    return "".join(out)


def root_title(root):
    t = root.find("title")
    return vis(t) if t is not None else ""


def text_block_count(root):
    return sum(1 for n in root.iter() if n.tag in ("p", "li", "th", "td", "pre", "h1", "h2", "h3", "h4", "checkbox"))


def outline(root):
    return [(n.tag, vis(n)) for n in root.iter() if n.tag in ("h1", "h2", "h3")]


def compare(a_root, b_root, keys):
    """回读核对：标题、画板数、链接数、关键段落。a=本次回读，b=本地组装稿。"""
    f = Finding()
    ta0, tb0 = root_title(a_root), root_title(b_root)
    if tb0 and ta0 != tb0:
        f.err("TITLE_DIFF", "文档标题：回读「%s」，本地「%s」" % (ta0, tb0))
    na, nb = text_block_count(a_root), text_block_count(b_root)
    if na != nb:
        f.err("COUNT_DIFF", "文字块数：回读 %d，本地 %d" % (na, nb))
    oa, ob = outline(a_root), outline(b_root)
    if oa != ob:
        sa, sb = set(oa), set(ob)
        for x in ob:
            if x not in sa:
                f.err("OUTLINE_MISSING", "回读缺标题 %s「%s」" % x)
        for x in oa:
            if x not in sb:
                f.err("OUTLINE_EXTRA", "回读多出标题 %s「%s」" % x)
        if not f.errors:
            f.err("OUTLINE_ORDER", "标题顺序与本地稿不一致")
    for tag, name in (("whiteboard", "画板"), ("table", "表格"), ("hr", "分割线")):
        ca, cb = sum(1 for _ in a_root.iter(tag)), sum(1 for _ in b_root.iter(tag))
        if ca != cb:
            f.err("COUNT_DIFF", "%s数：回读 %d，本地 %d" % (name, ca, cb))
    la = sorted(a.get("href") for a in a_root.iter("a") if a.get("href"))
    lb = sorted(a.get("href") for a in b_root.iter("a") if a.get("href"))
    if la != lb:
        f.err("LINK_DIFF", "链接：回读 %d 个，本地 %d 个，差异 %s"
              % (len(la), len(lb), sorted(set(la) ^ set(lb))[:5]))
    ta, tb = visible_text(a_root), visible_text(b_root)
    for k in keys:
        if k not in tb:
            f.warn("KEY_NOT_IN_LOCAL", "关键段落「%s」本地稿里也没有" % short(k))
        if k not in ta:
            f.err("KEY_MISSING", "回读里找不到关键段落「%s」" % short(k))
    return f


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--profile", choices=["full", "refine", "format"], default="full",
                    help="full：新建与整篇重写，查全部规范；refine：精修别人的文档，不要求文首块与核心问题；"
                         "format：只美化，另外不查违规词")
    ap.add_argument("--ban", action="append", default=[], help="追加违规词，可重复")
    ap.add_argument("--allow", action="append", default=[], help="本篇允许出现的违规词（如业务文档里的「分钟」），可重复")
    ap.add_argument("--core-exempt", action="append", default=[], help="不要求核心问题的一级标题，如「学习巩固」")
    ap.add_argument("--compare", help="本地组装稿（XML），用于回读核对")
    ap.add_argument("--key", action="append", default=[], help="回读必须出现的关键段落片段，可重复")
    a = ap.parse_args(argv)
    try:
        root = load(a.input)
        other = load(a.compare) if a.compare else None
    except (OSError, ValueError) as e:
        print("输入读不了：%s" % e)
        return 2
    f, s = lint(root, a.profile, a.ban, a.core_exempt, a.allow)
    print("统计：" + "，".join("%s=%s" % kv for kv in s.items()))
    if other is not None:
        print("回读抽检（不是全文保真证明，全文差异用 diff_handedits.py）")
        c = compare(root, other, a.key)
        f.errors += c.errors
        f.warns += c.warns
    for line in f.errors + f.warns:
        print(line)
    print("结果：%s（%d 错误，%d 提醒）" % ("不通过" if f.errors else "通过", len(f.errors), len(f.warns)))
    return 1 if f.errors else 0


if __name__ == "__main__":
    sys.exit(main())
