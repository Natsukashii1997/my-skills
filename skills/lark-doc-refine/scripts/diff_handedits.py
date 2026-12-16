#!/usr/bin/env python3
"""找出作者在上次写入之后的手改，改写前必须全部保留。

    # 上次写入后的快照 vs 现在的快照（含画板内部内容）
    python3 diff_handedits.py last-write.full.json now.full.json \
        --boards-before boards-last/ --boards-after boards-now/
    # 核对改前改后「只动了该动的地方」
    python3 diff_handedits.py before.full.json after.full.json --ignore-tag hr

比较范围：
- 文档 XML 的每个块：块类型、全部属性（块 ID 除外，资源 token、列宽、分栏比例、颜色都算）、
  可见文字，以及段内每个行内元素的标签、属性和文字（加粗、斜体、颜色、链接、提及等）；
- 画板内部内容：XML 里只有画板 token，内容要另存。用
  `lark-cli whiteboard +query --as user --whiteboard-token T --output_as raw > DIR/T.json`
  给两边各存一份，传 --boards-before / --boards-after，逐板比较节点。

退出码：0 全部比较过且无差异；1 有差异；2 输入读不了；
3 XML 无差异，但有画板没比较内容（没给画板目录或缺某张板的快照）——结果未知，不能当作无差异，
  原地 overwrite 前必须补齐画板比较或改用局部块操作。
"""

import argparse
import difflib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

TEXT_BLOCKS = {"title", "p", "li", "th", "td", "pre", "h1", "h2", "h3", "h4", "h5", "h6",
               "checkbox"}
DROP_ATTRS = {"id", "comment-refs"}


def load(path):
    raw = Path(path).read_text(encoding="utf-8")
    if raw.lstrip().startswith("{"):
        d = json.loads(raw)
        if d.get("ok") is False:
            raise ValueError("fetch 响应 ok=false")
        raw = d["data"]["document"]["content"]
    raw = re.sub(r'\s(id|comment-refs)="[^"]*"', "", raw)
    return ET.fromstring("<root>%s</root>" % raw)


def attrs(el):
    items = sorted((k, v) for k, v in el.attrib.items() if k not in DROP_ATTRS)
    return " ".join("%s=%s" % kv for kv in items)


def inline_repr(node):
    """段内每个行内元素：标签＋属性＋文字。"""
    out = []
    for n in node.iter():
        if n is node:
            continue
        a = attrs(n)
        out.append("<%s%s>%s" % (n.tag, " " + a if a else "", "".join(n.itertext())))
    return out


def lines(root, ignore):
    out = []

    def walk(n, depth):
        for c in n:
            if c.tag in ignore:
                continue
            a = attrs(c)
            head = "%s<%s%s>" % ("  " * depth, c.tag, " " + a if a else "")
            if c.tag in TEXT_BLOCKS:
                txt = re.sub(r"\s+", " ", "".join(c.itertext())).strip()
                marks = inline_repr(c)
                out.append("%s %s%s" % (head, txt, ("  ⟨%s⟩" % " | ".join(marks)) if marks else ""))
            else:
                out.append(head)
                walk(c, depth + 1)
    walk(root, 0)
    return out


def board_tokens(root):
    return [w.get("token") for w in root.iter("whiteboard") if w.get("token")]


def board_nodes(path):
    """画板 raw 快照 → 可比较的节点行。

    节点的全部字段都参与比较，包括 id 和 z_index（图层顺序）；只把坐标取整。
    排序只是为了抵消服务端返回顺序的随机性（2026-12-16 实测同一画板两次查询节点顺序不同，
    保留 id、z_index 后排序结果完全一致），图层顺序由 z_index 表达，不会被排序抹掉。
    """
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    nodes = d.get("data", {}).get("nodes", d.get("nodes"))
    if not isinstance(nodes, list):
        raise ValueError("%s 里没有 data.nodes" % path)
    rows = []
    for n in nodes:
        m = dict(n)
        for k in ("x", "y", "width", "height"):
            if isinstance(m.get(k), (int, float)):
                m[k] = round(m[k])
        rows.append(json.dumps(m, ensure_ascii=False, sort_keys=True))
    return sorted(rows)


def compare_boards(tokens_a, tokens_b, dir_a, dir_b):
    """返回 (差异行, 未比较的 token)。"""
    diffs, unknown = [], []
    for t in sorted(set(tokens_a) & set(tokens_b)):
        pa, pb = (Path(dir_a) / ("%s.json" % t)) if dir_a else None, (Path(dir_b) / ("%s.json" % t)) if dir_b else None
        if not pa or not pb or not pa.exists() or not pb.exists():
            unknown.append(t)
            continue
        na, nb = board_nodes(pa), board_nodes(pb)
        if na != nb:
            d = list(difflib.unified_diff(na, nb, "画板 %s 上次" % t, "画板 %s 现在" % t, n=0, lineterm=""))
            diffs.extend(d[:40] + (["…（画板 %s 还有 %d 行差异）" % (t, len(d) - 40)] if len(d) > 40 else []))
    return diffs, unknown


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--ignore-tag", action="append", default=[], help="比较时忽略的块类型，如 hr")
    ap.add_argument("--boards-before", help="before 一侧的画板 raw 快照目录（<token>.json）")
    ap.add_argument("--boards-after", help="after 一侧的画板 raw 快照目录")
    ap.add_argument("--context", type=int, default=1)
    a = ap.parse_args(argv)
    try:
        b, c = load(a.before), load(a.after)
        board_diff, unknown = compare_boards(board_tokens(b), board_tokens(c), a.boards_before, a.boards_after)
    except (OSError, ValueError, KeyError, ET.ParseError, json.JSONDecodeError) as e:
        print("输入读不了：%s" % e)
        return 2
    lb, lc = lines(b, set(a.ignore_tag)), lines(c, set(a.ignore_tag))
    diff = list(difflib.unified_diff(lb, lc, "上次写入", "现在", n=a.context, lineterm=""))
    if diff:
        print("\n".join(diff))
    if board_diff:
        print("\n".join(board_diff))
    changed = sum(1 for d in diff + board_diff if d[:1] in "+-" and not d.startswith(("+++", "---")))
    if unknown:
        print("未比较画板内容：%s（缺 raw 快照）。结果未知，不能当作无差异。" % ", ".join(unknown))
    if changed:
        print("\n共 %d 行差异。改写前把「+」行的手改全部并入新稿。" % changed)
        return 1
    if unknown:
        return 3
    print("无差异：%d 块一致，画板 %d 张已比较" % (len(lb), len(set(board_tokens(b)) & set(board_tokens(c)))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
