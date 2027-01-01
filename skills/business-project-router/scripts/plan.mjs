#!/usr/bin/env node
// business-project-router · 计划交付分支：排期、校验、渲染、导出、对照。
// 用法见 references/plan-delivery.md。只读写命令行给出的本地文件，不联网，不依赖第三方包（Node 18+）。
//   node plan.mjs check  <plan.json> [--json]
//   node plan.mjs render <plan.json> --out-dir <目录> [--baseline-state pending-calibration|test-baseline]
//   node plan.mjs export <plan.json> --out <文件> --run-id <编号> [--baseline-state pending-calibration|test-baseline] [--previous <上一修订 plan.json>]
//   node plan.mjs diff   <旧 plan.json> <新 plan.json> [--out <md 文件>] [--json] [--baseline-state pending-calibration|test-baseline]
// 退出码：0 通过；1 有错误；2 用法不对、文件读不了，或这份输入不该产出项目计划（临时待办、现有项目子任务）。
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

export const PLAN_FORMAT = 'bpr-plan/1';
export const CLASSIFICATIONS = ['new-project', 'subtask', 'todo'];
export const PROJECT_TYPES = ['功能型', '指标型', '混合'];
export const BASELINE_STATES = ['pending-calibration', 'test-baseline']; // confirmed 只能由本人在牛马之家确认，脚本不接受
export const TASK_KINDS = ['work', 'decision', 'review', 'buffer', 'acceptance'];
export const OPTION_KINDS = ['cut-scope', 'add-resource', 'extend'];
const KIND_LABEL = { work: '执行', decision: '决定', review: '审核', buffer: '返修余量', acceptance: '验收' };
const OPTION_LABEL = { 'cut-scope': '缩范围', 'add-resource': '调资源', extend: '延期' };
const GATES = {
  功能型: ['delivery', 'launch', 'adoption', 'business-acceptance'],
  指标型: ['metric-definition', 'sample', 'reconciliation', 'variance-explanation', 'business-acceptance'],
};
GATES.混合 = [...new Set([...GATES.功能型, ...GATES.指标型])];
const GATE_LABEL = {
  delivery: '交付确认', launch: '上线', adoption: '真实使用', 'business-acceptance': '业务验收',
  'metric-definition': '口径定稿', sample: '样例', reconciliation: '对账', 'variance-explanation': '差异解释',
};
// 只能由本人给出的状态，计划里出现就是伪造。整值相等的任何字段都拦；状态类字段再按包含关系拦。
const OWNER_ONLY_VALUES = new Set(['已验收', '已验收通过', '已确认', '已确认交付', '已决定', '已定稿', '已采纳', '已批准', '已签认']);
const STATE_KEY_RE = /(status|state|decision|decided|confirmed|accepted|approved|adopted|sign(ed)?off|acceptance|verdict|验收|确认|决定|状态)$/i;
const NEED_KEY_RE = /^(needs?|requires?|must|should|isDecision$)/i; // 「需要决定」不是「已经决定」
const DONE_KEY_RE = /(confirmed|accepted|approved|adopted|decided|sign(ed)?off|已验收|已确认|已决定)$|^(decision|acceptance|确认|验收|决定)$/i;
const FORGED_RE = /已验收|已确认|已决定|已定稿|已采纳|已批准|已签认|通过验收|验收通过(?!后)|(^|[^a-z])(confirmed|accepted|approved|adopted|signed[- ]?off)/i;
// 先去掉「未确认」「待验收」「to be confirmed」这类还没发生的说法，再看剩下的有没有自称已确认
const NOT_YET_RE = /(not(\s+yet)?|yet to be|to be|pending|awaiting|un|尚未|未|待|没有?|等)[\s-]*(已)?(confirmed|accepted|approved|adopted|signed[- ]?off|通过验收|验收通过|确认|验收|决定|定稿|采纳|批准|签认)/gi;
// 这些字段是描述或另有专门检查，不按状态字段扫
const DESCRIPTIVE_KEYS = new Set(['acceptanceCriteria', 'acceptanceBy', 'acceptanceEvidence', 'classification', 'classificationReason', 'baselineState', 'ownerDecision', 'projectIdState']);
const ID_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{1,79}$/;
const ISO_TZ_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/;
const SLACK_CAP = 20;
const PINNED_CONSEQUENCE = new Set(['DATE_INVERSION', 'OWNER_OVERLAP', 'RESOURCE_UNAVAILABLE', 'NON_WORKDAY', 'PINNED_TOO_SHORT']);
const HORIZON_DAYS = 730;

// ---------- 日期 ----------
const DAY = 86400000;
const toMs = (d) => Date.parse(`${d}T00:00:00Z`);
const fromMs = (ms) => new Date(ms).toISOString().slice(0, 10);
export const isDate = (v) => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v) && !Number.isNaN(toMs(v)) && fromMs(toMs(v)) === v;
export const addDays = (d, n) => fromMs(toMs(d) + n * DAY);
export const isoWeekday = (d) => ((new Date(toMs(d)).getUTCDay() + 6) % 7) + 1; // 周一 = 1 … 周日 = 7
const WEEKDAY_CN = ['', '周一', '周二', '周三', '周四', '周五', '周六', '周日'];
export const showDate = (d) => (d ? `${d.slice(5)}（${WEEKDAY_CN[isoWeekday(d)]}）` : '—');

export function makeCalendar(plan) {
  const cal = plan.calendar || {};
  const arr = (v, fallback = []) => (Array.isArray(v) ? v : fallback);
  const workdays = new Set(arr(cal.workdays, [1, 2, 3, 4, 5]));
  const holidays = new Set(arr(cal.holidays));
  const extra = new Set(arr(cal.extraWorkdays));
  const people = new Map(arr(plan.people).filter((p) => p && typeof p === 'object').map((p) => [p.id, p]));
  const isWorkday = (d) => extra.has(d) || (workdays.has(isoWeekday(d)) && !holidays.has(d));
  const personFree = (id, d) => {
    const p = people.get(id);
    if (!p) return true;
    if ((p.unavailableDates || []).includes(d)) return false;
    if ((p.extraDates || []).includes(d)) return true;
    if (p.onlyDates) return p.onlyDates.includes(d);
    if (p.availableWeekdays) return p.availableWeekdays.includes(isoWeekday(d));
    return true;
  };
  const capacity = (id) => people.get(id)?.dailyCapacity ?? 1;
  // 步数封顶：日历写坏（没有任何工作日）时不死循环，check 会先报 CALENDAR_INVALID
  const step = (d, dir) => { let x = addDays(d, dir); for (let i = 0; i < HORIZON_DAYS && !isWorkday(x); i += 1) x = addDays(x, dir); return x; };
  const nextWorkday = (d) => step(d, 1);
  const prevWorkday = (d) => step(d, -1);
  const addWorkdays = (d, n) => { let x = d; for (let i = 0; i < n; i += 1) x = nextWorkday(x); return x; };
  // (a, b] 之间的工作日数；b 不晚于 a 时为 0
  const workdaysBetween = (a, b) => { let n = 0; for (let x = addDays(a, 1); x <= b; x = addDays(x, 1)) if (isWorkday(x)) n += 1; return n; };
  return { isWorkday, personFree, capacity, nextWorkday, prevWorkday, addWorkdays, workdaysBetween, people };
}

const label = (plan, id) => (plan.people || []).find((p) => p.id === id)?.label || id;
const participants = (t) => [...new Set([t.owner, ...(t.needs || [])].filter(Boolean))];
const depsOf = (item) => (item.dependsOnItems || []).map((d) => (typeof d === 'string' ? { itemId: d } : d));
const clone = (v) => JSON.parse(JSON.stringify(v));

// ---------- 排期 ----------
// 节点：每个任务一个；每个里程碑两个虚节点 `<id>#deliver`（执行、决定、审核做完）和 `<id>#accept`（返修余量和验收也做完）。
function buildGraph(plan) {
  const items = plan.items || [];
  const byId = new Map(items.map((i) => [i.itemId, i]));
  const tasks = items.filter((i) => i.type === 'task');
  const milestones = items.filter((i) => i.type === 'milestone');
  const preds = new Map();
  const edge = (from, to, sameDay = false) => { if (!preds.has(to)) preds.set(to, []); preds.get(to).push({ from, sameDay }); };
  const nodes = [];
  const depNode = (d) => {
    const target = byId.get(d.itemId);
    if (!target) return null;
    return target.type === 'milestone' ? `${d.itemId}#${d.on === 'deliver' ? 'deliver' : 'accept'}` : d.itemId;
  };
  for (const t of tasks) {
    nodes.push(t.itemId);
    const ms = byId.get(t.milestoneId);
    const own = depsOf(t);
    // 里程碑的前置条件由它下面每个任务继承（指向本里程碑内任务的除外）
    const inherited = ms ? depsOf(ms).filter((d) => byId.get(d.itemId)?.milestoneId !== ms.itemId) : [];
    for (const d of [...own, ...inherited]) { const n = depNode(d); if (n && n !== t.itemId) edge(n, t.itemId, d.sameDay === true); }
    if (ms) {
      if (!['buffer', 'acceptance'].includes(t.kind || 'work')) edge(t.itemId, `${ms.itemId}#deliver`, true);
      edge(t.itemId, `${ms.itemId}#accept`, true);
    }
  }
  for (const m of milestones) { nodes.push(`${m.itemId}#deliver`, `${m.itemId}#accept`); edge(`${m.itemId}#deliver`, `${m.itemId}#accept`, true); }
  return { byId, tasks, milestones, nodes, preds };
}

function findCycle(nodes, preds) {
  const state = new Map();
  const stack = [];
  const visit = (n) => {
    state.set(n, 1); stack.push(n);
    for (const { from } of preds.get(n) || []) {
      if (state.get(from) === 1) return [...stack.slice(stack.indexOf(from)), from];
      if (!state.get(from)) { const c = visit(from); if (c) return c; }
    }
    state.set(n, 2); stack.pop();
    return null;
  };
  for (const n of nodes) if (!state.get(n)) { const c = visit(n); if (c) return c.reverse(); }
  return null;
}

// 排出每个任务的起止日。overrides.notBefore：{ 任务编号: 日期 }，用来模拟「这个任务最早只能从某天开始」。
export function schedule(plan, overrides = {}) {
  const cal = makeCalendar(plan);
  const { byId, tasks, milestones, nodes, preds } = buildGraph(plan);
  const errors = [];
  const violations = [];
  const cycle = findCycle(nodes, preds);
  if (cycle) return { errors: [{ code: 'DEP_CYCLE', at: cycle[0].split('#')[0], msg: `依赖成环：${cycle.map((n) => n.split('#')[0]).filter((n, i, a) => n !== a[i - 1]).join(' → ')}` }], violations, overloads: [], dates: new Map(), load: new Map(), cal };
  const asOfDate = String(plan.plan?.asOf || '').slice(0, 10);
  const startOn = plan.plan?.startOn || cal.nextWorkday(asOfDate);
  const order = new Map(nodes.map((n, i) => [n, i]));
  const end = new Map(); // 节点 → 完成日
  const dates = new Map(); // 条目编号 → { start, end, days }
  const load = new Map(); // `${人}|${日}` → [{ itemId, load }]
  const done = new Set();
  const pending = new Set(nodes);
  const occupy = (n, who, days, weight) => { for (const d of days) for (const p of who) { const k = `${p}|${d}`; if (!load.has(k)) load.set(k, []); load.get(k).push({ itemId: n, load: weight }); } };
  const isPinnedTask = (t) => t.pinned === true && isDate(t.planStart) && isDate(t.planEnd);
  const isShifted = (t) => isPinnedTask(t) && overrides.notBefore?.[t.itemId] > t.planStart;
  const pinnedDays = (t) => { const out = []; for (let d = t.planStart; d <= t.planEnd; d = addDays(d, 1)) if (cal.isWorkday(d) && participants(t).every((p) => cal.personFree(p, d))) out.push(d); return out; };
  for (const t of tasks) if (isPinnedTask(t) && !isShifted(t)) occupy(t.itemId, participants(t), pinnedDays(t), t.load ?? 1); // 手工定的日期先占位，别的任务绕开它；结果不随条目书写顺序变
  while (pending.size) {
    const ready = [...pending].filter((n) => (preds.get(n) || []).every((p) => done.has(p.from))).sort((a, b) => order.get(a) - order.get(b));
    const n = ready[0];
    pending.delete(n); done.add(n);
    const ps = preds.get(n) || [];
    if (n.includes('#')) { // 里程碑虚节点：取前置里最晚的
      end.set(n, ps.map((p) => end.get(p.from)).filter(Boolean).sort().pop() || null);
      continue;
    }
    const t = byId.get(n);
    let earliest = startOn;
    for (const p of ps) { const e = end.get(p.from); if (e) { const c = p.sameDay ? e : addDays(e, 1); if (c > earliest) earliest = c; } }
    if (t.notBefore && t.notBefore > earliest) earliest = t.notBefore;
    const forced = overrides.notBefore?.[n];
    if (forced && forced > earliest) earliest = forced;
    const who = participants(t);
    const weight = t.load ?? 1;
    const isPinned = isPinnedTask(t);
    const shifted = isShifted(t); // 模拟「晚开始」：手工定的区间整体往后挪，不缩成一天
    const pinned = isPinned && !shifted;
    const usable = (d) => cal.isWorkday(d) && who.every((p) => cal.personFree(p, d))
      && (who.every((p) => (load.get(`${p}|${d}`) || []).reduce((s, x) => s + x.load, 0) + weight <= cal.capacity(p) + 1e-9));
    let days = [];
    if (pinned) {
      days = pinnedDays(t);
      dates.set(n, { start: t.planStart, end: t.planEnd, days, pinned: true, earliest });
      if (t.planStart < earliest) violations.push({ at: n, earliest }); // 手工日期早于前置完成后的最早可开始日
    } else {
      const span = shifted ? pinnedDays(t).length : 0;
      const need = shifted ? Math.max(span, 1) : Number.isInteger(t.durationDays) && t.durationDays > 0 ? t.durationDays : 1;
      for (let d = earliest, i = 0; days.length < need && i < HORIZON_DAYS; d = addDays(d, 1), i += 1) if (usable(d)) days.push(d);
      if (days.length < need) { errors.push({ code: 'UNSCHEDULABLE', at: n, msg: `从 ${earliest} 起两年内排不出 ${need} 个可用日（看参与人的可用日是否写死在过去）` }); days = [earliest]; }
      dates.set(n, { start: days[0], end: days[days.length - 1], days, pinned: false, earliest });
    }
    if (!pinned) occupy(n, who, days, weight);
    end.set(n, dates.get(n).end);
  }
  for (const m of milestones) {
    const mine = tasks.filter((t) => t.milestoneId === m.itemId).map((t) => dates.get(t.itemId)).filter(Boolean);
    dates.set(m.itemId, { start: mine.map((x) => x.start).sort()[0] || null, deliverBy: end.get(`${m.itemId}#deliver`), end: end.get(`${m.itemId}#accept`) });
  }
  const finish = tasks.map((t) => dates.get(t.itemId)?.end).filter(Boolean).sort().pop() || null;
  const overloads = [];
  for (const [k, list] of load) {
    const [who, day] = k.split('|');
    if (list.reduce((a, x) => a + x.load, 0) > cal.capacity(who) + 1e-9) overloads.push({ who, day, items: list.map((x) => x.itemId) });
  }
  return { errors, violations, overloads, dates, load, finish, startOn, asOfDate, cal };
}

// ---------- 套用方案 ----------
export function applyPatch(plan, rawPatch) {
  const patch = rawPatch || {};
  const p = clone(plan);
  delete p.options;
  delete p.scenarios;
  const removed = new Set(patch.removeItems || []);
  // 拿掉一个条目时，依赖它的条目改为依赖它原来的前置，不能让后面的任务变成「没有前置」
  const gone = new Map((p.items || []).filter((i) => removed.has(i.itemId)).map((i) => [i.itemId, depsOf(i)]));
  const splice = (deps, seen = new Set()) => deps.flatMap((d) => {
    const id = typeof d === 'string' ? d : d.itemId;
    if (!removed.has(id)) return [d];
    if (seen.has(id)) return [];
    return splice(gone.get(id) || [], new Set([...seen, id]));
  });
  p.items = (p.items || []).filter((i) => !removed.has(i.itemId));
  for (const i of p.items) if (i.dependsOnItems) i.dependsOnItems = splice(i.dependsOnItems);
  for (const a of p.charter?.assumptions || []) if (a.affects) a.affects = a.affects.filter((id) => !removed.has(id));
  for (const [id, change] of Object.entries(patch.items || {})) { const it = p.items.find((i) => i.itemId === id); if (it) Object.assign(it, change); }
  p.items.push(...(patch.addItems || []));
  p.people = p.people || [];
  for (const [id, change] of Object.entries(patch.people || {})) { const who = p.people.find((x) => x.id === id); if (who) Object.assign(who, change); else p.people.push({ id, ...change }); }
  if (patch.calendar) p.calendar = { ...(p.calendar || {}), ...patch.calendar };
  if (patch.setDeadline) p.charter.deadline = patch.setDeadline;
  if (patch.gateWaivers) p.charter.gateWaivers = [...(p.charter.gateWaivers || []), ...patch.gateWaivers];
  return p;
}

// ---------- 校验 ----------
// 先查类型和日期写法。这一关不过，后面的检查和排期都不跑：否则会崩，或者把写坏的约束悄悄忽略、算出假日期。
const PATCH_KEYS = ['removeItems', 'addItems', 'items', 'people', 'calendar', 'setDeadline', 'gateWaivers'];
function checkShape(plan) {
  const errs = [];
  const T = (at, msg) => errs.push({ code: 'TYPE_INVALID', at, msg });
  const D = (at, msg) => errs.push({ code: 'DATE_FORMAT', at, msg });
  const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
  const str = (v) => typeof v === 'string' && v.length > 0;
  const wd = (v) => Number.isInteger(v) && v >= 1 && v <= 7;
  if (!isObj(plan)) return [{ code: 'TYPE_INVALID', at: '-', msg: '计划文件须是一个 JSON 对象' }];
  for (const k of ['plan', 'charter']) if (!isObj(plan[k])) T(k, `${k} 须是对象`);
  if (errs.length) return errs;
  const arrOf = (v, at, test, what) => { if (v == null || (Array.isArray(v) && v.every(test))) return true; T(at, `须是数组，每项是${what}`); return false; };
  const objs = (v) => (Array.isArray(v) ? v.filter(isObj) : []);
  const dateArr = (v, at, k) => { if (v != null && !(Array.isArray(v) && v.every(isDate))) D(at, `${k} 须是 YYYY-MM-DD 真实日期的数组`); };
  if (plan.calendar != null && !isObj(plan.calendar)) T('calendar', 'calendar 须是对象');
  const calShape = (cal, at) => {
    if (cal.workdays != null && !(Array.isArray(cal.workdays) && cal.workdays.length && cal.workdays.every(wd))) errs.push({ code: 'CALENDAR_INVALID', at: `${at}.workdays`, msg: 'workdays 须是 1–7 的整数数组（周一 = 1），至少一天' });
    for (const k of ['holidays', 'extraWorkdays']) if (cal[k] != null && !(Array.isArray(cal[k]) && cal[k].every(isDate))) errs.push({ code: 'CALENDAR_INVALID', at: `${at}.${k}`, msg: `${k} 须是 YYYY-MM-DD 真实日期的数组` });
  };
  if (isObj(plan.calendar)) calShape(plan.calendar, 'calendar');
  const personShape = (q, at) => {
    arrOf(q.availableWeekdays, `${at}.availableWeekdays`, wd, ' 1–7 的整数（周一 = 1）');
    for (const k of ['onlyDates', 'extraDates', 'unavailableDates']) dateArr(q[k], `${at}.${k}`, k);
    if (q.dailyCapacity != null && !(typeof q.dailyCapacity === 'number' && q.dailyCapacity > 0)) T(`${at}.dailyCapacity`, 'dailyCapacity 须是大于 0 的数');
  };
  arrOf(plan.people, 'people', (q) => isObj(q) && str(q.id), '带 id 的对象');
  for (const q of objs(plan.people)) personShape(q, `people:${q.id}`);
  const itemShape = (i, at) => {
    arrOf(i.dependsOnItems, `${at}.dependsOnItems`, (d) => str(d) || (isObj(d) && str(d.itemId) && (d.sameDay == null || typeof d.sameDay === 'boolean') && (d.on == null || ['deliver', 'accept'].includes(d.on))), '条目编号，或 { itemId, sameDay: true/false, on: "deliver"/"accept" }');
    arrOf(i.reviews, `${at}.reviews`, str, '被审任务的编号');
    arrOf(i.needs, `${at}.needs`, str, '参与人编号');
    arrOf(i.acceptanceCriteria, `${at}.acceptanceCriteria`, str, '一句可检验标准');
    for (const k of ['notBefore', 'planStart', 'planEnd', 'commitDate']) if (i[k] != null && !isDate(i[k])) D(`${at}.${k}`, `${k} 须是 YYYY-MM-DD 的真实日期`);
  };
  arrOf(plan.items, 'items', isObj, '对象');
  for (const i of objs(plan.items)) itemShape(i, String(i.itemId));
  const patchShape = (o, at) => {
    if (o.patch == null) return;
    if (!isObj(o.patch)) { T(`${at}.patch`, 'patch 须是对象'); return; }
    for (const k of Object.keys(o.patch)) if (!PATCH_KEYS.includes(k)) T(`${at}.patch.${k}`, `patch 不认识 ${k}，只支持 ${PATCH_KEYS.join('、')}`);
    arrOf(o.patch.removeItems, `${at}.patch.removeItems`, str, '条目编号');
    arrOf(o.patch.addItems, `${at}.patch.addItems`, isObj, '对象');
    for (const i of objs(o.patch.addItems)) itemShape(i, `${at}.patch.addItems:${i.itemId}`);
    arrOf(o.patch.gateWaivers, `${at}.patch.gateWaivers`, isObj, '对象');
    for (const k of ['items', 'people', 'calendar']) if (o.patch[k] != null && !isObj(o.patch[k])) T(`${at}.patch.${k}`, `${k} 须是对象`);
    if (isObj(o.patch.items)) for (const [id, change] of Object.entries(o.patch.items)) { if (!isObj(change)) T(`${at}.patch.items.${id}`, '须是对象'); else itemShape(change, `${at}.patch.items.${id}`); }
    if (isObj(o.patch.people)) for (const [id, change] of Object.entries(o.patch.people)) { if (!isObj(change)) T(`${at}.patch.people.${id}`, '须是对象'); else personShape(change, `${at}.patch.people.${id}`); }
    if (isObj(o.patch.calendar)) calShape(o.patch.calendar, `${at}.patch.calendar`);
    if (o.patch.setDeadline != null && !isDate(o.patch.setDeadline)) D(`${at}.patch.setDeadline`, 'setDeadline 须是 YYYY-MM-DD 的真实日期');
  };
  for (const k of ['options', 'scenarios']) { arrOf(plan[k], k, (o) => isObj(o) && str(o.id), '带 id 的对象'); for (const o of objs(plan[k])) patchShape(o, `${k}:${o.id}`); }
  arrOf(plan.changeLog, 'changeLog', isObj, '对象');
  for (const l of objs(plan.changeLog)) arrOf(l.changes, 'changeLog.changes', isObj, '对象');
  const ch = plan.charter;
  for (const k of ['assumptions', 'questions', 'gateWaivers']) arrOf(ch[k], `charter.${k}`, isObj, '对象');
  for (const a of objs(ch.assumptions)) arrOf(a.affects, `charter.assumptions:${a.id}.affects`, str, '条目编号');
  if (plan.plan.startOn != null && !isDate(plan.plan.startOn)) D('plan.startOn', 'startOn 须是 YYYY-MM-DD 的真实日期');
  if (plan.triage != null && !isObj(plan.triage)) T('triage', 'triage 须是对象');
  return errs;
}

// 越权状态：整值等于本人专属状态的任何字段都拦；名字像状态的字段（status、acceptance、confirmed…）再按包含关系拦，嵌套值和 true 也算。
function forged(holder, at, E) {
  const bad = (k, x) => (typeof x === 'string' && FORGED_RE.test(x.replace(NOT_YET_RE, ''))) || (DONE_KEY_RE.test(k) && (x === true || x === 1 || /^\s*(yes|true|y|是|1)\s*$/i.test(String(x ?? ''))));
  const walk = (k, x) => (x && typeof x === 'object' ? Object.entries(x).some(([kk, y]) => walk(Array.isArray(x) ? k : kk, y)) : bad(k, x));
  for (const [k, v] of Object.entries(holder)) {
    if (DESCRIPTIVE_KEYS.has(k) || NEED_KEY_RE.test(k)) continue;
    const exact = typeof v === 'string' && OWNER_ONLY_VALUES.has(v.trim());
    if (exact || (STATE_KEY_RE.test(k) && walk(k, v))) E('STATE_FORGED', at, `${k} 写成了「${typeof v === 'string' ? v.trim() : JSON.stringify(v)}」：这只能由本人确认，计划里不能有`);
  }
}

export function check(plan, { withOptions = true } = {}) {
  const shape = checkShape(plan);
  if (shape.length) return { ok: false, errors: shape, warnings: [] };
  const errors = [];
  const warnings = [];
  const E = (code, at, msg) => errors.push({ code, at, msg });
  const W = (code, at, msg) => warnings.push({ code, at, msg });
  const meta = plan.plan || {};
  const ch = plan.charter || {};
  if (plan.planFormat !== PLAN_FORMAT) E('FORMAT', '-', `planFormat 须为 ${PLAN_FORMAT}`);
  if (!ID_RE.test(String(meta.localId || ''))) E('ID_FORMAT', 'plan.localId', '本地临时编号只能用字母、数字和 . _ : -，不能用项目名');
  if (!Number.isInteger(meta.revision) || meta.revision < 1) E('REVISION_INVALID', 'plan.revision', '修订号须为正整数，从 1 开始');
  if (!ISO_TZ_RE.test(String(meta.asOf || ''))) E('ASOF_FORMAT', 'plan.asOf', 'asOf 须为带时区的 ISO 8601 时间');
  else if (!isDate(String(meta.asOf).slice(0, 10))) E('ASOF_FORMAT', 'plan.asOf', `asOf 的日期 ${String(meta.asOf).slice(0, 10)} 不存在`);
  else if (Number.isNaN(Date.parse(meta.asOf))) E('ASOF_FORMAT', 'plan.asOf', `asOf 的钟点不存在：${meta.asOf}`);
  else if (meta.startOn && meta.startOn < String(meta.asOf).slice(0, 10)) E('START_BEFORE_ASOF', 'plan.startOn', `开工日 ${meta.startOn} 早于截至日 ${String(meta.asOf).slice(0, 10)}：计划只排还没发生的事`);
  if (!['demo', 'historical', 'live'].includes(meta.sourceMode)) E('ENUM', 'plan.sourceMode', 'sourceMode 须为 demo / historical / live');
  if (meta.baselineState !== undefined && !BASELINE_STATES.includes(meta.baselineState)) E('STATE_FORGED', 'plan.baselineState', `计划只能是 ${BASELINE_STATES.join(' / ')}；正式基线只能由本人在牛马之家确认`);
  if ((meta.ownerDecision ?? 'none') !== 'none') E('STATE_FORGED', 'plan.ownerDecision', '本人决定只能写 none；采纳、退回都不是计划自己能写的');
  if (!CLASSIFICATIONS.includes(ch.classification)) E('ENUM', 'charter.classification', `分类须为 ${CLASSIFICATIONS.join(' / ')}`);
  forged(meta, 'plan', E);
  forged(ch, 'charter', E);
  for (const k of ['options', 'scenarios', 'people']) for (const x of plan[k] || []) forged(x, `${k}:${x.id}`, E);
  if (meta.revision > 1) {
    const log = (plan.changeLog || []).find((c) => c.revision === meta.revision);
    if (!log || !log.reason) E('CHANGE_REASON_MISSING', 'changeLog', `修订 ${meta.revision} 没有写调整理由`);
  }

  // 临时待办、现有项目子任务：不排期，只核对分流结论
  if (ch.classification === 'todo' || ch.classification === 'subtask') {
    const tr = plan.triage || {};
    if (!tr.reason) E('FIELD_MISSING', 'triage.reason', '要写明为什么不立项目');
    if (!tr.suggestion) E('FIELD_MISSING', 'triage.suggestion', '要写一句怎么处理的建议');
    if (ch.classification === 'subtask' && !tr.attachTo?.projectId) E('FIELD_MISSING', 'triage.attachTo', '子任务要写挂到哪个已有项目');
    if ((plan.items || []).length) E('TRIAGE_HAS_PLAN', 'items', '判为临时待办或子任务，就不该再拆里程碑和任务');
    return { ok: errors.length === 0, errors, warnings, triage: true, classification: ch.classification };
  }

  for (const f of ['name', 'problem', 'baseline', 'goal', 'owner']) if (!ch[f] || typeof ch[f] !== 'string') E('FIELD_MISSING', `charter.${f}`, `说明书缺 ${f}`);
  if (!PROJECT_TYPES.includes(ch.projectType)) E('ENUM', 'charter.projectType', `项目类型须为 ${PROJECT_TYPES.join(' / ')}`);
  if (!isDate(ch.deadline)) E('FIELD_MISSING', 'charter.deadline', '没有期限排不了期：要一个 YYYY-MM-DD 的截止日');
  for (const f of ['stakeholders', 'outOfScope', 'acceptanceEvidence', 'assumptions']) if (!Array.isArray(ch[f])) E('FIELD_MISSING', `charter.${f}`, `说明书缺 ${f}（没有就写空数组）`);
  if (!Array.isArray(ch.constraints?.fixed) || !Array.isArray(ch.constraints?.movable)) E('FIELD_MISSING', 'charter.constraints', '约束要分成不可动（fixed）和可动（movable）两组');
  if (Array.isArray(ch.acceptanceEvidence) && !ch.acceptanceEvidence.length) E('FIELD_MISSING', 'charter.acceptanceEvidence', '至少要有一条验收证据');
  if ((ch.questions || []).length > 3) E('TOO_MANY_QUESTIONS', 'charter.questions', '一次最多问 3 个会改变计划的问题，其余写成假设');

  const items = plan.items || [];
  const byId = new Map();
  for (const i of items) {
    if (!ID_RE.test(String(i.itemId || ''))) E('ID_FORMAT', String(i.itemId), '条目编号只能用字母、数字和 . _ : -');
    if (byId.has(i.itemId)) E('ID_DUPLICATE', i.itemId, '条目编号重复');
    byId.set(i.itemId, i);
    if (!['milestone', 'task'].includes(i.type)) E('ENUM', i.itemId, 'type 须为 milestone / task');
    forged(i, String(i.itemId), E);
  }
  const tasks = items.filter((i) => i.type === 'task');
  const milestones = items.filter((i) => i.type === 'milestone');
  const peopleIds = new Set((plan.people || []).map((q) => q.id));
  const isKey = (t) => !['buffer', 'acceptance'].includes(t.kind || 'work');
  if (!milestones.length) E('FIELD_MISSING', 'items', '新项目至少要有一个里程碑');
  for (const [at, f, q] of [['charter', 'owner', ch.owner], ...milestones.flatMap((m) => [[m.itemId, 'owner', m.owner], [m.itemId, 'acceptanceBy', m.acceptanceBy]])]) {
    if (typeof q === 'string' && q && !peopleIds.has(q)) E('PERSON_UNKNOWN', at, `${f} 写的 ${q} 不在 people 里：先在 people 登记他的编号和称呼`);
  }
  for (const m of milestones) {
    for (const f of ['name', 'owner', 'preconditions', 'deliverable', 'acceptanceBy']) if (!m[f] || typeof m[f] !== 'string') E('FIELD_MISSING', m.itemId, `里程碑缺 ${f}`);
    if (!Array.isArray(m.acceptanceCriteria) || !m.acceptanceCriteria.length) E('FIELD_MISSING', m.itemId, '里程碑至少要有一条可检验标准');
    const mine = tasks.filter((t) => t.milestoneId === m.itemId);
    if (!mine.some((t) => !['buffer', 'acceptance'].includes(t.kind || 'work'))) E('MILESTONE_EMPTY', m.itemId, '里程碑下面没有关键任务');
    if (!mine.some((t) => t.kind === 'buffer')) {
      if (m.reworkWaiver) W('REWORK_WAIVED', m.itemId, `没留返修余量，理由：${m.reworkWaiver}`);
      else E('NO_REWORK_BUFFER', m.itemId, '里程碑没有返修余量任务（kind: buffer），也没写豁免理由（reworkWaiver）');
    }
    for (const d of depsOf(m)) if (byId.get(d.itemId)?.milestoneId === m.itemId) E('DEP_SELF', m.itemId, `里程碑的前置条件不能是它自己下面的任务 ${d.itemId}`);
  }
  for (const t of tasks) {
    for (const f of ['name', 'owner']) if (!t[f] || typeof t[f] !== 'string') E('FIELD_MISSING', t.itemId, `任务缺 ${f}`);
    if (byId.get(t.milestoneId)?.type !== 'milestone') E('FIELD_MISSING', t.itemId, 'milestoneId 要指向一个里程碑');
    if (t.kind != null && !TASK_KINDS.includes(t.kind)) E('ENUM', t.itemId, `kind 须为 ${TASK_KINDS.join(' / ')}`);
    if (t.pinned !== true && !(Number.isInteger(t.durationDays) && t.durationDays > 0)) E('FIELD_MISSING', t.itemId, 'durationDays 须为正整数（工作日）');
    if (t.pinned === true && !(isDate(t.planStart) && isDate(t.planEnd))) E('FIELD_MISSING', t.itemId, '手工定日期（pinned）要同时写 planStart 和 planEnd');
    if (t.load != null && !(typeof t.load === 'number' && t.load > 0 && t.load <= 1)) E('ENUM', t.itemId, 'load 是一天里占用的比例，须在 0 到 1 之间');
    for (const q of participants(t)) if (!peopleIds.has(q)) E('PERSON_UNKNOWN', t.itemId, `参与人 ${q} 不在 people 里：编号写错的话，他的档期限制会被悄悄忽略`);
  }
  for (const i of items) for (const d of depsOf(i)) {
    if (!byId.has(d.itemId)) E('DEP_UNKNOWN', i.itemId, `依赖的 ${d.itemId} 不存在`);
    if (d.itemId === i.itemId) E('DEP_SELF', i.itemId, '不能依赖自己');
  }
  // 返修余量要真能用：排在被返修的活之后；审核之后的返修要有原来做这件事的人
  const { preds } = buildGraph(plan); // 用排期同一张依赖图判断先后，里程碑前置和 on: "deliver" 都算
  const before = (id) => { const seen = new Set(); const q = [id]; while (q.length) for (const { from } of preds.get(q.pop()) || []) if (!seen.has(from)) { seen.add(from); q.push(from); } return seen; };
  for (const b of tasks.filter((t) => t.kind === 'buffer')) {
    const up = before(b.itemId);
    if (!tasks.some((t) => t.milestoneId === b.milestoneId && isKey(t) && up.has(t.itemId))) E('BUFFER_NOT_AFTER_WORK', b.itemId, '返修余量要排在它所返修的活之后：依赖要连到同一个里程碑里的一条关键任务。返修和被返修的活要放在同一个里程碑');
  }
  const directDeps = (t) => depsOf(t).map((d) => byId.get(d.itemId)).filter((x) => x?.type === 'task');
  // 审的是谁：写了 reviews 按 reviews，没写按直接依赖的执行任务；审核接着审核的，沿用上一道审的对象
  const subjects = (r, seen = new Set()) => {
    if (seen.has(r.itemId)) return [];
    seen.add(r.itemId);
    if (r.reviews?.length) return r.reviews.map((id) => byId.get(id)).filter((x) => x?.type === 'task');
    const work = directDeps(r).filter((t) => (t.kind || 'work') === 'work');
    return work.length ? work : directDeps(r).filter((t) => t.kind === 'review').flatMap((t) => subjects(t, seen));
  };
  for (const r of tasks.filter((t) => t.kind === 'review')) {
    const up = before(r.itemId);
    const badRefs = (r.reviews || []).filter((id) => byId.get(id)?.type !== 'task' || !up.has(id));
    if (badRefs.length) { E('REVIEW_SUBJECT', r.itemId, `reviews 里的 ${badRefs.join('、')} 不是排在这条审核之前的任务`); continue; }
    const deps = directDeps(r);
    if (!r.reviews?.length && deps.length && deps.every((t) => t.kind === 'buffer')) continue; // 只接在返修后面的审核是复审，后面不再要求返修
    const reviewed = subjects(r);
    if (!reviewed.length) { E('REVIEW_SUBJECT', r.itemId, '看不出审的是哪条任务：让它依赖被审的执行任务，或写 reviews: ["任务编号"]。不写清就没法核对审出问题由谁改'); continue; }
    const after = tasks.filter((t) => t.kind === 'buffer' && t.milestoneId === r.milestoneId && before(t.itemId).has(r.itemId));
    const have = new Set(after.flatMap(participants));
    const missing = [...new Set(reviewed.flatMap(participants))].filter((q) => !have.has(q));
    const names = missing.map((q) => label(plan, q)).join('、');
    if (!after.length) {
      const waiver = r.reworkWaiver || byId.get(r.milestoneId)?.reworkWaiver;
      if (waiver) W('REVIEW_REWORK_WAIVED', r.itemId, `审核之后没排返修，理由：${waiver}`);
      else E('REVIEW_NO_REWORK', r.itemId, '审核之后、同一个里程碑里没有返修余量：审出问题没有时间改。补上返修和复审，或在这条审核上写 reworkWaiver 说明为什么本期不改');
    } else if (missing.length) {
      if (r.reworkWaiver) W('REVIEW_REWORK_WAIVED', r.itemId, `审核后的返修没排${names}，理由：${r.reworkWaiver}`);
      else E('REWORK_WITHOUT_MAKER', r.itemId, `被审的是 ${reviewed.map((t) => t.itemId).join('、')}，参与做它的${names}不在审核后的返修余量里：审出问题谁来改？把返修按他的档期排给他；依赖里有只是输入、不是被审对象的，用 reviews 写明审的是哪条；确实不用他改，就在这条审核上写 reworkWaiver 说明理由`);
    }
  }
  const assumptionIds = new Set((ch.assumptions || []).map((a) => a.id));
  for (const a of ch.assumptions || []) {
    if (!a.id || !a.text) E('FIELD_MISSING', 'charter.assumptions', '每条假设要有 id 和 text');
    if (a.status !== undefined && a.status !== 'unconfirmed' && !(a.status === 'confirmed' && typeof a.source === 'string' && a.source.trim())) E('ASSUMPTION_STATUS', String(a.id), '假设的 status 只能是 unconfirmed；写 confirmed 必须带 source（谁、什么时候、在哪里确认的）');
    for (const id of a.affects || []) if (!byId.has(id)) E('ASSUMPTION_REF', a.id, `假设指向不存在的条目 ${id}`);
  }
  const required = GATES[ch.projectType] || [];
  const present = new Set(items.map((i) => i.gate).filter(Boolean));
  const waived = new Map((ch.gateWaivers || []).map((w) => [w.gate, w.reason]));
  for (const g of required) if (!present.has(g)) {
    if (waived.get(g)) W('GATE_WAIVED', g, `${ch.projectType}项目没有「${GATE_LABEL[g]}」门槛，理由：${waived.get(g)}`);
    else E('TYPE_GATE_MISSING', g, `${ch.projectType}项目缺「${GATE_LABEL[g]}」门槛：在对应条目上写 gate: "${g}"，确实不需要就在 charter.gateWaivers 写理由`);
  }
  if (errors.length) return { ok: false, errors, warnings };

  const s = schedule(plan);
  errors.push(...s.errors);
  if (errors.length) return { ok: false, errors, warnings };
  const { cal, dates } = s;

  for (const t of tasks) {
    const d = dates.get(t.itemId);
    if (!d.pinned) continue;
    if (d.end < d.start) { E('DATE_INVERSION', t.itemId, `结束日 ${d.end} 早于开始日 ${d.start}`); continue; }
    for (const [k, v] of [['开始日', d.start], ['结束日', d.end]]) {
      if (!cal.isWorkday(v)) E('NON_WORKDAY', t.itemId, `${k} ${v} 是${WEEKDAY_CN[isoWeekday(v)]}，不是工作日`);
      else for (const p of participants(t)) if (!cal.personFree(p, v)) E('RESOURCE_UNAVAILABLE', t.itemId, `${k} ${v}（${WEEKDAY_CN[isoWeekday(v)]}）${label(plan, p)}没有档期`);
    }
    if (Number.isInteger(t.durationDays) && t.durationDays > 0) {
      if (d.days.length < t.durationDays) E('PINNED_TOO_SHORT', t.itemId, `手工定的 ${d.start} 到 ${d.end} 里参与人只有 ${d.days.length} 个可用日，装不下 ${t.durationDays} 个工作日的活`);
    } else W('PINNED_NO_DURATION', t.itemId, `手工定了日期但没写工期，按区间里的 ${d.days.length} 个可用日算；写上 durationDays 才能核对装不装得下`);
    if (d.start < s.startOn) E('DATE_INVERSION', t.itemId, `开始日 ${d.start} 早于可开工日 ${s.startOn}`);
    else if (d.start < d.earliest) E('DATE_INVERSION', t.itemId, `开始日 ${d.start} 早于前置条目完成后的最早可开始日 ${d.earliest}`);
  }
  for (const t of tasks.filter((x) => x.kind === 'acceptance')) {
    const early = tasks.filter((x) => x.milestoneId === t.milestoneId && x.kind !== 'acceptance' && dates.get(x.itemId).end > dates.get(t.itemId).start);
    if (early.length) E('DATE_INVERSION', t.itemId, `验收排在 ${dates.get(t.itemId).start}，早于同一里程碑里还没做完的 ${early.map((x) => x.itemId).join('、')}：给验收补上依赖`);
  }
  const overloads = new Map();
  for (const { who, day, items: its } of s.overloads) {
    const key = `${who}|${[...its].sort().join('+')}`;
    if (!overloads.has(key)) overloads.set(key, { who, items: its, days: [] });
    overloads.get(key).days.push(day);
  }
  for (const o of overloads.values()) E('OWNER_OVERLAP', o.items[0], `${label(plan, o.who)}在 ${o.days.sort().join('、')} 同时排了 ${o.items.join('、')}，超过一天能做的量`);
  for (const m of milestones) if (isDate(m.commitDate) && dates.get(m.itemId).end > m.commitDate) W('MILESTONE_LATE', m.itemId, `按排期 ${dates.get(m.itemId).end} 才能验收完，晚于承诺日 ${m.commitDate}`);
  if (errors.length) return { ok: false, errors, warnings, schedule: s };

  // 余量与「错过档期最早影响哪里」
  const deadline = ch.deadline;
  const meetsDeadline = s.finish <= deadline;
  const target = meetsDeadline ? deadline : s.finish;
  const impact = new Map();
  for (const t of tasks) {
    const base = dates.get(t.itemId);
    let slack = 0;
    for (let k = 1; k <= SLACK_CAP; k += 1) {
      const sim = schedule(plan, { notBefore: { [t.itemId]: cal.addWorkdays(base.start, k) } });
      // 撞上手工定了日期的下游、或把谁挤超载，都算「晚不得」
      if (sim.errors.length || sim.violations.length || sim.overloads.length || sim.finish > target) break;
      slack = k;
    }
    const sim = schedule(plan, { notBefore: { [t.itemId]: addDays(base.start, 1) } });
    let waitDays = 0; // 前置都完成了、却要等参与人档期的工作日数
    for (let x = base.earliest; x < base.start; x = addDays(x, 1)) if (cal.isWorkday(x)) waitDays += 1;
    if (sim.errors.length) { // 错过这一次，有条目的参与人之后再没有可用档期
      const blocked = [...new Set(sim.errors.map((e) => e.at))];
      const selfBlocked = blocked.includes(t.itemId);
      impact.set(t.itemId, { slackDays: 0, slackCapped: false, critical: true, waitDays, unschedulable: selfBlocked, blockedItems: blocked, pinnedClash: [],
        selfNewEnd: selfBlocked ? null : sim.dates.get(t.itemId).end, selfShiftDays: selfBlocked ? null : cal.workdaysBetween(base.end, sim.dates.get(t.itemId).end),
        firstAffected: blocked.find((id) => id !== t.itemId) || null, firstAffectedShiftDays: 0, finishShiftDays: null, newFinish: null, breaksDeadline: meetsDeadline });
      continue;
    }
    const moved = tasks.filter((x) => x.itemId !== t.itemId && sim.dates.get(x.itemId).end > dates.get(x.itemId).end)
      .sort((a, b) => (dates.get(a.itemId).start < dates.get(b.itemId).start ? -1 : dates.get(a.itemId).start > dates.get(b.itemId).start ? 1 : 0));
    const first = moved[0];
    const pinnedClash = [...new Set([...sim.violations.map((v) => v.at), ...sim.overloads.flatMap((o) => o.items)])].filter((id) => id !== t.itemId);
    impact.set(t.itemId, {
      slackDays: slack, slackCapped: slack === SLACK_CAP, critical: slack === 0, waitDays, unschedulable: false, blockedItems: [], pinnedClash,
      selfNewEnd: sim.dates.get(t.itemId).end,
      selfShiftDays: cal.workdaysBetween(base.end, sim.dates.get(t.itemId).end),
      firstAffected: first ? first.itemId : null,
      firstAffectedShiftDays: first ? cal.workdaysBetween(dates.get(first.itemId).end, sim.dates.get(first.itemId).end) : 0,
      finishShiftDays: cal.workdaysBetween(s.finish, sim.finish),
      newFinish: sim.finish,
      breaksDeadline: meetsDeadline && sim.finish > deadline,
    });
  }
  const milestoneInfo = new Map();
  for (const m of milestones) {
    const mine = tasks.filter((t) => t.milestoneId === m.itemId).sort((a, b) => (dates.get(a.itemId).start < dates.get(b.itemId).start ? -1 : 1));
    const first = mine[0];
    const latestStart = cal.addWorkdays(dates.get(first.itemId).start, impact.get(first.itemId).slackDays);
    const prev = cal.prevWorkday(latestStart);
    milestoneInfo.set(m.itemId, {
      latestStart,
      latestDecisionDate: prev < s.asOfDate ? s.asOfDate : prev,
      latestDecisionCapped: impact.get(first.itemId).slackCapped, // 余量只模拟到 SLACK_CAP 天，封顶时这个日期是「不早于」
      // 按占用比例折算：半天的余量算 0.5 个工作日
      reworkBufferDays: Math.round(mine.filter((t) => t.kind === 'buffer').reduce((a, t) => a + dates.get(t.itemId).days.length * (t.load ?? 1), 0) * 100) / 100,
      keyTasks: mine.filter(isKey).map((t) => t.itemId),
    });
  }
  const lateDays = meetsDeadline ? 0 : cal.workdaysBetween(deadline, s.finish);

  // 排不进期限：必须有缩范围、调资源、延期三个方案，各自重排
  const options = [];
  const scenarios = [];
  const strangers = (patch) => Object.entries(patch?.people || {}).filter(([id, c]) => !peopleIds.has(id) && !c.label).map(([id]) => id);
  const ghosts = (patch) => [...(patch?.removeItems || []), ...Object.keys(patch?.items || {})].filter((id) => !byId.has(id));
  if (withOptions) {
    const seen = new Set();
    for (const o of plan.options || []) {
      if (seen.has(o.id)) { E('ID_DUPLICATE', o.id, '方案编号重复'); continue; }
      seen.add(o.id);
      if (!OPTION_KINDS.includes(o.kind)) { E('ENUM', o.id || 'options', `方案类型须为 ${OPTION_KINDS.join(' / ')}`); continue; }
      if (!o.cost) E('FIELD_MISSING', o.id, '每个方案都要写代价');
      if (ghosts(o.patch).length) { E('OPTION_INVALID', o.id, `方案要改或要删的条目不存在：${ghosts(o.patch).join('、')}`); continue; }
      if (strangers(o.patch).length) { E('OPTION_INVALID', o.id, `people 里没有 ${strangers(o.patch).join('、')}：编号写错了就改对；要新加人就写上 label`); continue; }
      const variant = applyPatch(plan, o.patch);
      const r = check(variant, { withOptions: false });
      if (r.errors.length) { E('OPTION_INVALID', o.id, `方案自己排不通：${r.errors.map((x) => `${x.code} ${x.at} ${x.msg}`).join('；')}`); continue; }
      // 最晚哪天要选：这个方案的安排从哪天起和现在不同，就得在那之前一个工作日定；安排完全一样的（只改期限），在原期限前定
      const touched = new Set(Object.keys(o.patch?.items || {}));
      const diverge = [];
      for (const t of new Set([...tasks.map((x) => x.itemId), ...r.computed.impact.keys()])) {
        const x = dates.get(t); const y = r.computed.dates.get(t);
        if (!x || !y || x.start !== y.start || x.end !== y.end || touched.has(t)) diverge.push([x?.start, y?.start].filter(Boolean).sort()[0]);
      }
      const firstDiff = diverge.sort()[0];
      const decide = firstDiff ? cal.prevWorkday(firstDiff) : deadline;
      const slips = [...r.computed.impact.values()].filter((x) => x.critical);
      const worst = slips.some((x) => !x.newFinish) ? null : slips.map((x) => x.newFinish).sort().pop() || r.computed.finish;
      options.push({
        decideBy: decide < s.asOfDate ? s.asOfDate : decide, criticalCount: slips.length, taskCount: r.computed.impact.size, worstOneSlipFinish: worst,
        id: o.id, kind: o.kind, label: o.label, cost: o.cost, recommended: o.recommended === true, recommendReason: o.recommendReason || null,
        deadline: variant.charter.deadline, finish: r.computed.finish, meetsDeadline: r.computed.meetsDeadline, lateDays: r.computed.lateDays,
        removedItems: o.patch?.removeItems || [], reworkBufferDays: [...r.computed.milestoneInfo.values()].reduce((a, x) => a + x.reworkBufferDays, 0),
        extendDays: o.kind === 'extend' ? cal.workdaysBetween(deadline, variant.charter.deadline) : 0,
        waivedGates: (o.patch?.gateWaivers || []).map((w) => w.gate), warnings: r.warnings,
      });
      if (o.kind === 'extend' && !r.computed.meetsDeadline) E('OPTION_EXTEND_LATE', o.id, `延期方案把期限改到 ${variant.charter.deadline}，但仍要到 ${r.computed.finish} 才做完`);
      else if (!r.computed.meetsDeadline) W('OPTION_STILL_LATE', o.id, `这个方案仍然排不进期限：完成日 ${r.computed.finish}，期限 ${variant.charter.deadline}`);
    }
    if (!meetsDeadline) for (const k of OPTION_KINDS) if (!options.some((o) => o.kind === k)) E('OPTIONS_MISSING', 'options', `排不进期限（晚 ${lateDays} 个工作日），缺「${OPTION_LABEL[k]}」方案`);
    // 情景：某条假设不成立时，脚本按 patch 重排，给出完成日。只算日期，不替谁判断哪条假设会不会成立。
    for (const sc of plan.scenarios || []) {
      if (seen.has(sc.id)) { E('ID_DUPLICATE', sc.id, '情景编号和别的方案或情景重复'); continue; }
      seen.add(sc.id);
      if (!sc.label) E('FIELD_MISSING', sc.id, '情景要写 label：哪条假设不成立、变成什么样');
      if (sc.assumptionId && !assumptionIds.has(sc.assumptionId)) E('ASSUMPTION_REF', sc.id, `情景指向不存在的假设 ${sc.assumptionId}`);
      if (ghosts(sc.patch).length) { E('SCENARIO_INVALID', sc.id, `情景要改或要删的条目不存在：${ghosts(sc.patch).join('、')}`); continue; }
      if (strangers(sc.patch).length) { E('SCENARIO_INVALID', sc.id, `people 里没有 ${strangers(sc.patch).join('、')}：编号写错了就改对；要新加人就写上 label`); continue; }
      const variant = applyPatch(plan, sc.patch);
      const r = check(variant, { withOptions: false });
      // 情景里有条目再也排不上、或撞上手工定死的日期，是情景的结果，不是写错了
      const pinnedIds = new Set(variant.items.filter((i) => i.pinned === true).map((i) => i.itemId));
      const clash = r.errors.filter((x) => x.code !== 'UNSCHEDULABLE');
      if (r.errors.length && clash.every((x) => PINNED_CONSEQUENCE.has(x.code) && pinnedIds.has(x.at))) {
        scenarios.push({ id: sc.id, label: sc.label, assumptionId: sc.assumptionId || null, deadline: variant.charter.deadline, finish: null, meetsDeadline: false, lateDays: null, finishShiftDays: null, blockedItems: r.errors.filter((x) => x.code === 'UNSCHEDULABLE').map((x) => x.at), clashesWith: [...new Set(clash.map((x) => x.at))] });
        continue;
      }
      if (r.errors.length) { E('SCENARIO_INVALID', sc.id, `情景自己排不通：${r.errors.map((x) => `${x.code} ${x.at} ${x.msg}`).join('；')}`); continue; }
      const f = r.computed.finish;
      scenarios.push({ id: sc.id, label: sc.label, assumptionId: sc.assumptionId || null, deadline: variant.charter.deadline, finish: f, meetsDeadline: r.computed.meetsDeadline, lateDays: r.computed.lateDays,
        finishShiftDays: f >= s.finish ? cal.workdaysBetween(s.finish, f) : -cal.workdaysBetween(f, s.finish), blockedItems: [], clashesWith: [] });
    }
  }
  if (withOptions && meetsDeadline && tasks.length && tasks.every((t) => impact.get(t.itemId).critical) && !options.length && !scenarios.some((x) => !x.meetsDeadline)) {
    W('ZERO_SLACK_NO_FALLBACK', 'options', '按期，但每条任务都没有余量，也没有备选方案，或哪个情景写出会破期限：任何一条假设不成立就破期限。用 scenarios 写出最要紧的假设不成立时会怎样，或先备好方案');
  }
  const next = tasks.filter((t) => dates.get(t.itemId).start === tasks.map((x) => dates.get(x.itemId).start).sort()[0]);
  const computed = {
    startOn: s.startOn, finish: s.finish, deadline, meetsDeadline, lateDays,
    dates, impact, milestoneInfo, options, scenarios, nextTasks: next.map((t) => t.itemId),
    criticalItems: tasks.filter((t) => impact.get(t.itemId).critical).map((t) => t.itemId),
    unconfirmedAssumptions: (ch.assumptions || []).filter((a) => a.status !== 'confirmed').length,
    estimatedDurations: tasks.filter((t) => t.durationBasis !== 'given').length,
  };
  return { ok: errors.length === 0, errors, warnings, computed, schedule: s };
}

// ---------- 渲染 ----------
const cell = (v) => String(v ?? '—').replace(/\|/g, '／').replace(/\n/g, ' ');
const row = (...cols) => `| ${cols.map(cell).join(' | ')} |`;
const list = (arr, empty = '无') => (arr && arr.length ? arr.map((x) => `- ${x}`).join('\n') : `- ${empty}`);
const SOURCE_LABEL = { demo: '演示数据（合成）', historical: '历史回放', live: '当期真实' };
const STATE_LABEL = { 'pending-calibration': '待校准草案', 'test-baseline': '测试基线（不是本人确认的正式基线）' };

function banner(plan) {
  const m = plan.plan;
  return `> ${STATE_LABEL[m.baselineState || 'pending-calibration']} · 本地临时编号 ${m.localId} · 修订 ${m.revision} · 截至 ${m.asOf} · ${SOURCE_LABEL[m.sourceMode]} · 本人决定：无`;
}

export function renderCharter(plan, result) {
  const ch = plan.charter;
  const c = result.computed;
  const out = [`# ${ch.name}｜项目说明书`, '', banner(plan), ''];
  out.push(`**分类**：新项目（${ch.projectType}）。${ch.classificationReason || ''}`, '');
  out.push(`**业务问题**：${ch.problem}`, '', `**当前基线**：${ch.baseline}`, '', `**目标**：${ch.goal}`, '');
  out.push(`**期限**：${showDate(ch.deadline)}${ch.deadlineBasis ? `。${ch.deadlineBasis}` : ''}`, '');
  out.push(`**能不能按期**：${c.meetsDeadline ? `能。按现有假设最早 ${showDate(c.finish)}做完。` : `不能。按现有假设最早 ${showDate(c.finish)}做完，比期限晚 ${c.lateDays} 个工作日；三个方案见路线图。`}`, '');
  out.push(`**责任人**：${label(plan, ch.owner)}`, '', '**利害关系人**', list(ch.stakeholders), '');
  out.push('**不可动的约束**', list(ch.constraints.fixed), '', '**可动的约束**', list(ch.constraints.movable), '');
  out.push('**这次不做**', list(ch.outOfScope), '', '**验收证据**', list(ch.acceptanceEvidence), '');
  out.push('## 未确认假设（每条可单独改，改完重跑脚本）', '', row('编号', '假设', '影响哪些条目', '如果不成立'), row('---', '---', '---', '---'));
  for (const a of ch.assumptions) out.push(row(a.id, a.text, (a.affects || []).join('、') || '整体', a.ifWrong));
  if (!ch.assumptions.length) out.push(row('—', '无', '—', '—'));
  out.push('', '## 要你回答的（只列会改变计划的）', '');
  out.push((ch.questions || []).length ? ch.questions.map((q, i) => `${i + 1}. ${q.ask}（不回答就按：${q.default}；会改变：${q.changes}）`).join('\n') : '无。');
  return `${out.join('\n')}\n`;
}

function impactText(plan, id, c) {
  const x = c.impact.get(id);
  const name = (i) => `${i} ${plan.items.find((t) => t.itemId === i).name}`;
  const whoOf = (i) => participants(plan.items.find((t) => t.itemId === i)).map((q) => label(plan, q)).join('、');
  if (x.unschedulable) return `再也排不上：${whoOf(id)}之后没有可用档期，这条和它后面的都做不了${c.meetsDeadline ? '，**破期限**' : ''}`;
  if (x.blockedItems.length) return `自己顺延 ${x.selfShiftDays} 个工作日到 ${showDate(x.selfNewEnd)}；但 ${x.blockedItems.map(name).join('、')} 就再也排不上了（${[...new Set(x.blockedItems.map(whoOf))].join('、')}之后没有可用档期）${c.meetsDeadline ? '，**破期限**' : ''}`;
  const clash = x.pinnedClash.length ? `；会撞上已经定死日期或排满的 ${x.pinnedClash.join('、')}，那几条得重排` : '';
  const self = `自己顺延 ${x.selfShiftDays} 个工作日到 ${showDate(x.selfNewEnd)}`;
  if (!x.firstAffected && !x.finishShiftDays) return `${self}${clash || '，不影响别的条目'}`;
  const tail = x.finishShiftDays ? `总完成日推后 ${x.finishShiftDays} 个工作日到 ${showDate(x.newFinish)}${x.breaksDeadline ? '，**破期限**' : c.meetsDeadline ? '' : '，离期限更远'}` : '总完成日不变';
  return `${self}；${x.firstAffected ? `最早波及 ${name(x.firstAffected)}（顺延 ${x.firstAffectedShiftDays} 个工作日）` : '后面没有别的条目'}；${tail}${clash}`;
}

export function renderRoadmap(plan, result) {
  const ch = plan.charter;
  const c = result.computed;
  const byId = new Map(plan.items.map((i) => [i.itemId, i]));
  const tasks = plan.items.filter((i) => i.type === 'task');
  const milestones = plan.items.filter((i) => i.type === 'milestone');
  const who = (t) => [label(plan, t.owner), ...(t.needs || []).map((p) => label(plan, p))].join('＋');
  const out = [`# ${ch.name}｜路线图与任务清单`, '', banner(plan), '', '## 结论', ''];
  out.push(c.meetsDeadline
    ? `- **按期可行**：期限 ${showDate(c.deadline)}，按现有假设最早 ${showDate(c.finish)}做完。`
    : `- **按现在的期限排不进**：期限 ${showDate(c.deadline)}，最早 ${showDate(c.finish)}做完，晚 ${c.lateDays} 个工作日。下面有缩范围、调资源、延期三个方案，要你选。`);
  out.push(`- **下一步**：${c.nextTasks.map((id) => `${who(byId.get(id))}在 ${showDate(c.dates.get(id).end)}前完成「${byId.get(id).name}」（${id}）`).join('；')}。`);
  const tight = !c.criticalItems.length ? '没有，每条都有余量'
    : c.criticalItems.length === tasks.length ? `全部 ${tasks.length} 条任务都没有余量，任何一条晚一天都会推后完成日`
      : c.criticalItems.map((id) => `${id} ${byId.get(id).name}`).join('、');
  out.push(`- **最紧的一环**（一天余量都没有）：${tight}。`);
  const stuck = (x) => [x.blockedItems.length ? `${x.blockedItems.join('、')} 就再也排不上` : '', x.clashesWith.length ? `会撞上已经定死日期的 ${x.clashesWith.join('、')}，得重排` : ''].filter(Boolean).join('；');
  const fragile = c.scenarios.filter((x) => c.meetsDeadline && !x.meetsDeadline);
  if (fragile.length) out.push(`- **按期靠的假设**：${fragile.map((x) => (x.finish ? `${x.label}，就要到 ${showDate(x.finish)}（晚 ${x.lateDays} 个工作日）` : `${x.label}，${stuck(x)}`)).join('；')}。`);
  out.push(`- **日期的可靠程度**：建立在 ${c.unconfirmedAssumptions} 条未确认假设和 ${c.estimatedDurations} 个估计工期上，见说明书。脚本只保证按这些输入没算错、没撞期。`, '');
  out.push('## 里程碑', '', row('编号', '里程碑', '负责人', '前置条件', '关键任务', '交付物', '可检验标准', '交付日', '返修余量', '验收日／验收人', '最晚决策日'), row('---', '---', '---', '---', '---', '---', '---', '---', '---', '---', '---'));
  for (const m of milestones) {
    const d = c.dates.get(m.itemId);
    const info = c.milestoneInfo.get(m.itemId);
    out.push(row(m.itemId, `${m.name}${m.gate ? `〔${GATE_LABEL[m.gate]}〕` : ''}`, label(plan, m.owner), m.preconditions, info.keyTasks.join('、'), m.deliverable,
      m.acceptanceCriteria.map((x, i) => `${i + 1}. ${x}`).join(' '), showDate(d.deliverBy), info.reworkBufferDays ? `${info.reworkBufferDays} 个工作日` : `无（${m.reworkWaiver || '未写理由'}）`,
      `${showDate(d.end)}／${label(plan, m.acceptanceBy)}`, `${info.latestDecisionCapped ? '不早于 ' : ''}${showDate(info.latestDecisionDate)}`));
  }
  out.push('', `最晚决策日：这个里程碑做不做、砍不砍、加不加人，最晚这天要定；再晚就一定推后${c.meetsDeadline ? '到期限之后' : `现在算出的完成日 ${showDate(c.finish)}（期限本身已经排不进）`}。`, '');
  out.push('## 任务清单', '', row('编号', '任务', '类别', '谁（＋参与）', '开始', '结束', '依赖', '余量', '错过一个档期会怎样'), row('---', '---', '---', '---', '---', '---', '---', '---', '---'));
  for (const t of [...tasks].sort((a, b) => (c.dates.get(a.itemId).start < c.dates.get(b.itemId).start ? -1 : c.dates.get(a.itemId).start > c.dates.get(b.itemId).start ? 1 : 0))) {
    const d = c.dates.get(t.itemId);
    const x = c.impact.get(t.itemId);
    out.push(row(t.itemId, `${t.name}${t.gate ? `〔${GATE_LABEL[t.gate]}〕` : ''}`, KIND_LABEL[t.kind || 'work'], who(t), `${showDate(d.start)}${x.waitDays ? `，等档期 ${x.waitDays} 个工作日` : ''}`, showDate(d.end),
      [...depsOf(t).map((dep) => dep.itemId), ...depsOf(byId.get(t.milestoneId)).map((dep) => `${dep.itemId}（里程碑前置）`)].join('、') || '—', x.slackCapped ? `≥${x.slackDays} 天` : `${x.slackDays} 天`, impactText(plan, t.itemId, c)));
  }
  out.push('', '余量：这条任务最多能晚开始几个工作日而不推后' + (c.meetsDeadline ? '期限' : '现在算出的完成日') + '。「错过一个档期」指晚一天开始；负责人不是每天有空的，会直接顺延到他下一个有空的日子。', '');
  if (c.scenarios.length) {
    out.push('## 假设不成立会怎样（脚本按情景重排）', '', row('情景', '对应假设', '完成日', '比现在', '能否按期'), row('---', '---', '---', '---', '---'));
    for (const x of c.scenarios) {
      if (!x.finish) out.push(row(`${x.id} ${x.label}`, x.assumptionId || '—', x.blockedItems.length ? '排不上' : '要重排', '—', `不能：${stuck(x)}`));
      else out.push(row(`${x.id} ${x.label}`, x.assumptionId || '—', showDate(x.finish), x.finishShiftDays ? `${x.finishShiftDays > 0 ? '晚' : '早'} ${Math.abs(x.finishShiftDays)} 个工作日` : '不变', x.meetsDeadline ? '能' : `不能，晚 ${x.lateDays} 个工作日`));
    }
    out.push('');
  }
  if (c.options.length) {
    out.push('## 三个方案（代价由你权衡，脚本只算日期）', '', row('方案', '类型', '完成日', '对照的期限', '能否按期', '最晚哪天要选', '多紧', '留了多少返修余量', '拿掉了什么', '代价'), row('---', '---', '---', '---', '---', '---', '---', '---', '---', '---'));
    for (const o of c.options) {
      out.push(row(`${o.id} ${o.label}${o.recommended ? '（建议）' : ''}`, OPTION_LABEL[o.kind], showDate(o.finish), `${showDate(o.deadline)}${o.extendDays ? `（延 ${o.extendDays} 个工作日）` : ''}`, o.meetsDeadline ? '能' : `不能，晚 ${o.lateDays} 个工作日`, showDate(o.decideBy),
        o.criticalCount ? `${o.criticalCount}／${o.taskCount} 条零余量；其中一条晚一天，最坏到 ${o.worstOneSlipFinish ? showDate(o.worstOneSlipFinish) : '再也排不上'}` : '每条都有余量',
        `${o.reworkBufferDays} 个工作日`, [...o.removedItems, ...o.waivedGates.map((g) => `门槛「${GATE_LABEL[g]}」`)].join('、') || '—', o.cost));
    }
    const notes = c.options.flatMap((o) => o.warnings.filter((w) => !result.warnings.some((x) => x.code === w.code && x.at === w.at && x.msg === w.msg)).map((w) => `${o.id}：${w.msg}（${w.at}）`));
    if (notes.length) out.push('', '选了某个方案才会出现的提醒：', '', list(notes));
    out.push('', '最晚哪天要选：在那天之前，照现在的安排开工不受影响；过了那天，这个方案就来不及换过去。要别人加档期的，还得更早去约。');
    const rec = c.options.find((o) => o.recommended);
    out.push('', rec ? `建议 ${rec.id}：${rec.recommendReason || ''}这只是建议，选哪个由你定。` : '没有标建议方案。', '');
  }
  out.push('## 脚本检查', '', result.errors.length ? list(result.errors.map((e) => `错误 ${e.code}（${e.at}）：${e.msg}`)) : '- 依赖成环、前后倒置、非工作日、对方没档期、同一人同一天超载、里程碑缺标准或返修余量、类型门槛、越权状态：均未发现。');
  if (result.warnings.length) out.push(list(result.warnings.map((w) => `提醒 ${w.code}（${w.at}）：${w.msg}`)));
  out.push('', '## 调整记录', '');
  out.push((plan.changeLog || []).length ? plan.changeLog.map((l) => `- 修订 ${l.revision}（${l.at || '未写时间'}）：${l.reason}${(l.changes || []).length ? `；涉及 ${l.changes.map((x) => x.itemId).join('、')}` : ''}`).join('\n') : '- 修订 1：首版，无调整。');
  return `${out.join('\n')}\n`;
}

export function renderTriage(plan) {
  const ch = plan.charter;
  const tr = plan.triage;
  const kind = ch.classification === 'todo' ? '临时待办' : '现有项目的子任务';
  const out = [`# 分流结论：${kind}，不立项目`, '', `> 本地临时编号 ${plan.plan.localId} · 截至 ${plan.plan.asOf} · ${SOURCE_LABEL[plan.plan.sourceMode]} · 本人决定：无`, ''];
  out.push(`**原话**：${tr.request || '—'}`, '', `**为什么不立项目**：${tr.reason}`, '', `**建议怎么办**：${tr.suggestion}`);
  if (tr.attachTo) out.push('', `**挂到**：项目 ${tr.attachTo.projectId}${tr.attachTo.itemId ? `，条目 ${tr.attachTo.itemId}` : ''}`);
  if (tr.upgradeIf) out.push('', `**什么情况下要升级成项目**：${tr.upgradeIf}`);
  return `${out.join('\n')}\n`;
}

// ---------- 导出交接对象（nmh-handoff/1.0 的 project_plan） ----------
export function toHandoff(plan, result, { runId, baselineState, previousPlan } = {}) {
  const m = plan.plan;
  const ch = plan.charter;
  const c = result.computed;
  const state = baselineState || m.baselineState || 'pending-calibration';
  if (!BASELINE_STATES.includes(state)) throw new Error(`baselineState 只能是 ${BASELINE_STATES.join(' / ')}；正式基线只能由本人在牛马之家确认`);
  const items = plan.items.map((i) => {
    const d = c.dates.get(i.itemId);
    if (i.type === 'milestone') {
      const info = c.milestoneInfo.get(i.itemId);
      return { itemId: i.itemId, type: 'milestone', name: i.name, gate: i.gate || null, owner: i.owner, preconditions: i.preconditions, keyTasks: info.keyTasks, deliverable: i.deliverable,
        acceptanceCriteria: i.acceptanceCriteria, acceptanceBy: i.acceptanceBy, start: d.start, deliverBy: d.deliverBy, due: d.end, commitDate: i.commitDate || null,
        reworkBufferDays: info.reworkBufferDays, reworkWaiver: i.reworkWaiver || null, latestDecisionDate: info.latestDecisionDate, latestDecisionIsLowerBound: info.latestDecisionCapped, dependsOnItems: depsOf(i).map((x) => x.itemId) };
    }
    const x = c.impact.get(i.itemId);
    return { itemId: i.itemId, type: 'task', milestoneId: i.milestoneId, name: i.name, taskKind: i.kind || 'work', gate: i.gate || null, owner: i.owner, needs: i.needs || [],
      durationDays: i.durationDays ?? d.days.length, durationBasis: i.durationBasis || 'estimate', start: d.start, due: d.end, dependsOnItems: depsOf(i).map((x) => x.itemId),
      slackDays: x.slackDays, critical: x.critical, waitDays: x.waitDays,
      ifSlipsOneSlot: { unschedulable: x.unschedulable, blocksItems: x.blockedItems, clashesWith: x.pinnedClash, newDue: x.selfNewEnd, firstAffected: x.firstAffected, firstAffectedShiftDays: x.firstAffectedShiftDays, finishShiftDays: x.finishShiftDays, newFinish: x.newFinish, breaksDeadline: x.breaksDeadline } };
  });
  const first = plan.items.find((i) => i.itemId === c.nextTasks[0]);
  const tz = (String(m.asOf).match(/(Z|[+-]\d{2}:\d{2})$/) || ['+08:00'])[0];
  const o = {
    schemaVersion: 'nmh-handoff/1.0', runId, producer: 'S06', kind: 'project_plan',
    objectId: m.objectId, revision: m.revision, asOf: m.asOf, sourceMode: m.sourceMode, visibility: m.visibility || 'work', projectId: m.projectId,
    dependsOn: m.dependsOn || [], evidenceRefs: m.evidenceRefs || [], gaps: m.gaps || [],
    status: { maturity: 'draft', decision: 'none', execution: 'not-started', acceptance: 'not-submitted', effect: 'n/a' },
    nextAction: `${label(plan, first.owner)}：${first.name}（${first.itemId}）`, owner: first.owner, dueAt: `${c.dates.get(first.itemId).end}T18:00:00${tz}`,
    payload: {
      goal: ch.goal, projectType: ch.projectType, baselineState: state, ownerDecision: 'none',
      planFormat: plan.planFormat, localId: m.localId, projectIdState: m.projectIdState || 'local-temp',
      charter: { name: ch.name, classification: ch.classification, problem: ch.problem, baseline: ch.baseline, owner: ch.owner, stakeholders: ch.stakeholders,
        constraints: ch.constraints, outOfScope: ch.outOfScope, acceptanceEvidence: ch.acceptanceEvidence, gateWaivers: ch.gateWaivers || [] },
      deadline: c.deadline, startOn: c.startOn, finish: c.finish, meetsDeadline: c.meetsDeadline, lateDays: c.lateDays,
      criticalItems: c.criticalItems, nextTasks: c.nextTasks,
      items, assumptions: ch.assumptions, questions: ch.questions || [],
      options: c.options.map(({ warnings, ...rest }) => rest), scenarios: c.scenarios,
      people: (plan.people || []).map((p) => ({ id: p.id, label: p.label, availableWeekdays: p.availableWeekdays || null, onlyDates: p.onlyDates || null,
        extraDates: p.extraDates || [], unavailableDates: p.unavailableDates || [], dailyCapacity: p.dailyCapacity ?? 1 })),
      workCalendar: plan.calendar?.description || '周一至周五为工作日',
      workCalendarRules: { workdays: plan.calendar?.workdays || [1, 2, 3, 4, 5], holidays: plan.calendar?.holidays || [], extraWorkdays: plan.calendar?.extraWorkdays || [] },
      changeLog: plan.changeLog || [],
      checks: { errors: result.errors.length, warnings: result.warnings.map((w) => ({ code: w.code, at: w.at, msg: w.msg })) },
    },
  };
  if (previousPlan) {
    const d = diffPlans(previousPlan, plan);
    o.payload.changeFromPrevious = { previous: { kind: 'project_plan', objectId: previousPlan.plan.objectId, revision: previousPlan.plan.revision }, ...d };
  }
  return o;
}

// ---------- 两个修订的对照 ----------
const AUTHORED_SKIP = new Set(['planStart', 'planEnd']);
export function diffPlans(oldPlan, newPlan) {
  const a = check(oldPlan);
  const b = check(newPlan);
  const errors = [];
  if (a.triage || b.triage) return { errors: [{ code: 'DIFF_INPUT_INVALID', msg: '分流结论（临时待办、现有项目子任务）没有排期，不能做修订对照' }] };
  if (!a.computed || !b.computed) return { errors: [{ code: 'DIFF_INPUT_INVALID', msg: `两份计划都要先过 check：旧 ${a.errors.length} 个错误，新 ${b.errors.length} 个错误。${[...a.errors.map((e) => `旧 ${e.code} ${e.at}`), ...b.errors.map((e) => `新 ${e.code} ${e.at}：${e.msg}`)].slice(0, 5).join('；')}` }] };
  if (oldPlan.plan.localId !== newPlan.plan.localId) errors.push({ code: 'DIFF_DIFFERENT_PLAN', msg: '两份文件的本地临时编号不同，不是同一个计划的两个修订' });
  if (newPlan.plan.revision !== oldPlan.plan.revision + 1) errors.push({ code: 'REVISION_SKIP', msg: `修订号要逐次加一：旧 ${oldPlan.plan.revision}，新 ${newPlan.plan.revision}` });
  const oldById = new Map(oldPlan.items.map((i) => [i.itemId, i]));
  const newById = new Map(newPlan.items.map((i) => [i.itemId, i]));
  const added = newPlan.items.filter((i) => !oldById.has(i.itemId)).map((i) => ({ itemId: i.itemId, name: i.name, type: i.type }));
  const removed = oldPlan.items.filter((i) => !newById.has(i.itemId)).map((i) => ({ itemId: i.itemId, name: i.name, type: i.type }));
  const changed = [];
  for (const [id, n] of newById) {
    const o = oldById.get(id);
    if (!o) continue;
    if (o.type !== n.type) errors.push({ code: 'ID_REUSED', msg: `条目 ${id} 的类型从 ${o.type} 变成 ${n.type}：编号不能挪作他用` });
    for (const k of new Set([...Object.keys(o), ...Object.keys(n)])) {
      if (AUTHORED_SKIP.has(k) && !(o.pinned || n.pinned)) continue;
      if (JSON.stringify(o[k]) !== JSON.stringify(n[k])) changed.push({ itemId: id, field: k, before: o[k] ?? null, after: n[k] ?? null });
    }
  }
  const charterChanges = [];
  for (const k of new Set([...Object.keys(oldPlan.charter), ...Object.keys(newPlan.charter)])) if (JSON.stringify(oldPlan.charter[k]) !== JSON.stringify(newPlan.charter[k])) charterChanges.push({ field: k, before: oldPlan.charter[k] ?? null, after: newPlan.charter[k] ?? null });
  const peopleChanges = [];
  const op = new Map((oldPlan.people || []).map((p) => [p.id, p]));
  const np = new Map((newPlan.people || []).map((p) => [p.id, p]));
  for (const id of new Set([...op.keys(), ...np.keys()])) if (JSON.stringify(op.get(id)) !== JSON.stringify(np.get(id))) peopleChanges.push({ personId: id, before: op.get(id) ?? null, after: np.get(id) ?? null });
  const optionChanges = [];
  const oo = new Map((oldPlan.options || []).map((x) => [x.id, x]));
  const no = new Map((newPlan.options || []).map((x) => [x.id, x]));
  for (const id of new Set([...oo.keys(), ...no.keys()])) if (JSON.stringify(oo.get(id)) !== JSON.stringify(no.get(id))) optionChanges.push({ optionId: id, what: '方案', change: !oo.has(id) ? '新增' : !no.has(id) ? '删除' : '修改' });
  const os = new Map((oldPlan.scenarios || []).map((x) => [x.id, x]));
  const ns = new Map((newPlan.scenarios || []).map((x) => [x.id, x]));
  for (const id of new Set([...os.keys(), ...ns.keys()])) if (JSON.stringify(os.get(id)) !== JSON.stringify(ns.get(id))) optionChanges.push({ optionId: id, what: '情景', change: !os.has(id) ? '新增' : !ns.has(id) ? '删除' : '修改' });
  // 日历和开工日一改，所有日期都跟着动：也算主动改动，要有理由
  const planChanges = [];
  const calKey = (pl) => JSON.stringify({ w: pl.calendar?.workdays || [1, 2, 3, 4, 5], h: [...(pl.calendar?.holidays || [])].sort(), e: [...(pl.calendar?.extraWorkdays || [])].sort() });
  if (calKey(oldPlan) !== calKey(newPlan)) planChanges.push({ field: 'calendar', before: oldPlan.calendar ?? null, after: newPlan.calendar ?? null });
  if (a.computed.startOn !== b.computed.startOn) planChanges.push({ field: 'startOn', before: a.computed.startOn, after: b.computed.startOn });
  const dateShifts = [];
  for (const [id] of newById) {
    if (!oldById.has(id)) continue;
    const x = a.computed.dates.get(id);
    const y = b.computed.dates.get(id);
    if (x.start !== y.start || x.end !== y.end) dateShifts.push({ itemId: id, before: { start: x.start, due: x.end }, after: { start: y.start, due: y.end }, shiftDays: y.end >= x.end ? b.schedule.cal.workdaysBetween(x.end, y.end) : -b.schedule.cal.workdaysBetween(y.end, x.end) });
  }
  const log = (newPlan.changeLog || []).find((l) => l.revision === newPlan.plan.revision) || {};
  const explained = new Set((log.changes || []).filter((x) => typeof x.why === 'string' && x.why.trim()).map((x) => x.itemId)); // 只写编号不写理由不算解释过
  const need = new Set([...added.map((x) => x.itemId), ...removed.map((x) => x.itemId), ...changed.map((x) => x.itemId), ...(charterChanges.length ? ['charter'] : []), ...peopleChanges.map((x) => `people:${x.personId}`), ...(optionChanges.length ? ['options'] : []), ...planChanges.map((x) => x.field)]);
  const unexplained = [...need].filter((id) => !explained.has(id));
  for (const id of unexplained) errors.push({ code: 'CHANGE_UNEXPLAINED', msg: `${id} 改了，但修订 ${newPlan.plan.revision} 的调整记录里没有对应的理由` });
  return {
    from: { localId: oldPlan.plan.localId, revision: oldPlan.plan.revision }, to: { localId: newPlan.plan.localId, revision: newPlan.plan.revision },
    reason: log.reason || null, reasons: log.changes || [],
    itemsAdded: added, itemsRemoved: removed, itemsChanged: changed, charterChanges, peopleChanges, optionChanges, planChanges, dateShifts,
    finish: { before: a.computed.finish, after: b.computed.finish }, deadline: { before: a.computed.deadline, after: b.computed.deadline },
    meetsDeadline: { before: a.computed.meetsDeadline, after: b.computed.meetsDeadline },
    criticalItems: { before: a.computed.criticalItems, after: b.computed.criticalItems },
    errors,
  };
}

export function renderDiff(oldPlan, newPlan, d) {
  const name = (id) => (newPlan.items.find((i) => i.itemId === id) || oldPlan.items.find((i) => i.itemId === id))?.name || '';
  const why = (id) => d.reasons.find((r) => r.itemId === id)?.why || '—';
  const val = (v) => (v === null ? '（无）' : typeof v === 'string' ? v : JSON.stringify(v));
  // 数组字段只说增删改了哪几项，不整段贴
  const short = (x) => (typeof x === 'string' ? x : x?.id ? `${x.id} ${x.text || x.ask || ''}`.trim() : x?.ask || JSON.stringify(x));
  const pair = (before, after) => {
    if (!Array.isArray(before) || !Array.isArray(after)) return [val(before), val(after)];
    const key = (x) => (x && typeof x === 'object' && x.id ? x.id : JSON.stringify(x));
    const b = new Map(before.map((x) => [key(x), x]));
    const a = new Map(after.map((x) => [key(x), x]));
    const gone = [...b.keys()].filter((k) => !a.has(k)).map((k) => short(b.get(k)));
    const came = [...a.keys()].filter((k) => !b.has(k)).map((k) => short(a.get(k)));
    const edited = [...a.keys()].filter((k) => b.has(k) && JSON.stringify(b.get(k)) !== JSON.stringify(a.get(k))).map((k) => short(a.get(k)));
    return [`${before.length} 项${gone.length ? `；去掉：${gone.join('；')}` : ''}`, `${after.length} 项${came.length ? `；新增：${came.join('；')}` : ''}${edited.length ? `；改了：${edited.join('；')}` : ''}`];
  };
  const avail = (p) => (!p ? '（无）' : [p.onlyDates ? `只有 ${p.onlyDates.join('、')}` : p.availableWeekdays ? `每${p.availableWeekdays.map((w) => WEEKDAY_CN[w]).join('、')}` : '工作日都可以',
    p.extraDates?.length ? `另加 ${p.extraDates.join('、')}` : '', p.unavailableDates?.length ? `${p.unavailableDates.join('、')} 不行` : ''].filter(Boolean).join('，'));
  const out = [`# ${newPlan.charter.name}｜变更对照：修订 ${d.from.revision} → ${d.to.revision}`, '', banner(newPlan), '', `**为什么改**：${d.reason || '未写'}`, ''];
  out.push('## 结果变了什么', '', row('', `修订 ${d.from.revision}`, `修订 ${d.to.revision}`), row('---', '---', '---'));
  out.push(row('期限', showDate(d.deadline.before), showDate(d.deadline.after)), row('最早完成日', showDate(d.finish.before), showDate(d.finish.after)), row('能否按期', d.meetsDeadline.before ? '能' : '不能', d.meetsDeadline.after ? '能' : '不能'),
    row('零余量条目', d.criticalItems.before.join('、') || '无', d.criticalItems.after.join('、') || '无'), '');
  out.push('## 主动改的（每条都要有理由）', '', row('对象', '改了什么', '改前', '改后', '理由'), row('---', '---', '---', '---', '---'));
  for (const x of d.itemsAdded) out.push(row(`${x.itemId} ${x.name}`, '新增', '—', x.type === 'milestone' ? '里程碑' : '任务', why(x.itemId)));
  for (const x of d.itemsRemoved) out.push(row(`${x.itemId} ${x.name}`, '删除', x.type === 'milestone' ? '里程碑' : '任务', '—', why(x.itemId)));
  for (const x of d.itemsChanged) out.push(row(`${x.itemId} ${name(x.itemId)}`, x.field, ...pair(x.before, x.after), why(x.itemId)));
  for (const x of d.charterChanges) out.push(row('说明书', x.field, ...pair(x.before, x.after), why('charter')));
  for (const x of d.peopleChanges) out.push(row(`参与人 ${label(newPlan, x.personId)}`, '可用日', avail(x.before), avail(x.after), why(`people:${x.personId}`)));
  for (const x of d.optionChanges) out.push(row(`${x.what} ${x.optionId}`, x.change, '—', '—', why('options')));
  const calText = (cal) => (!cal ? '周一至周五' : [`每${(cal.workdays || [1, 2, 3, 4, 5]).map((w) => WEEKDAY_CN[w]).join('、')}`, cal.holidays?.length ? `放假 ${cal.holidays.join('、')}` : '', cal.extraWorkdays?.length ? `补班 ${cal.extraWorkdays.join('、')}` : ''].filter(Boolean).join('，'));
  for (const x of d.planChanges) out.push(x.field === 'calendar' ? row('工作日历', '工作日和假期', calText(x.before), calText(x.after), why('calendar')) : row('开工日', 'startOn', showDate(x.before), showDate(x.after), why('startOn')));
  if (!d.itemsAdded.length && !d.itemsRemoved.length && !d.itemsChanged.length && !d.charterChanges.length && !d.peopleChanges.length && !d.optionChanges.length && !d.planChanges.length) out.push(row('—', '无', '—', '—', '—'));
  out.push('', '## 连带变化的日期（脚本重排得出，不是谁改的）', '', row('条目', '原起止', '新起止', '顺延'), row('---', '---', '---', '---'));
  for (const x of d.dateShifts) out.push(row(`${x.itemId} ${name(x.itemId)}`, `${showDate(x.before.start)} → ${showDate(x.before.due)}`, `${showDate(x.after.start)} → ${showDate(x.after.due)}`, `${x.shiftDays > 0 ? '+' : ''}${x.shiftDays} 个工作日`));
  if (!d.dateShifts.length) out.push(row('—', '无', '—', '—'));
  if (d.errors.length) out.push('', '## 对照没过', '', list(d.errors.map((e) => `${e.code}：${e.msg}`)));
  return `${out.join('\n')}\n`;
}

// Map 不能直接进 JSON
export function plainComputed(c) {
  return { ...c, dates: Object.fromEntries(c.dates), impact: Object.fromEntries(c.impact), milestoneInfo: Object.fromEntries(c.milestoneInfo) };
}

// ---------- 命令行 ----------
function main(argv) {
  const [cmd, ...rest] = argv;
  const flags = {};
  const files = [];
  for (let i = 0; i < rest.length; i += 1) {
    if (rest[i] === '--json') flags.json = true;
    else if (rest[i].startsWith('--')) { flags[rest[i].slice(2)] = rest[i + 1]; i += 1; } else files.push(rest[i]);
  }
  const load = (f) => {
    let text;
    try { text = readFileSync(resolve(f), 'utf8'); } catch (e) { throw Object.assign(new Error(`读不了 ${f}：${e.code || e.message}`), { exit: 2 }); }
    try { return JSON.parse(text); } catch (e) { throw Object.assign(new Error(`${f} 不是合法的 JSON：${e.message}`), { exit: 2 }); }
  };
  const report = (r) => {
    for (const e of r.errors) console.log(`错误 ${e.code}  ${e.at}  ${e.msg}`);
    for (const w of r.warnings) console.log(`提醒 ${w.code}  ${w.at}  ${w.msg}`);
  };
  const usage = () => { console.error('用法：node plan.mjs check|render|export|diff …（见文件头）'); return 2; };
  if (cmd === 'check' && files.length === 1) {
    const r = check(load(files[0]));
    if (flags.json) { console.log(JSON.stringify({ ok: r.ok, errors: r.errors, warnings: r.warnings, triage: r.triage || false, computed: r.computed ? plainComputed(r.computed) : null }, null, 2)); return r.ok ? 0 : 1; }
    report(r);
    if (r.triage) console.log(r.ok ? `分流结论：${r.classification === 'todo' ? '临时待办' : '现有项目子任务'}，不产出项目计划。` : '分流结论不完整。');
    else if (r.computed) console.log(`${r.ok ? '通过' : '不通过'}：可开工日 ${r.computed.startOn}，最早完成日 ${r.computed.finish}，期限 ${r.computed.deadline}，${r.computed.meetsDeadline ? '排得进' : `排不进（晚 ${r.computed.lateDays} 个工作日）`}；零余量 ${r.computed.criticalItems.length} 条；方案 ${r.computed.options.length} 个。`);
    else console.log('不通过：先改上面的错误，再排期。');
    console.log(`错误 ${r.errors.length}，提醒 ${r.warnings.length}`);
    return r.ok ? 0 : 1;
  }
  if (cmd === 'render' && files.length === 1 && flags['out-dir']) {
    const plan = load(files[0]);
    if (flags['baseline-state'] && plan && typeof plan.plan === 'object' && plan.plan) plan.plan.baselineState = flags['baseline-state']; // 和 export 用同一个状态，人读稿与机读件不打架
    const r = check(plan);
    report(r);
    if (!r.ok) { console.log('有错误，不出稿。'); return 1; }
    const dir = resolve(flags['out-dir']);
    mkdirSync(dir, { recursive: true });
    if (r.triage) { writeFileSync(join(dir, '分流结论.md'), renderTriage(plan)); console.log(`已写 ${join(dir, '分流结论.md')}`); return 0; }
    writeFileSync(join(dir, '项目说明书.md'), renderCharter(plan, r));
    writeFileSync(join(dir, '路线图与任务清单.md'), renderRoadmap(plan, r));
    console.log(`已写 ${join(dir, '项目说明书.md')}、${join(dir, '路线图与任务清单.md')}`);
    return 0;
  }
  if (cmd === 'export' && files.length === 1 && flags.out && flags['run-id']) {
    const plan = load(files[0]);
    const r = check(plan);
    report(r);
    if (r.triage) { console.log('这份输入被判为临时待办或现有项目子任务，不导出 project_plan。'); return 2; }
    if (!r.ok) { console.log('有错误，不导出。'); return 1; }
    for (const f of ['objectId', 'projectId']) if (!ID_RE.test(String(plan.plan[f] || ''))) { console.log(`错误 ID_FORMAT  plan.${f}  导出要有稳定编号`); return 1; }
    let previousPlan;
    if (flags.previous) {
      previousPlan = load(flags.previous);
      const d = diffPlans(previousPlan, plan);
      if (d.errors.length) { for (const e of d.errors) console.log(`错误 ${e.code}  ${e.msg}`); console.log('和上一修订的对照没过，不导出。'); return 1; }
    }
    let o;
    try { o = toHandoff(plan, r, { runId: flags['run-id'], baselineState: flags['baseline-state'], previousPlan }); } catch (e) { console.log(`错误 STATE_FORGED  ${e.message}`); return 1; }
    writeFileSync(resolve(flags.out), `${JSON.stringify(o, null, 2)}\n`);
    console.log(`已写 ${resolve(flags.out)}（${o.kind}:${o.objectId}@${o.revision}，baselineState=${o.payload.baselineState}，decision=none）`);
    return 0;
  }
  if (cmd === 'diff' && files.length === 2) {
    const [a, b] = files.map(load);
    if (flags['baseline-state'] && b && typeof b.plan === 'object' && b.plan) b.plan.baselineState = flags['baseline-state'];
    const d = diffPlans(a, b);
    if (flags.json) console.log(JSON.stringify(d, null, 2));
    if (!d.from) { for (const e of d.errors) console.log(`错误 ${e.code}  ${e.msg}`); return 1; }
    if (flags.out) { writeFileSync(resolve(flags.out), renderDiff(a, b, d)); console.log(`已写 ${resolve(flags.out)}`); }
    if (!flags.json) {
      console.log(`修订 ${d.from.revision} → ${d.to.revision}：新增 ${d.itemsAdded.length}，删除 ${d.itemsRemoved.length}，改字段 ${d.itemsChanged.length}，改说明书 ${d.charterChanges.length}，改参与人 ${d.peopleChanges.length}，改方案或情景 ${d.optionChanges.length}，改日历或开工日 ${d.planChanges.length}，连带改期 ${d.dateShifts.length}；完成日 ${d.finish.before} → ${d.finish.after}。`);
      for (const e of d.errors) console.log(`错误 ${e.code}  ${e.msg}`);
    }
    return d.errors.length ? 1 : 0;
  }
  return usage();
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try { process.exitCode = main(process.argv.slice(2)); } catch (e) {
    // 文件读不了、JSON 写坏、输出目录不存在：给一行人话，不甩堆栈
    const io = !e.exit && typeof e.code === 'string' && /^E[A-Z]+$/.test(e.code); // 系统调用错误：输出写不进去
    console.log(`错误 ${e.exit ? 'INPUT_UNREADABLE' : io ? 'OUTPUT_UNWRITABLE' : 'INTERNAL'}  -  ${e.message}`);
    process.exitCode = e.exit || (io ? 2 : 1);
  }
}
