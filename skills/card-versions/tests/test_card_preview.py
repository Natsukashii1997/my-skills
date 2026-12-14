"""临时 HOME 与纯合成命令，不使用系统的飞书程序。"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "scripts"), str(HERE)]
import card_preview as cp
import make_fixture as fx


def card(title="日报", n=3, button=False):
    c = fx.daily_card()
    c["header"]["title"]["content"] = title
    c["body"]["elements"] = [fx.md("段落") for _ in range(n)]
    if button:
        c["body"]["elements"].append({"tag":"button","text":{"tag":"plain_text","content":"推荐"},
                                      "value":{"x":1},"behaviors":[{"type":"callback"}]})
    return c


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        self.root = fx.build(self.tmp, chosen=True)
        self.log = self.root / "evidence/calls.jsonl"
        self.out = self.tmp / "receipts"
        home = self.root / "offline"
        self.env = {"HOME":str(home), "PATH":str(self.root / "bin")}

    def write(self, name, obj):
        p = self.tmp / name
        p.write_text(json.dumps(obj))
        return str(p)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(s) for s in self.log.read_text().splitlines() if "+messages-send" in s]

    def run_cli(self, argv, mode="ok"):
        out, err = io.StringIO(), io.StringIO()
        (self.log.parent/"test-mode").write_text(mode)
        with patch.dict(os.environ, self.env, clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = cp.main(argv)
        return result, out.getvalue(), err.getvalue()

    def send(self, files, mode="ok", extra=()):
        argv = ["send","--out",str(self.out)]
        if "--dry-run" not in extra:
            argv.append("--send-to-self")
        for p in files:
            argv += ["--card",str(p)]
        return self.run_cli(argv + list(extra), mode)


class Preview(Base):
    def test_reject_used_dir(self):
        with self.assertRaises(FileExistsError):
            fx.build(self.tmp)

    def test_limits(self):
        self.assertFalse(cp.inspect(card(n=199))[0])
        self.assertTrue(cp.inspect(card(n=180))[1])
        too_many = card(n=199)
        too_many["body"]["elements"].append({"tag":"column","elements":[fx.md("x")]})
        self.assertTrue(cp.inspect(too_many)[0])

    def test_static_only(self):
        for c in [card("   "),card("【预览 乙】"),card(n=0),card(n=200),{},[]]:
            self.assertTrue(cp.inspect(c)[0])
        for node in [{"tag":"form"},{"tag":"markdown","content":"[go](link)"},{"tag":"column","behaviors":[{}]}]:
            c = card()
            c["body"]["elements"].append(node)
            self.assertTrue(cp.inspect(c)[0])

    def test_no_action_in_preview(self):
        c = card(button=True)
        src = self.write("button.json",c)
        rc, _, err = self.send([src])
        self.assertEqual(rc, 0, err)
        args = self.calls()[0]
        btn = json.loads(args[args.index("--content")+1])["body"]["elements"][-1]
        self.assertEqual(set(btn), {"tag","text","disabled"})
        self.assertTrue(btn["disabled"])
        self.assertEqual(json.loads(Path(src).read_text()), c)

    def test_abc_and_rerun(self):
        paths = [self.write(s, card()) for s in "abc"]
        rc, text, err = self.send(paths)
        self.assertEqual(rc,0,err)
        records = json.loads(text)["cards"]
        self.assertEqual([r["title"] for r in records], ["【预览 方案 %s】日报"%s for s in "ABC"])
        self.assertTrue(all(r["read_back"] for r in records))
        self.assertTrue(json.loads(self.send(paths)[1])["cached"])
        self.assertEqual(len(self.calls()),3)
        for a in self.calls():
            self.assertEqual(a[a.index("--user-id")+1],"ou_sample")
            self.assertEqual(a[a.index("--as")+1],"bot")
            self.assertNotIn("--chat-id",a)

    def test_check_and_dry(self):
        f = self.write("a",card())
        self.assertEqual(self.run_cli(["check",f])[0],0)
        self.assertEqual(self.send([f],extra=["--dry-run"])[0],0)
        self.assertFalse(self.log.exists())

    def test_whole_batch_precheck(self):
        good,bad = self.write("a",card()),self.write("b",card(n=201))
        self.assertNotEqual(self.send([good,bad])[0],0)
        self.assertNotEqual(self.send([good,good],extra=["--label","A","--label","A"])[0],0)
        self.assertFalse(self.log.exists())

    def test_binding_must_be_available(self):
        original = cp.cli
        def reply(app, *args):
            obj = original(app, *args)
            if args[:2] == ("auth", "status"):
                user = obj["identities"]["user"]
                self.assertIs(user.pop("available"), True)
                if value is not None:
                    user["available"] = value
            return obj

        with patch.object(cp, "cli", reply):
            for value in (False, None, 1, "true"):
                with self.subTest(available=value):
                    file = self.write("a", card(str(value)))
                    doctor = self.run_cli(["doctor"])[0]
                    sent = self.send([file])[0]
                    self.assertNotEqual(sent, 0)
                    self.assertNotEqual(doctor, 0)
                    self.assertFalse(self.calls())
                    self.assertFalse(self.out.exists())

    def test_no_fallback(self):
        f = self.write("a",card())
        for mode in ("wrong_bot","other","unavailable","wrong_name"):
            self.assertNotEqual(self.send([f],mode)[0],0)
        (self.root / "offline/.hermes/profiles/agumon/scripts/sidebar_reports.py").write_text('OWNER="ou_else"')
        self.assertNotEqual(self.send([f])[0],0)
        self.assertFalse(self.calls())

    def test_stop_and_no_replay_after_failure(self):
        for mode in ("readback_text","readback_chat","readback_id","readback_title","send_fail"):
            files = [self.write(mode+s,card(mode)) for s in "ab"]
            before = len(self.calls())
            self.assertNotEqual(self.send(files,mode)[0],0)
            self.assertNotEqual(self.send(files)[0],0)
            self.assertEqual(len(self.calls()),before+1)

    def test_partial_retry_cannot_resend(self):
        a,b = self.write("a",card()),self.write("b",card())
        self.assertNotEqual(self.send([a,b],"readback_id")[0],0)
        self.assertNotEqual(self.send([a])[0],0)
        self.assertEqual(len(self.calls()),1)

    def test_bad_log_stops_before_send(self):
        self.out.mkdir()
        (self.out/"card-preview.jsonl").write_text("{")
        self.assertNotEqual(self.send([self.write("a",card())])[0],0)
        self.assertFalse(self.calls())
