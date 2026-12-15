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


def record(code,session,first,day="2026-11-02"):
    return dict(id=code,session_id=session,file=session+".jsonl",first={"line":1,"text":first},start_local=day)


example="""### N1 竞品变动复查
- **依据**：H01、H02
- **事实**：两张独立任务单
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
        self.dec.write_bytes(self.orig+("| 2026-11-11 | 2026-11-02 周 N1 竞品变动复查 | 不做 | 版本指纹："+rev+"；出处：合成定位 |\n").encode())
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
        self.data["sessions"]=[record("H01","c","问丙","2026-11-09"),record("H02","d","问丁","2026-11-09")]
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
        for change in ({"template":1},{"same_first_as":"H01"},{"session_id":"a"},{"first":{"line":1,"text":"问甲"}}):
            self.data["sessions"][1]=dict(record("H02","b","问乙"),**change)
            put(self.sessions,self.data)
            self.reject()

    def test_not_an_issue(self):
        self.reject(example.replace("H02","#12"))
        self.reject(example.replace("H02","H33"))
        self.reject(example.replace("H02","H01"))

    def test_cross_week_ids_do_not_count_as_local(self):
        # SE221-P1-06 真实扫描中同号的 H07 也不能顶替旧案的依据。
        root=mf.build(self.base.parent/"logs")
        out=self.base/(self.dir.name+"-2")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(se.main(["scan","--start","2026-11-02","--end","2026-11-09",
                    "--claude-root",str(root/"claude"),"--codex-root",str(root/"codex"),
                    "--skills-root",str(root/"skills"),"--own-skills-root",str(root/"skills"),"--out",str(out)]),0)
        self.file=out/"草案.md"
        local=example.replace("H01、H02","H06、H07")
        self.assertTrue(self.draft(local))
        for ref in ("2026-10-19/N2 #12 H07","2026-10-19 H07","N2 #12 H07","旧案 N2 的 H07",
                    "H07（2026-10-19/N2）","上周 H07","2026-10-19/N2 #12，H07","2026-10-19 当周 H07"):
            with self.subTest(ref=ref):
                self.file.write_text(local.replace("H07",ref))
                self.assertEqual(self.run_cli(),2)
        self.assertTrue(self.draft(local.replace("两张独立任务单","H06 核对 2026-10-19 的公告，H07 查上线日")))
        self.assertTrue(self.draft(local.replace("两张独立任务单","对照上周文件")))

    def test_old_task_needs_location_and_consistent_time(self):
        # SE221-P1-07 旧稿能报进度，不代表其中每条证据都可回查。
        path=self.prev/"sessions.json"
        data=w.read(path)
        row=data["sessions"][0]
        cross=example.replace("、H02","")+"\n- **沿用**：2026-10-19/N2 #12 H27"
        self.assertTrue(self.draft(cross))
        for change in (dict(session_id=" "),dict(file=" "),dict(first={"text":"旧任务"}),
                       dict(first={"line":True,"text":"旧任务"}),dict(first={"line":0,"text":"旧任务"}),
                       dict(start="2026-11-03T00:00:00Z",end="2026-11-03T00:01:00Z",
                            start_local="11-03 08:00",end_local="08:01"),
                       dict(end="2026-10-25T16:00:00Z",end_local="10-26 00:00"),
                       dict(start="2026-10-18T16:02:00Z",start_local="10-19 00:02"),
                       dict(start_local="11-03 00:00"),dict(end_local="00:04"),dict(start="无效")):
            with self.subTest(change=change):
                data["sessions"]=[dict(row,**change)]
                put(path,data)
                self.reject(cross)
        data["sessions"]=[dict(id="H27",session_id=" ",first={"text":"旧任务"})]
        put(path,data)
        self.file.write_text(cross)
        self.assertEqual(self.run_cli("--save"),2)
        self.assertEqual(len(self.book()["items"]),3)
        self.file.write_text("本周无新增")
        self.assertEqual(self.run_cli("--save"),0)

    def test_local_task_time_and_location(self):
        row=self.data["sessions"][1]
        for change in (dict(start_local="2026-11-09"),dict(file=""),dict(start_local=None),
                       dict(session_id=" a "),dict(file="a.jsonl")):
            with self.subTest(change=change):
                self.data["sessions"][1]=dict(row,**change)
                put(self.sessions,self.data)
                self.reject()
        self.data["sessions"][1]=dict(row,start="2026-11-02T15:59:59Z",end="2026-11-02T16:00:00Z",
                                     start_local="11-02 23:59",end_local="11-03 00:00")
        put(self.sessions,self.data)
        self.assertTrue(self.draft(example))

    def test_previous_observation(self):
        prior=w.read(self.prev/"sessions.json")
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
        raw=self.orig.replace(b"my-skills#12",b"")
        self.dec.write_bytes(raw)
        put(self.bl,dict(w.read(self.bl),sha256=w.digest(raw),prefix_bytes=len(raw)))
        ok=example.replace("、H02","")+"\n- **沿用**：2026-10-19/N2 H27"
        self.assertTrue(self.draft(ok))
        self.reject(ok.replace("N2 H27","N2 #12 H27"))

    def test_repeat_is_valid_evidence_of_a_bug(self):
        self.data["sessions"][1].update(same_first_as="H01",first={"line":1,"text":"问甲"})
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

    def test_two_in_flight(self):
        self.reset_legacy(self.orig.replace("观察".encode(),"做".encode()))
        self.args.snapshot=put(self.base/"status.json",dict(prs=[
            dict(number=41,headRefName="codex/11-a",state="OPEN"),
            dict(number=42,headRefName="claude/12-b",state="OPEN")]))
        self.assertTrue(self.book()["pause_new"])
        self.assertIn("来源",self.book()["source"])
        self.assertEqual(len(self.book()["in_flight"]),2)
        self.assertEqual(self.run_cli("--snapshot",str(self.args.snapshot)),2)
        self.assertEqual(self.run_cli("--save"),2)
        self.assertEqual(self.run_cli("--find-new","local/qa","--save"),0)
        self.assertIn("在途",(self.dir/"提案.md").read_text())

    def test_legacy_contradictions(self):
        for needle,repl in [("访谈纪要入库","采购汇总"),("| 做 |","| 做；更正为不做 |"),("| 做 |","| 做（后改为不做） |")]:
            self.reset_legacy(self.orig.decode().replace(needle,repl,1).encode())
            self.assertEqual(self.book()["first"],["2026-10-19/N1"])
            self.assertEqual(self.run_cli(),2)

    def test_late_earlier_reply(self):
        rev=self.draft(example)["2026-11-02/N1"]
        self.assertEqual(self.run_cli("--save"),0)
        def row(day,reply):
            return f"| 2026-11-{day} | 2026-11-02 周 N1 竞品变动复查 | {reply} | 版本指纹：{rev}；出处：本机定位 |\n"
        self.dec.write_bytes(self.orig+(row(12,"不做")+row(10,"做")).encode())
        self.assertEqual(self.book()["first"],["2026-11-02/N1"])
        self.assertNotIn("2026-11-02/N1",self.book()["verify_delivery"])

    def test_shared_pr_cannot_replace_an_existing_pr(self):
        line="| 2026-10-26 | 2026-10-19 周 N1 访谈纪要入库 | 改动确认回「都按推荐」 | 和上一行同一个 PR |"
        self.reset_legacy((self.orig.decode().replace("my-skills#11","my-skills#11；PR #15")+line+"\n").encode())
        row=next(i for i in self.book()["items"] if i["item"].endswith("/N1"))
        self.assertEqual((row["pr"],row["reply"]),(15,"待核"))
        self.assertNotIn("合入",row["fact"])

    def test_unreadable_old_week(self):
        future=self.base/"2026-10-26_2026-11-02"
        future.mkdir()
        (future/"提案.md").write_text(example)
        put(future/"sessions.json",dict(window=dict(start="2026-10-26",end_exclusive="2026-11-02",timezone="Asia/Shanghai")))
        from unittest.mock import patch
        import os
        old=os.listdir
        def partial(path):
            if Path(path)==future:raise PermissionError()
            return old(path)
        if os.getuid()!=0:
            future.chmod(0)
            self.addCleanup(future.chmod,0o700)
        with patch("weekly.os.listdir",side_effect=partial):
            self.assertTrue(self.book()["pause_new"])
            self.assertEqual(len(self.book()["items"]),3)
            self.assertEqual(self.run_cli("--find-new","local/override"),2)
            self.file.write_text("本周无新增")
            self.assertEqual(self.run_cli("--save"),0)

    def test_tail_newline(self):
        self.reset_legacy(self.orig.rstrip(b"\n"))
        self.dec.write_bytes(self.orig+b"\n")
        self.assertFalse(self.book()["pause_new"])

    def test_parallel_and_second_item(self):
        import subprocess, shutil
        other=self.dir.with_name(self.dir.name+"-2")
        shutil.copytree(self.dir,other)
        (other/"草案.md").write_text(example.replace("竞品变动复查","替代流程"))
        def runner(folder):
            return subprocess.Popen([sys.executable,"-B",se.__file__,"check",folder/"草案.md",
                      "--base",self.base,"--repo",self.args.repo,"--baseline",self.bl,"--save"],
                      stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        procs=[runner(f) for f in (self.dir,other)]
        self.assertEqual(sorted(p.wait(timeout=30) for p in procs),[0,2])
        item=next(i for i in self.book()["items"] if i["item"]=="2026-11-02/N1")
        self.file=next(f/"草案.md" for f in (self.dir,other) if not (f/"提案.md").exists())
        self.dec.write_bytes(self.orig+(f'| 2026-11-13 | 2026-11-02 周 N1 {item["title"]} | 不做 | 版本指纹：{item["revision"]}；出处：原件 |\n').encode())
        self.assertFalse(self.book()["pause_new"])
        self.file.write_text(example.replace("N1","N2"))
        self.assertEqual(self.run_cli("--save"),2)
        self.assertEqual(self.run_cli("--save","--find-new","reply/01"),2)
        self.file.write_text("本周无新增")
        self.assertEqual(self.run_cli("--save"),0)

    def test_mixed_in_flight_and_two_branches(self):
        import subprocess
        self.reset_legacy(self.orig.replace("观察".encode(),"做".encode()))
        self.args.snapshot=put(self.base/"open.json",dict(prs=[dict(number=123,headRefName="claude/12-b",state="OPEN")]))
        self.assertEqual(self.run_cli("--snapshot",str(self.args.snapshot)),2)
        self.args.snapshot=None
        subprocess.run(["git","-C",self.args.repo,"branch","codex/12-b","claude/11-interview-intake"],check=True)
        self.assertTrue(self.book()["pause_new"])
        self.assertEqual(self.run_cli(),2)

    def test_explicit_revision(self):
        import shutil
        rev=self.draft(example)["2026-11-02/N1"]
        self.assertEqual(self.run_cli("--save"),0)
        self.dec.write_bytes(self.orig+(f'| 2026-11-12 | 2026-11-02 周 N1 竞品变动复查 | 观察 | 版本指纹：{rev}；出处：原件 |\n').encode())
        other=self.dir.with_name(self.dir.name+"-2")
        shutil.copytree(self.dir,other,ignore=shutil.ignore_patterns("提案.md"))
        self.file=other/"草案.md"
        prev="2026-11-02/N1@"+rev
        self.file.write_text(example.replace("N1","N2").replace("竞品变动复查","其他任务"))
        self.assertEqual(self.run_cli("--revise",prev),2)
        self.file.write_text(example.replace("N1","N2").replace("发布时间","首次发布时间"))
        self.assertEqual(self.run_cli("--revise",prev,"--save"),0)
        self.assertEqual(self.book()["first"],["2026-11-02/N2"])

    def test_vetted_migration_is_bound_to_row_and_revision(self):
        raw=self.orig.decode().replace("访谈纪要入库","访谈入库").replace("做 | my-skills#11","做（待核细节） | my-skills#11")
        line=next(x for x in raw.splitlines() if "#11" in x)
        self.reset_legacy(raw.encode())
        book=self.book()
        self.assertEqual(book["first"],["2026-10-19/N1"])
        r=book["items"][0]
        key=w.digest(line.encode())
        for sha,expected in [("0"*64,True),(r["revision"],False)]:
            binding={key:dict(item=r["item"],revision=sha,reply="做")}
            put(self.bl,dict(w.read(self.bl),verified_rows=binding))
            self.assertEqual(bool(self.book()["first"]),expected)

    def test_ambiguous_decision_day(self):
        rev=self.draft(example)["2026-11-02/N1"]
        self.assertEqual(self.run_cli("--save"),0)
        def line(day,reply):
            return f"| {day} | 2026-11-02 周 N1 竞品变动复查 | {reply} | 版本指纹：{rev}；出处：原件 |\n"
        for date in ("20261110","2026-W46-2","2026-11-12"):
            self.dec.write_bytes(self.orig+(line("2026-11-12","不做")+line(date,"做")).encode())
            self.assertEqual(self.book()["first"],["2026-11-02/N1"])

    def test_reference_slot_is_not_prose(self):
        for date in ("上一周","上周三的","10-19","前次"):
            self.file.write_text(example.replace("H02",date+" H02"))
            self.assertEqual(self.run_cli(),2)

    def test_shifted_window(self):
        self.assertEqual(self.run_cli("--save"),0)
        folder=self.dir.with_name("2026-11-03_2026-11-10")
        folder.mkdir(mode=0o700)
        self.data["window"].update(start="2026-11-03",end_exclusive="2026-11-10")
        for row in self.data["sessions"]:row["start_local"]="2026-11-04"
        put(folder/"sessions.json",self.data)
        self.file=folder/"草案.md"
        self.file.write_text(example)
        self.assertEqual(self.run_cli("--find-new","owner/01","--save"),2)

    def test_snapshot_is_a_hint(self):
        for data in ([],{"source":[]},{"source":"   "},{"source":"远端实时全量"},{"source":"说明\n### N1 无关"}):
            self.args.snapshot=put(self.base/"source.json",data)
            book=self.book()
            self.assertIsInstance(book["source"],str)
            self.assertIn("快照",book["source"])
            self.assertNotIn("\n",book["source"])
            self.assertNotEqual(book["source"],"远端实时全量")
            self.assertEqual(len(book["items"]),3)

    def test_archive_outside_weekly_namespace(self):
        folder=self.base/"archive"
        folder.mkdir()
        (folder/"提案.md").write_text("其他资料")
        self.assertFalse(self.book()["pause_new"])

    def bind_row(self,raw,line,item,reply,**extra):
        self.reset_legacy(raw.encode())
        data=w.read(self.bl)
        row=next(i for i in self.book()["items"] if i["item"]==item)
        entry=dict(item=item,revision=row["revision"],**extra)
        if reply is not None:
            entry["reply"]=reply
        put(self.bl,dict(data,verified_rows={w.digest(line.encode()):entry}))

    def test_migration_cannot_change_negative_reply(self):
        raw=self.orig.decode().replace("观察","不做")
        line=next(l for l in raw.splitlines() if "#12" in l)
        for reply in ["做","观察",None,"不做"]:
            self.bind_row(raw,line,"2026-10-19/N2",reply)
            row=next(i for i in self.book()["items"] if i["item"].endswith("/N2"))
            self.assertEqual(row["reply"],"不做" if reply=="不做" else "待核")
            self.assertNotIn(row["item"],self.book()["verify_delivery"])
            self.file.write_text(example.replace("、H02","")+"\n- **沿用**：2026-10-19/N2 #12 H27")
            self.assertEqual(self.run_cli("--find-new","test/qa"),2)

    def test_shared_requires_same_reply(self):
        line="| 2026-10-26 | 2026-10-19 周 N1 访谈纪要入库 | 改动确认回「都按推荐」 | 和上一行同一个 PR |"
        raw=self.orig.decode().replace("观察","做")+line+"\n"
        for reply in [None,"不做","观察","做"]:
            self.bind_row(raw,line,"2026-10-19/N1",reply,pr=14,shared_with="2026-10-19/E1")
            book=self.book()
            row=next(i for i in book["items"] if i["item"].endswith("/N1"))
            self.assertEqual(row["pr"],14 if reply=="做" else None)
            self.assertEqual(row["reply"],"做" if reply=="做" else "待核")
            self.assertEqual(self.run_cli(),0 if reply=="做" else 2)

    def test_reject_path_in_local_slot(self):
        old="2026-10-19_2026-10-26/sessions.json:H02"
        for value in ("H01、"+old,old+"、H01"):
            self.file.write_text(example.replace("H01、H02",value))
            self.assertEqual(self.run_cli("--save"),2)

    def test_legacy_cited_prefix_only(self):
        for value in ("H06 核对公告，H07 查上线日","H06（第32行）","H06，H07"):
            self.assertEqual(w.cited("- **依据**："+value,legacy=True),{"H06"})
        self.assertEqual(w.cited("- **依据**：H06、H07（两次）",legacy=True),{"H06","H07"})

    def test_path_alias_is_not_a_second_location(self):
        import os
        logs=self.base.parent/"logs"
        logs.mkdir()
        a=logs/"a.jsonl"
        a.write_text("one\n")
        os.link(a,logs/"hard.jsonl")
        (logs/"sym.jsonl").symlink_to(a)
        self.data["sessions"][0]["file"]=str(a)
        for suffix in ("./a.jsonl","../logs/a.jsonl","hard.jsonl","sym.jsonl"):
            self.data["sessions"][1]["file"]=str(logs)+"/"+suffix
            put(self.sessions,self.data)
            self.assertEqual(self.run_cli(),2)

    def test_zero_delivery_closes_window(self):
        self.data["gaps"]=["roots_missing"]
        put(self.sessions,self.data)
        self.file.write_text("本周无新增")
        self.assertEqual(self.run_cli("--save"),0)
        retry=self.dir.with_name(self.dir.name+"-2")
        retry.mkdir(mode=0o700)
        put(retry/"sessions.json",dict(self.data,gaps=[]))
        self.file=retry/"草案.md"
        self.file.write_text(example)
        self.assertEqual(self.run_cli("--save"),2)
        self.assertEqual(self.run_cli("--save","--find-new","local/book"),2)
        self.file.write_text("本周无新增")
        self.assertEqual(self.run_cli("--save"),0)

    def test_legacy_qualifier_is_checked_before_extracting_prefix(self):
        draft=example.replace("、H02","")+"\n- **沿用**：2026-10-19/N2 #12 H27"
        original=self.letter.read_text()
        def set_old(value):
            self.letter.write_text(original.replace("H27 一次。",value))
            old=w.read(self.bl)
            old["original"][self.prev.name]=w.digest(self.letter.read_bytes())
            put(self.bl,old)
        for tail in [" 一次。","（第 32 行）","（第 32、33 行）"," 共 3 处"," 共3次"," 核对 2026-10-19 的公告，H07 查上线日",
                     "（2026-10-19_2026-10-26/sessions.json:H27）"]:
            with self.subTest(tail=tail):
                set_old("H27"+tail)
                self.assertTrue(self.draft(draft))
        self.file.write_text(draft)
        for qualifier in ["2026-10-12/N3 #9","2026-10-12_2026-10-19/sessions.json:H27",
                          "2026-10-19_2026-10-27/sessions.json:H27","N3 #9","上周","2026年10月12日",
                          "十月十二日 N 三号","上一期","前一期","旧稿","上轮","某个往期","N三","H27（旧稿）",
                          "2026-10-19_2026-10-26/sessions.json:H99","20261012","10/12","第 32 行，来自 2026-10-12","2026-10-26"]:
            with self.subTest(qualifier=qualifier):
                set_old(f"H27（{qualifier}）")
                self.assertEqual(self.run_cli(),2)
        self.assertEqual(self.run_cli("--save"),2)
        self.assertFalse((self.dir/"提案.md").exists())

    def test_mixed_location_uses_path_and_file_identity(self):
        import os
        logs=self.base.parent/"logs"
        logs.mkdir()
        p=logs/"a.jsonl"
        p.write_text("one\ntwo\n")
        os.link(p,logs/"hard.jsonl")
        self.data["sessions"][0]["file"]=str(p)
        for path in ("temp/../a.jsonl","temp/../hard.jsonl","temp/../absent/a.jsonl"):
            self.data["sessions"][1]["file"]=str(logs)+"/"+path
            if "absent" in path:
                self.data["sessions"][0]["file"]=str(logs/"absent/a.jsonl")
            put(self.sessions,self.data)
            with self.subTest(path=path):
                self.assertEqual(self.run_cli(),2)
        self.data["sessions"][0]["file"]=str(p)
        self.data["sessions"][1].update(file=str(p),first={"line":2,"text":"第二次"})
        put(self.sessions,self.data)
        self.assertEqual(self.run_cli(),0)
