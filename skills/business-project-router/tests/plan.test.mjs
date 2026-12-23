// 计划交付分支的排期与校验脚本测试。跑法（仓库根目录）：node --test skills/business-project-router/tests/plan.test.mjs
// 样本全是合成数据（tests/fixtures/），没有真实人名、项目或日期承诺。
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { check, schedule, applyPatch, diffPlans, toHandoff, renderCharter, renderRoadmap, renderDiff, renderTriage } from '../scripts/plan.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SCRIPT = path.join(HERE, '..', 'scripts', 'plan.mjs');
const fixture = (name) => JSON.parse(fs.readFileSync(path.join(HERE, 'fixtures', `${name}.json`), 'utf8'));
const item = (plan, id) => plan.items.find((i) => i.itemId === id);
const codes = (r) => r.errors.map((e) => e.code);
const warns = (r) => r.warnings.map((e) => e.code);
const T = (n) => `DEMO-NP1-T${String(n).padStart(2, '0')}`;
const run = (...args) => spawnSync(process.execPath, [SCRIPT, ...args], { encoding: 'utf8' });

test('新项目样本：按现有期限排不进，脚本给出每条任务的日期', () => {
  const r = check(fixture('np1.r1'));
  assert.deepEqual(r.errors, []);
  const c = r.computed;
  assert.equal(c.startOn, '2026-12-21');
  assert.equal(c.deadline, '2026-12-25');
  assert.equal(c.finish, '2027-01-04');
  assert.equal(c.meetsDeadline, false);
  assert.equal(c.lateDays, 5);
  const days = Object.fromEntries([1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => [n, c.dates.get(T(n)).start]));
  assert.deepEqual(days, { 1: '2026-12-21', 2: '2026-12-21', 3: '2026-12-22', 4: '2026-12-23', 5: '2026-12-23', 6: '2026-12-24', 7: '2026-12-30', 8: '2026-12-31', 9: '2027-01-04', 10: '2027-01-04' });
  assert.deepEqual(c.nextTasks, [T(1), T(2)]);
});

test('新项目样本：三类方案各自重排，砍数量救不回时间', () => {
  const c = check(fixture('np1.r1')).computed;
  const by = Object.fromEntries(c.options.map((o) => [o.id, o]));
  assert.deepEqual([by.O1.finish, by.O1.meetsDeadline], ['2026-12-25', true]);
  assert.deepEqual([by.O1b.finish, by.O1b.meetsDeadline], ['2027-01-04', false]);
  assert.deepEqual([by.O2.finish, by.O2.meetsDeadline], ['2026-12-25', true]);
  assert.deepEqual([by.O3.finish, by.O3.deadline, by.O3.meetsDeadline, by.O3.extendDays], ['2027-01-04', '2027-01-04', true, 5]);
  assert.deepEqual(new Set(c.options.map((o) => o.kind)), new Set(['cut-scope', 'add-resource', 'extend']));
});

test('错过一个档期最早影响哪里：周二的收尾晚一天，设计直接滑到下一个周三', () => {
  const c = check(fixture('np1.r1')).computed;
  const x = c.impact.get(T(3));
  assert.equal(x.firstAffected, T(4));
  assert.equal(x.firstAffectedShiftDays, 5);
  assert.equal(x.newFinish, '2027-01-08');
  assert.equal(x.finishShiftDays, 4); // 中间隔着元旦
  assert.equal(c.impact.get(T(7)).waitDays, 3); // 初审完要等到下周三才能返修
  assert.equal(c.impact.get(T(10)).firstAffected, null);
});

test('期限放宽后有余量，最晚决策日随之后移', () => {
  const plan = fixture('np1.r1');
  plan.charter.deadline = '2027-01-15';
  delete plan.options;
  const c = check(plan).computed;
  assert.equal(c.meetsDeadline, true);
  // 手算：T01 晚到 01-04 开始 → T03 01-05 → 设计 01-06 → 初审 01-07 → 返修 01-13 → 复审 01-14 → 验收 01-15，刚好；再晚一天设计滑到 01-13，验收 01-22
  assert.equal(c.impact.get(T(1)).slackDays, 9);
  assert.equal(c.impact.get(T(1)).critical, false);
  assert.equal(c.milestoneInfo.get('DEMO-NP1-M1').latestDecisionDate, '2026-12-31');
  assert.equal(c.impact.get(T(3)).breaksDeadline, false);
});

test('依赖成环', () => {
  const plan = fixture('np1.r1');
  item(plan, T(1)).dependsOnItems = [T(3)];
  const r = check(plan);
  assert.deepEqual(codes(r), ['DEP_CYCLE']);
  assert.match(r.errors[0].msg, /DEMO-NP1-T01/);
  assert.match(r.errors[0].msg, /DEMO-NP1-T03/);
});

test('依赖指向不存在的条目、依赖自己', () => {
  const plan = fixture('np1.r1');
  item(plan, T(1)).dependsOnItems = ['DEMO-NP1-T99', T(1)];
  assert.deepEqual(codes(check(plan)), ['DEP_UNKNOWN', 'DEP_SELF']);
});

test('手工定的日期前后倒置', () => {
  const plan = fixture('np1.r1');
  Object.assign(item(plan, T(3)), { pinned: true, planStart: '2026-12-21', planEnd: '2026-12-21' }); // 前置 T01、T02 当天才做完
  assert.ok(codes(check(plan)).includes('DATE_INVERSION'));
  const plan2 = fixture('np1.r1');
  Object.assign(item(plan2, T(1)), { pinned: true, planStart: '2026-12-22', planEnd: '2026-12-21' });
  assert.ok(codes(check(plan2)).includes('DATE_INVERSION'));
});

test('手工定的日期落在非工作日或对方没档期的日子', () => {
  const plan = fixture('np1.r1');
  Object.assign(item(plan, T(9)), { pinned: true, planStart: '2027-01-01', planEnd: '2027-01-01' }); // 元旦
  assert.ok(codes(check(plan)).includes('NON_WORKDAY'));
  const plan2 = fixture('np1.r1');
  Object.assign(item(plan2, T(7)), { pinned: true, planStart: '2026-12-28', planEnd: '2026-12-28' }); // 周一，设计只有周三
  const r = check(plan2);
  assert.ok(codes(r).includes('RESOURCE_UNAVAILABLE'));
  assert.match(r.errors.find((e) => e.code === 'RESOURCE_UNAVAILABLE').msg, /设计/);
});

test('同一责任人同一天超载：手工定日期时报错，脚本自己排时自动错开', () => {
  const plan = fixture('np1.r1');
  for (const n of [4, 5]) Object.assign(item(plan, T(n)), { pinned: true, planStart: '2026-12-23', planEnd: '2026-12-23', load: 1 });
  const r = check(plan);
  assert.ok(codes(r).includes('OWNER_OVERLAP'));
  assert.match(r.errors.find((e) => e.code === 'OWNER_OVERLAP').msg, /设计.*2026-12-23/);
  const plan2 = fixture('np1.r1');
  item(plan2, T(4)).load = 1; // 接单占满一天，初稿只能排到下一个周三
  const s = schedule(plan2);
  assert.equal(s.dates.get(T(5)).start, '2026-12-30');
});

test('里程碑必须有可检验标准、关键任务和返修余量；豁免要写理由', () => {
  const plan = fixture('np1.r1');
  plan.items = plan.items.filter((i) => i.itemId !== T(3));
  assert.ok(codes(check(plan)).includes('NO_REWORK_BUFFER'));
  item(plan, 'DEMO-NP1-M1').reworkWaiver = '当天可改';
  const r = check(plan);
  assert.ok(!codes(r).includes('NO_REWORK_BUFFER'));
  assert.ok(warns(r).includes('REWORK_WAIVED'));
  const plan2 = fixture('np1.r1');
  item(plan2, 'DEMO-NP1-M3').acceptanceCriteria = [];
  assert.ok(codes(check(plan2)).includes('FIELD_MISSING'));
  const plan3 = fixture('np1.r1');
  plan3.items = plan3.items.filter((i) => i.itemId !== T(4));
  assert.ok(codes(check(plan3)).includes('MILESTONE_EMPTY'));
});

test('功能型要把交付、上线、使用、业务验收分开；指标型要先有口径、样例、对账、差异解释', () => {
  const plan = fixture('np1.r1');
  delete item(plan, 'DEMO-NP1-M3').gate; // 没有「真实使用」
  const r = check(plan);
  assert.ok(r.errors.some((e) => e.code === 'TYPE_GATE_MISSING' && e.at === 'adoption'));
  plan.charter.gateWaivers = [{ gate: 'adoption', reason: '纯文档交付，没有使用环节' }];
  assert.ok(warns(check(plan)).includes('GATE_WAIVED'));
  const pm2 = fixture('pm2.replay');
  delete item(pm2, 'DEMO-PM2-T03').gate;
  assert.ok(check(pm2).errors.some((e) => e.code === 'TYPE_GATE_MISSING' && e.at === 'reconciliation'));
  assert.deepEqual(check(fixture('pm1.replay')).errors, []);
  assert.deepEqual(check(fixture('pm2.replay')).errors, []);
});

test('排不进期限却没给齐三类方案', () => {
  const plan = fixture('np1.r1');
  plan.options = plan.options.filter((o) => o.kind === 'extend');
  const r = check(plan);
  assert.equal(r.errors.filter((e) => e.code === 'OPTIONS_MISSING').length, 2);
  plan.options[0].patch.setDeadline = '2026-12-31'; // 延期也没延够
  assert.ok(codes(check(plan)).includes('OPTION_EXTEND_LATE'));
});

test('拿掉条目时后面的任务接到它原来的前置上；验收不能排在执行前面', () => {
  const c = check(fixture('pm1.replay')).computed;
  const o1 = c.options.find((o) => o.id === 'O1');
  assert.equal(o1.finish, '2026-12-24'); // 交付 21、上线 22、试用 23、验收 24
  const variant = applyPatch(fixture('pm1.replay'), { removeItems: ['DEMO-PM1-T04'] });
  assert.deepEqual(item(variant, 'DEMO-PM1-T05').dependsOnItems.map((d) => d.itemId ?? d), ['DEMO-PM1-T03']);
  const plan = fixture('pm1.replay');
  delete item(plan, 'DEMO-PM1-T05').dependsOnItems;
  const r = check(plan);
  assert.ok(r.errors.some((e) => e.code === 'DATE_INVERSION' && e.at === 'DEMO-PM1-T05'));
});

test('计划不能自己写成已确认、已验收', () => {
  const plan = fixture('np1.r1');
  plan.plan.baselineState = 'confirmed';
  assert.ok(codes(check(plan)).includes('STATE_FORGED'));
  const plan2 = fixture('np1.r1');
  plan2.plan.ownerDecision = 'adopted';
  assert.ok(codes(check(plan2)).includes('STATE_FORGED'));
  const plan3 = fixture('np1.r1');
  item(plan3, 'DEMO-NP1-M3').acceptance = '已验收';
  assert.ok(codes(check(plan3)).includes('STATE_FORGED'));
  assert.throws(() => toHandoff(fixture('np1.r1'), check(fixture('np1.r1')), { runId: 'x', baselineState: 'confirmed' }), /正式基线/);
});

test('没有期限不排期；一次最多问三个问题；假设不能指向不存在的条目', () => {
  const plan = fixture('np1.r1');
  delete plan.charter.deadline;
  const r = check(plan);
  assert.ok(r.errors.some((e) => e.at === 'charter.deadline'));
  assert.equal(r.computed, undefined);
  const plan2 = fixture('np1.r1');
  plan2.charter.questions.push({ ask: '第四问', default: '-', changes: '-' });
  assert.ok(codes(check(plan2)).includes('TOO_MANY_QUESTIONS'));
  const plan3 = fixture('np1.r1');
  plan3.charter.assumptions[2].affects = ['DEMO-NP1-T77'];
  assert.ok(codes(check(plan3)).includes('ASSUMPTION_REF'));
});

test('工作日历：去掉元旦这条假设，完成日提前一个工作日', () => {
  const plan = fixture('np1.r1');
  plan.calendar.holidays = [];
  assert.equal(check(plan).computed.finish, '2027-01-01');
});

test('负例：只是提醒明天找人对齐，判为临时待办，不产出项目计划', () => {
  const todo = fixture('todo');
  const r = check(todo);
  assert.equal(r.ok, true);
  assert.equal(r.triage, true);
  assert.equal(r.computed, undefined);
  assert.match(renderTriage(todo), /临时待办，不立项目/);
  const bad = fixture('todo');
  bad.items = [fixture('np1.r1').items[0]];
  assert.ok(codes(check(bad)).includes('TRIAGE_HAS_PLAN'));
  const sub = fixture('subtask');
  assert.equal(check(sub).ok, true);
  delete sub.triage.attachTo;
  assert.ok(check(sub).errors.some((e) => e.at === 'triage.attachTo'));
});

test('两个修订的对照：主动改的要有理由，连带改期单列', () => {
  const d = diffPlans(fixture('np1.r1'), fixture('np1.r2'));
  assert.deepEqual(d.errors, []);
  assert.deepEqual(d.finish, { before: '2027-01-04', after: '2027-01-08' });
  assert.deepEqual(d.itemsChanged, [{ itemId: T(2), field: 'durationDays', before: 1, after: 2 }]);
  assert.deepEqual(d.peopleChanges.map((x) => x.personId), ['design']);
  assert.equal(d.dateShifts.find((x) => x.itemId === T(4)).shiftDays, 5);
  assert.ok(d.optionChanges.some((x) => x.optionId === 'O1b' && x.change === '删除'));
  const md = renderDiff(fixture('np1.r1'), fixture('np1.r2'), d);
  assert.match(md, /修订 1 → 2/);
  assert.match(md, /新增：A9/);
});

test('对照拦住：没写理由的改动、跳号、编号挪作他用', () => {
  const r2 = fixture('np1.r2');
  r2.changeLog[0].changes = r2.changeLog[0].changes.filter((c) => c.itemId !== T(2));
  assert.ok(diffPlans(fixture('np1.r1'), r2).errors.some((e) => e.code === 'CHANGE_UNEXPLAINED' && e.msg.includes(T(2))));
  const r3 = fixture('np1.r2');
  r3.plan.revision = 3;
  r3.changeLog[0].revision = 3;
  assert.ok(diffPlans(fixture('np1.r1'), r3).errors.some((e) => e.code === 'REVISION_SKIP'));
  const r4 = fixture('np1.r2');
  delete r4.changeLog;
  assert.ok(codes(check(r4)).includes('CHANGE_REASON_MISSING'));
  const old = fixture('pm1.replay');
  const neu = fixture('pm1.replay');
  neu.plan.revision = 3;
  neu.changeLog.push({ revision: 3, reason: '测试', changes: [{ itemId: 'DEMO-PM1-T04', why: '测试' }] });
  // 把原来的返修任务 T04 改成一个合法的里程碑：两份都过 check，才轮得到「编号挪作他用」这条
  delete neu.options;
  neu.charter.deadline = '2027-03-31';
  item(neu, 'DEMO-PM1-M1').reworkWaiver = '测试';
  const t04 = item(neu, 'DEMO-PM1-T04');
  for (const k of Object.keys(t04)) if (!['itemId', 'dependsOnItems'].includes(k)) delete t04[k];
  Object.assign(t04, { type: 'milestone', name: '测试里程碑', owner: 'colleague-a', preconditions: '无', deliverable: '测试', acceptanceBy: 'biz-owner', acceptanceCriteria: ['测试'], reworkWaiver: '测试' });
  neu.items.push({ itemId: 'DEMO-PM1-T06', type: 'task', milestoneId: 'DEMO-PM1-T04', name: '测试任务', owner: 'colleague-a', durationDays: 1 });
  neu.changeLog[neu.changeLog.length - 1].changes.push({ itemId: 'DEMO-PM1-T06', why: '测试' }, { itemId: 'DEMO-PM1-M1', why: '测试' }, { itemId: 'charter', why: '测试' }, { itemId: 'options', why: '测试' });
  assert.deepEqual(check(neu).errors, []);
  assert.deepEqual(diffPlans(old, neu).errors.map((e) => e.code), ['ID_REUSED']);
});

test('导出的交接对象：本人决定为 none，下一步、日期、三方案都带上', () => {
  const plan = fixture('np1.r2');
  const o = toHandoff(plan, check(plan), { runId: 'S06-TEST-01', baselineState: 'test-baseline', previousPlan: fixture('np1.r1') });
  assert.equal(o.schemaVersion, 'nmh-handoff/1.0');
  assert.equal(o.kind, 'project_plan');
  assert.equal(o.producer, 'S06');
  assert.deepEqual([o.objectId, o.revision, o.projectId], ['DEMO-PLAN-NP1', 2, 'DEMO-LOCAL-NP1']);
  assert.equal(o.status.decision, 'none');
  assert.equal(o.status.maturity, 'draft');
  assert.equal(o.payload.baselineState, 'test-baseline');
  assert.equal(o.payload.ownerDecision, 'none');
  assert.equal(o.payload.projectIdState, 'local-temp');
  assert.equal(o.payload.finish, '2027-01-08');
  assert.equal(o.payload.items.length, plan.items.length);
  assert.equal(o.payload.items.find((i) => i.itemId === T(4)).start, '2026-12-30');
  assert.equal(o.payload.changeFromPrevious.previous.revision, 1);
  assert.match(o.nextAction, /本人/);
  assert.equal(o.dueAt, '2026-12-21T18:00:00+08:00');
  assert.deepEqual(new Set(o.payload.options.map((x) => x.kind)), new Set(['cut-scope', 'add-resource', 'extend']));
});

test('人读稿和机读对象出自同一份计算', () => {
  const plan = fixture('np1.r1');
  const r = check(plan);
  const roadmap = renderRoadmap(plan, r);
  const charter = renderCharter(plan, r);
  assert.match(roadmap, /按现在的期限排不进/);
  assert.match(roadmap, /01-04（周一）/);
  assert.match(roadmap, /下一步.*本人在 12-21（周一）前完成/);
  assert.match(roadmap, /等档期 3 个工作日/);
  assert.match(charter, /本人决定：无/);
  assert.match(charter, /不能。按现有假设最早 01-04（周一）做完，比期限晚 5 个工作日/);
  const o = toHandoff(plan, r, { runId: 'S06-TEST-02' });
  for (const i of o.payload.items.filter((x) => x.type === 'task')) assert.ok(roadmap.includes(`${i.start.slice(5)}（`), `${i.itemId} 的开始日应出现在路线图里`);
});

test('命令行：check、render、export、diff 的退出码', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bpr-plan-test-'));
  try {
    const f = (n) => path.join(HERE, 'fixtures', `${n}.json`);
    assert.equal(run('check', f('np1.r1')).status, 0);
    assert.equal(run('render', f('np1.r1'), '--out-dir', dir).status, 0);
    assert.ok(fs.existsSync(path.join(dir, '项目说明书.md')));
    assert.ok(fs.existsSync(path.join(dir, '路线图与任务清单.md')));
    const out = path.join(dir, 'plan.json');
    assert.equal(run('export', f('np1.r2'), '--out', out, '--run-id', 'S06-TEST-03', '--previous', f('np1.r1')).status, 0);
    assert.equal(JSON.parse(fs.readFileSync(out, 'utf8')).payload.baselineState, 'pending-calibration');
    const forged = run('export', f('np1.r1'), '--out', out, '--run-id', 'S06-TEST-04', '--baseline-state', 'confirmed');
    assert.equal(forged.status, 1);
    assert.match(forged.stdout, /STATE_FORGED/);
    const todo = run('export', f('todo'), '--out', path.join(dir, 'todo.json'), '--run-id', 'S06-TEST-05');
    assert.equal(todo.status, 2);
    assert.ok(!fs.existsSync(path.join(dir, 'todo.json')));
    assert.equal(run('render', f('todo'), '--out-dir', dir).status, 0);
    assert.ok(fs.existsSync(path.join(dir, '分流结论.md')));
    assert.equal(run('diff', f('np1.r1'), f('np1.r2')).status, 0);
    assert.equal(run('diff', f('np1.r2'), f('np1.r1')).status, 1);
    const bad = path.join(dir, 'bad.json');
    const plan = fixture('np1.r1');
    item(plan, T(1)).dependsOnItems = [T(3)];
    fs.writeFileSync(bad, JSON.stringify(plan));
    assert.equal(run('check', bad).status, 1);
    assert.equal(run('render', bad, '--out-dir', path.join(dir, 'bad')).status, 1);
    assert.ok(!fs.existsSync(path.join(dir, 'bad')));
    assert.equal(run('nope').status, 2);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

// ---------- 独立审查（2026-12-23）和盲测暴露的问题，各留一条回归 ----------
const roomy = () => { const p = fixture('np1.r1'); p.charter.deadline = '2027-01-15'; delete p.options; return p; };

test('手工定了日期的任务：上游晚一天会撞上它，余量是 0', () => {
  const p = roomy();
  Object.assign(item(p, T(3)), { pinned: true, planStart: '2026-12-22', planEnd: '2026-12-22' });
  const r = check(p);
  assert.deepEqual(r.errors, []);
  const x = r.computed.impact.get(T(1));
  assert.equal(x.slackDays, 0);
  assert.deepEqual(x.pinnedClash, [T(3)]);
  assert.match(renderRoadmap(p, r), /会撞上已经定死日期或排满的 DEMO-NP1-T03/);
});

test('手工定了日期的任务：自己晚一天是整段平移，不会缩成一天', () => {
  const p = roomy();
  const t2 = item(p, T(2));
  delete t2.durationDays;
  Object.assign(t2, { pinned: true, planStart: '2026-12-21', planEnd: '2026-12-25' });
  const r = check(p);
  assert.deepEqual(r.errors, []);
  assert.ok(warns(r).includes('PINNED_NO_DURATION'));
  assert.equal(r.computed.dates.get(T(2)).end, '2026-12-25');
  assert.equal(r.computed.impact.get(T(2)).selfNewEnd, '2026-12-28'); // 12-22 起 5 个工作日
});

test('不能把 5 天的活钉成 1 天', () => {
  const p = roomy();
  Object.assign(item(p, T(1)), { durationDays: 5, pinned: true, planStart: '2026-12-21', planEnd: '2026-12-21' });
  assert.ok(codes(check(p)).includes('PINNED_TOO_SHORT'));
});

test('日历和日期写坏：报错，不死循环、不崩、不悄悄算出假日期', () => {
  const bad = (mutate) => { const p = fixture('np1.r1'); mutate(p); return codes(check(p)); };
  assert.ok(bad((p) => { p.calendar.workdays = []; delete p.plan.startOn; }).includes('CALENDAR_INVALID'));
  assert.ok(bad((p) => { p.calendar.workdays = ['1', '2']; }).includes('CALENDAR_INVALID'));
  assert.ok(bad((p) => { p.calendar.holidays = '2027-01-01'; }).includes('CALENDAR_INVALID'));
  assert.ok(bad((p) => { p.plan.startOn = 'soon'; }).includes('DATE_FORMAT'));
  assert.ok(bad((p) => { p.plan.startOn = 123; }).includes('DATE_FORMAT'));
  assert.ok(bad((p) => { item(p, T(1)).notBefore = 'abc'; }).includes('DATE_FORMAT'));
  assert.ok(bad((p) => { item(p, T(1)).notBefore = 20270101; }).includes('DATE_FORMAT'));
  assert.ok(bad((p) => { delete p.plan.startOn; p.plan.asOf = '2026-02-31T10:00:00+08:00'; }).includes('ASOF_FORMAT'));
  assert.ok(bad((p) => { delete p.plan.startOn; p.plan.asOf = '2026-13-45T10:00:00+08:00'; }).includes('ASOF_FORMAT'));
  assert.ok(bad((p) => { p.plan.startOn = '2020-01-06'; }).includes('START_BEFORE_ASOF'));
  assert.ok(bad((p) => { p.people[2].onlyDates = ['2026-12-32']; }).includes('DATE_FORMAT'));
});

test('字段类型写错：一律 TYPE_INVALID，不抛异常', () => {
  const bad = (mutate) => { const p = fixture('np1.r1'); mutate(p); return codes(check(p)); };
  for (const mutate of [
    (p) => { p.items = {}; }, (p) => { p.items = [null]; }, (p) => { p.people = {}; }, (p) => { item(p, T(3)).dependsOnItems = T(1); },
    (p) => { item(p, T(3)).dependsOnItems = [null]; }, (p) => { item(p, T(6)).needs = 'design'; }, (p) => { p.options = {}; }, (p) => { p.options = [null]; },
    (p) => { p.options[0].patch.addItems = {}; }, (p) => { p.charter.assumptions = [null]; }, (p) => { p.charter = null; },
  ]) assert.deepEqual([...new Set(bad(mutate))], ['TYPE_INVALID']);
  assert.deepEqual(codes(check(null)), ['TYPE_INVALID']);
  assert.deepEqual(codes(check([])), ['TYPE_INVALID']);
});

test('越权状态换个写法也拦：同义词、带空格、嵌套、布尔值、说明书和计划头', () => {
  const forgedAt = (mutate) => { const p = fixture('np1.r1'); mutate(p); return codes(check(p)).includes('STATE_FORGED'); };
  const m3 = (p) => item(p, 'DEMO-NP1-M3');
  for (const v of ['已确认', '已验收 ', '已验收通过', '已采纳', 'confirmed', 'Accepted']) assert.ok(forgedAt((p) => { m3(p).status = v; }), v);
  assert.ok(forgedAt((p) => { m3(p).acceptance = { state: '已验收' }; }));
  assert.ok(forgedAt((p) => { m3(p).confirmed = true; }));
  assert.ok(forgedAt((p) => { p.charter.status = '已验收'; }));
  assert.ok(forgedAt((p) => { p.plan.status = '已确认'; }));
  assert.ok(forgedAt((p) => { m3(p).note = '已定稿'; })); // 整值相等：任何字段都拦
  // 不该误伤：未开始、未确认，以及验收标准里的描述性文字
  assert.ok(!forgedAt((p) => { m3(p).status = 'not-started'; }));
  assert.ok(!forgedAt((p) => { m3(p).status = '未确认'; }));
  assert.ok(!forgedAt((p) => { m3(p).acceptanceCriteria.push('业务负责人已确认两张验收单'); }));
});

test('假设不能自己写成已确认：要带来源', () => {
  const p = fixture('np1.r1');
  p.charter.assumptions[0].status = 'confirmed';
  assert.ok(codes(check(p)).includes('ASSUMPTION_STATUS'));
  p.charter.assumptions[0].source = '本人在对话里回复（合成样本）';
  const r = check(p);
  assert.deepEqual(r.errors, []);
  assert.equal(r.computed.unconfirmedAssumptions, p.charter.assumptions.length - 1);
});

test('参与人编号写错不能悄悄忽略档期', () => {
  const p = fixture('np1.r1');
  item(p, T(4)).owner = 'desgin';
  assert.ok(codes(check(p)).includes('PERSON_UNKNOWN'));
});

test('返修余量要真能用：排在被返修的活之后，审核后的返修要有原来做的人', () => {
  const p1 = fixture('np1.r1');
  delete item(p1, T(3)).dependsOnItems;
  assert.ok(codes(check(p1)).includes('BUFFER_NOT_AFTER_WORK'));
  // 审核审的是设计出的稿，返修却只排了「本人」：谁来改？
  const p2 = fixture('np1.r1');
  item(p2, T(7)).owner = 'me';
  assert.ok(codes(check(p2)).includes('REWORK_WITHOUT_MAKER'));
  item(p2, T(6)).reworkWaiver = '返修只改验收单措辞，不动物料（测试）';
  const r2 = check(p2);
  assert.ok(!codes(r2).includes('REWORK_WITHOUT_MAKER'));
  assert.ok(warns(r2).includes('REVIEW_REWORK_WAIVED'));
  // 审核后完全不排返修，也没写理由
  const p3 = fixture('np1.r1');
  p3.items = p3.items.filter((i) => ![T(7), T(8)].includes(i.itemId));
  delete p3.options;
  const c3 = codes(check(p3));
  assert.ok(c3.includes('REVIEW_NO_REWORK'));
  assert.ok(c3.includes('NO_REWORK_BUFFER'));
});

test('半天的返修余量按半天算', () => {
  const p = roomy();
  item(p, T(3)).load = 0.5;
  assert.equal(check(p).computed.milestoneInfo.get('DEMO-NP1-M1').reworkBufferDays, 0.5);
});

test('方案和情景的补丁不能指向不存在的条目；方案编号不能重复', () => {
  const p1 = fixture('np1.r1');
  p1.options[0].patch = { removeItems: ['DEMO-NP1-T99'] };
  assert.ok(check(p1).errors.some((e) => e.code === 'OPTION_INVALID' && e.msg.includes('T99')));
  const p2 = fixture('np1.r1');
  p2.options.push({ ...p2.options[0] });
  assert.ok(codes(check(p2)).includes('ID_DUPLICATE'));
  const p3 = roomy();
  p3.scenarios = [{ id: 'S1', label: '测试', patch: { items: { 'DEMO-NP1-T98': { durationDays: 2 } } } }];
  assert.ok(codes(check(p3)).includes('SCENARIO_INVALID'));
});

test('情景：某条假设不成立时，脚本重排给出完成日', () => {
  const p = roomy();
  p.scenarios = [{ id: 'S1', label: '设计 12-23 来不了', assumptionId: p.charter.assumptions[0].id, patch: { people: { design: { unavailableDates: ['2026-12-23'] } } } }];
  const r = check(p);
  assert.deepEqual(r.errors, []);
  assert.deepEqual(r.computed.scenarios.map((x) => [x.finish, x.finishShiftDays, x.meetsDeadline]), [['2027-01-08', 4, true]]);
  // 样本自带的两个情景：丢一个周三晚 4 个工作日；设计能提前返修也没用，复审还得等周四
  assert.deepEqual(check(fixture('np1.r1')).computed.scenarios.map((x) => [x.id, x.finish, x.finishShiftDays]), [['S1', '2027-01-08', 4], ['S2', '2027-01-04', 0]]);
  assert.match(renderRoadmap(p, r), /假设不成立会怎样/);
});

test('刚好排进、全部零余量、又没有任何备选：要提醒', () => {
  const src = fixture('np1.r1');
  const p = applyPatch(src, src.options.find((o) => o.id === 'O1').patch); // 不留返修闭环，12-25 刚好排进
  const r = check(p);
  assert.deepEqual(r.errors, []);
  assert.equal(r.computed.meetsDeadline, true);
  assert.equal(r.computed.criticalItems.length, p.items.filter((i) => i.type === 'task').length);
  assert.ok(warns(r).includes('ZERO_SLACK_NO_FALLBACK'));
});

test('错过最后一个档期：说「再也排不上」，不显示假日期', () => {
  const p = roomy();
  p.people.find((q) => q.id === 'review').onlyDates = ['2026-12-24', '2026-12-31'];
  delete p.people.find((q) => q.id === 'review').availableWeekdays;
  const r = check(p);
  assert.deepEqual(r.errors, []);
  const x = r.computed.impact.get(T(8));
  assert.equal(x.unschedulable, true);
  assert.equal(x.selfNewEnd, null);
  assert.match(renderRoadmap(p, r), /再也排不上/);
  assert.equal(toHandoff(p, r, { runId: 'S06-TEST-06' }).payload.items.find((i) => i.itemId === T(8)).ifSlipsOneSlot.unschedulable, true);
  // 样本自带的情景 S1（设计 12-23 来不了）在这里会让复审排不上：这是情景的结果，不是报错
  const s1 = r.computed.scenarios.find((x) => x.id === 'S1');
  assert.deepEqual([s1.finish, s1.blockedItems], [null, [T(8)]]);
});

test('余量封顶时，最晚决策日标成「不早于」', () => {
  const p = roomy();
  p.charter.deadline = '2027-06-30';
  const r = check(p);
  assert.equal(r.computed.milestoneInfo.get('DEMO-NP1-M1').latestDecisionCapped, true);
  assert.match(renderRoadmap(p, r), /不早于 /);
});

test('对照：改日历、改开工日也要理由；只写编号不写理由不算', () => {
  const base = () => { const p = fixture('np1.r1'); p.plan.revision = 2; p.changeLog = [{ revision: 2, reason: '测试', changes: [] }]; return p; };
  const p1 = base();
  p1.calendar.holidays = [];
  assert.ok(diffPlans(fixture('np1.r1'), p1).errors.some((e) => e.code === 'CHANGE_UNEXPLAINED' && e.msg.startsWith('calendar')));
  const p2 = base();
  p2.plan.startOn = '2026-12-22';
  assert.ok(diffPlans(fixture('np1.r1'), p2).errors.some((e) => e.code === 'CHANGE_UNEXPLAINED' && e.msg.startsWith('startOn')));
  p2.changeLog[0].changes = [{ itemId: 'startOn' }];
  assert.ok(diffPlans(fixture('np1.r1'), p2).errors.some((e) => e.code === 'CHANGE_UNEXPLAINED'));
  p2.changeLog[0].changes = [{ itemId: 'startOn', why: '测试：周一请假' }];
  assert.deepEqual(diffPlans(fixture('np1.r1'), p2).errors, []);
  assert.match(diffPlans(fixture('todo'), fixture('todo')).errors[0].msg, /分流结论/);
});

test('命令行：文件读不了、JSON 写坏，给一行错误，不甩堆栈', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bpr-plan-test-'));
  try {
    const missing = run('check', path.join(dir, 'none.json'));
    assert.equal(missing.status, 2);
    assert.match(missing.stdout, /INPUT_UNREADABLE/);
    assert.equal(missing.stderr, '');
    fs.writeFileSync(path.join(dir, 'broken.json'), '{ "plan": ');
    const broken = run('check', path.join(dir, 'broken.json'));
    assert.equal(broken.status, 2);
    assert.equal(broken.stderr, '');
    fs.writeFileSync(path.join(dir, 'null.json'), 'null');
    assert.equal(run('render', path.join(dir, 'null.json'), '--out-dir', dir, '--baseline-state', 'test-baseline').status, 1);
    const noDir = run('export', path.join(HERE, 'fixtures', 'np1.r1.json'), '--out', path.join(dir, 'no', 'such', 'x.json'), '--run-id', 'S06-TEST-07');
    assert.equal(noDir.status, 2);
    assert.match(noDir.stdout, /OUTPUT_UNWRITABLE/);
    assert.equal(noDir.stderr, '');
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

// ---------- 复审（2026-12-23）发现的问题 ----------
test('审核要说清审的是哪条：绕开依赖就查不到原来做的人', () => {
  const p1 = fixture('np1.r1'); // 审核不依赖任何任务，返修排给审核人自己
  Object.assign(item(p1, T(6)), { dependsOnItems: [], notBefore: '2026-12-24' });
  item(p1, T(7)).owner = 'review';
  assert.ok(codes(check(p1)).includes('REVIEW_SUBJECT'));
  const p2 = fixture('np1.r1'); // 只依赖里程碑
  item(p2, T(6)).dependsOnItems = ['DEMO-NP1-M2'];
  assert.ok(codes(check(p2)).includes('REVIEW_SUBJECT'));
  const p3 = fixture('np1.r1'); // 依赖里混着输入材料：用 reviews 说清
  item(p3, T(6)).dependsOnItems = [T(5), T(2)];
  assert.ok(codes(check(p3)).includes('REWORK_WITHOUT_MAKER'));
  item(p3, T(6)).reviews = [T(5)];
  assert.deepEqual(check(p3).errors, []);
  item(p3, T(6)).reviews = [T(9)]; // 排在审核后面的任务不能算被审对象
  assert.ok(codes(check(p3)).includes('REVIEW_SUBJECT'));
});

test('复审写成 review 也行：只接在返修后面的审核不再要求返修', () => {
  const p = fixture('np1.r1');
  item(p, T(8)).kind = 'review';
  const r = check(p);
  assert.deepEqual(r.errors, []);
  assert.equal(r.computed.finish, '2027-01-04');
});

test('返修余量可以接在本里程碑的交付上（on: deliver）', () => {
  const p = fixture('np1.r1');
  item(p, T(3)).dependsOnItems = [{ itemId: 'DEMO-NP1-M1', on: 'deliver' }];
  assert.deepEqual(check(p).errors, []);
});

test('手工定日期的任务先占位：结果不随条目书写顺序变', () => {
  const build = (first) => {
    const p = roomy();
    Object.assign(item(p, T(2)), { pinned: true, planStart: '2026-12-21', planEnd: '2026-12-21' });
    const x = { itemId: 'DEMO-NP1-X1', type: 'task', milestoneId: 'DEMO-NP1-M1', name: '测试', owner: 'requester', durationDays: 1 };
    if (first) p.items.unshift(x); else p.items.push(x);
    return check(p);
  };
  const [a, b] = [build(true), build(false)];
  assert.deepEqual([a.errors, b.errors], [[], []]);
  assert.equal(a.computed.dates.get('DEMO-NP1-X1').start, b.computed.dates.get('DEMO-NP1-X1').start);
  assert.notEqual(a.computed.dates.get('DEMO-NP1-X1').start, '2026-12-21');
  assert.equal(a.computed.impact.get('DEMO-NP1-X1').slackDays, b.computed.impact.get('DEMO-NP1-X1').slackDays);
});

test('情景撞上手工定死的日期：当作结果写出来，不让整份计划过不了', () => {
  const p = fixture('np1.r1');
  Object.assign(item(p, T(9)), { pinned: true, planStart: '2027-01-04', planEnd: '2027-01-04' });
  const r = check(p);
  assert.deepEqual(r.errors, []);
  const s1 = r.computed.scenarios.find((x) => x.id === 'S1');
  assert.equal(s1.finish, null);
  assert.ok(s1.clashesWith.includes(T(9)));
  assert.match(renderRoadmap(p, r), /会撞上已经定死日期的 DEMO-NP1-T09/);
});

test('越权状态：不误伤「需要决定」「待确认」，不漏掉换说法的已确认', () => {
  const forgedAt = (k, v) => { const p = fixture('np1.r1'); item(p, 'DEMO-NP1-M3')[k] = v; return codes(check(p)).includes('STATE_FORGED'); };
  for (const [k, v] of [['needsDecision', true], ['requiresAcceptance', true], ['isDecision', true], ['acceptance', '两张验收单验收通过后算完成'], ['status', 'draft; to be confirmed'], ['status', '待验收'], ['state', 'given, not accepted yet']]) assert.ok(!forgedAt(k, v), `${k}=${v}`);
  for (const [k, v] of [['status', '未确认，但本人口头已确认'], ['status', '待定（实际已确认）'], ['status', '通过验收'], ['status', 'confirmedByOwner'], ['confirmed', 'yes'], ['confirmed', 1]]) assert.ok(forgedAt(k, v), `${k}=${v}`);
  const p = fixture('np1.r1');
  p.options[0].confirmed = true;
  assert.ok(codes(check(p)).includes('STATE_FORGED'));
});

test('null 等同没写；人员和补丁写错不悄悄放过', () => {
  const p1 = fixture('np1.r1');
  Object.assign(item(p1, T(1)), { notBefore: null, needs: null, load: null });
  p1.options[0].patch.people = { design: { availableWeekdays: null } };
  assert.deepEqual(check(p1).errors, []);
  const bad = (mutate) => { const p = fixture('np1.r1'); mutate(p); return codes(check(p)); };
  assert.ok(bad((p) => { item(p, 'DEMO-NP1-M3').acceptanceBy = 'reveiw'; }).includes('PERSON_UNKNOWN'));
  assert.ok(bad((p) => { delete p.people; }).includes('PERSON_UNKNOWN'));
  assert.ok(bad((p) => { p.options[0].patch.people = { desgin: { extraDates: [] } }; }).includes('OPTION_INVALID'));
  assert.ok(bad((p) => { p.options[0].patch.removeItem = []; }).includes('TYPE_INVALID'));
  assert.ok(bad((p) => { item(p, T(4)).dependsOnItems = [{ itemId: 'DEMO-NP1-M1', on: 'delivery' }]; }).includes('TYPE_INVALID'));
  assert.ok(bad((p) => { p.plan.asOf = '2026-12-18T25:99:00+08:00'; }).includes('ASOF_FORMAT'));
});

test('只写了好消息的情景，消不掉「没有备选」的提醒；方案自带的提醒进人读稿', () => {
  const src = fixture('np1.r1');
  const p = applyPatch(src, src.options.find((o) => o.id === 'O1').patch);
  p.scenarios = [{ id: 'S9', label: '设计周四也能来', patch: { people: { design: { extraDates: ['2026-12-24'] } } } }];
  assert.ok(warns(check(p)).includes('ZERO_SLACK_NO_FALLBACK'));
  assert.match(renderRoadmap(src, check(src)), /O1：.*返修项只登记责任人和计划日/);
});

test('方案表写明最晚哪天要选、多紧', () => {
  const by = Object.fromEntries(check(fixture('np1.r1')).computed.options.map((o) => [o.id, o]));
  assert.equal(by.O1.decideBy, '2026-12-24'); // 12-25 起安排才不同：不返修，直接写结论
  assert.equal(by.O2.decideBy, '2026-12-23'); // 返修提前到 12-24，得在前一天定
  assert.equal(by.O3.decideBy, '2026-12-25'); // 安排不变，只改期限：原期限前定
  assert.equal(by.O1b.decideBy, '2026-12-18'); // 一开工就只选一件
  assert.deepEqual([by.O3.criticalCount, by.O3.taskCount, by.O3.worstOneSlipFinish], [10, 10, '2027-01-08']); // 延期方案同样一天余量都没有
});
