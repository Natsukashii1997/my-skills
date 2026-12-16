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
import overwrite_guard  # noqa: E402
import pick_history  # noqa: E402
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


class DiffDepthTest(Tmp):
    """第 1 轮审查 LDR242-P1-01：样式、资源、布局和画板内部改动都要看得见。"""

    def pair(self, a, b, *extra):
        return run(diff_handedits.main, [self.write("a.xml", a), self.write("b.xml", b)] + list(extra))

    def test_inline_color_change_detected(self):
        code, out = self.pair(K.P("结论" + K.EM("红")), K.P("结论<b>红</b>"))
        self.assertEqual(code, 1, out)

    def test_image_token_change_detected(self):
        code, out = self.pair('<img src="TOKEN_A"/>', '<img src="TOKEN_B"/>')
        self.assertEqual(code, 1, out)
        self.assertIn("TOKEN_B", out)

    def test_table_width_change_detected(self):
        code, out = self.pair(K.T(["a"], [["1"]], [200]), K.T(["a"], [["1"]], [400]))
        self.assertEqual(code, 1, out)

    def board_dirs(self, nodes_a, nodes_b):
        for d, nodes in (("ba", nodes_a), ("bb", nodes_b)):
            self.write("%s/WB1.json" % d, json.dumps({"ok": True, "data": {"nodes": nodes}}))
        return ["--boards-before", str(self.d / "ba"), "--boards-after", str(self.d / "bb")]

    def test_board_inner_edit_detected(self):
        doc = '<whiteboard token="WB1"></whiteboard>'
        n1 = [{"id": "a", "type": "text_shape", "x": 1, "y": 1, "text": {"text": "原文"}}]
        n2 = [{"id": "a", "type": "text_shape", "x": 1, "y": 1, "text": {"text": "作者改过"}}]
        code, out = self.pair(doc, doc, *self.board_dirs(n1, n2))
        self.assertEqual(code, 1, out)
        self.assertIn("作者改过", out)

    def test_board_unchanged_passes(self):
        doc = '<whiteboard token="WB1"></whiteboard>'
        n = [{"id": "a", "type": "text_shape", "x": 1, "y": 1, "text": {"text": "同"}}]
        code, out = self.pair(doc, doc, *self.board_dirs(n, n))
        self.assertEqual(code, 0, out)

    def test_board_not_compared_is_unknown(self):
        doc = '<whiteboard token="WB1"></whiteboard>'
        code, out = self.pair(doc, doc)
        self.assertEqual(code, 3, out)
        self.assertIn("未比较画板内容", out)


class OverwriteGuardTest(Tmp):
    """第 1、2 轮审查 LDR242-P1-04/05/06：overwrite 前的机械关卡，任何不确定都不放行。"""

    def cur(self, content, refmap=None, ok=True):
        doc = {"content": content, "document_id": "D", "revision_id": 7}
        if refmap is not None:
            doc["reference_map"] = refmap
        return self.write("cur.json", json.dumps({"ok": ok, "data": {"document": doc}}, ensure_ascii=False))

    def comments(self, items=(), has_more=False, name="cm.json"):
        return self.write(name, json.dumps({"ok": True, "data": {"items": list(items), "has_more": has_more,
                                                                  "page_token": "x", "count": len(items)}}))

    def guard(self, cur, draft, exit_code=0, comments=None, extra=()):
        args = [cur, draft, "--handedits-exit", str(exit_code)]
        for c in ([self.comments()] if comments is None else comments):
            args += ["--comments", c]
        return run(overwrite_guard.main, args + list(extra))

    def test_plain_doc_passes(self):
        code, out = self.guard(self.cur(GOOD), self.write("n.xml", GOOD))
        self.assertEqual(code, 0, out)

    def test_any_nonzero_handedits_exit_blocks_with_or_without_boards(self):
        no_board = self.cur(GOOD)
        for code_in in (1, 2, 3, 7):
            self.assertEqual(self.guard(no_board, self.write("n.xml", GOOD), code_in)[0], 1, code_in)
        with_board = self.cur(GOOD + '<whiteboard token="W1"></whiteboard>')
        draft = self.write("m.xml", GOOD + K.WB("x"))
        self.assertEqual(self.guard(with_board, draft, 0)[0], 0)
        for code_in in (1, 2, 3):
            self.assertEqual(self.guard(with_board, draft, code_in)[0], 1, code_in)

    def test_resolved_comment_blocks(self):
        cm = self.comments([{"comment_id": "1", "is_solved": True}])
        code, out = self.guard(self.cur(GOOD), self.write("n.xml", GOOD), comments=[cm])
        self.assertEqual(code, 1)
        self.assertIn("已解决 1 条", out)

    def test_missing_or_incomplete_comment_list_fails_closed(self):
        n = self.write("n.xml", GOOD)
        self.assertEqual(self.guard(self.cur(GOOD), n, comments=[])[0], 2)
        self.assertEqual(self.guard(self.cur(GOOD), n, comments=[self.comments(has_more=True)])[0], 2)
        bogus = self.write("bogus.json", json.dumps({"ok": True, "data": {}}))
        self.assertEqual(self.guard(self.cur(GOOD), n, comments=[bogus])[0], 2)
        two_pages = [self.comments(has_more=True, name="p1.json"), self.comments(name="p2.json")]
        self.assertEqual(self.guard(self.cur(GOOD), n, comments=two_pages)[0], 0)

    def test_fragment_or_failed_fetch_fails_closed(self):
        n = self.write("n.xml", GOOD)
        self.assertEqual(self.guard(self.cur("<fragment>" + GOOD + "</fragment>"), n)[0], 2)
        self.assertEqual(self.guard(self.cur(GOOD, ok=False), n)[0], 2)

    def test_comment_anchor_and_refmap_block(self):
        n = self.write("n.xml", GOOD)
        anchored = GOOD.replace("<p>正文", '<p comment-refs="c1">正文', 1)
        self.assertEqual(self.guard(self.cur(anchored), n)[0], 1)
        self.assertEqual(self.guard(self.cur(GOOD, {"comments": {"c1": {}}}), n)[0], 1)

    def test_resource_blocks(self):
        for res in ('<img src="T"/>', '<sheet token="S"></sheet>', '<synced_reference></synced_reference>'):
            code, out = self.guard(self.cur(GOOD + res), self.write("n.xml", GOOD))
            self.assertEqual(code, 1, res)

    def test_boards_need_redraw_or_drop(self):
        cur = self.cur(GOOD + '<whiteboard token="W1"></whiteboard>')
        self.assertEqual(self.guard(cur, self.write("m.xml", GOOD))[0], 1)
        self.assertEqual(self.guard(cur, self.write("m.xml", GOOD), extra=["--drop-board", "W1"])[0], 0)
        self.assertEqual(self.guard(cur, self.write("b.xml", GOOD + '<whiteboard type="mermaid"></whiteboard>'))[0], 1)


class PickHistoryTest(Tmp):
    """第 2 轮审查 LDR242-P1-03：history_version_id 的选取照 lark-doc 规则翻页、消歧。"""

    def page(self, entries, has_more=False, name="h.json"):
        return self.write(name, json.dumps({"ok": True, "data": {"entries": entries, "has_more": has_more}}))

    def e(self, hv, rev, t):
        return {"history_version_id": hv, "revision_id": rev, "edit_time": t}

    def test_single_hit(self):
        code, out = run(pick_history.main, [self.page([self.e("5120", 10, "2026-12-16T04:44:04Z")]), "--revision", "10"])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip().splitlines()[-1], "5120")

    def test_multiple_same_revision_uses_backup_time(self):
        p = self.page([self.e("12", 42, "2026-06-22T12:25:14Z"), self.e("11", 42, "2026-06-22T12:24:45Z")])
        self.assertEqual(run(pick_history.main, [p, "--revision", "42"])[0], 1)
        code, out = run(pick_history.main, [p, "--revision", "42", "--backup-time", "2026-06-22T12:30:00Z"])
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "12"))
        code, out = run(pick_history.main, [p, "--revision", "42", "--backup-time", "2026-06-22T12:25:00Z"])
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "11"))
        self.assertEqual(run(pick_history.main, [p, "--revision", "42", "--backup-time", "2026-06-22T12:00:00Z"])[0], 1)

    def test_needs_more_pages(self):
        miss = self.page([self.e("9", 5, "2026-06-22T12:00:00Z")], has_more=True)
        self.assertEqual(run(pick_history.main, [miss, "--revision", "42"])[0], 3)
        tail = self.page([self.e("12", 42, "2026-06-22T12:25:14Z")], has_more=True, name="t.json")
        self.assertEqual(run(pick_history.main, [tail, "--revision", "42"])[0], 3)
        done = self.page([self.e("9", 5, "2026-06-22T12:00:00Z")], name="d.json")
        self.assertEqual(run(pick_history.main, [done, "--revision", "42"])[0], 1)

    def test_bad_input(self):
        self.assertEqual(run(pick_history.main, [self.write("x.json", "{}"), "--revision", "1"])[0], 2)


class BoardLayerTest(Tmp):
    """第 2 轮审查 LDR242-P1-01：只交换两个图形的图层顺序也要报差异；服务端返回顺序不同不算差异。"""

    def test_layer_swap_detected_and_response_order_ignored(self):
        doc = self.write("d.xml", '<whiteboard token="WB1"></whiteboard>')
        a = [{"id": "s1", "type": "composite_shape", "x": 0, "y": 0, "z_index": 1},
             {"id": "s2", "type": "composite_shape", "x": 10, "y": 10, "z_index": 2}]
        swapped = [dict(a[0], z_index=2), dict(a[1], z_index=1)]
        reordered = [a[1], a[0]]
        for d, nodes in (("ba", a), ("bs", swapped), ("br", reordered)):
            self.write("%s/WB1.json" % d, json.dumps({"ok": True, "data": {"nodes": nodes}}))
        base = [doc, doc, "--boards-before", str(self.d / "ba"), "--boards-after"]
        self.assertEqual(run(diff_handedits.main, base + [str(self.d / "bs")])[0], 1)
        self.assertEqual(run(diff_handedits.main, base + [str(self.d / "br")])[0], 0)


class ReviewRound1LintTest(Tmp):
    """第 1 轮审查 LDR242-P2-02/03/05。"""

    def test_format_profile_skips_banned_words(self):
        bad = K.H(1, "纪要") + K.P("建议 5 分钟！")
        self.assertEqual(run(lint_docxml.main, [self.write("b.xml", bad), "--profile", "refine"])[0], 1)
        code, out = run(lint_docxml.main, [self.write("b.xml", bad), "--profile", "format"])
        self.assertEqual(code, 0, out)

    def test_whiteboard_without_svg_type_fails(self):
        for wb in ('<whiteboard path="@./a.svg"></whiteboard>', '<whiteboard type="blank"></whiteboard>',
                   '<whiteboard type="svg"></whiteboard>'):
            code, out = run(lint_docxml.main, [self.write("b.xml", GOOD + wb)])
            self.assertEqual(code, 1, wb)
        stored = GOOD + '<whiteboard token="ABC"></whiteboard>'
        self.assertEqual(run(lint_docxml.main, [self.write("s.xml", stored)])[0], 0)

    def test_compare_checks_title(self):
        other = GOOD.replace("主题｜副标题", "主题｜另一个副标题")
        code, out = run(lint_docxml.main, [self.write("r.xml", GOOD), "--compare", self.write("l.xml", other)])
        self.assertIn("TITLE_DIFF", out)


class RenderStatusTest(Tmp):
    """第 1 轮审查 LDR242-P2-04：渲染没做不能当通过。"""

    def test_missing_chrome_returns_3(self):
        S.WARN.clear()
        p = example_build.board(self.d)
        saved_c, saved_w = check_svg.CHROME_CANDIDATES, check_svg.shutil.which
        check_svg.CHROME_CANDIDATES = ["/nonexistent/chrome"]
        check_svg.shutil.which = lambda _n: None
        try:
            code, out = run(check_svg.main, [str(p), "--render", str(self.d / "png")])
        finally:
            check_svg.CHROME_CANDIDATES, check_svg.shutil.which = saved_c, saved_w
        self.assertEqual(code, 3, out)
        self.assertIn("渲染没做", out)


if __name__ == "__main__":
    unittest.main()
