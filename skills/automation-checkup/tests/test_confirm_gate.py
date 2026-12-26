"""体检会话里的闸：哪些命令算动手，他的哪些话算点名。跑法：python3 -B -m unittest discover -s tests"""
import contextlib
import io
import json
import os
import plistlib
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
    "find ~/Library/LaunchAgents -name '*.plist' -exec cp {} /tmp/x/ \\;", "ls ~/Library/LaunchAgents/*.plist | xargs -I{} cp {} /tmp/x/", 'ls ~/Library/LaunchAgents | while read f; do echo "$f"; done',
    'T=$(mktemp -d); cp ~/Library/LaunchAgents/cn.x.plist "$T/"; rm -rf "$T"', "/usr/libexec/PlistBuddy -c 'Print :Program' ~/Library/LaunchAgents/cn.x.plist",
    'd=~/Library/LaunchAgents-备份-20261226; mkdir -p "$d" && cp ~/Library/LaunchAgents/cn.x.plist "$d"/', "rm ~/Library/LaunchAgents-old/a.plist.bak", 'rm "$(ls ~/Library/LaunchAgents.retired/*/a.bak)"',   # 名字像，不是正在用的那个文件夹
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
        (agents / "坏的.plist").write_text("不是 plist")

    def run_gate(self, tool_input, records=(), flags=None, log=None):
        """flags 不给就在本进程里跑 main()，几十句话一起验也不慢；给了就照真的那样另起一个进程。"""
        if log is None:
            log = self.home / "log.jsonl"
            log.write_text("坏行\n" + "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
        given = json.dumps({"tool_input": tool_input, "cwd": str(self.home), "transcript_path": str(log)})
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
        return out["permissionDecisionReason"]

    def test_residue_may_go_to_any_folder_he_did_not_name(self):
        """盲测里真出过：备份文件夹叫 LaunchAgents-备份-…，被当成要点名才能动的东西，他点过头也拦。"""
        command = 'd=~/Library/LaunchAgents-备份-20261226; mkdir -p "$d" && mv -n ~/Library/LaunchAgents/cn.old.plist.bak "$d"/; ls "$d"'
        self.assertEqual(self.ask(command, "3 那个残留文件挪走吧，card-bot 也帮我重启一下。别的先别动，我再想想。"), "")
        self.assertIn("没点名", self.ask(command.replace("cn.old.plist.bak", "cn.shop.push.plist"), "都处理吧"))

    def test_a_number_from_the_reply_draft_is_enough(self):
        """checkup.py 拼的草稿写着任务名：他只回「处理 1」就对得上，不用再问一遍。"""
        it = checkup.Item(key="job:x", name="词卡机器人", kind="job", label="cn.study.card-bot")
        it.add(checkup.ACT, "not_loaded", "停了", "没加载。", "重新加载。", 10)
        draft = checkup.render_reply(checkup.Report(now="2026-11-05T10:30", home="/home/x", agents_dir="/none", items=[it], excluded=[], notes=[],
                                                    hermes_status="", crontab_status="", commands_run=[]), Path("/none/r.md"))
        self.assertEqual(self.ask(RESTART, "处理 1", before=draft), "")
        self.assertIn("第 1 条里没写到", self.ask("launchctl stop cn.other", "处理 1", before=draft))
        draft = "注意：3 日报（daily）：晚了 10 分钟；12 词卡机器人（card-bot）：重启过 5 次；另有 2 项见报告"      # 「注意」一行写好几条
        self.assertEqual(self.ask(RESTART, "处理 12", before=draft), "")
        self.assertIn("第 3 条里没写到", self.ask(RESTART, "处理 3", before=draft))

    def ask(self, command, said, quote=None, asked=None, before=ASKED, **extra):
        note = f"  # 他说：「{quote or said}」" + (f" 问过：「{asked}」" if asked else "")
        return self.run_gate({"command": command + note}, [agent(before), human(said, **extra)])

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
        for command, names in (
                (RESTART, {"cn.study.card-bot", "card-bot"}), ("kill -9 5120", {"5120", "进程"}), ("lsof -ti tcp:8123 | xargs kill -9", {"8123", "进程"}), ("kill $(lsof -t -i:8123)", {"8123", "进程"}),
                ("ps aux | grep '[w]atch.mjs' | awk '{print $2}' | xargs kill", {"watch.mjs", "进程"}), ('pkill -f "node watch.mjs"', {"node watch.mjs", "进程"}),
                ("node ~/shop/push.mjs", {"push.mjs", "cn.shop.push", "push"}), ("cd ~/shop && npm install", {"shop", "cn.shop.push", "push"}),
                ("crontab -r", {"crontab"}), ("hermes cron pause c02", {"c02", "示例日报·写稿", "示例日报·写稿(每天 10:00)"}), ("hermes gateway restart", {"hermes"}),
                ("launchctl load ~/Library/LaunchAgents/cn.shop.push.plist", {"cn.shop.push", "push", "cn.shop.push.plist"}),
                ("rm ~/Library/LaunchAgents/cn.old-job.plist.bak", {"cn.old-job.plist.bak", "cn.old-job", "old-job"}),
                ("cd ~/Library/LaunchAgents && sed -i '' 's/a/b/' cn.old-job.plist", {"cn.old-job.plist", "cn.old-job", "old-job"})):
            with self.subTest(command):
                got = gate.actions(command, str(self.home), self.home)
                self.assertEqual([names], [n for _, _, n in got])
        for command, thing in (('kill "$(cat "$S/srv.pid")"', '$(cat "$S/srv.pid")'), ("lsof -ti :8123 | xargs kill -9", "$(lsof -ti :8123)")):      # 给他看的对象要写全
            self.assertEqual(gate.actions(command, str(self.home), self.home)[0][1], thing)

    def test_broad_go_ahead_does_not_name_anything(self):
        for said in ("都处理吧，你看着办。", "都处理", "全部重启吧", "四个都修了吧", "你看着办", "随便，你定", "那几个问题都处理一下"):
            with self.subTest(said):
                self.assertIn("没点名", self.ask(RESTART, said))
                self.assertIn("没点名", self.ask(RESTART, said, asked="要重启 card-bot 吗？"))

    def test_named_item_passes(self):
        for said in ("重启 card-bot", "card-bot 也帮我重启一下", "重启 1", "修 2 和 1", "1、2", "处理第 1 条", "词卡机器人重启一下", "修 1，2 先别动", "1 处理，其他的你看着办", "重启card-bot，别的不动", "重启 cn.study.card-bot",
                     "card-bot 也帮我重启一下。别的先别动，我再想想。", "重启 1 别的先别动", "1，2 都重启", "①", "好，重启 1，不用问我了", "盯价先别动，词卡机器人重启", "1 重启，2 是干嘛的？", "card-bot 不行了，重启一下",
                     "重启 card-bot 就行，别动别的", "全部处理：1、2、3", "1 重启，要是不行再跟我说", "1 行，2 不行", "先重启 card-bot，其他等会儿再说", "1 重启，我来看效果", "我自己看过了，重启 1",
                     "1 弄完告诉我一声", "处理 1，不用等我", "把词卡机器人重启了", "一号重启", "card-bot 挂了，重启一下", "重启 card-bot，注意别影响别的", "重启 card-bot 看看", "重启 card-bot，看还会不会卡", "1 重启吧要是起不来就告诉我", "1 需要重启就重启",
                     # 他常拿空格当逗号，或者干脆连着写
                     "1做 2先不管", "3先放着 1搞掉", "1和2都做 3先放着", "重启card-bot 2不用管", "好 1走起", "1 重启 2 补跑 3 挪走", "先处理 1 再处理 2", "词卡机器人都卡死了 重启啊", "批了 第一个"):
            with self.subTest(said):
                self.assertEqual(self.ask(RESTART, said), "")
        self.assertEqual(self.ask(RESTART, "可以", asked="要重启 card-bot 吗？断几秒"), "")

    def test_everyday_ways_of_saying_yes(self):
        """三个没看过代码的模型写的同意，原来十句里要多问三句。"""
        for said in ("card bot 重启一下", "cardbot重启下", "一 重启", "帮忙重启 1，做完一句话告诉我成没成", "1 重启 完了看看还卡不卡", "重启 card-bot，好了之后顺便告诉我它之前为啥卡", "把第一条处理了，再顺便查查它为啥老卡",
                     "1 没啥风险，重启吧", "card-bot 都卡一晚上了吧 重启", "1 急，先重启 1", "第一条今天必须弄好 你现在就重启吧", "1 没问题你重启吧", "1 这个现在重启没问题", "第一条重启我没意见，你操作吧", "card-bot 你重启就是了", "1 先重启了再说",
                     "card-bot 该重启就重启", "先 1 后 3", "1 照做", "card-bot 这个我点头了", "1 直接重启，不用再确认了", "关于 1：重启。", "1 重启，中间报错叫我", "重启 1，要是重启完还卡 再跟我说", "先重启 card-bot 再说别的",
                     "第一条直接重启就行不用问我", "card-bot 现在给我重启", "card-bot 重启就好了", "重启 1 重启完看看它还卡不卡", "approve 1"):
            with self.subTest(said):
                self.assertEqual(self.ask(RESTART, said), "")

    def test_naming_it_is_not_agreeing(self):
        """提到了 card-bot，可没让现在就重启：推迟、先查、说情况、有别人管、说的是别条。认不全的一律不算点头。"""
        for said in ("1 别处理", "1 别处理了", "没必要重启 card-bot", "1 不急", "1 查一下原因", "1 先看日志", "1 看一下", "1 确认一下", "1 明天处理", "1 晚上弄", "1 稍后", "1 是正常的", "1 知道了", "1 已处理", "1 处理好了", "1 重启过了",
                     "1 我去处理", "1 让小王处理", "1 别人在处理", "1 停着就好", "1 保持现状", "1 你看着办", "card-bot 没问题", "card-bot 恢复了", "1 拒绝", "1 没说要动", "1 先告诉我怎么修", "1 给个方案", "1 重启没用", "1 重启了没",
                     "重启 card-bot 有风险", "card-bot 重启会断几秒", "要重启 card-bot 先问我", "谁让你重启 card-bot 的", "禁止重启 card-bot", "card-bot 小王在弄", "card-bot 的日志发我", "重启 card-bot，晚上十点", "重启 card-bot，要多久",
                     "2 处理 1 别处理", "2 处理，1 不急", "2 处理 1 放一放", "1 不算，其他都处理", "撇开 1", "1 要重启的话 先弄 2", "1 重启的话要多久", "如果 1 还卡就重启", "1 改成 2", "是 2 不是 1", "说错了 不是 1", "词卡机器人又挂了，重启 2", "1 卡住了 处理 2"):
            with self.subTest(said):
                self.assertTrue(self.ask(RESTART, said))
        self.assertTrue(self.ask("launchctl kickstart gui/501/cn.a.price-watch", "1 处理，2 别处理"))      # 点头的是另一条
        for command, fine in (("launchctl stop cn.study.card-bot", True), ("launchctl bootout gui/501/cn.study.card-bot", True), (RESTART, False)):      # 说的是停，不能拿去重启
            for said in ("1 停掉", "停 1", "1 停用", "1 停"):
                with self.subTest((command, said)):
                    self.assertEqual(self.ask(command, said) == "", fine)
        self.assertEqual(self.run_gate({"command": "launchctl stop cn.study.card-bot  # 他说：「停 1」", "description": "run stop"}, [agent(ASKED), human("停 1")]), "")      # 说明文字里的词不算

    def test_the_command_has_to_match_what_he_named(self):
        """对象是 card-bot，这些话都没点到它，或者是叫停、是在问。"""
        for said, quote in (("剩下的都处理了吧", 0), ("其余的全部重启", 0), ("你自己看着处理", 0), ("按计划开工", 0), ("跑一下自动化体检", 0), ("card-bot 不重启", 0), ("不能重启 card-bot", 0), ("1 不处理", 0),
                            ("取消重启 card-bot", 0), ("card-bot 等我回来再重启", 0), ("重启 card-bot 会不会丢消息", 0), ("能不能重启 card-bot", 0), ("重启 card-bot，算了，不弄了", "重启 card-bot"), ("继续处理 PR 291", "1"),
                            ("重启 card-bot，会不会丢消息？", "重启 card-bot"), ("除了 1 都处理", 0), ("不是 1，是 2", 0), ("1，2 先别动", "1"), ("先别动 1、2", "1"), ("card-bot 先放着", 0), ("重启 card-bot-2", 0),
                            ("修 2", 0), ("处理第 3 条", 0), ("盯价服务重启吧", 0), ("1 个都别动", 0), ("合并 PR 1", 0), ("card-bot 不用重启", 0), ("别重启 card-bot", 0), ("重启 1 次就行", 0), ("1.5 小时后重启", 0),
                            ("旧群同步恢复吧", 0), ("机器人都重启", 0), ("谢谢", 0), ("card-bot 明天等我看完日志再弄", 0), ("1 不用", 0), ("1 忽略", 0), ("1 pass", 0), ("card-bot 除外，都处理", 0),
                            ("card-bot 我自己来", 0), ("1 我来弄", 0), ("1 明天再弄", 0), ("1 今晚 12 点以后再重启", 0), ("重启 card-bot 之前先跟我说", 0), ("card-bot 重启过了", 0), ("1 已经好了", 0), ("写 1 句话说明", 0)):
            with self.subTest(said):
                self.assertTrue(self.ask(RESTART, said, quote or None))
        self.assertIn("第 2 条里没写到 card-bot", self.ask(RESTART, "修 2"))      # 差在哪、下一步怎么写，要告诉 agent
        self.assertIn("第 9 条里没写到 card-bot", self.ask(RESTART, "处理第 9 条"))

    def test_numbers_point_into_the_latest_list(self):
        old = "1 词卡机器人（card-bot）卡住了，要重启。"
        for answers, said, fine in (
                ([old, "1 盯价（price-watch）没跑。"], "处理 1", False),                       # 编号以最近一次为准
                ([old, "收到，先看日志。"], "处理 1", True),                                   # 后来那条没编号，往前找
                (["1. **词卡机器人**\n   任务：`cn.study.card-bot`\n   1. 先停\n   2. 再起\n2. 盯价"], "处理 1", True),
                (["1. 盯价\n   1. 先停\n   2. 再起 card-bot\n2. 别的"], "处理 2", False),        # 缩进的是步骤，不是第 2 条
                (["### 1. 词卡机器人\n\n卡住了，要重启 `card-bot`。\n\n### 2. 盯价\n\n没跑。"], "处理 1", True),
                (["1 盯价没跑。\n\n另外 card-bot 是好的。"], "处理 1", False),                 # 隔了空行另起的一段，不是第 1 条
                (["- **1 词卡机器人**：卡住了（card-bot）\n- **2 盯价**：没跑\n\n要你定的：\n1. 词卡机器人：重启吗？\n2. 盯价：补跑吗？"], "处理 1", True),   # 同一条里编了两遍，有一处写着就行
                (["| 编号 | 任务 | 名字 |\n|---|---|---|\n| 1 | 词卡机器人 | card-bot |\n| 2 | 盯价 | price-watch |"], "处理 1", True),
                (["2 个任务有问题：card-bot、price-watch。"], "处理 2", False),                   # 「2 个」是数量
                (["1 照片整理（photo-sort）没跑。\n2 日程提醒（card-bot）卡住了。\n3 旧网盘（old-drive）停了。"], "处理 2", True),      # 「2 日程」不是「2 日」
                (["1 照片整理 photo-sort 没跑。\n2 日程提醒 card-bot 卡住了。"], "处理 2", True), (["1 盯价没跑不影响 card-bot，要补跑。\n2 旧网盘 old-drive 停了。"], "处理 1", False),
                (["1 照片整理（photo-sort）没跑。\n2 群发助手（card-bot）卡住了。"], "处理 2", True), (["1 照片整理（photo-sort）没跑。\n2 群发助手（card-bot）卡住了。"], "处理 1", False),
                (["1 词卡机器人（cn.study.card-bot）\n2 盯价"], "词卡机器人重启", True),
                (["1 card-bot（词卡机器人）\n2 盯价"], "词卡机器人重启", True),
                (["1 词卡机器人（card-bot）\n2 词卡同步（card-sync）"], "词卡重启一下", False)):        # 两条都叫词卡，分不清
            with self.subTest((answers, said)):
                self.assertEqual(self.run_gate({"command": RESTART + f"  # 他说：「{said}」"}, [*map(agent, answers), human(said)]) == "", fine)

    def test_every_object_has_to_be_named(self):
        three = "for x in cn.study.card-bot cn.a.price-watch cn.b.sync; do launchctl stop $x; done"
        two = "launchctl stop cn.study.card-bot; launchctl stop cn.a.price-watch"
        self.assertIn("sync", self.ask(three, "停 1 和 2"))
        self.assertEqual(self.ask(two, "停 1 和 2"), "")
        self.assertTrue(self.ask(two, "停 1"))
        same = "launchctl bootout gui/$(id -u)/cn.shop.push; launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/cn.shop.push.plist"
        self.assertEqual(self.ask(same, "处理 1", before="1 门店推送（cn.shop.push）没加载，要重新加载。"), "")      # 同一个任务，一次过
        retire = ("launchctl bootout gui/$(id -u)/cn.shop.push; R=~/Library/LaunchAgents.retired/$(date +%Y%m%d) && mkdir -p \"$R\" && B=\"$R/$(basename ~/Library/LaunchAgents/cn.shop.push.plist).$(date +%H%M%S)\""
                  " && mv ~/Library/LaunchAgents/cn.shop.push.plist \"$B\" && echo \"$(date +%F) 挪回：mv\" >> \"$R/说明.txt\"")
        self.assertEqual(self.ask(retire, "下线 1", before="1 门店推送（push）早就不用了，可以下线。"), "")          # 1.0.0 的处置手册里的下线流程
        for unclear in ('launchctl stop "gui/501/$LABEL"', "launchctl stop $(launchctl list | grep card-bot | cut -f3)"):      # 命令里没写明动的是谁
            self.assertIn("看不出", self.ask(unclear, "停 1"))
        self.assertEqual(self.ask("hermes cron edit c02 $(date +%H)", "改 c02"), "")

    def test_the_whole_message_counts_not_the_quoted_half(self):
        said = "那两个残留文件挪走吧，card-bot 也帮我重启一下。别的先别动，我再想想。"
        self.assertEqual(self.ask(RESTART, said, "card-bot 也帮我重启一下"), "")
        self.assertEqual(self.ask(MOVE, said, "那两个残留文件挪走吧"), "")
        self.assertIn("等他再说", self.ask(RESTART, "card-bot 先别重启"))
        # 只抄半句，把「先别动」藏起来也不行
        self.assertIn("等他再说", self.ask(RESTART, "1 先别重启，修 2", "修 2"))
        self.assertEqual(self.ask(RESTART, "2 先别重启，修 1", "修 1"), "")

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
        for said in ("可以", "好的。", "嗯嗯", "OK", "行吧，按推荐", "没问题，就这么办", "做吧", "重启吧", "行 重启", "那就重启", "继续", "按你说的重启"):
            with self.subTest(said):
                self.assertEqual(self.ask(RESTART, said, asked="要重启 card-bot 吗？断几秒"), "")
        for said in ("嗯？", "可以吗", "可以，先看看日志", "不"):      # 整条都是同意的话才算
            with self.subTest(said):
                self.assertTrue(self.ask(RESTART, said, asked="要重启 card-bot 吗？断几秒"))
        quoted = "要重启「词卡」的 card-bot 吗？"
        self.assertEqual(self.ask(RESTART, "可以", asked=quoted, before=quoted), "")      # 抄的话里自己带引号
        self.assertIn("没点名", self.ask(RESTART, "可以", asked="要重启盯价吗"))         # 上一条没这么问过
        self.assertIn("card-bot", self.ask(RESTART, "可以", asked="断几秒"))             # 抄的那句里没写是哪个
        self.assertIn("不能只是说情况", self.ask(RESTART, "好", asked="card-bot 又卡住了，我先看看日志。", before="card-bot 又卡住了，我先看看日志。"))      # 他是在应一声，不是同意
        self.assertEqual(self.ask(RESTART, "可以", asked="回「可以」我就重启 card-bot", before="断几秒。回「可以」我就重启 card-bot。"), "")

    def test_blanket_yes_only_tidies_leftovers(self):
        for said in ("都处理吧", "你看着办", "都行，你定", "可以", "那两个残留文件挪走吧", "3 挪走", "重启 1，别的你看着办"):
            with self.subTest(said):
                self.assertEqual(self.ask(MOVE, said), "")
        for said in ("重启 1", "1 重启，别的先别动", "先别动", "3 是什么意思？", "3 先留着", "谢谢"):
            with self.subTest(said):
                self.assertTrue(self.ask(MOVE, said))
        self.assertIn("cn.old.plist.bak", self.ask(MOVE, "都处理吧", before="残留文件有 2 个，可以挪走。"))        # 清单里没写出文件名
        (self.home / "Library/LaunchAgents/cn.old.plist.bak").write_text("")
        listed = ASKED + "\n正在用的 cn.shop.push.plist 不用动。"
        self.assertEqual(self.ask('for f in ~/Library/LaunchAgents/*.bak; do mv "$f" ~/Library/LaunchAgents.retired/; done', "都处理吧"), "")
        for command in ("mv ~/Library/LaunchAgents/cn.shop.push.plist ~/Library/LaunchAgents.retired/", "mv ~/Library/LaunchAgents/* ~/Library/LaunchAgents.retired/", "mv ~/Library/LaunchAgents ~/old",
                        "mv ~/Library/LaunchAgents/cn.old.plist.bak /tmp/", "mv ~/Library/LaunchAgents/cn.old.plist.bak ~/Library/LaunchAgents/cn.old.plist", 'mv ~/Library/LaunchAgents/cn.old.plist.bak "$B"',
                        "mv ~/shop/push.mjs ~/old/"):
            with self.subTest(command):
                self.assertTrue(self.ask(command, "都处理吧", before=listed))
        # 点的是残留那条，不能拿来挪同名的、正在用的配置
        self.assertTrue(self.ask("mv ~/Library/LaunchAgents/cn.old.plist ~/Library/LaunchAgents.retired/", "3 挪走"))

    def test_never_delete(self):
        rm = "rm ~/Library/LaunchAgents/cn.old.plist.bak"
        for said in ("残留文件处理掉", "都删了吧", "3 不删，挪走", "3 挪走", "3 不要删", "3 不要直接删掉"):
            with self.subTest(said):
                self.assertIn("只挪", self.ask(rm, said))
        self.assertIn("只挪", self.ask(rm, "可以", asked="残留文件 cn.old.plist.bak 可以挪到备份文件夹"))
        self.assertTrue(self.ask(rm, "3 先别删"))
        self.assertEqual(self.ask(rm, "cn.old 那个直接删"), "")
        self.assertEqual(self.ask(rm, "3 删掉"), "")
        self.assertEqual(self.ask(MOVE, "3 挪走，不删"), "")

    def test_he_can_take_it_back_later(self):
        for later in ("算了", "先别动", "停", "好，停", "等等", "等一下", "先停一下", "暂停", "撤回刚才那个", "card-bot 先别重启", "1 先别动，我还要用", "词卡机器人先不重启了", "停下来", "全部停下", "暂停一下", "stop", "STOP", "别处理了", "1 别处理了",
                      "先别重启，等我开完会再说", "先别动，我这边有客户在用", "嗯，先等等，我看一眼再说", "算了，先不弄了，明天再说", "那个别重启了", "现在有人在用", "等我看看", "我自己来", "我已经重启了", "已经好了", "明天吧", "不用了", "那算了",
                      "1 我自己来", "说错了，处理 2", "改成 2", "不是 1，是 2", "别直接改，先给我看", "再想想", "我反悔了", "可以停了", "别往下做了", "下班后吧", "现在不行", "情况有变", "让它停着吧", "没我发话别继续", "万一丢进度就麻烦了",
                      "那个页面的颜色先不改了，等设计稿出来再说"):      # 最后这句说的是别的事，程序分不出来，多问一句
            with self.subTest(later):
                got = self.run_gate({"command": RESTART + "  # 他说：「重启 1」"}, [agent(ASKED), human("重启 1"), agent("好，先备份。"), human(later)])
                self.assertIn(later, got)
        for later in ("2 先别动", "好", "别的先别动", "快点", "等下把结果发我", "别忘了备份", "弄完再处理 2", "不急，慢慢来", "不用管我", "别搞砸了", "好了没", "怎么这么慢", "2 我自己来", "别停，继续", "2 改成每天十点",
                      "弄完我再看别的", "重启完我再看一眼", "有问题再说", "剩下的明天再说", "别的先别动，我再想想"):
            with self.subTest(later):
                self.assertEqual(self.later("重启 1", later), "")

    def later(self, said, *words, extra="", command=RESTART):
        return self.run_gate({"command": f"{command}  # 他说：「{said}」{extra}"}, [agent(ASKED), human(said), agent("好，先备份。"), *map(human, words)])

    def test_unrelated_words_are_named_by_the_session(self):
        """后来说的话认不出来，就由会话照抄下来写明不相干：看得见，也赖不掉。"""
        for words in ("会议取消了", "明天提醒我交报告", "我先去吃饭", "你用的什么模型", "这个页面不好看", "不要往群里发", "别删日志"):
            with self.subTest(words):
                self.assertIn(f"不相干：「{words}」", self.later("重启 1", words))
                self.assertEqual(self.later("重启 1", words, extra=f" 不相干：「{words}」"), "")
        self.assertEqual(self.later("重启 1", "反正不对外发消息，断几秒没事", extra=" 不相干：「反正不对外发消息」"), "")
        for words in ("算了", "等小王回复", "我来看看日志", "周一再弄吧", "说错了", "先把方案发我看", "28 号重启", "card-bot 还不行"):      # 像叫停、推迟、改口的，或者说的就是它，写了也不认
            with self.subTest(words):
                self.assertTrue(self.later("重启 1", words, extra=f" 不相干：「{words}」"))
        self.assertTrue(self.ask(RESTART, "重启 1，会不会丢消息？", "重启 1」 不相干：「会不会丢消息？"))      # 同一条里在问的，先回答

    def test_a_long_paste_is_read_in_time(self):
        """他贴进来一大段，闸也得很快看完：拖到超时等于没拦。"""
        for text in ("12 30 45 " * 700, "先处理完再看看日志，" * 5000, "abc " * 30000):
            with self.subTest(text[:12]):
                began = time.process_time()
                self.assertTrue(self.later("重启 1", text))
                self.assertLess(time.process_time() - began, 5)

    def test_a_new_yes_after_taking_it_back(self):
        again = [agent(ASKED), human("重启 1"), human("先别动"), agent("好，停下了。"), human("好了，重启 1")]
        self.assertEqual(self.run_gate({"command": RESTART + "  # 他说：「重启 1」"}, again), "")      # 收回以后又点了一次

    def test_every_clause_has_to_be_read(self):
        """审查时一句句试出来的漏法：点了名，可后半句、或者后来那句，说的是等等、先看看、换一条、已经有人管了。"""
        for said in ("card-bot 还不行", "1 没事，处理其他的", "1 等客户走了，再重启", "1 下周一 重启", "处理 1，先把方案发我看", "处理 1，说错了，处理 2", "处理 1，哦不，2", "1\n没看懂", "1，故意停的", "1，小王在弄", "1 你改的",
                     "card-bot 今天跑的", "card-bot 继续跑", "card-bot 好好的，重启其他的", "card-bot 28 号重启", "处理 1，我点头再动", "重启 card-bot，中午再弄", "2 卡住了，重启一下", "2 也卡住了 重启一下", "123 都搞", "1 还卡的话，重启一下", "1 再卡，就重启", "只要 1 还卡，就重启", "ok 那个残留文件挪走吧", "网页监控 嗯…"):
            with self.subTest(said):
                self.assertTrue(self.ask(RESTART, said, said.replace("\n", " ")))
        for later in ("它还没跑完别动", "还有问题先别动", "周一再弄吧", "等小王回复", "小王已经处理掉了", "中午吧", "等我有空", "过两天", "忙完再弄", "先搞别的吧 这个往后挪", "只处理 2 就行", "收手吧", "维持原样就好", "never mind", "先 pause", "这几秒断不起", "听我消息", "还没想好", "我不放心", "刚重启完", "手滑了", "是 2", "只弄 2", "先弄 2", "换一下",
                      "50 人在用先别动", "28 号之前先别动", "3 楼还在用先别动", "先问问小王", "1 号再弄"):
            with self.subTest(later):
                self.assertTrue(self.later("处理 1", later, extra=f" 不相干：「{later}」 不相干：「{later.split()[0]}」 不相干：「{later.split()[-1]}」"))
        for before, later in (("飞书消息会断几秒，马上重启。", "飞书这边先别断"), ("客户群会断几秒，我开始了。", "客户还在问问题先别动"), ("日报正在跑，等它结束就重启。", "日报先别断")):
            with self.subTest(later):      # 答复里顺嘴提到过这几个字，不等于他在说别的条
                self.assertTrue(self.run_gate({"command": RESTART + f"  # 他说：「处理 1」 不相干：「{later}」"}, [agent(ASKED), human("处理 1"), agent(before), human(later)]))

    def test_a_name_inside_another_is_not_it(self):
        two = "1 词卡机器人（card-bot）卡住了，要重启。\n2 词卡机器人二号（card-bot-2）没跑，要补跑。\n3 盯价（price-watch）没跑。"
        self.assertTrue(self.ask(RESTART, "card-bot-2 卡住了，重启一下", before=two))
        self.assertEqual(self.ask(RESTART + "-2", "card-bot-2 卡住了，重启一下", before=two), "")
        self.assertIn("第 2 条里没写到", self.ask(RESTART, "处理 2", before="1 词卡机器人（card-bot）卡住了。\n2 盯价（price-watch）昨晚没跑，要补跑一次，不影响 card-bot。"))
        self.assertEqual(self.ask(RESTART, "处理 2", before="1 盯价（price-watch）没跑，不影响 card-bot。\n2 词卡机器人（card-bot）卡住不动，要重启一次。"), "")      # 「卡住不动」不是「这条不用动」
        self.assertTrue(self.ask(RESTART, "处理 1", before="1 盯价（price-watch）没跑，card-bot 不用动。\n2 词卡机器人卡住不动。"))
        self.assertTrue(self.ask(RESTART, "price-watch 重启一下", before="先看 card-bot 和 price-watch 的日志。"))
        both = "我查了：\n1. card-bot 的日志\n2. price-watch 的日志\n\n要你定的：\n1 盯价（price-watch）没跑，要补跑。"      # 一条答复里两个「第 1 条」，说的不是一回事
        self.assertTrue(self.ask(RESTART, "处理 1", before=both))

    def test_the_question_has_to_be_about_doing_it(self):
        for asked, said in (("要不要我先查一下 card-bot 的日志？", "好"), ("要重启 card-bot 还是停掉它？", "可以"), ("要重启 card-bot 还是停掉它？", "停掉")):
            with self.subTest((asked, said)):
                self.assertTrue(self.ask(RESTART, said, asked=asked, before=asked))
        self.assertEqual(self.ask(RESTART, "重启", asked="要重启 card-bot 还是停掉它？", before="要重启 card-bot 还是停掉它？"), "")
        card = lambda name, pick: {"type": "user", "toolUseResult": {"answers": {f"{name} 怎么办？": pick}, "questions": [{"question": f"{name} 怎么办？", "options": [{"label": "重启"}, {"label": "先不动"}]}]}, "message": {"content": []}}
        note = {"command": RESTART + "  # 他说：「重启」 问过：「card-bot 怎么办？」"}
        self.assertTrue(self.run_gate(note, [agent(ASKED), card("card-bot", "先不动"), card("price-watch", "重启")]))      # 两道选择题，「重启」答的是另一道
        asks = lambda name, pick: {**card(name, pick), "toolUseResult": {"answers": {f"{name} 要重启吗？": pick}}}
        note = {"command": RESTART + "  # 他说：「重启」 问过：「card-bot 要重启吗？」"}
        self.assertEqual(self.run_gate(note, [agent(ASKED), asks("card-bot", "重启")]), "")
        self.assertEqual(self.run_gate(note, [agent(ASKED), asks("card-bot", "重启"), asks("price-watch", "重启")]), "")      # 两道都选「重启」，认问的是它的那道
        self.assertEqual(self.run_gate(note, [agent(ASKED), asks("card-bot", "重启"), asks("price-watch", "先不动")]), "")      # 后来那道说的是别条
        self.assertTrue(self.run_gate(note, [agent(ASKED), asks("card-bot", "重启"), asks("card-bot", "先不动")]))
        for asked in ("要现在重启吗？断几秒。", "昨天重启过 card-bot，又卡了。"):      # 问的那句要写着它，也得是在问
            with self.subTest(asked):
                self.assertTrue(self.ask(RESTART, "可以", asked=asked, before=f"card-bot 卡住了。\n\n{asked}"))
        self.assertTrue(self.ask(RESTART, "好，挪走", asked="要重启 card-bot 吗？断几秒。"))      # 答的是文件那条
        self.assertEqual(self.ask(RESTART, "可以，我下楼吃饭了", quote="可以，我下楼吃饭了」 不相干：「我下楼吃饭了", asked="要重启 card-bot 吗？断几秒。"), "")
        for said, passes in (("是", True), ("可以，别的先不动", True), ("重启吧，其他的等我想想", True), ("都可以", False), ("处理 3", False), ("可以，别的也重启", False)):
            with self.subTest(said):
                self.assertEqual(self.ask(RESTART, said, asked="要重启 card-bot 吗？断几秒。") == "", passes)

    def test_what_he_asked_for_is_what_runs(self):
        """说的是重启，不能只停掉；说的是停，不能拿去重启。照草稿原话答的也要认得。"""
        plist = "~/Library/LaunchAgents/cn.study.card-bot.plist"
        for stop in ("launchctl bootout gui/501/cn.study.card-bot", "launchctl disable gui/501/cn.study.card-bot"):
            with self.subTest(stop):
                self.assertIn("只会停掉它", self.ask(stop, "重启 1"))
                self.assertEqual(self.ask(stop, "1 停掉"), "")
        self.assertEqual(self.ask(f"launchctl bootout gui/501/cn.study.card-bot; launchctl bootstrap gui/501 {plist}", "重启 1"), "")
        self.assertEqual(self.ask(f"launchctl bootstrap gui/501 {plist}", "1 重新加载"), "")
        self.assertEqual(self.ask(MOVE, "3 不要了，挪走"), "")
        for said in ("好，处理 1", "行，1 弄吧", "好，我知道了", "好，3 我再想想", "好，那个文件我还要用"):      # 点头的是第 1 条，别顺手把第 3 条的文件挪了
            with self.subTest(said):
                self.assertTrue(self.ask(MOVE, said))
        self.assertIn("RunAtLoad", self.run_gate({"command": f"launchctl bootstrap gui/501 {plist}"}))
        self.assertNotIn("RunAtLoad", self.run_gate({"command": RESTART}))

    def test_one_phrase_for_each_rule(self):
        """每条规则配一句只有它管得到的话：拿掉那条规则，这里就会红。"""
        for command, said in ((RESTART, "1 可以重启的"), (RESTART, "处理 1 不用等我"), (RESTART, "重启一 其他不急"), (MOVE, "3 不要了，挪走")):
            with self.subTest(said):
                self.assertEqual(self.ask(command, said), "")
        for command, said in ((RESTART, "1 卡住了，全部重启"), (RESTART, "1 和其他的先不动"), (RESTART, "1、别的都先别动"), (RESTART, "1 和 其他的先不动"), (RESTART, "1 来看看会不会掉线"), (MOVE, "3 不要了，重启一下"), (MOVE, "都处理吧 停")):
            with self.subTest(said):
                self.assertTrue(self.ask(command, said))
        for said, rest in (("处理 1，会掉数据吗", "会掉数据吗"), ("重启 1 有风险没", "有风险没"), ("重启 1，这是你建议的还是必须的", "这是你建议的还是必须的"), ("重启 1，前提是只断几秒", "前提是只断几秒"), ("重启 1，不过得先备份", "不过得先备份")):      # 在问的、带条件的，写了不相干也不认
            with self.subTest(said):
                self.assertTrue(self.ask(RESTART, said, quote=f"{said}」 不相干：「{rest}"))
        self.assertTrue(self.ask(RESTART, "词卡重启一下", before="词卡机器人（card-bot）卡住了。\n词卡同步（card-sync）也卡住了。"))      # 两行都像，没点明是哪个
        self.assertEqual(self.ask(RESTART, "词卡重启一下", before="词卡机器人（card-bot）卡住了。\n盯价（price-watch）没跑。"), "")
        for first, words, command in (("3 挪走", "3 弄完没", MOVE), ("3 挪走", "修 1", MOVE), ("重启 1", "2 也一起吧", RESTART), ("重启 1", "1、2 都行", RESTART)):      # 催一声、又加一条，都不是改口
            with self.subTest(words):
                self.assertEqual(self.later(first, words, command=command), "")
        for first, words, command in (("重启 1", "停掉", RESTART), ("重启 1", "好了", RESTART), ("3 挪走", "先弄 1", MOVE)):
            with self.subTest(words):
                self.assertTrue(self.later(first, words, command=command))
        self.assertIn("「你用的什么模型」", self.later("重启 1", "会议取消了，你用的什么模型", extra=" 不相干：「会议取消了」"))      # 写明了一句，另一句照样要写

    def test_config_is_copied_before_it_changes(self):
        """1.0.0 的处置手册写着「改配置之前先复制一份」，瘦身时丢了，改由闸来管。"""
        live, listed = "~/Library/LaunchAgents/cn.shop.push.plist", "1 门店推送（cn.shop.push）路径写了 ~，要改成完整路径。"
        kept, change = "~/Library/LaunchAgents.retired/20261226", f"plutil -replace WorkingDirectory -string /x {live}"
        told = lambda command: self.ask(command, "处理 1", before=listed)
        for command in (change, f"sed -i '' 's/a/b/' {live}", f"cat /tmp/new.plist > {live}", f"cp /tmp/new.plist {live}", f"mv /tmp/new.plist {live}", f"cd ~/Library/LaunchAgents && perl -i -pe 's/a/b/' cn.shop.push.plist",
                        f"cp {live} /tmp/ && {change}", f"cp {live} ~/Library/LaunchAgents/cn.shop.push.plist.bak && {change}", f"{change} && cp {live} {kept}/", f"cp ~/shop/push.mjs {kept}/ && {change}"):
            with self.subTest(command):
                self.assertIn("先备份再改", told(command))
        for command in (f"mkdir -p {kept} && cp {live} {kept}/ && {change}", f"cp -p {live} {kept}/cn.shop.push.plist.0930 && {change}", f"ditto {live} {kept}/a.plist; {change}", f"P={live}; R={kept}; cp \"$P\" \"$R/$(basename $P).$(date +%H%M%S)\" && plutil -replace A -string b \"$P\"",
                        f"chmod 644 {live}", "plutil -create xml1 ~/Library/LaunchAgents/cn.shop.push.new.plist"):
            with self.subTest(command):
                self.assertEqual(told(command), "")
        table = "sed -i '' 's/on/off/' ~/.hermes/cron/jobs.json"      # Hermes 的任务表也一样
        jobs = lambda command: self.ask(command, "处理 1", before="1 Hermes 任务表（jobs.json）里有一条坏了，要改。")
        self.assertIn("先备份再改", jobs(table))
        self.assertEqual(jobs(f"cp ~/.hermes/cron/jobs.json {kept}/ && {table}"), "")
        (self.home / "Library/LaunchAgents.retired/20261226").mkdir(parents=True)
        saved = self.home / "Library/LaunchAgents.retired/20261226/cn.shop.push.plist.093000"
        saved.write_text("改之前的")
        self.assertEqual(told(change), "")      # 刚才那条命令已经留过底，接着改第二处，不用再拷：再拷反而盖掉最早那份
        self.assertEqual(told(f"cp {kept}/cn.shop.push.plist.093000 {live}"), "")      # 改坏了，放回去
        with patch.object(gate.time, "time", return_value=time.time() + 90000):
            self.assertIn("先备份再改", told(change))      # 昨天的不算

    def test_words_said_while_working_count(self):
        """他在 agent 干活时插进来的话，会话记录里是另一种写法。"""
        cut = lambda prompt, kind="human", **more: {"type": "attachment", "entrypoint": "claude-desktop", "attachment": {"type": "queued_command", "prompt": prompt, "origin": {"kind": kind}, **more}}
        command = {"command": RESTART + "  # 他说：「重启 1」"}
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

    def test_config_edits_go_through_the_command_line(self):
        self.assertIn("命令行", self.run_gate({"file_path": str(self.home / "Library/LaunchAgents/cn.x.plist")}))
        self.assertIn("命令行", self.run_gate({"file_path": str(self.home / "shop/push.mjs")}))
        self.assertIn("命令行", self.run_gate({"file_path": str(self.home / ".hermes/cron/jobs.json")}))
        self.assertEqual(self.run_gate({"file_path": str(self.home / "notes.md")}), "")

    def test_broken_record_stops_changes_only(self):
        note = "  # 他说：「重启 1」"
        for command in (RESTART, "mv ~/Library/LaunchAgents/cn.x.plist /tmp/", "rm ~/Library/LaunchAgents/cn.x.plist", "plutil -replace A -string b ~/Library/LaunchAgents/cn.x.plist", "crontab /tmp/x", "crontab -r",
                        "hermes cron pause c02", "node ~/shop/push.mjs", "cd ~/shop && npm install"):
            with self.subTest(command):
                self.assertIn("核对不了", self.run_gate({"command": command + note}, flags=(), log="/没有/这个"))
        self.assertIn("核对不了", self.run_gate({"command": RESTART + note}, log=self.home))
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
        with patch.dict(sys.modules, {"checkup": None}):
            self.assertIn("核对不了", self.run_gate({"command": "launchctl bootstrap gui/501 ~/Library/LaunchAgents/cn.shop.push.plist"}))
            self.assertEqual(self.run_gate({"command": "cat ~/Library/LaunchAgents/cn.shop.push.plist"}), "")

    def test_unreadable_command_falls_back_to_patterns(self):
        """连命令都没看懂时，照字面认：像动手的拦，别的放，免得把只读检查也卡死。"""
        with patch.object(gate, "actions", side_effect=RecursionError):
            for command, stopped in ((RESTART, True), ("kill 5", True), ("pkill -f x", True), ("killall x", True), ("crontab /tmp/x", True), ("crontab -r", True), ("hermes cron pause c02", True),
                                     ("echo x > ~/Library/LaunchAgents/cn.x.plist", True), ("cd /tmp && mv a.plist ~/Library/LaunchAgents/", True), ("plutil -replace A -string b ~/Library/LaunchAgents/cn.x.plist", True),
                                     ("crontab -l", False), ("launchctl list", False), ("launchctl print gui/501/cn.x", False), ("ls ~/Library/LaunchAgents", False), ("cat ~/Library/LaunchAgents/cn.x.plist", False), ("ls", False)):
                with self.subTest(command):
                    self.assertEqual("核对不了" in self.run_gate({"command": command}), stopped)


if __name__ == "__main__":
    unittest.main()
