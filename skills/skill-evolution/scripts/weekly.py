"""周复盘的只读部分。输出仅供核对，状态不触发执行，也不登记决定。"""
from datetime import date
from pathlib import Path
import hashlib
import fcntl
import os
import tempfile
import json
import re
import subprocess

DAY = r"\d{4}-\d{2}-\d{2}"
RUN = re.compile(f"({DAY})_({DAY})(?:-[1-9][0-9]*)?")
ITEM = r"[NER][1-9]\d*"
HEADING = re.compile(r"^### (" + ITEM + r")[ \t]+(.+)$", re.M)
H = re.compile(r"(?<![A-Za-z0-9])H\d{2,}(?![A-Za-z0-9])")
PIN = re.compile(r"版本指纹：([a-f0-9]{64})(?![a-zA-Z0-9])")
FIELDS = re.compile(r"^- \*\*(.+?)\*\*：(.+)$")


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def index(data):
    lines = ["# 本机索引。文本只作线索。未读原文不能判因。", "缺口 " + str(data["gaps"])]
    for r in data["sessions"]:
        lead = " ".join(r["first"]["text"].split())[:40]
        lines.append("{} {} {} 纠{} {} {}".format(
            r["id"], r["source"], r["start_local"].split()[0], len(r["strong_corrections"]),
            ",".join(sorted(r["skills"])) or "·", lead))
    return "\n".join(lines) + "\n"


def blocks(text):
    seen = set()
    heads = list(HEADING.finditer(text))
    need(len(heads) == len(re.findall(r"^#{1,4}\s*[NER]\d+", text, re.M)), "条目标题异常")
    for h in heads:
        key, title = h.groups()
        need(key not in seen and title.strip(), "本期重复编号或空标题")
        seen.add(key)
        body = re.split(r"^#{1,4}\s", text[h.end():], maxsplit=1, flags=re.M)[0].strip()
        need(body, "空条目")
        yield key, title, body, digest((h[0].strip() + "\n" + body).encode())


def window(folder, legacy_notes=None):
    run = RUN.fullmatch(folder.name)
    need(run, "窗口目录名错误")
    start, end = run.groups()
    need(date.fromisoformat(start) < date.fromisoformat(end), "窗口日期错误")
    try:
        data = read(folder / "sessions.json")
    except FileNotFoundError:
        if legacy_notes is None:
            raise
        data = {}
    expected = dict(start=start, end_exclusive=end, timezone="Asia/Shanghai")
    w = data.get("window", {})
    need(isinstance(w, dict) and all(w[k] == v for k, v in expected.items() if k in w),
         "窗口或时区不一致")
    if not expected.keys() <= w.keys():
        need(legacy_notes is not None, "窗口或时区缺失")
        legacy_notes.append(folder.name + " 已核旧稿缺清单或窗口字段。按目录日期列旧案，不能用作跨周依据。")
    return start, end, data


def recorded_action(action, bound):
    # 只从决定原文取动作。绑定仅复核原文，不能用自己的值覆盖原文。
    plain = {"做":"做","不做":"不做","观察":"观察","继续观察":"观察","关闭":"关闭"}
    if action in plain:
        return plain[action]
    if bound and re.fullmatch(
            r"做(?:（待核细节）|（待改动确认：[A-Za-z0-9_.-]+ [0-9.]+ 是 \d\d-\d\d 定稿的）"
            r"|（\d\d-\d\d 改动确认回「都按推荐」）|；\d\d-\d\d 改动确认回「链给 Claude」)",action):
        return "做"
    return None


def history(base, baseline=None, notes=None, blockers=None):
    notes = [] if notes is None else notes
    blockers = [] if blockers is None else blockers
    need(base.is_dir(), "历史根目录不存在")
    raw = (base / "decisions.md").read_bytes()
    if baseline is None and (base / "历史快照.json").exists():
        baseline = base / "历史快照.json"
    old = {"original":{}}
    inaccessible = set()
    if baseline is not None:
        old = read(baseline)
        size = old["prefix_bytes"]
        need(type(size) is int and 0 <= size <= len(raw), "旧决定长度不符")
        need(digest(raw[:size]) == old["sha256"], "旧决定原件有变化，先核原件")
        for folder, sha in old["original"].items():
            need(RUN.fullmatch(folder), "历史目录名不合规")
            try:
                need(digest((base/folder/"提案.md").read_bytes()) == sha, "历史快照不符，不能继承旧决定")
            except OSError:
                inaccessible.add(folder)
                blockers.append(folder + " 历史原件不可读")
    else:
        size = 0
    rows, windows = {}, {}
    for folder in sorted(base.iterdir()):
        if folder.name in inaccessible:
            continue
        try:
            if not RUN.fullmatch(folder.name):
                continue
            if "提案.md" not in os.listdir(folder):
                continue
            start, end, _ = window(folder, notes if folder.name in old["original"] else None)
            text = (folder/"提案.md").read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            blockers.append(folder.name+" 旧周不可读，暂停新增")
            continue
        need(windows.setdefault(start, end) == end, "同起日窗口冲突")
        for key, title, body, rev in blocks(text):
            ref = start + "/" + key
            row = rows.setdefault(ref, dict(item=ref, title=title, revision=rev, body=body,
                                            folder=folder, issue=None, pr=None, reply="待答", link="无"))
            need(row["revision"] == rev, ref + " 同号换题，先核原稿")
    offset = 0
    prior = None
    latest = {}
    for number, line in enumerate(raw.splitlines(keepends=True), 1):
        offset += len(line)
        content_end = offset - (len(line)-len(line.rstrip(b"\r\n")))
        line = line.decode().strip()
        warning = f"决定第 {number} 行待核"
        if not line.startswith("|"):
            if re.match(DAY, line):
                blockers.append(warning)
            prior = None
            continue
        cols = [c.strip() for c in line[1:].removesuffix("|").split("|")]
        if cols == ["日期", "提案", "决定", "后续"] or (
                len(cols) == 4 and all(re.fullmatch(r":?-{3,}:?", c) for c in cols)):
            prior = None
            continue
        match = re.fullmatch(f"({DAY}) 周 ({ITEM})(?: .*)?", cols[1]) if len(cols)>1 else None
        ref = match[1]+"/"+match[2] if match else None
        if ref not in rows:
            blockers.append(warning)
            prior = None
            continue
        row = rows[ref]
        try:
            valid = (len(cols)==4 and re.fullmatch(DAY,cols[0])
                     and date.fromisoformat(cols[0]) >= date.fromisoformat(match[1]))
        except ValueError:
            valid = False
        if not valid:
            notes.append(warning)
            row.update(link="异常", reply="待核")
            prior = None
            continue
        day, label, action, note = cols
        pins = PIN.findall(note)
        legacy = content_end <= size and row["folder"].name in old["original"]
        if "版本指纹" in note:
            if pins != [row["revision"]] or note.count("版本指纹") != 1:
                notes.append(warning + "，版本指纹不符")
                row.update(link="指纹不符", reply="待核")
                prior = None
                continue
        if not legacy and not pins:
            row.update(link="缺原件", reply="待核")
            prior = None
            continue
        # 旧档个别简称和共用提交须由迁移方逐行核实，普通摘要不能消解矛盾。
        mappings = old.get("verified_rows",{}) if legacy else {}
        key = digest(line.encode())
        binding = mappings.get(key)
        bound = (isinstance(binding,dict) and binding.get("item")==ref
                 and binding.get("revision")==row["revision"])
        shared = legacy and action=="改动确认回「都按推荐」" and note.startswith("和上一行同一个 PR")
        choice = "做" if shared else recorded_action(action,bound)
        if key in mappings and (not bound or not choice or binding.get("reply")!=choice):
            notes.append(warning+"，迁移绑定缺项或与原决定不一致")
            row.update(link="绑定不符",reply="待核")
            prior = None
            continue
        row["link"] = "内容相符" if pins else "旧稿快照"
        when = date.fromisoformat(day)
        prior_day = latest.get(ref)
        if prior_day and when < prior_day:
            notes.append(warning + "，日期倒序")
            row.update(link="日期倒序",reply="待核")
            prior = None
            continue
        latest[ref] = when
        if shared:
            if not (bound and prior and prior["reply"]=="做" and row["reply"]=="做"
                    and prior is not row and binding.get("shared_with")==prior["item"]
                    and prior["pr"] and binding.get("pr")==prior["pr"]
                    and row["pr"] in (None,prior["pr"])):
                notes.append(warning)
                row.update(link="关联缺失", reply="待核")
                prior = None
                continue
            row["pr"] = prior["pr"]
        else:
            title = label.removeprefix(f"{match[1]} 周 {match[2]}").strip()
            short = re.sub(r"（暂定名 [^）]+）$", "", row["title"])
            approved_label = title in (row["title"],short) or bound
            if (not approved_label or not choice or (row["reply"] == "待核" and not (pins and "补核原件" in note))
                    or (not legacy and not re.search(r"出处：[^；\s]+", note))):
                notes.append(warning)
                row.update(link="回复待核", reply="待核")
                prior = None
                continue
            if prior_day == when and row["reply"] not in ("待核",choice):
                notes.append(warning+"，同日决定冲突")
                row.update(link="同日冲突",reply="待核")
                prior = None
                continue
            row["reply"] = choice
        for field, pattern in (("issue", r"my-skills#([1-9]\d*)"), ("pr", r"PR #([1-9]\d*)")):
            nums = {int(s) for s in re.findall(pattern, note)}
            if row[field]:
                nums.add(row[field])
            if len(nums)>1:
                notes.append(warning)
                row.update(link="关联多项", reply="待核", issue=None, pr=None)
                break
            if nums:
                row[field] = nums.pop()
        prior = row
    return rows, windows


def status(repo, snapshot, rows):
    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", "-C", str(repo), *args],
                                       encoding="utf-8", stderr=subprocess.PIPE, timeout=20).splitlines()
    main = "refs/heads/main"
    titles = git("log", "--format=%s", main)
    heads = git("for-each-ref", "--format=%(refname:short)", "refs/heads")
    meta = read(snapshot) if snapshot else {}
    need(isinstance(meta,dict), "状态快照应为对象")
    issues = {int(i["number"]): i["state"].lower() for i in meta.get("issues", [])}
    need(len(issues) == len(meta.get("issues", [])), "任务单状态重复")
    for row in rows.values():
        n, pr = row["issue"], row["pr"]
        match = re.compile(r"^(?:agent|claude|codex)/" + str(n) + r"(?:-|/|$)")
        refs = [b for b in heads if n and match.match(b)]
        ahead = {b: int(git("rev-list", "--count", main+"..refs/heads/"+b)[0]) for b in refs}
        opened = [p["number"] for p in meta.get("prs", []) if p["state"].lower() == "open"
                  and (pr == p["number"] or (n and match.match(p["headRefName"])))]
        if pr and any(re.search(r"[（(]#%s[）)]$" % pr, t) for t in titles):
            fact = "主干有对应合入记录"
        elif opened:
            fact = "快照有在审请求"
        elif issues.get(n) == "closed":
            fact = "任务单已关，交付另核"
        elif any(ahead.values()):
            fact = "分支有提交，交付待核"
        else:
            fact = "交付情况未知"
        row.update(fact=fact, ahead=ahead, open_pr=opened, issue_state=issues.get(n, "未知"))
    if not snapshot:
        return "未提供远端快照，以本机为限"
    source = meta.get("source")
    if not isinstance(source,str) or not source.strip() or not source.isprintable():
        return "所给状态快照缺少有效来源，仅作线索"
    return f"快照自述来源 {source.strip()}，仅作线索"


def ledger(args):
    notes, blockers = [], []
    rows, _ = history(args.base, args.baseline, notes, blockers)
    try:
        source = status(args.repo, args.snapshot, rows)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        source = "主干、分支或状态快照不可读，交付情况未知"
        notes.append(source)
        for row in rows.values():
            row.update(fact="交付情况未知", ahead={}, open_pr=[], issue_state="未知")
    todo = [k for k, r in rows.items() if r["reply"] in ("待核", "待答")]
    items = [{k:v for k,v in r.items() if k not in ("body","folder")} for r in rows.values()]
    items.sort(key=lambda r: r["item"] not in todo)
    verify = [r["item"] for r in items if r["reply"]=="做"
              and r["fact"] in ("分支有提交，交付待核","交付情况未知")]
    active = [r["item"] for r in items if r["reply"]=="做"
              and (r["fact"]!="主干有对应合入记录" or r["open_pr"])]
    return dict(source=source, first=todo, in_flight=active, pause_new=bool(todo or blockers or len(active)>=2),
                warnings=notes+blockers, unassigned=blockers, verify_delivery=verify,
                boundary="只报记录，未核本人授权、真实启用或净收益。快照缺项不代表没有。", items=items)


def check_old_context(tail, period, ids):
    # 旧依据只认确定的定位和少量无歧义备注。不靠穷举「上一期」等说法猜周次。
    error = "旧依据含其他周或不明确的定位，请去掉沿用并重新判断"
    def interval(m):
        need(period and m.group(1,2)==(period["start"],period["end_exclusive"]),error)
        need(not m[3] or m[3] in ids,error)
        return " "
    def day(m):
        need(period and period["start"]<=m[0]<period["end_exclusive"],error)
        date.fromisoformat(m[0])
        return " "
    text = re.sub(rf"(?<!\d)({DAY})_({DAY})(?:/sessions\.json:(H\d{{2,}}))?(?!\d)",interval,tail)
    text = re.sub(rf"(?<!\d){DAY}(?!\d)",day,text)
    text = re.sub(r"第\s*[1-9]\d*(?:\s*、\s*[1-9]\d*)*\s*行"," ",text)
    text = re.sub(r"(?:共|总计)?\s*(?:[1-9]\d*|[一二两三四五六七八九十百]+)\s*[次处条]"," ",text)
    # 逗号后的编号和工作说明只兼容展示，永远不扩充开头的编号列。
    text = re.sub(r"([,，])\s*H\d{2,}(?![a-zA-Z0-9])",r"\1",text)
    text = re.sub(r"(?:核对|查看|核实|查|检查|确认)\s*(?:的)?(?:公告|上线日|发布时间|结果|通知|记录)"," ",text)
    need(re.fullmatch(r"[\s，,。；;、()（）.]*",text),error)


def cited(body, *, legacy=False, period=None):
    lines = re.findall(r"^- \*\*依据\*\*：(.*)$", body, re.M)
    need(len(lines) == 1, "依据行须唯一")
    # 只有机器可解析的本周编号进入计数。旧观察项只认开头连续的编号列。
    labels = r"H\d{2,}(?:、H\d{2,})*"
    value = lines[0].strip()
    if legacy:
        prefix = re.match(rf"({labels})(?![0-9a-zA-Z])",value)
        need(prefix,"旧依据编号不明确")
        check_old_context(value[prefix.end():],period,prefix[1].split("、"))
        value = prefix[1]
    need(re.fullmatch(labels,value), "依据只列本周编号，用顿号隔开。说明写事实，跨周另写沿用")
    ids = value.split("、")
    need(len(ids)==len(set(ids)), "依据编号重复")
    return set(ids)


def location(file, line):
    # 始终保留规范路径。文件仍存在时再取设备与 inode，不读会话正文。
    path = Path(file).expanduser() if file.startswith("~/") else Path(file)
    actual = path.resolve()
    keys = {("path",str(actual),line)}
    try:
        info = actual.stat()
    except FileNotFoundError:
        return keys
    need(actual.is_file(), "会话定位不是文件")
    keys.add(("file",info.st_dev,info.st_ino,line))
    return keys


def task(data, key):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    rows = [s for s in data.get("sessions", []) if s.get("id") == key]
    need(len(rows) == 1, "找不到唯一会话 " + key)
    s = rows[0]
    sid, file, first = s.get("session_id"), s.get("file"), s.get("first")
    need(isinstance(sid, str) and re.fullmatch(r"\S+", sid), "会话身份缺失 " + key)
    need(isinstance(file, str) and file.strip() and file.isprintable() and Path(file).name not in ("", "..")
         and isinstance(first, dict) and type(first.get("line")) is int and first["line"] > 0
         and isinstance(first.get("text"), str) and first["text"].strip(), "会话缺少可回查的首问 " + key)

    w = data["window"]
    error = "会话时间或窗口不符 " + key
    if "start" in s or "end" in s:
        zone = ZoneInfo(w["timezone"])
        def stamp(name):
            raw = s.get(name)
            need(isinstance(raw, str), error)
            value = datetime.fromisoformat(raw.removesuffix("Z") + ("+00:00" if raw.endswith("Z") else ""))
            need(value.tzinfo is not None, error)
            return value.astimezone(zone)
        start, end = stamp("start"), stamp("end")
        need(start <= end, error)
        a, b = start.date(), end.date()
        for name, value, fmt in (("start_local",start,"%m-%d %H:%M"),
                                 ("end_local",end,"%H:%M" if a == b else "%m-%d %H:%M")):
            if name in s:
                need(s[name] in (value.strftime(fmt), value.date().isoformat()), error)
    else:
        # 旧清单只有本地日期时按其原有精度核对，不从目录补造记录日期。
        need(isinstance(s.get("start_local"), str) and isinstance(s.get("end_local", ""), str), error)
        a = date.fromisoformat(s["start_local"])
        b = date.fromisoformat(s.get("end_local", s["start_local"]))
    need(date.fromisoformat(w["start"]) <= a <= b < date.fromisoformat(w["end_exclusive"]), error)
    return sid, " ".join(first["text"].split()), bool(s.get("template") or s.get("same_first_as")), location(file,first["line"])


def review(draft, base, baseline=None, find_new=False, *, book=None, revise=None):
    blockers=[]
    rows, windows = history(base, baseline, blockers=blockers)
    need(draft.parent.parent.resolve() == base.resolve() and draft.name == "草案.md", "请在本期目录检查草案.md")
    start, end, data = window(draft.parent)
    need(windows.get(start, end) == end, "同起日窗口冲突")
    text = draft.read_text(encoding="utf-8").strip()
    entries = list(blocks(text))
    if text == "本周无新增":
        need(not revise, "零新增不带修订")
        return {}
    need(len(entries) == 1 and text.startswith("### ") and not re.search(r"^#", text.split("\n",1)[1], re.M),
         "本次最多一项，或只写本周无新增")
    need(not blockers, "旧决定有无法归属的异常行，先核原件")
    if find_new is not False and find_new is not None:
        need(isinstance(find_new,str) and re.fullmatch(r"[A-Za-z0-9_./-]{3,100}",find_new), "例外需给出本机答复定位")
    need(find_new or not any(r["reply"] in ("待答","待核") for r in rows.values()), "旧提案待答或待核")
    if book is not None:
        need(not book["unassigned"],"历史有缺口，不能新增")
        need(find_new or not book["pause_new"],"旧案暂停或在途满两项")
    need(not data["gaps"], "取数有缺口，只报已知事实")
    key, title, body, rev = entries[0]
    ref = start + "/" + key
    need(ref not in rows, "编号已用，勿重投")
    need(not any(a!=start and start<b and a<end for a,b in windows.items()),
         "本期与已交周重叠，不能通过移动日期重复新增")
    same = [row for item,row in rows.items() if item.startswith(start+"/")]
    if start in windows or revise:
        need(revise and same, "同周已交，只能零新增或明确修订")
        last = max(same,key=lambda r:int(r["item"].split("/")[1][1:]))
        need(revise == last["item"]+"@"+last["revision"] and last["reply"] in ("不做","观察")
             and title == last["title"] and key[0]==last["item"].split("/")[1][0]
             and int(key[1:]) > int(last["item"].split("/")[1][1:]) and body.strip()!=last["body"].strip(),
             "修订须指向同周上版观察或不做的原题、原指纹，递增编号且正文有变化")
    need(not re.search("样本改善|已经见效|已见效|净收益为正", text), "不可自报效果")
    fields = {}
    for line in body.splitlines():
        m = FIELDS.fullmatch(line)
        need(m and m[1] not in fields and m[2].strip() not in ("", "无", "待填"), "每个字段一行，不得重复或留空")
        fields[m[1]] = m[2]
    required = {"依据","损失","最小改法","不用技能","验证","推荐"}
    need(required <= fields.keys() <= required | {"沿用","事实"}, "字段不齐或未知")
    ids = cited(body)
    need(ids and ids == set(H.findall("\n".join([title]+[v for k,v in fields.items() if k!="沿用"]))), "依据须列本周所有会话")
    tasks = [task(data, h) for h in ids]
    if "沿用" in fields:
        m = re.fullmatch(f"({DAY}/N[1-9]\\d*)(?: #([1-9]\\d*))? (H\\d{{2,}})", fields["沿用"])
        need(key[0] == "N" and m and m[1] in rows, "跨周须指向旧候选")
        old = rows[m[1]]
        _, old_end, old_data = window(old["folder"])
        need(old["reply"] == "观察" and old["issue"] == (int(m[2]) if m[2] else None) and m[3] in cited(old["body"],legacy=True,period=old_data["window"])
             and old_end <= start, "旧案、单号、依据或时间不符")
        tasks.append(task(old_data, m[3]))
    seen = set()
    for task_row in tasks:
        need(seen.isdisjoint(task_row[3]), "同一文件同一行不能重复计证")
        seen.update(task_row[3])
    need(fields["推荐"] in ("做","观察","不做"), "推荐值错误")
    if key[0] == "N" and fields["推荐"] == "做":
        need(any(a[0]!=b[0] and a[1]!=b[1] for a in tasks for b in tasks
                 if a[1] and b[1] and not a[2] and not b[2]), "新建至少两件独立任务，不能只靠重复首问或模板")
    return {ref:rev}


def report(args, revisions, draft):
    folder = args.draft.parent
    _, _, data = window(folder)
    book = ledger(args)
    lines = ["# 本周技能回顾", "", "覆盖 %d 条会话记录。范围 %s。取数缺口 %s。"%(
        len(data["sessions"]), data.get("scope","未知"), "、".join(data["gaps"]) or "清单未报缺口"),
        "进度来源 " + book["source"], book["boundary"], "", "## 待回复与旧事", ""]
    if data.get("created_unknown"):
        lines.insert(4, "另有 %d 项未查到建档时间，不能推断当时可用。"%len(data["created_unknown"]))
    lines.extend("- 核对提示 " + note for note in book["warnings"])
    if len(book["in_flight"]) >= 2:
        lines.append("- 已批待核上线已满两项，在途 " + "、".join(book["in_flight"]))
    if book["verify_delivery"]:
        lines.append("- 先核交付（不代表已授权接手） " + "、".join(book["verify_delivery"]))
    for row in book["items"]:
        waiting = {"待答":"，可逐条回做、观察或不做", "待核":"，执行方先核对原件"}.get(row["reply"],"")
        ahead = "，领先主干 " + "/".join(map(str,row["ahead"].values())) if row["ahead"] else ""
        fact = row["fact"] + (" " + str(row["open_pr"]) if row["open_pr"] else "")
        refs = (" #%s"%row["issue"] if row["issue"] else "")+(" PR #%s"%row["pr"] if row["pr"] else "")
        lines.append("- %s %s%s · %s%s · %s%s"%(row["item"],row["title"],refs,row["reply"],waiting,fact,ahead))
    lines += ["", "## 本周有调用线索的技能", "", "仅本次扫描，调用后的纠正与技能是否有关需回看。没有记录不能推断未用。", ""]
    for entry in data["usage"]:
        lines.append("- %s 线索 %s，后续纠正线索 %d"%(entry["skill"],entry["calls"],len(entry["after_corrections"])))
    lines += ["", "## 本周建议", ""]
    if book["pause_new"]:
        lines.append("旧案待答、待核或在途已满。" + ("本次例外定位另列。" if args.find_new and revisions else "暂停新增。"))
    if revisions and args.revise:
        lines.append("同周修订自 " + args.revise + "，新稿须另行确认。")
    if revisions and args.find_new:
        lines.append("本机例外定位（仅供回查，不能证明授权） " + args.find_new)
    if revisions:
        lines += ["内容指纹 " + next(iter(revisions.values())), ""]
    lines.append(draft.strip())
    return "\n".join(lines) + "\n"


def save(folder, text):
    # 同目录独占发布，失败不覆盖任何历史稿。只用于隔离、私有且不在仓库内的周目录。
    folder = folder.absolute()
    need(folder == folder.resolve() and not any((p/".git").exists() for p in [folder,*folder.parents]),
         "输出不能经过链接或进入仓库")
    need(folder.stat().st_mode & 0o077 == 0, "周目录须为本人私有")
    with tempfile.NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8") as tmp:
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())
        os.link(tmp.name, folder/"提案.md")


def checked(args):
    return review(args.draft,args.base,args.baseline,args.find_new,book=ledger(args),revise=args.revise)


def run(args):
    if args.command == "ledger":
        result = ledger(args)
    elif not args.save:
        result = checked(args)
    else:
        # 全部重跑目录共用一个根目录锁，进程退出自动释放，不写历史根。
        fd = os.open(args.base, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            draft = args.draft.read_text(encoding="utf-8")
            result = checked(args)
            text = report(args, result, draft)
            need(draft == args.draft.read_text(encoding="utf-8") and
                 result == {args.draft.parent.name[:10]+"/"+k:r for k,_,_,r in blocks(text)}, "草案有变")
            need(checked(args) == result and report(args,result,draft)==text, "交稿前草案或原件有变")
            save(args.draft.parent, text)
        finally:
            os.close(fd)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def commands(sub):
    for name in ("ledger","check"):
        cmd = sub.add_parser(name, help="只读对账" if name == "ledger" else "检查本地草案，输出内容指纹")
        cmd.add_argument("--base", type=Path, default=Path.home()/"skill-evolution")
        cmd.add_argument("--baseline", type=Path)
        cmd.add_argument("--repo", type=Path, required=True)
        cmd.add_argument("--snapshot", type=Path)
        if name == "check":
            cmd.add_argument("--save", action="store_true", help="只在本期私有目录独占生成提案.md")
            cmd.add_argument("draft", type=Path)
            cmd.add_argument("--revise", metavar="周起日/编号@指纹", help="同周上次观察或不做的原题修订，定时任务禁用")
            cmd.add_argument("--find-new", metavar="本人答复定位", help="只用于本人明确要求这次照常找，定时任务禁用")
        cmd.set_defaults(func=run)
