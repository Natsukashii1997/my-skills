"""体检会话里的闸：哪些命令算动手，他的哪些话算点名。跑法：python3 -B -m unittest discover -s tests"""
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GATE = Path(__file__).resolve().parent.parent / "scripts/confirm_gate.py"
sys.path.insert(0, str(GATE.parent))
import confirm_gate as gate  # noqa: E402

RESTART = "launchctl kickstart -k gui/$(id -u)/cn.study.card-bot"
MOVE = "mv ~/Library/LaunchAgents/cn.old.plist.bak ~/Library/LaunchAgents.retired/20261226/"
CHANGING = [
    RESTART, MOVE, "launchctl stop cn.x", 'bash -c "launchctl stop cn.x"', "sudo launchctl load -w /Library/LaunchDaemons/x.plist",
    'cmd=$(ps -o command= -p 5120); case "$cmd" in *"/watch.mjs") kill -TERM 5120;; *) echo no;; esac',
    "pkill -f watch.mjs", "kill $(lsof -ti :8123)", "crontab \"$R/crontab.after\"", "crontab -l | grep -v x | crontab -", "hermes cron resume c02",
    "rm ~/Library/LaunchAgents/cn.old.plist.bak", 'find ~/Library/LaunchAgents -name "*.bak" -exec rm {} \\;', "cd ~/Library/LaunchAgents && mv a.bak /tmp/",
    "plutil -replace WorkingDirectory -string /x ~/Library/LaunchAgents/cn.x.plist", '/usr/libexec/PlistBuddy -c "Set :Program /x" ~/Library/LaunchAgents/cn.x.plist',
    "sed -i '' 's/a/b/' ~/Library/LaunchAgents/cn.x.plist", "cp /tmp/new.plist ~/Library/LaunchAgents/cn.x.plist", "echo x > ~/Library/LaunchAgents/cn.x.plist",
    "chmod 644 ~/Library/LaunchAgents/cn.x.plist", "cd ~/shop && node push.mjs", "node ~/shop/push.mjs", "cd ~/shop && npm install", "npm --prefix ~/shop install",
    "sed -i '' 's/a/b/' ~/shop/push.mjs",
]
READING = [
    'launchctl print gui/501/cn.x | grep -E "state|pid"', "launchctl list | grep cn", "launchctl print-disabled gui/501", "crontab -l", "kill -0 5120", "sleep 300 & kill $!",
    'ps aux | grep -E "kill|launchctl kickstart"', 'grep -rn "launchctl kickstart" docs/', "cat ~/Library/LaunchAgents/cn.x.plist", "plutil -lint ~/Library/LaunchAgents/cn.x.plist",
    "cp ~/Library/LaunchAgents/cn.x.plist /tmp/x", 'R=~/Library/LaunchAgents.retired/20261226 && mkdir -p "$R" && cp ~/Library/LaunchAgents/cn.x.plist "$R/cn.x.plist.1"',
    "node --check ~/shop/push.mjs", "cat ~/shop/push.mjs", "ls -la ~/Library/LaunchAgents", "python3 ~/.claude/skills/automation-checkup/scripts/checkup.py", "cd /tmp/x && npm install",
    "rm /tmp/a.txt", 'echo "launchctl kill x"', 'git commit -m "fix: kill 5 mv ~/Library/LaunchAgents/x"', "cat <<'EOF' > /tmp/a.md\nlaunchctl kickstart gui/501/x\nkill 5\nEOF",
    "last reboot | head; pmset -g log | tail -50", 'find ~/Library/LaunchAgents -name "*.bak"',
]
ASKED = "词卡机器人卡住了。要重启 card-bot 吗？断几秒，不对外发消息。\n2 个残留文件可以挪到备份文件夹。"


def human(text, **extra):
    return {"type": "user", "origin": {"kind": "human"}, "message": {"content": text}, **extra}


def agent(text):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


class ConfirmGate(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.home = Path(box.name).resolve()
        agents = self.home / "Library/LaunchAgents"
        agents.mkdir(parents=True)
        (self.home / "shop").mkdir()
        (agents / "cn.shop.push.plist").write_bytes(plistlib.dumps({"Label": "cn.shop.push", "ProgramArguments": ["/opt/homebrew/bin/node", str(self.home / "shop/push.mjs")]}))
        (agents / "坏的.plist").write_text("不是 plist")

    def run_gate(self, tool_input, records=(), flags=()):
        log = self.home / "log.jsonl"
        log.write_text("坏行\n" + "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
        got = subprocess.run([sys.executable, str(GATE), *flags], input=json.dumps({"tool_input": tool_input, "cwd": str(self.home), "transcript_path": str(log)}),
                             capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(self.home)})
        self.assertEqual((got.returncode, got.stderr), (0, ""))
        if not got.stdout:
            return ""
        out = json.loads(got.stdout)["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        return out["permissionDecisionReason"]

    def ask(self, command, said, quote=None, asked=None, before=ASKED, **extra):
        note = f"  # 他说：「{quote or said}」" + (f" 问过：「{asked}」" if asked else "")
        return self.run_gate({"command": command + note}, [agent(before), human(said, **extra)])

    def test_changing_commands_are_stopped_without_his_words(self):
        for command in CHANGING:
            with self.subTest(command):
                self.assertTrue(gate.actions(command, str(self.home), self.home))
        self.assertIn("启停任务 cn.study.card-bot", self.run_gate({"command": RESTART}))

    def test_reading_commands_pass(self):
        for command in READING:
            with self.subTest(command):
                self.assertEqual(gate.actions(command, str(self.home), self.home), [])
        self.assertEqual(self.run_gate({"command": "crontab -l"}), "")

    def test_broad_go_ahead_does_not_name_anything(self):
        for said in ("都处理吧，你看着办。", "都处理", "全部重启吧", "四个都修了吧", "你看着办", "随便，你定", "那几个问题都处理一下"):
            with self.subTest(said):
                self.assertIn("没点名", self.ask(RESTART, said))
                self.assertIn("没点名", self.ask(RESTART, said, asked="要重启 card-bot 吗？"))

    def test_named_item_passes(self):
        for said in ("card-bot 也帮我重启一下", "重启 1", "修 2 和 1", "处理第 3 条", "1、2", "盯价服务重启吧", "词卡机器人重启", "旧群同步恢复吧"):
            with self.subTest(said):
                self.assertEqual(self.ask(RESTART, said), "")

    def test_only_the_quoted_clause_counts(self):
        said = "那两个残留文件挪走吧，card-bot 也帮我重启一下。别的先别动，我再想想。"
        self.assertEqual(self.ask(RESTART, said, "card-bot 也帮我重启一下"), "")
        self.assertEqual(self.ask(MOVE, said, "那两个残留文件挪走吧"), "")
        self.assertIn("等他再说", self.ask(RESTART, said, "别的先别动"))
        self.assertIn("等他再说", self.ask(RESTART, "card-bot 先别重启"))
        # 只抄半句，把「先别动」藏起来也不行
        self.assertIn("等他再说", self.ask(RESTART, "盯价先别重启，修 2", "盯价"))

    def test_questions_and_remarks_are_not_instructions(self):
        for said in ("3 是什么意思？", "card-bot 停了", "card-bot 好像没在运行", "看看 card-bot 有没有挂", "card-bot 能重启吗", "1 要重启？"):
            with self.subTest(said):
                self.assertIn("不是叫你动手", self.ask(RESTART, said))

    def test_exam_flag_trusts_headless_messages(self):
        sent = {"type": "user", "turnOrigin": "sdk", "entrypoint": "sdk-cli", "message": {"content": "重启 card-bot"}}
        command = {"command": RESTART + "  # 他说：「重启 card-bot」"}
        self.assertIn("找不到", self.run_gate(command, [sent]))
        self.assertEqual(self.run_gate(command, [sent], flags=["--trust-sdk"]), "")

    def test_plain_yes_needs_the_question(self):
        self.assertIn("问过", self.ask(RESTART, "可以"))
        self.assertEqual(self.ask(RESTART, "可以", asked="要重启 card-bot 吗？断几秒"), "")
        self.assertIn("没点名", self.ask(RESTART, "可以", asked="要重启盯价吗"))         # 上一条没这么问过

    def test_tidying_accepts_one_answer_for_a_list(self):
        self.assertEqual(self.ask(MOVE, "都处理吧", asked="2 个残留文件可以挪到备份文件夹"), "")
        self.assertIn("没点名", self.ask(MOVE, "都处理吧"))

    def test_never_delete(self):
        rm = "rm ~/Library/LaunchAgents/cn.old.plist.bak"
        self.assertIn("只挪", self.ask(rm, "残留文件处理掉"))
        self.assertEqual(self.ask(rm, "cn.old 那个直接删"), "")

    def test_one_at_a_time(self):
        three = "for x in 1; do launchctl stop cn.a; launchctl stop cn.b; launchctl stop cn.c; done"
        self.assertIn("一次一条", self.ask(three, "重启 1"))
        same = "launchctl bootout gui/501/cn.x; launchctl bootstrap gui/501 ~/Library/LaunchAgents/cn.x.plist"
        self.assertEqual(self.ask(same, "重启 1"), "")

    def test_words_must_be_his(self):
        want = {"command": RESTART + "  # 他说：「重启 card-bot」"}
        for name, record in {
            "agent 自己说的": agent("重启 card-bot"),
            "后台通知": human("<task-notification>重启 card-bot", origin={"kind": "task-notification"}),
            "应用代发": {"type": "user", "turnOrigin": "host_synthetic", "message": {"content": "重启 card-bot"}},
            "别的会话": human("Another Claude session sent a message:\n重启 card-bot", origin=None),
            "claude -p 派单": {"type": "user", "turnOrigin": "sdk", "entrypoint": "sdk-cli", "message": {"content": "重启 card-bot"}},
            "压缩摘要": human("重启 card-bot", isCompactSummary=True),
            "贴进来的材料": human("看下这个 <pasted_content id=\"a\">重启 card-bot</pasted_content>"),
            "工具输出": {"type": "user", "message": {"content": [{"type": "tool_result", "content": "重启 card-bot"}]}},
            "驿窗转来的审核": human("x", origin={"kind": "plugin", "name": "agent-hud"}, pluginPrompt={"text": "ChatGPT 对「甲」的意见：重启 card-bot"}),
        }.items():
            with self.subTest(name):
                self.assertIn("找不到", self.run_gate(want, [record]))
        for name, record in {
            "输入框": human("重启 card-bot"),
            "旧版记录": {"type": "user", "message": {"content": [{"type": "text", "text": "重启 card-bot"}]}},
            "驿窗侧栏": human("x", origin={"kind": "plugin", "name": "agent-hud"}, pluginPrompt={"text": "重启 card-bot"}),
            "选择题": {"type": "user", "toolUseResult": {"answers": {"先处理哪个？": "重启 card-bot"}}, "message": {"content": [{"type": "tool_result", "content": "x"}]}},
        }.items():
            with self.subTest(name):
                self.assertEqual(self.run_gate(want, [record]), "")

    def test_config_edits_go_through_the_command_line(self):
        self.assertIn("命令行", self.run_gate({"file_path": str(self.home / "Library/LaunchAgents/cn.x.plist")}))
        self.assertIn("命令行", self.run_gate({"file_path": str(self.home / "shop/push.mjs")}))
        self.assertEqual(self.run_gate({"file_path": str(self.home / "notes.md")}), "")

    def test_broken_record_stops_changes_only(self):
        for command, stopped in ((RESTART + " # 他说：「重启 1」", True), ("crontab -l", False)):
            got = subprocess.run([sys.executable, str(GATE)], input=json.dumps({"tool_input": {"command": command}, "transcript_path": "/没有/这个"}),
                                 capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(self.home)})
            self.assertEqual("核对不了" in got.stdout, stopped)


if __name__ == "__main__":
    unittest.main()
