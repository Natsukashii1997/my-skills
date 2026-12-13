"""用真实子命令与临时主干验证交付边界。所有样本为合成。"""
import contextlib, io, json, sys, tempfile, unittest
from argparse import Namespace
from pathlib import Path
here=Path(__file__).resolve().parent
sys.path[:0]=[str(here),str(here.parent/'scripts')]
import skill_evolution as se
import weekly as w
import make_fixture as mf


def put(file,data):
    file.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
    return file


def record(code,session,first):
    return dict(id=code,session_id=session,first={"text":first},start_local="2026-11-02")


example="""### N1 竞品变动复查
- **依据**：H01、H02 两张独立任务单
- **损失**：都重复核对发布日期
- **最小改法**：先比对发布时间
- **不用技能**：单列链接没有时序
- **验证**：漏检旧稿，新稿只保留本周，正常结果不丢
- **推荐**：做"""


class Weekly(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        mf.build_ledger_case(root)
        self.base=root/"base"
        self.prev=self.base/"2026-10-19_2026-10-26"
        self.letter=self.prev/"提案.md"
        self.dec=self.base/"decisions.md"
        self.orig=self.dec.read_bytes()
        self.bl=put(root/"snapshot.json",dict(original={self.prev.name:w.digest(self.letter.read_bytes())},
                    prefix_bytes=len(self.orig),sha256=w.digest(self.orig)))
        self.dir=self.base/"2026-11-02_2026-11-09"
        self.dir.mkdir(mode=0o700)
        self.file=self.dir/"草案.md"
        self.file.write_text(example)
        self.data=dict(window=dict(start="2026-11-02",end_exclusive="2026-11-09",timezone="Asia/Shanghai"),
                       gaps=[],usage=[],sessions=[record("H01","a","问甲"),record("H02","b","问乙")])
        self.sessions=put(self.dir/"sessions.json",self.data)
        self.args=Namespace(base=self.base,repo=root/"repo",baseline=self.bl,snapshot=None)

    def run_cli(self,*args):
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            return se.main(["check",str(self.file),"--repo",str(self.args.repo),"--base",str(self.base),
                            "--baseline",str(self.bl),*args])

    def book(self):
        return w.ledger(self.args)

    def draft(self,text):
        self.file.write_text(text)
        return w.review(self.file,self.base,self.bl)

    def reject(self,text=example):
        with self.assertRaises(ValueError):
            self.draft(text)

    def test_main_and_branch(self):
        b=self.book()
        self.assertEqual({r["issue"]:r["fact"] for r in b["items"]},{13:"主干有对应合入记录",11:"分支有提交，交付待核",12:"交付情况未知"})
        self.assertNotIn("resume",b)
        self.assertNotIn("due",b)

    def test_exact_open(self):
        self.args.snapshot=put(self.base/"x",dict(prs=[dict(state="OPEN",headRefName="claude/110-c",number=21),
                                                    dict(state="OPEN",headRefName="claude/11-x",number=20)]))
        row=next(r for r in self.book()["items"] if r["issue"]==11)
        self.assertEqual(row["open_pr"],[20])
        self.assertEqual(row["fact"],"快照有在审请求")

    def test_closed_not_merged(self):
        self.args.snapshot=put(self.base/"x",dict(issues=[dict(state="closed",number=11)]))
        self.assertEqual(next(r for r in self.book()["items"] if r["issue"]==11)["fact"],"任务单已关，交付另核")

    def test_i1_no_snapshot(self):
        self.args.baseline=None
        b=self.book()
        self.assertTrue(b["pause_new"])
        self.assertTrue(all(r["reply"]=="待核" and not r["issue"] for r in b["items"]))

    def test_i1_edit_original(self):
        self.letter.write_text(self.letter.read_text().replace("访谈纪要入库","采购汇总"))
        with self.assertRaisesRegex(ValueError,"快照"):self.book()

    def test_i1_changed_decision(self):
        self.dec.write_text(self.dec.read_text().replace("做","不做"))
        with self.assertRaisesRegex(ValueError,"原件"):self.book()

    def test_f2_renamed(self):
        copy=self.base/(self.prev.name+"-2")
        copy.mkdir()
        (copy/"sessions.json").write_bytes((self.prev/"sessions.json").read_bytes())
        (copy/"提案.md").write_text(self.letter.read_text().replace("访谈纪要入库","采购汇总"))
        with self.assertRaisesRegex(ValueError,"换题"):self.book()

    def test_i7(self):
        self.assertEqual(self.run_cli("--save"),0)
        self.assertEqual(self.book()["first"],["2026-11-02/N1"])
        retry=self.base/(self.dir.name+"-2")
        retry.mkdir(mode=0o700)
        (retry/"sessions.json").write_bytes(self.sessions.read_bytes())
        self.file=retry/"草案.md"
        self.file.write_text("本周无新增")
        self.assertEqual(self.run_cli("--save"),0)
        self.assertEqual(self.book()["first"],["2026-11-02/N1"])
        self.assertEqual(len(self.book()["items"]),4)

    def test_i5_read_only_no_decide(self):
        with self.assertRaises(SystemExit),contextlib.redirect_stderr(io.StringIO()):se.main(["decide"])
        self.assertEqual(self.run_cli(),0)
        self.assertFalse((self.dir/"提案.md").exists())
        self.assertEqual(self.dec.read_bytes(),self.orig)

    def test_f1_and_i3_no_effect_from_report(self):
        before=self.book()
        (self.dir/"提案.md").write_text("## 四\n- **2026-10-19/E1 doc-polish**：样本改善。")
        put(self.dir/"results.json",{"actual":True})
        self.assertEqual(before,self.book())
        self.reject(example.replace("漏检旧稿","样本改善"))

    def test_pin(self):
        rev=self.draft(example)["2026-11-02/N1"]
        self.assertEqual(self.run_cli("--save"),0)
        self.dec.write_bytes(self.orig+("| 2026-11-11 | 2026-11-02 周 N1 竞品复查 | 不做 | 版本指纹："+rev+"；出处：合成定位 |\n").encode())
        self.assertFalse(self.book()["pause_new"])
        self.dec.write_text(self.dec.read_text().replace(rev,'0'*64))
        book=self.book()
        self.assertEqual(book["first"],["2026-11-02/N1"])
        self.assertTrue(book["pause_new"])
        self.assertEqual(book["items"][0]["link"],"指纹不符")
        self.assertEqual(book["verify_delivery"],["2026-10-19/N1"])

    def test_mistyped_pin_only_holds_affected_item(self):
        self.dec.write_bytes(self.orig+("| 2026-11-12 | 2026-10-19 周 N2 标题 | 做 | 版本指纹："+"A"*64+"；出处：本机 |\n").encode())
        self.assertEqual(self.book()["first"],["2026-10-19/N2"])
        self.assertEqual(self.run_cli(),2)
        self.file.write_text("本周无新增")
        self.assertEqual(self.run_cli("--save"),0)
        text=(self.dir/"提案.md").read_text()
        self.assertIn("待核",text)
        self.assertIn("2026-10-19/N1",text)
        self.assertNotIn("A"*64,text)

    def test_no_reuse(self):
        self.assertEqual(self.run_cli("--save"),0)
        self.assertEqual(self.run_cli("--save"),2)
        self.assertEqual(self.run_cli("--save","--find-new","local/qa-1"),2)

    def test_hold_override_does_not_decide(self):
        self.assertEqual(self.run_cli("--save"),0)
        nxt=self.base/"2026-11-09_2026-11-16"
        nxt.mkdir(mode=0o700)
        self.data["window"].update(start="2026-11-09",end_exclusive="2026-11-16")
        put(nxt/"sessions.json",self.data)
        self.file=nxt/"草案.md"
        self.file.write_text(example.replace("N1","E1"))
        self.assertEqual(self.run_cli(),2)
        self.assertEqual(self.run_cli("--find-new","local/qa-1","--save"),0)
        self.assertIn("local/qa-1",(nxt/"提案.md").read_text())
        self.assertTrue(self.book()["pause_new"])

    def test_gap(self):
        self.data["gaps"]=["read_error"]
        put(self.sessions,self.data)
        self.reject()
        self.assertEqual(self.draft("本周无新增"),{})

    def test_same_day_ok(self):
        self.assertEqual(len(self.draft(example)),1)

    def test_duplicates(self):
        for change in ({"template":1},{"same_first_as":"H01"},{"session_id":"a"},{"first":{"text":"问甲"}}):
            self.data["sessions"][1]=dict(record("H02","b","问乙"),**change)
            put(self.sessions,self.data)
            self.reject()

    def test_not_an_issue(self):
        self.reject(example.replace("H02","#12"))
        self.reject(example.replace("H02","H33"))
        self.reject(example.replace("H02","H01"))

    def test_previous_observation(self):
        prior=w.read(self.prev/"sessions.json")
        prior["sessions"]=[record("H27","c","早期案例")]
        put(self.prev/"sessions.json",prior)
        ok=example.replace("、H02","")+"\n- **沿用**：2026-10-19/N2 #12 H27"
        self.assertEqual(len(self.draft(ok)),1)
        for a,b in [("H27","H28"),("#12","#11"),("N2","N1")]:
            self.reject(ok.replace(a,b))
        prior["sessions"][0]["session_id"]="a"
        put(self.prev/"sessions.json",prior)
        self.reject(ok)

    def test_multiple_or_incomplete(self):
        self.reject(example+"\n"+example.replace("N1","E1"))
        self.reject(example.replace("**验证**","**损失**"))
        self.reject(example.replace("### N1","## N1"))
        self.reject("本周无新增\n"+example)

    def test_wrong_window(self):
        self.data["window"]["timezone"]="UTC"
        put(self.sessions,self.data)
        with self.assertRaisesRegex(ValueError,"时区"):self.draft(example)

    def test_refuse_overwrite(self):
        file=self.dir/"提案.md"
        file.write_text("本周无新增")
        self.assertEqual(self.run_cli("--save"),2)
        self.assertEqual(file.read_text(),"本周无新增")

    def test_save_rejects_repo(self):
        (self.dir/".git").mkdir()
        self.assertEqual(self.run_cli("--save"),2)
        self.assertFalse((self.dir/"提案.md").exists())

    def test_can_correct_unbound_reply(self):
        self.args.baseline=None
        b=self.book()
        revision=next(r for r in b["items"] if r["item"].endswith("/N2"))["revision"]
        line="| 2026-10-30 | 2026-10-19 周 N2 竞品周扫 | 观察 | 补核原件；版本指纹："+revision+"；出处：合成定位 |"
        self.dec.write_bytes(self.orig+(line+"\n").encode())
        self.assertNotIn("2026-10-19/N2",self.book()["first"])
        self.assertEqual(len(self.book()["first"]),2)

    def test_previous_observation_no_issue(self):
        prior=w.read(self.prev/"sessions.json")
        prior["sessions"]=[record("H27","c","真实历史任务")]
        put(self.prev/"sessions.json",prior)
        raw=self.orig.replace(b"my-skills#12",b"")
        self.dec.write_bytes(raw)
        put(self.bl,dict(w.read(self.bl),sha256=w.digest(raw),prefix_bytes=len(raw)))
        ok=example.replace("、H02","")+"\n- **沿用**：2026-10-19/N2 H27"
        self.assertTrue(self.draft(ok))
        self.reject(ok.replace("N2 H27","N2 #12 H27"))

    def test_repeat_is_valid_evidence_of_a_bug(self):
        self.data["sessions"][1].update(same_first_as="H01",first={"text":"问甲"})
        put(self.sessions,self.data)
        self.assertTrue(self.draft(example.replace("N1","E1")))
        self.reject()

    def test_redacted_context(self):
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            root=mf.build(Path(td)/"logs")
            file=next(root.rglob("push-3.jsonl"))
            text=subprocess.check_output([sys.executable,"-B",str(here.parents[1]/"session-retro/scripts/session_retro.py"),
                                          "context",str(file),"--line","8"],text=True)
            self.assertNotIn(mf.FAKE_KEY,text)
            self.assertIn("风险要单独列",text)

    def test_undated_report(self):
        self.data["created_unknown"]=["box"]
        put(self.sessions,self.data)
        self.assertEqual(self.run_cli("--save"),0)
        self.assertIn("1 项未查到建档时间",(self.dir/"提案.md").read_text())

    def reset_legacy(self,raw):
        self.dec.write_bytes(raw)
        put(self.bl,dict(w.read(self.bl),prefix_bytes=len(raw),sha256=w.digest(raw)))

    def test_legacy_missing_zone(self):
        p=self.prev/"sessions.json"
        data=w.read(p)
        del data["window"]["timezone"]
        put(p,data)
        self.assertEqual(len(self.book()["items"]),3)
        self.assertTrue(self.book()["warnings"])
        self.file.write_text("本周无新增")
        self.assertEqual(self.run_cli("--save"),0)
        self.assertEqual(self.dec.read_bytes(),self.orig)
        self.args.baseline=None
        with self.assertRaises((ValueError,KeyError)):self.book()

    def test_legacy_no_sessions(self):
        (self.prev/"sessions.json").rename(self.prev/"missing.json")
        self.assertEqual(len(self.book()["items"]),3)
        self.assertTrue(self.book()["warnings"])
        self.file.write_text("本周无新增")
        self.assertEqual(self.run_cli("--save"),0)
        self.assertEqual(self.dec.read_bytes(),self.orig)

    def test_known_window_conflict_not_defaulted(self):
        p=self.prev/"sessions.json"
        data=w.read(p)
        data["window"]["timezone"]="UTC"
        put(p,data)
        with self.assertRaises(ValueError):self.book()

    def test_markdown_separator_and_reply(self):
        raw=self.orig.decode().replace("|---|---|---|---|","| --- | :---: | --- | ---: |")
        self.reset_legacy(raw.encode())
        self.assertFalse(self.book()["pause_new"])
        self.reset_legacy(raw.replace("| 做 |","| 做，下周再看 |",1).encode())
        book=self.book()
        self.assertEqual(book["first"],["2026-10-19/N1"])
        self.assertIn("决定第",str(book["warnings"]))
        self.assertTrue(any(r["pr"]==14 for r in book["items"]))
        self.reject()
        self.file.write_text("本周无新增")
        old=self.dec.read_bytes()
        self.assertEqual(self.run_cli("--save"),0)
        self.assertEqual(old,self.dec.read_bytes())

    def test_unknown_line_reports_gap(self):
        self.reset_legacy(self.orig+b"2026-10-27 broken\n")
        self.assertTrue(self.book()["pause_new"])
        self.reject()
        self.file.write_text("本周无新增")
        self.assertEqual(self.run_cli("--save"),0)

    def test_unknown_repo_preserves_facts(self):
        self.args.repo=self.dir/"absent"
        book=self.book()
        self.assertTrue(book["warnings"])
        self.assertTrue(all(r["fact"]=="交付情况未知" for r in book["items"]))
        self.assertEqual(len(book["items"]),3)

    def test_override_needs_source_and_never_approves(self):
        self.args.baseline=None
        self.assertTrue(self.book()["pause_new"])
        self.assertEqual(self.run_cli("--save"),0)
        args=["check",str(self.file),"--base",str(self.base),"--repo",str(self.args.repo),"--find-new"]
        with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            se.main(args)

    def test_interrupted_scan_new_directory(self):
        from unittest.mock import patch
        from datetime import date
        with patch.object(Path,"home",return_value=self.base.parent):
            start,end=date(2026,11,2),date(2026,11,9)
            target=se.default_out(start,end)
            target.mkdir(parents=True)
            (target/"index.md").write_text("partial")
            self.assertEqual(se.default_out(start,end).name,target.name+"-2")

    def test_read_only_follow_up(self):
        book=self.book()
        self.assertEqual(book["verify_delivery"],["2026-10-19/N1"])
        self.assertNotIn("resume",book)
        self.assertEqual(self.dec.read_bytes(),self.orig)
