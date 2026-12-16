#!/usr/bin/env python3
"""从 docs +history-list 的分页结果里，为备份时的 revision_id 选出回滚用的 history_version_id。

    lark-cli docs +history-list --as user --doc DOC --page-size 20 > history-1.json
    # has_more 为 true 时带 --page-token 继续存 history-2.json …
    python3 pick_history.py history-1.json [history-2.json …] --revision REV --backup-time 2026-12-16T05:00:00Z

规则（照 lark-doc/references/lark-doc-history.md）：
- 逐页找 revision_id 等于 REV 的记录；没找到且最后一页 has_more 为 true，必须继续翻页（退出码 3）；
- 命中在最后一页的页尾且 has_more 为 true，也要翻下一页收集相邻的同号记录（退出码 3）；
- 只有一条：输出它的 history_version_id；
- 多条：用 --backup-time（备份 fetch 的时间）选 edit_time 不晚于它的最新一条；
  没给时间、没有不晚于它的、或同一时刻有多条：不替用户选，列出候选（退出码 1）；
- 翻完仍没有：退出码 1，按 lark-doc 的 fallback 处理或交用户决定。

退出码：0 选定（标准输出最后一行是 history_version_id）；1 无法确定；2 输入读不了；3 还需要翻页。
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path


def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pages", nargs="+", help="+history-list 的输出，按翻页顺序")
    ap.add_argument("--revision", type=int, required=True, help="备份时 fetch 得到的 revision_id")
    ap.add_argument("--backup-time", help="备份 fetch 的时间（RFC3339），同号多条时用来消歧")
    a = ap.parse_args(argv)
    entries, has_more, last_page_entries = [], False, []
    try:
        for p in a.pages:
            d = json.loads(Path(p).read_text(encoding="utf-8"))
            data = d.get("data") if isinstance(d, dict) else None
            if d.get("ok") is not True or not isinstance(data, dict) or not isinstance(data.get("entries"), list):
                raise ValueError("%s 不是 docs +history-list 的输出" % p)
            entries.extend(data["entries"])
            last_page_entries = data["entries"]
            has_more = bool(data.get("has_more"))
        backup = parse_time(a.backup_time) if a.backup_time else None
    except (OSError, ValueError, KeyError, TypeError) as e:
        print("输入读不了：%s" % e)
        return 2

    hits = [e for e in entries if e.get("revision_id") == a.revision]
    if has_more and (not hits or (last_page_entries and last_page_entries[-1].get("revision_id") == a.revision)):
        print("还需要翻页：%s，带上一页的 page_token 继续 +history-list" %
              ("没找到 revision %d" % a.revision if not hits else "命中在页尾，下一页可能还有同号记录"))
        return 3
    if not hits:
        print("翻完也没有 revision %d 的历史记录：不能用 history-revert 回到它，按 lark-doc 的 fallback 处理或交用户决定" % a.revision)
        return 1
    if len(hits) == 1:
        print(hits[0]["history_version_id"])
        return 0
    cands = "\n".join("- history_version_id=%s revision_id=%s edit_time=%s" % (
        h.get("history_version_id"), h.get("revision_id"), h.get("edit_time")) for h in hits)
    if backup is None:
        print("同一个 revision 有 %d 条历史记录，没给 --backup-time，不替你选：\n%s" % (len(hits), cands))
        return 1
    try:
        timed = [(parse_time(h["edit_time"]), h) for h in hits]
    except (KeyError, ValueError) as e:
        print("历史记录的 edit_time 读不了：%s\n%s" % (e, cands))
        return 1
    before = [t for t in timed if t[0] <= backup]
    if not before:
        print("没有不晚于备份时间的记录，不替你选：\n%s" % cands)
        return 1
    latest = max(t for t, _ in before)
    chosen = [h for t, h in before if t == latest]
    if len(chosen) != 1:
        print("同一时刻有 %d 条记录，无法区分：\n%s" % (len(chosen), cands))
        return 1
    print("同一个 revision 有 %d 条记录，按备份时间选 edit_time=%s 的一条：" % (len(hits), chosen[0].get("edit_time")))
    print(chosen[0]["history_version_id"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
