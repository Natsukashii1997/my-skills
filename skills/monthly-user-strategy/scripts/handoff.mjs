#!/usr/bin/env node
// 第 6 步：检查机会清单是否能让下游不看整份报告也能执行，并包成离线交接对象（2.2.0）。
// 交接格式是牛马之家 Skill 并行开发批次的 nmh-handoff/1.0：一个 strategy_report 加若干 strategy_opportunity。
// 只生成文件，不向工作台提交；机会的「本人决定」一律 none，采纳只在牛马之家页面。
//
//   node handoff.mjs <opportunities.json> --inputs inputs.json [--report report.md] --out handoff.json
//
// 退出码：0 通过并写出；2 有拦截（不写文件）；1 参数或文件错误。
import { readFileSync, writeFileSync } from 'node:fs';
import { basename } from 'node:path';
import { createHash } from 'node:crypto';
import { isMain } from './is-main.mjs';
import { GRADES, allowedGradeFromInputs } from './inputs-check.mjs';

export const SCHEMA = 'nmh-handoff/1.0';
export const CONFIDENCE = ['〔已验证〕', '〔有依据的判断〕', '〔待验证假设〕'];
export { GRADES };
export const CHAPTER_ONE = { target: '本期争取谁', keyChange: '最重要的变化', why: '为什么', giveUp: '主动放弃什么', resources: '需要调哪些资源', falsifiers: '什么事实会改变判断' };
const ID_RE = /^(DEMO-)?OPP-\d{4}-\d{2}-\d{2}$/;
const CODE_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{1,79}$/; // 和协议校验器一致
const ISO_TZ_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/;
export const DROPPED_METRIC = '不设：本期主动放弃，重开条件见放弃原因';
// 金额和具体优惠归价格试算（S03），机会里只写方向。这是按关键词的绊线，会漏，漏掉的由审核和下游兜底。
const N = '[\\d一二两三四五六七八九十]+';
// 带数字的优惠：除了「不许写什么」的字段，哪里都不能写
const MONEY_RE = new RegExp([
  '[¥￥£$€]\\s*\\d', '(RMB|CNY|GBP|USD)\\s*\\d', '\\d+(\\.\\d+)?\\s*万?元(?!旦|宵)', '\\d{2,}\\s*块', '\\d\\s*块钱',
  '\\d+(\\.\\d+)?\\s*折(?!页|叠)', '[一二三四五六七八九]五?\\s*折(?!页|叠)',
  `买\\s*${N}\\s*(个)?\\s*(节|课时|次|堂)?\\s*送`, `(赠送?|送)\\s*${N}\\s*(个)?\\s*(节|课时|次|堂)`,
  '(立减|满减|直降|立省|减免|返现|优惠|让利|降价|折扣)\\s*\\d', `满\\s*\\d+\\s*减`, '\\d+(\\.\\d+)?\\s*[%％]\\s*(off|的?(优惠|折扣))',
].join('|'), 'i');
// 不带数字但已经是具体优惠形式：取舍和放弃原因里要能谈到它，其余字段不写
const OFFER_RE = /半价|对折|免费送|赠课|立减|满减|到手价/;
const SKIP_MONEY = /constraints|doNot|forbidden|notPushSku|counterEvidence|alternativeExplanations|gaps|note/i;
const SKIP_OFFER = /dropReason|tradeoff|questions|^name$/i; // 问题里可以提现行活动（「现行赠课要不要动」），写数字仍拦

const filled = v => Array.isArray(v) ? v.length > 0 : v !== null && v !== undefined && String(typeof v === 'object' ? JSON.stringify(v) : v).trim() !== '' && (typeof v !== 'object' || Object.keys(v).length > 0);
const text = v => typeof v === 'string' ? v : JSON.stringify(v ?? '');

export function checkOpportunity(o, { inputs, asOf }) {
  if (!o || typeof o !== 'object' || Array.isArray(o)) return ['机会清单里有一项不是对象'];
  const e = [], id = o.opportunityId || '（没写编号）';
  const need = (k, label) => { if (!filled(o[k])) e.push(`${id} 缺「${label}」（${k}）`); };
  if (!ID_RE.test(o.opportunityId || '')) e.push(`${id} 编号格式不对：要 OPP-<月份>-<两位序号>，演示数据前加 DEMO-`);
  else if (inputs.sourceMode === 'demo' && !o.opportunityId.startsWith('DEMO-')) e.push(`${id} 依赖里有演示数据，编号要以 DEMO- 开头`);
  else if (inputs.sourceMode !== 'demo' && o.opportunityId.startsWith('DEMO-')) e.push(`${id} 不是演示数据，编号不能以 DEMO- 开头`);
  if (ID_RE.test(o.opportunityId || '') && inputs.month && !o.opportunityId.replace(/^DEMO-/, '').startsWith(`OPP-${inputs.month}-`)) e.push(`${id} 编号里的月份不是本期（${inputs.month}）`);
  if (!['candidate', 'dropped'].includes(o.disposition)) e.push(`${id} 的 disposition 只能是 candidate（候选）或 dropped（主动放弃）`);
  for (const k of ['decision', 'adopted', 'decisionRef', 'selected']) if (k in o) e.push(`${id} 不能自己写「${k}」：采纳只在牛马之家页面，本技能只交候选`);
  need('name', '名称'); need('audience', '目标用户'); need('node', '学业节点'); need('observedChange', '可观察的变化'); need('keyNeed', '关键需求');
  need('barrier', '决策障碍'); need('priorityReason', '优先理由'); need('tradeoff', '取舍'); need('ownerRole', '牵头部门'); need('confidence', '可信程度');
  if ((o.name || '').length > 20) e.push(`${id} 名称超过 20 字`);
  if (!filled(o.window?.from) || !filled(o.window?.to)) e.push(`${id} 缺窗口起止（window.from / window.to）`);
  if (o.confidence && !CONFIDENCE.includes(o.confidence)) e.push(`${id} 可信程度只能是 ${CONFIDENCE.join(' / ')}`);
  if (!filled(o.supportEvidence)) e.push(`${id} 没有支持证据`);
  if (!filled(o.counterEvidence)) e.push(`${id} 没有反例：找过没找到也要写「找过哪里、没找到」，不能留空`);
  const alts = Array.isArray(o.alternativeExplanations) ? o.alternativeExplanations : [];
  if (alts.length < 2) e.push(`${id} 可替代解释不足 2 个`);
  for (const [i, a] of alts.entries()) if (!filled(a?.explanation) || !filled(a?.wouldSee) || !filled(a?.status)) e.push(`${id} 第 ${i + 1} 个可替代解释要写全：explanation（是什么）、wouldSee（如果是它应该看到什么）、status（现在的证据怎么说）`);
  if (!Array.isArray(o.pushSku)) e.push(`${id} pushSku 要是数组`);
  if (!Array.isArray(o.notPushSku)) e.push(`${id} notPushSku 要是数组（每项写 sku 和 reason；没有就给空数组）`);
  else for (const n of o.notPushSku) if (!filled(n?.sku) || !filled(n?.reason)) e.push(`${id} 不推的 SKU 每项要写 sku 和 reason`);
  if (o.disposition === 'candidate') {
    need('constraints', '约束'); need('falsifiers', '什么结果会推翻它'); need('metric', '验证指标');
    if (!filled(o.metricDetail?.indicators) || !filled(o.metricDetail?.comparison) || !filled(o.metricDetail?.readAt)) e.push(`${id} 验证指标要写全：metricDetail.indicators（看什么）、comparison（对照谁）、readAt（读数日）`);
    if (!filled(o.pushSku) && !filled(o.pushSkuPending)) e.push(`${id} 没有主推 SKU：要么写主推，要么在 pushSkuPending 写为什么现在定不了`);
    const verified = inputs.cards?.verified || [];
    const bad = (o.pushSku || []).filter(s => !verified.includes(s));
    if (bad.length && o.skuState !== 'needs-card-verification') e.push(`${id} 主推 ${bad.join('、')} 的产品卡没核对：去掉，或标 skuState: "needs-card-verification" 并把卖点写成「需确认产品能力」`);
    if (!filled(o.forPromotion) || !filled(o.forCampaign)) e.push(`${id} 要给下游留入口：forPromotion（给价格试算的方向和禁区）、forCampaign（给战役的行为目标和禁用说法）`);
  } else if (o.disposition === 'dropped') {
    need('dropReason', '放弃的原因');
    if (filled(o.pushSku)) e.push(`${id} 已放弃的机会不设主推 SKU`);
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(o.reviewAt || '')) e.push(`${id} 复查日 reviewAt 要是 YYYY-MM-DD`);
  else if (asOf && o.reviewAt <= asOf.slice(0, 10)) e.push(`${id} 复查日 ${o.reviewAt} 不晚于本稿截至日 ${asOf.slice(0, 10)}`);
  if (!filled(o.evidenceRefs) && !filled(o.gaps)) e.push(`${id} 没有证据指针也没有缺口：没证据就写缺口`);
  for (const r of o.evidenceRefs || []) if (!filled(r?.ref) || !filled(r?.locator) || !filled(r?.at)) e.push(`${id} 证据指针每项要有 ref、locator、at`);
  const walk = (v, path) => {
    if (SKIP_MONEY.test(path)) return;
    if (typeof v === 'string') { const m = v.match(MONEY_RE) || (SKIP_OFFER.test(path) ? null : v.match(OFFER_RE)); if (m) e.push(`${id} 的 ${path} 写了金额或具体优惠「${m[0]}」：机会里只写方向，金额和试算交价格模块`); }
    else if (Array.isArray(v)) v.forEach((x, i) => walk(x, `${path}[${i}]`));
    else if (v && typeof v === 'object') for (const [k, x] of Object.entries(v)) walk(x, `${path}.${k}`);
  };
  for (const [k, v] of Object.entries(o)) walk(v, k);
  return e;
}

export function buildHandoff(doc, { inputs, report, reportFile }) {
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return { ok: false, errors: ['机会清单要是一个对象：{ runId, asOf, report, opportunities }'] };
  if (!inputs?.grade?.grade || !inputs.cards || !inputs.voice) return { ok: false, errors: ['--inputs 不是 inputs-check.mjs 产出的 inputs.json'] };
  const errors = [], all = Array.isArray(doc.opportunities) ? doc.opportunities : [], opps = all.filter(o => o && typeof o === 'object');
  if (all.length !== opps.length) errors.push('机会清单里有一项不是对象');
  for (const k of ['runId', 'asOf']) if (!filled(doc[k])) errors.push(`缺 ${k}`);
  const asOf = typeof doc.asOf === 'string' && ISO_TZ_RE.test(doc.asOf) ? doc.asOf : null;
  if (filled(doc.asOf) && !asOf) errors.push('asOf 要是带时区的 ISO 时间');
  if (filled(doc.runId) && !CODE_RE.test(String(doc.runId))) errors.push('runId 只能用字母、数字和 . _ : -');
  for (const g of inputs.gaps || []) if (g.canProceed === false) errors.push(`输入清单写明做不下去：${g.what}`);
  if (inputs.errors?.length) errors.push(`输入清单里还有 ${inputs.errors.length} 条错误没修，先修输入`);
  if (!opps.length) errors.push('没有机会');
  if (!opps.some(o => o.disposition === 'dropped')) errors.push('至少写一条主动放弃的机会（disposition: "dropped"），说清放弃它损失什么');
  if (!opps.some(o => o.disposition === 'candidate') && !filled(doc.noCandidateReason)) errors.push('没有候选机会：要写 noCandidateReason 说明为什么本期一条都不建议做');
  const ids = opps.map(o => o.opportunityId);
  for (const id of new Set(ids.filter((x, i) => ids.indexOf(x) !== i))) errors.push(`机会编号重复：${id}`);
  for (const o of opps) errors.push(...checkOpportunity(o, { inputs, asOf }));

  const r = doc.report || {};
  if (!GRADES.includes(r.reportLevel)) errors.push(`report.reportLevel 只能是 ${GRADES.join(' / ')}`);
  else if (GRADES.indexOf(r.reportLevel) > GRADES.indexOf(inputs.grade.grade)) errors.push(`报告等级写成「${r.reportLevel}」，输入只够「${inputs.grade.grade}」：${inputs.grade.why.join('；')}`);
  else {
    // 带着候选机会的主推再判一次：样稿不带报告，report-check.mjs 管不到
    const mains = [...new Set(opps.filter(o => o.disposition === 'candidate').flatMap(o => Array.isArray(o.pushSku) ? o.pushSku : []))];
    const g = allowedGradeFromInputs(inputs, { mainSkus: mains });
    if (GRADES.indexOf(r.reportLevel) > GRADES.indexOf(g.grade)) errors.push(`报告等级写成「${r.reportLevel}」，带上主推后只够「${g.grade}」：${g.why.join('；')}`);
  }
  for (const [k, label] of Object.entries(CHAPTER_ONE)) if (!filled(r.chapterOne?.[k])) errors.push(`report.chapterOne 缺「${label}」（${k}）`);
  if (!filled(r.objectId)) errors.push('report.objectId 没写');
  else if (!CODE_RE.test(String(r.objectId))) errors.push(`report.objectId「${r.objectId}」只能用字母、数字和 . _ : -，不能用标题`);
  else if ((inputs.sourceMode === 'demo') !== String(r.objectId).startsWith('DEMO-')) errors.push(inputs.sourceMode === 'demo' ? 'report.objectId 要以 DEMO- 开头：依赖里有演示数据' : 'report.objectId 不能以 DEMO- 开头：不是演示数据');
  let chapters = [], reportSha = null;
  if (report !== undefined && report !== null) {
    reportSha = createHash('sha256').update(report).digest('hex');
    chapters = [...report.matchAll(/^## (.+)$/gm)].map((m, i, all) => {
      const body = report.slice(m.index + m[0].length, all[i + 1]?.index ?? report.length);
      return { title: m[1].trim(), chars: body.replace(/\s/g, '').length };
    });
    const head = report.split(/^## /m)[0];
    const lv = (head.match(/报告等级[：:]\s*(研究假设版|条件性策略版|可执行策略版)/) || [])[1];
    if (lv && r.reportLevel && lv !== r.reportLevel) errors.push(`报告头的等级是「${lv}」，opportunities.json 里写的是「${r.reportLevel}」`);
    for (const o of opps) if (o.opportunityId && !report.includes(o.opportunityId)) errors.push(`${o.opportunityId} 没有出现在报告正文里：报告和机会要用同一个编号`);
  } else if (!r.partial) errors.push('没给 --report：完整交付要带报告；只交样稿时在 report 里写 "partial": true');
  if (errors.length) return { ok: false, errors };

  const shell = { schemaVersion: SCHEMA, runId: doc.runId, producer: 'S02', asOf: doc.asOf, sourceMode: inputs.sourceMode, visibility: inputs.visibility, cycleId: inputs.cycleId ?? `uni-${inputs.month}` };
  const upstream = inputs.dependsOn || [];
  const objects = [{
    ...shell, kind: 'strategy_report', objectId: r.objectId, revision: r.revision ?? 1, dependsOn: upstream,
    evidenceRefs: r.evidenceRefs || [], gaps: (inputs.gaps || []).map(g => ({ what: g.what, affects: g.affects, canProceed: g.canProceed, minimalFix: g.minimalFix })),
    status: { maturity: 'draft', decision: 'none' },
    payload: {
      reportLevel: r.reportLevel, gradeWhy: inputs.grade.why, partial: Boolean(r.partial), month: inputs.month, cutoff: inputs.cutoff,
      chapters, chapterOne: r.chapterOne, opportunityIds: ids, reportFile: reportFile ? basename(reportFile) : null, reportSha256: reportSha,
      review: r.review ?? { machineCheck: 'not-run', contentReview: 'not-run' },
      inputs: (inputs.items || []).map(i => ({ slot: i.slot, objectId: i.objectId, revision: i.revision, asOf: i.asOf, sourceMode: i.sourceMode, used: i.used, reason: i.reason, sha256: i.sha256 })),
    },
  }];
  for (const o of opps) {
    const { opportunityId, revision, dependsOn, evidenceRefs, gaps, ...payload } = o;
    objects.push({
      ...shell, kind: 'strategy_opportunity', objectId: opportunityId, revision: revision ?? 1,
      dependsOn: dependsOn ?? upstream, evidenceRefs: evidenceRefs || [], gaps: gaps || [],
      status: { maturity: 'draft', decision: 'none' }, reviewAt: o.reviewAt, owner: o.ownerRole,
      payload: { opportunityId, month: inputs.month, reportObjectId: r.objectId, reportRevision: r.revision ?? 1, ...payload, metric: filled(payload.metric) ? payload.metric : DROPPED_METRIC },
    });
  }
  return { ok: true, errors: [], handoff: { objects } };
}

if (isMain(import.meta.url)) {
  const args = process.argv.slice(2);
  const flag = k => { const i = args.indexOf(k); return i >= 0 ? args.splice(i, 2)[1] : null; };
  const inputsPath = flag('--inputs'), reportPath = flag('--report'), out = flag('--out'), file = args[0];
  const die = m => { process.stderr.write(`${m}\n`); process.exit(1); };
  if (!file || !inputsPath || !out) die('用法：node handoff.mjs <opportunities.json> --inputs inputs.json [--report report.md] --out handoff.json');
  let doc, inputs, report = null;
  try { doc = JSON.parse(readFileSync(file, 'utf8')); inputs = JSON.parse(readFileSync(inputsPath, 'utf8')); if (reportPath) report = readFileSync(reportPath, 'utf8'); } catch (e) { die(`读不了输入：${e.message}`); }
  const r = buildHandoff(doc, { inputs, report, reportFile: reportPath });
  if (!r.ok) { process.stdout.write(`交接检查没过，${r.errors.length} 条：\n${r.errors.map(x => `- ${x}`).join('\n')}\n`); process.exit(2); }
  writeFileSync(out, JSON.stringify(r.handoff, null, 2) + '\n');
  const n = k => r.handoff.objects.filter(o => o.kind === 'strategy_opportunity' && o.payload.disposition === k).length;
  process.stdout.write(`已写入 ${out}：报告 1 份（${r.handoff.objects[0].payload.reportLevel}${r.handoff.objects[0].payload.partial ? '，样稿' : ''}），候选机会 ${n('candidate')} 条，主动放弃 ${n('dropped')} 条｜数据性质 ${inputs.sourceMode}｜本人决定：none\n`);
}
