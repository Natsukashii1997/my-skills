#!/usr/bin/env python3
"""找出作者在上次写入之后的手改，改写前必须全部保留。

    # 上次写入后回读保存的快照 vs 现在回读的快照
    python3 diff_handedits.py last-write.full.json now.full.json
    # 也可以拿改前改后两份快照核对「只动了该动的地方」
    python3 diff_handedits.py before.full.json after.full.json --ignore-tag hr

逐块比较「块类型＋关键样式＋可见文字」，块 ID 与修订号不参与比较。输出 unified diff：
「-」是上次写入时的样子，「+」是现在的样子。退出码：0 无差异，1 有差异，2 输入读不了。
"""

import argparse
import difflib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

BLOCK_TAGS = {"title", "h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "th", "td", "pre",
              "hr", "whiteboard", "img", "callout", "blockquote", "table", "grid", "sheet", "file"}
STYLE_ATTRS = ("emoji", "background-color", "border-color", "text-color", "type", "lang", "width")


def load(path):
    raw = Path(path).read_text(encoding="utf-8")
    if raw.lstrip().startswith("{"):
        d = json.loads(raw)
        if d.get("ok") is False:
            raise ValueError("fetch 响应 ok=false")
        raw = d["data"]["document"]["content"]
    raw = re.sub(r'\s(id|comment-refs)="[^"]*"', "", raw)
    return ET.fromstring("<root>%s</root>" % raw)


def inline_marks(node):
    """段内强调：加粗、红字、链接，转成可比较的标记。"""
    out = []
    for n in node.iter():
        if n is node:
            continue
        if n.tag in ("b", "strong"):
            out.append("**%s**" % "".join(n.itertext()))
        if n.tag == "span" and n.get("text-color"):
            out.append("{%s:%s}" % (n.get("text-color"), "".join(n.itertext())))
        if n.tag == "a":
            out.append("[%s](%s)" % ("".join(n.itertext()), n.get("href")))
    return out


def lines(root, ignore):
    out = []

    def walk(n, depth):
        for c in n:
            if c.tag in ignore:
                continue
            if c.tag in BLOCK_TAGS:
                attrs = " ".join("%s=%s" % (k, c.get(k)) for k in STYLE_ATTRS if c.get(k))
                if c.tag in ("p", "li", "th", "td", "pre", "title") or re.match(r"h\d", c.tag):
                    txt = re.sub(r"\s+", " ", "".join(c.itertext())).strip()
                    marks = inline_marks(c)
                    out.append("%s<%s%s> %s%s" % ("  " * depth, c.tag, " " + attrs if attrs else "",
                                                   txt, ("  ⟨%s⟩" % " ".join(marks)) if marks else ""))
                    continue
                if c.tag == "whiteboard":
                    out.append("%s<whiteboard token=%s>" % ("  " * depth, c.get("token")))
                    continue
                out.append("%s<%s%s>" % ("  " * depth, c.tag, " " + attrs if attrs else ""))
                walk(c, depth + 1)
            else:
                walk(c, depth)
    walk(root, 0)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--ignore-tag", action="append", default=[], help="比较时忽略的块类型，如 hr")
    ap.add_argument("--context", type=int, default=1)
    a = ap.parse_args(argv)
    try:
        b, c = load(a.before), load(a.after)
    except (OSError, ValueError, KeyError, ET.ParseError) as e:
        print("输入读不了：%s" % e)
        return 2
    lb, lc = lines(b, set(a.ignore_tag)), lines(c, set(a.ignore_tag))
    diff = list(difflib.unified_diff(lb, lc, "上次写入", "现在", n=a.context, lineterm=""))
    if not diff:
        print("无差异：%d 块一致" % len(lb))
        return 0
    changed = sum(1 for d in diff if d[:1] in "+-" and not d.startswith(("+++", "---")))
    print("\n".join(diff))
    print("\n共 %d 行差异。改写前把「+」行的手改全部并入新稿。" % changed)
    return 1


if __name__ == "__main__":
    sys.exit(main())
