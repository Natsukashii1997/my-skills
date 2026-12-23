// 2.2.0 独立审查（2026-12-23）指出的问题，每条一组回归。全部用合成数据。
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, symlinkSync, existsSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { checkSnapshot, renderSnapshot } from '../scripts/snapshot-check.mjs';
import { findAmount } from '../scripts/amount.mjs';
import { buildInputs, renderInputs, allowedGradeFromInputs, loadCards, parseDay, renderCards } from '../scripts/inputs-check.mjs';
import { baselineFile } from '../scripts/product-context.mjs';
import { buildHandoff, checkOpportunity, DROPPED_METRIC } from '../scripts/handoff.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const V22 = join(ROOT, 'evals/fixtures/v22');
const ch = (channel, inquiries, mature, converted) => ({ channel, inquiries, mature, converted });
const snap = periods => ({ kind: 'business_snapshot', objectId: 'DEMO-S', revision: 1, asOf: '2026-11-25T18:00:00+08:00', sourceMode: 'demo', payload: { metricDefinition: '转正÷已成熟', periods } });
const verdicts = (base, cur) => { const r = checkSnapshot(snap([base, cur])); return { r, c: r.comparisons[0], yes: r.comparisons[0].verdicts.filter(v => v.allow).map(v => v.text).join('\n'), no: r.comparisons[0].verdicts.filter(v => !v.allow).map(v => v.text).join('\n') }; };

test('B2 渠道一升一降抵消：不许说各渠道没变，要点名哪个渠道变了', () => {
  // 咨询池 30%→40%，转介 60%→33.3%，渠道内合计恰好为零
  const { c, yes, no } = verdicts({ period: '去年同学业窗口', channels: [ch('咨询池', 100, 80, 24), ch('主动转介', 100, 80, 48)] }, { period: '本期', channels: [ch('咨询池', 200, 160, 64), ch('主动转介', 75, 60, 20)] });
  assert.ok(Math.abs(c.decomposition.within) < 0.005);
  assert.doesNotMatch(yes, /各渠道内部转化率基本没变/);
  assert.match(yes, /主动转介 60\.00% → 33\.33%/);
  assert.match(no, /不能说「各渠道转化率没变」/);
  assert.match(no, /各渠道方向不一致/);
  assert.doesNotMatch(no, /同一渠道里的转化率没有变/);
});

test('B2 结构和渠道内互相抵消：合计没变也要写明是抵消出来的', () => {
  const { yes, no } = verdicts({ period: '去年同学业窗口', channels: [ch('咨询池', 100, 80, 24), ch('主动转介', 100, 80, 48)] }, { period: '本期', channels: [ch('咨询池', 50, 40, 8), ch('主动转介', 150, 120, 64)] });
  assert.match(yes, /这是抵消出来的/);
  assert.match(yes, /咨询池 30\.00% → 20\.00%/);
  assert.match(no, /不能说「转化没有变化」/);
});

test('I7 M3 M4 快照：同一学业阶段标签和阶段矛盾不可比；缺咨询数、单边口径版本只作参考；空渠道报错', () => {
  const A = [ch('咨询池', 100, 80, 24)];
  assert.equal(verdicts({ period: '去年同一学业阶段', stage: '考后', channels: A }, { period: '本期', stage: '考前', channels: A }).c.level, 'not-comparable');
  assert.equal(verdicts({ period: '去年同一学业阶段', metricVersion: 'v1', channels: A }, { period: '本期', channels: A }).c.level, 'reference-only');
  const miss = verdicts({ period: '去年同一学业阶段', channels: A }, { period: '本期', channels: [ch('咨询池', null, 10, 3)] });
  assert.equal(miss.c.level, 'reference-only');
  const flags = miss.r.periods[1].flags.map(f => f.code);
  for (const k of ['MISSING_INQUIRIES', 'SMALL_N', 'MATURITY_UNKNOWN']) assert.ok(flags.includes(k), k);
  assert.match(miss.r.periods[1].flags[0].text, /转化率照算/);
  assert.match(checkSnapshot(snap([{ period: '本期', channels: [] }])).errors.join(), /没有任何渠道数据/);
});

test('两个基期数字完全相同：只当一份证据，并记进缺口', () => {
  const A = [ch('咨询池', 100, 80, 24), ch('主动转介', 100, 80, 48)], cur = { period: '本期', channels: [ch('咨询池', 200, 160, 48), ch('主动转介', 75, 60, 36)] };
  const dup = snap([{ period: '去年同月', channels: A }, { period: '去年同一学业阶段', channels: [A[1], A[0]] }, cur]);
  assert.match(checkSnapshot(dup).notes.join(), /只当一份证据/);
  assert.match(renderSnapshot(checkSnapshot(dup)), /目标月自己的差距写「不知道」/);
  assert.ok(full({ snapshot: f(dup) }).gaps.some(g => /只当一份证据/.test(g.what)));
  assert.deepEqual(checkSnapshot(snap([{ period: '去年同月', channels: [ch('咨询池', 100, 80, 25)] }, { period: '去年同一学业阶段', channels: [ch('咨询池', 100, 80, 24)] }, cur])).notes, []);
});

test('原声时间窗晚于截至日：标出来请来源说明，不当采集时段', () => {
  const v = load('voice-observation.json'), win = window => full({ voice: [f({ ...v, payload: { ...v.payload, window } })] }).gaps.some(g => /时间窗从/.test(g.what));
  assert.equal(win({ from: '2026-12-01', to: '2027-01-10' }), true);
  assert.equal(win({ from: '2026-11-01', to: '2026-11-25' }), false);
  assert.equal(win(undefined), false);
});

test('渠道主次：低转化渠道翻倍是大头，不把占比被挤小的渠道说成主因；加总仍等于总变化', () => {
  // 独立手算：只变咨询池 (48+48)/(160+80)−45% = −5.00；只变主动转介 (24+36)/(80+60)−45% = −2.14
  const { c, yes } = verdicts({ period: '去年同学业窗口', channels: [ch('咨询池', 100, 80, 24), ch('主动转介', 100, 80, 48)] }, { period: '本期', channels: [ch('咨询池', 200, 160, 48), ch('主动转介', 75, 60, 36)] });
  const d = c.decomposition;
  assert.deepEqual(d.solo.map(x => [x.channel, Number((x.effect * 100).toFixed(2))]), [['咨询池', -5], ['主动转介', -2.14]]);
  assert.ok(d.rows.every(x => x.mix < 0), '两个渠道的结构贡献都该是拖累，不能一正一负');
  assert.ok(Math.abs(d.mix + d.within + d.residual - d.total) < 1e-5);
  assert.match(yes, /咨询池（已成熟 80 → 160 人）-5\.00 个百分点；主动转介（已成熟 80 → 60 人）-2\.14/);
  // 渠道新增：基期没有的渠道也算得出影响
  const n = verdicts({ period: '去年同学业窗口', channels: [ch('甲', 100, 80, 40)] }, { period: '本期', channels: [ch('甲', 100, 80, 40), ch('新', 100, 80, 8)] }).c.decomposition;
  assert.equal(Number((n.solo[0].effect * 100).toFixed(2)), -20);
  // 新增渠道进结构变化：新渠道占比 50% ×（10% − 50%）= −20
  assert.ok(Math.abs(n.mix + 0.2) < 1e-6 && Math.abs(n.churn + 0.2) < 1e-6 && n.residual === 0);
});

test('等级原因一次说全；排除的销售发言和占位的产品卡要露出来', () => {
  const x = full({ cards: undefined, snapshot: undefined });
  assert.equal(x.grade.grade, '研究假设版');
  assert.deepEqual(x.grade.why, ['没有产品卡']);
  assert.ok(x.grade.next.some(n => /没有经营快照/.test(n)));
  assert.match(renderInputs(x), /要到可执行策略版还得补：.*没有经营快照/);
  assert.match(renderInputs(full({ voice: [f(load('voice-observation.json'))] })), /已排除：销售发言/);
  assert.ok(full({ cards: f([card('2026-11-20', { 服务说明: '（占位）一对一' })]) }).gaps.some(g => /占位或待补，或者没有内容：甲/.test(g.what)));
  assert.ok(!full({ cards: f([card('2026-11-20', { 服务说明: '一对一' })]) }).gaps.some(g => /占位或待补/.test(g.what)));
});

test('R1 R2 渠道新增、消失、缺数：结论文字和数字一致，缺数不当 0 人', () => {
  const P = '去年同学业窗口', a = ch('甲', 100, 100, 20), run2 = (x, y, base = P) => verdicts({ period: base, channels: x }, { period: '本期', channels: y });
  // 新增：甲不变，新渠道 100/60 → 汇总 20% 变 40%，全是结构，不是渠道内部
  let r = run2([a], [a, ch('乙', 100, 100, 60)]);
  assert.match(r.yes, /主要来自渠道结构变化（\+20\.00 个百分点，其中渠道增减 \+20\.00 个百分点）/);
  assert.doesNotMatch(r.yes, /主要来自渠道内部/);
  assert.match(r.no, /只在本期有：乙/);
  // 消失：和新增对称，20 个点都在结构里
  r = run2([a, ch('乙', 100, 100, 60)], [a]);
  assert.match(r.yes, /主要来自渠道结构变化（-20\.00/);
  // 汇总跌、渠道内升：不能说跌是渠道内部造成的。甲 20%→30%，新渠道 300/15；汇总 20%→11.25%
  r = run2([a], [ch('甲', 100, 100, 30), ch('乙', 300, 300, 15)]);
  assert.match(r.yes, /汇总成熟转化率 -8\.75 个百分点：结构变化 -11\.25 个百分点，其中渠道增减 -11\.25 个百分点，渠道内变化 \+2\.50/);
  assert.doesNotMatch(r.yes, /主要来自渠道内部/);
  assert.match(r.yes, /影响从大到小：乙/);
  assert.doesNotMatch(r.yes, /影响从大到小：.*甲（/, '和总变化反方向的渠道不排进主因');
  // 缺数：两期都剔掉，甲没变就是没变，不许拿乙解释
  r = run2([a, ch('乙', 100, 100, 60)], [a, ch('乙', 100, null, null)]);
  assert.equal(r.c.decomposition.total, 0);
  assert.deepEqual(r.c.decomposition.excluded, ['乙']);
  assert.match(r.no, /不能用「乙」解释汇总变化/);
  assert.doesNotMatch(r.yes, /影响从大到小/);
  // 整月对截至同日：不排主次
  r = run2([ch('甲', 100, 80, 24), ch('乙', 100, 80, 48)], [ch('甲', 200, 160, 48), ch('乙', 75, 60, 36)], '上月完整');
  assert.doesNotMatch(r.yes, /影响从大到小/);
  assert.match(r.no, /不拿这组比较排渠道主次/);
});

test('A1 A2 A3 还没成熟的渠道、渠道改名、空产品卡，都不许得出错误结论', () => {
  const P = '去年同学业窗口', cmp = (x, y) => verdicts({ period: P, channels: x }, { period: '本期', channels: y }), a = ch('甲', 100, 100, 20);
  // A1：乙本期 80 个咨询、0 人成熟：剔掉，不排主因；这一期成熟比例 100/180，标未成熟
  let r = cmp([a, ch('乙', 100, 100, 60)], [a, ch('乙', 80, 0, 0)]);
  assert.equal(r.c.decomposition.total, 0);
  assert.deepEqual(r.c.decomposition.unripe, ['乙']);
  assert.doesNotMatch(r.yes, /影响从大到小/);
  assert.match(r.no, /不能用「乙」解释汇总变化/);
  assert.ok(r.c.caution.some(x => /未成熟/.test(x)));
  // 咨询和成熟都是 0：渠道真没人，按 0 人算
  r = cmp([a, ch('乙', 100, 100, 60)], [a, ch('乙', 0, 0, 0)]);
  assert.equal(Number((r.c.decomposition.total * 100).toFixed(2)), -20);
  // A2：乙换成数字一样的丙，跌的是甲：不许把乙排第一
  r = cmp([ch('甲', 200, 200, 40), ch('乙', 100, 100, 50)], [ch('甲', 200, 200, 30), ch('丙', 100, 100, 50)]);
  assert.match(r.yes, /主要来自渠道内部转化率变化（-3\.33/);
  assert.doesNotMatch(r.yes, /影响从大到小/);
  assert.match(r.no, /核对前不排渠道主次/);
  // A3：从产品卡一路判到等级（真实数据）
  const grade = rec => { const x = full({ cards: f({ records: [{ 标准简称: '灵活学Lite', 核对状态: '已核对', 核对日期: '2026-11-20', ...rec }] }) }); return allowedGradeFromInputs({ ...x, sourceMode: 'historical' }, { mainSkus: ['灵活学Lite'] }).why.join(); };
  for (const v of ['起购：待补课时数', '待补报名截止日', '待定', '待确认', '暂无', 'TODO', '起购 10 课时，单价 ¥100（占位）']) assert.match(grade({ 服务说明: v }), /栏里还是占位：灵活学Lite/, v);
  assert.match(grade({}), /栏里还是占位/, '除名称外没有内容');
  for (const v of ['一对一线上', '适合等待补考成绩的学生', '待补考学生可报', '期待补课的学生优先', '暂无地区限制']) assert.doesNotMatch(grade({ 服务说明: v }), /还是占位/, v);
});

test('复核次要项：金额、排除项形状、占位词、供给写法', () => {
  for (const s of ['便宜两千块', '优惠二百', '抵扣 500', '代金券 200', 'A$500', '全线降 20%', '每节 45', '每课时 120']) assert.ok(findAmount(s), `该拦：${s}`);
  for (const s of ['优惠 2026', '减 2026 届', 'sheet!$A$3', '试做组没升，降 20% 以上就停', '抵扣 1 节', '两三块内容', '每节 45 分钟', '每小时 10 人']) assert.equal(findAmount(s), null, `不该拦：${s}`);
  const v = load('voice-observation.json'); v.payload.excluded = ['顾问转述', { ref: 'm9' }];
  assert.match(renderInputs(full({ voice: [f(v)] })), /已排除：顾问转述；m9/);
  v.payload.excluded = '销售发言';
  assert.match(renderInputs(full({ voice: [f(v)] })), /已排除：销售发言/);
  assert.ok(!full({ cards: f([card('2026-11-20', { 服务说明: '适合等待补考成绩的学生' })]) }).gaps.some(g => /占位或待补/.test(g.what)));
  const g = (supply, extra = {}) => allowedGradeFromInputs({ ...full({}), supply: { present: true, unknown: [], ...supply }, ...extra }, { mainSkus: ['灵活学Lite'] }).why.join();
  for (const items of [[{ sku: ['灵活学Lite'] }], [{ sku: '安心学Max、灵活学Lite' }], [{ scope: '所有产品' }]]) assert.doesNotMatch(g({ items }), /没有主推 SKU 的记录/);
  assert.match(g({}), /没有主推 SKU 的记录/, '旧 inputs.json 没有 items 也不崩');
  // 真实数据里占位卡不能撑起主推，演示数据照用
  const cards = { ...full({}).cards, hollow: ['灵活学Lite'] };
  assert.match(g({ items: [{ scope: '全部产品' }] }, { cards, sourceMode: 'historical' }), /栏里还是占位：灵活学Lite/);
  assert.doesNotMatch(g({ items: [{ scope: '全部产品' }] }, { cards, sourceMode: 'demo' }), /还是占位/);
});

test('同一对象给两次只计一份，和键的顺序无关；内容真不同要报错', () => {
  const v = load('voice-observation.json'), flip = o => Array.isArray(o) ? o.map(flip) : o && typeof o === 'object' ? Object.fromEntries(Object.entries(o).reverse().map(([k, x]) => [k, flip(x)])) : o;
  const same = full({ voice: [f(v), f(flip(v))] });
  assert.equal(same.voice.count, 1);
  assert.deepEqual(same.errors, []);
  const other = structuredClone(v); other.payload.uniqueCustomers += 1;
  assert.match(full({ voice: [f(v), f(other)] }).errors.join(), /出现两份而且内容不同/);
});

test('供给里没提到主推就降级；问卷条目不显示成人数', () => {
  const e13 = full({ voice: [f(load('voice-e13.json'))], cards: f(load('cards-e13.json')), supply: f(load('supply-e13.json')) });
  assert.match(allowedGradeFromInputs(e13, { mainSkus: ['灵活学Lite'] }).why.join(), /供给约束里没有主推 SKU 的记录：灵活学Lite/);
  assert.ok(!/没有主推 SKU 的记录/.test(allowedGradeFromInputs(e13, { mainSkus: ['安心学Max'] }).why.join()));
  assert.ok(!/没有主推 SKU 的记录/.test(allowedGradeFromInputs(full({}), { mainSkus: ['灵活学Lite'] }).why.join()), '范围写「全部产品」的算都有记录');
  const md = renderInputs(e13);
  assert.match(md, /DEMO-OBS-E13-2.*支持证据 1 条，反例 1 条（条数少于客户数/);
  assert.doesNotMatch(md, /DEMO-OBS-E13-1.*条数少于客户数/);
});

// ---------- 输入核对 ----------
const f = (data, name = 'x.json') => ({ file: `/tmp/${name}`, sha: 'abc', data });
const load = n => JSON.parse(readFileSync(join(V22, n), 'utf8'));
const full = (over = {}) => buildInputs({ month: '2026-12', cycleId: 'c', cutoff: '2026-11-26T00:00:00+08:00', facts: f({ inputFingerprint: 'fp', generatedAt: '2026-11-25T18:00:00+08:00' }),
  voice: [f(load('voice-e12.json'))], snapshot: f(load('snapshot-e12.json')), cards: f(load('cards-all-verified.json')), supply: f(load('supply-known.json')), baseline: f(load('baseline-2026-12.json')), ...over }).inputs;
const card = (d, extra = {}) => ({ 标准简称: '甲', 核对状态: '已核对', ...(d === undefined ? {} : { 核对日期: d }), ...extra });

test('I2 核对日期：斜杠、时间戳都认；没写或认不出的，历史回放要靠导出时间证明', () => {
  assert.equal(parseDay('2026/12/3'), '2026-12-03');
  assert.equal(parseDay('2026年12月3日'), '2026-12-03');
  assert.equal(parseDay(Date.parse('2026-12-03T00:00:00+08:00')), '2026-12-03');
  assert.equal(parseDay('上周'), null);
  const v = (d, over = {}, top = {}) => full({ cards: f({ ...top, records: [card(d)] }), ...over }).cards.verified.length;
  assert.equal(v('2026/12/30'), 0);
  assert.equal(v(Date.parse('2026-12-30T00:00:00+08:00')), 0);
  assert.equal(v('2026/11/20'), 1);
  for (const d of [undefined, '上周']) {
    assert.equal(v(d), 0);
    assert.equal(v(d, { mode: 'live' }), 1);
    assert.equal(v(d, {}, { asOf: '2026-11-24T10:00:00+08:00' }), 1);
  }
});

test('I3 现取的活动基线：实时生成照用；历史回放不能代表截点当时，不用，也不让人再取一次', () => {
  const now = f({ month: '2026-12', fetchedAt: '2026-12-23T11:00:00.000Z' });
  assert.equal(full({ baseline: now, mode: 'live' }).baseline.isTargetMonth, true);
  const x = full({ baseline: now });
  assert.equal(x.baseline.present, false);
  assert.match(x.items.find(i => i.slot === 'baseline').reason, /不能代表截点当时/);
  assert.match(x.gaps.find(g => /活动基线/.test(g.what)).minimalFix, /现在再取一次没有用/);
  assert.equal(full({ baseline: f({ month: '2026-12', fetchedAt: '昨天' }) }).baseline.present, false);
  const written = baselineFile({ month: '2026-12', targetMonth: '2026-12' }); // product-context.mjs 写的就是这个
  assert.equal('asOf' in written, false);
  assert.equal(full({ baseline: f(written), mode: 'live' }).baseline.present, true);
  assert.equal(full({ baseline: f(written), cutoff: '2020-01-01T00:00:00+08:00' }).baseline.present, false);
});

test('I4 M2 M6 M7 输入：缺时间线报错；空供给不算有来源；同一份只计一次；协议对象缺截至时间报错', () => {
  assert.match(full({ facts: undefined }).errors.join(), /没有时间线底稿/);
  for (const s of [{}, { source: '教务', items: [] }, { items: [{ sku: '甲', slots: 3 }] }]) assert.equal(full({ supply: f(s) }).supply.present, false);
  const one = full(), two = full({ voice: [f(load('voice-e12.json')), f(load('voice-e12.json'))] });
  assert.equal(two.voice.count, one.voice.count);
  assert.deepEqual(two.dependsOn, one.dependsOn);
  const v = load('voice-observation.json'); delete v.asOf;
  const x = full({ voice: [f(v)] });
  assert.match(x.errors.join(), /没写：判断不了是否晚于截点/);
  assert.equal(x.voice.used, false);
  assert.match(full({ voice: [f({ ...load('voice-observation.json'), asOf: '2026-11-25T18:00:00' })] }).errors.join(), /不是带时区/);
});

test('M1 产品卡：核心价值、用户评价、性价比不当价格栏；价格栏和写了金额的内容不带出', () => {
  const c = loadCards([card('2026-11-20', { 核心价值: '讲透错题', 用户评价摘要: '老师耐心', 性价比说明: '按需排课', 正价: 1, 活动价: 2, 单价: 3, 服务说明: '每节 £45' })]);
  assert.deepEqual(Object.keys(c.verified[0].fields).filter(k => /价/.test(k)).sort(), ['性价比说明', '核心价值', '用户评价摘要'].sort());
  assert.doesNotMatch(renderCards(c), /£45/);
  assert.match(renderCards(c), /写了金额或具体优惠，没有带出/);
});

test('同一客户既支持又相反只计一人，不误报超过去重客户数', () => {
  const v = load('voice-observation.json');
  v.payload = { ...v.payload, uniqueCustomers: 2, supportEvidence: [{ personId: 'a' }, { personId: 'b' }], counterEvidence: [{ personId: 'a' }] };
  assert.deepEqual(full({ voice: [f(v)] }).errors, []);
});

// ---------- 交接 ----------
const OPP = (over = {}) => ({
  opportunityId: 'DEMO-OPP-2026-12-01', name: '先确认能否匹配', disposition: 'candidate', audience: '已咨询未成交', node: '考前', window: { from: '2026-12-01', to: '2026-12-10' }, observedChange: '咨询增加', keyNeed: '先知道能不能排上', barrier: '匹配不确定',
  supportEvidence: [{ ref: 'a' }], counterEvidence: [{ ref: 'b' }], alternativeExplanations: [{ explanation: 'x', wouldSee: 'y', status: 'z' }, { explanation: 'x2', wouldSee: 'y', status: 'z' }],
  pushSku: [], pushSkuPending: '待供给核实', notPushSku: [], priorityReason: '体量大', tradeoff: '占人手', constraints: ['不承诺时效'], ownerRole: '销售', metric: '补齐率', metricDetail: { indicators: ['补齐率'], comparison: '去年同一学业阶段', readAt: '2026-12-20' },
  reviewAt: '2026-12-20', falsifiers: ['补齐率上去转化不动'], confidence: '〔待验证假设〕', forPromotion: { direction: '维持原价' }, forCampaign: { behaviorGoal: '回复课程代码' }, evidenceRefs: [], gaps: [{ what: '没分母' }], ...over });
// 照 opportunity.md 字段表写的最小放弃项：不带 metric、metricDetail、constraints、falsifiers、forPromotion、forCampaign
const DROP = () => { const { metric, metricDetail, constraints, falsifiers, forPromotion, forCampaign, pushSkuPending, ...o } = OPP({ opportunityId: 'DEMO-OPP-2026-12-02', name: '全渠道降价', disposition: 'dropped', dropReason: '下降是结构变化，不是卡价格' }); return o; };
const DOC = (over = {}) => ({ runId: 'S02-T', asOf: '2026-11-25T18:00:00+08:00', report: { objectId: 'DEMO-RPT-2026-12', partial: true, reportLevel: '条件性策略版', chapterOne: { target: 'a', keyChange: 'b', why: 'c', giveUp: 'd', resources: 'e', falsifiers: ['f'] } }, opportunities: [OPP(), DROP()], ...over });
const errs = (d, inputs = full()) => buildHandoff(d, { inputs }).errors.join('\n');

test('B1 最小写法的放弃项也带齐协议九个必有字段', () => {
  const r = buildHandoff(DOC(), { inputs: full() });
  assert.equal(r.ok, true, r.errors.join('\n'));
  const opps = r.handoff.objects.filter(o => o.kind === 'strategy_opportunity');
  assert.equal(opps.length, 2);
  for (const o of opps) for (const k of ['audience', 'window', 'barrier', 'supportEvidence', 'counterEvidence', 'alternativeExplanations', 'pushSku', 'metric', 'reviewAt']) assert.ok(o.payload[k] !== undefined, `${o.objectId} ${k}`);
  assert.equal(opps[1].payload.metric, DROPPED_METRIC);
  assert.equal(opps[0].payload.metric, '补齐率');
});

test('I5 N1 N2 金额：带数字的价格、折扣、赠送量要拦；光提机制名字、日期、次数、人数不拦', () => {
  const hit = (k, v) => checkOpportunity(OPP({ [k]: v }), { inputs: full() }).some(e => /写了金额/.test(e));
  for (const t of ['免费送 3 节课', '买 10 送 2', '每课时 £45', '到手价 500 块', '直降 300', '首单优惠 20%', 'RMB 3000 以内', '3000 RMB 以内', '4000 人民币封顶', '每课时 45 镑', 'AUD 60 一节', '三千元以内', '便宜 300', '减 300', '2999 起', '定价 2999', '一口价 3999', '降 20%', '价格降 10%', '100 刀', '送一小时', '全线 8 折', '八五折', '半价', '赠 2 课时', '满 1000 减 100', '总价 4000 元', '¥4000'])
    assert.ok(hit('forPromotion', { direction: t }), `漏拦：${t}`);
  for (const t of ['2027 元旦后返校', '2026元旦', '2027 元月初开学', '转化率降 10% 就停', '8 折页', '维持原价方向', '企微推送 3 次提醒', '发送 2 次课表确认', '现行优惠 12 月底到期后不续', '不做立减', '候选机制：赠课类优先于直接降价（数量交试算）', '对到手价敏感，但更卡匹配时效', '想先知道满减规则是否适用', '折扣 3 类人群', '周五折返', '分成 12 块内容', '不做半价', '加减 20 人', '2026 起', '减少 30 个无效动作', '优惠 3 天后到期'])
    for (const k of ['node', 'barrier']) assert.ok(!hit(k, t), `误拦：${t}`);
  assert.ok(!hit('forPromotion', { direction: '候选机制：赠课类优先', questions: ['现行新签赠课要不要动'] }));
  assert.ok(hit('tradeoff', '全线 8 折，立减 ¥500'));
  // 证据备注会带出内部报价，要扫；禁区要能写「不许 8 折」，不扫
  assert.ok(hit('supportEvidence', [{ ref: 'a', note: '报价 ¥4000 后流失' }]));
  assert.ok(!hit('forPromotion', { direction: '维持原价', doNot: ['不许 8 折'] }));
  const c1 = DOC(); c1.report.chapterOne = { ...c1.report.chapterOne, why: '全线 8 折，立减 ¥500' };
  assert.match(errs(c1), /report\.chapterOne\.why 写了金额/);
});

test('N3 产品卡里的折扣和赠课数量不带出，「分成 12 块内容」照常带出', () => {
  const v = loadCards([card('2026-11-20', { 服务说明: '续费 8 折，另送 2 课时', 交付: '分成 12 块内容' })]).verified[0].fields;
  assert.match(v.服务说明, /没有带出/);
  assert.equal(v.交付, '分成 12 块内容');
});

test('N4 小渠道波动、汇总没动：不说成抵消', () => {
  const { yes, no } = verdicts({ period: '去年同学业窗口', channels: [ch('大', 1000, 800, 320), ch('小', 40, 31, 10)] }, { period: '本期', channels: [ch('大', 1000, 800, 320), ch('小', 40, 31, 12)] });
  assert.doesNotMatch(yes + no, /抵消|不能说「转化没有变化」/);
  assert.match(yes, /个别渠道有变化.*小 32\.26% → 38\.71%/);
  assert.match(checkSnapshot(snap([null, { period: '本期', channels: [null] }])).errors.join(), /不是对象的项/);
});

test('周期编号跟上游走：没给就取上游的；对不上写进缺口', () => {
  const up = load('snapshot-e12.json').cycleId;
  assert.equal(full({ cycleId: undefined }).cycleId, up);
  assert.ok(!full({ cycleId: undefined }).gaps.some(g => /周期编号/.test(g.what)));
  assert.ok(full({ cycleId: 'other' }).gaps.some(g => /周期编号对不上/.test(g.what)));
});

test('I6 交接：编号月份、报告编号、样稿的主推未核对都要拦；异常形状给人话报错', () => {
  assert.match(errs(DOC({ opportunities: [OPP({ opportunityId: 'DEMO-OPP-2026-11-01' }), DROP()] })), /编号里的月份不是本期/);
  assert.match(errs(DOC({ report: { ...DOC().report, objectId: '2026-12 月度报告' } })), /不能用标题/);
  assert.match(errs(DOC({ report: { ...DOC().report, objectId: 'RPT-2026-12' } })), /要以 DEMO- 开头/);
  const lv = { report: { ...DOC().report, reportLevel: '可执行策略版' } };
  assert.equal(full().grade.grade, '可执行策略版');
  assert.match(errs(DOC({ ...lv, opportunities: [OPP({ pushSku: ['没核对的'], skuState: 'needs-card-verification' }), DROP()] })), /带上主推后只够「条件性策略版」/);
  assert.equal(errs(DOC({ ...lv, opportunities: [OPP({ pushSku: [full().cards.verified[0]] }), DROP()] })), '');
  assert.match(errs(DOC({ opportunities: [null, OPP(), DROP()] })), /有一项不是对象/);
  assert.match(errs(DOC({ asOf: 20261125 })), /带时区/);
  assert.match(errs(DOC(), {}), /不是 inputs-check\.mjs 产出/);
  assert.match(errs(DOC(), full({ facts: undefined })), /做不下去：没有时间线底稿/);
});

// ---------- 命令行：退出码和落盘 ----------
const dir = mkdtempSync(join(tmpdir(), 'mus-'));
test.after(() => rmSync(dir, { recursive: true, force: true }));
const run = (script, args, root = ROOT) => spawnSync(process.execPath, [join(root, 'scripts', script), ...args], { encoding: 'utf8', cwd: dir });
const put = (n, d) => { const p = join(dir, n); writeFileSync(p, typeof d === 'string' ? d : JSON.stringify(d)); return p; };
const BASE = ['--month', '2026-12', '--cutoff', '2026-11-26T00:00:00+08:00'];

test('命令行：从核对输入到交接走一遍，退出码和文件都对', () => {
  const out = join(dir, 'o1');
  const a = run('inputs-check.mjs', [...BASE, '--out-dir', out, '--facts', put('facts.json', { inputFingerprint: 'fp' }), '--voice', join(V22, 'voice-e12.json'), '--snapshot', join(V22, 'snapshot-e12.json'), '--cards', join(V22, 'cards-all-verified.json'), '--supply', join(V22, 'supply-known.json'), '--baseline', join(V22, 'baseline-2026-12.json')]);
  assert.equal(a.status, 0, a.stderr + a.stdout);
  for (const n of ['inputs.json', 'inputs.md', 'product-cards.md', 'snapshot.md', 'snapshot-calc.json']) assert.ok(existsSync(join(out, n)), n);
  const hand = join(dir, 'handoff.json');
  const b = run('handoff.mjs', [put('opp.json', DOC()), '--inputs', join(out, 'inputs.json'), '--out', hand]);
  assert.equal(b.status, 0, b.stdout);
  assert.equal(JSON.parse(readFileSync(hand, 'utf8')).objects.length, 3);
  const bad = join(dir, 'bad.json');
  assert.equal(run('handoff.mjs', [put('opp2.json', DOC({ opportunities: [OPP()] })), '--inputs', join(out, 'inputs.json'), '--out', bad]).status, 2);
  assert.equal(existsSync(bad), false);
});

test('命令行：缺时间线退出 2；参数没值退出 1；文件内容不对给人话，不甩堆栈', () => {
  const c = run('inputs-check.mjs', [...BASE, '--out-dir', join(dir, 'o2')]);
  assert.equal(c.status, 2);
  const d = run('inputs-check.mjs', [...BASE, '--out-dir', join(dir, 'o3'), '--voice']);
  assert.equal(d.status, 1); assert.match(d.stderr, /--voice 后面没有写值/);
  const e = run('inputs-check.mjs', [...BASE, '--out-dir', join(dir, 'o4'), '--facts', put('f.json', {}), '--voice', put('null.json', 'null'), '--cards', put('n2.json', 'null'), '--snapshot', put('n3.json', 'null')]);
  assert.equal(e.status, 2);
  assert.match(e.stderr, /不是对象或数组/);
  assert.doesNotMatch(e.stderr + e.stdout, /Cannot read|at file:/);
  const h = run('report-check.mjs', [put('r2.md', '# x\n'), '--inputs', put('half.json', { grade: {}, cards: {}, voice: {} })]);
  assert.equal(h.status, 1); assert.doesNotMatch(h.stderr, /at file:/);
  const g = run('report-check.mjs', [put('r.md', '# x\n'), '--inputs', put('empty.json', {})]);
  assert.equal(g.status, 1); assert.match(g.stderr, /不是 inputs-check\.mjs 产出/);
});

test('I1 经符号链接调用（技能装机后的真实路径）：六个脚本都真的执行，不静默退出 0', () => {
  const link = join(dir, 'linked');
  symlinkSync(ROOT, link);
  for (const s of ['inputs-check.mjs', 'handoff.mjs', 'snapshot-check.mjs', 'report-check.mjs', 'product-context.mjs', 'assemble.mjs']) {
    const r = run(s, [], link);
    assert.notEqual(r.status, 0, `${s} 不带参数应当报用法`);
    assert.ok((r.stderr + r.stdout).trim(), `${s} 没有任何输出`);
  }
});

test('M9 报告头写「非演示」不算标了演示', async () => {
  const { checkReport } = await import('../scripts/report-check.mjs');
  const head = t => checkReport(`# 2026-12 月度用户策略报告\n\n> 报告等级：条件性策略版｜${t}\n\n## 第一章 月度策略总览\n\nx\n`, { inputs: full() }).errors.join('\n');
  assert.match(head('数据性质：非演示，真实'), /必须写明「演示」/);
  assert.doesNotMatch(head('数据性质：演示（含合成数据）'), /必须写明「演示」/);
});
