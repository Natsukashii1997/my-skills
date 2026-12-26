#!/usr/bin/env python3
"""matt-flow 的只读检查：能查出对错的几件事由脚本查，AI 照输出办。

  flow.py start                                       开工前一次查清
  flow.py claim <卡号>                                 撞卡检查，本地看板的卡写 <功能>-<卡号>
  flow.py cards --draft <文件 …> --labels <标签 …>      发卡前自查
  flow.py cards <issue 号或卡文件 …> [--against <草稿 …>]  发卡后读回
  flow.py find <技能名> [--codex]                       找 Matt 技能的原文

都能加 --dir <项目目录>，默认当前目录。退出码：
  claim  0 没人在做；3 有人在做，或卡已经关了；4 有一项没查到
  cards  0 没问题；1 有问题；2 读不到
  find   0 找到；1 没找到
  git 自己跑不起来，都退 4

只用 Python 3.9+ 标准库、git 和 gh。不写文件，不 fetch，不改远端。
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import partial
from itertools import zip_longest
from pathlib import Path
from types import SimpleNamespace

MATT_VERSION = "1.3.2"  # matt-flow 按这一版 Matt 技能写的，插件升级后复核过再改
TIMEOUT = 10
SHOW = 10
ROLES = ("needs-triage", "needs-info", "ready-for-agent", "ready-for-human", "wontfix")
AGENTS = "docs/agents"
# 说明里不写、进这一站才用得上的
ASIDES = {"teach": "在 ~/Sandbox/ 的学习目录里做，不写进项目仓库；一句话能答的直接答",
          "improve-codebase-architecture": "要扫全库，先问他一句"}


# ---------- 读命令和文件 ----------

def run(cwd, *cmd, ok=(0,)):
    """跑一条只读命令，返回 (输出, 没跑成的原因)；跑成了，原因为空。"""
    try:
        p = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                           encoding="utf-8", errors="replace", timeout=TIMEOUT)
    except OSError:
        return "", f"{cmd[0]} 没装或跑不起来"
    except subprocess.TimeoutExpired:
        return "", f"{cmd[0]} 超过 {TIMEOUT} 秒没回"
    if p.returncode in ok:
        return p.stdout, ""
    return "", (p.stderr.strip() or f"{cmd[0]} 退出码 {p.returncode}").splitlines()[0]


def git(root, *args, ok=(0,)):
    """git 自己出错就停在这：带着错往下查，「没查到」会写成「没有」。"""
    out, why = run(root, "git", *args, ok=ok)
    if why:
        print(f"没查到：{why}\n下一步：先让 git 能跑，再查一遍")
        sys.exit(4)
    return out


def gh(root, *args):
    out, why = run(root, "gh", *args)
    return (None, why) if why else (json.loads(out), "")


def together(*jobs):
    """gh 一次要一两秒，几条一起跑才能在 5 秒内答完。"""
    with ThreadPoolExecutor(8) as pool:
        return [f.result() for f in [pool.submit(job) for job in jobs]]


def read(path):
    try:
        return Path(path).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None


# ---------- 项目现状 ----------

def slug(address):
    """GitHub 地址里的 owner/name，不是 GitHub 的返回空。地址里可能夹着口令，别的部分不许印出去。

    主机名要在开头，或者是代理后面套着的整个地址：别的网站的路径里也可能写着 github.com。
    """
    hit = re.search(r"(?i)(?:^(?:[a-z][a-z+.-]*://)?(?:[^/]*@)?(?:www\.|ssh\.)?|https?://)github\.com(?::\d+)?[:/]+"
                    r"([\w.-]+/[\w.-]+?)(?:\.git)?/*$", address)
    return hit[1] if hit else ""


def local(address):
    """本机目录：没写协议，第一段里也没有冒号（有冒号的是「主机:路径」）。"""
    return address.startswith("file:") or "://" not in address and ":" not in address.split("/")[0]


def places(root):
    """代码会发到哪：({GitHub 上的 owner/name: [远端名]}, [认不出在哪的远端名])。本机目录不算。

    拉和推的地址都看。git 按 insteadOf 改写后的才是真去的地方；改写后认不出的（镜像、别的网站），两边都记：
    原样写的用来查卡和 PR，公开与否按认不出算。
    """
    urls = {}  # 一个远端都没有时，下面这条的退出码是 1
    for line in git(root, "config", "--get-regexp", r"^remote\..*\.(push)?url$", ok=(0, 1)).splitlines():
        key, _, address = line.partition(" ")
        name, kind = key.removeprefix("remote.").rsplit(".", 1)
        urls.setdefault(name, {"url": [], "pushurl": []})[kind].append(address)
    known, strange = {}, []
    for name, raw in urls.items():
        for push, plain in (([], raw["url"]), (["--push"], raw["pushurl"] or raw["url"])):
            real, _ = run(root, "git", "remote", "get-url", *push, "--all", name)
            for goes, wrote in zip_longest(real.splitlines() or plain, plain, fillvalue=""):
                place = slug(goes) or slug(wrote)
                if place:
                    known.setdefault(place, []).append(name)
                if not slug(goes) and not local(goes):
                    strange.append(name)
    return {place: list(dict.fromkeys(names)) for place, names in known.items()}, list(dict.fromkeys(strange))


def repo(where):
    """项目的 git 现状；不是 git 仓库的，root 就是给的目录，别的都空着。"""
    r = SimpleNamespace(root=where, main=where, git=False, github={}, strange=[], remotes=[], base="main",
                        branch="", trees={}, heads={})
    top = git(where, "rev-parse", "--show-toplevel", ok=(0, 128)).rstrip("\n")
    if not top:
        # 有 .git 却读不了（配置写坏了、主目录搬走了），不能当成「不是仓库」：再跑一次，让它自己报错停下。
        if any((path / ".git").exists() for path in (where, *where.parents)):
            git(where, "rev-parse", "--show-toplevel")
        return r
    r.git, r.root = True, Path(top).resolve()
    r.github, r.strange = places(r.root)
    r.remotes = sorted({name for names in r.github.values() for name in names} | set(r.strange))
    if r.remotes:
        r.base = ("origin" if "origin" in r.remotes else r.remotes[0]) + "/main"
    for i, block in enumerate(git(r.root, "worktree", "list", "--porcelain").strip().split("\n\n")):
        tree = dict(line.partition(" ")[::2] for line in block.split("\n"))
        path = Path(tree["worktree"]).resolve()
        r.main = r.main if i else path  # 第一条总是主目录
        if "branch" in tree and path.is_dir():  # 目录已经没了的，里面不会有人在做
            r.trees[tree["branch"].removeprefix("refs/heads/")] = path
    r.branch = next((name for name, path in r.trees.items() if path == r.root), "")
    for line in git(r.root, "for-each-ref", "--format=%(refname:lstrip=2)%09%(objectname)%09%(committerdate:unix)",
                    "refs/heads").splitlines():
        name, oid, when = line.split("\t")
        r.heads[name] = oid, int(when)
    return r


def clock(stamp):
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")


def pulls(r):
    """(开着的 PR, 已合并 PR 的 (分支, 提交), 没查到的原因)。压缩合并后没删的旧分支，git 自己认不出已经合并。"""
    if not r.remotes:
        return [], set(), ""
    (opened, why), (merged, why_merged) = together(
        lambda: gh(r.root, "pr", "list", "--state", "open", "--limit", "200",
                   "--json", "number,title,body,headRefName,isDraft,author,updatedAt"),
        # 合并过的要往回查够：只看最近 200 个，老项目里早合并、没删的分支会当成没收尾。
        lambda: gh(r.root, "pr", "list", "--state", "merged", "--limit", "1000", "--json", "headRefName,headRefOid"))
    return opened or [], {(p["headRefName"], p["headRefOid"]) for p in merged or []}, why or why_merged


def on_github(r):
    """任务卡放不放 GitHub：issue-tracker.md 标题写明的听它的，没写才看接没接。"""
    title = "".join(re.findall(r"^#.*", read(r.root / AGENTS / "issue-tracker.md") or "", re.M)[:1]).lower()
    return "local" not in title and "本地" not in title and ("github" in title or bool(r.github))


# ---------- 读卡 ----------

def rows(md):
    """去掉 HTML 注释，逐行给出 (是不是代码块, 这一行)：代码块里的 # 和「Status:」不是卡上的内容。"""
    code = False
    for line in re.sub(r"<!--.*?-->", "", md, flags=re.S).strip().splitlines():
        fence = line.lstrip().startswith("```")
        yield code or fence, line
        code ^= fence


def prose(md):
    """代码块以外的文字。"""
    return "\n".join(line for code, line in rows(md) if not code)


def section(md, want):
    """标题里有 want 的那几节的正文，含下级小节，不含小标题；没有这一节和空着一样，都返回空。"""
    got, depth = "", 0
    for i, (code, line) in enumerate(rows(md)):
        head = None if code else re.match(r" {0,3}(#{1,6})\s+(.+)", line)
        if head and (not depth or len(head[1]) <= depth):
            title = i == 0 and len(head[1]) == 1  # 第一行的 # 是卡名，不是小节
            depth = len(head[1]) if not title and re.search(want, head[2], re.I) else 0
        elif depth and not head:
            got += f"{line}\n"
    return got


def label(md, want):
    """「名字：值」单行写法的值，值也可以是紧接着的一条列表；没写返回空。"""
    hit = re.search(rf"^\s*(?:[-*+>]\s+)*(?:{want})\s*[:：][ \t]*(?:\n(?=\s*[-*+]\s))?(.*)",
                    re.sub(r"\*\*|__", "", prose(md)), re.I | re.M)
    return hit[1].strip() if hit else ""


def status(md):
    """Status 那行的第一个词，后面常跟着说明。"""
    return re.split(r"[\s（(，,。]", label(md, "Status|状态").replace("`", ""))[0].lower()


def filled(text):
    """去掉列表记号和勾选框以后，还有没有真内容。"""
    lines = [re.sub(r"^[\s>]*(?:[-*+]|\d+[.)])?\s*(?:\[[ xX]?\])?\s*", "", line) for line in text.splitlines()]
    return any(line and not re.fullmatch(r"[（(]?(?:无|待补|待定|TODO|TBD|N/?A|none|…|[.-]+)[）)。.]*", line, re.I)
               for line in lines)


def opening_checks(md):
    """to-tickets 的本地卡模板没有「验收标准」标题，勾选项直接写在第一个小标题之前。"""
    opening = re.split(r"^ {0,3}#{2,6}\s", prose(md), maxsplit=1, flags=re.M)[0]
    return "\n".join(re.findall(r"^\s*[-*+]\s+\[[ xX]\].*", opening, re.M))


def triage_labels(root):
    """规范角色 → 项目里实际的标签名，来自 triage-labels.md 表格的前两列。"""
    table = dict(re.findall(r"^\|[ `]*([\w-]+)[ `]*\|[ `]*([^\s|`][^|`]*?)[ `]*\|",
                            read(root / AGENTS / "triage-labels.md") or "", re.M))
    return {role: table.get(role, role) for role in ROLES}


# ---------- start ----------

def config_gaps(r):
    gaps = []
    for name in ("issue-tracker.md", "domain.md"):
        text = read(r.root / AGENTS / name)
        if text is None:
            gaps.append(f"没有 {AGENTS}/{name}")
        elif "{{" in text:
            gaps.append(f"{AGENTS}/{name} 里还有没填的 {{{{ 占位")
    refs = set(re.findall(rf"(?:\]\((?:\./)?|(?<![\w/])(?:{AGENTS}/|(?=triage-labels)))([\w-]+\.md)",
                          read(r.root / AGENTS / "issue-tracker.md") or ""))
    refs -= {"issue-tracker.md", "domain.md", "" if on_github(r) else "triage-labels.md"}  # 本地看板可以没有标签表
    gaps += [f"issue-tracker.md 引用的 {AGENTS}/{name} 不在" for name in sorted(refs)
             if not (r.root / AGENTS / name).is_file()]
    parts = [section(read(r.root / name) or "", "agent skills") for name in ("AGENTS.md", "CLAUDE.md")]
    if not any("issue-tracker.md" in part and "domain.md" in part for part in parts):
        gaps.append("AGENTS.md（或 CLAUDE.md）没有「Agent skills」一节指向 issue-tracker.md 和 domain.md")
    return gaps


def plugin_line():
    path = Path.home() / ".claude/plugins/installed_plugins.json"
    try:
        plugins = json.loads(path.read_text(encoding="utf-8"))["plugins"]
        found = sorted({one["version"] for name, installs in plugins.items()
                        if name.split("@")[0] == "mattpocock-skills" for one in installs})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return f"没查到版本（读不了 {path}）"
    if not found:
        return "没装，技能原文用 find 找"
    if found == [MATT_VERSION]:
        return f"{MATT_VERSION}，和 matt-flow 依据的版本一致"
    return (f"{'、'.join(found)}，matt-flow 是按 {MATT_VERSION} 写的："
            "第一张卡里提醒常浩「Matt 技能更新了，matt-flow 需要复核」")


def progress(r):
    """CURRENT.md 和 .scratch/*/flow.md 里的「X 档 · 第 n 站」进度行，都以主目录的为准。"""
    for path in [r.main / "CURRENT.md", *sorted(r.main.glob(".scratch/*/flow.md"))]:
        for hit in re.findall(r"^.*\d\s*档\s*·\s*第\s*\d+\s*站.*$", read(path) or "", re.M):
            yield f"{path.relative_to(r.main)}：{hit.strip()}"


def unfinished(r, opened, done):
    """带卡号的 worktree、没并进 main 的分支、开着的 PR，按分支合成一条，新的在前。返回 (各条, 没查到的原因)。"""
    ahead, why = run(r.root, "git", "for-each-ref", f"--no-merged={r.base}",
                     "--format=%(refname:lstrip=2)", "refs/heads")
    names = {n for n in r.trees if re.match(r"(?:claude|codex)/(?:.+-)?\d+(?:-|$)", n)} | set(ahead.splitlines())
    # change-review/ 是 agent-kit 审改动时自己建的快照，不是谁在做的活。
    names = {n for n in names if (n, r.heads[n][0]) not in done and not n.startswith("change-review/")}
    prs, items = {p["headRefName"]: p for p in opened}, []
    for name in names | set(prs):
        pr = prs.get(name)
        bits = [name + ("（你在这里）" if name == r.branch else "")]
        bits += [f"PR #{pr['number']}{'（草稿）' if pr['isDraft'] else ''}"] if pr else []
        bits += [f"worktree {r.trees[name]}"] if name in r.trees else []
        when = (r.heads[name][1] if name in r.heads
                else datetime.fromisoformat(pr["updatedAt"].replace("Z", "+00:00")).timestamp())
        items.append((when, " · ".join([*bits, clock(when)])))
    return [text for _, text in sorted(items, reverse=True)], why


def cmd_start(a):
    r = repo(a.dir)
    if r.git:
        # 平常的 git status 会顺手改写 .git/index，这里只读。
        count = len(git(r.root, "--no-optional-locks", "status", "--porcelain").splitlines())
        print(f"仓库：{r.root}，" + ("主目录" if r.main == r.root else f"worktree，主目录是 {r.main}"))
        print(f"分支：{r.branch or '不在分支上（游离 HEAD）'}，" + (f"有 {count} 处没提交的改动" if count else "没有没提交的改动"))
    else:
        print(f"仓库：{r.root}，不是 git 仓库；1 档起要先问常浩要不要 git init")

    *views, (opened, done, why_prs) = together(
        *[partial(gh, r.root, "repo", "view", place, "--json", "visibility,nameWithOwner") for place in r.github],
        lambda: pulls(r))
    # 有几个远端就查几个：只看一个，会把公开的报成私有。有一个公开或查不到，就按公开算。
    exposed, lines = bool(r.strange), []
    for (place, names), (view, why) in zip(r.github.items(), views):
        private = bool(view) and view["visibility"] == "PRIVATE"
        exposed |= not private
        lines.append((view["nameWithOwner"] if view else place)
                     + (f"（远端 {'、'.join(names)}）" if len(r.github) + len(r.strange) > 1 else "")
                     + ("，私有" if private else "，公开" if view else f"，公开与否没查到，按公开算（{why}）"))
    lines += [f"远端 {name} 认不出是不是 GitHub，公开与否没查到，按公开算" for name in r.strange]
    print("GitHub：" + ("；".join(lines) or "没接"))
    if exposed:
        print("  issue、卡、PR、提交说明都会公开：带常浩原话或内部信息的，先把那几句列给他，他同意才发\n"
              "  他不同意公开的，原话写进主目录 .scratch/<功能>/原话.md（先确认没进 git），issue 里写「原话在本机」，实现和审查照样对照它")
    print("任务卡放：" + ("GitHub Issues" if on_github(r) else "本地 .scratch/")
          + ("" if r.remotes else "；还没接 GitHub，建不建仓库由常浩定"))

    gaps = config_gaps(r)
    station = "setup-matt-pocock-skills，只补缺的" if (r.root / "AGENTS.md").is_file() else "project-starter（没有 AGENTS.md）"
    print("2、3 档用的配置（0、1 档不用管）：" + (f"缺 {len(gaps)} 样，第一站走 {station}" if gaps else "齐了"))
    for gap in gaps:
        print(f"  - {gap}")
    print(f"Matt 插件：{plugin_line()}")

    flows = list(progress(r))
    work, why_work = unfinished(r, opened, done) if r.git else ([], "")
    print(f"记着进度的流程：{f'{len(flows)} 条' if flows else '没有'}")
    for flow in flows:
        print(f"  - {flow}")
    more = f"，只列最近 {SHOW} 条" if len(work) > SHOW else ""
    print(f"没收尾的分支和 PR：{f'{len(work)} 条{more}' if work else '没有'}")
    for item in work[:SHOW]:
        print(f"  - {item}")
    if why_work:
        print(f"  没并进 main 的分支没查到（{why_work}）")
    if why_prs:
        print(f"  PR 没查全（{why_prs}）：开着的可能没列出来，合并过没删的旧分支可能混在里面")

    print("下一步：" + ("他要接着做的，先在上面对上号，开工前跑 claim <卡号>；是新任务就判档。" if flows or work else "判档。")
          + "别等做完，现在就跟他说一句「〈几〉档，因为〈…〉」，他好当场纠正，最后的答复开头也带上。"
          + "0、1 档直接做；2、3 档" + (f"第一站走 {station}" if gaps else "从第一站开始"))
    return 0


# ---------- claim ----------

def local_cards(r, number):
    """本地看板里这个号的卡：功能名 → 文件。主目录的优先，worktree 里的是开卡那天的旧样子。"""
    found = {}
    for root in (r.main, r.root):
        for path in sorted(root.glob(".scratch/*/issues/*.md")):
            if re.match(rf"0*{number}(?:-|\.md$)", path.name):
                found.setdefault(path.parts[-3], path)
    return found


def cmd_claim(a):
    feature, number = a.card
    r = repo(a.dir)
    github = not feature and on_github(r)
    others, mine, unknown, notes, closed = [], [], [], [], False
    if not r.git:
        unknown.append("分支和 worktree（不是 git 仓库）")

    if not github:
        cards = local_cards(r, number)
        if not feature and len(cards) > 1:
            print(f"没查：{'、'.join(sorted(cards))} 都有 {number} 号卡")
            print(f"下一步：写明是哪个功能的再查，如 claim {sorted(cards)[0]}-{number}")
            return 4
        feature = feature or "".join(cards)
        path, roles = cards.get(feature), triage_labels(r.root)
        word = status(read(path)) if path else ""
        if word:
            print(f"卡：{path}，Status 是 {word}")
        else:
            unknown.append(f"{path} 里的 Status" if path else f".scratch/{feature or '*'}/issues/ 里没有 {number} 号卡，核对卡号")
        closed = bool(re.match(r"done|complete|resolved|closed|已?完成", word)) or word == roles["wontfix"].lower()
        if word and not closed and word not in {name.lower() for name in roles.values()}:
            others.append(f"卡上 Status 写着 {word}")
    card = number if github else rf"{re.escape(feature)}-0*{number}"
    pattern = rf"(claude|codex)/{card}(?:-|$)"

    *heads, (opened, done, why_prs), (issue, why_issue) = together(
        *[partial(run, r.root, "git", "ls-remote", "--heads", name) for name in r.remotes], lambda: pulls(r),
        lambda: gh(r.root, "issue", "view", number, "--json", "number,title,state,assignees,url") if github else (None, ""))
    remote = {}
    for name, (live, why) in zip(r.remotes, heads):
        if why:
            unknown.append(f"远端分支（没连上 {name}）")
        for line in live.splitlines():
            oid, ref = line.split("\t")
            remote.setdefault(ref.removeprefix("refs/heads/"), set()).add(oid)
    if github and r.git and not r.remotes:
        unknown.append("远端分支和 PR（卡在 GitHub 上，这个目录却没有远端）")
    if why_prs:
        unknown.append(f"PR（{why_prs}）")
    prs, old = {p["headRefName"]: p for p in opened}, []

    def tell(p):
        return f"PR #{p['number']}「{p['title']}」{'草稿，' if p['isDraft'] else ''}{p['author']['login']} 开的"

    for name in sorted({*r.heads, *remote, *prs}):
        if not re.match(rf"[^/]+/{card}(?:-|$)", name):
            continue
        ends = {r.heads.get(name, ("",))[0], *remote.get(name, ())} - {""}
        if ends and name not in prs and all((name, oid) in done for oid in ends):
            old.append(name)
            continue
        who = re.match(pattern, name)
        if not who:
            notes.append(f"分支 {name} 也带这个卡号，名字不是照约定起的，打开看一眼")
            continue
        bits = [f"{who[1].capitalize()} 的分支 {name}"]
        bits += [f"worktree {r.trees[name]}"] if name in r.trees else []
        bits += [tell(prs[name])] if name in prs else []
        bits += [f"最后提交 {clock(r.heads[name][1])}"] if name in r.heads else ["只在远端"]
        (mine if name == r.branch else others).append(" · ".join(bits))
    if old:
        notes.append(f"已经合并、没删的旧分支 {'、'.join(old)}")

    this = rf"(?<![\w/-])#{number}(?!\d)"  # 不认 #112、#120，也不认别的仓库的 other#12
    closes = rf"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|part of)[\s:：]+(?:#\d+[\s,，、和]*)*{this}"
    for p in opened if github else []:  # 本地看板的卡号和 PR 里写的 #号不是一套
        if re.match(pattern, p["headRefName"]):
            continue
        if re.search(this, p["title"]) or re.search(closes, p["body"]):
            (mine if p["headRefName"] == r.branch else others).append(f"{tell(p)}，写明做这张卡，分支 {p['headRefName']}")
        elif re.search(this, p["body"]):
            notes.append(f"{tell(p)}，正文提到 #{number}，没写要关它，打开看一眼")
    if why_issue:
        unknown.append(f"issue #{number}（{why_issue}）")
    elif github and "/pull/" in issue["url"]:
        unknown.append(f"#{number} 是 PR，不是卡，核对卡号")
    elif github:
        closed = issue["state"] != "OPEN"
        who = "、".join(person["login"] for person in issue["assignees"])
        print(f"卡：#{number}「{issue['title']}」，{'已经关了' if closed else '开着'}，{f'指派给 {who}' if who else '没有指派人'}")
        if who:
            (mine if re.match(pattern, r.branch) else others).append(f"issue 指派给了 {who}")

    for title, found in (("有人在做", others), ("你自己", mine), ("没查到", unknown), ("不算在做", notes)):
        for item in found:
            print(f"{title}：{item}")
    if closed:
        print("下一步：这张卡已经做完或关了，别重做：先核对卡号，要重开的问常浩")
    elif others:
        print("下一步：停下，把「有人在做」的列给常浩三选一：接手（在 PR 或 issue 留一句「由 X 接手」）、换一张卡、等它做完。"
              "桌面版先用 list_sessions 看有没有会话开在那个 worktree 上")
    elif unknown:
        print("下一步：「没查到」不等于没人在做：卡号不对的先核对，其余重查一次，还查不到就照实告诉常浩，由他定开不开工")
    elif mine:
        print("下一步：只有你自己在做，接着做")
    else:
        name = number if github else f"{feature}-{path.stem.split('-')[0]}"
        # 前几站改的这些没提交，新开的 worktree 里就没有
        loose = [x for x in ("GLOSSARY.md", "docs/adr", "" if github else f".scratch/{feature}")
                 if x and git(r.main, "--no-optional-locks", "status", "--porcelain", "--", x)]
        if loose:
            print(f"先办：主目录的 {'、'.join(loose)} 有没提交的改动，新开的 worktree 里看不到。这次前几站改的，"
                  + ("随这张卡的分支一起提交，不直接进 main" if r.remotes else "先提交进本地 main") + "；不是这次改的别动")
        print(f"下一步：没人在做，从 {r.base if r.remotes else '本地 main'} 开 worktree 分支 claude/{name}-<短名>（Codex 用 codex/）"
              + ("" if github else "；做完并进本地 main（定拆法时没问过他的，先问），把验收项打勾、Status 改成 done"))
    return 3 if closed or others else 4 if unknown else 0


# ---------- cards ----------

def problems(body, labels, roles, native):
    """每张卡都要有的四样：分流标签、验收标准、被谁挡着、常浩原话。返回要改的地方。"""
    bad = []
    # wayfinder 画地图时开的决策卡不带分流标签，带的是正好一个 wayfinder:<类型>。
    kinds = {x for x in labels if x.startswith("wayfinder:")}
    hits = kinds or {x for x in labels if x.lower() in {name.lower() for name in roles.values()}}
    if not hits:
        now = "、".join(filter(None, labels))
        bad.append(f"没有分流标签{f'，现在是 {now}' if now else ''} → 加一个（本地卡写在 Status 那行），"
                   f"拆出来的卡默认 {roles['ready-for-agent']}，可选 {'、'.join(roles.values())}")
    elif len(hits) > 1:
        bad.append(f"{'类型' if kinds else '分流'}标签有 {len(hits)} 个（{'、'.join(sorted(hits))}）→ 只留一个")

    want = r"验收(?:标准|条件)?|acceptance(?: criteria)?|怎样算\w*|完成标准"
    if not filled(section(body, want) or label(body, want) or opening_checks(body)):
        bad.append("没写验收标准，或者是空的 → 加一节「## 验收标准」，逐条写做到什么样算完")

    want = "blocked by|被谁挡着|依赖|阻塞"
    if not (section(body, want) or label(body, want)).strip():
        count, why = native()
        if not count:
            bad.append("没写被谁挡着" + (f"，GitHub 原生阻塞关系也没查到（{why}）" if why else "")
                       + " → 加一节「## 被谁挡着」，写挡着它的卡号；没有就写「无，可以直接开始」")

    if not filled(section(body, "常浩原话")):
        bad.append("没有「## 常浩原话」一节，或者是空的 → 从需求文档的原话区挑出和这张卡有关的，一字不改放在末尾；"
                   "他不同意公开的写「原话在本机」，确实没有相关的照实写明，不编")
    return bad


def tidy(text):
    """行尾空白和首尾空行不算差。返回 (第一行是原文第几行, 各行)。"""
    lines = [line.rstrip() for line in text.splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    first = next((i for i, line in enumerate(lines) if line), 0)
    return first + 1, lines[first:]


def differences(draft, card):
    """逐处写明差在哪几行，从开始不一样的地方截一小段。"""
    def spot(first, lines, start, end, at):
        if start == end:
            return "没有"
        return f"第 {first + start}{f'–{first + end - 1}' if end - start > 1 else ''} 行「{lines[start][at:at + 40]}」"

    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(None, draft[1], card[1], autojunk=False).get_opcodes():
        if op != "equal":
            same = os.path.commonprefix([draft[1][a1], card[1][b1]]) if op == "replace" else ""
            at = max(0, len(same) - 10)
            yield f"草稿{spot(*draft, a1, a2, at)}，卡上{spot(*card, b1, b2, at)}"


def compare(body, drafts):
    """和最像的那份草稿逐行对，返回 (草稿名, 差在哪)。"""
    best = max(drafts, key=lambda name: difflib.SequenceMatcher(None, drafts[name], body, autojunk=False).quick_ratio())
    draft, card = tidy(drafts[best]), tidy(body)
    # 草稿第一行的「# 标题」是给 issue 标题用的，正文里没有它不算差。
    if draft[1] and re.match(r"#\s", draft[1][0]) and draft[1][:1] != card[1][:1]:
        skipped, rest = tidy("\n".join(draft[1][1:]))
        draft = (draft[0] + skipped, rest)
    return best, list(differences(draft, card))


def expand(refs):
    """目录换成里面的 .md；一份都没有的原样留着，后面会报读不到，不当成查过。"""
    for ref in refs:
        yield from map(str, sorted(Path(ref).glob("*.md")) or [ref])


def load(root, ref, labels):
    """读一张卡：issue 号从 GitHub 读，其余当文件读，文件没给标签的看 Status 那行。"""
    number = re.fullmatch(r"#?(\d+)", ref)
    if not number:
        body = read(ref)
        return SimpleNamespace(name=ref, body=body, labels=labels or [status(body or "")], native=lambda: (0, ""),
                               why="没有这个文件，或读不了" if body is None else "")
    data, why = gh(root, "issue", "view", number[1], "--json", "number,title,labels,body,url")
    if why or "/pull/" in data["url"]:
        return SimpleNamespace(name=f"#{number[1]}", why=why or "这是 PR，不是卡")
    # to-tickets 用 GitHub 原生阻塞关系时，正文里可以不写这一节，所以正文没写的再查一次。
    return SimpleNamespace(
        name=f"#{number[1]}「{data['title']}」", body=data["body"], labels=[x["name"] for x in data["labels"]], why="",
        native=lambda: gh(root, "api", f"repos/{{owner}}/{{repo}}/issues/{number[1]}",
                          "--jq", ".issue_dependencies_summary.total_blocked_by // 0"))


def cmd_cards(a):
    root = repo(a.dir).root
    roles = triage_labels(root)
    labels = [name.strip() for one in a.labels for name in one.split(",")]
    drafts = {path: read(path) for path in expand(a.against)}
    missing = [path for path, text in drafts.items() if text is None]
    for path in missing:
        print(f"{path}：读不到草稿")
        del drafts[path]
    cards = together(*[partial(load, root, ref, labels) for ref in (a.cards or expand(a.draft))])

    wrong, matched = False, set()
    for card in cards:
        if card.why:
            missing.append(card.name)
            print(f"{card.name}：读不到（{card.why}）")
            continue
        bad = problems(card.body, card.labels, roles, card.native)
        if drafts:
            draft, diffs = compare(card.body, drafts)
            matched.add(draft)
            bad += [f"和 {draft} 对不上：{diff}" for diff in diffs]
        wrong |= bool(bad)
        print(f"{card.name}：" + (f"{len(bad)} 处要改" if bad else "没问题"))
        for item in bad:
            print(f"  - {item}")
    for path in sorted(set(drafts) - matched):
        wrong = True
        print(f"{path}：没有卡和它对上，是没发，还是漏给了卡号")

    print(f"下一步：查了 {len(cards)} 张，" + (
        f"有 {len(missing)} 份读不到，读到之前不算查过" if missing
        else "照上面改完再查一遍" if wrong and a.draft
        else "改回确认时的样子直接改；要改成和确认时不一样的，先列给常浩确认。改完再查一遍" if wrong
        else "可以发；发完用 cards <卡号 …> --against <这些草稿> 读回" if a.draft
        else "都没问题，交付时写明读回结果；开第一张卡之前跑 claim <卡号>"))
    return 2 if missing else 1 if wrong else 0


# ---------- find ----------

def cmd_find(a):
    home = Path.home()
    if a.codex or ".agents" in Path(__file__).parts:  # Codex 从 ~/.agents/skills/ 里跑
        spots = [home / ".agents/skills" / a.name / "SKILL.md"]
    else:
        plugin = home.glob(f".claude/plugins/marketplaces/*/mattpocock-skills/skills/*/{a.name}/SKILL.md")
        spots = [home / ".claude/skills" / a.name / "SKILL.md",
                 *sorted(plugin, key=lambda p: (p.parts[-3] == "in-progress", p))]
    found = [p for p in spots if p.is_file()]
    if not found:
        print(f"没找到 {a.name} 的原文，停在这一站，不凭记忆做")
        return 1
    print(f"原文：{found[0]}" + ("（插件里的未发布草稿）" if found[0].parts[-3] == "in-progress" else ""))
    for path in found[1:]:
        print(f"还有一份，不用：{path}")
    print("下一步：读原文照做，它引用的同目录文件按需读" + (f"。{ASIDES[a.name]}" if a.name in ASIDES else ""))
    return 0


# ---------- 命令行 ----------

def folder(text):
    path = Path(text).expanduser().resolve()
    if not path.is_dir():
        raise argparse.ArgumentTypeError(f"没有这个目录：{text}")
    return path


def card_number(text):
    hit = re.fullmatch(r"(?:(.+)-)?#?0*([1-9]\d*)", text)
    if not hit:
        raise argparse.ArgumentTypeError(f"卡号写数字，本地看板的写 <功能>-<卡号>：{text}")
    return hit[1], hit[2]


def skill_name(text):
    if not re.fullmatch(r"[a-z0-9-]+", text):
        raise argparse.ArgumentTypeError(f"技能名只能有小写字母、数字、连字符：{text}")
    return text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--dir", type=folder, default=".", help="项目目录，默认当前目录")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("start", parents=[common], help="开工前一次查清").set_defaults(func=cmd_start)
    p = commands.add_parser("claim", parents=[common], help="撞卡检查")
    p.add_argument("card", type=card_number, help="卡号；本地看板的写 <功能>-<卡号>")
    p.set_defaults(func=cmd_claim)
    p = commands.add_parser("cards", parents=[common], help="发卡前自查、发卡后读回")
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument("cards", nargs="*", default=[], help="issue 号，或本地看板的卡文件")
    which.add_argument("--draft", nargs="+", help="还没发的卡草稿")
    p.add_argument("--labels", nargs="+", default=[], help="草稿发出去时要带的标签")
    p.add_argument("--against", nargs="+", default=[], help="确认过的草稿文件或目录，和读回的正文逐字对")
    p.set_defaults(func=cmd_cards)
    p = commands.add_parser("find", parents=[common], help="找 Matt 技能的原文")
    p.add_argument("name", type=skill_name)
    p.add_argument("--codex", action="store_true", help="查 ~/.agents/skills")
    p.set_defaults(func=cmd_find)
    a = parser.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
