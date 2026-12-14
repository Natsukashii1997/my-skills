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
