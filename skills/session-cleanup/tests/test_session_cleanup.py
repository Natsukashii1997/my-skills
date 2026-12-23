import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import make_fixtures  # noqa: E402
import session_cleanup  # noqa: E402


class PlanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        made = make_fixtures.build(cls.tmp.name)
        cls.result = {item["id"]: item for item in session_cleanup.plan(made["meta"], made["projects"])}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def tier(self, n):
        return self.result[make_fixtures.sid(n)]

    def test_scheduled_idle_done_is_first_tier(self):
        self.assertEqual(self.tier(1)["tier"], "1")

    def test_scheduled_but_waiting_is_kept(self):
        self.assertEqual(self.tier(2)["tier"], "keep")
        self.assertIn("等你决定", self.tier(2)["why"])

    def test_done_and_idle_is_second_tier(self):
        self.assertEqual(self.tier(3)["tier"], "2")
        self.assertEqual(self.tier(4)["tier"], "2")
        self.assertEqual(self.tier(17)["tier"], "2")

    def test_open_pr_is_kept(self):
        self.assertEqual(self.tier(5)["tier"], "keep")
        self.assertIn("#7", self.tier(5)["why"])

    def test_waiting_and_blocked_are_kept_however_old(self):
        for n in (6, 16):
            self.assertEqual(self.tier(n)["tier"], "keep")

    def test_recent_is_kept(self):
        self.assertEqual(self.tier(7)["tier"], "keep")
        self.assertIn("3 小时", self.tier(7)["why"])

    def test_background_and_unknown_are_kept(self):
        self.assertEqual(self.tier(8)["tier"], "keep")
        self.assertEqual(self.tier(9)["tier"], "keep")
        self.assertIn("没写状态行", self.tier(9)["why"])

    def test_worktree_with_unsaved_work_is_kept(self):
        self.assertIn("没提交", self.tier(10)["why"])
        self.assertIn("没推送", self.tier(11)["why"])
        self.assertEqual(self.tier(10)["tier"], "keep")
        self.assertEqual(self.tier(11)["tier"], "keep")

    def test_pinned_is_kept(self):
        self.assertEqual(self.tier(12)["why"], "置顶")

    def test_archived_not_listed(self):
        self.assertNotIn(make_fixtures.sid(13), self.result)

    def test_parent_with_live_child_is_kept(self):
        self.assertEqual(self.tier(14)["tier"], "keep")
        self.assertIn("下游", self.tier(14)["why"])

    def test_first_tier_listed_first(self):
        tiers = [item["tier"] for item in self.result.values()]
        self.assertEqual(tiers, sorted(tiers, key={"1": 0, "2": 1, "keep": 2}.get))


class MemTest(unittest.TestCase):
    def test_snapshot_has_fields(self):
        snap = session_cleanup.mem_snapshot()
        for key in ("claudeProcesses", "claudeRssGB", "swap", "compressedGB"):
            self.assertIn(key, snap)


if __name__ == "__main__":
    unittest.main()
