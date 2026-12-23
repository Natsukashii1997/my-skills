#!/usr/bin/env node
// 经营快照离线校验与分解（2.2.0，第 0 步）。只读、不联网、不用装包。
// 算数归程序：各渠道成熟转化率、汇总转化率，以及汇总变化里「结构变了」和「渠道内变了」各占多少。
// 判断归人和 AI：脚本只标出哪些比较不可比、未成熟、样本小，以及由此哪些结论不能下。
//
//   node snapshot-check.mjs <business_snapshot.json> [--out-dir <目录>] [--min-maturity 0.7] [--min-n 30]
//
// 输入：协议对象（kind=business_snapshot）或它的 payload。periods[] 每期：
//   { period: "标签", type?: 四种口径之一, stage?: "学业阶段", metricVersion?: "口径版本",
//     channels: [{ channel, inquiries, mature, converted }] }
//   数字缺失写 null（缺数），不要写 0（真实零）。
// 产出：snapshot-calc.json、snapshot.md。退出码：0 可用；2 快照本身有错（数字自相矛盾）；1 参数或文件错误。
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { isMain } from './is-main.mjs';

export const PERIOD_TYPES = {
  'last-full-month': '上月完整',
  'current-to-date': '本期截至同日',
  'same-month-last-year': '去年同月',
  'same-stage-last-year': '去年同一学业阶段',
};

// 标签里认得出口径就用，认不出要求显式写 type
export function inferType(label = '') {
  if (/去年同一?学业(窗口|阶段)/.test(label)) return 'same-stage-last-year';
  if (/去年同月/.test(label)) return 'same-month-last-year';
  if (/上月/.test(label)) return 'last-full-month';
  if (/截至同日|本月截至|本轮|本期|当前/.test(label)) return 'current-to-date';
  return null;
}

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const pct = v => (v === null ? '—' : `${(v * 100).toFixed(2)}%`);
const pp = v => (v === null ? '—' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)} 个百分点`);
const round = (v, d = 6) => (v === null ? null : Number(v.toFixed(d)));

export function periodStats(p, { minMaturity = 0.7, minN = 30 } = {}) {
  const errors = [], flags = [];
  const seen = new Set();
  const channels = (p.channels || []).map(c => {
    const name = c.channel;
    if (seen.has(name)) errors.push(`「${p.period}」渠道「${name}」重复出现`);
    seen.add(name);
    const missing = ['inquiries', 'mature', 'converted'].filter(k => c[k] === null || c[k] === undefined);
    for (const k of ['inquiries', 'mature', 'converted']) {
      if (c[k] === null || c[k] === undefined) continue;
      if (!isNum(c[k]) || c[k] < 0 || !Number.isInteger(c[k])) errors.push(`「${p.period}」「${name}」的 ${k} 不是非负整数：${JSON.stringify(c[k])}`);
    }
    if (isNum(c.converted) && isNum(c.mature) && c.converted > c.mature) errors.push(`「${p.period}」「${name}」转正 ${c.converted} 大于已成熟 ${c.mature}`);
    if (isNum(c.mature) && isNum(c.inquiries) && c.mature > c.inquiries) errors.push(`「${p.period}」「${name}」已成熟 ${c.mature} 大于咨询 ${c.inquiries}`);
    const usable = !missing.includes('mature') && !missing.includes('converted') && c.mature > 0;
    const rate = usable ? c.converted / c.mature : null;
    if (missing.length) flags.push({ code: usable ? 'MISSING_INQUIRIES' : 'MISSING', channel: name, text: `「${name}」缺 ${missing.join('、')}（缺数，不是零）：${usable ? '转化率照算，但成熟比例算不出' : '这一渠道不进转化率'}` });
    if (c.mature === 0) flags.push({ code: 'ZERO_DENOMINATOR', channel: name, text: `「${name}」已成熟为 0：没有可算的转化率` });
    else if (usable && c.mature < minN) flags.push({ code: 'SMALL_N', channel: name, text: `「${name}」已成熟只有 ${c.mature} 人（低于 ${minN}）：转化率波动大，只作参考` });
    return { channel: name, inquiries: c.inquiries ?? null, mature: c.mature ?? null, converted: c.converted ?? null, rate: round(rate), usable };
  });
  if (!channels.length) errors.push(`「${p.period}」没有任何渠道数据`);
  const ok = channels.filter(c => c.usable);
  const sum = k => ok.reduce((a, c) => a + c[k], 0);
  const mature = sum('mature'), converted = sum('converted');
  const inqAll = channels.every(c => isNum(c.inquiries)) ? channels.reduce((a, c) => a + c.inquiries, 0) : null;
  const inqOk = ok.every(c => isNum(c.inquiries)) ? sum('inquiries') : null;
  const maturity = inqOk ? mature / inqOk : null;
  if (maturity !== null && maturity < minMaturity) flags.push({ code: 'IMMATURE', text: `已成熟只占咨询的 ${pct(maturity)}（低于 ${pct(minMaturity)}）：这一期的转化率只代表已成熟的人，不判趋势` });
  if (ok.length && maturity === null) flags.push({ code: 'MATURITY_UNKNOWN', text: '有渠道缺咨询数：成熟比例算不出，不知道这一期成熟没有' });
  const type = p.type || inferType(p.period);
  if (!type) errors.push(`「${p.period}」没写口径 type，标签里也认不出（${Object.keys(PERIOD_TYPES).join(' / ')}）`);
  else if (!PERIOD_TYPES[type]) errors.push(`「${p.period}」的 type 不认识：${type}`);
  return {
    period: p.period, type, typeLabel: PERIOD_TYPES[type] || null, stage: p.stage ?? null, metricVersion: p.metricVersion ?? null,
    channels, inquiries: inqAll, mature, converted, rate: mature > 0 ? round(converted / mature) : null,
    maturity: round(maturity), immature: flags.some(f => f.code === 'IMMATURE'), errors, flags,
  };
}

// 汇总转化率的变化 = 结构变化（各渠道占比变了）+ 渠道内变化（同一渠道转化率变了），两项相加等于总变化。
// 每个渠道的结构贡献按「它的转化率和基期汇总差多少」算：占比此消彼长，不减汇总的话，占比下降的渠道会被记成拖累全部、占比上升的反而记成帮忙。
// solo：别的渠道都停在基期、只让这个渠道变成本期的样子，汇总会变多少。看主次用它；各渠道的 solo 相加不等于总变化。
// 权重用已成熟人数占比。只在两期都有、都算得出转化率的渠道上分解；渠道增减的部分记为 residual。
export function decompose(base, cur) {
  const b = new Map(base.channels.filter(c => c.usable).map(c => [c.channel, c]));
  const c = new Map(cur.channels.filter(x => x.usable).map(x => [x.channel, x]));
  const common = [...c.keys()].filter(k => b.has(k));
  const onlyBase = [...b.keys()].filter(k => !c.has(k)), onlyCur = [...c.keys()].filter(k => !b.has(k));
  if (!common.length || base.rate === null || cur.rate === null) return null;
  const total = cur.rate - base.rate;
  let mix = 0, within = 0;
  const rows = common.map(k => {
    const w0 = b.get(k).mature / base.mature, w1 = c.get(k).mature / cur.mature;
    const r0 = b.get(k).rate, r1 = c.get(k).rate;
    const m = (w1 - w0) * (r0 - base.rate), w = w1 * (r1 - r0);
    mix += m; within += w;
    return { channel: k, shareBase: round(w0), shareCur: round(w1), rateBase: r0, rateCur: r1, mix: round(m), within: round(w) };
  });
  const solo = [...new Set([...b.keys(), ...c.keys()])].map(k => {
    const mature = base.mature - (b.get(k)?.mature ?? 0) + (c.get(k)?.mature ?? 0), converted = base.converted - (b.get(k)?.converted ?? 0) + (c.get(k)?.converted ?? 0);
    return { channel: k, effect: mature > 0 ? round(converted / mature - base.rate) : null, matureBase: b.get(k)?.mature ?? 0, matureCur: c.get(k)?.mature ?? 0 };
  }).sort((x, y) => Math.abs(y.effect ?? 0) - Math.abs(x.effect ?? 0));
  return { total: round(total), mix: round(mix), within: round(within), residual: round(total - mix - within), rows, solo, onlyBase, onlyCur };
}

// 两期能不能比：不可比 / 只作参考 / 可比
export function comparability(base, cur) {
  const blocking = [], caution = [];
  if (base.metricVersion && cur.metricVersion && base.metricVersion !== cur.metricVersion) blocking.push(`口径版本不同（${base.metricVersion} / ${cur.metricVersion}）：先做同口径重算，否则不可比`);
  else if (Boolean(base.metricVersion) !== Boolean(cur.metricVersion)) caution.push('只有一期写了口径版本：是不是同一口径核实不了');
  if (base.type === 'same-stage-last-year' && base.stage && cur.stage && base.stage !== cur.stage) blocking.push(`标签写「同一学业阶段」，两期写的阶段却不同（「${base.stage}」 / 「${cur.stage}」）：先核对阶段`);
  if (base.type === 'same-month-last-year') {
    if (base.stage && cur.stage && base.stage !== cur.stage) blocking.push(`校历错位：去年同月处在「${base.stage}」，本期处在「${cur.stage}」，同月同比不能直接比，改用去年同一学业阶段`);
    else if (!base.stage || !cur.stage) caution.push('没写两期各自的学业阶段：同月同比可能校历错位，只作参考');
  }
  if (base.type === 'last-full-month' && cur.type === 'current-to-date') caution.push('整月和截至同日的时间长度不同：只能比转化率，不能比人数');
  if ([base, cur].some(p => p.flags.some(f => f.code === 'MATURITY_UNKNOWN'))) caution.push('有一期成熟比例算不出：转化率只作参考');
  if (base.immature || cur.immature) caution.push('有一期未成熟：转化率只作参考');
  if (base.maturity !== null && cur.maturity !== null && Math.abs(base.maturity - cur.maturity) > 0.1) caution.push(`两期成熟比例差 ${pp(cur.maturity - base.maturity)}：分母成熟度不一致，转化率只作参考`);
  const small = [...base.flags, ...cur.flags].filter(f => f.code === 'SMALL_N').map(f => f.channel);
  if (small.length) caution.push(`小样本渠道：${[...new Set(small)].join('、')}`);
  const missing = [...base.flags, ...cur.flags].filter(f => f.code === 'MISSING' || f.code === 'ZERO_DENOMINATOR').map(f => f.channel);
  if (missing.length) caution.push(`缺数渠道不在比较里：${[...new Set(missing)].join('、')}`);
  return { level: blocking.length ? 'not-comparable' : caution.length ? 'reference-only' : 'comparable', blocking, caution };
}

const LEVEL = { comparable: '可比', 'reference-only': '只作参考', 'not-comparable': '不可比' };
const TOL = 0.005; // 半个百分点以内当作没变

export function checkSnapshot(input, opts = {}) {
  const payload = input?.payload ?? input ?? {};
  const meta = input?.payload ? { objectId: input.objectId, revision: input.revision, asOf: input.asOf, sourceMode: input.sourceMode } : {};
  const errors = [];
  if (typeof payload !== 'object') return { meta, metricDefinition: null, fulfillment: null, periods: [], comparisons: [], notes: [], errors: ['快照不是对象'], ok: false };
  if (!Array.isArray(payload.periods) || !payload.periods.length) errors.push('没有 periods');
  if (!payload.metricDefinition) errors.push('没有 metricDefinition（指标口径说明）');
  const rawPeriods = Array.isArray(payload.periods) ? payload.periods : [];
  const goodPeriods = rawPeriods.filter(p => p && typeof p === 'object' && (p.channels === undefined || (Array.isArray(p.channels) && p.channels.every(c => c && typeof c === 'object'))));
  if (goodPeriods.length !== rawPeriods.length) errors.push('periods 或 channels 里有不是对象的项');
  const periods = goodPeriods.map(p => periodStats(p, opts));
  for (const p of periods) errors.push(...p.errors);
  const cur = periods.find(p => p.type === 'current-to-date') || null;
  if (periods.length && !cur) errors.push('没有「本期截至同日」这一期（type=current-to-date），没法做比较');
  const comparisons = [];
  if (cur) for (const base of periods) {
    if (base === cur) continue;
    const comp = comparability(base, cur), d = decompose(base, cur);
    const verdicts = [];
    if (comp.level === 'not-comparable') verdicts.push({ allow: false, text: `「${base.period}」和本期不可比，不能据此下任何变化结论：${comp.blocking.join('；')}` });
    else if (d) {
      const hedge = comp.level === 'reference-only' ? '（只作参考）' : '';
      // 渠道内变化的合计会互相抵消，「渠道内没变」必须逐个渠道看
      const moved = d.rows.filter(x => Math.abs(x.rateCur - x.rateBase) >= TOL);
      const list = moved.map(x => `${x.channel} ${pct(x.rateBase)} → ${pct(x.rateCur)}`).join('；');
      const small = v => Math.abs(v) < TOL;
      const mainly = d.onlyBase.length || d.onlyCur.length ? '主要' : '全部';
      if (small(d.total) && small(d.mix) && small(d.within) && !moved.length) verdicts.push({ allow: true, text: `汇总成熟转化率基本没变（${pp(d.total)}）${hedge}` });
      else if (small(d.total) && small(d.mix) && small(d.within) && !(moved.some(x => x.rateCur > x.rateBase) && moved.some(x => x.rateCur < x.rateBase))) verdicts.push(
        { allow: true, text: `汇总成熟转化率基本没变（${pp(d.total)}）。个别渠道有变化，但占比小，没有影响汇总：${moved.map(x => `${x.channel} ${pct(x.rateBase)} → ${pct(x.rateCur)}（占已成熟 ${pct(x.shareCur)}）`).join('；')}${hedge}` });
      else if (small(d.total)) verdicts.push(
        { allow: true, text: `汇总成熟转化率合计基本没变（${pp(d.total)}），但这是抵消出来的：结构变化 ${pp(d.mix)}，渠道内变化 ${pp(d.within)}${moved.length ? `；渠道内转化率变了的有：${list}` : ''}${hedge}` },
        { allow: false, text: '不能说「转化没有变化」：合计不动，下面的结构或渠道在动' });
      else if (!moved.length && !small(d.mix)) verdicts.push(
        { allow: true, text: `汇总成熟转化率 ${pp(d.total)}，${mainly}来自渠道结构变化（${pp(d.mix)}），各渠道内部转化率基本没变（${pp(d.within)}）${hedge}` },
        { allow: false, text: '不能把汇总转化率的变化说成「用户更难成交了」或「转化变差了」：同一渠道里的转化率没有变' });
      else {
        verdicts.push({ allow: true, text: small(d.mix)
          ? `汇总成熟转化率 ${pp(d.total)}，主要来自渠道内部转化率变化（${pp(d.within)}），结构影响很小（${pp(d.mix)}）${hedge}`
          : `汇总成熟转化率 ${pp(d.total)}：结构变化 ${pp(d.mix)}，渠道内变化 ${pp(d.within)}${hedge}` });
        if (moved.length) verdicts.push({ allow: true, text: `渠道内转化率变了的有：${list}${hedge}` });
        if (small(d.within) && moved.length) verdicts.push({ allow: false, text: '不能说「各渠道转化率没变」：渠道内合计接近零是几个渠道互相抵消的结果' });
      }
      // 主次：和总变化同方向的渠道，按「只变它一个」的影响排
      const drivers = small(d.total) ? [] : d.solo.filter(x => x.effect !== null && Math.sign(x.effect) === Math.sign(d.total) && !small(x.effect));
      if (drivers.length) verdicts.push({ allow: true, text: `只让一个渠道变、其余停在基期来看，影响从大到小：${drivers.map(x => `${x.channel}（已成熟 ${x.matureBase} → ${x.matureCur} 人）${pp(x.effect)}`).join('；')}。说主因按这个顺序，几项相加不等于总变化${hedge}` });
      if (moved.some(x => x.rateCur > x.rateBase) && moved.some(x => x.rateCur < x.rateBase)) verdicts.push({ allow: false, text: '各渠道方向不一致，不能用一句「转化变好了」或「转化变差了」概括，要分渠道说' });
      if (d.onlyBase.length || d.onlyCur.length) verdicts.push({ allow: false, text: `渠道有增减（只在基期：${d.onlyBase.join('、') || '无'}；只在本期：${d.onlyCur.join('、') || '无'}），这部分影响 ${pp(d.residual)} 没法归到结构或渠道内` });
      if (base.type === 'last-full-month' && cur.type === 'current-to-date') verdicts.push({ allow: false, text: '不能拿整月人数和截至同日的人数比多少' });
    } else verdicts.push({ allow: false, text: `「${base.period}」和本期没有共同的、算得出转化率的渠道，分解不了` });
    comparisons.push({ base: base.period, baseType: base.type, current: cur.period, level: comp.level, blocking: comp.blocking, caution: comp.caution, decomposition: d, verdicts });
  }
  // 两个基期的数字一模一样：多半是同一份数据填了两栏，只能当一份证据
  const same = [], sig = p => JSON.stringify(p.channels.map(c => [c.channel, c.inquiries, c.mature, c.converted]).sort((a, b) => String(a[0]).localeCompare(String(b[0]))));
  const bases = periods.filter(p => p !== cur && p.channels.length);
  bases.forEach((p, i) => bases.slice(i + 1).forEach(q => { if (sig(p) === sig(q)) same.push(`「${p.period}」和「${q.period}」的数字完全相同：只当一份证据，不能说两个口径都印证`); }));
  return { meta, metricDefinition: payload.metricDefinition ?? null, fulfillment: payload.fulfillment ?? null, periods, comparisons, notes: same, errors, ok: errors.length === 0 };
}

export function renderSnapshot(r) {
  const L = ['# 经营快照核对', ''];
  if (r.meta.objectId) L.push(`来源对象：${r.meta.objectId}@${r.meta.revision}｜截至 ${r.meta.asOf}｜${r.meta.sourceMode === 'demo' ? '**合成演示数据**' : r.meta.sourceMode}`, '');
  L.push(`指标口径：${r.metricDefinition ?? '（没写）'}`, '', '转化率 = 转正 ÷ 已成熟人数。数字全部由 `snapshot-check.mjs` 计算，报告里引用这里的数，不另算。', '');
  if (r.errors.length) L.push('## 快照本身的错误（先修快照，下面的数不能用）', '', ...r.errors.map(e => `- ${e}`), '');
  L.push('## 各期各渠道', '');
  for (const p of r.periods) {
    L.push(`### ${p.period}（${p.typeLabel ?? '口径未知'}${p.stage ? `｜学业阶段：${p.stage}` : ''}${p.metricVersion ? `｜口径版本 ${p.metricVersion}` : ''}）`, '',
      '| 渠道 | 咨询 | 已成熟 | 转正 | 成熟转化率 | 占已成熟 |', '|---|---|---|---|---|---|');
    for (const c of p.channels) L.push(`| ${c.channel} | ${c.inquiries ?? '缺'} | ${c.mature ?? '缺'} | ${c.converted ?? '缺'} | ${pct(c.rate)} | ${c.usable && p.mature ? pct(c.mature / p.mature) : '—'} |`);
    L.push(`| **合计** | ${p.inquiries ?? '缺'} | ${p.mature} | ${p.converted} | ${pct(p.rate)} | 100.00% |`, '',
      `已成熟占咨询：${pct(p.maturity)}${p.immature ? '（**未成熟**）' : ''}`);
    if (p.flags.length) L.push('', ...p.flags.map(f => `- ${f.text}`));
    L.push('');
  }
  L.push('## 和本期比', '', '「本期」是快照截至日那一刻的观测，不等于目标月。目标月还没开始时，目标月自己的差距写「不知道」。', '');
  if (r.notes.length) L.push(...r.notes.map(n => `- ${n}`), '');
  for (const c of r.comparisons) {
    L.push(`### ${c.base} → ${c.current}：${LEVEL[c.level]}`, '');
    for (const x of [...c.blocking, ...c.caution]) L.push(`- ${x}`);
    const d = c.decomposition;
    if (d && c.level !== 'not-comparable') {
      L.push('', '| 渠道 | 占比（基期 → 本期） | 转化率（基期 → 本期） | 结构变化贡献 | 渠道内变化贡献 | 只变这个渠道，汇总变多少 |', '|---|---|---|---|---|---|');
      for (const x of d.rows) L.push(`| ${x.channel} | ${pct(x.shareBase)} → ${pct(x.shareCur)} | ${pct(x.rateBase)} → ${pct(x.rateCur)} | ${pp(x.mix)} | ${pp(x.within)} | ${pp(d.solo.find(s => s.channel === x.channel)?.effect ?? null)} |`);
      L.push(`| **合计** | | | ${pp(d.mix)} | ${pp(d.within)} | （不可相加）|`, '', `汇总变化 ${pp(d.total)} = 结构变化 ${pp(d.mix)} + 渠道内变化 ${pp(d.within)}${Math.abs(d.residual) > 1e-9 ? ` + 渠道增减 ${pp(d.residual)}` : ''}`);
    }
    L.push('', '能下的结论：', ...(c.verdicts.filter(v => v.allow).map(v => `- ${v.text}`)), '', '不能下的结论：', ...(c.verdicts.filter(v => !v.allow).map(v => `- ${v.text}`)));
    if (!c.verdicts.some(v => !v.allow)) L.push('- （脚本没有额外限制；业务上的因果仍要另找证据）');
    L.push('');
  }
  if (r.fulfillment) L.push('## 履约信息（原样）', '', '```json', JSON.stringify(r.fulfillment, null, 2), '```', '');
  return L.join('\n');
}

if (isMain(import.meta.url)) {
  const args = process.argv.slice(2);
  const flag = k => { const i = args.indexOf(k); return i >= 0 ? args.splice(i, 2)[1] : null; };
  const outDir = flag('--out-dir'), minMaturity = Number(flag('--min-maturity') ?? 0.7), minN = Number(flag('--min-n') ?? 30);
  const file = args[0];
  if (!file) { process.stderr.write('用法：node snapshot-check.mjs <business_snapshot.json> [--out-dir 目录] [--min-maturity 0.7] [--min-n 30]\n'); process.exit(1); }
  let input;
  try { input = JSON.parse(readFileSync(file, 'utf8')); } catch (e) { process.stderr.write(`读不了 ${file}：${e.message}\n`); process.exit(1); }
  const r = checkSnapshot(input, { minMaturity, minN });
  const md = renderSnapshot(r);
  if (outDir) { mkdirSync(outDir, { recursive: true }); writeFileSync(join(outDir, 'snapshot-calc.json'), JSON.stringify(r, null, 2)); writeFileSync(join(outDir, 'snapshot.md'), md); }
  process.stdout.write(md + '\n');
  process.exit(r.ok ? 0 : 2);
}
