"""只使用合成的主会话事件，不在 CI 启动模型。"""
import unittest

from progress_order import before_dispatch


class ProgressOrder(unittest.TestCase):
    def test_late_report(self):
        with self.assertRaises(ValueError):
            before_dispatch([[4, "Read"], [50, "Agent"], [80, "text", "进度如下"]])

    def test_early_message(self):
        text = [7, "text", "目前只取得了原话，尚未核对成果"]
        for tool in ("Task", "Agent"):
            events = [[1, "Skill"], [4, "Read"], text, [9, tool], [20, "text", "最终报告"]]
            self.assertEqual(before_dispatch(events), ([text], 9))

    def test_incomplete_or_ambiguous(self):
        text, send = [1, "text", "目前未核验"], [2, "Agent"]
        for events in ([], [text], [send], [[0, "text", "  "], send],
                       [text, [1, "Task"]], [send, text], [text, [2, "other"]],
                       [text, send, [3, "text"]], [text, [True, "Agent"]]):
            with self.subTest(events=events), self.assertRaises(ValueError):
                before_dispatch(events)


if __name__ == "__main__":
    unittest.main()
