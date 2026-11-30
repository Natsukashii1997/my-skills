#!/usr/bin/env python3
"""造一套合成的会话样例，给单元测试和 evals 盲测用。内容全是编的，没有真实会话。

用法：python3 make_fixtures.py <目录>
会生成 <目录>/meta、<目录>/projects，对应脚本的 --meta-dir、--projects-dir；
另在 <目录>/work/.claude/worktrees/ 下建两个 git worktree 样例（一个有没提交的改动，一个有没推送的提交）。
"""
import json
import os
import subprocess
import sys
import time


def sid(n):
    return f"local_0000000{n % 10}-0000-4000-8000-{n:012d}"


def closing(word):
    return f"做完了。\n\n**本次完成**：略\n**当前状态**：〔{word}〕略\n**下一步**：略"


def run(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def make_repo(root):
    """一个裸仓库当远端，两个克隆放在 .claude/worktrees 下：dirty 有没提交的改动，ahead 有没推送的提交。"""
    origin = os.path.join(root, "origin.git")
    run("git", "init", "-q", "--bare", origin, cwd=root)
    seed = os.path.join(root, "seed")
    run("git", "init", "-q", seed, cwd=root)
    for key, value in (("user.name", "fixture"), ("user.email", "fixture@example.invalid")):
        run("git", "config", key, value, cwd=seed)
    with open(os.path.join(seed, "a.txt"), "w") as handle:
        handle.write("a\n")
    run("git", "add", "a.txt", cwd=seed)
    run("git", "commit", "-q", "-m", "init", cwd=seed)
    run("git", "push", "-q", origin, "HEAD:refs/heads/main", cwd=seed)
    paths = {}
    for name in ("dirty", "ahead", "clean"):
        path = os.path.join(root, "work", ".claude", "worktrees", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        run("git", "clone", "-q", origin, path, cwd=root)
        for key, value in (("user.name", "fixture"), ("user.email", "fixture@example.invalid")):
            run("git", "config", key, value, cwd=path)
        paths[name] = path
    with open(os.path.join(paths["dirty"], "a.txt"), "a") as handle:
        handle.write("改了没提交\n")
    with open(os.path.join(paths["ahead"], "b.txt"), "w") as handle:
        handle.write("b\n")
    run("git", "add", "b.txt", cwd=paths["ahead"])
    run("git", "commit", "-q", "-m", "没推送", cwd=paths["ahead"])
    return paths


# 编号、标题、闲置小时、状态词（None 表示没写状态行）、额外元数据
def sessions(paths):
    return [
        (1, "【每 15 分钟】巡检", 40, "已结束", {"scheduledTaskId": "patrol"}),
        (2, "【每天】日报", 20, "等你决定", {"scheduledTaskId": "daily"}),
        (3, "备份｜恢复演练", 10, "已结束", {"prs": [{"prNumber": 3, "state": "MERGED"}]}),
        (4, "剪贴板｜共享设置", 5, "已结束", {}),
        (5, "侧栏｜排序修复", 10, "已结束", {"prs": [{"prNumber": 7, "state": "OPEN"}]}),
        (6, "工作台｜首页三版", 50, "等你决定", {}),
        (7, "图表｜课时占比", 1, "已结束", {}),
        (8, "额度｜批量派单", 8, "后台进行中", {}),
        (9, "闲聊｜没有收尾", 30, None, {}),
        (10, "接口｜限流修复", 10, "已结束", {"cwd": paths["dirty"]}),
        (11, "导出｜按钮", 10, "已结束", {"cwd": paths["ahead"]}),
        (12, "规范｜层级对齐", 12, "已结束", {"pinned": True}),
        (13, "旧实验｜已归档", 100, "已结束", {"isArchived": True}),
        (14, "协调｜总控", 9, "已结束", {}),
        (15, "【交接】协调｜总控续", 9, "等你操作", {"spawnedFrom": {"sessionId": sid(14)}}),
        (16, "账单｜对账脚本", 70, "受阻", {}),
        (17, "插件｜图标替换", 9, "已结束", {"cwd": paths["clean"], "prs": [{"prNumber": 9, "state": "CLOSED"}]}),
    ]


def build(root, now=None):
    now = now or time.time()
    meta_dir = os.path.join(root, "meta", "workspace")
    projects = os.path.join(root, "projects", "-work")
    os.makedirs(meta_dir, exist_ok=True)
    os.makedirs(projects, exist_ok=True)
    paths = make_repo(root)
    for n, title, idle, word, extra in sessions(paths):
        cli = f"cli-{n:04d}"
        at = now - idle * 3600
        record = {
            "sessionId": sid(n),
            "cliSessionId": cli,
            "title": title,
            "cwd": "/work/plain",
            "isArchived": False,
            "lastActivityAt": int(at * 1000),
            "prs": [],
        }
        record.update(extra)
        with open(os.path.join(meta_dir, sid(n) + ".json"), "w") as handle:
            json.dump(record, handle, ensure_ascii=False)
        text = closing(word) if word else "好的，已经改好了。"
        entry = {
            "type": "assistant",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at)),
            "message": {"content": [{"type": "text", "text": text}]},
        }
        log = os.path.join(projects, cli + ".jsonl")
        with open(log, "w") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        os.utime(log, (at, at))
    return {"meta": os.path.join(root, "meta"), "projects": os.path.join(root, "projects")}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    made = build(sys.argv[1])
    print(f"--meta-dir {made['meta']} --projects-dir {made['projects']}")
