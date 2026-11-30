#!/usr/bin/env python3
"""清会话腾内存：按会话状态给 Claude 桌面应用的会话分档，测 Claude 进程的内存。

只读：不归档、不结束进程、不改任何文件。归档由 agent 用桌面应用的会话管理工具做。

  plan  分档：哪些可以归档（第一档、第二档），哪些不动、为什么
  mem   测 Claude 相关进程数、占用内存、交换文件、内存压缩
"""

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
INBOX = os.path.join(HERE, "..", "..", "decision-inbox", "scripts", "decision_inbox.py")
META_DIR = os.path.expanduser("~/Library/Application Support/Claude/claude-code-sessions")
PROJECTS_DIR = os.path.expanduser("~/.claude/projects")
IDLE_HOURS = 3
DONE_PR = ("MERGED", "CLOSED")


def load_inbox():
    spec = importlib.util.spec_from_file_location("decision_inbox", INBOX)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_metas(meta_dir):
    metas = {}
    for root, _, files in os.walk(meta_dir):
        for name in files:
            if name.startswith("local_") and name.endswith(".json"):
                try:
                    with open(os.path.join(root, name)) as handle:
                        meta = json.load(handle)
                except (ValueError, OSError):
                    continue
                if meta.get("sessionId"):
                    metas[meta["sessionId"]] = meta
    return metas


def git(cwd, *args):
    try:
        out = subprocess.run(
            ["git", "-C", cwd, *args], capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def worktree_risk(cwd):
    """归档会清掉会话自己的 worktree：有没提交、没推送的内容就返回原因，查不清也算。"""
    if not cwd or "/.claude/worktrees/" not in cwd or not os.path.isdir(cwd):
        return None
    status = git(cwd, "status", "--porcelain")
    if status is None:
        return "worktree 查不清"
    if status.strip():
        return "worktree 里有没提交的改动"
    ahead = git(cwd, "rev-list", "--count", "HEAD", "--not", "--remotes")
    if ahead is None:
        return "worktree 查不清"
    if ahead.strip() != "0":
        return f"worktree 有 {ahead.strip()} 个没推送的提交"
    return None


def classify(meta, row, now, risk):
    """返回（档，原因）。档：1 定时任务跑完的空会话；2 已结束且闲置；keep 不动。"""
    idle_hours = (now - (meta.get("lastActivityAt") or 0) / 1000) / 3600
    if meta.get("pinned"):
        return "keep", "置顶"
    if row and row.get("busy"):
        return "keep", "正在跑"
    if idle_hours < IDLE_HOURS:
        return "keep", f"最近 {IDLE_HOURS} 小时内有动静"
    if row and row["word"] in ("等你决定", "等你操作", "受阻"):
        return "keep", f"停在〔{row['word']}〕"
    if row and row["word"] == "后台进行中":
        return "keep", "停在〔后台进行中〕"
    if risk:
        return "keep", risk
    if row and row.get("children"):
        return "keep", "交给了下游会话，整条链一起看"
    prs = meta.get("prs") or []
    open_prs = [pr.get("prNumber") for pr in prs if pr.get("state") not in DONE_PR]
    if open_prs:
        return "keep", "PR 还开着：" + "、".join(f"#{n}" for n in open_prs)
    if meta.get("scheduledTaskId"):
        return "1", "定时任务跑完、之后没人再动"
    if row and row["word"] == "已结束":
        return "2", "停在〔已结束〕，PR 都已合并或关闭" if prs else "停在〔已结束〕"
    if not row:
        return "keep", "看不出停在哪（没写状态行）"
    return "keep", f"停在〔{row['word']}〕"


def plan(meta_dir, projects_dir, now=None):
    now = now or time.time()
    inbox = load_inbox()
    rows, _ = inbox.scan(meta_dir, projects_dir, 3650, now)
    by_id = {row["id"]: row for row in rows}
    result = []
    for session_id, meta in read_metas(meta_dir).items():
        if meta.get("isArchived"):
            continue
        row = by_id.get(session_id)
        tier, why = classify(meta, row, now, worktree_risk(meta.get("cwd")))
        result.append(
            {
                "id": session_id,
                "title": meta.get("title") or "（无标题）",
                "tier": tier,
                "why": why,
                "idleHours": round((now - (meta.get("lastActivityAt") or 0) / 1000) / 3600, 1),
            }
        )
    order = {"1": 0, "2": 1, "keep": 2}
    result.sort(key=lambda item: (order[item["tier"]], -item["idleHours"]))
    return result


def cmd_plan(args):
    result = plan(args.meta_dir, args.projects_dir)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0
    counts = {tier: sum(1 for item in result if item["tier"] == tier) for tier in ("1", "2", "keep")}
    print(f"没归档的会话 {len(result)}｜第一档 {counts['1']}｜第二档 {counts['2']}｜不动 {counts['keep']}")
    names = {"1": "第一档", "2": "第二档", "keep": "不动"}
    for item in result:
        print(f"{names[item['tier']]}\t{item['id']}\t闲置 {item['idleHours']} 小时\t{item['why']}\t{item['title']}")
    return 0


def mem_snapshot():
    out = subprocess.run(["ps", "-axo", "rss=,comm="], capture_output=True, text=True, timeout=30)
    count = rss = 0
    for line in out.stdout.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and re.search(r"claude", parts[1], re.I):
            count += 1
            rss += int(parts[0])
    swap = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True).stdout.strip()
    vm = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
    page = re.search(r"page size of (\d+)", vm)
    held = re.search(r"Pages occupied by compressor:\s+(\d+)", vm)
    compressed = None
    if page and held:
        compressed = round(int(held.group(1)) * int(page.group(1)) / 1024 ** 3, 1)
    return {
        "at": time.strftime("%F %T"),
        "claudeProcesses": count,
        "claudeRssGB": round(rss / 1024 ** 2, 1),
        "swap": swap,
        "compressedGB": compressed,
    }


def cmd_mem(args):
    print(json.dumps(mem_snapshot(), ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--meta-dir", default=META_DIR)
    parser.add_argument("--projects-dir", default=PROJECTS_DIR)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="给会话分档，只读")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_plan)
    m = sub.add_parser("mem", help="测 Claude 相关进程的内存")
    m.set_defaults(func=cmd_mem)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
