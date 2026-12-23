#!/usr/bin/env python3
"""原地整篇 overwrite 前的放行关卡。不过就不许 overwrite，改用局部块操作。

    python3 collect_evidence.py --doc DOC_URL --out ./ev-now
    python3 overwrite_guard.py --baseline ./ev-after-write --manifest ./ev-now new.xml [--drop-board TOKEN ...]

手改比较由本脚本自己执行（diff_handedits 比较 --baseline 与 --manifest 两份证据），不接受外部传入的退出码；
两份证据必须是同一篇文档、同一身份，哈希都对得上，而且必须是两次独立取证：capture_id 不同、
基线的 capture_time 早于当前（同一目录、复制的目录都会被拒，退出码 2）。
没有上次写入后的证据（--baseline）就不能 overwrite。

只认 collect_evidence.py 的清单：全文、全部评论（--solved-status all，逐页取到 has_more=false，
每页 file_token 等于这篇文档）、全部画板快照都由它亲自取、核对过身份，本脚本再核一遍：
清单与全文是同一篇文档、每个文件的 identity 与清单一致、评论查询参数确实是 --solved-status all、
全文里的每张画板都有快照。默认只列未解决评论，fetch 的 reference_map 也不含已解决评论
（2026-12-16 实测：某文档 reference_map 2 条、全部评论 7 条），所以必须用清单里的全量评论。

overwrite 会清空并重建全文（lark-doc 说明；2026-12-16 实测画板 token 换新）。下面任何一条
成立都拦下：

1. 本脚本执行的手改比较不是退出码 0（1=有手改，2=证据读不了、不是同一文档或身份、哈希不符，3=画板没比较）；
2. 当前文档有评论（任何解决状态），或有 comment-refs 锚点，或 reference_map 不为空；
3. 当前文档有图片、视频、附件、嵌入表格或多维表格、同步块、提及等资源块，或有本脚本不认识的块；
4. 当前文档的画板，新稿既没有对应数量的 SVG 重画，也没有用 --drop-board 声明删掉；
5. 新稿里有画板不是带 path 的 SVG。

清单或其中文件读不了、对不上（文档 ID、身份、评论参数、缺页、缺画板快照、全文是 <fragment>）
一律退出码 2，不放行。

退出码：0 可以 overwrite；1 拦下；2 输入读不了或不完整。放行只说明这些机械条件满足，不代替保真核对。
"""

import argparse
import contextlib
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_evidence import capture_time, load_manifest, load_pages, read_evidence  # noqa: E402
import diff_handedits  # noqa: E402

PLAIN = {
    "root", "title", "p", "li", "ul", "ol", "b", "strong", "em", "i", "u", "s", "del", "span", "a",
    "br", "code", "pre", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "callout", "hr",
    "table", "colgroup", "col", "thead", "tbody", "tr", "th", "td", "grid", "column", "checkbox",
    "sub", "sup", "whiteboard",
}
BAD_FLAGS = {"truncated", "istruncated", "partial", "ispartial", "incomplete", "isfragment"}


class Incomplete(ValueError):
    pass


def flag_scan(value):
    if isinstance(value, dict):
        for k, v in value.items():
            if k.lower().replace("_", "").replace("-", "") in BAD_FLAGS and v not in (None, False, "", [], {}):
                raise Incomplete("当前文档响应带有不完整标记 %s" % k)
            flag_scan(v)
    elif isinstance(value, list):
        for v in value:
            flag_scan(v)


def load_current(path, identity, doc_id):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("ok") is not True:
        raise Incomplete("当前文档 fetch 响应不是 ok=true")
    if d.get("identity") != identity:
        raise Incomplete("全文的身份是 %r，清单是 %r" % (d.get("identity"), identity))
    flag_scan(d.get("data"))
    doc = d["data"]["document"]
    if doc.get("document_id") != doc_id:
        raise Incomplete("全文的 document_id=%s 与清单 %s 不是同一篇" % (doc.get("document_id"), doc_id))
    content = doc.get("content")
    if not isinstance(content, str) or not content.strip():
        raise Incomplete("当前文档没有 content")
    if re.match(r"\s*<fragment\b", content):
        raise Incomplete("当前文档 content 是 <fragment>，不是完整全文（用 --detail full 且不加 scope 重新 fetch）")
    anchors = len(re.findall(r'\scomment-refs="[^"]+"', content))
    raw = re.sub(r'\s(id|comment-refs)="[^"]*"', "", content)
    return ET.fromstring("<root>%s</root>" % raw), doc.get("reference_map") or {}, anchors


def load_comments(m, root):
    c = m["comments"]
    args = c.get("args") or []
    if c.get("solved_status") != "all" or "--solved-status" not in args \
            or args[args.index("--solved-status") + 1] != "all":
        raise Incomplete("清单里的评论不是用 --solved-status all 查的")
    try:
        pages = load_pages(m, root, "comments", "items", comments=True)
    except ValueError as e:
        raise Incomplete("评论清单不可信：%s" % e)
    items = []
    for data in pages:
        if data.get("file_token") != m["document_id"]:
            raise Incomplete("评论页的 file_token=%s，不是这篇文档" % data.get("file_token"))
        items.extend(data["items"])
    return items


def load_draft(path):
    raw = Path(path).read_text(encoding="utf-8")
    return ET.fromstring("<root>%s</root>" % raw)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", required=True, help="collect_evidence.py 的证据目录或 manifest.json（改写前取的）")
    ap.add_argument("draft", help="准备 overwrite 的新稿 DocxXML")
    ap.add_argument("--baseline", required=True, help="上次写入后取的证据目录（ev-after-write）")
    ap.add_argument("--drop-board", action="append", default=[], help="用户同意删掉的现有画板 token，可重复")
    a = ap.parse_args(argv)
    try:
        m, root = load_manifest(a.manifest)
        bm, _ = load_manifest(a.baseline)
        if bm["capture_id"] == m["capture_id"]:
            raise Incomplete("--baseline 与 --manifest 是同一次取证（capture_id 相同），不能当作上次写入后的基线")
        if not capture_time(bm) < capture_time(m):
            raise Incomplete("基线取证时间 %s 不早于当前取证 %s" % (bm["capture_time"], m["capture_time"]))
        if bm["document_id"] != m["document_id"]:
            raise Incomplete("基线与当前证据不是同一篇文档")
        cur, refmap, anchors = load_current(root / m["backup"], m["identity"], m["document_id"])
        comments = load_comments(m, root)
        missing = [t for t in (w.get("token") for w in cur.iter("whiteboard")) if t not in m["boards"]]
        if missing:
            raise Incomplete("清单缺这些画板的快照：%s" % missing)
        new = load_draft(a.draft)
    except (OSError, ValueError, KeyError, TypeError, IndexError, ET.ParseError) as e:
        print("输入读不了或不完整：%s" % e)
        print("结果：不能 overwrite。")
        return 2

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        handedits_exit = diff_handedits.main([a.baseline, a.manifest])
    block = []
    if handedits_exit != 0:
        block.append("手改比较（%s → %s）退出码 %d（1=有手改，2=证据读不了或不是同一文档/身份/哈希不符，3=画板没比较）：%s"
                     % (a.baseline, a.manifest, handedits_exit, buf.getvalue().strip().splitlines()[-1:]))

    if comments:
        solved = sum(1 for c in comments if c.get("is_solved"))
        block.append("当前文档有 %d 条评论（其中已解决 %d 条），overwrite 后锚点会丢" % (len(comments), solved))
    if anchors:
        block.append("当前文档正文有 %d 处评论锚点 comment-refs" % anchors)
    ref_kinds = {k: (len(v) if isinstance(v, (dict, list)) else 1) for k, v in refmap.items() if v}
    if ref_kinds:
        block.append("当前文档 reference_map 不为空 %s，overwrite 后会丢" % ref_kinds)

    others = Counter(n.tag for n in cur.iter() if n.tag not in PLAIN)
    if others:
        block.append("当前文档有资源块或未知块 %s，overwrite 能否保留未验证" % dict(others))

    cur_boards = [w.get("token") for w in cur.iter("whiteboard")]
    new_boards = list(new.iter("whiteboard"))
    bad_new = [w.attrib for w in new_boards if (w.get("type") or "").lower() != "svg" or not w.get("path")]
    if bad_new:
        block.append("新稿里有 %d 张画板不是带 path 的 SVG：%s" % (len(bad_new), bad_new[:3]))
    keep = [t for t in cur_boards if t not in a.drop_board]
    if len(new_boards) < len(keep):
        block.append("当前有 %d 张画板（不含声明删除的 %d 张），新稿只重画了 %d 张"
                     % (len(cur_boards), len(cur_boards) - len(keep), len(new_boards)))

    print("当前文档：画板 %d 张，资源/未知块 %s，评论 %d 条，锚点 %d 处，reference_map %s；新稿画板 %d 张"
          % (len(cur_boards), dict(others) or "无", len(comments), anchors, ref_kinds or "空", len(new_boards)))
    if block:
        for b in block:
            print("拦下：" + b)
        print("结果：不能 overwrite。改用区间 block_replace / block_move_after 绕开这些块（飞书执行参考第 2 节）。")
        return 1
    print("结果：可以 overwrite（机械条件满足；保真仍要人工核对）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
