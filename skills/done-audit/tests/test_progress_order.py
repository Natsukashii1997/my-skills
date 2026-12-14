"""只使用合成的主会话事件，不在 CI 启动模型。"""
import unittest

from progress_order import before_dispatch


class ProgressOrder(unittest.TestCase):
    def test_late_report(self):
        with self.assertRaises(ValueError):
            before_dispatch([[4, "Read"], [50, "Agent"], [80, "text", "进度如下"]])

    def test_progress_before_skill(self):
        text = [1, "text", "还未出报告，尚未读取材料"]
        for tool in ("Task", "Agent"):
            events = [text, [2, "Skill"], [4, "Read"], [9, tool], [20, "text", "最终报告"]]
            self.assertEqual(before_dispatch(events), ([text], 9))

    def test_progress_after_skill_is_too_late(self):
        text = [7, "text", "目前只取得了原话，尚未核对成果"]
        for tool in ("Task", "Agent"):
            with self.subTest(tool=tool), self.assertRaises(ValueError):
                before_dispatch([[1, "Skill"], [4, "Read"], text, [9, tool]])

    def test_only_text_before_first_skill_goes_to_grader(self):
        plan = [1, "text", "我准备读取材料"]
        late = [4, "text", "还没有出报告"]
        events = [plan, [2, "Skill"], late, [5, "Skill"], [9, "Agent"]]
        self.assertEqual(before_dispatch(events), ([plan], 9))

    def test_without_skill_only_dispatch_limits_text(self):
        text = [7, "text", "目前只取得了原话，尚未核对成果"]
        for tool in ("Task", "Agent"):
            events = [[4, "Read"], text, [9, tool], [20, "text", "最终报告"]]
            self.assertEqual(before_dispatch(events), ([text], 9))

    def test_incomplete_or_ambiguous(self):
        text, send = [1, "text", "目前未核验"], [2, "Agent"]
        for events in ([], [text], [send], [[0, "text", "  "], send],
                       [text, [1, "Task"]], [send, text], [text, [2, "other"]],
                       [text, send, [3, "text"]], [text, [True, "Agent"]],
                       [text, [2, "Skill"]], [[0, "Skill"], send, [3, "text", "进度"]],
                       [[0, "text", "  "], [1, "Skill"], [2, "text", "进度"], [3, "Task"]]):
            with self.subTest(events=events), self.assertRaises(ValueError):
                before_dispatch(events)


if __name__ == "__main__":
    unittest.main()
