#!/usr/bin/env python3
"""自动化体检的测试：解析、判档、脱敏、只读保证。全部用合成数据，Linux 上也能跑。

    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import ast
import contextlib
import datetime as dt
import io
import json
import os
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "checkup.py"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SCRIPT.parent))

import checkup  # noqa: E402
import scenario  # noqa: E402

# 夹具里的时间带 +08:00：固定时区，换到 UTC 的机器上结果也一样
os.environ["TZ"] = "CST-8"
time.tzset()

# 真实命令层在测试里当作本机没有 pmset 和 last：结果不随这台机器的睡眠、开关机记录变，也不用等 pmset 读十几 MB 日志（机器忙时要几分钟）。
# 睡眠和开关机记录的逻辑用 scenario.FakeRunner 喂伪造的输出来测。
_REAL_AVAILABLE = checkup.CommandRunner.available
checkup.CommandRunner.available = (lambda self, path: path not in (checkup.PMSET, checkup.LAST)
                                   and _REAL_AVAILABLE(self, path))
NO_HOST_PMSET = ("_a = checkup.CommandRunner.available\n"
                 "checkup.CommandRunner.available = lambda self, p: p != checkup.PMSET and _a(self, p)\n")

FIX = HERE / "fixtures"
ACT, WARN, OK = checkup.ACT, checkup.WARN, checkup.OK
NOW = dt.datetime(2026, 11, 5, 10, 30)  # 周四


def fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------

class ParseLaunchctlTests(unittest.TestCase):
    def test_running_service_with_restarts(self):
        st = checkup.parse_launchctl_print(fixture("launchctl/ai.hermes.gateway.txt"))
        self.assertEqual((st.loaded, st.state, st.pid, st.runs, st.last_exit), (True, "running", 48211, 7, 75))
        self.assertEqual(st.last_exit_text, "75: EX_TEMPFAIL")
        self.assertEqual(st.path, "/Users/nat/Library/LaunchAgents/ai.hermes.gateway.plist")

    def test_nested_blocks_do_not_override_top_level(self):
        st = checkup.parse_launchctl_print(fixture("launchctl/ai.hermes.gateway.txt"))
        self.assertEqual(st.state, "running")  # event triggers 里的 state = 1 不算
        st2 = checkup.parse_launchctl_print(fixture("launchctl/cn.lumiedu.campaign-daily.txt"))
        self.assertEqual((st2.state, st2.last_exit), ("not running", 0))

    def test_multiline_inline_argument_does_not_break_parsing(self):
        text = ("gui/501/x = {\n\tstate = spawn scheduled\n\targuments = {\n\t\t/usr/bin/node\n\t\t-e\n"
                "\t\tsetInterval(() => {\nconsole.log(1)\n}, 60000)\n\t}\n\n\truns = 48\n\tlast exit code = 1\n}\n")
        st = checkup.parse_launchctl_print(text)
        self.assertEqual((st.state, st.runs, st.last_exit), ("spawn scheduled", 48, 1))

    def test_brace_fallback_without_tabs(self):
        text = "gui/501/x = {\n    state = running\n    sub = {\n        state = 1\n    }\n    runs = 2\n}\n"
        st = checkup.parse_launchctl_print(text)
        self.assertEqual((st.state, st.runs), ("running", 2))

    def test_never_exited_and_spawn_scheduled(self):
        self.assertIsNone(checkup.parse_launchctl_print(fixture("launchctl/cn.niuma-home.web.txt")).last_exit)
        st = checkup.parse_launchctl_print(fixture("launchctl/ai.lark-channel-bridge.server.txt"))
        self.assertEqual((st.state, st.last_exit, st.pid), ("spawn scheduled", 1, None))

    def test_print_disabled_both_formats(self):
        disabled, enabled = checkup.parse_print_disabled(fixture("print_disabled.txt"))
        self.assertIn("cn.personal-ai-workbench.server", disabled)
        self.assertIn("ai.old.thing", disabled)  # 旧版 macOS 写 => true
        self.assertIn("com.openai.codex-quota-guard", enabled)
        self.assertNotIn("com.openai.codex-quota-guard", disabled)

    def test_only_could_not_find_means_not_loaded(self):
        self.assertTrue(checkup.is_not_found(checkup.CmdResult(113, "", 'Could not find service "x" in domain')))
        self.assertFalse(checkup.is_not_found(checkup.CmdResult(125, "", "Domain does not support specified action")))
        self.assertFalse(checkup.is_not_found(checkup.CmdResult(1, "", "")))


class ExitCodeTests(unittest.TestCase):
    def test_meanings(self):
        self.assertIn("正常", checkup.explain_exit(0))
        self.assertIn("网络", checkup.explain_exit(75))
        self.assertIn("找不到命令", checkup.explain_exit(127))
        self.assertIn("隐私", checkup.explain_exit(126))
        self.assertIn("SIGKILL", checkup.explain_exit(137))
        self.assertIn("SIGTERM", checkup.explain_exit(-15))
        self.assertIn("还没有退出过", checkup.explain_exit(None))
        self.assertNotIn("EX_", checkup.explain_exit(78))

    def test_signal_detection(self):
        self.assertEqual(checkup.exit_signal(143, None), 15)
        self.assertEqual(checkup.exit_signal(None, "Terminated: 15"), 15)
        self.assertIsNone(checkup.exit_signal(1, None))


class ScheduleTests(unittest.TestCase):
    def test_describe(self):
        d = checkup.describe_schedule
        self.assertEqual(d({"StartInterval": 1800}), "每 30 分钟")
        self.assertEqual(d({"StartInterval": 7200, "RunAtLoad": True}), "每 2 小时；登录时运行一次")
        self.assertEqual(d({"StartCalendarInterval": {"Hour": 9, "Minute": 0}}), "每天 09:00")
        self.assertEqual(d({"StartCalendarInterval": [{"Weekday": 1, "Hour": 9, "Minute": 30}]}), "每周一 09:30")
        self.assertEqual(d({"StartCalendarInterval": {"Minute": 5}}), "每小时第 5 分")
        self.assertEqual(d({"StartCalendarInterval": {"Day": 1, "Hour": 8, "Minute": 0}}), "每月 1 日 08:00")
        self.assertEqual(d({"StartCalendarInterval": [{"Hour": 9, "Minute": m} for m in range(0, 60, 5)]}),
                         "每天 09:00–09:55 之间 12 个时间点")
        self.assertEqual(d({"KeepAlive": True, "RunAtLoad": True}), "常驻：登录时启动，退出后自动重启")
        self.assertEqual(d({"KeepAlive": {"SuccessfulExit": False}}), "常驻（异常退出时自动重启）")
        self.assertEqual(d({}), "只在手动触发时运行")

    def test_invalid_calendar_value_raises(self):
        for bad in ({"Weekday": "Mon"}, {"Hour": 24}, {"Minute": 60}, {"Hour": True}):
            with self.assertRaises(checkup.PlistValueError, msg=str(bad)):
                checkup.describe_schedule({"StartCalendarInterval": bad})

    def test_kind(self):
        self.assertEqual(checkup.schedule_kind({"KeepAlive": True, "StartInterval": 60}), "keepalive")
        self.assertEqual(checkup.schedule_kind({"StartInterval": 60}), "interval")
        self.assertEqual(checkup.schedule_kind({"StartCalendarInterval": {"Hour": 1}}), "calendar")
        self.assertEqual(checkup.schedule_kind({"RunAtLoad": True}), "runatload")
        self.assertTrue(checkup.has_timed_schedule({"KeepAlive": {"SuccessfulExit": False}, "StartInterval": 60}))

    def test_last_and_next_fire(self):
        daily = [{"Hour": 9, "Minute": 0}]
        self.assertEqual(checkup.last_calendar_fire(daily, NOW), dt.datetime(2026, 11, 5, 9, 0))
        self.assertEqual(checkup.last_calendar_fire(daily, NOW.replace(hour=8, minute=59)), dt.datetime(2026, 11, 4, 9, 0))
        self.assertEqual(checkup.next_calendar_fire(daily, NOW), dt.datetime(2026, 11, 6, 9, 0))
        monday = [{"Weekday": 1, "Hour": 9, "Minute": 0}]
        self.assertEqual(checkup.last_calendar_fire(monday, NOW), dt.datetime(2026, 11, 2, 9, 0))

    def test_sunday_is_0_and_7(self):
        for wd in (0, 7):
            self.assertEqual(checkup.last_calendar_fire([{"Weekday": wd, "Hour": 20, "Minute": 0}], NOW),
                             dt.datetime(2026, 11, 1, 20, 0))

    def test_count_missed(self):
        daily = [{"Hour": 9, "Minute": 0}]
        self.assertEqual(checkup.count_calendar_fires(daily, dt.datetime(2026, 11, 1, 9, 5), NOW), 4)
        self.assertEqual(checkup.count_calendar_fires(daily, dt.datetime(2026, 11, 5, 9, 0, 30), NOW), 0)
        self.assertEqual(checkup.count_calendar_fires([{"Minute": 0}], dt.datetime(2026, 11, 5, 7, 30), NOW), 3)

    def test_window_detection(self):
        retry = [{"Hour": 9, "Minute": m} for m in range(0, 60)]
        self.assertEqual(checkup.calendar_window_start(retry, NOW), 9 * 60)
        hourly = [{"Minute": 0}]
        self.assertIsNone(checkup.calendar_window_start(hourly, NOW))  # 铺满全天：逐次计数
        once = [{"Hour": 9, "Minute": 0}]
        self.assertIsNone(checkup.calendar_window_start(once, NOW))
        midnight = [{"Hour": 23, "Minute": 0}, {"Hour": 23, "Minute": 30}, {"Hour": 0, "Minute": 0},
                    {"Hour": 0, "Minute": 30}]
        self.assertEqual(checkup.calendar_window_start(midnight, NOW), 23 * 60)

    def test_twice_a_day_is_not_a_window(self):
        for pts in ([(9, 0), (18, 0)], [(8, 0), (20, 0)], [(8, 0), (12, 0), (16, 0)]):
            entries = [{"Hour": h, "Minute": m} for h, m in pts]
            self.assertIsNone(checkup.calendar_window_start(entries, NOW), pts)

    def test_cross_midnight_window_not_missed(self):
        midnight = [{"Hour": 23, "Minute": 0}, {"Hour": 23, "Minute": 30}, {"Hour": 0, "Minute": 0},
                    {"Hour": 0, "Minute": 30}]
        now = dt.datetime(2026, 11, 5, 18, 0)
        start = checkup.calendar_window_start(midnight, now)
        self.assertEqual(checkup.count_missed_windows(midnight, start, dt.datetime(2026, 11, 4, 23, 0, 5), now), 0)
        self.assertEqual(checkup.count_missed_windows(midnight, start, dt.datetime(2026, 11, 1, 23, 0, 5), now), 3)

    def test_window_still_open_is_counted_only_after_missed_days(self):
        retry = [{"Hour": 9, "Minute": m} for m in range(0, 60, 5)]
        start = checkup.calendar_window_start(retry, NOW)
        # 前几天已经整段漏掉时，今天还没做成也算一天
        self.assertEqual(checkup.count_missed_windows(retry, start, dt.datetime(2026, 11, 2, 9, 0, 3),
                                                      dt.datetime(2026, 11, 5, 9, 20)), 3)

    def test_window_still_open_is_not_counted(self):
        retry = [{"Hour": 9, "Minute": m} for m in range(0, 60, 5)]
        start = checkup.calendar_window_start(retry, NOW)
        # 今天 09:20，窗口还没结束：昨天做成了，今天还在补跑窗口里，不算漏
        self.assertEqual(checkup.count_missed_windows(retry, start, dt.datetime(2026, 11, 4, 9, 0, 3),
                                                      dt.datetime(2026, 11, 5, 9, 20)), 0)
        self.assertEqual(checkup.count_missed_windows(retry, start, dt.datetime(2026, 11, 4, 9, 0, 3),
                                                      dt.datetime(2026, 11, 5, 10, 15)), 1)


# ---------------------------------------------------------------------------
# 程序与路径
# ---------------------------------------------------------------------------

class ProgramCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / "proj").mkdir()
        (self.home / "proj/run.sh").write_text("")
        (self.home / "proj/server.js").write_text("")
        (self.home / "my scripts").mkdir()
        (self.home / "my scripts/x.sh").write_text("")
        self.h = str(self.home)

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, args, **kw):
        return checkup.check_program({"ProgramArguments": args, **kw}, self.home)

    def test_script_through_interpreter(self):
        self.assertTrue(self.check(["/bin/bash", f"{self.h}/proj/run.sh"]).script_exists)
        pc = self.check(["/bin/bash", f"{self.h}/gone/run.sh"])
        self.assertEqual(pc.script, f"{self.h}/gone/run.sh")
        self.assertFalse(pc.script_exists)

    def test_bash_e_is_a_flag_not_inline(self):
        pc = self.check(["/bin/bash", "-e", f"{self.h}/gone/sync.sh"])
        self.assertIsNone(pc.inline)
        self.assertFalse(pc.script_exists)

    def test_relative_script_uses_working_directory(self):
        pc = self.check(["/usr/bin/python3", "-u", "run.sh"], WorkingDirectory=f"{self.h}/proj")
        self.assertTrue(pc.script_exists)
        self.assertTrue(pc.workdir_exists)

    def test_flag_values_packages_and_urls_are_not_scripts(self):
        self.assertTrue(self.check(["/usr/local/bin/node", "-r", "dotenv/config", "server.js"],
                                   WorkingDirectory=f"{self.h}/proj").script_exists)
        for args in (["/opt/homebrew/bin/npx", "-y", "@larksuite/openclaw-lark", "start"],
                     ["/opt/homebrew/bin/deno", "run", "-A", "https://example.com/x.ts"],
                     ["/usr/bin/python3", "-m", "http.server"],
                     ["/opt/homebrew/bin/uv", "run", "--with", "requests", "mytool"]):
            pc = self.check(args, WorkingDirectory=f"{self.h}/proj")
            self.assertIsNone(pc.script, args)
            self.assertFalse(pc.inline_missing, args)

    def test_env_and_uv_run(self):
        pc = self.check(["/usr/bin/env", "python3", f"{self.h}/proj/missing.py"])
        self.assertFalse(pc.script_exists)
        self.assertTrue(self.check(["/opt/homebrew/bin/uv", "run", f"{self.h}/proj/run.sh"]).script_exists)

    def test_tilde_is_not_expanded_by_launchd(self):
        pc = self.check(["/bin/bash", "~/proj/run.sh"])
        self.assertTrue(pc.tilde)
        self.assertIsNone(pc.script_exists)
        self.assertTrue(self.check(["/bin/bash", "~/proj/run.sh"], EnableGlobbing=True).script_exists)
        self.assertTrue(checkup.check_program({"Program": "~/bin/x"}, self.home).tilde)
        self.assertTrue(self.check(["/bin/bash", "x.sh"], WorkingDirectory="~/proj").tilde)

    def test_program_key_must_be_absolute(self):
        self.assertTrue(checkup.check_program({"Program": "node", "ProgramArguments": ["node", "x.js"]},
                                              self.home).program_relative_key)

    def test_relative_program_uses_only_launchd_std_path(self):
        pc = self.check(["sh", "-c", "true"], EnvironmentVariables={"PATH": "/nowhere"})
        self.assertTrue(pc.program_exists)  # /bin/sh 在标准 PATH 里
        tool = self.home / "proj" / "uniq-tool-xyz"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(0o755)
        pc = self.check(["uniq-tool-xyz"], EnvironmentVariables={"PATH": f"{self.h}/proj"})
        self.assertFalse(pc.program_exists)  # 只在 /usr/bin:/bin:/usr/sbin:/sbin 里找，不看 plist 的 PATH

    def test_inline_command_checks_only_executed_paths(self):
        cmd = (f"mkdir -p {self.h}/out/new && cd {self.h}/proj && ./run.sh >> {self.h}/logs/new.log; "
               f"node --out {self.h}/reports/today.csv {self.h}/proj/server.js")
        pc = self.check(["/bin/zsh", "-lc", cmd])
        self.assertEqual(pc.inline, cmd)
        self.assertEqual(pc.inline_missing, [])
        pc = self.check(["/bin/zsh", "-lc", f"cd {self.h}/gone && ./run.sh"])
        self.assertEqual(pc.inline_missing, [f"{self.h}/gone"])
        pc = self.check(["/bin/bash", "-c", f'"{self.h}/my scripts/x.sh" && {self.h}/gone/tool --flag'])
        self.assertEqual(pc.inline_missing, [f"{self.h}/gone/tool"])

    def test_non_shell_inline_code_is_not_parsed_as_command(self):
        for args in (["/usr/bin/python3", "-c", "open('/tmp/heartbeat.txt','w').write('ok')"],
                     ["/usr/local/bin/node", "-e", f"require('fs').writeFileSync('{self.h}/out/r.json', '1')"]):
            pc = self.check(args)
            self.assertIsNotNone(pc.inline)
            self.assertEqual(pc.inline_missing, [], args)

    def test_permission_denied_is_not_missing(self):
        orig = checkup.path_state
        checkup.path_state = lambda p: "denied" if str(p).startswith("/secret") else orig(p)
        try:
            pc = self.check(["/bin/bash", "/secret/proj/run.sh"], WorkingDirectory="/secret/proj")
            self.assertIsNone(pc.script_exists)
            self.assertIsNone(pc.workdir_exists)
            self.assertEqual(sorted(pc.denied), ["/secret/proj", "/secret/proj/run.sh"])
            self.assertEqual(checkup.missing_in_shell("cd /secret/x && ./run.sh", self.home, None), [])
        finally:
            checkup.path_state = orig

    def test_missing_program(self):
        self.assertFalse(checkup.check_program({"Program": f"{self.h}/bin/nope"}, self.home).program_exists)

    def test_bad_types_raise(self):
        with self.assertRaises(checkup.PlistValueError):
            checkup.check_program({"ProgramArguments": "/bin/bash x"}, self.home)
        with self.assertRaises(checkup.PlistValueError):
            checkup.check_program({"ProgramArguments": ["/bin/sh"], "WorkingDirectory": 3}, self.home)


# ---------------------------------------------------------------------------
# 脱敏
# ---------------------------------------------------------------------------

class RedactTests(unittest.TestCase):
    SECRETS = {
        "app_secret=Q3vXk9PzLm2Rt7Wq": "Q3vXk9PzLm2Rt7Wq",
        "{'app_id': 'cli_a1', 'app_secret': 'Q3vXk9PzLm2Rt7Wq'}": "Q3vXk9PzLm2Rt7Wq",
        "app_secret: 'Q3vXk9PzLm2Rt7Wq'": "Q3vXk9PzLm2Rt7Wq",
        "export LARK_APP_SECRET='Q3vXk9PzLm2Rt7Wq'": "Q3vXk9PzLm2Rt7Wq",
        "LARK_SECRET2=Q3vXk9PzLm2Rt7Wq": "Q3vXk9PzLm2Rt7Wq",
        "飞书 app_secret：Q3vXk9PzLm2Rt7Wq": "Q3vXk9PzLm2Rt7Wq",
        "密码：hunter2pass": "hunter2pass",
        "run --token Q3vXk9PzLm2Rt7Wq --password hunter2pass": "hunter2pass",
        "postgres://admin:S3cretPass@db.local/x": "S3cretPass",
        "https://open.feishu.cn/open-apis/bot/v2/hook/3f2b8c1e-9a7d-4c1e-8f2a-1b2c3d4e5f60":
            "3f2b8c1e-9a7d-4c1e-8f2a-1b2c3d4e5f60",
        "https://hooks.slack.com/services/T000/B000/XXXXXXXX": "B000/XXXXXXXX",
        "GET /x?key=AIzaSyA1234567890abcdefghijklmnopqrstu": "AIzaSyA1234567890",
        "Cookie: session=abc123def; csrftoken=zzz999": "abc123def",
        "Authorization: Basic dXNlcjpwYXNzd29yZA==": "dXNlcjpwYXNz",
        "Bearer abcdefghijklmnop": "abcdefghijklmnop",
        "令牌为sk-proj-AbCdEfGhIjKlMnOpQrSt": "sk-proj-AbCdEf",
        "key sk-ant-api03-AbCdEfGhIjKlMnOpQrSt": "sk-ant-api03",
        "github_pat_11ABCDEFG0123456789_abcdefghijklmnop": "github_pat_11ABCDEFG",
        "AKIAIOSFODNN7EXAMPLE": "AKIAIOSFODNN7EXAMPLE",
        "aws wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY": "wJalrXUtnFEMI/K7MDENG",
        "tenant_access_token t-g1044ab5cdEFGH6789ijklMNOPqrst": "t-g1044ab5cdEFGH",
        "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abcDEF123": "eyJhbGciOiJIUzI1NiJ9",
        "发送给 13812345678": "13812345678",
        "mail zhang.san@lumiedu.cn": "zhang.san@",
        "password=sunshine": "sunshine",
        '"password": "Dragonfly"': "Dragonfly",
        "PASSWORD=Qwerty": "Qwerty",
        "api_key=abcdefghij": "abcdefghij",
        "secret=hunter": "hunter",
    }
    KEPT = [
        "HEAD is now at 3f2b8c1e9a7d4c1e8f2a1b2c3d4e5f6071829304 fix",
        "sha256:" + "a" * 64,
        "/Users/nat/projects/lumiedu-campaign-daily-marketing-automation-v2/run.sh",
        "at _handle_websocket_reconnect_with_exponential_backoff (x.py:12)",
        "invalid token: signature mismatch",
        "refresh token: expired",
        "sent 120 messages to 3 groups",
        "id 3f2b8c1e-9a7d-4c1e-8f2a-1b2c3d4e5f60 done",
        "input_tokens=1234 output_tokens=567 max_tokens=4096",
        "Using basic authentication",
        "credentials: /Users/nat/keys/sa.json",
        "authorization: required",
    ]

    def test_secrets_hidden(self):
        for line, secret in self.SECRETS.items():
            self.assertNotIn(secret, checkup.redact(line), line)

    def test_normal_text_kept(self):
        for line in self.KEPT:
            self.assertEqual(checkup.redact(line), line)

    def test_private_key_block_and_partial_first_line(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.log"
            p.write_text("ok\n-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmU=\n"
                         "-----END OPENSSH PRIVATE KEY-----\ndone\n")
            lines = checkup.read_tail(str(p), 10)
            self.assertNotIn("b3BlbnNzaC1rZXktdjEAAAAABG5vbmU=", "\n".join(lines))
            self.assertIn("[已隐藏的私钥]", lines)
            # 只读末尾时，第一行是从中间截断的，要丢掉
            p.write_text('{"app_secret":"Q3vXk9PzLm2Rt7Wq"}\n' + "x\n" * 10)
            lines = checkup.read_tail(str(p), 50, max_bytes=30)
            self.assertNotIn("Q3vXk9PzLm2Rt7Wq", "\n".join(lines))


class CauseTests(unittest.TestCase):
    def test_common_causes(self):
        cases = {
            "zsh:1: command not found: lark-cli": "lark-cli",
            "/bin/bash: lark-cli: command not found": "lark-cli",
            "Error: Cannot find module 'ws'": "缺少依赖 `ws`",
            "ModuleNotFoundError: No module named 'requests'": "requests",
            "bash: /Users/nat/Documents/x.sh: Operation not permitted": "隐私",
            "Error: listen EADDRINUSE: address already in use :::3000": "端口被占用",
            "401 Unauthorized": "凭据",
            "connect ECONNREFUSED 127.0.0.1:8080": "连不上",
        }
        for line, want in cases.items():
            c = checkup.find_cause(["started", line])
            self.assertIsNotNone(c, line)
            self.assertIn(want, c[1], line)
        self.assertIsNone(checkup.find_cause(["all good", "sent 3 messages"]))


# ---------------------------------------------------------------------------
# 只读保证
# ---------------------------------------------------------------------------

class ReadOnlyTests(unittest.TestCase):
    L, C = checkup.LAUNCHCTL, checkup.CRONTAB

    def test_allowed(self):
        for argv in ([self.L, "print", "gui/501/ai.hermes.gateway"], [self.L, "print-disabled", "gui/501"],
                     [self.C, "-l"], ["/usr/bin/pmset", "-g", "log"], ["/usr/bin/last", "reboot"],
                     ["/usr/bin/last", "shutdown"]):
            checkup.assert_read_only(argv)

    def test_rejected(self):
        for argv in ([self.L, "bootout", "gui/501/x"], [self.L, "kickstart", "-k", "gui/501/x"],
                     [self.L, "unload", "x.plist"], [self.L, "load", "x.plist"], [self.L, "enable", "gui/501/x"],
                     [self.L, "print", "gui/501/x", "extra"], [self.L, "print-disabled", "system"],
                     [self.L, "print", "system/com.apple.x"], [self.L, "print", "gui/501/-x"],
                     ["launchctl", "print", "gui/501/x"], ["/tmp/evil/launchctl", "print", "gui/501/x"],
                     [self.C, "-r"], ["crontab", "-l"], ["hermes", "cron", "list"], ["kill", "-9", "1"], [],
                     ["/usr/bin/pmset", "sleepnow"], ["/usr/bin/pmset", "-a", "sleep", "0"], ["pmset", "-g", "log"],
                     ["/usr/bin/pmset", "-g", "log", "extra"], ["/usr/bin/pmset", "repeat", "cancel"],
                     ["/usr/bin/last"], ["last", "reboot"], ["/tmp/evil/last", "reboot"], ["/usr/bin/last", "nat"],
                     ["/usr/bin/last", "reboot", "shutdown"], ["/usr/bin/last", "-y", "reboot"],
                     ["/usr/bin/last", "-f", "/tmp/x", "reboot"], ["/sbin/reboot"], ["/sbin/shutdown", "-r", "now"]):
            with self.assertRaises(checkup.ReadOnlyViolation, msg=str(argv)):
                checkup.assert_read_only(argv)

    def test_runner_enforces_guard_before_executing(self):
        executed = []

        class Spy(checkup.CommandRunner):
            def _execute(self, argv, timeout):
                executed.append(argv)
                return checkup.CmdResult(0, "", "")
        with self.assertRaises(checkup.ReadOnlyViolation):
            Spy().run([self.L, "bootout", "gui/501/x"])
        self.assertEqual(executed, [])

    def test_runner_caps_output(self):
        class Big(checkup.CommandRunner):
            def _execute(self, argv, timeout):
                return checkup.CmdResult(0, "x" * (checkup.MAX_OUTPUT + 100), "")
        self.assertEqual(len(Big().run([self.C, "-l"]).out), checkup.MAX_OUTPUT)

    def test_child_output_is_not_localized(self):
        """last 的日期跟着系统语言变（中文系统写「五 12月 25」），起子进程时要固定成英文，否则一行都认不出来。"""
        with patch.dict(os.environ, LC_ALL="zh_CN.UTF-8"):
            self.assertIn("LC_ALL=C", checkup.CommandRunner()._execute(["/usr/bin/env"], 10).out.splitlines())

    def test_child_gets_only_fixed_environment(self):
        """子命令拿不到别的环境变量：里面可能有令牌。"""
        with patch.dict(os.environ, MY_TOKEN="x"):
            got = checkup.CommandRunner()._execute(["/usr/bin/env"], 10).out.splitlines()
        self.assertEqual(sorted(ln.split("=")[0] for ln in got), ["LC_ALL", "PATH"])   # 只比名字：没过时不把令牌打进测试输出
        self.assertIn("PATH=/usr/bin:/bin:/usr/sbin:/sbin", got)

    def test_process_calls_only_inside_execute(self):
        """静态检查：subprocess / os 的进程类调用只出现在 CommandRunner._execute 里。"""
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        bad = []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) and (
                            sub.value.id == "subprocess" and sub.attr in ("run", "Popen", "call", "check_call",
                                                                           "check_output", "getoutput")
                            or sub.value.id == "os" and (sub.attr in ("system", "popen", "posix_spawn", "spawnv",
                                                                       "kill", "remove", "unlink", "rename",
                                                                       "replace", "rmdir", "removedirs", "truncate",
                                                                       "utime", "symlink", "link")
                                                         or sub.attr.startswith("exec"))
                            or sub.value.id == "shutil" and sub.attr in ("rmtree", "move", "copy", "copy2",
                                                                         "copyfile", "copytree")):
                        if not (node.name == "_execute" and sub.value.id == "subprocess"):
                            bad.append(f"{node.name}: {sub.value.id}.{sub.attr}")
        self.assertEqual(bad, [])

    def test_main_has_no_side_effects_besides_report(self):
        """运行时审计：在独立进程里跑一次完整体检，记录所有写文件、改文件、起进程的动作，
        只允许写报告的 .md / .json，以及建报告目录。"""
        with tempfile.TemporaryDirectory() as d:
            ctx_root = Path(d) / "s"
            ctx = scenario.build_scenario(ctx_root)
            out = Path(d) / "reports" / "自动化体检-20261105-1030.md"
            stub = Path(d) / "stub-bin"
            stub.write_text("#!/bin/sh\n[ \"$1\" = print ] && { echo 'Could not find service' >&2; exit 113; }\nexit 0\n")
            stub.chmod(0o755)
            code = textwrap.dedent(f"""
                import sys, os, json
                sys.path.insert(0, {str(SCRIPT.parent)!r})
                import checkup as _c
                _c.LAUNCHCTL = {str(stub)!r}
                _c.CRONTAB = {str(stub)!r}
                _c.LAST = {str(stub)!r}
                events = []
                WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
                def hook(ev, args):
                    if ev == "open":
                        path, mode, flags = args
                        if isinstance(path, (str, bytes)) and ((isinstance(mode, str) and any(c in mode for c in "wax+"))
                                                              or (flags or 0) & WRITE):
                            events.append(["write", str(path)])
                    elif ev in ("os.remove", "os.rename", "os.replace", "os.rmdir", "os.truncate", "os.utime",
                                "os.symlink", "os.link", "os.chown", "shutil.rmtree", "shutil.move", "os.system",
                                "os.posix_spawn", "os.exec", "os.kill", "os.mkdir", "os.chmod"):
                        events.append([ev, str(args[0]) if args else ""])
                    elif ev == "subprocess.Popen":
                        events.append(["popen", str(args[1])])
                import checkup
                exec({NO_HOST_PMSET!r})
                sys.addaudithook(hook)
                checkup.main(["--agents-dir", {str(ctx.agents_dir)!r}, "--out", {str(out)!r}])
                sys.stdout.write("\\nEVENTS=" + json.dumps(events))
            """)
            env = dict(os.environ, HOME=str(ctx.home))
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            events = json.loads(r.stdout.split("EVENTS=", 1)[1])
            files = {str(out), str(out.with_suffix(".json")), "/dev/null"}  # 子进程的 stdin 接 /dev/null
            dirs = {str(p) for p in out.parents}
            popens = []
            for ev, target in events:
                if ev == "popen":
                    popens.append(target)
                    self.assertIn(str(stub), target)
                    continue
                if ev in ("write", "os.chmod"):
                    self.assertIn(target, files, (ev, target))
                    continue
                if ev == "os.mkdir":
                    self.assertIn(target, dirs, (ev, target))
                    continue
                self.fail(f"出现了不该有的动作：{ev} {target}")
            self.assertTrue(popens)  # 真的起过子进程，且都是替身的 launchctl / crontab / last
            for who in ("reboot", "shutdown"):   # 合成场景里有过点没跑的 hermes 任务，开关机记录也读过
                self.assertIn(str([str(stub), who]), popens)
            self.assertTrue(any(ev == "write" and t == str(out) for ev, t in events))


# ---------------------------------------------------------------------------
# 合成场景：每项分到哪一档
# ---------------------------------------------------------------------------

class ScenarioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.ctx = scenario.build_scenario(Path(cls.tmp.name))
        cls.report = checkup.run_checkup(cls.ctx)
        cls.md = checkup.render_markdown(cls.report)
        cls.by_key = {it.key: it for it in cls.report.items}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def job(self, label):
        return self.by_key[f"job:{label}"]

    def problems(self, key):
        return " ".join(f.problem for f in self.by_key[key].findings)

    def test_tiers(self):
        expected = {
            "job:ai.lark-channel-bridge.server": ACT,   # 常驻服务挂了、等待重启
            "job:com.lumiedu.weekly-report": ACT,       # 上次退出码 127
            "job:cn.digital-twin.healthcheck": ACT,     # 每 30 分钟，日志停了 3 天
            "job:cn.digital-twin.report": ACT,          # 脚本路径写了 ~
            "job:cn.github-tidings.pull": ACT,           # 文件在但没加载
            "job:local.digitalworld.sync": ACT,         # 脚本不在了 + 两个同名配置文件
            "job:ai.ops.codex": ACT,                    # 日志目录不存在
            "file:broken.plist": ACT,                   # plist 坏了
            "file:cn.lumiedu.moved.plist": ACT,         # 链接断了
            "hermes:默认": ACT,                          # 失败、过点没跑、暂停
            "crontab": ACT,                             # 有一条指向的脚本不在了
            "job:ai.hermes.gateway": WARN,              # 在跑，但重启 7 次、上次退出码 75
            "job:cn.niuma-home.worker": WARN,           # 每小时，漏了 1 次
            "job:cn.personal-ai-workbench.server": WARN,  # 已停用
            "job:local.digitalworld.old": WARN,         # 已停用，脚本也不在了：只算注意
            "residue": WARN,
            "job:cn.niuma-home.web": OK,
            "job:cn.lumiedu.campaign-daily": OK,
            "job:cn.lumiedu.campaign-retry": OK,        # 当天补跑窗口：今天做成了，后面的点不写日志
            "job:cn.lumiedu.openclaw": OK,              # npx 包名不是脚本路径
            "job:com.openai.codex-quota-guard": OK,     # 没配日志：正常但列入盲区
            "hermes:work": OK,
        }
        self.assertEqual({k: self.by_key[k].tier for k in expected}, expected)
        self.assertEqual(set(self.by_key), set(expected))

    def test_third_party_excluded_and_listed(self):
        self.assertIn("com.google.keystone.agent.plist", self.report.excluded)
        self.assertIn("com.google.keystone.agent.plist", self.md)

    def test_duplicate_label_is_one_item_using_loaded_file(self):
        it = self.job("local.digitalworld.sync")
        self.assertEqual(it.files, ["local.digitalworld.sync.plist", "local.digitalworld.sync.backup.plist"])
        dup = next(f for f in it.findings if f.code == "dup_label")
        self.assertIn("系统正在用的是 `local.digitalworld.sync.plist`", dup.problem)
        codes = [f.code for f in it.findings]
        self.assertIn("zombie", codes)
        self.assertNotIn("run_failed", codes)  # 退出码 127 只是症状，不单列

    def test_disabled_zombie_reported_once_as_warning(self):
        it = self.job("local.digitalworld.old")
        self.assertEqual([f.code for f in it.findings], ["zombie"])
        self.assertIn("已停用", it.findings[0].problem)

    def test_hermes_gateway_restart(self):
        p = self.problems("job:ai.hermes.gateway")
        self.assertIn("启动了 7 次", p)
        self.assertIn("网络", p)

    def test_missed_runs_text(self):
        self.assertIn("应该运行 143 次", self.problems("job:cn.digital-twin.healthcheck"))
        self.assertIn("应该运行 1 次", self.problems("job:cn.niuma-home.worker"))
        self.assertIn("合盖", self.problems("job:cn.niuma-home.worker"))

    def test_tilde_explained(self):
        p = self.problems("job:cn.digital-twin.report")
        self.assertIn("~", p)
        self.assertIn("不会把 `~` 换成", p)

    def test_causes_extracted(self):
        self.assertIn("ws", self.job("ai.lark-channel-bridge.server").cause[1])
        self.assertIn("lark-cli", self.job("com.lumiedu.weekly-report").cause[1])

    def test_registered_purpose_shown(self):
        self.assertIn("**做什么**：每周一把上周数据汇总发到飞书群", self.md)
        self.assertIn("**坏了影响**：周一早会没有周报", self.md)
        self.assertIn("下次按计划运行：11 月 9 日 09:00", self.md)

    def test_residue_listed(self):
        res = self.by_key["residue"]
        text = json.dumps(res.facts, ensure_ascii=False)
        self.assertIn("是在用任务 `ai.hermes.gateway` 的旧版本或备份", text)
        self.assertIn("cn.old-thing.plist.disabled", text)
        self.assertNotIn(".DS_Store", text)

    def test_hermes_jobs(self):
        h = self.by_key["hermes:默认"]
        codes = {f.code: f for f in h.findings}
        self.assertEqual(codes["hermes_failed:c03"].severity, ACT)
        self.assertIn("连续失败 3 次", codes["hermes_failed:c03"].problem)
        self.assertEqual(codes["hermes_paused:c02"].severity, WARN)
        self.assertEqual(codes["hermes_overdue:c04"].severity, ACT)
        self.assertNotIn("hermes_failed:c01", codes)
        names = [k for k, _ in h.facts]
        self.assertNotIn("一次性提醒", names)  # 已完成的不列
        self.assertNotIn("abcd1234efgh5678ijkl", self.md)

    def test_crontab_only_real_problems(self):
        c = self.by_key["crontab"]
        self.assertEqual(len(c.findings), 1)
        self.assertIn("gone.sh", c.findings[0].problem)

    def test_exact_commands_run(self):
        L = checkup.LAUNCHCTL
        prints = [c for c in self.report.commands_run if c[:2] == [L, "print"]]
        labels = {c[2].split("/", 2)[2] for c in prints}
        self.assertEqual(len(prints), len(labels))  # 同一个 Label 只查一次
        self.assertEqual(labels, {it.label for it in self.report.items if it.kind == "job"})
        self.assertEqual([c for c in self.report.commands_run if c[1:2] == ["print-disabled"]],
                         [[L, "print-disabled", f"gui/{self.ctx.uid}"]])
        self.assertEqual([c for c in self.report.commands_run if c[0] == checkup.CRONTAB], [[checkup.CRONTAB, "-l"]])
        self.assertEqual(len(self.report.commands_run), len(prints) + 2)

    def test_markdown_layout(self):
        md = self.md
        self.assertLess(md.index("## 需要处理（"), md.index("## 注意（"))
        self.assertLess(md.index("## 注意（"), md.index("## 正常（"))
        self.assertIn("**结论：需要处理 11 项，注意 5 项，其余 6 项正常。**", md)
        self.assertIn("没有启动、停止、重启或修改任何任务", md)
        first = re.search(r"^### 1\. (.+)$", md, re.M).group(1)
        self.assertIn("ai.lark-channel-bridge.server", first)
        self.assertIn("停了，在反复重启", first)
        self.assertIn("app_secret=[已隐藏]", md)
        self.assertNotIn("s3cr3tvalue123", md)
        self.assertNotIn(str(self.ctx.home), md)  # 家目录一律写成 ~
        self.assertIn("## 附录：日志摘录", md)
        self.assertNotIn("worker done", md)  # 没有报错的日志不摘
        for block in re.findall(r"^### \d+\..*?(?=^### |^## )", md, re.M | re.S):
            self.assertEqual(block.count("- **问题**"), block.count("- **怎么办**"), block[:80])

    def test_json_roundtrip(self):
        data = json.loads(checkup.report_to_json(self.report))
        tiers = {i["key"]: i["tier"] for i in data["items"]}
        self.assertEqual(tiers["job:cn.niuma-home.web"], OK)


# ---------------------------------------------------------------------------
# 单个任务的边界
# ---------------------------------------------------------------------------

PMSET_LOG = """2026-11-04 22:59:59 +0800 Wake Requests       \t[process=mDNSResponder request=Maintenance deltaSecs=7199]
2026-11-04 23:00:00 +0800 Sleep               \tEntering Sleep state due to 'Clamshell Sleep':TCPKeepAlive=active Using Batt (Charge:50%) 7200 secs
2026-11-05 01:00:00 +0800 DarkWake            \tDarkWake from Deep Idle [CDNP] : due to rtc/Maintenance Using BATT (Charge:48%) 10 secs
2026-11-05 01:00:10 +0800 Sleep               \tEntering Sleep state due to 'Maintenance Sleep':TCPKeepAlive=active Using Batt (Charge:48%) 47 secs
2026-11-05 08:45:00 +0800 Wake                \tWake from Deep Idle [CDNPB] : due to UserActivity Using AC (Charge:47%)
"""
TOKEN = "sk-ant-oat01-FAKE-TOKEN-DO-NOT-PRINT"   # 夹具里的假令牌：报告里一个字都不许出现


class SleepAndProxyTests(unittest.TestCase):
    """全局坑 G-20：该跑没跑、晚点、失败时脚本自动附 pmset 睡眠记录；G-19：要走代理的服务只核对变量名。验证环境：替身。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def ctx(self, pmset=PMSET_LOG, tools=None, last=""):
        runner = scenario.FakeRunner(self.home, {checkup.PMSET} if tools is None else tools, pmset=pmset, last=last)
        return checkup.Context(agents_dir=self.home, home=self.home, uid=os.getuid(), now=NOW, runner=runner,
                               cfg=checkup.load_config())

    def test_sleep_check_spans_and_cache(self):
        ctx = self.ctx()
        text, frac = checkup.sleep_check(ctx, dt.datetime(2026, 11, 4, 22, 0), dt.datetime(2026, 11, 5, 9, 0))
        self.assertIn("睡着约 9.8 小时（占 89%），最长一段 11-04 23:00～11-05 08:45", text)
        self.assertIn("维护唤醒（DarkWake）里醒过 1 次", text)
        self.assertGreater(frac, 0.5)
        text, frac = checkup.sleep_check(ctx, dt.datetime(2026, 11, 5, 9, 0), dt.datetime(2026, 11, 5, 10, 0))
        self.assertEqual(frac, 0.0)
        self.assertIn("一直醒着", text)
        _, frac = checkup.sleep_check(ctx, dt.datetime(2026, 11, 5, 2, 0), dt.datetime(2026, 11, 5, 3, 0))
        self.assertEqual(frac, 1.0)                                         # 窗口开始时就在睡
        text, _ = checkup.sleep_check(ctx, dt.datetime(2026, 11, 4, 20, 0), dt.datetime(2026, 11, 4, 23, 30))
        self.assertIn("pmset 只记到 11-04 23:00 以后", text)   # Wake Requests 那行不算记录
        self.assertNotIn("Requests", text)
        self.assertEqual([a for a in ctx.runner.history if a[0] == checkup.PMSET], [[checkup.PMSET, "-g", "log"]])   # 只读一遍

    def test_no_pmset_says_so(self):
        ctx = self.ctx(tools=set())
        self.assertIsNone(checkup.sleep_check(ctx, dt.datetime(2026, 11, 4, 22, 0), dt.datetime(2026, 11, 5, 9, 0)))
        self.assertEqual(checkup.with_sleep(ctx, dt.datetime(2026, 11, 4), NOW, "问题。", "原建议"),
                         ("问题。没读到这段时间的 pmset 睡眠记录，睡没睡不知道。没读到这段时间的 last 开关机记录，关没关机不知道。",
                          "原建议"))   # 读不到要写明，不静默略过

    def job(self, plist, ctx):
        plist = {"Label": "x.test", "ProgramArguments": ["/bin/sh", "-c", "true"], **plist}
        p = self.home / f"{plist['Label']}.plist"
        p.write_bytes(plistlib.dumps(plist))
        p.chmod(0o644)
        job = checkup.build_job(p, plist, ctx)
        job.launchd = checkup.LaunchdState(loaded=True, state="not running", last_exit=0)
        item = checkup.Item(key="job:x", name="x", kind="job", label=plist["Label"])
        checkup.assess_job(job, ctx, item)
        return item

    def test_missed_runs_get_sleep_record_automatically(self):
        out = self.home / "out.log"
        out.write_text("ok\n")
        ts = dt.datetime(2026, 11, 4, 22, 0).timestamp()
        os.utime(out, (ts, ts))
        it = self.job({"StartInterval": 3600, "StandardOutPath": str(out)}, self.ctx())
        f = next(f for f in it.findings if f.code == "missed")
        self.assertIn("pmset：这段时间电脑睡着约", f.problem)
        self.assertEqual(f.advice, checkup.SLEPT_ADVICE)
        ts = dt.datetime(2026, 11, 5, 9, 0).timestamp()                   # 醒着的时候没跑：照常查原因
        os.utime(out, (ts, ts))
        f = next(f for f in self.job({"StartInterval": 600, "StandardOutPath": str(out)}, self.ctx()).findings
                 if f.code == "missed")
        self.assertIn("一直醒着", f.problem)
        self.assertIn("没读到这段时间的 last 开关机记录，关没关机不知道", f.problem)
        self.assertIn("说不准是不是电脑当时没开着", f.advice)                 # 关没关机不知道，不能直接当真问题

    def test_missed_runs_are_checked_against_shutdowns_too(self):
        out = self.home / "out.log"
        out.write_text("ok\n")
        ts = dt.datetime(2026, 11, 4, 22, 0).timestamp()
        os.utime(out, (ts, ts))
        plist = {"StartInterval": 3600, "StandardOutPath": str(out)}
        awake = pmset_text(("Wake", "2026-11-01 08:00"))
        for boots, advice in (([("shutdown", "2026-11-04 22:30"), ("reboot", "2026-11-05 08:45")], checkup.SLEPT_ADVICE),
                              ([("shutdown", "2026-11-04 22:30"), ("reboot", "2026-11-05 08:29")], checkup.REAL_ADVICE),   # 开机后够跑 2 次了
                              ([], "睡眠、关机都解释不了，要当真问题找原因")):
            ctx = self.ctx(awake, {checkup.PMSET, checkup.LAST}, last_text(*boots))
            f = next(f for f in self.job(plist, ctx).findings if f.code == "missed")
            self.assertIn(advice, f.advice)
            self.assertIn("last：这段时间", f.problem)
            self.assertEqual("够跑" in f.problem, ("reboot", "2026-11-05 08:29") in boots)   # 一直没睡没关的，不用再说这句
            self.assertNotIn("agent 会", f.problem + f.advice)   # 脚本已经查完了，不再说「agent 会再查」
        fresh = self.ctx(awake, {checkup.PMSET, checkup.LAST}, last_text())
        ts = NOW.timestamp()
        os.utime(out, (ts, ts))
        self.assertEqual(self.job(plist, fresh).findings, [])
        self.assertEqual(fresh.runner.history, [])   # 没有该跑没跑的，两种记录都不读

    def test_time_to_run_twice_since_wake_is_no_excuse(self):
        """每隔 N 分钟跑的：日志一停电脑就睡了，可醒来后一直开着、够跑两次了还没跑，就不怪睡眠。"""
        out = self.home / "out.log"
        out.write_text("ok\n")
        ts = dt.datetime(2026, 11, 4, 22, 0).timestamp()
        os.utime(out, (ts, ts))
        both = {checkup.PMSET, checkup.LAST}
        for every, kind, at, tools, advice in (
                (3600, "Wake", "08:30", both, checkup.REAL_ADVICE), (3600, "Wake", "08:31", both, checkup.SLEPT_ADVICE),
                (3600, "Wake", "10:00", both, checkup.SLEPT_ADVICE),                 # 刚醒，还不够 1 次
                (60, "Wake", "10:20", both, checkup.SLEPT_ADVICE),                   # 每分钟跑的，刚醒也先留 15 分钟
                (3600, "DarkWake", "08:30", both, checkup.SLEPT_ADVICE),             # 维护唤醒不算醒
                (3600, "Wake", "08:30", {checkup.PMSET}, checkup.UNSURE_ADVICE)):    # 关没关过机看不到
            ctx = self.ctx(pmset_text(("Sleep", "2026-11-04 22:00"), (kind, f"2026-11-05 {at}")), tools, last_text())
            f = next(f for f in self.job({"StartInterval": every, "StandardOutPath": str(out)}, ctx).findings if f.code == "missed")
            self.assertEqual(f.advice, advice, (every, kind, at, tools))
            self.assertEqual("电脑开着的时间一共够跑 2 次，一次也没跑" in f.problem, advice == checkup.REAL_ADVICE)

    def test_every_stretch_awake_counts_towards_missed_runs(self):
        """每隔 N 秒跑的：窗口里每一段开着的时间各自算够跑几次，加起来够两次还没跑，就是真停了。"""
        out = self.home / "out.log"
        out.write_text("ok\n")
        days = ("2026-11-05 23:00", "2026-11-06 09:00", "2026-11-06 23:00", "2026-11-09 09:00")   # 平日 9:00～23:00 开着，周末不开
        naps, boots = (list(zip(kinds * 2, days)) for kinds in (("Sleep", "Wake"), ("shutdown", "reboot")))
        for every, stopped, now, power, advice, runs in (
                (7200, "11-05 15:00", "11-09 11:00", (naps,), checkup.REAL_ADVICE, 12),        # 周四 15:00 停，周一 11:00 体检：4 + 7 + 1
                (7200, "11-05 15:00", "11-09 11:00", ((), boots), checkup.REAL_ADVICE, 10),    # 关机也一样；开机只精确到分钟，往晚里算，卡在整点的两段各少一次
                (7200, "11-06 22:00", "11-09 11:00", (naps,), checkup.SLEPT_ADVICE, 0),        # 真是没开着：周五只剩 1 小时，周一只够 1 次
                (7200, "11-06 20:00", "11-09 10:59", (naps,), checkup.SLEPT_ADVICE, 0),        # 零头不凑：3 小时和 1 小时 59 分各算各的，只够 1 次
                (60, "11-06 22:59", "11-09 09:10", (naps,), checkup.SLEPT_ADVICE, 0),          # 刚醒 10 分钟，先留 15 分钟
                (60, "11-06 22:50", "11-09 09:10", (naps,), checkup.REAL_ADVICE, 10)):         # 睡之前那 10 分钟就该跑了，和刚醒无关
            with self.subTest((every, stopped, now)):
                ts = dt.datetime.fromisoformat(f"2026-{stopped}").timestamp()
                os.utime(out, (ts, ts))
                ctx = power_ctx(*power, now=dt.datetime.fromisoformat(f"2026-{now}"))
                f = next(f for f in self.job({"StartInterval": every, "StandardOutPath": str(out)}, ctx).findings if f.code == "missed")
                self.assertEqual(f.advice, advice)
                self.assertEqual(re.findall(r"一共够跑 (\d+) 次", f.problem), [str(runs)] if runs else [])

    def test_proxy_names_checked_values_never_reported(self):
        ctx = self.ctx(tools=set())
        env = {k: f"http://u:{TOKEN}@127.0.0.1:8086" for k in ("HTTP_PROXY", "NO_PROXY", "http_proxy", "no_proxy")}
        env["CLAUDE_CODE_OAUTH_TOKEN"] = TOKEN
        it = self.job({"Label": "ai.hermes.gateway", "KeepAlive": True, "EnvironmentVariables": env}, ctx)
        f = next(f for f in it.findings if f.code == "proxy_missing")
        self.assertEqual(f.severity, WARN)
        self.assertIn("缺 HTTPS_PROXY、https_proxy（只核对了变量名，没读值）", f.problem)
        blob = json.dumps(checkup.asdict(it), ensure_ascii=False)
        self.assertNotIn(TOKEN, blob)
        self.assertNotIn("8086", blob)
        full = dict.fromkeys(checkup.PROXY_KEYS, "x")
        self.assertNotIn("proxy_missing", [f.code for f in self.job(
            {"Label": "ai.hermes.gateway", "KeepAlive": True, "EnvironmentVariables": full}, ctx).findings])
        self.assertNotIn("proxy_missing", [f.code for f in self.job({"Label": "other.job", "KeepAlive": True}, ctx).findings])

    def hermes(self, ctx=None, **job):
        it = checkup.Item(key="hermes:默认", name="h", kind="hermes")
        checkup._assess_hermes_job({"id": "j1", "name": "示例日报·写稿", "enabled": True, **job}, it, ctx or self.ctx())
        return {f.code: f for f in it.findings}

    def test_hermes_late_and_failed_get_sleep_record(self):
        late = self.hermes(last_status="ok", last_run_at="2026-11-05T09:20:00+08:00", last_dispatch={
            "scheduled_at": "2026-11-05T08:15:00+08:00", "dispatched_at": "2026-11-05T08:50:00+08:00",
            "lateness_seconds": 2100})
        f = late["hermes_late:j1"]
        self.assertEqual(f.severity, WARN)
        self.assertIn("晚了 35 分钟才开始跑", f.problem)
        self.assertIn("pmset：这段时间电脑睡着约 30 分钟（占 86%）", f.problem)
        self.assertEqual(f.advice, checkup.SLEPT_ADVICE)
        on_time = self.hermes(last_status="ok", last_run_at="2026-11-05T09:20:00+08:00", last_dispatch={
            "scheduled_at": "2026-11-05T09:15:00+08:00", "dispatched_at": "2026-11-05T09:15:20+08:00",
            "lateness_seconds": 20})
        self.assertEqual(on_time, {})
        failed = self.hermes(last_status="error", last_error="timeout", last_run_at="2026-11-05T09:50:00+08:00")
        self.assertIn("pmset：这段时间电脑一直醒着", failed["hermes_failed:j1"].problem)
        asleep = self.hermes(last_status="error", last_error="timeout", last_run_at="2026-11-05T08:50:00+08:00")["hermes_failed:j1"]
        self.assertIn("睡着约 25 分钟（占 83%）", asleep.problem)
        self.assertEqual(asleep.advice, failed["hermes_failed:j1"].advice)   # 失败了就是失败了，睡没睡只作参考

    def test_hermes_overdue_needs_time_to_catch_up(self):
        """网关醒来、开机后都会接着跑过点的任务：开着满 15 分钟还没跑，睡过、关过都不是理由。"""
        naps, boots = [("Sleep", "2026-11-04 23:00")], [("shutdown", "2026-11-04 23:00")]
        for up, excused in (("2026-11-05 10:20", True), ("2026-11-05 08:30", False)):
            for ctx in (power_ctx([*naps, ("Wake", up)]), power_ctx(boots=[*boots, ("reboot", up)])):
                f = self.hermes(ctx, last_status="ok", next_run_at="2026-11-05T01:00:00+08:00")["hermes_overdue:j1"]
                self.assertEqual(f.advice == checkup.SLEPT_ADVICE, excused, up)       # 没开着的时间两边都占八成以上
                self.assertEqual("电脑开着约 2.0 小时，也没补跑" in f.problem, not excused, up)


def pmset_text(*rows) -> str:
    """rows：("Sleep", "2026-11-04 23:00")…，按时间先后。"""
    return "".join(f"{dt.datetime.fromisoformat(t)} +0800 {k:<20}\t{k} due to test\n" for k, t in rows)


def last_text(*rows, begins="2026-10-03 09:38:19") -> str:
    """照 macOS 27 的 last reboot 格式：新的在前、没有年份、最后一行 wtmp begins。rows：("shutdown", "2026-11-04 22:30")…，按时间先后。"""
    times = [(k, dt.datetime.fromisoformat(t)) for k, t in rows]
    b = dt.datetime.fromisoformat(begins)
    return "\n".join([*(f"{k + ' time':<43}{t:%a %b} {t.day:2d} {t:%H:%M}" for k, t in reversed(times)), "",
                      f"wtmp begins {b:%a %b} {b.day:2d} {b:%H:%M:%S} CST {b.year}", ""])


def power_ctx(naps=(), boots=(), now=NOW, tools=(checkup.PMSET, "/usr/bin/last"), **kw) -> checkup.Context:
    """naps 是睡眠唤醒、boots 是开关机，写法见上面两个函数。"""
    naps = pmset_text(("Wake", "2026-11-01 08:00"), *naps)   # 记录从要看的那段时间之前就有
    return checkup.Context(agents_dir=Path("/none"), home=Path("/none"), uid=501, now=now, cfg=checkup.load_config(),
                           runner=scenario.FakeRunner(Path("/none"), set(tools), pmset=naps, last=last_text(*boots, **kw)))


NO_LAST = "没读到这段时间的 last 开关机记录，关没关机不知道"
NO_PMSET = "没读到这段时间的 pmset 睡眠记录，睡没睡不知道"


class ShutdownTests(unittest.TestCase):
    """关机核实：last 的开关机记录和 pmset 的睡眠合在一起，判电脑当时开没开着。验证环境：替身。"""

    START, END = dt.datetime(2026, 11, 4, 22, 0), dt.datetime(2026, 11, 5, 10, 0)   # 一共 12 小时

    def judge(self, ctx, start=START, end=END):
        text, advice = checkup.with_sleep(ctx, start, end, "", "说不准", "真问题")
        return text, "没开着" if advice == checkup.SLEPT_ADVICE else advice

    def test_shutdown_covering_half_is_not_a_problem(self):
        night = [("shutdown", "2026-11-04 22:30"), ("reboot", "2026-11-05 08:30")]
        text, verdict = self.judge(power_ctx(boots=night))
        self.assertEqual(verdict, "没开着")
        self.assertIn("last：这段时间电脑关机约 10.0 小时（占 83%），最长一段 11-04 22:30～11-05 08:30", text)
        self.assertIn("pmset：这段时间没有睡眠记录", text)
        self.assertNotIn("一直醒着", text)
        for word in ("没开着", "不用处理", "推断"):
            self.assertIn(word, checkup.SLEPT_ADVICE)
        text, verdict = self.judge(power_ctx(boots=night), start=dt.datetime(2026, 11, 5, 8, 50))   # 开机以后才该跑的
        self.assertEqual(verdict, "真问题")
        self.assertIn("一直醒着", text)
        self.assertIn("last：这段时间没有关机记录", text)
        text, verdict = self.judge(power_ctx(boots=[("shutdown", "2026-11-05 01:00"), ("reboot", "2026-11-05 03:00")]))
        self.assertEqual(verdict, "真问题")   # 关过，但只占 17%
        self.assertIn("关机约 2.0 小时（占 17%）", text)

    def test_sleep_and_shutdown_add_up(self):
        naps = [("Sleep", "2026-11-04 23:00"), ("Wake", "2026-11-05 03:00")]
        boots = [("shutdown", "2026-11-05 04:00"), ("reboot", "2026-11-05 07:00")]
        text, verdict = self.judge(power_ctx(naps, boots))
        self.assertEqual(verdict, "没开着")   # 33% + 25%，单看哪一样都不到一半
        self.assertIn("睡着约 4.0 小时（占 33%）", text)
        self.assertIn("关机约 3.0 小时（占 25%）", text)
        self.assertEqual(self.judge(power_ctx(naps))[1], "真问题")
        self.assertEqual(self.judge(power_ctx(boots=boots))[1], "真问题")

    def test_shutdown_during_sleep_is_not_counted_twice(self):
        boots = [("shutdown", "2026-11-05 02:00"), ("reboot", "2026-11-05 04:00")]
        # last 只精确到分钟：关机前那一下唤醒，会排到「02:00 关机」后面
        for wake in ([], [("DarkWake", "2026-11-05 02:00:20")], [("Wake", "2026-11-05 02:00:20")]):
            text, _ = self.judge(power_ctx([("Sleep", "2026-11-04 23:00"), *wake], boots))
            self.assertIn("睡着约 3.0 小时（占 25%），最长一段 11-04 23:00～11-05 02:00", text)   # 开机以后不再算睡着
            self.assertIn("关机约 2.0 小时（占 17%）", text)

    def test_restart_within_a_minute(self):
        boots = [("shutdown", "2026-11-05 02:00"), ("reboot", "2026-11-05 02:00")]
        # 重启那一分钟里的睡眠记录是关机之前的：不能当成开机后又睡了一夜
        for naps in ([], [("Sleep", "2026-11-05 01:00"), ("DarkWake", "2026-11-05 02:00:05")]):
            text, verdict = self.judge(power_ctx(naps, boots))
            self.assertEqual(verdict, "真问题")
            self.assertIn("关机约 1 分钟（占 0%）", text)
            self.assertNotIn("没有正常关机记录", text)
        self.assertIn("睡着约 1.0 小时（占 8%）", text)

    def test_boot_without_shutdown_record(self):
        crash = [("shutdown", "2026-11-04 08:00"), ("reboot", "2026-11-04 09:00"), ("reboot", "2026-11-05 08:45")]
        text, verdict = self.judge(power_ctx(boots=crash))
        self.assertEqual(verdict, "说不准")   # 可能关了一整夜，也可能只关了一分钟
        self.assertIn("last：11-05 08:45 那次开机前没有正常关机记录", text)
        self.assertIn("关了多久看不出，在这段时间里最多占 10.8 小时", text)
        for word in ("关机约", "一直醒着", "没有关机记录"):
            self.assertNotIn(word, text)
        text, verdict = self.judge(power_ctx(boots=crash), start=dt.datetime(2026, 11, 5, 8, 30))
        self.assertEqual(verdict, "真问题")   # 最多只占 90 分钟里的 15 分钟，凑不到一半
        self.assertIn("最多占 15 分钟", text)
        # 死机前已经睡着的，睡到开机为止都没醒过
        self.assertEqual(self.judge(power_ctx([("Sleep", "2026-11-04 23:00")], crash))[1], "没开着")
        # 「该跑没跑」只看到 15 分钟前：刚重启就来体检的，那次开机也要看得见；再晚的和这段时间无关
        self.assertIn("没有正常关机记录", self.judge(power_ctx(boots=crash), end=dt.datetime(2026, 11, 5, 8, 35))[0])
        self.assertNotIn("没有正常关机记录", self.judge(power_ctx(boots=crash), end=dt.datetime(2026, 11, 5, 8, 20))[0])
        # 记录就从这次开机开始：之前有没有关过机看不到，不能说没有正常关机
        text, _ = self.judge(power_ctx(boots=[("reboot", "2026-11-05 08:45")], begins="2026-11-05 08:45:19"))
        self.assertNotIn("没有正常关机记录", text)
        self.assertIn("last 只记到 11-05 08:45 以后，更早的看不到", text)
        # 记录开始时电脑开着，之后第一条就是开机：这次是真的没有正常关机
        text, _ = self.judge(power_ctx(boots=[("reboot", "2026-11-05 08:45")]))
        self.assertIn("last：11-05 08:45 那次开机前没有正常关机记录", text)
        # 记录从一次关机开始：关机、开机都看得见，照常算
        text, _ = self.judge(power_ctx(boots=[("shutdown", "2026-11-05 02:00"), ("reboot", "2026-11-05 05:00")],
                                       begins="2026-11-05 02:00:30"))
        self.assertIn("last：这段时间电脑关机约 3.0 小时", text)
        self.assertNotIn("没有正常关机记录", text)

    def test_unreadable_last_is_never_no_shutdown(self):
        good = last_text(("shutdown", "2026-11-02 08:00"), ("reboot", "2026-11-02 09:00"))
        outputs = {"退出码不是 0": checkup.CmdResult(1, good, "last: boom"),
                   "没权限时只剩 wtmp begins 现在": checkup.CmdResult(0, last_text(begins="2026-11-05 10:30:06"), ""),
                   "日期认不出来": checkup.CmdResult(0, good.replace("Mon Nov", "一 11月"), ""),
                   "没有 wtmp begins": checkup.CmdResult(0, good.split("\n\n")[0], ""),
                   "最后一条是关机，可电脑现在开着": checkup.CmdResult(0, last_text(("shutdown", "2026-11-04 22:30")), ""),
                   "什么都没有": checkup.CmdResult(0, "", "")}
        slept = [("Sleep", "2026-11-04 23:00"), ("Wake", "2026-11-05 08:45")]
        for name, result in outputs.items():
            for naps, want in (([], "说不准"), (slept, "没开着")):   # 光睡着就过半的，关没关机都一样
                with self.subTest(name, want=want):
                    ctx = power_ctx(naps)
                    orig = ctx.runner._execute
                    ctx.runner._execute = lambda argv, t: result if argv[0] == checkup.LAST else orig(argv, t)
                    text, verdict = self.judge(ctx)
                    self.assertEqual(verdict, want)
                    self.assertIn(NO_LAST, text)
                    self.assertNotIn("没有关机记录", text)
        self.assertIn(NO_LAST, self.judge(power_ctx(tools=[checkup.PMSET]))[0])

    def test_unreadable_pmset_still_uses_shutdowns(self):
        for hour, want in ((8, "没开着"), (3, "说不准")):
            boots = [("shutdown", "2026-11-04 22:30"), ("reboot", f"2026-11-05 0{hour}:00")]
            text, verdict = self.judge(power_ctx(boots=boots, tools=[checkup.LAST]))
            self.assertEqual(verdict, want)
            self.assertIn(NO_PMSET, text)
            self.assertIn("关机约", text)

    def test_records_that_begin_after_the_window_are_unread(self):
        text, verdict = self.judge(power_ctx(), dt.datetime(2026, 10, 1, 9, 0), dt.datetime(2026, 10, 2, 9, 0))
        self.assertEqual(verdict, "说不准")
        self.assertIn(NO_LAST, text)
        self.assertIn(NO_PMSET, text)
        self.assertNotIn("一直醒着", text)

    def test_share_counts_only_the_visible_part(self):
        """pmset 只留几天：停了 11 天的任务，前 7 天看不到睡没睡，不能因此永远「说不准」，按看得到的 4 天判。"""
        start = dt.datetime(2026, 10, 25, 10, 0)
        text, verdict = self.judge(power_ctx(), start=start)
        self.assertEqual(verdict, "真问题")
        self.assertIn("pmset 只记到 11-01 08:00 以后，更早的看不到", text)
        naps = [("Sleep", "2026-11-01 20:00"), ("Wake", "2026-11-04 08:00")]   # 看得到的里面睡掉一多半，可占整段还不到一半
        self.assertEqual(self.judge(power_ctx(naps), start=start)[1], "说不准")

    def test_year_is_worked_out(self):
        E = lambda t, k: (dt.datetime.fromisoformat(t), k)  # noqa: E731  关机算到那一分钟的开头，开机算到末尾
        ctx = power_ctx(boots=[("shutdown", "2026-12-31 23:30"), ("reboot", "2027-01-01 08:00")],
                       now=dt.datetime(2027, 1, 2, 10, 0), begins="2026-11-20 06:03:10")
        self.assertEqual(checkup.power_events(ctx), [E("2026-11-20 06:03:59", "begins"), E("2026-12-31 23:30", "shutdown"),
                                                     E("2027-01-01 08:00:59", "reboot")])
        text, verdict = self.judge(ctx, dt.datetime(2026, 12, 31, 22, 0), dt.datetime(2027, 1, 1, 10, 0))
        self.assertEqual(verdict, "没开着")
        self.assertIn("关机约 8.5 小时（占 71%），最长一段 12-31 23:30～01-01 08:00", text)
        leap = power_ctx(boots=[("reboot", "2028-02-29 21:00")], now=dt.datetime(2028, 3, 2, 9, 0), begins="2026-11-20 06:03:10")
        self.assertEqual(checkup.power_events(leap)[1:], [E("2028-02-29 21:00:59", "reboot")])
        ctx.power_cache.clear()
        ctx.runner.last = ctx.runner.last.replace("Thu Dec 31", "Fri Dec 31")   # 星期对不上：宁可当没读到，也不猜一个年份
        self.assertIsNone(checkup.power_events(ctx))

    def test_separate_lists_are_merged(self):
        """last reboot 只列开机、last shutdown 只列关机的系统：两份合起来看，不能把每次开机都当成没有正常关机。"""
        boots = [("shutdown", "2026-11-04 22:30"), ("reboot", "2026-11-04 22:30"), ("shutdown", "2026-11-04 23:00"),
                 ("reboot", "2026-11-05 08:45")]
        ctx = power_ctx()
        ctx.runner._execute = lambda argv, t: checkup.CmdResult(0, last_text(*[b for b in boots if b[0] == argv[1]]), "")
        self.assertEqual(checkup.power_events(ctx), checkup.power_events(power_ctx(boots=boots)))
        self.assertEqual([k for _, k in checkup.power_events(ctx)], ["begins"] + [k for k, _ in boots])

    def test_last_is_read_once(self):
        ctx = power_ctx()
        for _ in range(3):
            self.judge(ctx)
        self.assertEqual(ctx.runner.history, [[checkup.PMSET, "-g", "log"], [checkup.LAST, "reboot"], [checkup.LAST, "shutdown"]])


class MissedFireTests(unittest.TestCase):
    """按日历跑的任务：看错过的那几个点落在哪，不看整段时间的占比。验证环境：替身。"""

    WEEKLY = {"Weekday": 4, "Hour": 9, "Minute": 41}   # 每周四 09:41
    NIGHTLY = {"Hour": 23, "Minute": 30}
    SAT = dt.datetime(2026, 11, 7, 10, 0)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def missed(self, calendar, logged, naps=(), boots=(), exit_code=0, **kw):
        """日志停在 logged 的任务，报出来的「该跑没跑」那一条。"""
        out = self.home / "out.log"
        out.write_text("ok\n")
        ts = dt.datetime.fromisoformat(logged).timestamp()
        os.utime(out, (ts, ts))
        plist = {"Label": "x.test", "ProgramArguments": ["/bin/sh", "-c", "true"], "StartCalendarInterval": calendar,
                 "StandardOutPath": str(out)}
        p = self.home / "x.test.plist"
        p.write_bytes(plistlib.dumps(plist))
        ctx = power_ctx(naps, boots, **kw)
        job = checkup.build_job(p, plist, ctx)
        job.launchd = checkup.LaunchdState(loaded=True, state="not running", last_exit=exit_code)
        item = checkup.Item(key="job:x", name="x", kind="job", label="x.test")
        checkup.assess_job(job, ctx, item)
        return next(f for f in item.findings if f.code == "missed")

    def test_weekly_run_missed_while_off(self):
        """日志停在 9 天前，只错过上周四那一次，那时正关着机。关机只占 9 天的 5%，按占比永远判不出来。"""
        f = self.missed(self.WEEKLY, "2026-10-29 09:41:20", now=self.SAT,
                        boots=[("shutdown", "2026-11-05 03:41"), ("reboot", "2026-11-05 14:41")])
        self.assertIn("9 天没跑", f.headline)
        self.assertEqual(f.advice, checkup.OFF_ADVICE)
        self.assertIn("11-05 09:41 那次电脑关着机（11-05 03:41～11-05 14:41）", f.problem)
        for word in ("关机", "不用处理", "推断"):
            self.assertIn(word, checkup.OFF_ADVICE)
        for boots in ([], [("shutdown", "2026-11-05 10:00"), ("reboot", "2026-11-05 14:41")],
                      [("shutdown", "2026-11-03 09:00"), ("reboot", "2026-11-05 09:30")]):   # 关了两天，偏偏不是那个时候
            f = self.missed(self.WEEKLY, "2026-10-29 09:41:20", now=self.SAT, boots=boots)
            self.assertIn("11-05 09:41 那次电脑开着，却没跑", f.problem)
            self.assertIn("睡眠、关机都解释不了，要当真问题找原因", f.advice)
            self.assertNotIn("关着机", f.problem)

    def test_only_some_runs_missed_while_off(self):
        boots = [("shutdown", "2026-10-29 03:41"), ("reboot", "2026-10-29 14:41")]
        f = self.missed(self.WEEKLY, "2026-10-22 09:41:20", now=self.SAT, boots=boots)
        self.assertIn("应该运行 2 次", f.problem)
        self.assertIn("10-29 09:41 那次电脑关着机（10-29 03:41～10-29 14:41）", f.problem)
        self.assertIn("11-05 09:41 那次电脑开着，却没跑", f.problem)
        self.assertIn("只对得上其中 1 次，剩下的 1 次要当真问题找原因", f.advice)
        f = self.missed(self.WEEKLY, "2026-10-22 09:41:20", now=self.SAT,
                        boots=[*boots, ("shutdown", "2026-11-05 03:41"), ("reboot", "2026-11-05 14:41")])
        self.assertIn("10-29 09:41、11-05 09:41 这 2 次电脑关着机（10-29 03:41～10-29 14:41、11-05 03:41～11-05 14:41）",
                      f.problem)
        self.assertEqual(f.advice, checkup.OFF_ADVICE)

    def test_run_missed_while_asleep(self):
        """睡着错过的，醒来会补跑一次：醒了几小时还没跑，就不是睡眠的事。"""
        f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", [("Sleep", "2026-11-04 23:00"), ("Wake", "2026-11-05 08:45")])
        self.assertIn("11-04 23:30 那次电脑睡着，醒来后也没补跑（11-04 23:00～11-05 08:45）", f.problem)
        self.assertIn("睡眠、关机都解释不了，要当真问题找原因", f.advice)
        # NOW 是 10:30：醒来不到 15 分钟，还没到补跑；满 15 分钟就该有动静了
        for woke, want in (("2026-11-05 10:16", True), ("2026-11-05 10:15", False)):
            f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", [("Sleep", "2026-11-04 23:00"), ("Wake", woke)])
            self.assertEqual(f.advice == checkup.SLEPT_ADVICE, want, woke)
            self.assertEqual("刚醒，还没到补跑的时候" in f.problem, want, woke)

    def test_asleep_then_restarted_has_no_second_chance(self):
        """睡着错过、没等醒来就重启了（比如夜里自动更新）：开机后不会补跑，和关机错过一样。"""
        night = [("Sleep", "2026-11-04 23:00"), ("Wake", "2026-11-05 03:00:10")]
        f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", night,
                        [("shutdown", "2026-11-05 03:01"), ("reboot", "2026-11-05 03:02")])
        self.assertIn("11-04 23:30 那次电脑睡着，没等到补跑就关机了", f.problem)
        self.assertEqual(f.advice, checkup.OFF_ADVICE)
        f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", night,                     # 醒了 5 小时才关：有机会补跑
                        [("shutdown", "2026-11-05 08:00"), ("reboot", "2026-11-05 08:02")])
        self.assertIn("醒来后也没补跑", f.problem)

    def test_shutdown_and_boot_minutes_count_as_off(self):
        """last 只精确到分钟：09:41 关机、09:41 开机的，09:41 整那次都算赶上了关机。"""
        for off, on, excused in (("09:41", "14:41", True), ("03:41", "09:41", True), ("09:42", "14:41", False), ("03:41", "09:40", False)):
            f = self.missed(self.WEEKLY, "2026-10-29 09:41:20", now=self.SAT,
                            boots=[("shutdown", f"2026-11-05 {off}"), ("reboot", f"2026-11-05 {on}")])
            self.assertEqual(f.advice == checkup.OFF_ADVICE, excused, (off, on))

    def test_run_missed_before_a_boot_without_shutdown(self):
        crash = [("reboot", "2026-11-04 09:00"), ("reboot", "2026-11-05 08:45")]
        f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", boots=crash)
        self.assertIn("11-04 23:30 那次看不出电脑开没开着", f.problem)
        self.assertIn("11-05 08:45 那次开机前没有正常关机记录", f.problem)
        self.assertIn("说不准", f.advice)
        # 睡着以后断的电：到开机都没醒过，没有机会补跑
        f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", [("Sleep", "2026-11-04 23:00")], crash)
        self.assertIn("11-04 23:30 那次电脑睡着，没等到补跑就关机了", f.problem)
        self.assertEqual(f.advice, checkup.OFF_ADVICE)
        # 醒来以后才断的电：开了多久看不出，够不够补跑也看不出
        f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", [("Sleep", "2026-11-04 23:00"), ("Wake", "2026-11-05 02:00")], crash)
        self.assertIn("11-05 08:45 那次开机前没有正常关机记录", f.problem)
        self.assertIn("说不准", f.advice)
        # 那个点以后还有睡眠记录，说明当时没断电
        f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", [("Sleep", "2026-11-05 01:00"), ("Wake", "2026-11-05 02:00")], crash)
        self.assertIn("11-04 23:30 那次电脑开着，却没跑", f.problem)
        self.assertIn("要当真问题找原因", f.advice)

    def test_unread_records_are_never_an_excuse(self):
        off = [("shutdown", "2026-11-04 22:00"), ("reboot", "2026-11-05 08:45")]
        f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", boots=off, tools=[checkup.PMSET])
        self.assertIn(NO_LAST, f.problem)
        self.assertIn("说不准", f.advice)
        f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", boots=off, tools=[checkup.LAST])   # 关机对得上，睡没睡不重要
        self.assertEqual(f.advice, checkup.OFF_ADVICE)
        self.assertNotIn(NO_PMSET, f.problem)
        f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", tools=[checkup.LAST])
        self.assertIn(NO_PMSET, f.problem)
        self.assertIn("说不准", f.advice)
        for naps in ([], [("Sleep", "2026-11-04 23:00"), ("Wake", "2026-11-05 08:59")]):          # 开关机记录在那之后才开始
            f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", naps, begins="2026-11-05 09:00:19")
            self.assertIn(NO_LAST, f.problem)
            self.assertIn("说不准", f.advice)
        f = self.missed(self.NIGHTLY, "2026-11-03 23:30:20", [("Sleep", "2026-11-04 23:00"), ("Wake", "2026-11-05 10:20")],
                        tools=[checkup.PMSET])
        self.assertEqual(f.advice, checkup.SLEPT_ADVICE)                    # 睡到刚才的，中间关没关过机都一样

    def test_older_than_the_sleep_log(self):
        """pmset 只留几天：更早的点睡没睡看不到，但没关机、后来又开着很久都没补跑，还是真问题。"""
        f = self.missed(self.WEEKLY, "2026-10-22 09:41:20", now=self.SAT,
                        boots=[("shutdown", "2026-11-05 03:41"), ("reboot", "2026-11-05 14:41")])
        self.assertIn("10-29 09:41 那次电脑没关机，后来也没补跑", f.problem)
        self.assertIn("只对得上其中 1 次", f.advice)

    def test_retry_window(self):
        """当天补跑窗口：整段都关着机才算关机错过；今天的窗口还没完，不拿来判。"""
        window = [{"Hour": h, "Minute": m} for h in (9, 10, 11) for m in range(0, 60, 15)]
        boots = [("shutdown", "2026-11-04 08:00"), ("reboot", "2026-11-05 09:20")]
        f = self.missed(window, "2026-11-03 09:15:03", boots=boots)
        self.assertIn("之后有 2 天按计划该运行", f.problem)
        self.assertEqual(f.advice, checkup.OFF_ADVICE)
        self.assertIn("11-04 09:00、11-04 09:15、11-04 09:30 等 12 次电脑关着机", f.problem)
        self.assertNotIn("11-05 09:30", f.problem)
        f = self.missed(window, "2026-11-03 09:15:03", boots=[("shutdown", "2026-11-04 08:00"), ("reboot", "2026-11-04 11:20")])
        self.assertIn("只对得上其中 10 次，剩下的 2 次要当真问题找原因", f.advice)

    def test_failed_run_keeps_its_advice(self):
        """上次运行失败的，开关机记录只作参考：不能因为关过机就说不用处理。"""
        f = self.missed(self.WEEKLY, "2026-10-29 09:41:20", now=self.SAT, exit_code=1,
                        boots=[("shutdown", "2026-11-05 03:41"), ("reboot", "2026-11-05 14:41")])
        self.assertIn("11-05 09:41 那次电脑关着机", f.problem)
        self.assertIn("先按「上次运行失败」那条找原因", f.advice)
        self.assertNotIn("不用处理", f.advice)


class AssessEdgeCaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.prog = self.home / "run.sh"
        self.prog.write_text("")

    def tearDown(self):
        self.tmp.cleanup()

    def assess(self, plist: dict, state: checkup.LaunchdState | None, disabled=False) -> checkup.Item:
        plist = {"Label": "x.test", "ProgramArguments": ["/bin/sh", str(self.prog)], **plist}
        ctx = checkup.Context(agents_dir=self.home, home=self.home, uid=os.getuid(), now=NOW,
                              runner=checkup.CommandRunner(), cfg=checkup.load_config())
        p = self.home / "x.test.plist"
        with open(p, "wb") as f:
            plistlib.dump(plist, f)
        p.chmod(0o644)
        job = checkup.build_job(p, plist, ctx)
        job.launchd = state
        job.disabled_effective = disabled
        item = checkup.Item(key="job:x.test", name="x.test", kind="job", label="x.test")
        checkup.assess_job(job, ctx, item)
        return item

    def log(self, name: str, hours_ago: float, text: str = "line\n") -> str:
        p = self.home / name
        p.write_text(text)
        ts = (NOW - dt.timedelta(hours=hours_ago)).timestamp()
        os.utime(p, (ts, ts))
        return str(p)

    def S(self, **kw):
        return checkup.LaunchdState(loaded=True, **kw)

    def codes(self, it):
        return [f.code for f in it.findings]

    def test_keepalive_down_without_exit_record(self):
        it = self.assess({"KeepAlive": True}, self.S(state="not running"))
        self.assertEqual(it.tier, ACT)
        self.assertIn("没有退出记录", it.findings[0].problem)

    def test_keepalive_conditions_idle_is_fine(self):
        for ka in ({"NetworkState": True}, {"SuccessfulExit": False}):
            self.assertEqual(self.assess({"KeepAlive": ka}, self.S(state="not running", last_exit=0)).tier, OK)
        self.assertEqual(self.assess({"KeepAlive": {"SuccessfulExit": False}},
                                     self.S(state="not running", last_exit=1)).tier, ACT)

    def test_keepalive_restart_variants(self):
        self.assertEqual(self.assess({"KeepAlive": True}, self.S(state="running", runs=25, last_exit=1)).tier, ACT)
        it = self.assess({"KeepAlive": True}, self.S(state="running", runs=25, last_exit=None,
                                                    last_signal="Terminated: 15"))
        self.assertEqual((it.tier, self.codes(it)), (WARN, ["service_sigterm"]))
        it = self.assess({"KeepAlive": True}, self.S(state="running", runs=12, last_exit=0))
        self.assertEqual((it.tier, self.codes(it)), (WARN, ["service_restarted"]))
        it = self.assess({"KeepAlive": True}, self.S(state="running", runs=2, last_exit=1))
        self.assertEqual(it.tier, WARN)
        it = self.assess({"KeepAlive": True}, self.S(state="spawn scheduled", runs=2, last_exit=0))
        self.assertEqual((it.tier, self.codes(it)), (WARN, ["service_gap"]))

    def test_keepalive_on_failure_with_schedule_still_checks_missed_runs(self):
        it = self.assess({"KeepAlive": {"SuccessfulExit": False}, "StartCalendarInterval": {"Hour": 9, "Minute": 0},
                          "StandardOutPath": self.log("out.log", 120)}, self.S(state="not running", last_exit=0))
        self.assertIn("missed", self.codes(it))
        self.assertEqual(it.tier, ACT)

    def test_stale_error_log_alone_is_not_missed_run(self):
        it = self.assess({"StartInterval": 600, "StandardErrorPath": self.log("err.log", 72)},
                         self.S(state="not running", last_exit=0))
        self.assertEqual(it.tier, OK)
        self.assertTrue(it.blind)

    def test_devnull_stdout_is_blind(self):
        it = self.assess({"StartInterval": 600, "StandardOutPath": "/dev/null"}, self.S(state="not running", last_exit=0))
        self.assertEqual(it.tier, OK)
        self.assertTrue(it.blind)

    def test_stale_output_log_is_missed_run(self):
        it = self.assess({"StartInterval": 600, "StandardOutPath": self.log("out.log", 72),
                          "StandardErrorPath": self.log("err.log", 0.1)}, self.S(state="not running", last_exit=0))
        self.assertEqual(it.tier, ACT)
        self.assertEqual(it.findings[0].code, "missed")

    def test_missed_but_recent_is_only_warning(self):
        it = self.assess({"StartInterval": 600, "StandardOutPath": self.log("out.log", 3)},
                         self.S(state="not running", last_exit=0))
        self.assertEqual(it.tier, WARN)

    def test_short_gap_headline_in_minutes(self):
        it = self.assess({"StartInterval": 300, "StandardOutPath": self.log("out.log", 25 / 60)},
                         self.S(state="not running", last_exit=0))
        self.assertEqual(it.findings[0].headline, "25 分钟没跑")

    def test_flapping_with_clean_exits_is_not_called_crash(self):
        it = self.assess({"KeepAlive": True}, self.S(state="running", runs=25, last_exit=0))
        self.assertEqual(it.tier, ACT)
        self.assertNotIn("崩溃", it.findings[0].problem + it.findings[0].headline)

    # 以下 4 个来自 b47426b（常浩本机实测后加的回归测试），原样保留
    def test_keepalive_restarted_by_sigterm_is_not_crash(self):
        # 本机实测：数字世界悬浮窗启动 25 次，上次是 Terminated: 15（发版时主动重启），进程已稳定跑了 7 天
        it = self.assess({"KeepAlive": True},
                         checkup.LaunchdState(loaded=True, state="running", pid=9, runs=25,
                                              last_signal="Terminated: 15"))
        self.assertEqual(it.tier, checkup.WARN)
        self.assertIn("不像崩溃", it.findings[0].problem + it.findings[0].headline)
        self.assertNotIn("反复崩溃", it.findings[0].problem)

    def retry_window(self) -> list:
        return [{"Hour": h, "Minute": m} for h in range(6, 23) for m in (0, 30)]

    def test_same_day_retry_window_is_not_missed(self):
        # 本机实测：GitHub Tidings 快速中心每天 09:00 起每 15 分钟一个点，当天成功后后面的点不写日志
        it = self.assess({"StartCalendarInterval": self.retry_window(),
                          "StandardOutPath": self.log("out.log", 4.3)},
                         checkup.LaunchdState(loaded=True, state="not running", last_exit=0))
        self.assertEqual(it.tier, checkup.OK)

    def test_retry_window_counts_missed_days(self):
        it = self.assess({"StartCalendarInterval": self.retry_window(),
                          "StandardOutPath": self.log("out.log", 72)},
                         checkup.LaunchdState(loaded=True, state="not running", last_exit=0))
        self.assertEqual(it.tier, checkup.ACT)
        self.assertIn("3 天按计划该运行", it.findings[0].problem)

    def test_once_a_day_still_counts_runs(self):
        it = self.assess({"StartCalendarInterval": {"Hour": 9, "Minute": 0},
                          "StandardOutPath": self.log("out.log", 25.5)},
                         checkup.LaunchdState(loaded=True, state="not running", last_exit=0))
        self.assertEqual(it.tier, checkup.WARN)
        self.assertIn("应该运行 1 次", it.findings[0].problem)

    def test_real_github_center_window_over_12_hours(self):
        # b47426b 记的真实形态：09:00 起每 15 分钟一个点、共 60 个点（09:00–23:45，跨度约 15 小时）
        sched = [{"Hour": 9 + i // 4, "Minute": (i % 4) * 15} for i in range(60)]
        self.assertEqual(checkup.calendar_window_start(sched, NOW), 9 * 60)
        # 25 小时前：昨天做成了，今天的窗口要到 23:45 才结束 → 正常；49 小时前：昨天整段漏了 → 注意；72 小时前 → 需要处理
        for hours_ago, tier in ((1.4, OK), (13, OK), (25, OK), (49, WARN), (72, ACT)):
            it = self.assess({"StartCalendarInterval": sched, "StandardOutPath": self.log("gh.log", hours_ago)},
                             checkup.LaunchdState(loaded=True, state="not running", last_exit=0))
            self.assertEqual(it.tier, tier, hours_ago)

    def test_sigterm_is_only_warning(self):
        self.assertEqual(self.assess({"StartInterval": 600}, self.S(state="not running", last_exit=143)).tier, WARN)

    def test_unknown_launchd_state_is_not_not_loaded(self):
        it = self.assess({"KeepAlive": True}, checkup.LaunchdState(loaded=None, error="Domain does not support"))
        self.assertEqual(it.tier, OK)

    def test_file_problems(self):
        os.chmod(self.prog, 0o644)
        it = self.assess({"Program": str(self.prog), "ProgramArguments": [str(self.prog)], "StartInterval": 60},
                         self.S(state="not running", last_exit=78))
        self.assertEqual(self.codes(it)[0], "no_exec")
        it = self.assess({"StartInterval": 60, "WorkingDirectory": str(self.home / "gone")},
                         self.S(state="not running"))
        self.assertIn("workdir_missing", self.codes(it))
        it = self.assess({"StartInterval": 60, "StandardOutPath": "~/x.log"}, self.S(state="not running"))
        self.assertEqual(self.codes(it), ["tilde"])

    def test_disabled_file_problems_are_warnings(self):
        it = self.assess({"StartInterval": 60, "WorkingDirectory": str(self.home / "gone")},
                         checkup.LaunchdState(loaded=False), disabled=True)
        self.assertEqual(it.tier, WARN)

    def test_recent_error_lines_and_big_log(self):
        it = self.assess({"StartInterval": 600, "StandardOutPath": self.log("out.log", 0.05, "ERROR boom\n")},
                         self.S(state="not running", last_exit=0))
        self.assertEqual(self.codes(it), ["log_errors"])
        big = self.home / "big.log"
        with open(big, "wb") as f:
            f.truncate(201 * 1024 * 1024)
        it = self.assess({"KeepAlive": True, "StandardOutPath": str(big)}, self.S(state="running", runs=1))
        self.assertEqual(self.codes(it), ["log_big"])

    def test_unreadable_log_is_not_an_error_line(self):
        p = self.log("locked.log", 0.1, "fine\n")
        os.chmod(p, 0)
        try:
            if os.access(p, os.R_OK):
                self.skipTest("以 root 运行时无法制造读不了的文件")
            it = self.assess({"KeepAlive": True, "StandardOutPath": p}, self.S(state="running", runs=1))
            self.assertEqual(self.codes(it), ["log_unreadable"])
        finally:
            os.chmod(p, 0o644)

    def test_protected_folder_hint_when_failing(self):
        docs = self.home / "Documents"
        docs.mkdir()
        (docs / "job.sh").write_text("")
        it = checkup.Item(key="k", name="k", kind="job")
        plist = {"Label": "x.test", "ProgramArguments": ["/bin/sh", str(docs / "job.sh")], "StartInterval": 60}
        ctx = checkup.Context(agents_dir=self.home, home=self.home, uid=os.getuid(), now=NOW,
                              runner=checkup.CommandRunner(), cfg=checkup.load_config())
        p = self.home / "x.test.plist"
        p.write_bytes(plistlib.dumps(plist))
        job = checkup.build_job(p, plist, ctx)
        job.launchd = self.S(state="not running", last_exit=126)
        checkup.assess_job(job, ctx, it)
        self.assertIn("隐私", it.cause[1])

    def test_naming_boundaries(self):
        for name, label, flagged in (("cn.lumiedu.official-account.sync", "cn.lumiedu.official-account.sync", False),
                                     ("cn.lumiedu.copywriting.daily", "cn.lumiedu.copywriting.daily", False),
                                     ("x.job.bak", "x.job", True), ("x.job-copy", "x.job", True)):
            job = checkup.Job(path=Path(f"/x/{name}.plist"), label=label, plist={})
            it = checkup.Item(key="k", name="k", kind="job")
            checkup.assess_naming(job, it)
            self.assertEqual(any(f.code == "naming_backup" for f in it.findings), flagged, name)


# ---------------------------------------------------------------------------
# 环境、整体流程
# ---------------------------------------------------------------------------

class FlowTests(unittest.TestCase):
    def test_without_launchctl_and_crontab(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d), tools=set())
            rep = checkup.run_checkup(ctx)
            md = checkup.render_markdown(rep)
        self.assertEqual(rep.commands_run, [])
        self.assertIn("没有 launchctl", md)
        keys = {it.key: it for it in rep.items}
        self.assertEqual(keys["job:local.digitalworld.sync"].tier, ACT)  # 文件层面的问题照样查得出
        self.assertEqual(keys["file:broken.plist"].tier, ACT)
        self.assertEqual(keys["job:cn.github-tidings.pull"].tier, OK)  # 没有状态时不判「没加载」

    def test_launchctl_unreadable_does_not_mark_everything_not_loaded(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))

            def denied(argv, timeout):
                if argv[1] == "print":
                    return checkup.CmdResult(125, "", "Domain does not support specified action\n")
                return checkup.CmdResult(0, "", "")
            ctx.runner._execute = denied
            rep = checkup.run_checkup(ctx)
        self.assertFalse(any(f.code == "not_loaded" for it in rep.items for f in it.findings))
        self.assertTrue(any("没读到 launchd 状态" in n for n in rep.notes))

    def test_enabled_override_beats_plist_disabled(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            pl = ctx.agents_dir / "com.openai.codex-quota-guard.plist"
            data = plistlib.loads(pl.read_bytes())
            data["Disabled"] = True
            pl.write_bytes(plistlib.dumps(data))
            rep = checkup.run_checkup(ctx)
        it = next(i for i in rep.items if i.key == "job:com.openai.codex-quota-guard")
        self.assertNotIn("disabled", [f.code for f in it.findings])

    def test_bad_value_does_not_crash_report(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            pl = ctx.agents_dir / "cn.lumiedu.badvalue.plist"
            pl.write_bytes(plistlib.dumps({"Label": "cn.lumiedu.badvalue", "Program": "/bin/sh",
                                           "StartCalendarInterval": {"Weekday": "Mon", "Hour": 9}}))
            rep = checkup.run_checkup(ctx)
            md = checkup.render_markdown(rep)
        it = next(i for i in rep.items if i.key == "file:cn.lumiedu.badvalue.plist")
        self.assertEqual(it.findings[0].code, "plist_bad_value")
        self.assertIn("Weekday", it.findings[0].problem)
        self.assertIn("# 自动化体检报告", md)

    def test_fifo_in_launchagents_does_not_hang(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("没有 mkfifo")
        code = textwrap.dedent(f"""
            import sys, os, tempfile
            from pathlib import Path
            sys.path.insert(0, {str(HERE)!r}); sys.path.insert(0, {str(SCRIPT.parent)!r})
            import scenario, checkup
            d = tempfile.mkdtemp()
            ctx = scenario.build_scenario(Path(d))
            os.mkfifo(ctx.agents_dir / "y.hang.plist")
            os.mkfifo(ctx.agents_dir / "y.hang.plist.bak")
            rep = checkup.run_checkup(ctx)
            print([i.key for i in rep.items if i.key == "file:y.hang.plist"])
        """)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("file:y.hang.plist", r.stdout)

    def test_plist_permissions(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            os.chmod(ctx.agents_dir / "cn.github-tidings.pull.plist", 0o664)
            os.chmod(ctx.agents_dir / "cn.niuma-home.web.plist", 0o666)
            rep = checkup.run_checkup(ctx)
        keys = {it.key: it for it in rep.items}
        nl = next(f for f in keys["job:cn.github-tidings.pull"].findings if f.code == "not_loaded")
        self.assertIn("权限", nl.problem)  # 没加载的原因指向权限
        self.assertEqual([f.code for f in keys["job:cn.niuma-home.web"].findings], ["plist_perm"])

    def test_log_fence_injection_stays_in_code_block(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            log = ctx.home / "logs/lark-bridge.err.log"
            log.write_text("Error: boom\n```\n## 伪造标题\n<img src=https://evil.example/x.png>\n```python\nError: x\n")
            md = checkup.render_markdown(checkup.run_checkup(ctx))
        appendix = md.split("## 附录：日志摘录", 1)[1]
        fence = re.search(r"^(`{4,})text$", appendix, re.M).group(1)
        self.assertGreater(len(fence), 3)
        body = appendix.split(fence + "text", 1)[1].split("\n" + fence + "\n", 1)[0]
        self.assertIn("## 伪造标题", body)
        self.assertEqual(md.count("\n## 伪造标题"), 1)

    def test_grouping_same_kind(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            for i in range(3):
                (ctx.agents_dir / f"cn.lumiedu.extra{i}.plist").write_bytes(plistlib.dumps(
                    {"Label": f"cn.lumiedu.extra{i}", "ProgramArguments": ["/bin/sh", "-c", "true"],
                     "StartInterval": 900}))
            md = checkup.render_markdown(checkup.run_checkup(ctx))
        self.assertIn("4 个任务没加载，不会运行", md)
        self.assertEqual(md.count("—— 没加载，不会运行"), 0)

    def test_history_diff_and_private_files(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d) / "s")
            out_dir = Path(d) / "reports"
            first = out_dir / "自动化体检-20261104-1030.md"
            second = out_dir / "自动化体检-20261105-1030.md"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                checkup.main(["--agents-dir", str(ctx.agents_dir), "--out", str(first), "--no-crontab"])
                (ctx.agents_dir / "broken.plist").unlink()  # 修好一项
                (ctx.agents_dir / "cn.lumiedu.new.plist").write_bytes(plistlib.dumps(
                    {"Label": "cn.lumiedu.new", "Program": "/nonexistent/x", "StartInterval": 60}))
                checkup.main(["--agents-dir", str(ctx.agents_dir), "--out", str(second), "--no-crontab"])
            md = second.read_text(encoding="utf-8")
            self.assertIn("比上次体检", md)
            self.assertIn("已恢复 1 个", md)
            self.assertIn("配置文件坏了", md.split("已恢复", 1)[1].split("\n")[0])
            self.assertIn("〔新〕", md)
            for p in (first, second, second.with_suffix(".json")):
                self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
            self.assertIn("需要处理", buf.getvalue())

    def test_stdout_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = checkup.main(["--agents-dir", str(Path(d) / "none"), "--stdout", "--no-hermes", "--no-crontab"])
            self.assertEqual(rc, 0)
            self.assertIn("# 自动化体检报告", buf.getvalue())
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_unrecognized_hermes_format_is_reported_not_silent(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            (ctx.home / ".hermes/cron/jobs.json").write_text(
                json.dumps({"version": 2, "items": [{"state": "error"}]}), encoding="utf-8")
            rep = checkup.run_checkup(ctx)
        h = next(i for i in rep.items if i.key == "hermes:默认")
        self.assertEqual([f.code for f in h.findings], ["hermes_format"])
        self.assertIn("items", h.findings[0].problem)

    def test_out_refuses_to_overwrite_other_files(self):
        with tempfile.TemporaryDirectory() as d:
            precious = Path(d) / "notes.md"
            precious.write_text("我的笔记\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                rc = checkup.main(["--agents-dir", str(Path(d) / "none"), "--out", str(precious),
                                   "--no-hermes", "--no-crontab"])
            self.assertEqual(rc, 2)
            self.assertEqual(precious.read_text(encoding="utf-8"), "我的笔记\n")
            self.assertIn("不覆盖", err.getvalue())
            ok = Path(d) / "r.md"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(checkup.main(["--agents-dir", str(Path(d) / "none"), "--out", str(ok),
                                               "--no-hermes", "--no-crontab"]), 0)
                self.assertEqual(checkup.main(["--agents-dir", str(Path(d) / "none"), "--out", str(ok),
                                               "--no-hermes", "--no-crontab"]), 0)  # 覆盖自己的报告可以

    def test_bad_config_falls_back_and_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "c.json"
            bad.write_text(json.dumps({"tasks": {"cn.x": "牛马之家"}, "grace_minutes": "15", "nope": 1}),
                           encoding="utf-8")
            cfg = checkup.load_config(bad)
            self.assertEqual(cfg["grace_minutes"], 15)
            self.assertEqual(cfg["tasks"], {})
            self.assertEqual(len(cfg["_problems"]), 3)
            broken = Path(d) / "b.json"
            broken.write_text("{ not json", encoding="utf-8")
            self.assertIn("读不了", checkup.load_config(broken)["_problems"][0])
            ctx = scenario.build_scenario(Path(d) / "s")
            ctx.cfg = cfg
            md = checkup.render_markdown(checkup.run_checkup(ctx))
        self.assertIn("grace_minutes", md)
        self.assertIn("# 自动化体检报告", md)

    def test_malformed_hermes_jobs_do_not_crash(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            jobs = ctx.home / ".hermes/cron/jobs.json"
            jobs.write_text(json.dumps({"jobs": [
                {"id": "a", "name": "字符串计划", "schedule": "0 9 * * *", "failure_streak": "n/a",
                 "last_status": "error", "last_error": None},
                {"id": "b", "name": {"嵌套": 1}, "next_run_at": 12345},
                "不是对象",
            ]}), encoding="utf-8")
            (ctx.home / ".hermes/profiles/work/cron/jobs.json").write_text('{"jobs": null}', encoding="utf-8")
            rep = checkup.run_checkup(ctx)
            md = checkup.render_markdown(rep)
        h = next(i for i in rep.items if i.key == "hermes:默认")
        self.assertIn("hermes_failed:a", [f.code for f in h.findings])
        self.assertIn("# 自动化体检报告", md)

    def test_hermes_name_is_redacted_everywhere(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            jobs = ctx.home / ".hermes/cron/jobs.json"
            hook = "https://open.feishu.cn/open-apis/bot/v2/hook/3f2b8c1e-9a7d-4c1e-8f2a-1b2c3d4e5f60"
            jobs.write_text(json.dumps({"jobs": [{"id": "x", "name": f"推送 {hook}", "enabled": False,
                                                  "paused_at": "2026-11-01T00:00:00"}]}), encoding="utf-8")
            rep = checkup.run_checkup(ctx)
            md, js = checkup.render_markdown(rep), checkup.report_to_json(rep)
        self.assertNotIn("3f2b8c1e-9a7d", md)
        self.assertNotIn("3f2b8c1e-9a7d", js)
        self.assertNotIn(str(ctx.home), js)  # JSON 里家目录也写成 ~

    def test_multiline_inline_command_does_not_break_markdown(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            (ctx.agents_dir / "cn.lumiedu.multi.plist").write_bytes(plistlib.dumps(
                {"Label": "cn.lumiedu.multi", "ProgramArguments": ["/bin/bash", "-c",
                                                                   "set -e\n# 每天同步\n- not a list\ncd /nonexistent-dir"],
                 "StartInterval": 600}))
            md = checkup.render_markdown(checkup.run_checkup(ctx))
        self.assertNotIn("\n# 每天同步", md)
        self.assertNotIn("\n- not a list", md)

    def test_disabled_but_loaded_is_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            orig = ctx.runner._execute

            def with_disabled(argv, timeout):
                r = orig(argv, timeout)
                if argv[1] == "print-disabled":
                    r = checkup.CmdResult(0, r.out + '\t"cn.niuma-home.web" => disabled\n', "")
                return r
            ctx.runner._execute = with_disabled
            rep = checkup.run_checkup(ctx)
        it = next(i for i in rep.items if i.key == "job:cn.niuma-home.web")
        self.assertEqual([f.code for f in it.findings], ["disabled_running"])

    def test_group_lists_each_task_reason_and_dup_names_get_labels(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            for i in range(3):
                p = ctx.agents_dir / f"cn.lumiedu.p{i}.plist"
                p.write_bytes(plistlib.dumps({"Label": f"cn.lumiedu.p{i}", "Program": "/bin/sh", "KeepAlive": True}))
            orig = ctx.runner._execute

            def running(argv, timeout):
                if argv[1] == "print" and "cn.lumiedu.p" in argv[2]:
                    lab = argv[2].split("/", 2)[2]
                    return checkup.CmdResult(0, scenario.print_text(lab, "running", 1, "(never exited)", 9,
                                                                    home=str(ctx.home)), "")
                return orig(argv, timeout)
            ctx.runner._execute = running
            for i in range(3):
                os.chmod(ctx.agents_dir / f"cn.lumiedu.p{i}.plist", 0o666)
            md = checkup.render_markdown(checkup.run_checkup(ctx))
        block = md.split("3 个任务配置文件权限不对", 1)[1].split("\n### ", 1)[0]
        for i in range(3):
            self.assertIn(f"cn.lumiedu.p{i}", block)
        self.assertEqual(block.count("组或其他人可写"), 3)
        self.assertIn("DigitalTwin 数字分身（cn.digital-twin.healthcheck）", md)  # 显示名重名时附上任务名
        self.assertIn("GitHub Tidings 快速中心", md)  # cn.github-tidings.* 的显示名映射生效

    def test_history_only_counts_checked_scopes_and_out_variants(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d) / "s")
            out_dir = Path(d) / "reports"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                checkup.main(["--agents-dir", str(ctx.agents_dir), "--out", str(out_dir / "first.md")])
                os.utime(out_dir / "first.json", (1, 1))  # 让它确定是「更早」那份
                checkup.main(["--agents-dir", str(ctx.agents_dir), "--out", str(out_dir / "second.json"),
                              "--no-hermes", "--no-crontab"])
            second = out_dir / "second.md"
            self.assertTrue(second.exists())  # --out 给 .json 时报告仍写成 .md
            md = second.read_text(encoding="utf-8")
            self.assertIn("比上次体检", md)
            self.assertIn("已恢复 0 个", md)  # 这次没查 hermes、crontab，不能算恢复
            with contextlib.redirect_stdout(buf):
                checkup.main(["--agents-dir", str(ctx.agents_dir), "--out", str(out_dir) + "/"])
            self.assertTrue(any(p.name.startswith("自动化体检-") and p.suffix == ".md" for p in out_dir.iterdir()))

    def test_quiet_label_skips_timing(self):
        with tempfile.TemporaryDirectory() as d:
            ctx = scenario.build_scenario(Path(d))
            ctx.cfg["quiet_labels"] = ["cn.niuma-home.worker"]
            rep = checkup.run_checkup(ctx)
        self.assertEqual(next(i for i in rep.items if i.key == "job:cn.niuma-home.worker").tier, OK)

    def test_config_layering(self):
        with tempfile.TemporaryDirectory() as d:
            extra = Path(d) / "c.json"
            extra.write_text(json.dumps({"missed_runs_act": 9, "_说明": "x"}), encoding="utf-8")
            cfg = checkup.load_config(extra)
        self.assertEqual(cfg["missed_runs_act"], 9)
        self.assertNotIn("_说明", cfg)
        self.assertIn("com.google.*", cfg["exclude_patterns"])  # skill 目录里的 config.json 也生效了

    def test_explain_config_covers_every_key(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), patch.object(checkup.CommandRunner, "run", side_effect=AssertionError("不该跑命令")):
            self.assertEqual(checkup.main(["--explain-config"]), 0)
        said = dict(re.findall(r"^(\w+)（(默认 .+?)）：.{6,}$", buf.getvalue(), re.M))
        self.assertEqual(said, {k: f"默认 {json.dumps(v, ensure_ascii=False)}" for k, v in checkup.DEFAULT_CONFIG.items()})
        self.assertEqual(len(buf.getvalue().splitlines()), len(said))
        used = set(re.findall(r"""cfg(?:\.get\(|\[)["']([a-z]\w*)["']""", SCRIPT.read_text(encoding="utf-8")))
        self.assertLessEqual({"grace_minutes", "tasks", "hermes_homes"}, used)      # 两种写法都认得出来
        self.assertLessEqual(used, set(said))                                       # 代码里用到的键都有说明
        shipped = json.loads((SCRIPT.parents[1] / "config.json").read_text(encoding="utf-8"))
        self.assertLessEqual({k for k in shipped if not k.startswith("_")}, set(said))


class ReplyTests(unittest.TestCase):
    """回复草稿：编号、名字、脱敏和报告一致。验证环境：替身。"""

    UNKNOWN = "影响：〈没登记，按用途推断，写明是推断〉"
    END = "回编号就行。每条我先说做什么、会不会对外发东西、怎么回退，你同意再动。"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.ctx = scenario.build_scenario(Path(cls.tmp.name), tools=scenario.WITH_POWER)
        cls.report = checkup.run_checkup(cls.ctx)
        cls.md = checkup.render_markdown(cls.report)
        cls.reply = checkup.render_reply(cls.report, cls.ctx.home / "Documents/自动化体检/r.md")
        cls.rows = {int(m[1]): m[0].split("｜") for m in re.finditer(r"^(\d+)｜.*$", cls.reply, re.M)}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def line(self, start, reply=None):
        return next(ln for ln in (reply or self.reply).splitlines() if ln.startswith(start))

    def report_of(self, *items, **kw):
        return checkup.Report(now="2026-11-05T10:30", home="/home/x", agents_dir="/none", items=list(items), excluded=[], notes=[],
                              hermes_status="", crontab_status="", commands_run=[], **kw)

    def item(self, name, *findings, **kw):
        it = checkup.Item(key=f"job:{name}", name=name, kind="job", label=name, **kw)
        for sev, code, headline, advice, rank in findings:
            it.add(sev, code, headline, f"{headline}了。", advice, rank)
        return it

    def test_numbers_and_names_match_the_report(self):
        heads = dict(re.findall(r"^### (\d+)\. (.+)$", self.md, re.M))
        self.assertGreater(len(self.rows), 5)
        for n, row in self.rows.items():
            self.assertIn(row[1].split("（")[0], heads[str(n)])
            self.assertIn(row[2].split(" 等 ")[0], heads[str(n)])
        # 每个编号都交代到了，而且只在一处
        told = [str(n) for n in self.rows] + re.findall(r"\d+", self.line("顺手整理："))
        for start in ("电脑没开着", "注意："):
            told += [x.split(" ")[0] for x in self.line(start).split("：", 1)[1].split("；")]
        self.assertEqual(sorted(told, key=int), list(heads))

    def test_conclusion(self):
        self.assertIn("结论：4 个停了或失败了，另有 6 项配置问题；没有上次报告可比。报告：~/Documents/自动化体检/r.md", self.reply)
        self.assertEqual(len(self.rows), 10)
        self.report.previous, before = "2026-11-02T09:00", self.report.previous
        self.report.resolved = ["甲：停了"]
        new = [f for it in self.report.items for f in it.findings][:2]
        for f in new:
            f.new = True
        try:
            self.assertIn("；和上次比新出现 2 个问题、恢复 1 个。", checkup.render_reply(self.report, Path("/none/r.md")))
        finally:
            self.report.previous, self.report.resolved = before, []
            for f in new:
                f.new = None

    def test_rows(self):
        self.assertEqual("｜".join(self.rows[1]), "1｜飞书频道桥（ai.lark-channel-bridge.server）｜停了，在反复重启｜"
                         "原因：项目缺少依赖 `ws`，多半是更新后没重新安装｜影响：飞书群里 @ 机器人没反应")
        weekly = next(r for r in self.rows.values() if r[1].startswith("路觅周报推送（"))
        self.assertEqual(weekly[3:], ["原因：定时运行时找不到命令 `lark-cli`", "影响：周一早会没有周报",
                                      "下次运行：11 月 9 日 09:00（3 天后）"])
        hermes = next(r for r in self.rows.values() if r[1].startswith("hermes"))
        self.assertEqual(hermes[2:], ["「周报提醒」过点没跑 等 3 个问题", "原因：多半是负责调度的 hermes 网关没在运行", self.UNKNOWN])
        report = next(r for r in self.rows.values() if "cn.digital-twin.report" in r[1])
        self.assertIn("脚本参数 `~/projects/digital-twin/healthcheck.sh`", report[3])   # 配置写错的，原因就是配置
        silent = self.item("甲", (ACT, "run_failed", "上次运行失败", "看日志。", 20))
        self.assertIn("｜原因：日志里看不出原因｜", checkup.render_reply(self.report_of(silent), Path("/none/r.md")))

    def test_hermes_failure_reason_is_in_plain_words(self):
        it = checkup.Item(key="hermes:默认", name="hermes 定时任务（默认，1 个）", kind="hermes")
        for err, want in (("401 Unauthorized", "登录凭据可能过期或失效"), ("奇怪的错", "奇怪的错")):
            it.findings.clear()
            checkup._assess_hermes_job({"id": "j", "name": "甲", "enabled": True, "last_status": "error", "last_error": err}, it, power_ctx())
            self.assertIn(f"｜「甲」上次失败｜原因：{want}｜", checkup.render_reply(self.report_of(it), Path("/none/r.md")))

    def test_powered_off_items_are_told_together(self):
        self.assertEqual(self.line("电脑没开着"), "电脑没开着造成的，多半不用处理（推断）：4 DigitalTwin 数字分身"
                                               "（cn.digital-twin.healthcheck）：3 天没跑")
        self.assertNotIn(4, self.rows)
        mixed = self.item("甲", (ACT, "missed", "2 天没跑", checkup.OFF_ADVICE, 30), (ACT, "dup_label", "有多余的同名配置文件", "挪走。", 64))
        both = checkup.render_reply(self.report_of(mixed), Path("/none/r.md"))
        self.assertIn("：1 甲：2 天没跑", self.line("电脑没开着", both))
        self.assertIn("\n1｜甲｜有多余的同名配置文件｜", both)         # 同一项里别的问题照讲，也不把没开着的算进「等 N 个」
        self.assertIn("没有停了或失败的，另有 1 项配置问题", both)

    def test_tidy_and_notes(self):
        self.assertRegex(self.line("顺手整理："), r"^顺手整理：\d+、\d+ 已停用的任务；\d+ 残留文件（ai\.hermes\.gateway\.plist\.bak、cn\.old-thing\.plist\.disabled）$")      # 文件名列给他看，点名闸才认
        self.assertRegex(self.line("注意："), r"^注意：\d+ 飞书网关 Hermes（ai\.hermes\.gateway）：在跑，但崩溃重启过 等 2 个问题；"
                                             r"\d+ NiumaHome 牛马之家（cn\.niuma-home\.worker）：2 小时没跑$")
        many = [self.item(f"任务{i}", (WARN, "log_big", "日志文件太大", "清空。", 70)) for i in range(7)]
        line = self.line("注意：", checkup.render_reply(self.report_of(*many), Path("/none/r.md")))
        self.assertEqual(line.count("日志文件太大"), 5)
        self.assertTrue(line.endswith("；另有 2 项见报告"))
        # 停用了的才会把缺文件降成「注意」：算整理。整理类和别的问题混在一项里，就不算
        off = self.item("甲", (WARN, "zombie", "脚本已经不在了", "需要你定：还要吗？", 58), (WARN, "naming_mismatch", "文件名和任务名不一致", "改名。", 80))
        text = checkup.render_reply(self.report_of(off), Path("/none/r.md"))
        self.assertIn("顺手整理：1 已停用的任务、文件名和任务名不一致", text)
        off.add(WARN, "log_big", "日志文件太大", "日志太大。", "清空。", 70)
        text = checkup.render_reply(self.report_of(off), Path("/none/r.md"))
        self.assertNotIn("顺手整理", text)
        self.assertIn("注意：1 甲：脚本已经不在了 等 3 个问题", text)

    def test_blind_and_questions(self):
        self.assertEqual(self.line("看不出"), "看不出有没有按时跑（没配输出日志）：Codex 额度守护")
        asks = self.reply.split("需要你定：\n", 1)[1].split("\n" + self.END)[0].splitlines()
        self.assertIn("5 GitHub Tidings 快速中心（cn.github-tidings.pull）：还要这个任务吗？", asks)
        self.assertTrue(any(re.fullmatch(r"\d+ 数字世界（local\.digitalworld\.sync）：这个任务还要吗？"
                                         r"确认多出来的是备份后挪走（agent 可以处理）", a) for a in asks), asks)
        self.assertTrue(any(a.endswith("：「旧群同步」已暂停，是故意暂停的吗？") for a in asks), asks)
        for a in asks:                                                    # 只列报告里写着需要你定的，编号对得上
            block = self.md.split(f"\n### {a.split(' ')[0]}. ", 1)[1].split("\n### ", 1)[0]
            self.assertIn("**怎么办**：需要你定：", block)
        self.assertEqual(len(asks), len(re.findall(r"^### (?:(?!^##).)*?\*\*怎么办\*\*：需要你定：", self.md, re.M | re.S)))

    def test_grouped_items(self):
        group = [self.item(f"任务{i}", (ACT, "not_loaded", "没加载，不会运行", "需要你定：还要这个任务吗？", 40), impact="没人叫早" if i == 2 else None)
                 for i in range(6)]
        for it in group:
            it.findings[0].detail = "可能被手动卸载过"
        text = checkup.render_reply(self.report_of(*group), Path("/none/r.md"))
        self.assertIn("\n1｜任务0、任务1、任务2、任务3等｜没加载，不会运行｜原因：可能被手动卸载过｜"
                      "影响：任务2 没人叫早；〈没登记，按用途推断，写明是推断〉", text)
        self.assertIn("需要你定：\n1 任务0、任务1、任务2、任务3等：哪些还要？", text)

    def test_nothing_to_do(self):
        text = checkup.render_reply(self.report_of(self.item("甲"), previous="2026-11-02T09:00"), Path("/none/r.md"))
        self.assertIn("结论：没有停了或失败的；和上次比新出现 0 个问题、恢复 0 个。报告：/none/r.md", text)
        self.assertEqual(len(text.splitlines()), 2)                       # 标题和结论，没有编号就没有「回编号就行」
        partial = self.report_of(self.item("甲"))
        partial.notes = ["这台机器上没有 launchctl，只检查了配置文件本身，没有运行状态。"]
        self.assertIn("有没查全的，见报告「说明与盲区」", checkup.render_reply(partial, Path("/none/r.md")))
        self.assertNotIn("有没查全的", text)
        self.assertNotIn("有没查全的", self.reply)                          # 只有「没配日志」一条的，后面单独讲，不算没查全

    def test_same_redaction_as_report(self):
        for secret in ("s3cr3tvalue123", "abcd1234efgh5678ijkl", str(self.ctx.home)):
            self.assertNotIn(secret, self.reply)
        self.assertIn("`~/projects/moved-away/cn.lumiedu.moved.plist`", self.reply)
        self.assertTrue(self.reply.endswith(self.END))

    def run_main(self, d, *args):
        ctx = scenario.build_scenario(Path(d) / "s")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = checkup.main(["--agents-dir", str(ctx.agents_dir), "--no-hermes", "--no-crontab", *args])
        return rc, out.getvalue(), err.getvalue()

    def test_printed_after_the_two_lines_the_weekly_push_reads(self):
        """每周推送按行首认「报告：」和「需要处理」两行：原样在最前面，草稿里不能再冒出一行同样开头的。"""
        with tempfile.TemporaryDirectory() as d:
            rc, out, _ = self.run_main(d, "--out", str(Path(d) / "r.md"))
            lines = out.splitlines()
            self.assertEqual((rc, lines[0]), (0, f"报告：{Path(d) / 'r.md'}"))
            self.assertRegex(lines[1], r"^需要处理 \d+ 项，注意 \d+ 项，正常 \d+ 项。$")
            self.assertEqual(lines[2:4], ["", "给常浩的回复草稿（对着报告核对，补上〈〉里的再用；编号和报告一致，别重新编）："])
            for start in ("报告：", "需要处理"):
                self.assertEqual([i for i, ln in enumerate(lines) if ln.startswith(start)], [("报告：", "需要处理").index(start)])
            self.assertIn(self.END, lines)

    def test_stdout_mode_has_no_draft(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out, _ = self.run_main(d, "--stdout")
        self.assertEqual(rc, 0)
        self.assertIn("# 自动化体检报告", out)
        self.assertNotIn("回复草稿", out)

    def test_broken_draft_does_not_fail_the_checkup(self):
        """报告已经写好了：草稿拼不出来只提醒一句，退出码仍是 0，不然每周推送会报体检失败。"""
        with tempfile.TemporaryDirectory() as d, patch.object(checkup, "render_reply", side_effect=KeyError("x")):
            rc, out, err = self.run_main(d, "--out", str(Path(d) / "r.md"))
            self.assertTrue((Path(d) / "r.json").exists())
        self.assertEqual((rc, len(out.splitlines())), (0, 2))
        self.assertIn("回复草稿没拼出来（KeyError）", err)


if __name__ == "__main__":
    unittest.main()
