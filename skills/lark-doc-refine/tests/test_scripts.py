"""lark-doc-refine 脚本的离线测试：只用标准库，不连飞书。

    python3 -B -m unittest discover -s skills/lark-doc-refine/tests
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import board_bbox  # noqa: E402
import check_svg  # noqa: E402
import diff_handedits  # noqa: E402
import docx_kit as K  # noqa: E402
import example_build  # noqa: E402
import lint_docxml  # noqa: E402
import svg_kit as S  # noqa: E402


def run(fn, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = fn(argv)
    return code, buf.getvalue()


class Tmp(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def write(self, name, text):
        p = self.d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return str(p)


GOOD = (K.TITLE("主题", "副标题")
        + K.HEADER("定位。", ["目标一"], "某人", "V1.0", "2026-12-16")
        + K.PART("第一部分｜总", "说明。") + K.H1_AFTER_PART("章节名称") + K.CORE("本章回答什么？")
        + K.CONCEPT("术语：一句话定义。", ["原理。"], "示例。", "误区。")
        + K.H(1, "第二章名称") + K.CORE("问题？")
        + K.P("正文" + K.EM("结论") + "。")
        + K.T(["a", "b"], [["1", "2"]], [100, 200]))


class DocxKitTest(Tmp):
    def test_h1_has_divider_and_part_has_divider(self):
        self.assertTrue(K.H(1, "x").startswith("<hr/>"))
        self.assertFalse(K.H(2, "x").startswith("<hr/>"))
        self.assertTrue(K.PART("第一部分｜x", "y").startswith("<hr/><callout"))
        self.assertFalse(K.H1_AFTER_PART("x").startswith("<hr/>"))

    def test_code_rejects_entities(self):
        with self.assertRaises(ValueError):
            K.CODE("a < b")
        self.assertIn('lang="plaintext"', K.CODE("ok"))

    def test_table_checks_columns(self):
        with self.assertRaises(AssertionError):
            K.T(["a", "b"], [["only one"]])


class LintTest(Tmp):
    def test_good_document_passes(self):
        code, out = run(lint_docxml.main, [self.write("good.xml", GOOD)])
        self.assertEqual(code, 0, out)

    def test_h1_without_divider_fails(self):
        bad = GOOD.replace("<hr/><h1", "<h1")
        code, out = run(lint_docxml.main, [self.write("bad.xml", bad)])
        self.assertEqual(code, 1)
        self.assertIn("H1_NO_HR", out)

    def test_divider_between_part_and_h1_fails(self):
        bad = GOOD.replace("</callout><h1", "</callout><hr/><h1", 1)
        code, out = run(lint_docxml.main, [self.write("bad.xml", bad)])
        self.assertIn("HR_BETWEEN_PART_H1", out)

    def test_missing_core_question_fails(self):
        bad = GOOD.replace(K.CORE("问题？"), "")
        code, out = run(lint_docxml.main, [self.write("bad.xml", bad)])
        self.assertIn("CORE_MISSING", out)
        code, out = run(lint_docxml.main, [self.write("bad.xml", bad), "--core-exempt", "第二章名称"])
        self.assertEqual(code, 0, out)

    def test_two_reds_in_one_paragraph_only_warn(self):
        # 红字节制是默认建议，不是硬性规则：只提醒，不挡交付
        bad = GOOD.replace(K.P("正文" + K.EM("结论") + "。"), K.P(K.EM("一") + K.EM("二")))
        code, out = run(lint_docxml.main, [self.write("bad.xml", bad)])
        self.assertEqual(code, 0, out)
        self.assertIn("WARN  RED_OVERUSE", out)

    def test_part_banner_uses_supported_emoji(self):
        self.assertIn('emoji="📍"', K.PART("第一部分｜x", "y"))

    def test_banned_words_and_allow(self):
        bad = GOOD.replace("原理。", "见第三章，约 5 分钟！")
        code, out = run(lint_docxml.main, [self.write("bad.xml", bad)])
        for w in ("见第", "分钟", "！"):
            self.assertIn("「%s」" % w, out)
        code, out = run(lint_docxml.main, [self.write("bad.xml", bad), "--allow", "见第",
                                           "--allow", "分钟", "--allow", "！"])
        self.assertEqual(code, 0, out)

    def test_mermaid_board_fails(self):
        bad = GOOD + '<whiteboard type="mermaid" path="@./a.mmd"></whiteboard>'
        code, out = run(lint_docxml.main, [self.write("bad.xml", bad)])
        self.assertIn("WB_NOT_SVG", out)

    def test_feishu_stored_forms_are_accepted(self):
        # 飞书把 🚫 的配色归一；回读稿要能通过
        stored = (GOOD
                  + '<callout emoji="🚫" background-color="rgb(254,241,241)" '
                    'border-color="rgb(222,224,227)"><p>红线</p></callout>')
        fetched = {"ok": True, "data": {"document": {"content": stored}}}
        code, out = run(lint_docxml.main, [self.write("r.json", json.dumps(fetched, ensure_ascii=False))])
        self.assertEqual(code, 0, out)
        self.assertNotIn("WARN", out)

    def test_legacy_compass_banner_stored_as_bulb_only_warns(self):
        legacy = GOOD.replace('emoji="📍"', 'emoji="💡"')
        code, out = run(lint_docxml.main, [self.write("l.xml", legacy)])
        self.assertEqual(code, 0, out)
        self.assertIn("PART_EMOJI", out)
        self.assertNotIn("PART_NO_HR", out)

    def test_compare_finds_missing_board_and_key(self):
        local = self.write("local.xml", GOOD + K.WB("x"))
        code, out = run(lint_docxml.main, [self.write("r.xml", GOOD), "--compare", local,
                                           "--key", "不存在的段落"])
        self.assertIn("COUNT_DIFF", out)
        self.assertIn("KEY_MISSING", out)

    def test_refine_profile_skips_header_and_core(self):
        bare = K.H(1, "纪要") + K.P("内容")
        code, out = run(lint_docxml.main, [self.write("b.xml", bare), "--profile", "refine"])
        self.assertEqual(code, 0, out)


class SvgTest(Tmp):
    def test_example_board_passes(self):
        S.WARN.clear()
        p = example_build.board(self.d)
        self.assertEqual(S.WARN, [])
        code, out = run(check_svg.main, [str(p)])
        self.assertEqual(code, 0, out)

    def test_glow_outside_canvas_fails(self):
        body = S.head(1200, 400) + '<circle cx="1180" cy="-20" r="170" fill="#EEE"/>'
        p = S.save("bad", body, self.d)
        code, out = run(check_svg.main, [str(p)])
        self.assertEqual(code, 1)
        self.assertIn("越界 circle", out)

    def test_bold_latin_mixed_with_cjk_fails(self):
        body = (S.head(1200, 400) + '<text x="60" y="200" font-size="16">'
                '<tspan font-weight="700">Skill</tspan><tspan>是一个文件夹</tspan></text>')
        p = S.save("mix", body, self.d)
        code, out = run(check_svg.main, [str(p)])
        self.assertIn("粗体英文和中文混在", out)

    def test_fit_records_overflow(self):
        S.WARN.clear()
        S.fit("很长" * 40, 16, 100, "测试")
        self.assertEqual(len(S.WARN), 1)
        S.WARN.clear()


class BboxTest(Tmp):
    def raw(self, nodes):
        return self.write("raw.json", json.dumps({"ok": True, "data": {"nodes": nodes}}))

    def test_equal_bbox_passes(self):
        nodes = [{"x": 0, "y": 0, "width": 1200, "height": 10}, {"x": 40, "y": 500, "width": 100, "height": 90}]
        code, out = run(board_bbox.main, [self.raw(nodes), "--size", "1200", "590"])
        self.assertEqual(code, 0, out)

    def test_overflow_fails(self):
        nodes = [{"x": 0, "y": 0, "width": 1200, "height": 590}, {"id": "g", "x": 1100, "y": -120, "width": 340, "height": 340}]
        code, out = run(board_bbox.main, [self.raw(nodes), "--size", "1200", "590"])
        self.assertEqual(code, 1)
        self.assertIn("越界节点 g", out)


class DiffTest(Tmp):
    def test_detects_hand_edit(self):
        a = self.write("a.xml", K.H(1, "章") + K.P("原句。"))
        b = self.write("b.xml", K.H(1, "章") + K.P("作者改过的句子。"))
        code, out = run(diff_handedits.main, [a, b])
        self.assertEqual(code, 1)
        self.assertIn("+<p> 作者改过的句子。", out)

    def test_ignore_divider_only_changes(self):
        a = self.write("a.xml", "<h1>章</h1>" + K.P("句。"))
        b = self.write("b.xml", "<hr/><h1>章</h1>" + K.P("句。"))
        code, out = run(diff_handedits.main, [a, b, "--ignore-tag", "hr"])
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
