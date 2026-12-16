#!/usr/bin/env python3
"""从 docs +history-list 的分页结果里，为备份时的 revision_id 选出回滚用的 history_version_id。

    python3 collect_evidence.py --doc DOC --out ./ev-now     # 取全部历史页、记 revision 与取证时间
    python3 pick_history.py --manifest ./ev-now

只认 collect_evidence.py 的清单：历史页按清单记录的取回顺序读（不靠文件名排序），
revision_id 与备份时间都取自清单。读之前用 collect_evidence.load_pages 核对页链：每页 ok、身份、
has_more 必须是布尔值，非末页 has_more 为 true 且下一页请求用的正是本页返回的 page_token，
末页 has_more 为 false；任一不符按证据不可信处理（退出码 2）。

规则（照 lark-doc/references/lark-doc-history.md）：
- 逐页找 revision_id 等于清单 revision 的记录；
- 命中记录的 history_version_id 为空或不是字符串：退出码 2；
- 只有一条：输出它的 history_version_id；
- 多条：用清单的取证时间选 edit_time 不晚于它的最新一条；
  没有不晚于它的、或同一时刻有多条：不替用户选，列出候选（退出码 1）；
- 翻完仍没有：退出码 1，按 lark-doc 的 fallback 处理或交用户决定。

退出码：0 选定（标准输出最后一行是 history_version_id）；1 无法确定；2 证据读不了或不可信。
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_evidence import load_manifest, load_pages  # noqa: E402


def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", required=True, help="collect_evidence.py 的证据目录或 manifest.json")
    a = ap.parse_args(argv)
    entries, has_more, last_page_entries = [], False, []
    try:
        m, root = load_manifest(a.manifest)
        pages = load_pages(m, root, "history", "entries")  # 按清单顺序、核对页链与 has_more
        for data in pages:
            entries.extend(data["entries"])
            last_page_entries = data["entries"]
            has_more = data["has_more"]
        revision = m["revision_id"]
        backup = parse_time(m["backup_time"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        print("输入读不了：%s" % e)
        return 2
    a.revision = revision  # 只取自清单

    hits = [e for e in entries if e.get("revision_id") == a.revision]
    if has_more and (not hits or (last_page_entries and last_page_entries[-1].get("revision_id") == a.revision)):
        print("还需要翻页：%s，带上一页的 page_token 继续 +history-list" %
              ("没找到 revision %d" % a.revision if not hits else "命中在页尾，下一页可能还有同号记录"))
        return 3
    if not hits:
        print("翻完也没有 revision %d 的历史记录：不能用 history-revert 回到它，按 lark-doc 的 fallback 处理或交用户决定" % a.revision)
        return 1
    bad = [h for h in hits if not isinstance(h.get("history_version_id"), str) or not h["history_version_id"].strip()]
    if bad:
        print("命中的历史记录里有 history_version_id 为空或无效：%s，不能用来回滚" % bad)
        return 2
    if len(hits) == 1:
        print(hits[0]["history_version_id"])
        return 0
    cands = "\n".join("- history_version_id=%s revision_id=%s edit_time=%s" % (
        h.get("history_version_id"), h.get("revision_id"), h.get("edit_time")) for h in hits)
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
