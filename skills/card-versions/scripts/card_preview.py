#!/usr/bin/env python3
"""检查本地卡片。实发仅限本机指定的机器人给已核实的本人私聊。"""
import argparse
import ast
import copy
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

LABELS = "ABCDE"
PREFIX = re.compile(r"^(?:\s*【预览\s+[^【】\n]+】\s*)+")
# 只接收静态预览用的卡片子集。按钮仅保留外观。
COMPONENTS = {"markdown", "plain_text", "hr", "table", "column_set", "column",
              "collapsible_panel", "div", "button", "text_tag"}


class SendError(Exception):
    pass


def need(ok, message):
    if not ok:
        raise SendError(message)


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def title_of(card):
    try:
        text = card["header"]["title"]["content"]
        return text.strip() if isinstance(text, str) else ""
    except (TypeError, KeyError):
        return ""


def body_elements(card):
    body = card.get("body")
    return body.get("elements") if isinstance(body, dict) else None


def walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def inspect(card):
    if not isinstance(card, dict):
        return ["需要卡片对象"], []
    errors, notes = [], []
    if not PREFIX.sub("", title_of(card)).strip():
        errors.append("没有标题")
    body = body_elements(card)
    if (card.get("schema") != "2.0" or not isinstance(body, list) or not body
            or set(card) - {"schema", "header", "body", "config"}):
        errors.append("仅支持有正文的 2.0 静态卡片")
    count = sum("tag" in n for n in walk(body))
    if count > 199:
        errors.append("超过飞书上限 199 个组件")
    elif count >= 180:
        notes.append("组件数接近上限")
    for node in walk(card):
        if "tag" in node and node["tag"] not in COMPONENTS:
            errors.append("含不支持的组件，改用静态文字")
        if node.get("tag") == "markdown" and r"\n" in str(node.get("content", "")):
            notes.append("正文含反斜杠和 n 的字面量，请核对是否本该换行")
        if node.get("tag") == "button":
            notes.append("预览按钮点了不会有真实效果，发送副本将禁用并去掉动作")
        elif set(node) & {"action", "actions", "behaviors", "url", "multi_url", "href",
                          "form_action_type", "callback", "action_url", "card_link"}:
            errors.append("不允许动作或跳转")
        for value in node.values():
            if isinstance(value, str) and re.search(r"(?i)://|<a\b|<at\b|\]\s*\(", value):
                errors.append("请移除链接和提及")
    return sorted(set(errors)), sorted(set(notes))


def with_label(card, label):
    result = copy.deepcopy(card)
    result["header"]["title"] = {"tag": "plain_text",
        "content": f"【预览 方案 {label}】" + PREFIX.sub("", title_of(card))}
    result["config"] = {"enable_forward": False}
    for node in walk(result):
        if node.get("tag") == "button":
            text = node.get("text", {})
            caption = text.get("content") if isinstance(text, dict) else ""
            need(isinstance(caption, str) and caption.strip(), "按钮缺少静态文字")
            node.clear()
            node.update(tag="button", text={"tag": "plain_text", "content": caption}, disabled=True)
    return result


def installed_cli():
    """按实际安装位置核对程序，项目提供的同名程序不能直接运行。"""
    found = shutil.which("lark-cli")
    need(found and Path(found).is_absolute(), "找不到已安装的飞书程序")
    actual = Path(found).resolve(strict=True)
    root = Path.home().resolve() / ".nvm/versions/node"
    need(actual.is_relative_to(root), "不是已登记位置的飞书程序")
    version = actual.relative_to(root).parts[0]
    install = root / version
    need(re.fullmatch(r"v\d+\.\d+\.\d+", version)
         and actual == install / "lib/node_modules/@larksuite/cli/scripts/run.js",
         "飞书程序不在受支持的安装路径")
    return actual, install / "bin"


def cli(app, *args):
    # 不读取原始配置，不换 profile，不输出 CLI 错误正文或凭据。
    # 只走本人指定的现有亚古兽应用，隔离宿主会话的其他机器人上下文。
    env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG", "TMPDIR", "USER", "LOGNAME") if k in os.environ}
    executable, bindir = installed_cli()
    env["PATH"] = str(bindir) + os.pathsep + os.defpath
    proc = subprocess.run([str(executable), "--profile", app, *args], env=env,
                          capture_output=True, text=True, timeout=60)
    need(proc.returncode == 0, "飞书调用失败，退出码 %d，先核实结果，不自动重发" % proc.returncode)
    obj = json.loads(proc.stdout)
    need(isinstance(obj, dict) and obj.get("ok", True) is True and obj.get("code", 0) == 0,
         "飞书未确认成功")
    return obj


def registration(filename, field):
    # 仅读取已装应用脚本中的公开路由常量。既不执行它们，也不加载 Hermes 配置。
    folder = Path.home() / ".hermes/profiles/agumon/scripts"
    source = (folder / filename).read_text(encoding="utf-8")
    matches = [n.value for n in ast.parse(source).body if isinstance(n, ast.Assign)
               and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and n.targets[0].id == field]
    need(len(matches) == 1, "缺少唯一的本机亚古兽登记")
    return ast.literal_eval(matches[0])


def identity():
    app = registration("memdaily_data.py", "PROFILE")
    owner = registration("memdaily_data.py", "ME")
    need(re.fullmatch(r"cli_[a-z0-9]+", app) and re.fullmatch(r"ou_[a-zA-Z0-9]+", owner)
         and owner == registration("sidebar_reports.py", "OWNER"), "本人收件人登记不一致")
    bot = cli(app, "whoami", "--as", "bot")
    need(bot.get("appId") == app and bot.get("identity") == "bot" and bot.get("available") is True,
         "亚古兽机器人不可用")
    auth = cli(app, "auth", "status", "--json")
    # 只比较本地绑定的应用与本人标识，不用个人身份请求业务接口。
    user = auth.get("identities", {}).get("user", {})
    need(auth.get("appId") == app and user.get("available") is True
         and user.get("userName") == "常浩" and user.get("openId") == owner,
         "亚古兽应用的本人绑定不可用或不匹配")
    info = cli(app, "api", "GET", "/open-apis/bot/v3/info", "--as", "bot")
    need(info.get("identity") == "bot" and info["data"].get("app_name") == "亚古兽-Hermes",
         "飞书未确认亚古兽应用")
    return app, owner


def read_back(app, record):
    mid = record["message_id"]
    got = cli(app, "api", "GET", "/open-apis/im/v1/messages/" + mid, "--as", "bot")
    items = got["data"]["items"]
    need(len(items) == 1, "回读条数不符")
    msg = items[0]
    need(got.get("identity") == "bot" and msg.get("message_id") == mid and msg.get("chat_id") == record["chat_id"]
         and msg.get("msg_type") == "interactive" and not msg.get("deleted"), "回读消息或私聊不符")
    need("chat_type" not in msg or msg["chat_type"] == "p2p", "回读会话类型不符")
    body = json.loads(msg["body"]["content"])
    title = title_of(body) or body.get("title")
    need(title == record["title"], "回读标题不符或已降级")
    record["chat_type"] = msg.get("chat_type")
    record["returned_digest"] = digest(body)
    record["read_back"] = True


def sync(stream, item):
    stream.write(json.dumps(item, ensure_ascii=False) + "\n")
    stream.flush()
    os.fsync(stream.fileno())


def publish(cards, out):
    app, owner = identity()
    batch = digest([app, owner, [c for _, _, c in cards]])
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    log = out / "card-preview.jsonl"
    fd = os.open(log, os.O_CREAT | os.O_APPEND | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a+", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        old = []
        keys = {digest([app, owner, c])[:40] for _, _, c in cards}
        for raw in stream:
            need(raw.endswith("\n"), "记录不完整，请先核实历史")
            event = json.loads(raw)
            if event.get("batch") == batch:
                old.append(event)
            else:
                need(not any(c.get("key") in keys for c in event["cards"]),
                     "已在其他批次尝试，先核实回执，不重复发")
        if old:
            need(old[-1].get("state") == "complete", "此批已尝试，先按回执核实，不能重发")
            print(json.dumps({"batch": batch, "cached": True, "cards": old[-1]["cards"]}, ensure_ascii=False))
            return
        records = []
        def save(state):
            sync(stream, {"batch": batch, "at": datetime.now().astimezone().isoformat(),
                          "state": state, "cards": records})
        for path, label, card in cards:
            need(identity() == (app, owner), "发送身份变化")
            key = digest([app, owner, card])[:40]
            record = {"label": label, "title": title_of(card), "card": str(path),
                      "key": key, "sent_digest": digest(card), "read_back": False}
            records.append(record)
            save("pending")
            result = cli(app, "im", "+messages-send", "--user-id", owner, "--msg-type", "interactive",
                         "--content", json.dumps(card, ensure_ascii=False), "--idempotency-key", key,
                         "--as", "bot", "--format", "json")
            data = result["data"]
            record.update(message_id=data.get("message_id"), chat_id=data.get("chat_id"))
            save("sent")
            need(result.get("identity") == "bot" and re.fullmatch(r"om_[a-zA-Z0-9]+", record["message_id"])
                 and re.fullmatch(r"oc_[a-zA-Z0-9]+", record["chat_id"]), "缺少有效机器人私聊回执")
            read_back(app, record)
            save("checked")
        save("complete")
        print(json.dumps({"batch": batch, "cards": records}, ensure_ascii=False))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").add_argument("card", nargs="+")
    sub.add_parser("doctor")
    send = sub.add_parser("send")
    send.add_argument("--card", action="append", required=True)
    send.add_argument("--label", action="append")
    send.add_argument("--out", required=True)
    options = send.add_mutually_exclusive_group(required=True)
    options.add_argument("--dry-run", action="store_true")
    options.add_argument("--send-to-self", action="store_true")
    args = p.parse_args(argv)
    try:
        if args.cmd == "doctor":
            identity()
            print("指定机器人和本人身份已核对")
            return 0
        cards = []
        paths = [Path(f).expanduser().resolve(strict=True) for f in args.card]
        for path in paths:
            card = json.loads(path.read_text(encoding="utf-8"))
            errors, notes = inspect(card)
            for note in notes:
                print(note, file=sys.stderr)
            need(not errors, "不能发：" + "、".join(errors))
            cards.append(card)
        if args.cmd == "check":
            print("检查通过")
            return 0
        labels = args.label or list(LABELS[:len(cards)])
        need(1 <= len(cards) <= len(LABELS) and len(labels) == len(cards) == len(set(labels))
             and all(re.fullmatch(r"[A-E](?:·[一二三四五六七八九十0-9]{1,3})?", s) for s in labels),
             "请给每张卡一个不同的方案标记")
        need(len(cards) == 1 or all("·" not in label for label in labels), "带修订号时只发一张")
        ready = [(path, label, with_label(card, label)) for path, label, card in zip(paths, labels, cards)]
        if args.dry_run:
            for _, _, card in ready:
                print("会发：" + title_of(card))
        else:
            publish(ready, Path(args.out).expanduser())
        return 0
    except (OSError, SyntaxError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError, SendError) as exc:
        print(str(exc) if isinstance(exc, SendError) else "未完成，请核对证据记录：" + type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
