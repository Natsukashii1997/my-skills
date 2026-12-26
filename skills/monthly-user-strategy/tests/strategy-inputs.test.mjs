// 2.2.0：经营快照核对、输入清单与等级、机会交接、报告检查新口径。全部是合成数据。
// 覆盖的压力场景：渠道组合变化、转化人群未成熟、同比错位、口径变更、缺数与真实零、晚于决策截点、
// 演示数据继承、产品卡未核对、机会里写金额、自己写采纳、报告等级越级。
import test from 'node:test';
import assert from 'node:assert/strict';
import { checkSnapshot, decompose, periodStats, inferType, renderSnapshot } from '../scripts/snapshot-check.mjs';
import { buildInputs, loadCards, renderCards, allowedGradeFromInputs, renderInputs } from '../scripts/inputs-check.mjs';
import { buildHandoff, checkOpportunity } from '../scripts/handoff.mjs';
import { checkReport, CH1_ROWS } from '../scripts/report-check.mjs';

const ch = (channel, inquiries, mature, converted) => ({ channel, inquiries, mature, converted });
const SNAP = (periods, extra = {}) => ({ kind: 'business_snapshot', objectId: 'DEMO-SNAP1', revision: 1, asOf: '2026-11-25T18:00:00+08:00', sourceMode: 'demo', visibility: 'work', payload: { metricDefinition: '已成熟人数作分母', periods, ...extra } });
const BASE = { period: '去年同学业窗口', channels: [ch('咨询池', 100, 80, 24), ch('主动转介', 100, 80, 48)] };
const CUR = { period: '本轮观测窗口', channels: [ch('咨询池', 200, 160, 48), ch('主动转介', 75, 60, 36)] };
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-4, `${a} ≠ ${b}`);

// ---------- 经营快照 ----------

test('渠道组合变化：汇总转化率下降全部来自结构，渠道内没变，不许说成转化变差', () => {
  const r = checkSnapshot(SNAP([BASE, CUR]));
  assert.equal(r.ok, true);
  const [c] = r.comparisons;
  assert.equal(c.level, 'comparable');
  near(r.periods[0].rate, 0.45); near(r.periods[1].rate, 84 / 220);
  near(c.decomposition.total, 84 / 220 - 0.45);
  near(c.decomposition.mix, c.decomposition.total); near(c.decomposition.within, 0);
  near(c.decomposition.mix + c.decomposition.within + c.decomposition.residual, c.decomposition.total);
  assert.match(c.verdicts.filter(v => v.allow).map(v => v.text).join(), /全部来自渠道结构变化/);
  assert.match(c.verdicts.filter(v => !v.allow).map(v => v.text).join(), /不能把汇总转化率的变化说成/);
  assert.match(renderSnapshot(r), /汇总变化 -6\.82 个百分点 = 结构变化 -6\.82 个百分点 \+ 渠道内变化 \+0\.00 个百分点/);
});

test('渠道内真的变了：结构不变时变化全部记在渠道内', () => {
  const cur = { period: '本期截至同日', channels: [ch('咨询池', 100, 80, 16), ch('主动转介', 100, 80, 48)] };
  const d = checkSnapshot(SNAP([BASE, cur])).comparisons[0].decomposition;
  near(d.mix, 0); near(d.within, -0.05); near(d.total, -0.05);
});

test('转化人群未成熟：标未成熟，比较降为只作参考，不是不可比', () => {
  const cur = { period: '本期截至同日', channels: [ch('咨询池', 200, 60, 18), ch('主动转介', 75, 30, 18)] };
  const r = checkSnapshot(SNAP([BASE, cur]));
  assert.equal(r.periods[1].immature, true);
  assert.equal(r.comparisons[0].level, 'reference-only');
  assert.match(r.comparisons[0].caution.join(), /未成熟/);
  assert.match(r.comparisons[0].caution.join(), /成熟比例差/);
});

test('同比错位：去年同月处在不同学业阶段，直接判不可比；没写阶段只作参考', () => {
  const lastYear = { period: '去年同月', stage: '考后出分', channels: BASE.channels };
  const cur = { ...CUR, stage: '考前 10–20 天' };
  const r = checkSnapshot(SNAP([lastYear, cur]));
  assert.equal(r.comparisons[0].level, 'not-comparable');
  assert.match(r.comparisons[0].blocking.join(), /校历错位/);
  assert.equal(r.comparisons[0].verdicts.some(v => v.allow), false);
  const noStage = checkSnapshot(SNAP([{ period: '去年同月', channels: BASE.channels }, CUR]));
  assert.equal(noStage.comparisons[0].level, 'reference-only');
});

test('口径变更：两期口径版本不同，不可比', () => {
  const r = checkSnapshot(SNAP([{ ...BASE, metricVersion: 'v1' }, { ...CUR, metricVersion: 'v2' }]));
  assert.equal(r.comparisons[0].level, 'not-comparable');
  assert.match(r.comparisons[0].blocking.join(), /口径版本不同/);
});

test('缺数不是零：null 的渠道不进转化率并标出来；真实零照算', () => {
  const cur = { period: '本期截至同日', channels: [ch('咨询池', 200, 160, 48), ch('主动转介', 75, null, null), ch('老带新', 40, 40, 0)] };
  const p = periodStats(cur);
  assert.equal(p.channels[1].usable, false);
  assert.match(p.flags.map(f => f.text).join(), /缺 mature、converted（缺数，不是零）/);
  assert.equal(p.channels[2].rate, 0);
  assert.equal(p.mature, 200);
  const r = checkSnapshot(SNAP([BASE, cur]));
  assert.match(r.comparisons[0].verdicts.filter(v => !v.allow).map(v => v.text).join(), /渠道有增减/);
});

test('快照自相矛盾就报错：转正大于已成熟、已成熟大于咨询、认不出口径、没有本期', () => {
  const r = checkSnapshot(SNAP([{ period: '某一期', channels: [ch('咨询池', 10, 20, 30)] }]));
  assert.equal(r.ok, false);
  assert.match(r.errors.join(), /转正 30 大于已成熟 20/);
  assert.match(r.errors.join(), /已成熟 20 大于咨询 10/);
  assert.match(r.errors.join(), /没写口径 type/);
  assert.match(r.errors.join(), /没有「本期截至同日」/);
});

test('四种时间口径从标签认，小样本单列', () => {
  assert.equal(inferType('上月完整'), 'last-full-month');
  assert.equal(inferType('本月截至同日'), 'current-to-date');
  assert.equal(inferType('去年同月'), 'same-month-last-year');
  assert.equal(inferType('去年同一学业阶段'), 'same-stage-last-year');
  assert.equal(inferType('随便写'), null);
  const p = periodStats({ period: '本期截至同日', channels: [ch('老带新', 12, 10, 6)] });
  assert.match(p.flags.map(f => f.text).join(), /已成熟只有 10 人/);
  const month = { period: '上月完整', channels: BASE.channels };
  assert.match(checkSnapshot(SNAP([month, CUR])).comparisons[0].verdicts.filter(v => !v.allow).map(v => v.text).join(), /不能拿整月人数和截至同日的人数比/);
});

// ---------- 输入清单 ----------

const VOICE = (over = {}, payload = {}) => ({ kind: 'voice_findings', objectId: 'DEMO-OBS1', revision: 1, asOf: '2026-11-25T18:00:00+08:00', sourceMode: 'demo', visibility: 'work', gaps: [],
  payload: { audience: '已咨询未成交', statement: '先确认能不能匹配', supportEvidence: [{ personId: 'c1' }, { personId: 'c1' }, { personId: 'c2' }], counterEvidence: [{ personId: 'c3' }], uniqueCustomers: 3, denominator: null, direction: 'unknown', toVerify: [], ...payload }, ...over });
const CARDS = { records: [
  { 标准简称: 'DEMO-10H', 核对状态: '已核对', 核对日期: '2026-11-24', 规格与最小购买: '10 课时起购', 不能承诺什么: '保证匹配', 待定事项: '加急通道', 参考单价: 999 },
  { fields: { 标准简称: 'DEMO-PASS', 核对状态: '待核对', 不能承诺什么: '保证通过' } },
] };
const file = (data, name = 'x.json') => ({ file: `/tmp/${name}`, sha: 'abc', data });
const FULL = (over = {}) => buildInputs({ month: '2026-12', cycleId: 'demo-2026-12', cutoff: '2026-11-26T00:00:00+08:00',
  facts: file({ inputFingerprint: 'fp', sourceMode: 'demo' }), voice: [file(VOICE())], snapshot: file(SNAP([BASE, CUR])), cards: file(CARDS),
  supply: file({ source: '演示', items: [{ sku: 'DEMO-10H', earliestMatch: 'unknown' }] }), baseline: file({ month: '2026-12' }), ...over }).inputs;

test('产品卡只留已核对的，待定事项和价格栏不带出', () => {
  const c = loadCards(CARDS);
  assert.deepEqual(c.verified.map(x => x.name), ['DEMO-10H']);
  assert.deepEqual(c.unverified, ['DEMO-PASS']);
  const md = renderCards(c);
  assert.match(md, /规格与最小购买：10 课时起购/);
  assert.doesNotMatch(md, /加急通道|999|参考单价|保证通过/);
  assert.match(renderCards(null), /没有给产品卡导出文件/);
});

test('演示输入：清单继承 demo，同一人多条只计一人，只有观察时最高条件性策略版', () => {
  const x = FULL();
  assert.equal(x.sourceMode, 'demo');
  assert.equal(x.voice.findings[0].supportPersons, 2);
  assert.equal(x.voice.observationOnly, true);
  assert.equal(x.grade.grade, '条件性策略版');
  assert.match(x.grade.why.join(), /原声都没有分母/);
  assert.match(x.grade.why.join(), /供给关键项未知：DEMO-10H·earliestMatch/);
  assert.deepEqual(x.dependsOn, [{ kind: 'voice_findings', objectId: 'DEMO-OBS1', revision: 1 }, { kind: 'business_snapshot', objectId: 'DEMO-SNAP1', revision: 1 }]);
  assert.match(renderInputs(x), /报告最高等级：条件性策略版/);
});

test('晚于决策截点的输入不用，并在清单里写明', () => {
  const late = VOICE({ objectId: 'DEMO-OBS-LATE', asOf: '2026-12-03T09:00:00+08:00' }, { denominator: 40, direction: 'up' });
  const x = FULL({ voice: [file(VOICE()), file(late)] });
  const it = x.items.find(i => i.objectId === 'DEMO-OBS-LATE');
  assert.equal(it.used, false);
  assert.match(it.reason, /晚于决策截点/);
  assert.equal(x.voice.count, 1);
  assert.equal(x.voice.observationOnly, true); // 晚到的那条带分母，也不能拿来升等级
  assert.equal(x.dependsOn.some(d => d.objectId === 'DEMO-OBS-LATE'), false);
});

test('产品卡、供给、活动基线、时间线也过决策截点：晚到的核对不算数，事后的导出整份不用', () => {
  // 核对日期晚于截点：截点那一刻还是待核对
  const lateVerify = { asOf: '2026-11-25T10:00:00+08:00', records: [{ 标准简称: 'DEMO-10H', 核对状态: '已核对', 核对日期: '2026-12-02', 不能承诺什么: '保证匹配' }] };
  let x = FULL({ cards: file(lateVerify) });
  assert.deepEqual(x.cards.verified, []);
  assert.deepEqual(x.cards.verifiedLate, ['DEMO-10H']);
  assert.equal(x.grade.grade, '研究假设版');
  assert.match(x.gaps.map(g => g.what).join(), /产品卡核对日期晚于决策截点/);
  // 和截点同一天：历史回放证明不了先后，不算；实时生成算
  const sameDay = { records: [{ 标准简称: 'DEMO-10H', 核对状态: '已核对', 核对日期: '2026-11-26' }] };
  assert.deepEqual(FULL({ cards: file(sameDay) }).cards.verified, []);
  assert.deepEqual(FULL({ cards: file(sameDay), mode: 'live' }).cards.verified, ['DEMO-10H']);
  // 导出文件本身晚于截点：整份不用
  x = FULL({ cards: file({ asOf: '2026-12-02T10:00:00+08:00', records: CARDS.records }) });
  assert.equal(x.cards.present, false);
  assert.equal(x.items.find(i => i.slot === 'cards').used, false);
  assert.equal(x.grade.grade, '研究假设版');
  assert.match(x.gaps.map(g => g.what).join(), /产品卡导出的截至时间晚于决策截点/);
  // 供给、基线晚于截点：当作没有
  x = FULL({ supply: file({ asOf: '2026-12-01T00:00:00+08:00', source: '演示', items: [{ sku: 'DEMO-10H', earliestMatch: '48 小时' }] }), baseline: file({ asOf: '2026-12-05T00:00:00+08:00', month: '2026-12' }) });
  assert.equal(x.supply.present, false);
  assert.equal(x.baseline.present, false);
  assert.match(x.grade.why.join(), /供给约束没有来源/);
  assert.match(x.grade.why.join(), /没有活动基线/);
  // 时间线必需，晚于截点照用，但记缺口
  x = FULL({ facts: file({ inputFingerprint: 'fp', generatedAt: '2026-12-10T00:00:00+08:00' }) });
  assert.equal(x.items.find(i => i.slot === 'timeline').used, true);
  assert.match(x.items.find(i => i.slot === 'timeline').reason, /校历按现值/);
  assert.match(x.gaps.map(g => g.what).join(), /时间线底稿的生成时间晚于决策截点/);
  // 晚到的演示输入没用上，也不该把数据性质染成 demo 以外的判断搞乱：没用的不计入可见范围
  x = FULL({ facts: file({ inputFingerprint: 'fp' }), voice: [file(VOICE({ sourceMode: 'historical' }))], snapshot: file(SNAP([BASE, CUR], { sourceMode: 'historical' })), cards: file({ sourceMode: 'demo', asOf: '2026-12-02T10:00:00+08:00', records: CARDS.records }) });
  assert.equal(x.items.find(i => i.slot === 'cards').used, false);
});

test('报告等级按新口径：没有原声或没有已核对产品卡只能研究假设版；背景卡不参与', () => {
  assert.equal(FULL({ voice: [] }).grade.grade, '研究假设版');
  assert.match(FULL({ voice: [] }).grade.why.join(), /没有任何企微语料分析/);
  const allPending = { records: [{ 标准简称: 'A', 核对状态: '待核对' }, { 标准简称: 'B', 核对状态: '待核对' }] };
  assert.match(FULL({ cards: file(allPending) }).grade.why.join(), /产品卡 2 条全是待核对/);
  assert.equal(FULL({ cards: null }).grade.grade, '研究假设版');
  assert.match(FULL({ snapshot: null }).grade.why.join(), /没有经营快照/);
  assert.match(FULL({ baseline: file({ month: '2026-10' }) }).grade.why.join(), /活动基线不是本月（2026-12），是 2026-10/);
  const good = FULL({ voice: [file(VOICE({}, { denominator: 40, direction: 'up' }))], supply: file({ source: '排期记录', items: [{ sku: 'DEMO-10H', earliestMatch: '72 小时' }] }) });
  assert.equal(good.grade.grade, '可执行策略版');
  assert.equal(allowedGradeFromInputs(good, { mainSkus: ['DEMO-10H'] }).grade, '可执行策略版');
  assert.match(allowedGradeFromInputs(good, { mainSkus: ['DEMO-PASS'] }).why.join(), /主推 SKU 的产品卡没核对：DEMO-PASS/);
  assert.match(allowedGradeFromInputs(good, { mainSkus: [] }).why.join(), /没有主推/);
});

test('不是演示输入时按 --mode 标历史或真实；私有输入把可见范围抬高；支持加反例超过去重人数报错', () => {
  const real = v => ({ ...v, sourceMode: 'historical' });
  const x = buildInputs({ month: '2026-12', cutoff: '2026-11-26T00:00:00+08:00', mode: 'historical', voice: [file(real(VOICE({ visibility: 'restricted' })))], snapshot: file(real(SNAP([BASE, CUR]))) }).inputs;
  assert.equal(x.sourceMode, 'historical');
  assert.equal(x.visibility, 'restricted');
  assert.match(x.gaps.map(g => g.what).join(), /没有时间线底稿/);
  const bad = FULL({ voice: [file(VOICE({}, { uniqueCustomers: 2 }))] });
  assert.match(bad.errors.join(), /超过去重客户数 2/);
});

// ---------- 机会交接 ----------

const OPP = (over = {}) => ({
  opportunityId: 'DEMO-OPP-2026-12-01', name: '先确认能否匹配', disposition: 'candidate', audience: '已咨询未成交的学生', node: '考前 10–20 天', window: { from: '考前 20 天', to: '考前 10 天' },
  observedChange: '咨询池咨询量 100 → 200', keyNeed: '先知道能不能排上', barrier: '匹配不确定',
  supportEvidence: [{ ref: 'DEMO-OBS1@1', note: '2 位' }], counterEvidence: [{ ref: 'm5', note: '1 位卡总价' }],
  alternativeExplanations: [{ explanation: '价格敏感', wouldSee: '报价后放弃', status: '不能排除' }, { explanation: '供给不足', wouldSee: '反馈慢', status: '未知' }],
  pushSku: ['DEMO-10H'], notPushSku: [{ sku: 'DEMO-PASS', reason: '产品卡待核对' }], priorityReason: '体量最大', tradeoff: '占用销售人手', constraints: ['不许承诺保证匹配'],
  ownerRole: '销售牵头；负责人待指定', metric: '信息补齐率', metricDetail: { indicators: ['信息补齐率'], comparison: '去年同一学业阶段', readAt: '2026-12-20' }, reviewAt: '2026-12-20',
  falsifiers: ['补齐率上去转化不动'], confidence: '〔待验证假设〕', forPromotion: { direction: '维持原价' }, forCampaign: { behaviorGoal: '回复课程代码' },
  evidenceRefs: [{ ref: 'm1', locator: 'inputs/A.json#m1', at: '2026-11-25T18:00:00+08:00' }], gaps: [], ...over });
const DROP = OPP({ opportunityId: 'DEMO-OPP-2026-12-02', name: '全渠道降价', disposition: 'dropped', pushSku: [], dropReason: '下降是结构变化', tradeoff: '价格障碍的人会继续流失' });
const DOC = (over = {}) => ({ runId: 'S02-TEST-01', asOf: '2026-11-25T18:00:00+08:00', report: { objectId: 'DEMO-RPT-2026-12', partial: true, reportLevel: '条件性策略版',
  chapterOne: { target: '咨询池', keyChange: '结构变化', why: '渠道内没变', giveUp: '不降价', resources: '师资给排期', falsifiers: ['卡价格的人更多'] } }, opportunities: [OPP(), DROP], ...over });
const errs = d => buildHandoff(d, { inputs: FULL() }).errors.join('\n');

test('机会交接：合规的清单包成协议对象，本人决定一律 none，演示和依赖照输入继承', () => {
  const r = buildHandoff(DOC(), { inputs: FULL() });
  assert.equal(r.ok, true, r.errors.join('\n'));
  const [rep, a, b] = r.handoff.objects;
  assert.equal(rep.kind, 'strategy_report'); assert.equal(a.kind, 'strategy_opportunity');
  for (const o of r.handoff.objects) { assert.equal(o.status.decision, 'none'); assert.equal(o.sourceMode, 'demo'); assert.equal(o.producer, 'S02'); assert.equal(o.schemaVersion, 'nmh-handoff/1.0'); assert.equal(o.cycleId, 'demo-2026-12'); }
  assert.deepEqual(rep.payload.opportunityIds, ['DEMO-OPP-2026-12-01', 'DEMO-OPP-2026-12-02']);
  assert.equal(b.payload.disposition, 'dropped');
  for (const k of ['audience', 'window', 'barrier', 'supportEvidence', 'counterEvidence', 'alternativeExplanations', 'pushSku', 'metric', 'reviewAt']) assert.notEqual(a.payload[k], undefined, k);
  assert.equal(a.dependsOn.length, 2);
});

test('机会交接拦截：没有放弃项、主推没核对、写金额、自己写采纳、等级越级、缺反例', () => {
  assert.match(errs(DOC({ opportunities: [OPP()] })), /至少写一条主动放弃的机会/);
  assert.match(errs(DOC({ opportunities: [OPP({ pushSku: ['DEMO-PASS'] }), DROP] })), /主推 DEMO-PASS 的产品卡没核对/);
  assert.equal(buildHandoff(DOC({ opportunities: [OPP({ pushSku: ['DEMO-PASS'], skuState: 'needs-card-verification' }), DROP] }), { inputs: FULL() }).ok, true);
  assert.match(errs(DOC({ opportunities: [OPP({ keyNeed: '买 20 课时赠 2 课时就下单' }), DROP] })), /写了金额或具体优惠「赠 2 课时」/);
  assert.match(errs(DOC({ opportunities: [OPP({ forPromotion: { direction: '全线 8 折' } }), DROP] })), /写了金额或具体优惠「8 折」/);
  assert.equal(buildHandoff(DOC({ opportunities: [OPP({ constraints: ['不许出现 8 折、立减这类说法'] }), DROP] }), { inputs: FULL() }).ok, true);
  assert.match(errs(DOC({ opportunities: [OPP({ decision: 'adopted' }), DROP] })), /不能自己写「decision」/);
  assert.match(errs(DOC({ report: { ...DOC().report, reportLevel: '可执行策略版' } })), /输入只够「条件性策略版」/);
  assert.match(errs(DOC({ opportunities: [OPP({ counterEvidence: [] }), DROP] })), /没有反例/);
  assert.match(errs(DOC({ opportunities: [OPP({ alternativeExplanations: [{ explanation: '价格' }] }), DROP] })), /可替代解释不足 2 个/);
  assert.match(errs(DOC({ opportunities: [OPP({ opportunityId: 'OPP-2026-12-01' }), DROP] })), /编号要以 DEMO- 开头/);
  assert.match(errs(DOC({ opportunities: [OPP({ reviewAt: '2026-11-20' }), DROP] })), /不晚于本稿截至日/);
  assert.match(errs(DOC({ report: { ...DOC().report, chapterOne: { target: '咨询池' } } })), /chapterOne 缺「主动放弃什么」/);
  assert.match(checkOpportunity(OPP({ ownerRole: '' }), { inputs: FULL() }).join(), /缺「牵头部门」/);
});

test('机会交接：带报告时编号要出现在正文，报告头等级要一致；不是样稿必须带报告', () => {
  const report = '# 2026-12 月度用户策略报告\n\n> 报告等级：研究假设版｜演示\n\n## 第一章 月度策略总览\n\nDEMO-OPP-2026-12-01\n';
  const e = buildHandoff(DOC(), { inputs: FULL(), report }).errors.join('\n');
  assert.match(e, /报告头的等级是「研究假设版」/);
  assert.match(e, /DEMO-OPP-2026-12-02 没有出现在报告正文/);
  const full = DOC(); delete full.report.partial;
  assert.match(buildHandoff(full, { inputs: FULL() }).errors.join(), /没给 --report/);
});

// ---------- 报告检查新口径 ----------

const MINI = rows => `# 2026-12 月度用户策略报告\n\n> 目标月份 2026-12｜报告等级：条件性策略版｜演示数据｜决策截点 2026-11-26\n\n## 第一章 月度策略总览\n\n### 1.1 月度整体定性\n\n正文\n\n### 1.2 本月核心策略判断\n\n| 判断维度 | 本月判断 |\n|---|---|\n| 关键取舍 | 不降价 |\n${rows}\n### 1.3 本月经营目标\n\n正文\n`;

test('报告检查：给了 --inputs 就查第一章三行、演示标注；没给只提示', () => {
  const inputs = FULL();
  const lack = checkReport(MINI(''), { inputs }).errors.join('\n');
  for (const [row] of CH1_ROWS) assert.match(lack, new RegExp(`「${row}」一行没写`));
  const ok = checkReport(MINI('| 最重要的变化 | 结构变化 |\n| 资源调配 | 师资给排期 |\n| 改判条件 | 卡价格的人更多 |\n'), { inputs }).errors.join('\n');
  assert.doesNotMatch(ok, /一行没写/);
  const legacy = checkReport(MINI(''));
  assert.doesNotMatch(legacy.errors.join(), /最重要的变化/);
  assert.match(legacy.warnings.join(), /没有「最重要的变化」一行/);
  assert.match(checkReport(MINI('').replace('｜演示数据', ''), { inputs }).errors.join(), /必须写明「演示」或「合成」/);
});

test('报告检查：等级按输入清单判，机会编号和主推要和报告对得上，没分母写趋势出提示', () => {
  const inputs = FULL();
  const high = checkReport(MINI('').replace('条件性策略版', '可执行策略版'), { inputs });
  assert.match(high.errors.join(), /报告等级写成「可执行策略版」，输入只够「条件性策略版」/);
  const r = checkReport(MINI('') + '\n越来越多的学生在问匹配。\n', { inputs, opportunities: DOC() });
  assert.match(r.errors.join(), /机会 DEMO-OPP-2026-12-01 没有出现在报告正文/);
  assert.match(r.errors.join(), /主推 DEMO-10H 在第五章角色表里不是「主推」/);
  assert.match(r.warnings.join(), /原声没有分母.*越来越多/);
  assert.match(checkReport(MINI(''), { inputs, opportunities: { opportunities: [OPP()] } }).errors.join(), /没有主动放弃的机会/);
  assert.match(checkReport(MINI(''), { inputs: { ...inputs, month: '2026-11' } }).errors.join(), /输入清单是 2026-11 的/);
});
