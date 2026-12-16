#!/usr/bin/env python3
"""核对飞书画板的实际外框是否等于 SVG 的 viewBox。

飞书按画板里全部元素的外框缩放显示；外框比画布大，内容就会被压小、挤偏。
写入画板后：

    lark-cli whiteboard +query --as user --whiteboard-token TOKEN --output_as raw > board.raw.json
    python3 board_bbox.py board.raw.json --svg svg/name.svg      # 或 --size 1200 590

退出码：0 外框等于画布，1 不等，2 输入读不了。
"""

import argparse
import json
import re
import sys
from pathlib import Path


def bbox(nodes):
    xs0, ys0, xs1, ys1 = [], [], [], []
    for n in nodes:
        if not all(k in n for k in ("x", "y")):
            continue
        x, y = float(n["x"]), float(n["y"])
        w, h = float(n.get("width") or 0), float(n.get("height") or 0)
        xs0.append(x); ys0.append(y); xs1.append(x + w); ys1.append(y + h)
    if not xs0:
        return None
    return min(xs0), min(ys0), max(xs1), max(ys1)


def viewbox(svg):
    m = re.search(r'viewBox="([^"]+)"', Path(svg).read_text(encoding="utf-8"))
    if not m:
        raise ValueError("SVG 没有 viewBox")
    x, y, w, h = [float(v) for v in m.group(1).replace(",", " ").split()]
    return x, y, x + w, y + h


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("raw", help="whiteboard +query --output_as raw 的输出 JSON")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--svg")
    g.add_argument("--size", nargs=2, type=float, metavar=("W", "H"))
    ap.add_argument("--tol", type=float, default=1.0, help="允许误差，像素")
    a = ap.parse_args(argv)
    try:
        d = json.loads(Path(a.raw).read_text(encoding="utf-8"))
        if d.get("ok") is False:
            raise ValueError("query 响应 ok=false")
        nodes = d.get("data", {}).get("nodes", d.get("nodes"))
        if not isinstance(nodes, list):
            raise ValueError("找不到 data.nodes")
        want = viewbox(a.svg) if a.svg else (0.0, 0.0, a.size[0], a.size[1])
    except (OSError, ValueError, AttributeError) as e:
        print("输入读不了：%s" % e)
        return 2
    got = bbox(nodes)
    if got is None:
        print("画板里没有带坐标的节点（空板？）")
        return 1
    ok = all(abs(g - w) <= a.tol for g, w in zip(got, want))
    print("节点 %d 个；外框 [%.1f,%.1f → %.1f,%.1f]；画布 [%.0f,%.0f → %.0f,%.0f]：%s"
          % ((len(nodes),) + got + want + ("相等" if ok else "不等",)))
    if not ok:
        far = [n for n in nodes if "x" in n and (
            float(n["x"]) < want[0] - a.tol or float(n["y"]) < want[1] - a.tol or
            float(n["x"]) + float(n.get("width") or 0) > want[2] + a.tol or
            float(n["y"]) + float(n.get("height") or 0) > want[3] + a.tol)]
        for n in far[:8]:
            label = (n.get("text") or {}).get("text") or n.get("type")
            print("越界节点 %s %s：x=%.0f y=%.0f w=%.0f h=%.0f" % (
                n.get("id"), str(label)[:20], float(n["x"]), float(n["y"]),
                float(n.get("width") or 0), float(n.get("height") or 0)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
