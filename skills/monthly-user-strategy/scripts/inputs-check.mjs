#!/usr/bin/env node
// 第 0 步：六类输入的清单、决策截点过滤、演示与可见范围继承、报告最高等级（2.2.0）。只读、不联网。
// 用户背景只认企微语料分析（voice_findings）；产品信息只认「核对状态＝已核对」的产品卡；背景卡、能力卡不再是输入。
//
//   node inputs-check.mjs --month YYYY-MM --cutoff <带时区的 ISO 时间> --out-dir <工作目录>
//     [--cycle <cycleId>] [--mode historical|live] [--facts facts.json]
//     [--voice <文件或目录>]... [--snapshot <business_snapshot.json>]
//     [--cards <产品卡导出.json>] [--supply <供给约束.json>] [--baseline <活动基线.json>] [--prior <上期假设.json>]...
//
// 产出：inputs.json（机读清单，report-check.mjs --inputs 和 handoff.mjs 用）、inputs.md（给人看）、
//       product-cards.md（只有已核对的卡）、有快照时另有 snapshot.md 与 snapshot-calc.json。
// 退出码：0 可继续（缺口写进清单）；2 输入本身有错（快照自相矛盾、文件不是合法 JSON）；1 参数错误。
import { readFileSync, writeFileSync, mkdirSync, readdirSync, statSync, existsSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { createHash } from 'node:crypto';
import { isMain } from './is-main.mjs';
import { findAmount } from './amount.mjs';
import { checkSnapshot, renderSnapshot } from './snapshot-check.mjs';

export const GRADES = ['研究假设版', '条件性策略版', '可执行策略版'];
const VIS_RANK = { work: 0, private: 1, restricted: 2 };
const sha = text => createHash('sha256').update(text).digest('hex').slice(0, 16);
const cell = v => String(v ?? '').replace(/\n/g, ' ').replace(/\|/g, '／');

// 产品卡：飞书「产品SKU标准档案」导出的记录数组（或 { records: [...] } / { items: [...] }，记录可带 fields 包一层）。
// 只留「核对状态＝已核对」；「待定事项」和栏名带价格含义的栏不带出（价格不进产品卡，待定事项不许对外提）。
// 「价」字单用会误伤「核心价值」「用户评价」「性价比」，排除这几种
const DROP_FIELD = /待定事项|(?<![评性])价(?!值)|金额|费用|折扣|price|amount/i;

// 核对日期：认 YYYY-MM-DD、YYYY/M/D、YYYY.M.D、YYYY年M月D日，以及飞书导出的秒或毫秒时间戳。认不出返回 null
export function parseDay(v) {
  if (v === null || v === undefined || String(v).trim() === '') return null;
  const t = String(v).trim();
  if (/^\d{10}$|^\d{13}$/.test(t)) return new Date(Number(t) * (t.length === 10 ? 1000 : 1) + 8 * 3600 * 1000).toISOString().slice(0, 10);
  const m = t.match(/^(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})(?!\d)/);
  return m ? `${m[1]}-${m[2].padStart(2, '0')}-${m[3].padStart(2, '0')}` : null;
}

// 标了「已核对」但栏里还没填实：占位、待补、待定，或者除名称和核对信息外什么都没有。在金额过滤之前看原栏。
// 「等待补考」「待补课的学生」是正常内容，「待补课时」「待补报名截止日」才是没填
const META_FIELD = /^(标准简称|SKU|产品名称|名称|核对状态|核对日期)$/;
const HOLLOW = /占位|(?<![等期])待补(?!考|习|课(?!时))|待填|待定|待确认|TBD|TODO|^\s*(?:暂无|x{2,})\s*$|暂无(?:信息|资料|数据|内容)/i;
function isHollow(r) {
  const cells = Object.entries(r).filter(([k, v]) => !DROP_FIELD.test(k) && !META_FIELD.test(k) && v !== null && v !== undefined && String(v).trim() !== '').map(([, v]) => typeof v === 'string' ? v : JSON.stringify(v));
  return !cells.length || cells.some(x => HOLLOW.test(x));
}

export function loadCards(raw, { notAfter = null } = {}) {
  const list = Array.isArray(raw) ? raw : raw?.records || raw?.items || [];
  const all = list.map(r => r?.fields && typeof r.fields === 'object' ? r.fields : r).filter(r => r && typeof r === 'object');
  const nameOf = r => String(r['标准简称'] || r['SKU'] || r['产品名称'] || r['名称'] || '').trim();
  const verified = [], unverified = [], verifiedLate = [];
  for (const r of all) {
    const name = nameOf(r);
    if (!name) continue;
    const isVerified = String(r['核对状态'] ?? '').trim() === '已核对';
    // 核对日期晚于决策截点的，在截点那一刻还是待核对，不能当已核对用
    if (isVerified && notAfter && notAfter(r['核对日期'])) { verifiedLate.push(name); unverified.push(name); continue; }
    if (isVerified) {
      const fields = Object.fromEntries(Object.entries(r).filter(([k, v]) => !DROP_FIELD.test(k) && k !== '核对状态' && v !== null && v !== undefined && String(v).trim() !== '')
        .map(([k, v]) => [k, findAmount(typeof v === 'string' ? v : JSON.stringify(v)) ? '（这一栏里写了金额或具体优惠，没有带出；要用请回产品卡核对）' : v]));
      verified.push({ name, hollow: isHollow(r), verifiedAt: parseDay(r['核对日期']) ?? (r['核对日期'] ? String(r['核对日期']) : null), fields });
    } else unverified.push(name);
  }
  return { total: verified.length + unverified.length, verified, unverified, verifiedLate };
}

export function renderCards(cards) {
  const L = ['# 产品卡（只列已核对）', '', '来源：飞书「产品SKU标准档案」导出。AI 只读「核对状态＝已核对」的记录；「待定事项」和价格栏没有带出。卖点、交付条件、不能承诺什么只能从这里取。', ''];
  if (!cards) return L.concat('- **没有给产品卡导出文件**。第五章所有卖点写「需确认产品能力：……」，第八章把产品卡核对列为首要验证事项。', '').join('\n');
  L.push(`共 ${cards.total} 条：已核对 ${cards.verified.length} 条，待核对 ${cards.unverified.length} 条。`, '');
  if (!cards.verified.length) L.push('- **没有已核对的产品卡**。第五章所有卖点写「需确认产品能力：……」，不写确定卖点。', '');
  for (const c of cards.verified) {
    L.push(`## ${c.name}（已核对${c.verifiedAt ? `，${c.verifiedAt}` : ''}）`, '');
    for (const [k, v] of Object.entries(c.fields)) if (!['标准简称', 'SKU', '产品名称', '名称', '核对日期'].includes(k)) L.push(`- ${k}：${cell(Array.isArray(v) ? v.join('、') : typeof v === 'object' ? JSON.stringify(v) : v)}`);
    L.push('');
  }
  if (cards.unverified.length) L.push('## 待核对（内容没有带出，不能当事实）', '', `- ${cards.unverified.join('、')}`, '');
  return L.join('\n');
}

function expand(paths) {
  const out = [];
  for (const p of paths) {
    if (!existsSync(p)) throw new Error(`找不到 ${p}`);
    if (statSync(p).isDirectory()) for (const f of readdirSync(p).sort()) { if (f.endsWith('.json')) out.push(join(p, f)); }
    else out.push(p);
  }
  return out;
}
function readJson(file) {
  const text = readFileSync(file, 'utf8');
  let data;
  try { data = JSON.parse(text); } catch (e) { throw new Error(`${file} 不是合法 JSON：${e.message}`); }
  if (!data || typeof data !== 'object') throw new Error(`${file} 里不是对象或数组`);
  return { data, sha: sha(text) };
}
// 键的顺序不同不算内容不同
const canonical = v => Array.isArray(v) ? `[${v.map(canonical).join()}]` : v && typeof v === 'object' ? `{${Object.keys(v).sort().map(k => `${k}:${canonical(v[k])}`).join()}}` : JSON.stringify(v);
const objectsOf = d => (Array.isArray(d) ? d : Array.isArray(d?.objects) ? d.objects : [d]).filter(o => o && typeof o === 'object');
const ISO_TZ = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/;

// 按输入判断报告最高能写到哪一级。mainSkus 在写完报告后才知道，report-check.mjs 会带着它再判一次。
export function allowedGradeFromInputs(inputs, { mainSkus = null } = {}) {
  const hold = [], cond = [];
  if (!inputs.voice.used) hold.push('截点内没有任何企微语料分析的原声观察');
  if (!inputs.cards.verified.length) hold.push(inputs.cards.present ? `产品卡 ${inputs.cards.total} 条全是待核对` : '没有产品卡');
  if (inputs.voice.observationOnly) cond.push('原声都没有分母，只能作观察，不能判趋势');
  if (!inputs.snapshot.present) cond.push('没有经营快照，差距和结构变化不知道');
  else if (!inputs.snapshot.comparable) cond.push('经营快照没有一期和本期可比');
  if (!inputs.supply.present) cond.push('供给约束没有来源');
  else if (inputs.supply.unknown.length) cond.push(`供给关键项未知：${inputs.supply.unknown.join('、')}`);
  if (!inputs.baseline.present) cond.push('没有活动基线');
  else if (!inputs.baseline.isTargetMonth) cond.push(`活动基线不是本月（${inputs.month}），是 ${inputs.baseline.month ?? '未知月份'}`);
  if (mainSkus) {
    if (!mainSkus.length) cond.push('第五章没有主推 SKU');
    const bad = mainSkus.filter(s => !inputs.cards.verified.includes(s));
    if (bad.length) cond.push(`主推 SKU 的产品卡没核对：${bad.join('、')}`);
    // 真实数据里，卡上还写着占位的主推等于没核对；演示数据照用
    const empty = inputs.sourceMode === 'demo' ? [] : mainSkus.filter(s => inputs.cards.hollow?.includes(s));
    if (empty.length) cond.push(`主推 SKU 的产品卡标了已核对，但栏里还是占位：${empty.join('、')}`);
    // 供给文件里提都没提主推，等于不知道能不能交付；按产品名对，范围写「全部产品」的算都有，别的范围（如「英国商科」）不算
    const noSupply = inputs.supply.present ? mainSkus.filter(s => !(inputs.supply.items ?? []).some(i => (Array.isArray(i?.sku) ? i.sku : String(i?.sku ?? '').split(/[、,，]/)).some(x => String(x).trim() === s) || /^(全部|所有)(产品)?$/.test(String(i?.scope ?? '').trim()))) : [];
    if (noSupply.length) cond.push(`供给约束里没有主推 SKU 的记录：${noSupply.join('、')}`);
  }
  // why 是落到这一级的原因；next 是补齐 why 之后还会卡住的，一次说全，免得补一样冒一样
  if (hold.length) return { grade: GRADES[0], why: hold, next: cond };
  return cond.length ? { grade: GRADES[1], why: cond, next: [] } : { grade: GRADES[2], why: [], next: [] };
}

export function buildInputs({ month, cycleId, cutoff, mode = 'historical', facts, voice = [], snapshot, cards, supply, baseline, prior = [], opts = {} }) {
  const cut = new Date(cutoff).getTime();
  const items = [], gaps = [], errors = [];
  const seen = new Map();
  const consider = (slot, o, file, fileSha) => {
    // 协议对象必须有带时区的截至时间：没有就判断不了是不是事后才有的，不用
    if (!ISO_TZ.test(String(o.asOf ?? ''))) { errors.push(`${o.objectId ?? file} 的截至时间 asOf ${o.asOf ? `「${o.asOf}」不是带时区的 ISO 时间` : '没写'}：判断不了是否晚于截点`); return false; }
    const key = `${o.kind}:${o.objectId}@${o.revision}`, body = canonical(o);
    if (o.objectId && seen.has(key)) { if (seen.get(key) !== body) errors.push(`${key} 出现两份而且内容不同：先确认用哪一份`); return false; } // 同一份给了两次，只计一次
    seen.set(key, body);
    const late = o.asOf && new Date(o.asOf).getTime() > cut;
    const it = { slot, kind: o.kind ?? null, objectId: o.objectId ?? null, revision: o.revision ?? null, asOf: o.asOf ?? null, sourceMode: o.sourceMode ?? null, visibility: o.visibility ?? 'work', cycleId: o.cycleId ?? null, file, sha256: fileSha, used: !late, reason: late ? '截至时间晚于决策截点，未使用' : '' };
    items.push(it);
    return !late;
  };
  // 不是交接对象的输入文件（产品卡、供给、基线）：文件自己的截至时间晚于截点就整份不用
  const considerFile = (slot, data, file, fileSha) => {
    if (!data || typeof data !== 'object') { errors.push(`${file} 里不是对象或数组`); return false; }
    const asOf = data.asOf ?? null;
    if (asOf !== null && !ISO_TZ.test(String(asOf))) { errors.push(`${file} 的 asOf「${asOf}」不是带时区的 ISO 时间：判断不了是否晚于截点`); return false; }
    const late = asOf !== null && new Date(asOf).getTime() > cut;
    items.push({ slot, kind: null, objectId: null, revision: null, asOf, sourceMode: data?.sourceMode ?? null, visibility: data?.visibility ?? 'work', file, sha256: fileSha, used: !late, reason: late ? '截至时间晚于决策截点，未使用' : '' });
    return !late;
  };
  // 核对日期只到天，按北京时间比。早于截点当天算数；和截点同一天的，实时生成算数，历史回放证明不了先后，不算。
  // 没写或认不出日期的：实时生成算数；历史回放只有在导出文件自己写了截点之前的 asOf 时才算（导出那一刻已经是已核对）
  const cutDay = new Date(cut + 8 * 3600 * 1000).toISOString().slice(0, 10);
  const verifiedAfterCut = d => { const day = parseDay(d); return day === null ? mode !== 'live' && !cards?.data?.asOf : day > cutDay || (day === cutDay && mode !== 'live'); };

  // 1 时间线
  const timeline = { present: Boolean(facts), fingerprint: facts?.data?.inputFingerprint ?? null };
  if (facts) {
    // 时间线是必需输入，而且历史回放时底稿只能现取；晚于截点照用，但要写明校历是现值
    const tAsOf = facts.data?.generatedAt ?? null, tLate = mode !== 'live' && Boolean(tAsOf) && new Date(tAsOf).getTime() > cut; // 实时生成时底稿本来就在开工之后取
    items.push({ slot: 'timeline', kind: null, objectId: null, revision: null, asOf: tAsOf, sourceMode: facts.data?.sourceMode ?? null, visibility: 'work', file: facts.file, sha256: facts.sha, used: true, reason: tLate ? '生成时间晚于决策截点：校历按现值，可能含截点之后的修订' : '' });
    if (!tAsOf && mode !== 'live') gaps.push({ what: '时间线底稿没写生成时间', affects: '核实不了校历是不是截点当时的值；报告头要写明', canProceed: true, minimalFix: '有截点当时的底稿存档就换成存档' });
    if (tLate) gaps.push({ what: '时间线底稿的生成时间晚于决策截点', affects: '学校日期是现在的值，截点之后改过的日期分不出来；报告头要写明', canProceed: true, minimalFix: '有截点当时的底稿存档就换成存档' });
  } else {
    gaps.push({ what: '没有时间线底稿', affects: '第二、三章的学校节点和地区节奏写不了', canProceed: false, minimalFix: '取 strategy_facts 存成 facts.json 传给 --facts' });
    errors.push('没有时间线底稿：时间线是必需输入，没有就不做这期报告');
  }

  // 2 原声（企微语料分析）
  const findings = [];
  for (const v of voice) for (const o of objectsOf(v.data)) {
    if (o.kind !== 'voice_findings') continue;
    if (!consider('voice', o, v.file, v.sha)) continue;
    const p = o.payload || {};
    const people = l => new Set((l || []).map(e => e?.personId).filter(Boolean));
    const sup = people(p.supportEvidence), con = people(p.counterEvidence), both = new Set([...sup, ...con]).size; // 同一人两边都有只计一人
    const f = { objectId: o.objectId, revision: o.revision, audience: p.audience ?? null, statement: p.statement ?? null, uniqueCustomers: p.uniqueCustomers ?? null, denominator: p.denominator ?? null, direction: p.direction ?? 'unknown', supportPersons: sup.size, counterPersons: con.size, supportItems: (p.supportEvidence ?? []).length, counterItems: (p.counterEvidence ?? []).length, excluded: [p.excluded ?? []].flat().map(x => typeof x === 'string' ? x : x?.reason ?? x?.ref).filter(Boolean), toVerify: p.toVerify ?? [] };
    // 有分母才能说占比；方向未知只是不能说趋势，不影响等级
    f.observationOnly = f.denominator === null;
    if (typeof f.uniqueCustomers === 'number' && both > f.uniqueCustomers) errors.push(`${o.objectId} 支持与反例去重后的人数（${both}）超过去重客户数 ${f.uniqueCustomers}`);
    findings.push(f);
    // 协议没写 window 是采集时段还是适用时段：起点晚于截至时间时只可能是适用时段，标出来，不替来源解释
    const from = parseDay(p.window?.from), asOfDay = new Date(new Date(o.asOf).getTime() + 8 * 3600 * 1000).toISOString().slice(0, 10);
    if (from && from > asOfDay) gaps.push({ what: `原声 ${o.objectId} 的时间窗从 ${from} 开始，晚于它的截至日 ${asOfDay}`, affects: '这个窗口不是采集时段；话是什么时候说的不知道，报告里不写成窗口内的观察', canProceed: true, minimalFix: '请来源写明采集时段' });
    for (const g of o.gaps || []) gaps.push({ what: `原声 ${o.objectId}：${g.what}`, affects: g.affects, canProceed: g.canProceed !== false, minimalFix: g.minimalFix });
  }
  const voiceOut = { used: findings.length > 0, count: findings.length, observationOnly: findings.length > 0 && findings.every(f => f.observationOnly), findings };
  if (!findings.length) gaps.push({ what: '截点内没有企微语料分析的原声观察', affects: '第三章 04–06 层的购买判断只能是〔待验证假设〕；报告最高研究假设版', canProceed: true, minimalFix: 'S01 交一份 voice_findings（按客户去重、带分母或写明没有分母）' });
  else if (voiceOut.observationOnly) gaps.push({ what: '原声都没有分母', affects: '只能写「观察到」，不能写趋势和占比', canProceed: true, minimalFix: '同口径给出可用客户数（分母）' });

  // 3 经营快照
  let snapOut = { present: false, ok: false, comparable: false, comparisons: [] }, snapCalc = null;
  if (snapshot) {
    const o = objectsOf(snapshot.data).find(x => x.kind === 'business_snapshot') || snapshot.data;
    if (consider('snapshot', o, snapshot.file, snapshot.sha)) {
      snapCalc = checkSnapshot(o, opts);
      errors.push(...snapCalc.errors.map(e => `经营快照：${e}`));
      snapOut = { present: true, ok: snapCalc.ok, objectId: o.objectId ?? null, revision: o.revision ?? null, comparable: snapCalc.comparisons.some(c => c.level === 'comparable'), comparisons: snapCalc.comparisons.map(c => ({ base: c.base, level: c.level, notes: [...c.blocking, ...c.caution] })) };
      for (const c of snapCalc.comparisons) if (c.level !== 'comparable') gaps.push({ what: `经营快照「${c.base}」和本期${c.level === 'not-comparable' ? '不可比' : '只作参考'}`, affects: '用到这组比较的结论要降级，其余不受影响', canProceed: true, minimalFix: [...c.blocking, ...c.caution].join('；') });
      for (const n of snapCalc.notes) gaps.push({ what: `经营快照：${n}`, affects: '同比结论的印证份数', canProceed: true, minimalFix: '请来源核对两个基期是不是填了同一份数据' });
      for (const g of o.gaps || []) gaps.push({ what: `经营快照：${g.what}`, affects: g.affects, canProceed: g.canProceed !== false, minimalFix: g.minimalFix });
    }
  }
  if (!snapOut.present) gaps.push({ what: '截点内没有经营快照', affects: '第一章「差距」和「最重要的变化」里的经营数字写不了；不能用原声代替', canProceed: true, minimalFix: '来源系统给一份带口径、分渠道、已成熟人数的快照（本期截至同日，加去年同月或去年同一学业阶段至少一个；只有上月完整的，等级到不了可执行策略版）' });

  // 4 产品卡与供给
  const cardsInTime = cards ? considerFile('cards', cards.data, cards.file, cards.sha) : false;
  const c = cardsInTime ? loadCards(cards.data, { notAfter: verifiedAfterCut }) : null;
  const cardsOut = { present: Boolean(c), total: c?.total ?? 0, verified: (c?.verified ?? []).map(x => x.name), unverified: c?.unverified ?? [], verifiedLate: c?.verifiedLate ?? [] };
  if (cards && !cardsInTime) gaps.push({ what: '产品卡导出的截至时间晚于决策截点，整份没用', affects: '第五章卖点一律写「需确认产品能力」；报告最高研究假设版', canProceed: true, minimalFix: '换成截点之前导出的产品卡，或把截点改到导出之后' });
  else if (c?.verifiedLate.length) gaps.push({ what: `产品卡核对日期晚于决策截点（或与截点同日、证明不了先后）：${c.verifiedLate.join('、')}`, affects: '这几个产品在截点那一刻还是待核对，不能主推，卖点不能用', canProceed: true, minimalFix: '按截点当时的核对状态回放；要用就把截点改到核对之后' });
  if (cards && !cardsInTime) { /* 上面已记缺口 */ } else if (!c) gaps.push({ what: '没有产品卡', affects: '第五章卖点一律写「需确认产品能力」；报告最高研究假设版', canProceed: true, minimalFix: '导出飞书「产品SKU标准档案」传给 --cards' });
  else if (!c.verified.length) gaps.push({ what: `产品卡 ${c.total} 条全是待核对`, affects: '第五章卖点一律写「需确认产品能力」；报告最高研究假设版', canProceed: true, minimalFix: '常浩逐张核对，把核对状态改为已核对' });
  const hollow = (c?.verified ?? []).filter(v => v.hollow).map(v => v.name);
  if (hollow.length) gaps.push({ what: `产品卡标了已核对，但栏里还写着占位或待补，或者没有内容：${hollow.join('、')}`, affects: '真实报告里这些栏不能当事实，卖点写「需确认产品能力」；演示数据里照用，但报告头要写演示', canProceed: true, minimalFix: '常浩把占位栏填实后重新核对' });
  cardsOut.hollow = hollow;
  const supInTime = supply ? considerFile('supply', supply.data, supply.file, supply.sha) : false;
  const supUsable = supInTime && Boolean(supply.data.source) && Array.isArray(supply.data.items) && supply.data.items.length > 0;
  const sup = supUsable ? supply.data : null;
  const unknown = (sup?.items || []).filter(i => i && typeof i === 'object').flatMap(i => Object.entries(i).filter(([k, v]) => v === 'unknown' || v === null).map(([k]) => `${i.sku ?? i.scope ?? '全部'}·${k}`));
  const supplyOut = { present: Boolean(sup), source: sup?.source ?? null, unknown, items: sup?.items ?? [] };
  if (!sup) gaps.push({ what: supInTime ? '供给约束文件没写来源（source）或没有内容（items），当作没有' : supply ? '供给约束的截至时间晚于决策截点，没用' : '没有供给约束（师资档期、匹配时效、停售、报名期）', affects: '主推能不能接住不知道；不许对外承诺时效', canProceed: true, minimalFix: '固定约束读产品卡，当月临时约束问常浩一句，写成文件传给 --supply' });
  else if (unknown.length) gaps.push({ what: `供给关键项未知：${unknown.join('、')}`, affects: '相关机会只能写成条件性，不许承诺时效', canProceed: true, minimalFix: '供给侧给出可核实的排期记录' });

  // 5 活动基线
  const baseInTime = baseline ? considerFile('baseline', baseline.data, baseline.file, baseline.sha) : false;
  // 现取的活动基线只有取数时间（fetchedAt）。实时生成照用；历史回放时它是现在的促销表，不能代表截点当时，不用
  const fetchedLate = baseInTime && !baseline.data.asOf && mode !== 'live' && baseline.data.fetchedAt !== undefined && !(new Date(baseline.data.fetchedAt).getTime() <= cut); // 认不出的取数时间也证明不了，不用
  if (fetchedLate) Object.assign(items.at(-1), { used: false, reason: '截点之后现取的促销表，不能代表截点当时，未使用' });
  const b = baseInTime && !fetchedLate ? baseline.data : null;
  const baselineOut = { present: Boolean(b), month: b?.month ?? b?.baseMonth ?? null, isTargetMonth: Boolean(b) && (b.month ?? b.baseMonth) === month };
  if (!b) gaps.push({ what: baseline ? '活动基线的截至时间晚于决策截点，没用' : '没有活动基线', affects: '第六章按「现行活动未知」写', canProceed: true, minimalFix: baseline || mode !== 'live' ? '给一份截点之前存下的促销表（写明 asOf）；现在再取一次没有用' : '跑 product-context.mjs 取工作台「营销」里已录的月度促销' });
  else if (!baselineOut.isTargetMonth) gaps.push({ what: `活动基线是 ${baselineOut.month ?? '未知月份'} 的，不是 ${month}`, affects: '它不是本月已生效的活动，第六章要写明', canProceed: true, minimalFix: `在工作台「营销」录入 ${month} 的促销` });

  // 6 上期假设
  const priors = [];
  for (const p of prior) for (const o of objectsOf(p.data)) if (consider('prior', o, p.file, p.sha)) priors.push({ kind: o.kind ?? null, objectId: o.objectId ?? null, revision: o.revision ?? null, verdict: o.payload?.verdict ?? null, claim: o.payload?.originalClaimRef ?? null });
  if (!priors.length) gaps.push({ what: '没有上期假设或复盘结论', affects: '第八章写「首期，无上期对照」', canProceed: true, minimalFix: 'S10 交 review_finding，或给上期报告第八章' });

  const used = items.filter(i => i.used);
  const sourceMode = used.some(i => i.sourceMode === 'demo') ? 'demo' : mode;
  const visibility = used.reduce((a, i) => (VIS_RANK[i.visibility] ?? 0) > VIS_RANK[a] ? i.visibility : a, 'work');
  const dependsOn = used.filter(i => i.kind && i.objectId && Number.isInteger(i.revision)).map(i => ({ kind: i.kind, objectId: i.objectId, revision: i.revision }));
  // 周期编号跟上游走：没给就取原声和快照的；对不上就写进缺口，不替来源改
  const cycles = [...new Set(used.filter(i => ['voice', 'snapshot'].includes(i.slot) && i.cycleId).map(i => i.cycleId))];
  const cycle = cycleId ?? (cycles.length === 1 ? cycles[0] : null);
  if (cycles.length > 1 || (cycleId && cycles.length && !cycles.includes(cycleId))) gaps.push({ what: `周期编号对不上：上游是 ${cycles.join('、')}${cycleId ? `，--cycle 给的是 ${cycleId}` : ''}`, affects: '下游按周期编号归集时会找不到上游', canProceed: true, minimalFix: '和来源确认本期用哪个周期编号，再用 --cycle 指定' });
  const out = { generatedBy: 'inputs-check.mjs 2.2.0', month, cycleId: cycle, cutoff, sourceMode, visibility, items, dependsOn, timeline, voice: voiceOut, snapshot: snapOut, cards: cardsOut, supply: supplyOut, baseline: baselineOut, prior: priors, gaps, errors };
  out.grade = allowedGradeFromInputs(out);
  return { inputs: out, snapCalc, cards: c };
}

export function renderInputs(x) {
  const L = [`# 输入清单 · ${x.month}`, '', `周期：${x.cycleId ?? '—'}｜决策截点：${x.cutoff}｜数据性质：${x.sourceMode === 'demo' ? '**演示（含合成数据）**' : x.sourceMode}｜可见范围：${x.visibility}`, '',
    `**报告最高等级：${x.grade.grade}**${x.grade.why.length ? `（${x.grade.why.join('；')}）` : ''}。写完报告后 report-check.mjs 会带着主推 SKU 再判一次。`, ''];
  if (x.grade.next?.length) L.push(`补齐上面的只能升到${GRADES[1]}；要到${GRADES[2]}还得补：${x.grade.next.join('；')}。`, '');
  if (x.errors.length) L.push('## 输入本身的错误（先修）', '', ...x.errors.map(e => `- ${e}`), '');
  L.push('## 用了哪些、没用哪些', '', '| 类别 | 对象 | 截至 | 性质 | 用了吗 | 文件指纹 |', '|---|---|---|---|---|---|');
  const SLOT = { timeline: '时间线', voice: '原声', snapshot: '经营快照', cards: '产品卡', supply: '供给约束', baseline: '活动基线', prior: '上期假设' };
  for (const i of x.items) L.push(`| ${SLOT[i.slot]} | ${i.objectId ? `${i.objectId}@${i.revision}` : cell(i.file.split('/').pop())} | ${i.asOf ?? '—'} | ${i.sourceMode ?? '—'} | ${i.used ? '用了' : `**没用**：${i.reason}`} | ${i.sha256} |`);
  L.push('', '## 原声（企微语料分析）', '');
  if (!x.voice.count) L.push('- 没有。');
  for (const f of x.voice.findings) L.push(`- ${f.objectId}@${f.revision}：${cell(f.statement)}（人群：${cell(f.audience)}）。去重客户 ${f.uniqueCustomers ?? '未知'} 人，${f.excluded?.length ? `已排除：${cell(f.excluded.join('；'))}，` : ''}支持证据 ${f.supportItems} 条，反例 ${f.counterItems} 条${f.uniqueCustomers > f.supportItems + f.counterItems ? '（条数少于客户数：一条可能是一份问卷或汇总，不能当人数，人数看原声正文）' : ''}；分母 ${f.denominator ?? '无'}，方向 ${f.direction}${f.observationOnly ? '。**只作观察，不写占比和趋势**' : f.direction === 'unknown' ? '。可以写占比，**不写趋势**' : ''}`);
  L.push('', '## 经营快照', '', x.snapshot.present ? `- ${x.snapshot.objectId ?? ''}：详见 snapshot.md。${x.snapshot.comparisons.map(c => `「${c.base}」${({ comparable: '可比', 'reference-only': '只作参考', 'not-comparable': '不可比' })[c.level]}`).join('；')}` : '- 没有。');
  L.push('', '## 产品卡与供给', '', x.cards.present ? `- 产品卡 ${x.cards.total} 条：已核对 ${x.cards.verified.length} 条（${x.cards.verified.join('、') || '无'}），待核对 ${x.cards.unverified.length} 条。详见 product-cards.md。` : '- 没有产品卡。',
    x.supply.present ? `- 供给约束来源：${x.supply.source ?? '没写'}；未知项：${x.supply.unknown.join('、') || '无'}` : '- 没有供给约束。');
  L.push('', '## 活动基线', '', x.baseline.present ? `- 基线月份 ${x.baseline.month ?? '未知'}${x.baseline.isTargetMonth ? '，就是本月' : '，**不是本月**'}` : '- 没有。');
  L.push('', '## 上期假设', '', x.prior.length ? x.prior.map(p => `- ${p.objectId}@${p.revision}：${p.verdict ?? '未判'}`).join('\n') : '- 没有（首期）。');
  L.push('', '## 缺口', '', '| 缺什么 | 影响哪条结论 | 还能继续吗 | 最小补证 |', '|---|---|---|---|');
  for (const g of x.gaps) L.push(`| ${cell(g.what)} | ${cell(g.affects)} | ${g.canProceed ? '能' : '**不能**'} | ${cell(g.minimalFix)} |`);
  return L.join('\n') + '\n';
}

if (isMain(import.meta.url)) {
  const args = process.argv.slice(2);
  const one = k => many(k)[0] ?? null;
  const die = (m, code = 1) => { process.stderr.write(`${m}\n`); process.exit(code); };
  const many = k => { const out = []; let i; while ((i = args.indexOf(k)) >= 0) { const v = args.splice(i, 2)[1]; if (v === undefined || v.startsWith('--')) die(`${k} 后面没有写值`); out.push(v); } return out; };
  const month = one('--month'), cutoff = one('--cutoff'), outDir = one('--out-dir'), cycleId = one('--cycle'), mode = one('--mode') ?? 'historical';
  if (!/^\d{4}-\d{2}$/.test(month || '') || !outDir || !cutoff) die('用法：node inputs-check.mjs --month YYYY-MM --cutoff <ISO 时间> --out-dir <工作目录> [--cycle id] [--mode historical|live] [--facts f] [--voice f]... [--snapshot f] [--cards f] [--supply f] [--baseline f] [--prior f]...');
  if (Number.isNaN(new Date(cutoff).getTime()) || !/(Z|[+-]\d{2}:\d{2})$/.test(cutoff)) die(`--cutoff 要是带时区的 ISO 时间，现在是 ${cutoff}`);
  if (!['historical', 'live'].includes(mode)) die('--mode 只能是 historical 或 live（演示由输入对象的 sourceMode 决定，不用手写）');
  let r;
  try {
    const load = f => f ? { file: resolve(f), ...readJson(f) } : null;
    r = buildInputs({ month, cycleId, cutoff, mode, facts: load(one('--facts')), voice: expand(many('--voice')).map(load), snapshot: load(one('--snapshot')), cards: load(one('--cards')), supply: load(one('--supply')), baseline: load(one('--baseline')), prior: expand(many('--prior')).map(load),
      opts: { minMaturity: Number(one('--min-maturity') ?? 0.7), minN: Number(one('--min-n') ?? 30) } });
  } catch (e) { die(e.message, 2); }
  mkdirSync(outDir, { recursive: true });
  writeFileSync(join(outDir, 'inputs.json'), JSON.stringify(r.inputs, null, 2) + '\n');
  writeFileSync(join(outDir, 'inputs.md'), renderInputs(r.inputs));
  writeFileSync(join(outDir, 'product-cards.md'), renderCards(r.cards));
  if (r.snapCalc) { writeFileSync(join(outDir, 'snapshot-calc.json'), JSON.stringify(r.snapCalc, null, 2) + '\n'); writeFileSync(join(outDir, 'snapshot.md'), renderSnapshot(r.snapCalc)); }
  process.stdout.write(`已写入 ${join(outDir, 'inputs.md')}｜数据性质 ${r.inputs.sourceMode}｜报告最高等级：${r.inputs.grade.grade}${r.inputs.grade.why.length ? `（${r.inputs.grade.why.join('；')}）` : ''}｜缺口 ${r.inputs.gaps.length} 条${r.inputs.errors.length ? `｜**输入有错 ${r.inputs.errors.length} 条**` : ''}\n`);
  process.exit(r.inputs.errors.length ? 2 : 0);
}
