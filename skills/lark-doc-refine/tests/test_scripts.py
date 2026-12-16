"""lark-doc-refine 脚本的离线测试：只用标准库，不连飞书。

    python3 -B -m unittest discover -s skills/lark-doc-refine/tests
"""

import contextlib
import io
import json
import sys
import shutil
import tempfile
import uuid
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import board_bbox  # noqa: E402
import check_svg  # noqa: E402
import collect_evidence  # noqa: E402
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
            self.write("%s/WB1.json" % d, json.dumps({"ok": True, "identity": "user", "data": {"nodes": nodes}}))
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


_CAPTURE_SEQ = 0


def make_evidence(tmp, name, content, *, doc_id="D", rev=7, identity="user", comments=(),
                  comment_pages=None, solved="all", comment_token=None, history=None, boards=None,
                  refmap=None, backup_time="2026-12-16T05:00:00Z"):
    """按 collect_evidence.py 的格式造一份证据目录，测试用。"""
    root = tmp.d / name
    root.mkdir(parents=True, exist_ok=True)

    def w(rel, obj):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        return rel
    doc = {"content": content, "document_id": doc_id, "revision_id": rev}
    if refmap is not None:
        doc["reference_map"] = refmap
    w("backup.full.json", {"ok": True, "identity": identity, "data": {"document": doc}})
    pages = comment_pages if comment_pages is not None else [(list(comments), False)]
    cm_files = [w("comments-%03d.json" % (k + 1), {"ok": True, "identity": identity, "data": {
        "items": items, "has_more": more, "page_token": "c%d" % (k + 2), "count": len(items),
        "file_type": "docx", "file_token": comment_token or doc_id}}) for k, (items, more) in enumerate(pages)]
    hist = history if history is not None else [([{"history_version_id": "H1", "revision_id": rev,
                                                    "edit_time": "2026-12-16T04:00:00Z"}], False)]
    h_files = [w("history-%03d.json" % (k + 1), {"ok": True, "identity": identity, "data": {
        "entries": ents, "has_more": more, "page_token": "h%d" % (k + 2)}}) for k, (ents, more) in enumerate(hist)]
    bmap = {}
    for t, nodes in (boards or {}).items():
        bmap[t] = w("boards/%s.json" % t, {"ok": True, "identity": identity, "data": {"nodes": nodes}})
    global _CAPTURE_SEQ
    _CAPTURE_SEQ += 1
    w("manifest.json", {"kind": "lark-doc-refine-evidence", "version": 3, "doc": "URL", "document_id": doc_id,
                        "capture_id": uuid.uuid4().hex,
                        "capture_time": "2026-12-16T05:00:00.%06d+00:00" % _CAPTURE_SEQ,
                        "revision_id": rev, "backup_time": backup_time, "identity": identity, "profile": None,
                        "backup": "backup.full.json",
                        "history": {"args": [], "files": h_files, "complete": True,
                                    "page_tokens": [None] + ["h%d" % (k + 2) for k in range(len(h_files) - 1)]},
                        "comments": {"args": ["drive", "+list-comments", "--solved-status", solved],
                                     "solved_status": solved, "files": cm_files, "complete": True,
                                     "page_tokens": [None] + ["c%d" % (k + 2) for k in range(len(cm_files) - 1)]},
                        "boards": bmap, "sha256": {}})
    rehash(str(root))
    return str(root)


def rehash(ev):
    """测试用：改过证据文件后重算清单哈希，好让后面的专项校验真正被执行到。"""
    import hashlib
    m_path = Path(ev) / "manifest.json"
    m = json.loads(m_path.read_text(encoding="utf-8"))
    files = [m["backup"]] + m["history"]["files"] + m["comments"]["files"] + list(m["boards"].values())
    m["sha256"] = {f: hashlib.sha256((Path(ev) / f).read_bytes()).hexdigest() for f in files}
    m_path.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")


def patch(ev, name, fn, keep_hash=False):
    f = Path(ev) / name
    d = json.loads(f.read_text(encoding="utf-8"))
    fn(d)
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    if not keep_hash:
        rehash(ev)


BOARD = [{"id": "n1", "type": "text_shape", "x": 0, "y": 0, "z_index": 0, "text": {"text": "原"}}]


class OverwriteGuardTest(Tmp):
    """第 1–3 轮审查 LDR242-P1-04/05/06/07：overwrite 前的机械关卡，只认取证清单，任何不确定都不放行。"""

    def independent_baseline(self, ev):
        """复制一份同内容的证据，当作更早的一次独立取证（新 capture_id、更早时间）。"""
        if not (Path(ev) / "manifest.json").exists():
            return ev                       # 不是清单的目录：原样交给关卡去拒
        base = str(Path(ev).parent / ("%s-base-%s" % (Path(ev).name, uuid.uuid4().hex[:8])))
        shutil.copytree(ev, base)
        m = Path(base) / "manifest.json"
        md = json.loads(m.read_text(encoding="utf-8"))
        md["capture_id"] = uuid.uuid4().hex
        md["capture_time"] = "2026-12-16T04:00:00.000000+00:00"
        m.write_text(json.dumps(md, ensure_ascii=False), encoding="utf-8")
        return base

    def guard(self, ev, draft, baseline=None, extra=()):
        baseline = baseline or self.independent_baseline(ev)
        return run(overwrite_guard.main, ["--baseline", baseline, "--manifest", ev, draft] + list(extra))

    def test_baseline_must_be_an_earlier_independent_capture(self):
        """第 5 轮审查 LDR242-P1-10：同一次取证、复制的目录、比当前还晚的基线都不能放行。"""
        n = self.write("n.xml", GOOD)
        ev = make_evidence(self, "now", GOOD)
        self.assertEqual(run(overwrite_guard.main, ["--baseline", ev, "--manifest", ev, n])[0], 2)
        copied = str(self.d / "copied")
        shutil.copytree(ev, copied)
        self.assertEqual(run(overwrite_guard.main, ["--baseline", copied, "--manifest", ev, n])[0], 2)
        later = make_evidence(self, "later", GOOD)          # 时间序号更大，比 now 晚
        self.assertEqual(run(overwrite_guard.main, ["--baseline", later, "--manifest", ev, n])[0], 2)
        earlier = self.independent_baseline(ev)
        self.assertEqual(run(overwrite_guard.main, ["--baseline", earlier, "--manifest", ev, n])[0], 0)

    def test_plain_doc_passes(self):
        code, out = self.guard(make_evidence(self, "e", GOOD), self.write("n.xml", GOOD))
        self.assertEqual(code, 0, out)

    def test_guard_runs_its_own_diff_and_blocks_any_nonzero(self):
        n = self.write("n.xml", GOOD)
        edited = make_evidence(self, "base1", GOOD.replace("原理。", "作者原先的写法。"))
        other_doc = make_evidence(self, "base2", GOOD, doc_id="OTHER")
        bdoc = GOOD + '<whiteboard token="W1"></whiteboard>'
        no_snap = make_evidence(self, "base3", bdoc)
        now = make_evidence(self, "now", GOOD)
        self.assertEqual(self.guard(now, n)[0], 0)
        self.assertEqual(self.guard(now, n, baseline=edited)[0], 1)                  # 有手改
        self.assertEqual(self.guard(now, n, baseline=other_doc)[0], 2)               # 不是同一篇 → 2
        with_board = make_evidence(self, "b", bdoc, boards={"W1": BOARD})
        draft = self.write("m.xml", GOOD + K.WB("x"))
        self.assertEqual(self.guard(with_board, draft)[0], 0)
        self.assertEqual(self.guard(with_board, draft, baseline=no_snap)[0], 1)     # 基线缺画板快照 → diff 3 → 拦

    def test_old_handedits_exit_flag_is_gone(self):
        with self.assertRaises(SystemExit):
            run(overwrite_guard.main, ["--manifest", make_evidence(self, "x", GOOD), self.write("n.xml", GOOD),
                                       "--handedits-exit", "0"])

    def test_replaced_comment_file_after_collection_fails(self):
        ev = make_evidence(self, "e", GOOD, comments=[{"comment_id": "1", "is_solved": True}])
        patch(ev, "comments-001.json", lambda d: d["data"].update(items=[], count=0), keep_hash=True)
        self.assertEqual(self.guard(ev, self.write("n.xml", GOOD))[0], 2)

    def test_truncated_comment_page_fails(self):
        ev = make_evidence(self, "e", GOOD)
        patch(ev, "comments-001.json", lambda d: d["data"].update(truncated=True))
        self.assertEqual(self.guard(ev, self.write("n.xml", GOOD))[0], 2)

    def test_bot_identity_evidence_fails(self):
        ev = make_evidence(self, "e", GOOD + '<whiteboard token="W1"></whiteboard>', identity="bot",
                           boards={"W1": []})
        self.assertEqual(self.guard(ev, self.write("m.xml", GOOD + K.WB("x")))[0], 2)

    def test_resolved_comment_blocks(self):
        ev = make_evidence(self, "e", GOOD, comments=[{"comment_id": "1", "is_solved": True}])
        code, out = self.guard(ev, self.write("n.xml", GOOD))
        self.assertEqual(code, 1)
        self.assertIn("已解决 1 条", out)

    def test_comment_evidence_must_be_complete_all_status_and_same_doc(self):
        n = self.write("n.xml", GOOD)
        self.assertEqual(self.guard(make_evidence(self, "a", GOOD, solved="false"), n)[0], 2)
        self.assertEqual(self.guard(make_evidence(self, "b", GOOD, comment_pages=[([], True)]), n)[0], 2)
        self.assertEqual(self.guard(make_evidence(self, "c", GOOD, comment_token="OTHER"), n)[0], 2)
        self.assertEqual(self.guard(make_evidence(self, "d", GOOD, comment_pages=[([], True), ([], False)]), n)[0], 0)

    def test_comment_page_count_type_and_chain_checked(self):
        n = self.write("n.xml", GOOD)
        for k, fn in enumerate((lambda d: d["data"].update(count=5),
                                lambda d: d["data"].update(file_type="sheet"),
                                lambda d: d["data"].pop("has_more"))):
            ev = make_evidence(self, "p%d" % k, GOOD)
            patch(ev, "comments-001.json", fn)
            self.assertEqual(self.guard(ev, n)[0], 2, k)
        ev = make_evidence(self, "chain", GOOD, comment_pages=[([], True), ([], False)])
        patch(ev, "comments-001.json", lambda d: d["data"].update(page_token="OTHER"))
        self.assertEqual(self.guard(ev, n)[0], 2)

    def test_identity_and_document_must_match(self):
        n = self.write("n.xml", GOOD)
        ev = make_evidence(self, "a", GOOD)
        patch(ev, "backup.full.json", lambda d: d.update(identity="bot"))
        self.assertEqual(self.guard(ev, n)[0], 2)
        ev2 = make_evidence(self, "b", GOOD)
        patch(ev2, "backup.full.json", lambda d: d["data"]["document"].update(document_id="OTHER"))
        self.assertEqual(self.guard(ev2, n)[0], 2)

    def test_board_without_snapshot_fails_closed(self):
        ev = make_evidence(self, "a", GOOD + '<whiteboard token="W1"></whiteboard>')
        self.assertEqual(self.guard(ev, self.write("m.xml", GOOD + K.WB("x")))[0], 2)

    def test_not_a_manifest_fails_closed(self):
        self.assertEqual(self.guard(str(self.d), self.write("n.xml", GOOD))[0], 2)

    def test_fragment_fails_closed(self):
        ev = make_evidence(self, "a", "<fragment>" + GOOD + "</fragment>")
        self.assertEqual(self.guard(ev, self.write("n.xml", GOOD))[0], 2)

    def test_comment_anchor_and_refmap_block(self):
        n = self.write("n.xml", GOOD)
        anchored = GOOD.replace("<p>正文", '<p comment-refs="c1">正文', 1)
        self.assertEqual(self.guard(make_evidence(self, "a", anchored), n)[0], 1)
        self.assertEqual(self.guard(make_evidence(self, "b", GOOD, refmap={"comments": {"c1": {}}}), n)[0], 1)

    def test_resource_blocks(self):
        for k, res in enumerate(('<img src="T"/>', '<sheet token="S"></sheet>', '<synced_reference></synced_reference>')):
            code, out = self.guard(make_evidence(self, "r%d" % k, GOOD + res), self.write("n.xml", GOOD))
            self.assertEqual(code, 1, res)

    def test_boards_need_redraw_or_drop(self):
        ev = make_evidence(self, "a", GOOD + '<whiteboard token="W1"></whiteboard>', boards={"W1": BOARD})
        self.assertEqual(self.guard(ev, self.write("m.xml", GOOD))[0], 1)
        self.assertEqual(self.guard(ev, self.write("m.xml", GOOD), extra=["--drop-board", "W1"])[0], 0)
        self.assertEqual(self.guard(ev, self.write("b.xml", GOOD + '<whiteboard type="mermaid"></whiteboard>'))[0], 1)


class PickHistoryTest(Tmp):
    """第 2、3 轮审查 LDR242-P1-03：只认清单，按取回顺序读全部历史页、同号消歧。"""

    def e(self, hv, rev, t):
        return {"history_version_id": hv, "revision_id": rev, "edit_time": t}

    def pick(self, **kw):
        return run(pick_history.main, ["--manifest", make_evidence(self, "h%d" % len(list(self.d.iterdir())), GOOD, **kw)])

    def test_single_hit(self):
        code, out = self.pick(rev=10, history=[([self.e("5120", 10, "2026-12-16T04:44:04Z")], False)])
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "5120"))

    def test_multiple_same_revision_uses_backup_time(self):
        hist = [([self.e("12", 42, "2026-06-22T12:25:14Z"), self.e("11", 42, "2026-06-22T12:24:45Z")], False)]
        code, out = self.pick(rev=42, history=hist, backup_time="2026-06-22T12:30:00Z")
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "12"))
        code, out = self.pick(rev=42, history=hist, backup_time="2026-06-22T12:25:00Z")
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "11"))
        self.assertEqual(self.pick(rev=42, history=hist, backup_time="2026-06-22T12:00:00Z")[0], 1)

    def test_same_revision_split_across_pages_in_manifest_order(self):
        hist = [([self.e("9", 5, "2026-06-22T12:00:00Z")], True),
                ([self.e("12", 42, "2026-06-22T12:25:14Z")], True),
                ([self.e("11", 42, "2026-06-22T12:24:45Z")], False)]
        code, out = self.pick(rev=42, history=hist, backup_time="2026-06-22T12:30:00Z")
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "12"))

    def test_incomplete_or_missing(self):
        # 清单最后一页 has_more 仍为 true：页链不完整，证据不可信，退出码 2
        self.assertEqual(self.pick(rev=42, history=[([self.e("9", 5, "2026-06-22T12:00:00Z")], True)])[0], 2)
        self.assertEqual(self.pick(rev=42, history=[([self.e("9", 5, "2026-06-22T12:00:00Z")], False)])[0], 1)

    def test_wrong_identity_page_fails(self):
        ev = make_evidence(self, "x", GOOD)
        patch(ev, "history-001.json", lambda d: d.update(identity="bot"))
        self.assertEqual(run(pick_history.main, ["--manifest", ev])[0], 2)

    def test_bad_input(self):
        self.assertEqual(run(pick_history.main, ["--manifest", self.write("x.json", "{}")])[0], 2)

    def test_missing_or_non_bool_has_more_fails(self):
        ev = make_evidence(self, "a", GOOD)
        patch(ev, "history-001.json", lambda d: d["data"].pop("has_more"))
        self.assertEqual(run(pick_history.main, ["--manifest", ev])[0], 2)
        ev2 = make_evidence(self, "b", GOOD)
        patch(ev2, "history-001.json", lambda d: d["data"].update(has_more="false"))
        self.assertEqual(run(pick_history.main, ["--manifest", ev2])[0], 2)

    def test_empty_history_version_id_fails(self):
        code, _ = self.pick(rev=10, history=[([self.e("", 10, "2026-12-16T04:44:04Z")], False)])
        self.assertEqual(code, 2)

    def test_eleven_pages_with_hit_at_tail_of_page_ten(self):
        filler = [([self.e("f%d" % k, 1, "2026-01-01T00:00:00Z")], True) for k in range(9)]
        hist = filler + [([self.e("10a", 42, "2026-06-22T12:20:00Z")], True),
                         ([self.e("11a", 42, "2026-06-22T12:25:00Z")], False)]
        code, out = self.pick(rev=42, history=hist, backup_time="2026-06-22T12:30:00Z")
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "11a"))

    def test_broken_page_chain_fails(self):
        hist = [([self.e("9", 5, "2026-06-22T12:00:00Z")], True), ([self.e("12", 42, "2026-06-22T12:25:14Z")], False)]
        ev = make_evidence(self, "c", GOOD, rev=42, history=hist)
        patch(ev, "history-001.json", lambda d: d["data"].update(page_token="SOMETHING_ELSE"))
        self.assertEqual(run(pick_history.main, ["--manifest", ev])[0], 2)
        ev2 = make_evidence(self, "d", GOOD, rev=42, history=hist)
        m = Path(ev2) / "manifest.json"
        md = json.loads(m.read_text(encoding="utf-8"))
        md["history"]["files"] = list(reversed(md["history"]["files"]))
        m.write_text(json.dumps(md), encoding="utf-8")
        self.assertEqual(run(pick_history.main, ["--manifest", ev2])[0], 2)

    def test_repeated_page_token_loop_fails(self):
        hist = [([self.e("1", 5, "2026-06-22T12:00:00Z")], True), ([self.e("2", 5, "2026-06-22T12:00:00Z")], True),
                ([self.e("12", 42, "2026-06-22T12:25:14Z")], False)]
        ev = make_evidence(self, "loop", GOOD, rev=42, history=hist)
        patch(ev, "history-002.json", lambda d: d["data"].update(page_token="h2"))
        m = Path(ev) / "manifest.json"
        md = json.loads(m.read_text(encoding="utf-8"))
        md["history"]["page_tokens"] = [None, "h2", "h2"]
        m.write_text(json.dumps(md), encoding="utf-8")
        rehash(ev)
        self.assertEqual(run(pick_history.main, ["--manifest", ev])[0], 2)

    def test_truncated_history_page_fails(self):
        ev = make_evidence(self, "tr", GOOD)
        patch(ev, "history-001.json", lambda d: d["data"].update(truncated=True))
        self.assertEqual(run(pick_history.main, ["--manifest", ev])[0], 2)


class EvidenceDiffTest(Tmp):
    """第 3 轮审查 LDR242-P1-07：画板快照必须来自清单身份；证据目录可直接比较。"""

    def test_evidence_dirs_compare_boards(self):
        doc = GOOD + '<whiteboard token="W1"></whiteboard>'
        a = make_evidence(self, "a", doc, boards={"W1": BOARD})
        b = make_evidence(self, "b", doc, boards={"W1": [dict(BOARD[0], text={"text": "改"})]})
        self.assertEqual(run(diff_handedits.main, [a, a])[0], 0)
        self.assertEqual(run(diff_handedits.main, [a, b])[0], 1)

    def test_wrong_identity_board_fails(self):
        doc = GOOD + '<whiteboard token="W1"></whiteboard>'
        a = make_evidence(self, "a", doc, boards={"W1": BOARD})
        patch(a, "boards/W1.json", lambda d: d.update(identity="bot"))
        self.assertEqual(run(diff_handedits.main, [a, a])[0], 2)

    def test_different_documents_same_content_fail(self):
        a = make_evidence(self, "a", GOOD, doc_id="DOC_A")
        b = make_evidence(self, "b", GOOD, doc_id="DOC_B")
        self.assertEqual(run(diff_handedits.main, [a, b])[0], 2)

    def test_board_file_replaced_after_collection_fails(self):
        doc = GOOD + '<whiteboard token="W1"></whiteboard>'
        a = make_evidence(self, "a", doc, boards={"W1": BOARD})
        patch(a, "boards/W1.json", lambda d: d["data"].update(nodes=[]), keep_hash=True)
        self.assertEqual(run(diff_handedits.main, [a, a])[0], 2)

    def test_truncated_board_fails(self):
        doc = GOOD + '<whiteboard token="W1"></whiteboard>'
        a = make_evidence(self, "a", doc, boards={"W1": BOARD})
        patch(a, "boards/W1.json", lambda d: d["data"].update(partial=True))
        self.assertEqual(run(diff_handedits.main, [a, a])[0], 2)

    def test_mixed_evidence_and_plain_file_fails(self):
        a = make_evidence(self, "a", GOOD)
        self.assertEqual(run(diff_handedits.main, [a, self.write("p.xml", GOOD)])[0], 2)

    def test_bot_empty_success_board_cannot_pass(self):
        """bot 读用户画板可能返回 ok=true、nodes=[]：两边都空也不能判为无差异。"""
        doc = self.write("d.xml", '<whiteboard token="W1"></whiteboard>')
        for side in ("ba", "bb"):
            self.write("%s/W1.json" % side, json.dumps({"ok": True, "identity": "bot", "data": {"nodes": []}}))
        code, out = run(diff_handedits.main, [doc, doc, "--boards-before", str(self.d / "ba"),
                                              "--boards-after", str(self.d / "bb")])
        self.assertEqual(code, 2, out)

    def test_mixed_identity_evidence_fails(self):
        doc = GOOD + '<whiteboard token="W1"></whiteboard>'
        a = make_evidence(self, "a", doc, boards={"W1": BOARD})
        b = make_evidence(self, "b", doc, boards={"W1": BOARD}, identity="bot")
        self.assertEqual(run(diff_handedits.main, [a, b])[0], 2)


class CollectEvidenceTest(Tmp):
    """collect_evidence.py：用假的 lark-cli 响应测翻页、身份、文档归属和失败不写清单。"""

    def fake(self, identity="user", comment_token="D", content=None, extra_comment_page=False):
        content = content or (GOOD + '<whiteboard token="W1"></whiteboard>')

        def cli(base, args):
            cmd = args[0] + " " + args[1]
            tok = args[args.index("--page-token") + 1] if "--page-token" in args else None
            if cmd == "docs +fetch":
                return {"ok": True, "identity": identity, "data": {"document": {
                    "content": content, "document_id": "D", "revision_id": 7}}}
            if cmd == "docs +history-list":
                if tok is None:
                    return {"ok": True, "identity": identity, "data": {"entries": [], "has_more": True, "page_token": "p2"}}
                return {"ok": True, "identity": identity, "data": {"entries": [
                    {"history_version_id": "H", "revision_id": 7, "edit_time": "2026-12-16T00:00:00Z"}], "has_more": False}}
            if cmd == "drive +list-comments":
                assert "--solved-status" in args and args[args.index("--solved-status") + 1] == "all"
                more = extra_comment_page and tok is None
                return {"ok": True, "identity": identity, "data": {"items": [], "has_more": more, "count": 0,
                                                                   "file_type": "docx", "page_token": "c2",
                                                                   "file_token": comment_token}}
            if cmd == "whiteboard +query":
                return {"ok": True, "identity": identity, "data": {"nodes": BOARD}}
            raise AssertionError(cmd)
        return cli

    def run_with(self, cli, out="ev", extra=()):
        saved = collect_evidence.cli
        collect_evidence.cli = cli
        try:
            return run(collect_evidence.main, ["--doc", "DOC", "--out", str(self.d / out)] + list(extra))
        finally:
            collect_evidence.cli = saved

    def test_collects_all_pages_and_writes_manifest(self):
        code, out = self.run_with(self.fake(extra_comment_page=True))
        self.assertEqual(code, 0, out)
        m = json.loads((self.d / "ev" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(m["history"]["files"], ["history-001.json", "history-002.json"])
        self.assertEqual(len(m["comments"]["files"]), 2)
        self.assertEqual(list(m["boards"]), ["W1"])
        self.assertEqual(run(pick_history.main, ["--manifest", str(self.d / "ev")])[1].strip().splitlines()[-1], "H")

    def test_wrong_identity_or_other_doc_writes_no_manifest(self):
        self.assertEqual(self.run_with(self.fake(identity="bot"), "a")[0], 1)
        self.assertFalse((self.d / "a" / "manifest.json").exists())
        self.assertEqual(self.run_with(self.fake(comment_token="OTHER"), "b")[0], 1)
        self.assertFalse((self.d / "b" / "manifest.json").exists())
        self.assertEqual(self.run_with(self.fake(content="<fragment><p>x</p></fragment>"), "c")[0], 1)

    def test_identity_cannot_be_downgraded(self):
        with self.assertRaises(SystemExit):
            self.run_with(self.fake(), "x", extra=["--identity", "bot"])
        self.assertEqual(self.run_with(self.fake(identity="bot"), "y")[0], 1)

    def test_page_token_loop_and_truncation_abort(self):
        def loop(base, args):
            if args[:2] == ["docs", "+history-list"]:
                return {"ok": True, "identity": "user", "data": {"entries": [], "has_more": True, "page_token": "same"}}
            return self.fake()(base, args)
        self.assertEqual(self.run_with(loop, "l")[0], 1)
        self.assertFalse((self.d / "l" / "manifest.json").exists())

        def trunc(base, args):
            r = self.fake()(base, args)
            if args[:2] == ["drive", "+list-comments"]:
                r["data"]["truncated"] = True
            return r
        self.assertEqual(self.run_with(trunc, "t")[0], 1)
        self.assertFalse((self.d / "t" / "manifest.json").exists())

    def test_non_empty_out_dir_refused(self):
        (self.d / "busy").mkdir()
        (self.d / "busy" / "x.json").write_text("{}")
        self.assertEqual(self.run_with(self.fake(), "busy")[0], 1)

    def test_manifest_hashes_every_file(self):
        self.assertEqual(self.run_with(self.fake(), "h")[0], 0)
        m, _ = collect_evidence.load_manifest(self.d / "h")
        self.assertEqual(len(m["sha256"]), 1 + len(m["history"]["files"]) + len(m["comments"]["files"]) + len(m["boards"]))

    def test_manifest_records_page_chain(self):
        self.assertEqual(self.run_with(self.fake(extra_comment_page=True), "d")[0], 0)
        m = json.loads((self.d / "d" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(m["history"]["page_tokens"], [None, "p2"])
        self.assertEqual(m["comments"]["page_tokens"], [None, "c2"])


class BoardLayerTest(Tmp):
    """第 2 轮审查 LDR242-P1-01：只交换两个图形的图层顺序也要报差异；服务端返回顺序不同不算差异。"""

    def test_layer_swap_detected_and_response_order_ignored(self):
        doc = self.write("d.xml", '<whiteboard token="WB1"></whiteboard>')
        a = [{"id": "s1", "type": "composite_shape", "x": 0, "y": 0, "z_index": 1},
             {"id": "s2", "type": "composite_shape", "x": 10, "y": 10, "z_index": 2}]
        swapped = [dict(a[0], z_index=2), dict(a[1], z_index=1)]
        reordered = [a[1], a[0]]
        for d, nodes in (("ba", a), ("bs", swapped), ("br", reordered)):
            self.write("%s/WB1.json" % d, json.dumps({"ok": True, "identity": "user", "data": {"nodes": nodes}}))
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
