#!/usr/bin/env python3
"""原地整篇 overwrite 前的放行关卡。不过就不许 overwrite，改用局部块操作。

    python3 overwrite_guard.py backup-revN.full.json new.xml \
        --handedits-exit 0 [--drop-board TOKEN ...]

overwrite 会清空并重建全文（lark-doc 说明；2026-12-16 实测画板 token 换新）。下面任何一条
成立都拦下：

1. 当前文档的 reference_map 不为空（评论锚点等），重建后会丢；
2. 当前文档有图片、视频、附件、嵌入表格或多维表格、同步块、提及等资源块，或有本脚本不认识的块，
   overwrite 能否原样保留未验证；
3. 当前文档有画板，而 diff_handedits.py（带 --boards-before/--boards-after）没有以退出码 0
   确认画板内容自上次写入后没被改过（--handedits-exit 传它的退出码）；
4. 当前文档的画板，新稿既没有对应数量的 SVG 重画，也没有用 --drop-board 声明删掉；
5. 新稿里有画板没给 SVG 源（只能是 type="svg" 且带 path）。

退出码：0 可以 overwrite；1 拦下；2 输入读不了。放行只说明这些机械条件满足，不代替保真核对。
"""

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

PLAIN = {
    "root", "title", "p", "li", "ul", "ol", "b", "strong", "em", "i", "u", "s", "del", "span", "a",
    "br", "code", "pre", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "callout", "hr",
    "table", "colgroup", "col", "thead", "tbody", "tr", "th", "td", "grid", "column", "checkbox",
    "sub", "sup", "whiteboard",
}


def load_current(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("ok") is False:
        raise ValueError("fetch 响应 ok=false")
    doc = d["data"]["document"]
    raw = re.sub(r'\s(id|comment-refs)="[^"]*"', "", doc["content"])
    return ET.fromstring("<root>%s</root>" % raw), doc.get("reference_map") or {}


def load_draft(path):
    raw = Path(path).read_text(encoding="utf-8")
    return ET.fromstring("<root>%s</root>" % raw)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("current", help="改前完整回读的 fetch JSON（--detail full）")
    ap.add_argument("draft", help="准备 overwrite 的新稿 DocxXML")
    ap.add_argument("--handedits-exit", type=int, required=True,
                    help="diff_handedits.py 上次写入快照 vs 当前（带画板目录）的退出码；0 才算画板没被改过")
    ap.add_argument("--drop-board", action="append", default=[], help="用户同意删掉的现有画板 token，可重复")
    a = ap.parse_args(argv)
    try:
        cur, refmap = load_current(a.current)
        new = load_draft(a.draft)
    except (OSError, ValueError, KeyError, ET.ParseError, json.JSONDecodeError) as e:
        print("输入读不了：%s" % e)
        return 2

    block = []
    ref_kinds = {k: (len(v) if isinstance(v, (dict, list)) else 1) for k, v in refmap.items() if v}
    if ref_kinds:
        block.append("当前文档 reference_map 不为空 %s（评论锚点等），overwrite 后会丢" % ref_kinds)

    others = Counter(n.tag for n in cur.iter() if n.tag not in PLAIN)
    if others:
        block.append("当前文档有资源块或未知块 %s，overwrite 能否保留未验证" % dict(others))

    cur_boards = [w.get("token") for w in cur.iter("whiteboard")]
    if cur_boards and a.handedits_exit != 0:
        block.append("当前有 %d 张画板，但 diff_handedits 退出码是 %d：画板内容没确认未改（3=未比较，1=有手改）"
                     % (len(cur_boards), a.handedits_exit))
    if a.handedits_exit == 1:
        block.append("diff_handedits 报有手改：先把手改并入新稿，重新回读后再跑一次，退出码 0 才放行")

    new_boards = list(new.iter("whiteboard"))
    bad_new = [w.attrib for w in new_boards if (w.get("type") or "").lower() != "svg" or not w.get("path")]
    if bad_new:
        block.append("新稿里有 %d 张画板不是带 path 的 SVG：%s" % (len(bad_new), bad_new[:3]))
    keep = [t for t in cur_boards if t not in a.drop_board]
    if len(new_boards) < len(keep):
        block.append("当前有 %d 张画板（不含声明删除的 %d 张），新稿只重画了 %d 张"
                     % (len(cur_boards), len(cur_boards) - len(keep), len(new_boards)))

    print("当前文档：画板 %d 张，资源/未知块 %s，reference_map %s；新稿画板 %d 张"
          % (len(cur_boards), dict(others) or "无", ref_kinds or "空", len(new_boards)))
    if block:
        for b in block:
            print("拦下：" + b)
        print("结果：不能 overwrite。改用区间 block_replace / block_move_after 绕开这些块（飞书执行参考第 2 节）。")
        return 1
    print("结果：可以 overwrite（机械条件满足；保真仍要人工核对）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
