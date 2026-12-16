#!/usr/bin/env python3
"""原地改写的取证：由本脚本亲自调用 lark-cli，一次取齐一篇文档的改前证据并写清单。

    python3 collect_evidence.py --doc 'DOC_URL' --out ./evidence-now [--profile codex]

取的东西（都只读）：
1. 完整全文：docs +fetch --detail full → backup.full.json（拒收 <fragment>、截断标记、非 ok）；
2. 全部历史版本：docs +history-list --page-size 20，按 page_token 逐页取到 has_more=false
   → history-001.json …（按取回顺序编号）；
3. 全部评论：drive +list-comments --solved-status all --page-size 100，逐页取到 has_more=false
   → comments-001.json …；每页的 file_token 必须等于全文的 document_id；
4. 全文里每张画板的 raw 快照：whiteboard +query --output_as raw → boards/<token>.json。

每个响应都核对 ok=true 且 identity 等于 --identity（默认 user）。任何一步失败、翻页超限或
校验不过，就不写清单（退出码 1）。清单 manifest.json 记下文档 ID、revision、取证时间、
身份、实际执行的命令参数和每类文件的顺序；pick_history.py、overwrite_guard.py、
diff_handedits.py 只认清单，不认手工拼的文件。

上次写入后、改写前、回滚后各取一次，分别放不同目录。退出码：0 取证完成；1 失败或校验不过。
"""

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

MAX_PAGES = 50
BAD_FLAGS = {"truncated", "istruncated", "partial", "ispartial", "incomplete", "isfragment"}


class Fail(RuntimeError):
    pass


def cli(base, args):
    cmd = ["lark-cli"] + base + args
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as e:
        raise Fail("执行失败：%s（%s）" % (" ".join(args[:2]), e))
    if p.returncode != 0:
        raise Fail("命令退出码 %d：%s" % (p.returncode, " ".join(args[:2])))
    try:
        return json.loads(p.stdout)
    except json.JSONDecodeError:
        raise Fail("输出不是 JSON：%s" % " ".join(args[:2]))


def check(resp, identity, what):
    if not isinstance(resp, dict) or resp.get("ok") is not True:
        raise Fail("%s：响应不是 ok=true" % what)
    if resp.get("identity") != identity:
        raise Fail("%s：身份是 %r，要求 %r" % (what, resp.get("identity"), identity))
    data = resp.get("data")
    if not isinstance(data, dict):
        raise Fail("%s：没有 data" % what)
    return data


def flag_scan(value, what):
    if isinstance(value, dict):
        for k, v in value.items():
            if k.lower().replace("_", "").replace("-", "") in BAD_FLAGS and v not in (None, False, "", [], {}):
                raise Fail("%s：响应带不完整标记 %s" % (what, k))
            flag_scan(v, what)
    elif isinstance(value, list):
        for v in value:
            flag_scan(v, what)


def save(out, name, obj):
    p = out / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    return name


def page_problem(data, items_key, comments):
    """单页结构校验，返回问题描述或 None。has_more 必须是布尔值；评论页另核 count、file_type。"""
    if not isinstance(data.get(items_key), list):
        return "%s 不是列表" % items_key
    if not isinstance(data.get("has_more"), bool):
        return "has_more 缺失或不是布尔值"
    if comments:
        if data.get("count") != len(data[items_key]):
            return "count=%r 与本页 %d 条不符" % (data.get("count"), len(data[items_key]))
        if data.get("file_type") != "docx":
            return "file_type=%r 不是 docx" % data.get("file_type")
    return None


def paged(base, args, identity, what, items_key, out, prefix, comments=False):
    files, token, tokens = [], None, []
    for i in range(1, MAX_PAGES + 1):
        resp = cli(base, args + (["--page-token", token] if token else []))
        data = check(resp, identity, "%s 第 %d 页" % (what, i))
        problem = page_problem(data, items_key, comments)
        if problem:
            raise Fail("%s 第 %d 页：%s" % (what, i, problem))
        files.append(save(out, "%s-%03d.json" % (prefix, i), resp))
        tokens.append(token)
        if not data["has_more"]:
            return files, tokens, data
        token = data.get("page_token")
        if not token:
            raise Fail("%s 第 %d 页：has_more=true 但没有 page_token" % (what, i))
    raise Fail("%s 超过 %d 页仍未取完" % (what, MAX_PAGES))


def collect(doc, out, profile, identity):
    base = (["--profile", profile] if profile else [])
    out.mkdir(parents=True, exist_ok=True)
    as_ = ["--as", "user"] if identity == "user" else ["--as", identity]

    fetch_args = ["docs", "+fetch"] + as_ + ["--doc", doc, "--detail", "full"]
    full = cli(base, fetch_args)
    data = check(full, identity, "全文")
    flag_scan(data, "全文")
    document = data.get("document") or {}
    content = document.get("content")
    if not isinstance(content, str) or not content.strip() or re.match(r"\s*<fragment\b", content):
        raise Fail("全文 content 为空或是 <fragment>，不是完整全文")
    doc_id, revision = document.get("document_id"), document.get("revision_id")
    if not doc_id or revision is None:
        raise Fail("全文缺 document_id 或 revision_id")
    backup_time = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    save(out, "backup.full.json", full)

    hist_args = ["docs", "+history-list"] + as_ + ["--doc", doc, "--page-size", "20"]
    hist_files, hist_tokens, _ = paged(base, hist_args, identity, "历史版本", "entries", out, "history")

    cm_args = ["drive", "+list-comments"] + as_ + ["--url", doc, "--solved-status", "all", "--page-size", "100"]
    cm_files, cm_tokens, _ = paged(base, cm_args, identity, "评论", "items", out, "comments", comments=True)
    for f in cm_files:
        ft = json.loads((out / f).read_text(encoding="utf-8"))["data"].get("file_token")
        if ft != doc_id:
            raise Fail("评论 %s 的 file_token=%s，不是这篇文档 %s" % (f, ft, doc_id))

    boards = {}
    for token in re.findall(r'<whiteboard\b[^>]*\btoken="([^"]+)"', content):
        resp = cli(base, ["whiteboard", "+query"] + as_ + ["--whiteboard-token", token, "--output_as", "raw"])
        bd = check(resp, identity, "画板 %s" % token)
        if not isinstance(bd.get("nodes"), list):
            raise Fail("画板 %s 没有 nodes" % token)
        boards[token] = save(out, "boards/%s.json" % token, resp)

    manifest = {
        "kind": "lark-doc-refine-evidence", "version": 1,
        "doc": doc, "document_id": doc_id, "revision_id": revision,
        "backup_time": backup_time, "identity": identity, "profile": profile,
        "backup": "backup.full.json",
        "history": {"args": hist_args, "files": hist_files, "page_tokens": hist_tokens, "complete": True},
        "comments": {"args": cm_args, "solved_status": "all", "files": cm_files, "page_tokens": cm_tokens,
                     "complete": True},
        "boards": boards,
    }
    save(out, "manifest.json", manifest)
    return manifest


def load_manifest(path):
    """给其他脚本用：读清单并做基本核对，返回 (manifest, 清单所在目录)。"""
    p = Path(path)
    if p.is_dir():
        p = p / "manifest.json"
    m = json.loads(p.read_text(encoding="utf-8"))
    if m.get("kind") != "lark-doc-refine-evidence":
        raise ValueError("%s 不是 collect_evidence.py 写的清单" % p)
    for k in ("document_id", "revision_id", "backup_time", "identity", "backup", "history", "comments", "boards"):
        if k not in m:
            raise ValueError("清单缺 %s" % k)
    return m, p.parent


def load_pages(m, root, section, items_key, comments=False):
    """给其他脚本用：按清单顺序读一类分页文件并核对页链，返回每页的 data 列表。

    核对：清单标了 complete、文件与请求 token 数量一致、第一页请求不带 token；
    每页 ok=true、身份等于清单、结构合规（has_more 是布尔值，评论页 count 与条数一致、file_type 为 docx）；
    除最后一页外 has_more 都为 true，且下一页请求用的 token 正是本页返回的 page_token；最后一页 has_more 为 false。
    任一不符抛 ValueError。
    """
    sec = m[section]
    files, tokens = sec.get("files") or [], sec.get("page_tokens")
    if sec.get("complete") is not True or not files:
        raise ValueError("清单里的 %s 没取完" % section)
    if not isinstance(tokens, list) or len(tokens) != len(files) or tokens[0] is not None:
        raise ValueError("清单里的 %s 页链记录不完整" % section)
    pages = []
    for i, f in enumerate(files):
        d = json.loads((root / f).read_text(encoding="utf-8"))
        data = d.get("data") if isinstance(d, dict) else None
        if d.get("ok") is not True or d.get("identity") != m["identity"] or not isinstance(data, dict):
            raise ValueError("%s 不是身份 %s 取回的成功响应" % (f, m["identity"]))
        problem = page_problem(data, items_key, comments)
        if problem:
            raise ValueError("%s：%s" % (f, problem))
        last = i == len(files) - 1
        if last and data["has_more"] is not False:
            raise ValueError("%s 是最后一页但 has_more 仍为 true，缺页" % f)
        if not last:
            nxt = data.get("page_token")
            if data["has_more"] is not True or not nxt or tokens[i + 1] != nxt:
                raise ValueError("%s 与下一页对不上页链（has_more=%r page_token=%r 下一页请求用 %r）"
                                 % (f, data["has_more"], nxt, tokens[i + 1]))
        pages.append(data)
    return pages


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--doc", required=True, help="文档 URL 或 token")
    ap.add_argument("--out", required=True, help="证据目录（每次取证用新目录）")
    ap.add_argument("--profile", help="lark-cli 应用配置，Codex 用 codex，Claude 不填")
    ap.add_argument("--identity", default="user", help="要求每个响应的 identity，默认 user")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if (out / "manifest.json").exists():
        print("证据目录里已有 manifest.json，换一个新目录")
        return 1
    try:
        m = collect(a.doc, out, a.profile, a.identity)
    except Fail as e:
        print("取证失败，没写清单：%s" % e)
        return 1
    print("取证完成：document_id=%s revision=%s 历史 %d 页 评论 %d 页 画板 %d 张 → %s"
          % (m["document_id"], m["revision_id"], len(m["history"]["files"]), len(m["comments"]["files"]),
             len(m["boards"]), out / "manifest.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
