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

身份固定为 user（原地改写只针对个人授权的文档；bot 读用户文档可能返回空成功，所以不提供改身份的参数）。
每个响应都核对 ok=true、identity=user，并扫描截断/不完整标记；分页请求用过的 page_token
不许重复（防止服务端循环返回同一页）。任何一步失败、翻页超限或校验不过，就不写清单（退出码 1），
证据目录必须是新的空目录。清单 manifest.json 记下文档 ID、revision、取证时间、身份、实际执行的
命令参数、每类文件的顺序与每页请求用的 page_token、每个证据文件的 SHA-256，
以及本次取证唯一的 capture_id 与到微秒的 capture_time；
pick_history.py、overwrite_guard.py、diff_handedits.py 只认清单，读每个文件前先核对哈希。

威胁模型：哈希防的是取证之后文件被误改、误换、混用了别的目录，不防能同时改文件和清单的人
（那样的人也能改这些脚本本身）；取证目录放在本机证据目录，由执行者自己生成。

上次写入后、改写前、回滚后各取一次，分别放不同目录。退出码：0 取证完成；1 失败或校验不过。
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

MAX_PAGES = 50
IDENTITY = "user"
BAD_FLAGS = {"truncated", "istruncated", "partial", "ispartial", "incomplete", "isincomplete",
             "isfragment", "fragment"}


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


def incomplete_flag(value):
    """递归找截断/不完整标记，返回键名或 None。"""
    if isinstance(value, dict):
        for k, v in value.items():
            if k.lower().replace("_", "").replace("-", "") in BAD_FLAGS and v not in (None, False, "", [], {}):
                return k
            hit = incomplete_flag(v)
            if hit:
                return hit
    elif isinstance(value, list):
        for v in value:
            hit = incomplete_flag(v)
            if hit:
                return hit
    return None


def response_problem(resp):
    """所有响应共用：ok、身份、data、截断标记。返回问题描述或 None。"""
    if not isinstance(resp, dict) or resp.get("ok") is not True:
        return "响应不是 ok=true"
    if resp.get("identity") != IDENTITY:
        return "身份是 %r，要求 %r" % (resp.get("identity"), IDENTITY)
    if not isinstance(resp.get("data"), dict):
        return "没有 data"
    flag = incomplete_flag(resp)
    if flag:
        return "响应带不完整标记 %s" % flag
    return None


def check(resp, what):
    problem = response_problem(resp)
    if problem:
        raise Fail("%s：%s" % (what, problem))
    return resp["data"]


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(out, name, obj, hashes):
    p = out / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    hashes[name] = sha256(p)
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


def paged(base, args, what, items_key, out, prefix, hashes, comments=False):
    files, token, tokens, used = [], None, [], set()
    for i in range(1, MAX_PAGES + 1):
        resp = cli(base, args + (["--page-token", token] if token else []))
        data = check(resp, "%s 第 %d 页" % (what, i))
        problem = page_problem(data, items_key, comments)
        if problem:
            raise Fail("%s 第 %d 页：%s" % (what, i, problem))
        files.append(save(out, "%s-%03d.json" % (prefix, i), resp, hashes))
        tokens.append(token)
        if not data["has_more"]:
            return files, tokens
        token = data.get("page_token")
        if not isinstance(token, str) or not token:
            raise Fail("%s 第 %d 页：has_more=true 但没有 page_token" % (what, i))
        if token in used:
            raise Fail("%s 第 %d 页：page_token %r 重复出现，分页在循环" % (what, i, token))
        used.add(token)
    raise Fail("%s 超过 %d 页仍未取完" % (what, MAX_PAGES))


def collect(doc, out, profile):
    base = (["--profile", profile] if profile else [])
    out.mkdir(parents=True, exist_ok=True)
    as_ = ["--as", IDENTITY]
    hashes = {}

    fetch_args = ["docs", "+fetch"] + as_ + ["--doc", doc, "--detail", "full"]
    full = cli(base, fetch_args)
    data = check(full, "全文")
    document = data.get("document") or {}
    content = document.get("content")
    if not isinstance(content, str) or not content.strip() or re.match(r"\s*<fragment\b", content):
        raise Fail("全文 content 为空或是 <fragment>，不是完整全文")
    doc_id, revision = document.get("document_id"), document.get("revision_id")
    if not doc_id or revision is None:
        raise Fail("全文缺 document_id 或 revision_id")
    backup_time = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    save(out, "backup.full.json", full, hashes)

    hist_args = ["docs", "+history-list"] + as_ + ["--doc", doc, "--page-size", "20"]
    hist_files, hist_tokens = paged(base, hist_args, "历史版本", "entries", out, "history", hashes)

    cm_args = ["drive", "+list-comments"] + as_ + ["--url", doc, "--solved-status", "all", "--page-size", "100"]
    cm_files, cm_tokens = paged(base, cm_args, "评论", "items", out, "comments", hashes, comments=True)
    for f in cm_files:
        ft = json.loads((out / f).read_text(encoding="utf-8"))["data"].get("file_token")
        if ft != doc_id:
            raise Fail("评论 %s 的 file_token=%s，不是这篇文档 %s" % (f, ft, doc_id))

    boards = {}
    for token in re.findall(r'<whiteboard\b[^>]*\btoken="([^"]+)"', content):
        resp = cli(base, ["whiteboard", "+query"] + as_ + ["--whiteboard-token", token, "--output_as", "raw"])
        bd = check(resp, "画板 %s" % token)
        if not isinstance(bd.get("nodes"), list):
            raise Fail("画板 %s 没有 nodes" % token)
        boards[token] = save(out, "boards/%s.json" % token, resp, hashes)

    manifest = {
        "kind": "lark-doc-refine-evidence", "version": 3,
        # 每次取证唯一：复制目录不会改变它，关卡据此确认基线与当前是两次独立取证
        "capture_id": uuid.uuid4().hex,
        "capture_time": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        "doc": doc, "document_id": doc_id, "revision_id": revision,
        "backup_time": backup_time, "identity": IDENTITY, "profile": profile,
        "backup": "backup.full.json",
        "history": {"args": hist_args, "files": hist_files, "page_tokens": hist_tokens, "complete": True},
        "comments": {"args": cm_args, "solved_status": "all", "files": cm_files, "page_tokens": cm_tokens,
                     "complete": True},
        "boards": boards,
        "sha256": hashes,
    }
    tmp = out / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(out / "manifest.json")  # 最后一步原子写入：清单存在即代表取证完整成功
    return manifest


def capture_time(m):
    """清单的取证时间（带时区、到微秒），用于比较两次取证的先后。"""
    t = datetime.fromisoformat(str(m["capture_time"]))
    if t.tzinfo is None:
        raise ValueError("capture_time 没有时区")
    return t


def referenced_files(m):
    files = [m["backup"]] + list(m["history"]["files"]) + list(m["comments"]["files"]) + list(m["boards"].values())
    if len(set(files)) != len(files):
        raise ValueError("清单里有重复引用的证据文件")
    return files


def load_manifest(path):
    """给其他脚本用：读清单并核对，返回 (manifest, 清单所在目录)。

    核对：是本脚本写的清单（version 3）、有有效的 capture_id 与 capture_time、身份是 user、必需字段齐全、引用的证据文件没有重复，
    且每个文件都在 sha256 表里、实际内容哈希与清单一致；表里也不能有清单没引用的文件。
    """
    p = Path(path)
    if p.is_dir():
        p = p / "manifest.json"
    m = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(m, dict) or m.get("kind") != "lark-doc-refine-evidence" or m.get("version") != 3:
        raise ValueError("%s 不是 collect_evidence.py（version 3）写的清单" % p)
    for k in ("capture_id", "capture_time", "document_id", "revision_id", "backup_time", "identity", "backup",
              "history", "comments", "boards", "sha256"):
        if k not in m:
            raise ValueError("清单缺 %s" % k)
    if not re.fullmatch(r"[0-9a-f]{32}", str(m["capture_id"])):
        raise ValueError("清单的 capture_id 无效")
    try:
        capture_time(m)
    except ValueError:
        raise ValueError("清单的 capture_time 无效")
    if m["identity"] != IDENTITY:
        raise ValueError("清单身份是 %r；原地改写的证据只接受 %r" % (m["identity"], IDENTITY))
    root = p.parent
    files = referenced_files(m)
    hashes = m["sha256"]
    if not isinstance(hashes, dict) or set(hashes) != set(files):
        raise ValueError("清单的哈希表与引用的证据文件对不上")
    for f in files:
        fp = root / f
        if not fp.is_file() or sha256(fp) != hashes[f]:
            raise ValueError("证据文件 %s 缺失或内容与取证时不一致（哈希不符）" % f)
    return m, root


def read_evidence(m, root, name):
    """读一个已核对哈希的证据文件，并再做一次通用响应核对。"""
    d = json.loads((root / name).read_text(encoding="utf-8"))
    problem = response_problem(d)
    if problem:
        raise ValueError("%s：%s" % (name, problem))
    return d


def load_pages(m, root, section, items_key, comments=False):
    """给其他脚本用：按清单顺序读一类分页文件并核对页链，返回每页的 data 列表。

    先由 load_manifest 核对过哈希。这里再核对：清单标了 complete、文件不重复、文件与请求 token
    数量一致、第一页请求不带 token、其余请求 token 是非空字符串且互不重复；每页 ok=true、身份 user、
    无截断标记、结构合规（has_more 是布尔值，评论页 count 与条数一致、file_type 为 docx）；
    除最后一页外 has_more 都为 true，且下一页请求用的 token 正是本页返回的 page_token；
    最后一页 has_more 为 false。任一不符抛 ValueError。
    """
    sec = m[section]
    files, tokens = sec.get("files") or [], sec.get("page_tokens")
    if sec.get("complete") is not True or not files or len(set(files)) != len(files):
        raise ValueError("清单里的 %s 没取完或文件重复" % section)
    if not isinstance(tokens, list) or len(tokens) != len(files) or tokens[0] is not None:
        raise ValueError("清单里的 %s 页链记录不完整" % section)
    later = tokens[1:]
    if any(not isinstance(t, str) or not t for t in later) or len(set(later)) != len(later):
        raise ValueError("清单里的 %s 页链 token 为空或重复（分页循环）" % section)
    pages = []
    for i, f in enumerate(files):
        data = read_evidence(m, root, f)["data"]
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
    ap.add_argument("--out", required=True, help="证据目录（必须是新的空目录）")
    ap.add_argument("--profile", help="lark-cli 应用配置，Codex 用 codex，Claude 不填")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if out.exists() and any(out.iterdir()):
        print("证据目录 %s 不是空的，换一个新目录" % out)
        return 1
    try:
        m = collect(a.doc, out, a.profile)
    except Fail as e:
        print("取证失败，没写清单：%s" % e)
        return 1
    print("取证完成：document_id=%s revision=%s 历史 %d 页 评论 %d 页 画板 %d 张 → %s"
          % (m["document_id"], m["revision_id"], len(m["history"]["files"]), len(m["comments"]["files"]),
             len(m["boards"]), out / "manifest.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
