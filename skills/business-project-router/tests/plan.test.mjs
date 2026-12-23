// 计划交付分支的排期与校验脚本测试。跑法：node --test skills/business-project-router/tests/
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
  Object.assign(item(neu, 'DEMO-PM1-T04'), { type: 'milestone' });
  assert.ok(diffPlans(old, neu).errors.length > 0);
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
