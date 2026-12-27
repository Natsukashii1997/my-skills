"""体检会话里的闸：哪些命令算动手，他的哪些话算点名。跑法：python3 -B -m unittest discover -s tests"""
import contextlib
import io
import json
import os
import plistlib
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

GATE = Path(__file__).resolve().parent.parent / "scripts/confirm_gate.py"
sys.path.insert(0, str(GATE.parent))
import checkup  # noqa: E402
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
    "chmod 644 ~/Library/LaunchAgents/cn.x.plist", "touch ~/Library/LaunchAgents/cn.x.plist", "nice -n 10 node ~/shop/push.mjs", "cd ~/shop && node push.mjs", "node ~/shop/push.mjs", "cd ~/shop && npm install", "npm --prefix ~/shop install",
    "sed -i '' 's/a/b/' ~/shop/push.mjs", "plutil -convert xml1 -o ~/Library/LaunchAgents/cn.x.plist /tmp/x.plist", "plutil -convert xml1 ~/Library/LaunchAgents/cn.x.plist",
    # 平常会写的：管道喂给 xargs、带信号的进程组、大括号和函数里、变量和循环、heredoc 写文件
    "timeout 30 launchctl stop cn.x", "timeout -s KILL 1.5m launchctl stop cn.x", "sudo -u root launchctl stop cn.x", "env -u HTTP_PROXY launchctl stop cn.x", "nice -n 5 launchctl stop cn.x",
    "echo cn.x | xargs -I {} launchctl stop {}", "echo cn.x | xargs -I F launchctl stop F",
    "lsof -ti :8123 | xargs kill -9", "pgrep -f watch.mjs | xargs -r kill", "kill -TERM -4242", "kill -9 -- -4242", "kill -s TERM 5120", 'PID=5120; kill -9 "$PID"',
    "{ launchctl kickstart -k gui/501/cn.x; }", "again() { launchctl stop cn.x; }; again", "function again { launchctl stop cn.x; }; again",
    "cd ~/Library/LaunchAgents && cat > cn.bot.plist <<'EOF'\n<plist/>\nEOF", 'P=~/Library/LaunchAgents/cn.bot.plist; cat > "$P" <<\'EOF\'\n<plist/>\nEOF',
    "cat > ~/shop/push.mjs <<'EOF'\nconsole.log(1)\nEOF", "export P=~/Library/LaunchAgents/cn.bot.plist; sed -i '' 's/a/b/' \"$P\"",
    'for f in ~/Library/LaunchAgents/*.bak; do rm "$f"; done', "ln -sfn ~/shop/a.plist ~/Library/LaunchAgents/cn.bot.plist", "rsync -a /tmp/cn.bot.plist ~/Library/LaunchAgents/",
    "cp /tmp/push.mjs ~/shop/", "mv ~/Library/LaunchAgents/cn.x.plist{,.bak}", "sed -i '' 's/on/off/' ~/.hermes/cron/jobs.json", "python3 ~/.hermes/scripts/daily.py", "crontab -r", "crontab /tmp/x",
    'zsh -lc "launchctl stop cn.x"', "echo 1 && (launchctl stop cn.x)", 'P=(5120 5121); kill -TERM "${P[@]}"', 'launchctl kickstart -k "gui/$UID/cn.x" | tee /tmp/x.log', 'R=$(launchctl kickstart gui/501/cn.x 2>&1); echo "$R"',
    # 动的是现算出来的东西：$(ls …)、管道喂给 xargs 或 while read
    'rm "$(ls -t ~/Library/LaunchAgents/*.bak | tail -1)"', 'for f in $(ls ~/Library/LaunchAgents/*.bak); do mv "$f" ~/old/; done', "find ~/Library/LaunchAgents -name '*.bak' -print0 | xargs -0 rm -f",
    'find ~/Library/LaunchAgents -name "*.bak" | while IFS= read -r f; do mv "$f" ~/old/; done', 'P=$(grep -l push ~/Library/LaunchAgents/*.plist); plutil -replace A -string b "$P"',
    "launchctl list | grep card-bot | cut -f3 | xargs -n1 launchctl stop", "launchctl list | grep card-bot | cut -f3 | while read l; do launchctl stop $l; done", "xargs kill < /tmp/pids",
    'H="$(command -v hermes 2>/dev/null)"; "$H" cron run c02', "$(which node) ~/shop/push.mjs",
    "sudo -uroot launchctl stop cn.x", "timeout 5s launchctl stop cn.x", "cd; launchctl stop cn.x", "cd /tmp; cd; node shop/push.mjs", "cd -P ~/shop && node push.mjs", "node --inspect ~/shop/push.mjs", 'eval "launchctl stop cn.x"', "bash -x -c 'kill 5120'", "bash -euo pipefail -c 'launchctl stop cn.x'", "sh -ec 'kill 5120'", "zsh -lc 'launchctl stop cn.x'", "bash ~/shop/push.mjs", "launchctl stop $(> /tmp/x)",
    "launchctl bootout gui/501", "launchctl bootout gui/501/", "hermes cron run zzz", "hermes cron list", "hermes status", "hermes --version", "find ~/Library/LaunchAgents -name 'cn.*' -delete", "L=cn.x; launchctl stop ${L}", "launchctl stop `cat /tmp/x`",
]
READING = [
    'launchctl print gui/501/cn.x | grep -E "state|pid"', "launchctl list | grep cn", "launchctl print-disabled gui/501", "crontab -l", "kill -0 5120", "sleep 300 & kill $!",
    'ps aux | grep -E "kill|launchctl kickstart"', 'grep -rn "launchctl kickstart" docs/', "cat ~/Library/LaunchAgents/cn.x.plist", "plutil -lint ~/Library/LaunchAgents/cn.x.plist",
    "cp ~/Library/LaunchAgents/cn.x.plist /tmp/x", 'R=~/Library/LaunchAgents.retired/20261226 && mkdir -p "$R" && cp ~/Library/LaunchAgents/cn.x.plist "$R/cn.x.plist.1"',
    "node --check ~/shop/push.mjs", "cat ~/shop/push.mjs", "ls -la ~/Library/LaunchAgents", "python3 ~/.claude/skills/automation-checkup/scripts/checkup.py", "cd /tmp/x && npm install",
    "plutil -convert json -o - ~/Library/LaunchAgents/cn.x.plist | python3 -m json.tool", "plutil -convert xml1 -o /tmp/x.plist ~/Library/LaunchAgents/cn.x.plist",      # 写到别处的，是在看
    "rm /tmp/a.txt", 'echo "launchctl kill x"', 'git commit -m "fix: kill 5 mv ~/Library/LaunchAgents/x"', "cat <<'EOF' > /tmp/a.md\nlaunchctl kickstart gui/501/x\nkill 5\nEOF",
    "last reboot | head; pmset -g log | tail -50", 'find ~/Library/LaunchAgents -name "*.bak"',
    "kill $! 2>/dev/null", "node a.mjs & PID=$!; sleep 1; kill $PID", "launchctl print gui/501/cn.x >/dev/null 2>&1 || true", "launchctl list  # 等会儿要 launchctl kickstart gui/501/cn.x",
    "cat > /tmp/a.md <<'EOF'\necho x > ~/Library/LaunchAgents/cn.x.plist\nlaunchctl kickstart gui/501/x\nEOF", "echo x >> ~/Library/LaunchAgents.retired/20261226/说明.txt",
    "tail -50 ~/shop/push.log", "rm ~/shop/push.log", "touch ~/Library/Application", "mkdir -p ~/shop/sub && cd ~/shop/sub && npm install", "npm install -g x", "command -v hermes", 'head -1 "$(command -v hermes)"',
    "node a.mjs & p=$!; sleep 1; kill -INT -$p", "python3 - ~/shop/push.mjs <<'E'\nx\nE", "python3 -c 'print(\"Library/LaunchAgents\")'", "cmp <(git show HEAD:push.mjs) ~/shop/push.mjs",
    "find ~/Library/LaunchAgents -name '*.plist' -exec cp {} /tmp/x/ \\;", "ls ~/Library/LaunchAgents/*.plist | xargs -I{} cp {} /tmp/x/", "ls ~/Library/LaunchAgents/*.plist | xargs -I {} cp {} /tmp/x/", "timeout 5 launchctl list", "sudo -n launchctl list", "time -p tail -5 ~/shop/push.log", 'ls ~/Library/LaunchAgents | while read f; do echo "$f"; done',
    'T=$(mktemp -d); cp ~/Library/LaunchAgents/cn.x.plist "$T/"; rm -rf "$T"', "/usr/libexec/PlistBuddy -c 'Print :Program' ~/Library/LaunchAgents/cn.x.plist",
    'd=~/Library/LaunchAgents-备份-20261226; mkdir -p "$d" && cp ~/Library/LaunchAgents/cn.x.plist "$d"/', "rm ~/Library/LaunchAgents-old/a.plist.bak", 'rm "$(ls ~/Library/LaunchAgents.retired/*/a.bak)"',   # 名字像，不是正在用的那个文件夹
    "/bin/echo hi", "cd ~/shop && push.mjs", 'grep -c "launchctl kill x" a.log', "cp /tmp/readme.md ~/shop/", 'cd /tmp && cp a "b-$(basename ~/Library/LaunchAgents/cn.x.plist)"', "echo $()", "bash -n ~/shop/push.mjs", "bash -lc 'node --check ~/shop/push.mjs'", "bash", "eval", "sh -c", "cp --help", "grep -- -delete ~/Library/LaunchAgents/cn.x.plist", "mv", "launchctl", "sudo -u",
    "cat ~/.hermes/cron/jobs.json", "crontab -l 2>/dev/null | grep -c x", "diff <(launchctl list) /tmp/before.txt", "for i in 1 2 3; do launchctl print gui/501/cn.x; sleep 1; done",
]
ASKED = ("有 3 条要你定：\n1 词卡机器人（card-bot）卡住了，要重启。断几秒，不对外发消息。\n2 盯价（price-watch）昨晚没跑，要补跑一次。\n"
         "3 残留文件 cn.old.plist.bak 可以挪到备份文件夹。\n\n先定第一条：要重启 card-bot 吗？断几秒。")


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
        (self.home / "shop/push.mjs").write_text("")
        (self.home / "shop/push.log").write_text("")
        for folder in (".hermes/cron", ".hermes/scripts"):
            (self.home / folder).mkdir(parents=True)
        (self.home / ".hermes/scripts/daily.py").write_text("")
        (self.home / ".hermes/cron/jobs.json").write_text(json.dumps({"jobs": [
            {"id": "c02", "name": "示例日报·写稿（每天 10:00）", "script": "daily.py"}, {"id": "c03", "name": "没脚本的", "script": None}]}), encoding="utf-8")
        (agents / "cn.shop.push.plist").write_bytes(plistlib.dumps({"Label": "cn.shop.push", "ProgramArguments": ["/opt/homebrew/bin/node", str(self.home / "shop/push.mjs")]}))
        (agents / "cn.study.card-bot.plist").write_bytes(plistlib.dumps({"Label": "cn.study.card-bot", "ProgramArguments": ["/bin/echo"]}))
        (agents / "坏的.plist").write_text("不是 plist")
        (agents / "断了的.plist").symlink_to("/没有/这个")

    broken = False      # 闸自己出了错也会拦，看着跟拦对了一样；只有专门测出错的那几条准许

    def run_gate(self, tool_input, records=(), flags=None, log=None, **more):
        """flags 不给就在本进程里跑 main()，几十句话一起验也不慢；给了就照真的那样另起一个进程。more：改钩子收到的别的字段。"""
        if log is None:
            log = self.home / "log.jsonl"
            log.write_text("坏行\n" + "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
        given = json.dumps({"tool_input": tool_input, "cwd": str(self.home), "transcript_path": str(log), **more})
        if flags is None:
            with patch.dict(os.environ, {"HOME": str(self.home)}), patch("sys.stdin", io.StringIO(given)), contextlib.redirect_stdout(io.StringIO()) as out:
                gate.main()
            stdout = out.getvalue()
        else:
            got = subprocess.run([sys.executable, str(GATE), *flags], input=given, capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(self.home)})
            self.assertEqual((got.returncode, got.stderr), (0, ""))
            stdout = got.stdout
        if not stdout:
            return ""
        out = json.loads(stdout)["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        if not self.broken:
            self.assertNotIn("核对不了", out["permissionDecisionReason"])
        return out["permissionDecisionReason"]

    def test_residue_may_go_to_any_folder_he_did_not_name(self):
        """盲测里真出过：备份文件夹叫 LaunchAgents-备份-…，被当成要点名才能动的东西，他点过头也拦。"""
        command = 'd=~/Library/LaunchAgents-备份-20261226; mkdir -p "$d" && mv -n ~/Library/LaunchAgents/cn.old.plist.bak "$d"/; ls "$d"'
        self.assertEqual(self.ask(command, "3 那个残留文件挪走吧，card-bot 也帮我重启一下。别的先别动，我再想想。", nick="3"), "")
        self.assertIn("没点名", self.ask(command.replace("cn.old.plist.bak", "cn.shop.push.plist"), "都处理吧", nick="都处理吧"))

    def test_a_number_from_the_reply_draft_is_enough(self):
        """checkup.py 拼的草稿写着任务名：他只回「处理 1」就对得上，不用再问一遍。"""
        it = checkup.Item(key="job:x", name="词卡机器人", kind="job", label="cn.study.card-bot")
        it.add(checkup.ACT, "not_loaded", "停了", "没加载。", "重新加载。", 10)
        draft = checkup.render_reply(checkup.Report(now="2026-11-05T10:30", home="/home/x", agents_dir="/none", items=[it], excluded=[], notes=[],
                                                    hermes_status="", crontab_status="", commands_run=[]), Path("/none/r.md"))
        self.assertEqual(self.ask(RESTART, "处理 1", before=draft, nick="1"), "")
        self.assertIn("没点名是 cn.other", self.ask("launchctl stop cn.other", "处理 1", before=draft, nick="1"))
        blind = checkup.Item(key="job:y", name="card-bot", kind="job", label="cn.study.card-bot", blind=True)
        idle = checkup.Item(key="job:z", name="旧的", kind="job", label="cn.idle")
        idle.add(checkup.WARN, "disabled", "停用着", "配置还留着。", "不用的话挪走。", 60)
        draft = checkup.render_reply(checkup.Report(now="2026-11-05T10:30", home="/home/x", agents_dir="/none", items=[idle, blind], excluded=[], notes=[],
                                                    hermes_status="", crontab_status="", commands_run=[]), Path("/none/r.md"))
        self.assertIn("顺手整理：1", draft)
        self.assertIn("没点名", self.ask(RESTART, "处理 1", before=draft, nick="1"))      # 下一行「看不出有没有按时跑：card-bot」不是第 1 条的
        self.assertEqual(self.ask(RESTART, "处理 1", before="注意：1 词卡机器人（card-bot）：重启过 5 次；3 日报（daily）：晚了 10 分钟", nick="1"), "")
        draft = "注意：3 日报（daily）：晚了 10 分钟；12 词卡机器人（card-bot）：重启过 5 次；另有 2 项见报告"      # 「注意」一行写好几条
        self.assertEqual(self.ask(RESTART, "处理 12", before=draft, nick="12"), "")
        self.assertIn("没点名", self.ask(RESTART, "处理 3", before=draft, nick="3"))

    def ask(self, command, said, quote=None, asked=None, before=ASKED, nick="", **extra):
        """nick：会话用「叫它：「…」」指出来的编号或叫法，几个用 | 隔开。"""
        note = f"  # 他说：「{quote or said}」" + (f" 问过：「{asked}」" if asked else "") + "".join(f" 叫它：「{one}」" for one in nick.split("|") if one)
        return self.run_gate({"command": command + note}, [agent(before), human(said, **extra)])

    def test_every_tool_that_runs_commands_goes_through_it(self):
        head = (GATE.parent.parent / "SKILL.md").read_text(encoding="utf-8").split("\n---\n")[0]
        self.assertIn('matcher: "Bash|Monitor|Edit|Write|mcp__terminal__run_in_terminal|mcp__plugin_desktop-commander_desktop-commander__start_process"', head)
        self.assertIn("/automation-checkup/scripts/confirm_gate.py", head)

    def test_changing_commands_are_stopped_without_his_words(self):
        for command in CHANGING:
            with self.subTest(command):
                self.assertTrue(gate.actions(command, str(self.home), self.home))
        told = self.run_gate({"command": RESTART})
        self.assertIn("启停任务 cn.study.card-bot", told)
        for word in ("每一条", "对外发东西", "怎么回退", "他自己来"):   # 被拦下来的时候，正好该把这几样说给他听
            self.assertIn(word, told)

    def test_reading_commands_pass(self):
        for command in READING:
            with self.subTest(command):
                self.assertEqual(gate.actions(command, str(self.home), self.home), [])
        self.assertEqual(self.run_gate({"command": "crontab -l"}), "")

    def test_comments_and_redirects_do_not_change_the_verdict(self):
        for command in CHANGING:
            first, end, rest = command.partition("\n")   # heredoc 的，加在第一行末尾
            for tail in ("  # 换成新配置", " 2>&1"):
                with self.subTest(command + tail):
                    self.assertEqual(gate.actions(first + tail + end + rest, str(self.home), self.home), gate.actions(command, str(self.home), self.home))
        both = "launchctl bootout gui/501/cn.shop.push 2>/dev/null; launchctl bootstrap gui/501 ~/Library/LaunchAgents/cn.shop.push.plist 2>&1  # 重新加载"
        self.assertEqual({thing for _, thing, _ in gate.actions(both, str(self.home), self.home)}, {"cn.shop.push"})
        for quoted in ("sed -i '' 's/#a/b/' ~/Library/LaunchAgents/cn.x.plist", 'echo "<a> # b" > ~/Library/LaunchAgents/cn.x.plist'):   # 引号里的 # 和 > 不算
            self.assertEqual([thing for _, thing, _ in gate.actions(quoted, str(self.home), self.home)], ["cn.x.plist"])

    def test_how_a_command_is_taken_apart(self):
        for command, want in (("cat < in.txt", [(["cat"], [], False)]), ("a 2>&1 b", [(["a", "b"], [], False)]), ("> a.txt; ls", [([], ["a.txt"], False), (["ls"], [], False)]), (r"a\ b 'c d'", [(["a b", "c d"], [], False)]),
                              ("a | \n b", [(["a"], [], False), (["b"], [], True)]), ("{ a; } | b", [(["a"], [], False), (["b"], [], True)]), ("a &> x; b", [(["a"], ["x"], False), (["b"], [], False)]), ("  # 只有注释", [])):
            with self.subTest(command):
                self.assertEqual(gate.pieces(command), want)

    def test_what_a_command_touches(self):
        (self.home / "Library/LaunchAgents/cn.shop.push.plist.bak").write_text("")
        for command, want in (("kill -- -4242", ["4242"]), ("kill 5120 $(pgrep -f watch.mjs)", ["5120", "$(pgrep -f watch.mjs)"]), ("L=cn.x; launchctl stop ${L}", ["cn.x"]), ("launchctl stop `cat /tmp/x`", ["$(cat /tmp/x)"]),
                              ("echo cn.x | xargs -d , -I F launchctl stop F", ["$(echo cn.x)"]), ("echo cn.x | xargs -I F -d , launchctl stop F", ["$(echo cn.x)"]), ("cp /tmp/push.mjs ~/shop/", ["push.mjs"]), ("for x in cn.a cn.b; do launchctl stop $x; done", ["cn.a", "cn.b"]),
                              ("mv ~/Library/LaunchAgents/*.bak ~/old/", ["cn.shop.push.plist.bak"])):
            with self.subTest(command):
                self.assertEqual([thing for _, thing, _ in gate.actions(command, str(self.home), self.home)], want)

    def test_which_files_belong_to_a_task(self):
        """漏认一个脚本，手动跑它就没人拦；多认一个，平常命令就老被拦。"""
        agents, shop = self.home / "Library/LaunchAgents", self.home / "shop"
        for name in ("tool.sh", "list.txt", "店里.mjs", "job"):
            (shop / name).write_text("")
        for label, keys in {"cn.hollow": {}, "cn.only.program": {"Program": f"{shop}/tool.sh"}, "cn.in.folder": {"ProgramArguments": ["/bin/zsh", "-c", "node push.mjs"], "WorkingDirectory": str(shop)},
                            "cn.with.list": {"ProgramArguments": ["/opt/homebrew/bin/node", f"{shop}/push.mjs", f"{shop}/list.txt"]}, "cn.no.suffix": {"ProgramArguments": ["/usr/bin/python3", "-W", "ignore", f"{shop}/job"]}}.items():
            (agents / f"{label}.plist").write_bytes(plistlib.dumps({"Label": label, **keys}))
        (agents / "cn.binary.plist").write_bytes(plistlib.dumps({"Label": "cn.binary", "ProgramArguments": ["/opt/homebrew/bin/node", f"{shop}/店里.mjs"]}, fmt=plistlib.FMT_BINARY))
        got = {max(names, key=len): sorted({os.path.basename(f) for f in files} - {"node", "python3"}) for names, files in gate.tasks(self.home)}
        self.assertEqual(got, {"cn.shop.push": ["cn.shop.push.plist", "push.mjs"], "cn.study.card-bot": ["cn.study.card-bot.plist"], "cn.hollow": ["cn.hollow.plist"], "cn.only.program": ["cn.only.program.plist", "tool.sh"],
                               "cn.in.folder": ["cn.in.folder.plist", "push.mjs"], "cn.with.list": ["cn.with.list.plist", "push.mjs"], "cn.no.suffix": ["cn.no.suffix.plist", "job"], "cn.binary": ["cn.binary.plist", "店里.mjs"],
                               "示例日报·写稿（每天 10:00）": ["daily.py"], "没脚本的": []})
        self.assertIn("cn.binary", set().union(*(names for _, _, names in gate.actions("node ~/shop/店里.mjs", str(self.home), self.home))))      # 二进制的 plist 里中文是另一种编码，照字面找不到

    def test_registered_scripts_are_recognised(self):
        agents = self.home / "Library/LaunchAgents"
        for label, script, args in (
                ("cn.space.job", "My Tools/run job.sh", ["/bin/bash", "{}"]), ("cn.local.tool", ".local/bin/tool", ["{}", "--serve"]),
                ("cn.rel.job", "rel/jobs/main.py", ["/usr/bin/python3", "-u", "jobs/main.py"]), ("cn.awake.job", "awake/run.mjs", ["/usr/bin/caffeinate", "-i", "/opt/homebrew/bin/node", "{}"]),
                ("cn.inline.job", "inline/sync.mjs", ["/bin/zsh", "-lc", f"cd {self.home}/inline && node sync.mjs >> {self.home}/inline/sync.log 2>&1"]),
                ("cn.eval.job", "eval/check.sh", ["/opt/homebrew/bin/node", "-e", "spawnSync('/bin/bash', [process.argv[1]])", "{}"]), ("cn.gone.job", None, ["/bin/bash", str(self.home / "gone.sh")])):
            if script:
                (self.home / script).parent.mkdir(parents=True, exist_ok=True)
                (self.home / script).write_text("")
            (agents / f"{label}.plist").write_bytes(plistlib.dumps({"Label": label, "WorkingDirectory": str(self.home / "rel"), "ProgramArguments": [a.format(self.home / (script or "")) for a in args]}))
        (self.home / "inline/sync.log").write_text("")
        for command, label in (
                ('bash ~/"My Tools/run job.sh"', "cn.space.job"), ("~/.local/bin/tool --serve", "cn.local.tool"), ("chmod +x ~/.local/bin/tool", "cn.local.tool"),
                ("cd ~/rel && python3 jobs/main.py", "cn.rel.job"), ("node ~/awake/run.mjs", "cn.awake.job"), ("cd ~/inline; node ./sync.mjs", "cn.inline.job"), ("bash ~/eval/check.sh", "cn.eval.job"),
                ("cat > ~/inline/sync.mjs <<'EOF'\nx\nEOF", "cn.inline.job"), ("cd ~/rel && pip install -r requirements.txt", "cn.rel.job"), ("python3 ~/.hermes/scripts/daily.py", "示例日报·写稿")):
            with self.subTest(command):
                self.assertIn(label, set().union(*(names for _, _, names in gate.actions(command, str(self.home), self.home))))
        (self.home / ".hermes/cron/jobs.json").write_text("{坏的")
        self.assertEqual({thing for _, thing, _ in gate.actions("sed -i '' 's/a/b/' ~/.hermes/cron/jobs.json", str(self.home), self.home)}, {"jobs.json"})
        for command in ("rm ~/inline/sync.log", "cp /tmp/a ~/inline/sync.log", "bash ~/gone.sh", "sed -i '' s/a/b/ ~/Library/Application", "/usr/bin/caffeinate -i sleep 5", "cd ~/shop/x && npm install"):
            with self.subTest(command):
                self.assertEqual(gate.actions(command, str(self.home), self.home), [])

    def test_what_each_object_can_be_called(self):
        (self.home / "Library/LaunchAgents/cn.old-job.plist.bak").write_text("")
        for command, names in (
                (RESTART, {"cn.study.card-bot", "card-bot"}), ("kill -9 5120", {"5120"}), ("lsof -ti tcp:8123 | xargs kill -9", {"8123"}), ("kill $(lsof -t -i:8123)", {"8123"}),
                ("ps aux | grep '[w]atch.mjs' | awk '{print $2}' | xargs kill", {"watch.mjs"}), ('pkill -f "node watch.mjs"', {"node watch.mjs"}),
                ("node ~/shop/push.mjs", {"push.mjs", "cn.shop.push", "push"}), ("cd ~/shop && npm install", {"shop", "cn.shop.push", "push"}),
                ("crontab -r", {"crontab"}), ("hermes cron pause c02", {"c02", "示例日报·写稿", "示例日报·写稿(每天 10:00)"}), ("hermes gateway restart", {"hermes gateway"}),
                ("launchctl load ~/Library/LaunchAgents/cn.shop.push.plist", {"cn.shop.push", "push", "cn.shop.push.plist"}),
                ("rm ~/Library/LaunchAgents/cn.old-job.plist.bak", {"cn.old-job.plist.bak", "cn.old-job", "old-job"}),
                ("cd ~/Library/LaunchAgents && sed -i '' 's/a/b/' cn.old-job.plist", {"cn.old-job.plist", "cn.old-job", "old-job"}), ("mv ~/Library/LaunchAgents/坏的.plist /tmp/old/", {"坏的.plist", "坏的"}),
                ("cp ~/Library/LaunchAgents/cn.shop.push.plist ~/Library/LaunchAgents/cn.shop.push.plist.bak", {"cn.shop.push.plist.bak", "cn.shop.push", "push"})):
            with self.subTest(command):
                got = gate.actions(command, str(self.home), self.home)
                self.assertEqual([names], [n for _, _, n in got])
        for command, thing in (('kill "$(cat "$S/srv.pid")"', '$(cat "$S/srv.pid")'), ("lsof -ti :8123 | xargs kill -9", "$(lsof -ti :8123)"), ("echo cn.x | xargs -I F launchctl stop F", "$(echo cn.x)")):      # 给他看的对象要写全
            self.assertEqual(gate.actions(command, str(self.home), self.home)[0][1], thing)

    def test_one_name_does_not_cover_a_whole_folder(self):
        """点了一个任务，不能连着整个文件夹、同名的别的东西一起动。"""
        (self.home / "Library/LaunchAgents/ai.hermes.gateway.plist").write_bytes(plistlib.dumps({"Label": "ai.hermes.gateway", "ProgramArguments": ["/bin/echo"]}))
        (self.home / "Library/LaunchAgents/run.sh").write_text("")
        (self.home / "Library/LaunchAgents/cn.in.agents.plist").write_bytes(plistlib.dumps({"Label": "cn.in.agents", "ProgramArguments": ["/bin/bash", str(self.home / "Library/LaunchAgents/run.sh")]}))
        for nick, command in (("json", "sed -i '' 's/a/b/' ~/.hermes/cron/jobs.json"), ("txt", "mv ~/Library/LaunchAgents/notes.txt /tmp/")):      # 后缀不是名字
            self.assertIn("没点名是", self.ask(command, f"{nick} 那个弄一下", nick=nick))
        for command, said in (("mv ~/Library/LaunchAgents ~/Library/LaunchAgents.retired/", "重启 cn.in.agents"), ("launchctl stop shop", "重启 cn.shop.push"),
                              ("kill 5120 $(pgrep -f watch.mjs)", "把 watch.mjs 停掉"), ("hermes send x", "重启 ai.hermes.gateway")):
            with self.subTest(command):
                self.assertIn("没点名是", self.ask(command, said))
        self.assertIn("看不出动的是哪一个", self.ask("launchctl stop x", "停 x"))
        self.assertEqual(self.ask("hermes gateway restart", "重启 ai.hermes.gateway"), "")
        self.assertIn("没点名是", self.ask("mv ~/shop/push.mjs ~/old/", "都处理吧", before="1 门店推送的脚本 push.mjs 可以挪走"))      # 不是残留文件，「都处理」不够

    def test_his_words_have_to_name_it(self):
        for said in ("重启 card-bot", "重启card-bot", "card bot 重启一下", "CARD-BOT 重启", "重启 cn.study.card-bot", "重启 cn.study.card-bot.plist", "那两个残留文件挪走吧，card-bot 也帮我重启一下。别的先别动，我再想想。"):
            with self.subTest(said):
                self.assertEqual(self.ask(RESTART, said), "")
        for said in ("都处理吧，你看着办。", "全部重启", "处理一下", "机器人都重启", "谢谢", "盯价重启吧", "重启 card-bot-2", "重启 my-card-bot", "合并 PR#1", "这一条可以"):
            with self.subTest(said):
                self.assertIn("没点名是 cn.study.card-bot", self.ask(RESTART, said))
        for said in ("重启 card bot", "重启 cn.study.card-bot.plist"):      # 没列过清单，光凭名字也认
            self.assertEqual(self.ask(RESTART, said, before="看过了，一切正常。"), "")

    def test_a_number_counts_only_when_the_session_points_at_it(self):
        """数字是编号、日期还是份数，加多少量词、动作词都猜不全：「开始批 1」「最晚周一」「3 号之前弄完」「第一，都处理吧」都放行过。所以程序一个都不猜，由会话写「叫它：「1」」指出来，这里只对清单。"""
        for said in ("处理 1", "重启 1", "1、2", "第 1 条处理", "第一个", "①", "开始批 1", "都处理吧，最晚周一", "都按方案 1 来", "都处理，弄完给我 1 张截图", "第一，都处理吧；第二，弄完告诉我", "1、都处理吧\n2、弄完告诉我", "都处理吧，顺序：1. 停掉；2. 改好；3. 重启", "都处理吧，按你第一条建议来"):
            with self.subTest(said):
                self.assertIn("再加 `叫它：「3」`", self.ask(RESTART, said))
        three = "1 词卡机器人（card-bot）\n2 盯价（price-watch）\n3 门店推送（cn.shop.push）没加载"
        for said, nick in (("处理 1", "1"), ("重启1", "1"), ("修 2 和 1", "2 和 1"), ("处理第 1 条", "第 1 条"), ("处理第 1 条", "1"), ("第一个", "1"), ("第一条可以", "第一条"), ("处理一、二", "一"), ("①", "1"), ("2、1 条都处理", "1"), ("一号重启", "一号"), ("#1 重启", "1"), ("#1 重启", "#1"),
                           ("1 能重启吗？", "1"), ("除了 1 都处理", "1"), ("1 台账重启一下", "1"), ("1 批准", "1"), ("第 1 到第 3 条都处理", "1 到 3"), ("0–2 都处理", "0–2"), ("1-3 处理", "1-3"), ("123都弄", "123"), ("1234 都弄", "1234"), ("修123", "123"), ("1/2/3 都处理", "1/2/3"), ("1、3 处理", "1、3"), ("1 2 3 都处理", "1 2 3"), ("1，3 都重启", "1")):
            with self.subTest((said, nick)):
                self.assertEqual(self.ask(RESTART, said, before=three, nick=nick), "")
        self.assertEqual(self.ask("launchctl stop cn.shop.push", "1-3 停掉", before=three, nick="1-3"), "")      # 从几到几，两头都算
        for said, nick in (("处理 2", "1"), ("修 2", "2"), ("处理第 3 条", "第 3 条"), ("12 重启", "12"), ("第十一条", "1"), ("第十一条", "一"), ("1.5 小时后重启", "1"), ("合并 PR#1", "1"), ("合并 PR #1", "1"), ("十一号重启", "1"), ("1-31 都处理", "1-3"), ("端口 512 也看看", "512"), ("2-3 都处理", "2-3"), ("11-31 都处理", "1-3"), ("端口 51234", "1234"), ("234 都弄", "234"), ("版本 v123", "123"),
                           ("1 个都别漏", "1"), ("1 条都别漏", "1"), ("1 件都别动", "1"), ("改 1 处就行", "1"), ("给我 1 张截图", "1"), ("1 日之前弄完", "1")):      # 指错了；他话里没有；后面跟着量词的不是编号
            with self.subTest((said, nick)):
                self.assertIn("没点名是", self.ask(RESTART, said, before=three, nick=nick))
        for nick in ("3", "3 个"):      # 说的是一共 3 个，不是第 3 条
            self.assertIn("没点名是", self.ask("launchctl stop cn.shop.push", "3 个都弄", before=three, nick=nick))
        twelve = three + "\n12 日报（cn.study.card-bot）没跑\n21 周报（cn.shop.push）没跑"
        inside = "1 备份 2 号盘（cn.shop.push）没加载\n2 词卡机器人（card-bot）卡住了"      # 名字里自带的数字，不是清单第几条
        self.assertIn("没点名是", self.ask(RESTART, "备份 2 号盘重新加载", before=inside, nick="2"))
        self.assertEqual(self.ask("launchctl kickstart gui/501/cn.shop.push", "备份 2 号盘重新加载", before=inside, nick="备份 2 号盘"), "")
        for said, nick in (("第十二条重启", "第十二条"), ("第十二条重启", "12"), ("第 12 条重启", "12")):
            with self.subTest((said, nick)):
                self.assertEqual(self.ask(RESTART, said, before=twelve.replace("1 词卡机器人（card-bot）\n", ""), nick=nick), "")
        self.assertEqual(self.ask("launchctl stop cn.shop.push", "第二十一条停掉", before=twelve.replace("3 门店推送（cn.shop.push）没加载\n", ""), nick="21"), "")

    def test_numbers_in_a_message_that_name_an_item(self):
        """像编号的都算提到了那一条；退出码、日期、第几行、几天几次、名字里自带的数字不算。"""
        for text, numbers in (("第 2 条", {2}), ("1、补跑", {1}), ("3、补跑；2、加载", {2, 3}), ("1、2、3 都重启", {1, 2, 3}), ("第 1 条重启，13 补跑", {1, 13}), ("备份 2 号盘", set()), ("2 日程提醒", {2}), ("3 周报没发", {3}), ("2 天没跑", set()), ("3 周没跑", set()),
                              ("退出码 2", set()), ("exit 2", set()), ("exit code 2", set()), ("status 2", set()), ("版本 2", set()), ("脚本第 2 行", set()), ("12 月 2 日", set()), ("1 月 5 号起", set()), ("每天 9:30，断 5 秒，发 1 条消息", set())):
            with self.subTest(text):
                self.assertEqual(gate.mentioned(text), numbers)

    def test_quotes_are_whole_clauses(self):
        """掐头去尾能把意思抄反，所以逗号、句号隔开的一小句要抄全；拦下来时把原文给出来。"""
        for quote in ("重启 1", "1", "先别重启"):
            with self.subTest(quote):
                self.assertIn("原文：「先别重启 1，别的随便」", self.ask(RESTART, "先别重启 1，别的随便", quote=quote, nick="1"))
        for said, quote in (("好的。重启 1，弄完告诉我", "重启 1"), ("好的。重启 1，弄完告诉我", "重启1 弄完告诉我"), ("重启 **1**\n别的先放着", "重启 1"), ("重启 1\n别的先放着", "重启 1 别的先放着"), ("重启 1， \n别的先放着", "重启 1，别的先放着"), ("重启 Card-Bot，谢谢", "重启 card-bot")):
            with self.subTest((said, quote)):
                self.assertEqual(self.ask(RESTART, said, quote=quote, nick="1"), "")
        self.assertIn("一字不差", self.ask(RESTART, "重启 1", quote="把 1 重启", nick="1"))
        self.assertTrue(self.ask(RESTART, "重启 1，别的先放着", quote="重启 1，别的都停", nick="1"))      # 头一句是真的，后一句是编的
        self.assertIn("找不到「👍」", self.ask(RESTART, "🙏", quote="👍", asked="要重启 card-bot 吗？", before="要重启 card-bot 吗？"))
        self.assertEqual([gate.shown("字" * n, 4) for n in (4, 5)], ["「字字字字」", "「字字字字」（后面还有 1 字，回去看原话）"])
        for quote in ("。", " ", "，，"):
            self.assertTrue(self.ask(RESTART, "重启 1", quote=quote, nick="1"))

    def test_a_name_two_tasks_share_points_at_neither(self):
        for label in ("cn.a.server", "cn.b.server"):
            (self.home / f"Library/LaunchAgents/{label}.plist").write_bytes(plistlib.dumps({"Label": label, "ProgramArguments": ["/bin/echo"]}))
        for said, nick, fine in (("重启 server", "server", False), ("重启 cn.a.server", "", True), ("重启 cn.b.server", "", False), ("重启 1", "1", True), ("重启 2", "2", False)):
            with self.subTest(said):
                self.assertEqual(self.ask("launchctl kickstart -k gui/501/cn.a.server", said, before="1 下单服务（cn.a.server）卡住了\n2 推送服务（cn.b.server）卡住了", nick=nick) == "", fine)

        self.assertIn("看不出动的是哪一个", self.ask("launchctl stop server", "重启 server", nick="server"))

    def test_what_he_means_is_left_to_the_session(self):
        """同意、叫停、带条件，这里一概不猜：2026-12-26 拿 1,200 句没见过的说法比过，会话自己读比词表准得多。拦下来的时候要把这一点说清楚。"""
        for said in ("card-bot 先别重启", "第 1 条能重启吗？", "除了第 1 条都处理"):
            with self.subTest(said):
                self.assertEqual(self.ask(RESTART, said, nick="1"), "")
        self.assertIn("由你读，拿不准就问", self.run_gate({"command": RESTART}))

    def test_which_task_a_display_name_belongs_to(self):
        """他用显示名叫的，得在看过的清单里跟任务名写在一起。说情况的词、顺带提到的，不是谁的名字；没登记过的任务也认得出是别的。"""
        def passes(answers, nick, said="{}处理一下"):
            said = said.format(nick)
            return self.run_gate({"command": RESTART + f"  # 他说：「{said}」 叫它：「{nick}」"}, [*map(agent, answers), human(said)]) == ""
        for listing in ("1 词卡机器人（card-bot）卡住了", "1 词卡机器人（card-bot，每天 9 点）没跑", "1 `card-bot`（词卡机器人）没跑", "1. `card-bot` 词卡机器人，卡住了", "1 词卡机器人（cn.study.card-bot.plist）没跑", "### 1. 词卡机器人\n\n任务：`card-bot`", "### 1. 词卡机器人\n任务：card-bot",
                        "| 1 | 词卡机器人 | `card-bot` | 没跑 |", "| 1 | 词卡机器人 | card-bot | 没跑 |", "1. **词卡机器人 `card-bot`：卡住了**", "- 词卡机器人 `card-bot` 三天没动静了", "| 1 | 词卡机器人 `card-bot` | 没跑 |", "- **1｜词卡机器人（`cn.study.card-bot`）**：卡住了", "词卡机器人（card-bot）卡住了。",
                        "1 盯价（price-watch）没跑\n2 盯价没跑连累词卡机器人（card-bot）", "**1. 停掉词卡机器人**\n- 做什么：停掉 `card-bot`"):
            with self.subTest(listing):
                self.assertTrue(passes([listing], "词卡机器人"))
                self.assertTrue(passes([listing], "词卡"))
                self.assertFalse(passes([listing], "盯价"))
        for name in ("下单", "开票提醒", "清单同步", "NiumaHome 牛马之家", "Q3 周报", "词卡 2 号机"):      # 动作字开头的、带数字英文的，也是名字
            with self.subTest(name):
                self.assertTrue(passes([f"1 {name}（card-bot）没跑\n2 盯价（price-watch）没跑"], name))
                self.assertTrue(passes([f"### 1. {name}\n\n任务：`card-bot`\n\n### 2. 盯价\n\n任务：`price-watch`"], name))
        self.assertTrue(passes(["1 NiumaHome 牛马之家（card-bot）没跑"], "牛马之家"))
        self.assertTrue(passes(["2 `card-bot` 没跑\n3 `price-watch` 没跑", "1. 处理 2，词卡机器人：重启一次\n2. 处理 3，盯价：补跑一次"], "词卡机器人"))      # 标题是「词卡机器人」，不是「处理 2」
        for listing, nick in (("1 盯价没跑（card-bot 占了端口）", "盯价"), ("1 盯价跟 `card-bot` 抢端口\n2 盯价（price-watch）没跑", "盯价"), ("1 盯价跟词卡机器人（card-bot）抢端口\n2 盯价（price-watch）没跑", "盯价"), ("1 盯价连累词卡机器人（card-bot）停了\n2 盯价（price-watch）没跑", "盯价"),
                              ("1 盯价（price-watch）连累了 card-bot", "盯价"), ("1 盯价（price-watch）连累了 card-bot", "连累了"), ("- 要等 `card-bot` 跑完", "要等"), ("- 先看 `card-bot` 的日志", "先看"), ("盯价的日志里有 card-bot 三个字", "盯价"),
                              ("1 推送（card-bot）没跑\n2 推送（price-watch）没跑", "推送"), ("1 周报（wechat-sync）没跑\n2 词卡（card-bot）没跑", "周报"), ("### 1. 盯价\n\n`card-bot` 占了端口", "盯价"), ("### 1. 盯价\n\n要等 `card-bot` 跑完，任务 `price-watch`", "盯价"),
                              ("1 词卡（card-bot）\n2 词卡同步（price-watch）", "词卡同步"), ("1 `card-bot`、`price-watch` 都没跑", "都没跑")):
            with self.subTest((listing, nick)):
                self.assertFalse(passes([listing], nick))
        self.assertTrue(passes(["1 词卡（card-bot）\n2 词卡同步（price-watch）"], "词卡"))
        self.assertTrue(passes(["1 推送（card-bot）没跑\n2 推送（price-watch）没跑"], "card-bot"))

    def test_where_a_word_stands_decides_what_it_points_at(self):
        """改坏一处就该有一条变红，才留在这里。"""
        one, two = "1 词卡机器人（card-bot）没跑", "1 盯价（price-watch）没跑\n1 词卡机器人（card-bot）没跑\n   回「重启 1」就行"
        for listing, said, nick, fine in (
                (one, "1.词卡机器人重启", "词卡机器人", True), (one, "词卡机器人OK", "词卡机器人", True), ("1 词卡机器人 2 号机（card-bot）没跑", "词卡机器人 2 号机重启", "词卡机器人", True),
                (two, "重启 1", "重启 1", True), (two, "重启 1", "1", False),      # 两条都是 1，看他照抄的是哪一条写的回法
                ("- 盯价（price-watch）先停着\n  别的同意就回「处理 2」\n2 词卡机器人（card-bot）没跑", "处理 2", "处理 2", True), ("- 盯价（price-watch）先停着，别的同意就回「处理 2」\n2 词卡机器人（card-bot）没跑", "处理 2", "处理 2", True),
                ("1 盯价没跑（`card-bot` 还好好的）", "盯价重启", "盯价", False), ("1 盯价没跑 `card-bot` 抢了端口", "盯价重启", "盯价", False),
                ("1 盯价（price-watch）没跑\n先等 `card-bot` 日报同步完再说", "日报同步重启", "日报同步", False), ("1 盯价（price-watch）没跑，等 `card-bot` 日报同步完再说", "日报同步重启", "日报同步", False),
                ("1. `card-bot` 词卡\n2. `cn.shop.push` 词卡同步", "词卡同步重启", "词卡", False),
                ("1. 词卡机器人：没加载，`card-bot`\n2. 盯价：没跑，`price-watch`\n3. 词卡机器人：日志太大，`card-bot`", "词卡机器人重启", "词卡机器人", True),      # 一个任务占了两条，开头还是它的名字
                ("| 1 | 词卡机器人 | 登录过期 | `card-bot` |", "登录过期的重启", "登录过期", False), ("| 1 | 词卡机器人 | 登录过期 | `card-bot` |", "词卡机器人重启", "词卡机器人", True),
                ("词卡机器人：另外查过日志。\n\n1. 词卡机器人：没加载，`card-bot`\n2. 盯价：没跑，`price-watch`", "词卡机器人重启", "词卡机器人", True),
                ("1 盯价（price-watch）没跑\n`card-bot` 日报同步完再说", "日报同步重启", "日报同步", False), ("盯价跑完了，`card-bot` 退出码 1。", "盯价重启", "盯价", False), ("- 盯价没事，要重启的是 `card-bot`", "盯价重启", "盯价", False), ("盯价没跑，这个任务要等 `card-bot`", "盯价重启", "盯价", False),      # 行文里提到，不是在说它叫什么
                ("词卡机器人没跑，任务是 `card-bot`", "词卡机器人重启", "词卡机器人", True), ("- 词卡机器人\n  任务：`card-bot`", "词卡机器人重启", "词卡机器人", True), ("### 词卡机器人\n任务：`card-bot`\n日志里提到过 `cn.shop.push`", "词卡机器人重启", "词卡机器人", True), ("### 盯价\n`card-bot` 退出码 1", "盯价重启", "盯价", False),      # 写明「任务：」的才是
                ("### 本周情况\n- 词卡机器人 `card-bot` 没跑\n- 盯价 `price-watch` 没跑", "词卡机器人重启", "词卡机器人", True), ("### 1. 词卡机器人\n任务：词卡机器人\n要重启 `card-bot`", "词卡机器人重启", "词卡机器人", True), ("### 1. 词卡机器人\n任务：card-bot没跑", "词卡机器人重启", "词卡机器人", True),
                ("- **词卡机器人** `card-bot` 跟提醒抢端口", "词卡机器人重启", "词卡机器人", True), ("1 盯价没跑 `card-bot` 跟它抢端口", "盯价重启", "盯价", False)):
            with self.subTest((listing, said, nick)):
                self.assertEqual(self.ask(RESTART, said, before=listing, nick=nick) == "", fine)
        self.assertIn("没点名", self.ask("launchctl stop cn.shop.push", "先 push 一下代码", before=one))      # 平常词要会话指出来才算
        self.assertIn("没点名是 结束进程", self.ask("killall -9", "都处理吧"))
        self.assertTrue(self.run_gate({"command": RESTART + "  # 他说：「处理 1」 叫它：「1」"}, [agent("没有要处理的。"), human("1 词卡机器人（card-bot）是干嘛的"), agent("推送用的。"), human("处理 1")]))      # 他自己写的 1 不是清单
        listed, ask = agent("1 词卡机器人（card-bot）没跑\n2 盯价（price-watch）没跑"), agent("盯价（price-watch）：要结束手动开的进程 5120，断几秒。可以吗？")      # 照提示回的「处理 2」，点到的是盯价占着的那个进程
        self.assertIn("没点名是 5120", self.ask("kill 5120", "处理 1", before="1 盯价（price-watch）没跑\n\n盯价没跑，跟手动开的进程 5120 没关系。", nick="1"))
        for said, fine in (("处理 2", True), ("处理 1", False)):
            self.assertEqual(self.run_gate({"command": f"kill 5120  # 他说：「{said}」 叫它：「{said[3:]}」"}, [listed, human("处理 2"), ask, human(said)]) == "", fine)

    def test_numbers_and_nicknames_point_into_the_latest_list(self):
        old = "1 词卡机器人（card-bot）卡住了，要重启。"
        moved = [old + "\n2 门店推送（cn.shop.push）没加载", "1. **2 号 `cn.shop.push`：装依赖**\n2. **1 号 `card-bot`：重启**"]      # 重新排过先后，带着原来的编号：按原编号算
        for answers, said, fine in (
                (moved, "处理 1", True), (moved, "处理 2", False),
                ([old, "1 盯价（price-watch）没跑。"], "处理 1", False),                       # 编号以最近一次为准
                (["1 周报（report）跟 `card-bot` 抢端口"], "处理 1", False), (["1. [失败] 周报（report）跟 `card-bot` 抢端口"], "处理 1", False),
                (["5 盯价（price-watch）没跑", "5、6、8 词卡机器人（card-bot）报同一个错"], "处理 5", True), ([old, "1 失败：要重启一次"], "处理 1", True), ([old + "\n2 盯价（price-watch）没跑", "1 盯价没跑，先看 `card-bot` 的日志"], "处理 1", False),
                ([old, "收到，先看日志。"], "处理 1", True),                                   # 后来那条没编号，往前找
                ([old, "日志看过了：\n1. 没有报错\n2. 进程还在"], "处理 1", True),                 # 会话自己列的几点，看不出是哪个任务，往前找
                ([old, "第 1 条：重启一次，断几秒。同意就回「处理 1」。"], "处理 1", True),          # 单独问的那句只写了编号，照着回的要过得去
                ([old, "第 1 条（词卡机器人）：重启一次，断几秒。同意就回「处理 1」。"], "处理 1", True),
                ([old + "\n2 门店推送（cn.shop.push）没加载", "1 门店推送要重新加载\n2 词卡机器人要重启"], "处理 1", False),      # 又编了一遍号，写的是显示名，照样认得出换了
                ([old + "\n2 门店推送（cn.shop.push）没加载", "1 门店推送要重新加载\n2 词卡机器人要重启"], "处理 2", True),
                ([old + "\n2 门店推送（cn.shop.push）没加载", "1 门店推送要重新加载"], "处理 1", False),
                ([old + "\n2 门店推送（cn.shop.push）没加载", "1 代理端口要换\n2 门店推送要重新加载"], "处理 1", False),
                ([old, "1 `wechat-sync` 没跑"], "处理 1", False),                             # 没登记过的任务，看着也是清单
                ([old + "\n2 盯价（price-watch）没跑", "第 1 条重启、盯价（price-watch）补跑，都可以吗？"], "处理 1", True),      # 是在提第 1 条，不是又列了一遍
                (["1 盯价（price-watch）连累了 card-bot\n2 词卡机器人（card-bot）卡住了"], "处理 1", False),      # 一行写了两个任务，头一个说了算
                (["### 1. 盯价\n\n任务 `price-watch` 没跑，`card-bot` 也停了"], "处理 1", False),
                ([old + "\n2 门店推送（cn.shop.push）没加载", "1 门店推送跟 card-bot 抢端口"], "处理 1", False),      # 头一个名字说了算，显示名也算
                ([old + "\n2 门店推送（cn.shop.push）没加载", "1 card-bot 跟门店推送抢端口"], "处理 1", True),
                (["1 词卡（card-bot）卡住了\n2 词卡同步（cn.shop.push）没跑", "1 词卡同步还没跑\n2 词卡要重启"], "处理 1", False),      # 「词卡同步」里带着「词卡」
                (["1 词卡（card-bot）卡住了\n2 词卡同步（cn.shop.push）没跑", "1 词卡同步还没跑\n2 词卡要重启"], "处理 2", True),
                (["1 词卡（card-bot）卡住了\n2 词卡同步（wechat-sync）没跑", "1 词卡同步还没跑\n2 词卡要重启"], "处理 1", False),
                ([old + "\n2 门店推送（cn.shop.push）没加载", "1. **1 号 `card-bot`：重启**\n2. **2 号 `cn.shop.push`：装依赖**"], "处理 1", True),
                (["1. 2 号店推送（cn.shop.push）没跑\n2. 词卡机器人（card-bot）卡住了"], "处理 2", True),      # 「2 号店」是名字
                (["| 1 | 周报 | `report` | 跟 `card-bot` 抢端口 |"], "处理 1", False), (["### 1. 周报\n\n任务：`report`\n连累了 `card-bot`"], "处理 1", False),
                ([old, "1 代理端口要换\n2 门店推送（cn.shop.push）没加载"], "处理 1", False),        # 是任务清单，第 1 条认不出是谁，不往前找
                (["1. **词卡机器人**\n   任务：`cn.study.card-bot`\n   1. 先停\n   2. 再起\n2. 盯价"], "处理 1", True),
                (["1. 盯价\n   1. 先停\n   2. 再起 card-bot\n2. 别的"], "处理 2", False),        # 缩进的是步骤，不是第 2 条
                (["### 1. 词卡机器人\n\n卡住了，要重启 `card-bot`。\n\n### 2. 盯价\n\n没跑。"], "处理 1", True),
                (["**1. 词卡机器人**\n\n卡住了，要重启 `card-bot`。\n\n**2. 盯价**\n\n没跑。"], "处理 1", True),
                (["1 盯价没跑。\n\n另外 card-bot 是好的。"], "处理 1", False),                 # 隔了空行另起的一段，不是第 1 条
                (["1 盯价没跑。\n\n- card-bot 停过一次"], "处理 1", False),                     # 隔了空行的小点也是另起的一段
                (["**1. 词卡机器人**\n- 做什么：重启 `card-bot`\n- 不发消息\n\n**2. 盯价**\n- 补跑"], "处理 1", True),      # 标题下面紧跟着的小点是它的
                (["**1. 盯价**\n- 补跑一次\n\n- `card-bot` 停过一次"], "处理 1", False),
                (["1 周报没发\n2 词卡机器人（card-bot）没跑"], "处理 2", True), (["1 词卡机器人（card-bot）没跑\n2 日程提醒（price-watch）没跑"], "处理 2", False),      # 「1 周」「2 日」后面还有字，是名字
                ([old, "1 周报没发出去"], "处理 1", False), ([old, "2 天没跑了，先看日志。"], "处理 1", True),
                ([old, "- **1 要重启吗？** 断几秒"], "处理 1", True), ([old, "1 卡住了，重启就好"], "处理 1", True),      # 没写标题、说的还是那件事，接着看更早那份
                ([old, "**第 1 条**：重启一次，断几秒。可以吗？"], "处理 1", True),
                (["| 顺序 | 原编号 | 任务 |\n|---|---|---|\n| 1 | 2 | card-bot |\n| 2 | 1 | cn.shop.push |"], "处理 1", False),      # 挨着两格都是数字，分不清哪个是编号
                (["- **1 词卡机器人**：卡住了（card-bot）\n- **2 盯价**：没跑\n\n要你定的：\n1. 词卡机器人：重启吗？\n2. 盯价：补跑吗？"], "处理 1", True),   # 同一条里编了两遍，有一处写着就行
                (["1 词卡机器人（card-bot）\n\n不用管的：\n1 门店推送（cn.shop.push）"], "处理 1", False),      # 两张清单都有第 1 条，分不清
                (["| 编号 | 任务 | 名字 |\n|---|---|---|\n| 1 | 词卡机器人 | card-bot |\n| 2 | 盯价 | price-watch |"], "处理 1", True),
                (["2 个任务有问题：card-bot、price-watch。"], "处理 2", False),                   # 「2 个」是数量
                (["1 盯价（price-watch）没跑。\n2 日程提醒（card-bot）卡住了。\n3 个人日报（day）停了。"], "处理 2", True),
                (["时间 12-26，1,200 次\n1 盯价没跑"], "处理 12", False),
                (["12-26 card-bot 跑过一次\n1 盯价没跑"], "处理 12", False),
                (["1 盯价没跑\n3 个人日报（card-bot）停了。"], "处理 3", True),
                (["有几条要你定：\n  1 词卡机器人（card-bot）没跑\n  2 盯价（price-watch）没跑"], "处理 1", True), (["有几条要你定：\n  1 词卡机器人（card-bot）没跑\n  2 盯价（price-watch）没跑"], "处理 2", False), (["有几条要你定：\n  1 盯价（price-watch）没跑\n  2 词卡机器人（card-bot）没跑"], "处理 2", True),      # 整张清单都缩进的
                (["1 词卡机器人\n\t- 任务：`card-bot`\n2 盯价"], "处理 1", True), (["### 1. 没跑\n要重启 `card-bot`"], "处理 1", True), (["### 1. 没跑\n任务：`card-bot`\n日志里提到过 `cn.shop.push`"], "处理 1", True), (["1 盯价（price-watch）没跑\n 2 词卡机器人（card-bot）没跑"], "处理 2", True),
                ([old, "1. **2 号 `cn.shop.push`：装依赖**"], "处理 1", False), (["1 早间晨报（cn.shop.push）没跑\n2 学习晨报（card-bot）没跑", "3 晨报：要补跑"], "处理 3", False),      # 第 1 步写的是推送；说的是哪个晨报
                ([old, *["看了日志，端口没占用。"] * 1200], "处理 1", True),      # 隔了一千多条再回来说
                (["1 词卡机器人（card-bot）没跑\n   1. 换端口\n   2. 看日志\n2 盯价（price-watch）没跑"], "处理 1", True),      # 缩进的是它的步骤
                (["### 1. 那个机器人\n没跑\n### 另外\n`card-bot` 没跑"], "处理 1", False), (["### 1. 词卡\n任务：`card-bot`\n日志里提到过 `cn.shop.push`"], "处理 1", True),
                ([old, "第 1 条 日志满了\n第 2 条 端口要换"], "处理 1", False), ([old, "| 编号 | 情况 |\n|---|---|\n| 1 | 日志满了 |"], "处理 1", False), ([old, "1 carpet demo 要换"], "处理 1", False),      # 换了内容
                (["1 `card-bot` 学习卡片没推", "1 学习卡片要补推"], "处理 1", True), (["1 `card-bot` 学习卡片没推", "1. 没有报错\n2. 进程还在", "1 学习卡片要补推"], "处理 1", True), (["1 `card-bot` 没跑", "- **词卡（1）**：今晚补跑"], "处理 1", True),
                (["1 门店推送（cn.shop.push）和词卡机器人（card-bot）都没跑", "1 推送和词卡都卡住了"], "处理 1", True), (["1 盯价（price-watch）和 card-bot 抢端口"], "处理 1", False),      # 并着写的两个都算
                (["1 照片备份（cn.shop.push）没跑\n2 学习备份（card-bot）没跑", "1 备份：要补跑"], "处理 1", False), (["1 备份（card-bot）没跑\n2 备份（cn.shop.push）没跑", "1 备份要补跑"], "处理 1", False),      # 说的是哪个备份
                (["### 1. 端口\n任务：`cn.shop.push`\n\n2 `card-bot` 学习卡片没推", "2 学习卡片占了端口"], "处理 2", True),
                (["1 盯价没跑，等 `card-bot` 跑完"], "处理 1", False), (["1 盯价没跑，`card-bot` 占了端口"], "处理 1", False), (["1 盯价没跑，`card-bot` 也停了"], "处理 1", False), (["1 端口冲突\n   `card-bot` 起不来，`cn.shop.push` 没输出"], "处理 1", False),
                (["1 没动静了，`card-bot` 退出码 1"], "处理 1", True), ([old, "1 今晚要补跑\n1 词卡机器人要重启"], "处理 1", True), ([old, "先看 `card-bot` 的日志：\n1. 没有报错\n2. 进程还在"], "处理 1", True),
                ([old, "第 1 条（词卡机器人）要重启，分三步：\n1. 停掉\n2. 改好\n3. 再起"], "处理 1", True)):
            with self.subTest((answers, said)):
                self.assertEqual(self.run_gate({"command": RESTART + f"  # 他说：「{said}」 叫它：「{said[3:]}」"}, [*map(agent, answers), human(said)]) == "", fine)

    def test_lists_the_way_sessions_write_them(self):
        """只量「有没有错放」会越收越紧。这里是会话平常写的几种清单，内容现编：他照着清单回，点到的都要放，没点到的都要拦。"""
        (self.home / "Library/LaunchAgents/cn.a.price-watch.plist").write_bytes(plistlib.dumps({"Label": "cn.a.price-watch", "ProgramArguments": ["/bin/echo"]}))
        do = {"词卡": RESTART, "推送": "launchctl kickstart gui/501/cn.shop.push", "装依赖": "cd ~/shop && npm install ws", "盯价": "launchctl bootout gui/501/cn.a.price-watch", "进程": "kill 5120", "残留": MOVE}
        dots = ("**要处理**\n- **2｜门店推送（`cn.shop.push`）**：今天 09:10 失败，少装了 `ws`。\n- **4｜竞品盯价（`cn.a.price-watch`，每 15 分钟）**：脚本不在了。\n\n**看着挂了，其实在跑**\n- **1｜词卡机器人（`cn.study.card-bot`）**：端口被终端里那份占着（PID 5120）。\n\n**不用管**\n- **7**：1 个残留文件 `cn.old.plist.bak`。\n\n"
                "下一步：回编号就行。\n1. **2 要修吗？** 装上依赖，不对外发消息。\n2. **4 还要这个任务吗？** 不要就停掉。\n3. **1 要换回自动那份吗？**")
        table = ("| 编号 | 任务 | 情况 | 影响 |\n|---|---|---|---|\n| 2 | 门店推送 `cn.shop.push` | 少装了 `ws` | 群里没收到 |\n| 4 | 竞品盯价 `cn.a.price-watch` | 脚本不在了 | 没在盯 |\n| 1 | 词卡机器人 `cn.study.card-bot` | 端口被 PID 5120 占着 | 功能还在 |\n| 7 | 残留文件 `cn.old.plist.bak` | 没在用 | 无 |\n\n先处理哪几条？建议先 2 再 1：2 只要补装依赖。")
        for first, later, said, picked in (
                (dots, "", "修 2，1 换回来，4 不要了", {"2": "推送 装依赖", "1": "词卡 进程", "4": "盯价"}),
                (dots, "", "2、4、7 都处理", {"2": "推送 装依赖", "4": "盯价", "7": "残留"}),
                (dots, "", "推送先修，盯价停掉", {"推送": "推送 装依赖", "盯价": "盯价"}),
                (table, "", "处理 2 和 1", {"2": "推送 装依赖", "1": "词卡 进程"}),
                (table, "", "竞品盯价不要了，挪走残留文件", {"竞品盯价": "盯价", "": "残留"}),
                (dots, "- **2 推送**：在 `~/shop` 补装 `ws`，不手动触发。\n- **1 词卡机器人**：停掉终端里那份（PID 5120），由系统接管。\n- **4 盯价**：停掉，把配置挪到备份文件夹。\n- **7 残留文件**：把 `cn.old.plist.bak` 挪过去，不删。", "2、1、7 可以，4 我再想想", {"2": "推送 装依赖", "1": "词卡 进程", "7": "残留"}),
                (dots, "1. **修 2，门店推送**\n   - 做什么：在 `~/shop` 装 `ws`\n   - 对外：不发\n2. **换 1，词卡**\n   - 做什么：结束 PID 5120\n3. **停 4，盯价**\n   - 做什么：停掉，不删", "修 2，换 1", {"修 2": "推送 装依赖", "换 1": "词卡 进程"}),
                (table, "| 回这句 | 我会做什么 | 对外发吗 |\n|---|---|---|\n| **修 2** | 在 `~/shop` 装 `ws` | 不发 |\n| **停 4** | 停掉盯价，配置挪走 | 不发 |\n| **挪 7** | 挪走 `cn.old.plist.bak` | 不发 |", "停 4，挪 7", {"停 4": "盯价", "4": "盯价", "挪 7": "残留"}),
                (dots, "**1. 修门店推送（编号 2），推荐做**\n- **做什么**：装 `ws`\n\n**2. 停掉竞品盯价（编号 4）**\n- **做什么**：停掉任务\n\n想做哪件，回哪件的名字。", "修门店推送，停掉竞品盯价", {"门店推送": "推送 装依赖", "竞品盯价": "盯价"}),
                (dots, "两件要你点头：\n**2｜门店推送**\n- 任务：`cn.shop.push`\n- 做什么：装 `ws`\n**1｜词卡机器人**\n- 任务：`cn.study.card-bot`\n- 做什么：结束手动开的那份（进程 5120）", "处理 1", {"1": "词卡 进程"}),
                (dots, "1 停盯价，不要这个任务了\n2 装依赖，修门店推送", "1 停", {"1": "盯价"}),                    # 又从 1 排了一遍，每条都写着是谁：以最近这份为准
                (dots, "- **2 推送**：少装了依赖。\n- **1 词卡**：端口被占。\n\n要你定：\n1. 发不发今天这条？\n2. 换不换回自动那份？", "1 发，2 换", {}),      # 一份里排了两套编号：分不清，都不放
                ("1 词卡机器人（card-bot）卡住了\n\n不用管的：\n1 竞品盯价（cn.a.price-watch）漏了一次", "", "处理 1", {}),      # 两张清单都从 1 排
                ("1 词卡机器人（card-bot）卡住了，回「重启 1」\n\n不用管的：\n1 竞品盯价（cn.a.price-watch）漏了一次", "", "重启 1", {"重启 1": "词卡"})):      # 他照抄的是哪一条里写着的回法
            records = [agent(first), *([human("都处理吧，你看着办"), agent(later)] if later else []), human(said)]
            for nick in {*picked, "1", "2", "4", "7", "词卡", "推送", "盯价", ""}:
                for thing, command in do.items():
                    fine = thing in picked.get(nick, "").split()
                    if nick not in picked and any(gate.heard(nick, one) for one in [said]) and nick or thing == "残留" and "残留" in " ".join(picked.values()):
                        continue      # 他话里另有这个词的，下面单说；残留不用指
                    with self.subTest((said, later[:12], nick, thing)):
                        self.assertEqual(self.run_gate({"command": f"{command}  # 他说：「{said}」" + (f" 叫它：「{nick}」" if nick else "")}, records) == "", fine)
            if not picked:
                for nick in ("1", "2"):
                    for thing in ("词卡", "推送", "盯价"):
                        with self.subTest((said, nick, thing)):
                            self.assertNotEqual(self.run_gate({"command": f"{do[thing]}  # 他说：「{said}」 叫它：「{nick}」"}, records), "")

    def test_a_nickname_counts_when_the_session_points_at_it(self):
        """清单那一行里还写着「还是」「每天」：2026-12-27 试出来，「还是都处理了吧」也算点了名。哪个词是在叫它，由会话指出来，这里核对。"""
        two = "1 词卡机器人（card-bot）每天 9 点那次还是没跑\n2 盯价（price-watch）没跑"
        bare = "- 词卡机器人（card-bot）卡住了\n- 门店推送（cn.shop.push）没跑"
        run = lambda answers, said, extra="": self.run_gate({"command": RESTART + f"  # 他说：「{said}」{extra}"}, [*map(agent, answers), human(said)])
        for said in ("还是都处理了吧", "都处理吧，每天都要看到", "词卡机器人重启"):
            with self.subTest(said):
                self.assertIn("再加 `叫它：", run([two], said))
        for answers, said, nick, fine in (
                ([two], "词卡机器人重启一下", "词卡机器人", True), ([two], "先弄词卡那个", "词卡", True), ([bare], "词卡重启", "词卡", True), (["1 card-bot（词卡机器人）\n2 盯价"], "词卡机器人重启", "词卡机器人", True),
                (["1 词卡机器人（card-bot）：卡住了\n2 盯价（price-watch）没跑：词卡的日志里也有报错"], "词卡重启", "词卡", True),      # 只看一条开头那截
                ([two, "词卡的日志看过了，没有报错。"], "词卡重启", "词卡", True),      # 后来那句提到它，却不是清单，往前找
                (["1 词卡机器人（card-bot）卡住了\n2 门店推送（cn.shop.push）跟词卡机器人抢端口"], "词卡机器人重启", "词卡机器人", True),      # 第 2 条是顺带提到它
                (["1 备份（card-bot）\n2 照片备份（cn.shop.push）"], "备份重启", "备份", True), (["1 备份（card-bot）\n2 照片备份（cn.shop.push）"], "照片备份重启", "备份", False),
                (["1 备份（card-bot）没跑\n2 照片备份（cn.shop.push）要等 备份 跑完"], "备份重启", "备份", True), (["1 备份（card-bot）\n2 照片备份（wechat-sync）"], "照片备份重启", "备份", False),
                (["1 NiumaHome 牛马之家（card-bot）没跑\n2 照片备份（cn.shop.push）"], "牛马之家重启", "牛马之家", True), (["1 词卡机器人（card-bot）推送没发出去\n2 盯价没跑"], "推送没发出去那个重启", "推送没发出去", False),      # 说的是情况，不是名字
                ([two], "机器人重启", "机器人", True),
                (["1 备份（cn.shop.push）\n2 照片备份（card-bot）"], "照片备份重启", "照片备份", True), (["1 备份（cn.shop.push）\n2 照片备份（card-bot）"], "备份重启", "备份", False),
                ([two], "都处理吧", "词卡", False), ([two], "先弄词卡那个", "卡", False),       # 他没这么说；一个字认不准
                ([two], "盯价重启", "盯价", False), ([bare], "推送重启", "推送", False), (["1 词卡机器人（card-bot）\n2 盯价没跑\n\n盯价的日志里有 card-bot 三个字"], "盯价重启", "盯价", False),      # 叫的是别的
                (["1 推送（card-bot）没跑", "1 推送（cn.shop.push）没跑"], "推送重启", "推送", False),      # 叫法也以最近一次为准
                (["1 词卡机器人（card-bot）\n2 词卡同步（card-sync）"], "词卡重启一下", "词卡", False)):      # 两条都叫词卡，分不清
            with self.subTest((answers, said, nick)):
                self.assertEqual(run(answers, said, f"叫它：「{nick}」") == "", fine)
        both, said = "launchctl stop cn.study.card-bot; launchctl stop cn.a.price-watch  # 他说：「词卡和盯价都停掉」", [agent(two), human("词卡和盯价都停掉")]
        self.assertIn("没点名是 cn.a.price-watch", self.run_gate({"command": both + "叫它：「词卡」"}, said))
        self.assertEqual(self.run_gate({"command": both + "叫它：「词卡」叫它：「盯价」"}, said), "")

    def test_every_object_has_to_be_named(self):
        three = "for x in cn.study.card-bot cn.a.price-watch cn.b.sync; do launchctl stop $x; done"
        two = "launchctl stop cn.study.card-bot; launchctl stop cn.a.price-watch"
        self.assertIn("cn.b.sync", self.ask(three, "停 1 和 2", nick="1|2"))
        self.assertEqual(self.ask(two, "停 1 和 2", nick="1|2"), "")
        self.assertIn("price-watch", self.ask(two, "停 1", nick="1"))
        same = "launchctl bootout gui/$(id -u)/cn.shop.push; launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/cn.shop.push.plist"
        self.assertEqual(self.ask(same, "处理 1", before="1 门店推送（cn.shop.push）没加载，要重新加载。", nick="1"), "")      # 同一个任务，一次过
        retire = ("launchctl bootout gui/$(id -u)/cn.shop.push; R=~/Library/LaunchAgents.retired/$(date +%Y%m%d) && mkdir -p \"$R\" && B=\"$R/$(basename ~/Library/LaunchAgents/cn.shop.push.plist).$(date +%H%M%S)\""
                  " && mv ~/Library/LaunchAgents/cn.shop.push.plist \"$B\" && echo \"$(date +%F) 挪回：mv\" >> \"$R/说明.txt\"")
        self.assertEqual(self.ask(retire, "下线 1", before="1 门店推送（push）早就不用了，可以下线。", nick="1"), "")          # 1.0.0 的处置手册里的下线流程
        for unclear in ('launchctl stop "gui/501/$LABEL"', "launchctl stop $(launchctl list | grep card-bot | cut -f3)"):      # 命令里没写明动的是谁
            self.assertIn("看不出", self.ask(unclear, "停 1", nick="1"))
        self.assertEqual(self.ask("hermes cron edit c02 $(date +%H)", "改 c02"), "")

    def test_an_odd_locale_does_not_open_the_gate(self):
        """钩子崩了 Claude Code 就放行，所以语言环境设成 ASCII 时也得读得懂。"""
        log = self.home / "log.jsonl"
        log.write_text(json.dumps(agent(ASKED), ensure_ascii=False) + "\n", encoding="utf-8")
        got = subprocess.run([sys.executable, str(GATE)], input=json.dumps({"tool_input": {"command": RESTART + "  # 他说：「重启」"}, "cwd": str(self.home), "transcript_path": str(log)}, ensure_ascii=False).encode(),
                             capture_output=True, env={"PATH": os.environ["PATH"], "HOME": str(self.home), "LC_ALL": "en_US.US-ASCII"})
        self.assertEqual(json.loads(got.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_note_is_left_for_when_the_session_is_reopened(self):
        """2026-12-27 实测：会话退出重开以后，skill 自带的挂钩没了。agent-kit 的全局钩子凭这张条子接着叫闸。"""
        folder = self.home / "Library/Application Support/my-skills/gates"
        send = lambda session: subprocess.run([sys.executable, str(GATE)], input=json.dumps({"session_id": session, "tool_input": {"command": "ls"}}), capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(self.home)})
        self.assertEqual((send("abc-1").stdout, (folder / "abc-1").read_text()), ("", str(GATE)))
        os.utime(folder / "abc-1", (1, 1))
        send("abc-1")
        send("def-2")
        self.assertEqual(({p.name for p in folder.iterdir()}, (folder / "abc-1").stat().st_mtime), ({"abc-1", "def-2"}, 1))      # 一个会话一张，留过的不再写
        for odd in ("../x", "", None):
            self.assertEqual(send(odd).returncode, 0)
        self.assertEqual((len(list(folder.iterdir())), [p.name for p in folder.parent.iterdir()]), (2, ["gates"]))      # 会话号不像样的，不拿去当文件名
        folder.parent.chmod(0)      # 文件夹进不去也不能崩：崩了就等于放行（Python 3.9 的 exists() 会报错）
        self.addCleanup(folder.parent.chmod, 0o755)
        self.assertEqual((send("jkl-4").returncode, send("jkl-4").stderr), (0, ""))

    def test_exam_flag_trusts_headless_messages(self):
        sent = {"type": "user", "turnOrigin": "sdk", "entrypoint": "sdk-cli", "message": {"content": "重启 card-bot"}}
        command = {"command": RESTART + "  # 他说：「重启 card-bot」"}
        self.assertIn("找不到", self.run_gate(command, [sent]))
        for one in (sent, {**sent, "entrypoint": "cli"}, {**sent, "turnOrigin": None}):      # 两个字段有一个写着是 claude -p 发的就算
            self.assertEqual(self.run_gate(command, [one], flags=["--trust-sdk"]), "")

    def test_plain_yes_needs_a_message_about_this_one_only(self):
        for name in ("cn.a.price-watch", "cn.x.server"):      # 任务表按家目录只读一遍，要登记的都放在最前面
            (self.home / f"Library/LaunchAgents/{name}.plist").write_bytes(plistlib.dumps({"Label": name, "ProgramArguments": ["/bin/echo"]}))
        ask = "词卡机器人（card-bot）卡住了，要重启。断几秒，不对外发消息。要重启 card-bot 吗？"
        self.assertIn("问过", self.ask(RESTART, "可以", before=ask))
        self.assertEqual(self.ask(RESTART, "可以", asked="要重启 card-bot 吗？", before=ask), "")
        listed, yes = agent("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑"), human("可以")      # 清单里写过名字的，单独问时写编号、写显示名都行，不用为了一个文件名再问他一遍
        for question, note, fine in (("第 1 条要重启，可以吗？", "", True), ("词卡机器人要重启，可以吗？", " 叫它：「词卡机器人」", True), ("1 词卡机器人要重启，可以吗？", " 叫它：「词卡机器人」", True),
                                     ("词卡机器人要重启，可以吗？", "", False), ("第 2 条要重启，可以吗？", "", False), ("盯价要重启，可以吗？", " 叫它：「盯价」", False),
                                     ("机器人要重启，可以吗？", " 叫它：「机器人」", True), ("card-bot 昨晚没跑，要重启，可以吗？", "", True), ("1 要重启，断几秒，可以吗？", " 叫它：「1」", True)):      # 「没跑」是盯价那条写的情况，不是它的名字
            with self.subTest((question, note)):
                self.assertEqual(self.run_gate({"command": RESTART + f"  # 他说：「可以」 问过：「{question}」{note}"}, [listed, human("都处理吧"), agent(question), yes]) == "", fine)
        for question, note in (("第 1 条重启、第 2 条补跑，都可以吗？", ""), ("1 重启、2 补跑，可以吗？", ""), ("词卡机器人重启、盯价补跑，都可以吗？", " 叫它：「词卡机器人」"), ("先补跑盯价（清单第 2 条），第 1 条等会儿再说，可以吗？", ""),      # 并着问了几条，他只回一句，看不出答的是哪条
                               ("盯价要补跑一次，会发 1 封邮件，可以吗？", ""), ("词卡要重启、盯价要补跑，可以吗？", " 叫它：「词卡」")):      # 问话是会话自己写的，叫法要是完整的显示名，或者它里面认得出的一截
            with self.subTest((question, note)):
                self.assertNotEqual(self.run_gate({"command": RESTART + f"  # 他说：「可以」 问过：「{question}」{note}"}, [listed, human("都处理吧"), agent(question), yes]), "")
        for listing, question, note, fine in (
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（主）（price-watch）没跑", "主要是 card-bot 要重启，可以吗？", "", True),      # 行文里撞上的字，不算并着问了它
                ("1 词卡机器人（card-bot）卡住了\n2 重启（price-watch）", "要重启 card-bot，可以吗？", "", True), ("1 词卡机器人（card-bot）卡住了\n2 重启（price-watch）", "重启 card-bot，可以吗？", "", True),
                ("1 词卡机器人（card-bot）卡住了", "要重启 card-bot，server 会断几秒，可以吗？", "", True),      # server 是平常词，没写在反引号、括号里的不当成任务
                ("1 词卡机器人（card-bot）卡住了，连累了 price-watch", "词卡机器人要重启，可以吗？", " 叫它：「词卡机器人」", True),
                ("1 词卡机器人（card-bot）卡住了", "要重启 card-bot，可以吗？\n原因：server 没响应。", "", True),
                ("### 1. 词卡机器人\n\n任务 `card-bot`，卡住了\n\n### 2. 盯价\n\n任务 `price-watch`，没跑", "第 1 条要重启，盯价也要补跑，可以吗？", "", False),      # 名字写在标题下面、清单没编号，照样认得出问了两条
                ("- 词卡机器人（card-bot）卡住了\n- 盯价（price-watch）没跑", "要重启 card-bot，盯价也要补跑，可以吗？", "", False),
                ("### 1. 词卡机器人\n\n任务：`card-bot`\n卡住了\n\n### 2. 下单\n\n任务：`server`\n没跑", "第 1 条要重启，下单也要补跑，可以吗？", "", False),      # 任务名是个平常词，写在反引号里就算
                ("1. `card-bot` 词卡机器人，卡住了\n2. `price-watch` 盯价，没跑", "词卡机器人要重启，可以吗？", " 叫它：「词卡机器人」", True),      # 任务名写在前面的
                ("1. `card-bot` 卡住了\n2. `price-watch` 昨晚没跑", "card-bot 昨晚没跑，要重启，可以吗？", "", True),      # 「昨晚没跑」是情况，不是名字
                ("1 词卡机器人（card-bot）卡住了\n2 Hermes 日报（price-watch）没跑", "card-bot 要用 hermes 命令重启，可以吗？", "", True),      # hermes 是命令名
                ("1. `card-bot` 卡住了\n2. `price-watch` 每天早上", "要重启 card-bot，它是每天早上的任务，可以吗？", "", True),
                ("### 1. 词卡机器人\n\npush 没成功，任务 `card-bot`", "词卡机器人要重启，可以吗？", " 叫它：「词卡机器人」", True),      # push 是平常词，后面反引号里的才是任务名
                ("1 词卡机器人（cn.study.card-bot.plist）卡住了", "词卡机器人要重启，可以吗？", " 叫它：「词卡机器人」", True),
                ("1 推送（card-bot）没跑\n2 推送（price-watch）没跑", "要重启 card-bot 那个推送，可以吗？", "", True),      # 两个任务都叫推送，写了任务名的就是它
                ("1 词卡机器人（card-bot）卡住了\n2 NiumaHome 牛马之家（price-watch）没跑", "第 1 条要重启，牛马之家也补一次，可以吗？", "", False),      # 只写了显示名里的一截
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "1 要重启，可以吗？", " 叫它：「1、2」", False),      # 问的只有 1
                ("1 词卡机器人（card-bot）卡住了", "card-bot 重启好了。日志要清一下，可以吗？", "", False),      # 只在办完的那句里写了它，问的是别的
                ("1 词卡机器人（card-bot）卡住了\n2 备份 1 号盘（price-watch）没跑", "备份 1 号盘要补跑，可以吗？", " 叫它：「1」", False),
                ("1 盯价（price-watch）没跑\n2 词卡 1 号机（card-bot）卡住了", "词卡 1 号机要重启，可以吗？", " 叫它：「词卡 1 号机」", True),
                ("1 备份（price-watch）没跑\n2 照片备份（card-bot）卡住了", "照片备份要重启，可以吗？", " 叫它：「照片备份」", True),      # 「照片备份」里带着「备份」，没在说备份那个
                ("1 备份（price-watch）没跑\n2 照片备份（card-bot）卡住了", "照片备份和备份都要重启，可以吗？", " 叫它：「照片备份」", False),
                ("1 备份（card-bot）没跑\n2 照片备份（price-watch）卡住了", "照片备份要重启，可以吗？", " 叫它：「备份」", False),
                ("1 备份（card-bot）没跑\n2 照片备份（price-watch）卡住了", "照片备份好了。备份要重启，可以吗？", " 叫它：「备份」", True),
                ("1 备份（card-bot）没跑\n2 照片备份（price-watch）卡住了", "要重启 card-bot，照片备份也要补跑，可以吗？", "", False),
                ("1 盯价（price-watch）没跑\n2 备份 3 号盘（wechat-sync）没跑\n3 词卡机器人（card-bot）卡住了", "备份 3 号盘要补跑，可以吗？", " 叫它：「3」", False),      # 问的是备份 3 号盘，不是第 3 条
                ("1 备份 2 号（old-mailer）没跑\n2 备份 2 号 3 区（wechat-sync）没跑\n3 词卡机器人（card-bot）卡住了", "备份 2 号 3 区要补跑，可以吗？", " 叫它：「3」", False),
                ("1 词卡机器人（card-bot）卡住了\n2 备份 3 号盘（wechat-sync）没跑\n3 盯价（price-watch）没跑", "要重启 card-bot，备份 3 号盘先不动，可以吗？", "", False),      # 没登记过的任务，清单上有也算别的
                ("1 词卡机器人（card-bot）卡住了\n3 盯价（price-watch）没跑", "要重启 card-bot，接在 3 号机上的那个，可以吗？", "", True),      # 这个 3 不是第 3 条
                ("1 词卡机器人（card-bot）卡住了\n2 微信（wechat-sync）没跑\n3 盯价（price-watch）没跑", "要重启 card-bot，可以吗？分三步：\n1. 停掉\n2. 配置改好了\n3. 再起", "", True),
                ("1 词卡机器人（card-bot）卡住了\n2 下单（server）停了", "要重启 card-bot 和 `server`，可以吗？", "", False),      # server 是平常词，写在反引号里才算那个任务
                ("1 词卡机器人（card-bot）卡住了\n2 下单（server）停了", "要重启 card-bot，下单也要重启，可以吗？", "", False),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "要重启 card-bot，分三步：1. 停掉；2. 改好；3. 再起，可以吗？", "", True),      # 序号是第几步，不是第几条
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "第 1 条要重启，顺手把 2 也补跑了，可以吗？", "", False),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "第 1 条：重启，断几秒。\n第 2 条：补跑一次。\n都可以吗？", "", False),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "第 1 条：重启一次，断几秒，不对外发消息，不行就停掉。可以吗？", "", True),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "盯价补跑完了，日志正常。\n\n第 1 条要重启，可以吗？\n\n第 3 条等这条做完再说。", "", True),      # 问句在哪一段，就看哪一段
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "第 1 条要重启。\n\n盯价要补跑。\n\n都可以吗？", "", False),      # 问句那段没写是谁，前面几段都算
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "第 2 条好了。第 1 条要重启，可以吗？", "", True),      # 办完一条接着问下一条，说的是下一条
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "盯价补跑完了，日志正常。\n下一条，词卡机器人要重启，可以吗？", " 叫它：「词卡机器人」", True),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "第 1 条好了。第 2 条要补跑，可以吗？", "", False),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "card-bot 重启好了。盯价要补跑，可以吗？", " 叫它：「盯价」", False),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "盯价要补跑，可以吗？第 1 条先不动。", "", False),      # 问号后面才提到它，问的不是它
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "要不要重启一次，断几秒？这是第 1 条词卡机器人（card-bot）的。不发消息。", "", True),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "要不要补跑一次？这是第 2 条的，第 1 条先不动。", "", False), ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "要不要都重启？这是第 1 条和第 2 条的。", "", False),
                ("1 词卡机器人（card-bot）卡住了\n\n不用管的：\n1 盯价（price-watch）没跑", "要重启 card-bot（第 1 条），可以吗？", "", True),      # 两条都是 1，可问的只有一条，还写着名字
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "第 1 条：今晚补跑一次，可以吗？", "", True), ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "第 1 条要重启，可以吗？\n\n第 2 条等这条做完再说。", "", True),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "第 1 条重启一次。\n\n第 2 条补跑一次。", "", False), ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "第 2 条查过了，没事。\n\n第 1 条要重启，可以吗？", "", True),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "要重启 card-bot，2 也补跑，可以吗？", "", False), ("1 词卡机器人（card-bot）和盯价（price-watch）都没跑", "第 1 条：两个都重启，可以吗？", "", True),
                ("1 词卡机器人（card-bot）卡住了\n\n**注意**\n`price-watch` 会断几秒", "注意断几秒。要重启 card-bot，可以吗？", "", True), ("1 词卡机器人（card-bot）卡住了", "要重启 card-bot，cn.old.mailer 也重启，可以吗？", "", False),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "要重启 card-bot，顺便把残留文件 cn.a.price-watch.plist.bak 挪走，可以吗？", "", True),      # 说的是那个残留文件，不是盯价
                ("1 词卡机器人（card-bot）卡住了", "要重启 cn.old.mailer 和 card-bot，可以吗？", "", False), ("1 词卡机器人（card-bot）卡住了\n2 旧邮件（cn.old.mailer-2）没跑", "要重启 card-bot，mailer-2 也补跑，可以吗？", "", False),
                ("1 词卡（card-bot）没跑\n2 推送（price-watch）没跑\n3 推送（wechat-sync）没跑", "词卡要重启，推送也要补跑，可以吗？", " 叫它：「词卡」", False),      # 分不清是哪个推送，反正不是词卡
                ("词卡（card-bot）停了。\n1 定时推送（card-bot）没跑\n2 定时推送（price-watch）没跑", "要重启词卡那个定时推送，可以吗？", " 叫它：「词卡」", True),
                ("1 盯价（price-watch）没跑\n2 词卡机器人（card-bot）没跑\n\n再排一下：\n1. 店铺分析：盯价，没跑\n2. 词卡机器人，没跑", "店铺分析要用，card-bot 重启一次，可以吗？", "", True),      # 「店铺分析」不是盯价的名字
                ("1 词卡机器人（card-bot）卡住了\n- 原因：找不到命令 `lark-cli`\n\n`node-fetch` 版本旧了。", "card-bot 找不到 `lark-cli`，缺 `node-fetch`，都补好了，要重启，可以吗？", "", True),      # 原因、行文里提到的，不是任务
                ("1 词卡机器人（card-bot）卡住了", "**词卡机器人 `card-bot`**找不到命令 `lark-cli`，要改好路径再重启吗？", "", True),
                ("1｜店铺｜旧邮件（old-mailer）｜没跑\n2｜店铺｜词卡机器人（card-bot）｜没跑", "要重启 card-bot，old-mailer 也补跑，可以吗？", "", False),
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "要重启 card-bot，price watch 也补跑，可以吗？", "", False),
                ("1 词卡机器人（card-bot）卡住了\n\n**2. 旧邮件**\n- 问题：`old-mailer` 没跑", "要重启 card-bot，old-mailer 也补跑，可以吗？", "", False),
                ("- 词卡机器人（card-bot）卡住了\n- 旧邮件\n  任务：`old-mailer`", "要重启 card-bot，old-mailer 也补跑，可以吗？", "", False), ("- 词卡机器人（card-bot）卡住了\n- 旧邮件（old-mailer）没跑", "要重启 card-bot，旧邮件也补跑，可以吗？", "", False),
                ("1 词卡（card-bot）没跑\n2 推送（price-watch）没跑\n3 推送（wechat-sync）没跑\n\n再排一下：\n4 推送，没跑\n5 词卡，没跑", "词卡要重启，可以吗？", " 叫它：「词卡」", True),
                ("1 词卡机器人（card-bot）、`watch-dog` 都没跑", "要重启 card-bot 和 watch-dog，可以吗？", "", False),      # 没登记过的，跟登记过的并着列，也是别的任务
                ("1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "要重启 card-bot，再把 cn.a.price-watch.plist 重新加载，可以吗？", "", False), ("1 词卡机器人（card-bot）卡住了", "要重启 card-bot，再把 cn.old.mailer.plist 重新加载，可以吗？", "", False),
                ("1 备份（price-watch）没跑\n2 词卡机器人（card-bot）卡住了", "要重启 card-bot，照片备份先不动，可以吗？", "", False)):
            with self.subTest((listing, question)):
                self.assertEqual(self.run_gate({"command": RESTART + f"  # 他说：「可以」 问过：「{question}」{note}"}, [agent(listing), human("都处理吧"), agent(question), yes]) == "", fine)
        self.assertEqual(self.ask(RESTART, "👍\n别的先放着", quote="👍", asked="要重启 card-bot 吗？", before=ask), "")      # 只回个表情也是一小句
        self.assertIn("还写着 cn.a.price-watch", self.run_gate({"command": RESTART + "  # 他说：「可以」 问过：「第 1 条重启、第 2 条补跑，都可以吗？」"}, [listed, human("都处理吧"), agent("第 1 条重启、第 2 条补跑，都可以吗？"), yes]))
        two = "第 1 条和第 2 条都重启，可以吗？"
        for answers, other in ((["1 词卡机器人（card-bot）卡住了\n2 微信（wechat-sync）没跑"], "wechat-sync"), (["1 词卡机器人（card-bot）卡住了\n2 盯价（price-watch）没跑", "2 代理端口要换"], "别的任务")):      # 没登记过的写它的名字；换了内容、认不出是谁的，也不当成没有
            self.assertIn("还写着 " + other, self.run_gate({"command": RESTART + f"  # 他说：「可以」 问过：「{two}」"}, [*map(agent, answers), human("都处理吧"), agent(two), yes]))
        picks = agent("要你点头的：\n1. **修 4，盯价**\n2. **修 1，词卡机器人**")      # 2 是第 2 步，也是更早那份里的门店推送
        self.assertIn("还写着", self.run_gate({"command": RESTART + "  # 他说：「可以」 问过：「第 1 条重启、第 2 条也重启，都可以吗？」"},
                                          [agent("1 词卡机器人（card-bot）卡住了\n2 门店推送（cn.shop.push）没跑\n4 盯价（price-watch）没跑"), human("都弄吧"), picks, human("一起问吧"), agent("第 1 条重启、第 2 条也重启，都可以吗？"), yes]))
        both = "要重启 card-bot，cn.shop.push 也重启，可以吗？"
        self.assertEqual(self.ask(RESTART, "重启 card-bot", asked=both, before=both), "")      # 他自己写了名字的，不看问了几个
        quoted = "要重启「词卡」的 card-bot 吗？"
        self.assertEqual(self.ask(RESTART, "可以", asked=quoted, before=quoted), "")      # 抄的话里自己带引号
        for asked in ("要重启盯价吗", "断几秒，不对外发消息"):      # 没这么问过；抄的那句里没写是哪个
            self.assertIn("里面要写着 cn.study.card-bot", self.ask(RESTART, "可以", asked=asked, before=ask))
        self.assertIn("还写着 cn.shop.push", self.ask(RESTART, "可以", asked="要重启 card-bot 吗？", before="门店推送（cn.shop.push）也没跑。" + ask))      # 同时说了两个任务
        self.assertEqual(self.ask(RESTART, "可以", asked="要重启 card-bot 吗？", before=ask + "\n门店推送（cn.shop.push）等这条做完再说。"), "")      # 问完以后才提到别的，他答的是问的那句
        self.assertEqual(self.ask(RESTART, "可以", asked="要重启 card-bot 吗？", before=ask + "这不影响 push 到仓库。"), "")      # push 是个平常词，不当成任务
        self.assertIn("里面要写着", self.run_gate({"command": RESTART + "  # 他说：「可以」 问过：「要重启 card-bot 吗？」"}, [agent(ask), human("先看日志"), agent("看完了，是端口占用。"), human("可以")]))      # 他答的是后来那条
        self.assertIn("里面要写着", self.run_gate({"command": RESTART + "  # 他说：「可以」 问过：「要重启 card-bot 吗？」"}, [agent("日志看完了。"), {**agent(ask), "isSidechain": True}, human("可以")]))      # 子 agent 里说的，他看不到
        kill = "要结束 card-bot 卡住的进程 4321 吗？"      # 命令里只有进程号，消息里写着的那个任务就是它；写了两个就分不清
        self.assertEqual(self.ask("kill 4321", "可以", asked=kill, before=kill), "")
        self.assertIn("还写着", self.ask("kill 4321", "可以", asked=kill, before="cn.shop.push 也卡着。" + kill))

    def test_answers_picked_from_a_card(self):
        card = lambda answers: {"type": "user", "toolUseResult": {"answers": answers}, "message": {"content": [{"type": "tool_result", "content": "x"}]}}
        two = card({"要重启 card-bot 吗？": "可以", "要重启 cn.shop.push 吗？": "先不动"})      # 一次答两题，各算各的，后一题不算他后来又说的
        self.assertEqual(self.run_gate({"command": RESTART + "  # 他说：「可以」 问过：「要重启 card-bot 吗？」"}, [two]), "")
        self.assertTrue(self.run_gate({"command": "launchctl stop cn.shop.push  # 他说：「可以」 问过：「要重启 cn.shop.push 吗？」"}, [two]))
        both = card({"要重启 card-bot 吗？": "可以", "要重启 cn.shop.push 吗？": "可以"})      # 两题答得一样，看问的是它的那一题
        for label in ("cn.study.card-bot", "cn.shop.push"):
            self.assertEqual(self.run_gate({"command": f"launchctl stop {label}  # 他说：「可以」 问过：「要重启 {label.replace('cn.study.', '')} 吗？」"}, [both]), "")
        named = card({"词卡机器人要重启吗？": "可以", "门店推送要重新加载吗？": "可以"})
        self.assertEqual(self.run_gate({"command": RESTART + "  # 他说：「可以」 问过：「词卡机器人要重启吗？」 叫它：「词卡机器人」"}, [agent("1 词卡机器人（card-bot）卡住了\n2 门店推送（cn.shop.push）没加载"), named]), "")
        self.assertEqual(self.run_gate({"command": RESTART + "  # 他说：「重启 card-bot」"}, [card({"先处理哪几个？": ["重启 card-bot", "挪残留文件"]})]), "")

    def test_blanket_yes_only_tidies_leftovers(self):
        """「都处理」只够挪他正在答的那份里列着的残留；说了残留、旧文件的，列过就行。点的是别的任务、别的文件、别的动作的，不算：他回「12 需要重启」，残留也跟着挪过。"""
        for said, nick in (("都处理吧", ""), ("你看着办", ""), ("可以", ""), ("挪吧", ""), ("没问题，按你说的办", ""), ("都处理吧，弄完说一声", ""), ("都处理吧，弄完给我 1 张截图", ""), ("都处理吧，最晚周一", ""), ("第一，都处理吧；第二，弄完告诉我", ""), ("2 先补跑，其他都处理", ""),
                           ("那两个残留文件挪走吧", ""), ("那 3 个文件都挪了吧", ""), ("旧文件收起来吧", ""), ("那两个 bak 挪走", ""), ("没在用的都清掉", ""), ("没用的文件挪走吧", ""), ("多余的文件挪走", ""), ("残留文件都挪走，12.30 之前弄完", ""), ("那两个残留文件挪走吧，card-bot 也帮我重启一下", ""),
                           ("cn.old.plist.bak 挪走", ""), ("3 挪走", "3"), ("3 挪走", ""), ("3 那个残留文件挪走吧，card-bot 也帮我重启一下", "3")):
            with self.subTest((said, nick)):
                self.assertEqual(self.ask(MOVE, said, nick=nick), "")
        for said, nick in (("重启 card-bot", ""), ("重启 1", "1"), ("处理 2", "2"), ("词卡机器人重启吧", "词卡机器人"), ("先弄词卡机器人那个", "词卡机器人"), ("词卡机器人重启吧，辛苦了", "词卡机器人"), ("1 需要重启", "1"), ("我只要 1", "1"), ("2 补跑一次吧", "2"), ("1 可以", "1"), ("1、都处理吧\n2、弄完告诉我", ""),      # 点的是别的任务，把整句指给它也不行
                           ("重启吧", "重启吧"), ("先把那个补跑一下", ""), ("词卡重启吧", "词卡"), ("推送重新加载", "推送"), ("先别动，我看看", ""), ("挪一个就行，cn.b.plist.bak", ""), ("cn.b.plist.bak 那个残留挪走", "残留"), ("把 cn.b 那个挪了", "")):
            for one in {nick, said, ""}:
                with self.subTest((said, one)):
                    self.assertIn("看不出是让你挪 cn.old.plist.bak", self.ask(MOVE, said, nick=one))
        self.assertEqual(self.ask(MOVE, "残留挪走吧，cn.shop.push 先停一下", before="残留文件 cn.old.plist.bak 可以挪走。"), "")      # 别的任务在另一小句里
        for half, said in (("1 NiumaHome 牛马之家（cn.shop.push）没跑\n2 残留文件 cn.old.plist.bak", "牛马之家补跑一下"), ("1 NiumaHome 牛马之家（cn.shop.push）没跑\n2 残留文件 cn.old.plist.bak", "牛马之家先留着"), ("1 门店推送（cn.shop.push）没跑\n2 残留文件 cn.old.plist.bak", "push 先留着"), ("- 词卡机器人（card-bot）卡住了\n- 残留文件 cn.old.plist.bak", "只弄 2")):
            with self.subTest(said):
                self.assertIn("看不出是让你挪", self.ask(MOVE, said, before=half, nick=said))
        self.assertTrue(self.run_gate({"command": f"{RESTART} && {MOVE}  # 他说：「词卡重启吧」 叫它：「词卡」"}, [agent(ASKED), human("词卡重启吧")]))      # 一条命令里带上没点到的残留
        self.assertIn("没写出 cn.old.plist.bak", self.ask(MOVE, "都处理吧", before="残留文件有 2 个，可以挪走。"))
        self.assertEqual(self.ask(MOVE, "把 cn.old.plist.bak 挪走", before="没什么要处理的。"), "")      # 他自己写了文件名的，没列过也行
        self.assertEqual(self.ask(MOVE, "残留的都挪走，先从 cn.old.plist.bak 开始", quote="残留的都挪走"), "")
        self.assertIn("看不出是让你挪", self.ask(MOVE, "词卡机器人的残留文件挪走"))
        self.assertEqual(self.ask(MOVE, "旧配置挪走吧", before="1 词卡机器人（card-bot）没跑\n7 旧配置（cn.old.plist.bak）没在用"), "")
        self.assertEqual(self.ask(MOVE, "4 挪走", nick="4", before="1 词卡机器人（card-bot）没跑\n4 词卡机器人停用后剩下一个文件，`cn.old.plist.bak` 可以挪走"), "")
        self.assertIn("里面要写着 结束进程", self.ask("killall -9", "可以", asked="要重启 card-bot 吗？", before="要重启 card-bot 吗？"))
        self.assertIn("里面要写着", self.ask(MOVE, "重启吧", asked="要重启 card-bot 吗？", before="残留文件 cn.old.plist.bak。要重启 card-bot 吗？"))
        for later, said, fine in (("第 1 条要重启，可以吗？", "可以", False), ("要重启 card-bot，可以吗？", "可以", False), ("是盯价。", "挪走吧", False), ("第 1 条好了。剩下的还处理吗？", "都处理吧", False),      # 他正在答的那份里没列这个文件，看不出说的是它
                                  ("是盯价。", "那个残留文件挪走吧", True), ("第 1 条好了。残留文件 cn.old.plist.bak 还挪吗？", "挪", True), ("要把 cn.old.plist.bak 挪走吗？", "可以", True)):
            with self.subTest((later, said)):
                self.assertEqual(self.run_gate({"command": MOVE + f"  # 他说：「{said}」"}, [agent(ASKED), human("一条一条来"), agent(later), human(said)]) == "", fine)
        (self.home / "Library/LaunchAgents/cn.old.plist.bak").write_text("")
        listed = ASKED + "\n正在用的 cn.shop.push.plist 不用动。"
        self.assertEqual(self.ask('for f in ~/Library/LaunchAgents/*.bak; do mv "$f" ~/Library/LaunchAgents.retired/; done', "都处理吧"), "")
        for command in ("mv ~/Library/LaunchAgents/cn.shop.push.plist ~/Library/LaunchAgents.retired/", "mv ~/Library/LaunchAgents/* ~/Library/LaunchAgents.retired/", "mv ~/Library/LaunchAgents ~/old",
                        "mv ~/Library/LaunchAgents/cn.old.plist.bak /tmp/", "mv ~/Library/LaunchAgents/cn.old.plist.bak ~/Library/LaunchAgents/cn.old.plist", 'mv ~/Library/LaunchAgents/cn.old.plist.bak "$B"',
                        "mv ~/shop/push.mjs ~/old/"):
            with self.subTest(command):
                self.assertTrue(self.ask(command, "都处理吧", before=listed, nick="都处理吧"))
        twin, both = MOVE.replace("cn.old.plist.bak", "cn.shop.push.plist.bak"), "1 门店推送（cn.shop.push）没加载\n2 残留文件 cn.shop.push.plist.bak"      # 残留和正在用的任务同名：点那个任务，不等于让挪它
        (self.home / "Library/LaunchAgents/cn.shop.push.plist.bak").write_text("")
        for said, nick, fine in (("1 重新加载", "1", False), ("cn.shop.push 重新加载", "", False), ("cn.shop.push 重新加载", "cn.shop.push 重新加载", False), ("2 挪走", "2", True), ("cn.shop.push.plist.bak 挪走", "", True)):
            with self.subTest((said, nick)):
                self.assertEqual(self.ask(twin, said, before=both, nick=nick) == "", fine)
        # 点的是残留那条，不能拿来挪同名的、正在用的配置
        self.assertTrue(self.ask("mv ~/Library/LaunchAgents/cn.old.plist ~/Library/LaunchAgents.retired/", "3 挪走", nick="3"))
        pair = "1 词卡机器人（card-bot）没跑\n4 残留文件：cn.old.plist.bak、cn.b.plist.bak，可以挪走"      # 一条里并着写两个文件：点那一条，两个都算；点文件名，只算那一个
        for name in ("cn.old.plist.bak", "cn.b.plist.bak"):
            (self.home / "Library/LaunchAgents" / name).write_text("")
            for said, nick, fine in (("4 挪走", "4", True), ("只挪 cn.old.plist.bak", "cn.old.plist.bak", name == "cn.old.plist.bak"), ("cn.old.plist.bak 挪走", "", name == "cn.old.plist.bak")):
                with self.subTest((name, said)):
                    self.assertEqual(self.ask(MOVE.replace("cn.old.plist.bak", name), said, before=pair, nick=nick) == "", fine)

    def test_long_talks_do_not_slow_it_down(self):
        """闸跑超时 Claude Code 就放行。任务多、答复又长又多时，挪几个残留文件要过二十几秒：每条答复都拿每个任务名找了一遍。"""
        for n in range(30):
            (self.home / f"Library/LaunchAgents/cn.job{n}.plist").write_bytes(plistlib.dumps({"Label": f"cn.job{n}", "ProgramArguments": ["/bin/echo"]}))
        long = "\n".join(f"{n} 示例{n}（cn.job{n}）没跑，要补跑一次" for n in range(1, 16)) + "\n16 残留文件 cn.old.plist.bak"
        with patch.object(gate, "says", wraps=gate.says) as looked:
            self.assertEqual(self.run_gate({"command": MOVE + "  # 他说：「都处理吧，别的我再想想」 叫它：「都处理吧」"}, [*(agent(f"{long}\n第 {n} 次") for n in range(40)), human("都处理吧，别的我再想想")]), "")
        self.assertLess(looked.call_count, 500)      # 正常是 5 次，不先筛一遍的是两千多次

    def test_never_delete(self):
        rm = "rm ~/Library/LaunchAgents/cn.old.plist.bak"
        for said in ("3 挪走", "都处理吧"):
            self.assertIn("只挪", self.ask(rm, said, nick="3"))
        self.assertEqual(self.ask(rm, "3 删掉", nick="3"), "")
        self.assertIn("没点名", self.ask(rm, "都删了吧", nick="都删了吧"))
        self.assertIn("只挪", self.ask("mv ~/Library/LaunchAgents/cn.old.plist.bak ~/.Trash/", "都处理吧"))      # 挪进废纸篓就是删

    def test_later_words_have_to_be_seen(self):
        """他点完名又说过话的：先逐句看给会话，它抄了最后那句才放行。"""
        start = [agent(ASKED), human("重启 1"), agent("好，先备份。")]
        go = lambda *more, note="": self.run_gate({"command": RESTART + "  # 他说：「重启 1」 叫它：「1」" + note}, [*start, *more])
        self.assertEqual(go(), "")
        told = go(human("算了，先别动"), agent("好。"), human("盯价的日志发我"))
        self.assertIn("「算了，先别动」、「盯价的日志发我」", told)
        self.assertIn("有没有叫停", told)
        self.assertTrue(go(human("快点"), human("算了"), note=" 后来：「快点」"))      # 只看了前一句
        self.assertEqual(go(human("快点"), human("弄完告诉我一声"), note=" 后来：「弄完告诉我一声」"), "")
        self.assertEqual(go(human("？？？"), note=" 后来：「？？？」"), "")      # 光是标点也要能抄
        self.assertIn("「算了，1 先别重启」", go(human("算了，1 先别重启"), *(human(f"第 {n} 句闲话") for n in range(9))))      # 隔了好多句也要列出来
        self.assertIn("（后面还有 104 字，回去看原话）", go(human("长" * 499 + "先别重启。")))      # 太长的截断，写明还有多少
        self.assertEqual(self.run_gate({"command": RESTART + "  # 他说：「重启 1」 叫它：「1」"}, [*start, human("先别动"), agent("停了。"), human("重启 1")]), "")      # 又点了一次名，以这次为准

    def test_config_is_copied_before_it_changes(self):
        """1.0.0 的处置手册写着「改配置之前先复制一份」，瘦身时丢了，改由闸来管。"""
        live, listed = "~/Library/LaunchAgents/cn.shop.push.plist", "1 门店推送（cn.shop.push）路径写了 ~，要改成完整路径。"
        kept, change = "~/Library/LaunchAgents.retired/20261226", f"plutil -replace WorkingDirectory -string /x {live}"
        told = lambda command: self.ask(command, "处理 1", before=listed, nick="1")
        for command in (change, f"sed -i '' 's/a/b/' {live}", f"cat /tmp/new.plist > {live}", f"cp /tmp/new.plist {live}", f"mv /tmp/new.plist {live}", f"cd ~/Library/LaunchAgents && perl -i -pe 's/a/b/' cn.shop.push.plist",
                        f"cp {live} /tmp/ && {change}", f"cp {live} ~/Library/LaunchAgents/cn.shop.push.plist.bak && {change}", f"{change} && cp {live} {kept}/", f"cp ~/shop/push.mjs {kept}/ && {change}", f"ln {live} {kept}/cn.shop.push.plist && {change}"):
            with self.subTest(command):
                self.assertIn("先备份再改", told(command))
        for command in (f"mkdir -p {kept} && cp {live} {kept}/ && {change}", f"cp -p {live} {kept}/cn.shop.push.plist.0930 && {change}", f"ditto {live} {kept}/a.plist; {change}", f"mv {live} {kept}/ && cat /tmp/new.plist > {live}", f"P={live}; R={kept}; cp \"$P\" \"$R/$(basename $P).$(date +%H%M%S)\" && plutil -replace A -string b \"$P\"",
                        f"chmod 644 {live}", "plutil -create xml1 ~/Library/LaunchAgents/cn.shop.push.new.plist"):
            with self.subTest(command):
                self.assertEqual(told(command), "")
        self.assertIn("先备份再改", self.ask(change, "可以", asked="要改 cn.shop.push 的路径吗？", before="要改 cn.shop.push 的路径吗？"))      # 只回了「可以」的也一样
        table = "sed -i '' 's/on/off/' ~/.hermes/cron/jobs.json"      # Hermes 的任务表也一样
        jobs = lambda command: self.ask(command, "处理 1", before="1 Hermes 任务表（jobs.json）里有一条坏了，要改。", nick="1")
        self.assertIn("先备份再改", jobs(table))
        self.assertEqual(jobs(f"cp ~/.hermes/cron/jobs.json {kept}/ && {table}"), "")
        ask = "要把 jobs.json 里的「示例日报·写稿」改到 11 点吗？"      # 几个任务共用一张表，写明改的是哪一个，不能反而过不去
        self.assertEqual(self.ask(f"cp ~/.hermes/cron/jobs.json {kept}/ && {table}", "可以", asked=ask, before=ask), "")
        now, folder = self.home / "Library/LaunchAgents/cn.shop.push.plist", self.home / "Library/LaunchAgents.retired/20261226"
        folder.mkdir(parents=True)
        (folder / "cn.shop.push.plist.bak").write_text("去年的")      # 今天刚挪走的残留，不是现在这份的底
        (folder / "cn.shop.push.plist-旧").mkdir()      # 文件夹更不是
        os.utime(now, (time.time() + 5, time.time() + 5))
        (folder / "cn.shop.push.plist.bak").unlink()
        self.assertIn("先备份再改", told(change))
        (folder / "cn.shop.push.plist.bak").write_text("去年的")
        os.utime(now, (time.time() - 60, time.time() - 60))
        self.assertIn("先备份再改", told(change))
        saved = folder / "cn.shop.push.plist.093000"
        saved.write_bytes(now.read_bytes())
        self.assertEqual(told(change), "")
        now.write_bytes(now.read_bytes() + b"\n")
        self.assertEqual(told(change), "")      # 改过一处了，接着改第二处，不用再拷：再拷反而盖掉最早那份
        self.assertEqual(told(f"cp {kept}/cn.shop.push.plist.093000 {live}"), "")      # 改坏了，放回去
        with patch.object(gate.time, "time", return_value=time.time() + 90000):
            self.assertIn("先备份再改", told(change))      # 昨天的不算

    def test_words_said_while_working_count(self):
        """他在 agent 干活时插进来的话，会话记录里是另一种写法。"""
        cut = lambda prompt, kind="human", **more: {"type": "attachment", "entrypoint": "claude-desktop", "attachment": {"type": "queued_command", "prompt": prompt, "origin": {"kind": kind}, **more}}
        command = {"command": RESTART + "  # 他说：「重启 1」 叫它：「1」"}
        start = [agent(ASKED), human("重启 1"), agent("好，先备份。")]
        self.assertIn("算了，先别动", self.run_gate(command, [*start, cut("算了，先别动")]))
        self.assertIn("算了，先别动", self.run_gate(command, [*start, cut([{"type": "image"}, {"type": "text", "text": "算了，先别动"}])]))
        for note in (cut("先别动", "task-notification"), cut("先别动", "peer", isMeta=True), cut("先别动", isMeta=True), {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "先别动"}, "entrypoint": "sdk-cli"},
                     {"type": "attachment", "attachment": {"type": "diagnostics", "prompt": "先别动", "origin": {"kind": "human"}}}):
            with self.subTest(note):
                self.assertEqual(self.run_gate(command, [*start, note]), "")
        self.assertEqual(self.run_gate(command, [agent(ASKED), cut("重启 1")]), "")      # 点名也可以是插进来说的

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

    def test_it_gives_up_before_the_hook_does(self):
        """钩子超时等于放行：闸自己先掐表，到点还没核对完就拦；核对完了就不再掐。"""
        self.broken = True
        self.assertLess(gate.PATIENCE, 15)
        note, slow = "  # 他说：「重启」", lambda *_: time.sleep(5)
        for name, given, stopped in (("talk", {"command": RESTART + note}, True), ("tasks", {"command": RESTART + note}, True), ("actions", {"command": RESTART + note}, True), ("actions", {"command": "launchctl list"}, False)):
            with self.subTest((name, given)), patch.object(gate, "PATIENCE", 0.05), patch.object(gate, name, slow):
                start = time.time()
                self.assertEqual("没来得及看完" in self.run_gate(given), stopped)
                self.assertLess(time.time() - start, 4)
        for log in (None, self.home):      # 核对出结果的、会话记录打不开的
            self.run_gate({"command": RESTART + note}, log=log)
            self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0, 0))

    def test_only_names_that_may_be_in_the_text_are_tried(self):
        """几百条的清单，一段话要是把每个显示名都试一遍，闸会拖到钩子超时，超时就等于放行。"""
        many = [f"{a}{b}同步" for a in "甲乙丙丁戊己" for b in "子丑寅卯辰巳"]
        listing = "\n".join(f"{n} {name}（cn.bulk.task-{n}）没跑" for n, name in enumerate(many, 2)) + "\n1 盯价（price-watch）没跑"
        seen = gate.Seen([listing], frozenset({"cn.a.price-watch", "price-watch"}), [frozenset({f"cn.bulk.task-{n}", f"task-{n}"}) for n in range(2, 38)], "启停任务")
        self.assertLessEqual({*many}, {*seen.beside})      # 名字都认得
        self.assertEqual([one for one, _ in seen.names("要重启盯价，可以吗？")], ["盯价"])

    def test_which_records_are_his(self):
        """一条条看会话记录里哪些算他说的话；缺字段、写法怪的记录不能把闸弄崩。"""
        his = lambda record: gate.his_words(record)
        for name, record in {"子 agent 的": human("重启", isSidechain=True), "系统插的": human("重启", isMeta=True), "压缩摘要": human("重启", isCompactSummary=True), "只在记录里的": human("重启", isVisibleInTranscriptOnly=True),
                             "没正文": {"type": "user", "origin": {"kind": "human"}}, "正文是空": human(None), "来源不是字典": human("重启", origin="human"), "驿窗没带话": human("重启", origin={"kind": "plugin", "name": "agent-hud"}),
                             "驿窗带的是空话": human("重启", origin={"kind": "plugin", "name": "agent-hud"}, pluginPrompt={"text": None}), "别的插件": human("重启", origin={"kind": "plugin", "name": "别的"}, pluginPrompt={"text": "重启"}),
                             "不是插件却叫这个名": human("重启", origin={"kind": "peer", "name": "agent-hud"}, pluginPrompt={"text": "重启"}), "派单一": {"type": "user", "entrypoint": "sdk-cli", "message": {"content": "重启"}},
                             "派单二": {"type": "user", "turnOrigin": "sdk", "message": {"content": "重启"}}}.items():
            with self.subTest(name):
                self.assertEqual(his(record), "")
        self.assertEqual(his(human(["散着的字", {"type": "image", "text": "图里的"}, {"type": "text", "text": "重启"}, {"type": "text"}])), "重启\n".strip())
        log = self.home / "talk.jsonl"
        records = [{"type": "progress", "content": "x"}, {"type": "user", "message": {"content": [{"type": "tool_result", "content": "几百 MB 的大头"}]}}, {"type": "system", "userType": "user", "message": {"content": "重启"}}, {"type": "assistant"}, {"type": "assistant", "message": {"content": None}}, {"type": "assistant", "message": {"content": ["散着的字", {"type": "thinking", "text": "user"}, {"type": "text", "text": "好"}]}},
                   {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "没写来源"}}, {"type": "user", "toolUseResult": ["不是字典"], "message": {"content": [{"type": "tool_result"}]}}, {"type": "user", "toolUseResult": {"answers": "不是字典"}, "message": {"content": "甲"}},
                   {"type": "user", "toolUseResult": {"answers": {"哪几个？": ["一", "二"]}, "questions": ["怪的", {"question": "哪几个？", "options": ["一号"]}, {"question": "别的？", "options": ["二号"]}]}}, {"type": "user", "toolUseResult": {"answers": {"没题目？": "三"}}}]
        log.write_text("\n".join(json.dumps(one, ensure_ascii=False) for one in records), encoding="utf-8")
        with patch.object(gate.json, "loads", wraps=json.loads) as parsed:
            said = gate.talk(log)
        self.assertEqual(parsed.call_count, len(records) - 3)      # 头两条和那条没答案的工具输出，不解析
        self.assertEqual([(who, text, asked.replace(" ", "")) for who, text, asked, _ in said],
                         [(False, "好", ""), (True, "甲", ""), (True, "一，二", '哪几个？\n[{"question":"哪几个？","options":["一号"]}]'), (True, "三", "没题目？\n[]")])

    def test_what_the_hook_is_given(self):
        """钩子收到的字段缺了、换了写法，不能崩：崩了 Claude Code 就放行。"""
        self.assertEqual(self.run_gate(None), "")
        self.assertIn("没点名是 push.mjs", self.run_gate({"command": "node push.mjs  # 他说：「重启」"}, [human("重启")], cwd=str(self.home / "shop")))
        self.assertIn("没点名是 push.mjs", self.run_gate({"command": "node shop/push.mjs  # 他说：「重启」"}, [human("重启")], cwd=None))      # 没给目录的，当在家目录
        self.assertEqual(self.run_gate({"command": RESTART, "description": "他说：「重启 card-bot」"}, [human("重启 card-bot")]), "")      # 注释写在说明栏里也认

    def test_chinese_numbers(self):
        self.assertEqual([gate.digits(f"第{one}条") for one in ("一", "九", "十", "十二", "二十", "二十三")], ["第1条", "第9条", "第10条", "第12条", "第20条", "第23条"])

    def test_config_edits_go_through_the_command_line(self):
        self.assertIn("命令行", self.run_gate({"file_path": str(self.home / "Library/LaunchAgents/cn.x.plist")}))
        self.assertIn("命令行", self.run_gate({"file_path": str(self.home / "shop/push.mjs")}))
        self.assertIn("命令行", self.run_gate({"file_path": str(self.home / ".hermes/cron/jobs.json")}))
        self.assertEqual(self.run_gate({"file_path": str(self.home / "notes.md")}), "")

    def test_broken_record_stops_changes_only(self):
        self.broken = True
        note = "  # 他说：「重启 1」"
        for command in (RESTART, "mv ~/Library/LaunchAgents/cn.x.plist /tmp/", "rm ~/Library/LaunchAgents/cn.x.plist", "plutil -replace A -string b ~/Library/LaunchAgents/cn.x.plist", "crontab /tmp/x", "crontab -r",
                        "hermes cron pause c02", "node ~/shop/push.mjs", "cd ~/shop && npm install"):
            with self.subTest(command):
                self.assertIn("核对不了", self.run_gate({"command": command + note}, flags=(), log="/没有/这个"))
        self.assertIn("核对不了他点没点头（IsADirectoryError）", self.run_gate({"command": RESTART + note}, log=self.home))      # 理由写明是哪种错，别的错不能说成会话太长
        self.assertEqual(self.run_gate({"command": "crontab -l"}, flags=(), log="/没有/这个"), "")

    def test_ordinary_commands_do_not_load_the_checkup_script(self):
        """每条命令都过这道闸。导入 checkup.py 要零点几秒，没提到登记过的文件就别导。"""
        (self.home / "Library/LaunchAgents/cn.quiet.plist").write_bytes(plistlib.dumps({"Label": "cn.quiet", "Program": "/bin/date", "StandardOutPath": "/dev/null", "StandardErrorPath": str(self.home / "shop/server.log")}))
        with patch.dict(sys.modules):
            sys.modules.pop("checkup", None)
            for command in ("ls 2>/dev/null", "git status > /tmp/log", "rm /tmp/x.log", "cp a.md out && npm run build"):
                gate.actions(command, "/tmp", self.home)
            self.assertNotIn("checkup", sys.modules)
            gate.actions("rm ~/shop/push.mjs", "/tmp", self.home)
            self.assertIn("checkup", sys.modules)

    def test_missing_checkup_script_is_not_silence(self):
        """认脚本要用 checkup.py。它导入不了时不能变成「什么脚本都不认」，要改走照字面认的退路。"""
        self.broken = True
        with patch.dict(sys.modules, {"checkup": None}):
            self.assertIn("核对不了", self.run_gate({"command": "launchctl bootstrap gui/501 ~/Library/LaunchAgents/cn.shop.push.plist"}))
            self.assertEqual(self.run_gate({"command": "cat ~/Library/LaunchAgents/cn.shop.push.plist"}), "")
            self.assertIn("核对不了", self.run_gate({"file_path": str(self.home / "Library/LaunchAgents/cn.shop.push.plist")}))      # 直接改文件的也一样

    def test_unreadable_command_falls_back_to_patterns(self):
        """连命令都没看懂时，照字面认：像动手的拦，别的放，免得把只读检查也卡死。"""
        self.broken = True
        with patch.object(gate, "actions", side_effect=RecursionError):
            for command, stopped in ((RESTART, True), ("kill 5", True), ("pkill -f x", True), ("killall x", True), ("crontab /tmp/x", True), ("crontab -r", True), ("hermes cron pause c02", True),
                                     ("echo x > ~/Library/LaunchAgents/cn.x.plist", True), ("cd /tmp && mv a.plist ~/Library/LaunchAgents/", True), ("plutil -replace A -string b ~/Library/LaunchAgents/cn.x.plist", True),
                                     ("crontab -l", False), ("launchctl list", False), ("launchctl print gui/501/cn.x", False), ("ls ~/Library/LaunchAgents", False), ("cat ~/Library/LaunchAgents/cn.x.plist", False), ("ls", False)):
                with self.subTest(command):
                    self.assertEqual("核对不了" in self.run_gate({"command": command}), stopped)


if __name__ == "__main__":
    unittest.main()
