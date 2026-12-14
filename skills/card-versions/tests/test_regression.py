"""从原交接复现，发送只走离线替身。"""
import json
import os
from pathlib import Path
from test_card_preview import Base, card


class Revision(Base):
    def test_revision_replaces_prefix_and_keeps_source_path(self):
        name = self.write("chosen.json", card("【预览 乙】日报"))
        rc, out, err = self.send([os.path.relpath(name)], extra=["--label", "B·二"])
        self.assertEqual(rc, 0, err)
        result = json.loads(out)["cards"][0]
        self.assertEqual(result["title"], "【预览 方案 B·二】日报")
        self.assertEqual(result["card"], str(Path(name).resolve()))
        self.assertTrue(Path(result["card"]).is_absolute())

    def test_relative_source(self):
        file = self.write("one.json", card())
        _, out, _ = self.send([os.path.relpath(file)])
        self.assertTrue(Path(json.loads(out)["cards"][0]["card"]).is_absolute())


class Delivery(Base):
    def test_only_single_card_for_revision(self):
        files = [self.write(x, card(x)) for x in "ab"]
        for labels in (("A","B·二"), ("A·二","C·三")):
            self.assertNotEqual(self.send(files, extra=["--label",labels[0],"--label",labels[1]])[0], 0)
        self.assertFalse(self.log.exists())

    def test_project_executable_not_used(self):
        # 原来的替身只是换了一个位置。身份和返回内容均正确也不能信任项目程序。
        import shutil
        other = self.root / "project-bin"
        other.mkdir()
        shutil.copy2(self.root / "bin/lark-cli", other / "lark-cli")
        self.env["PATH"] = str(other)
        self.assertNotEqual(self.send([self.write("a",card())])[0], 0)
        self.assertFalse(self.log.exists())

    def test_non_private_readback_stops_before_b(self):
        files = [self.write(x,card(x)) for x in "ab"]
        self.assertNotEqual(self.send(files,"group_chat")[0], 0)
        self.assertEqual(len(self.calls()), 1)

    def test_digest_and_normalized_body(self):
        import card_preview as cp
        original = card("示例")
        sent = cp.with_label(original,"A")
        rc, out, err = self.send([self.write("a",original)],"summary")
        self.assertEqual(rc, 0, err)
        record = json.loads(out)["cards"][0]
        self.assertEqual(record.get("sent_digest"),cp.digest(sent))
        self.assertEqual(record.get("returned_digest"),cp.digest({"title":cp.title_of(sent)}))
        self.assertNotEqual(record["sent_digest"],record["returned_digest"])

    def test_second_send_fails(self):
        self.second_failure("second_send", "pending")

    def test_second_read_uncertain(self):
        self.second_failure("second_read", "sent")

    def second_failure(self, mode, last):
        files = [self.write(x,card(x)) for x in "abc"]
        self.assertNotEqual(self.send(files,mode)[0],0)
        log = self.out/"card-preview.jsonl"
        before = log.read_bytes()
        rows = [json.loads(r) for r in before.splitlines()]
        self.assertEqual([r["state"] for r in rows],["pending","sent","checked","pending"]+
                         (["sent"] if last=="sent" else []))
        self.assertEqual([(v["label"],v["read_back"]) for v in rows[-1]["cards"]],
                         [("A",True),("B",False)])
        self.assertNotEqual(self.send(files)[0],0)
        self.assertEqual(log.read_bytes(),before)
        self.assertEqual(len(self.calls()),2)

    def test_unexpanded_line_break_is_reported(self):
        fake, real = card("同一标题"), card("同一标题")
        fake["body"]["elements"][0]["content"] = r"第一项\n第二项"
        real["body"]["elements"][0]["content"] = "第一项\n第二项"
        _, _, notice = self.run_cli(["check",self.write("bad",fake)])
        self.assertIn("字面量",notice)
        self.assertNotIn("字面量",self.run_cli(["check",self.write("good",real)])[2])
        self.assertFalse(self.log.exists())
