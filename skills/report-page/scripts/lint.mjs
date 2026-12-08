#!/usr/bin/env node
// 报告长页结构检查：按 SKILL.md 的规则查一份报告（源文件或 build.mjs 生成的单文件都行），只读不改。
// 用法：node lint.mjs <报告.html> [--final]
//   --final  交付前用：还没内联组件库（没跑 build.mjs）就算不通过
// ❌ 不通过：导航和章节对不上；某节没有 h2 或没有视觉锚点；图注没以「图 N / 表 N」开头或编号不连续；
//            首屏没有 h1；标题比建议长度（h1 24 字、h2 20 字、图前观点 24 字）多 10 字以上；h1 / h2 没高亮关键词（<mark>）或高亮不止一处；
//            一节两张以上数据图时，某张图前面没有图前观点；
//            data-viz 的数据不是合法 JSON、组件名不认识、缺必填字段；画板（data-board）和场景图（data-kind="scene"）没写「示意」；
//            场景图没写画的是哪块真实界面或场合（data-surface，画板算写了）；RK.timeline 调用里的 seconds 超过 20；
//            雷达图图注没写怎么归一；首屏没有证据图或数字列、没有口径行；标题上方挂小标签（kicker / eyebrow）；远程图片；
//            --final 时：还有「【待填」、没有「可视化方案」或「规则对照」或只有标记没有内容、规则对照有行没写做到了没有、没内联组件库
// ⚠️ 提示：h2 太短像标签；标题超过建议长度、标题里有分号；seconds 不是数字常量；有 <img>；没有讲数字边界的一节；正文讲到界面却没有画板；一节放了两张以上场景图、正文（折叠区外）超过 5 张数据图；留着参考页的「示例数据」
// 退出码：0 通过（可以有提示）；1 有不通过；2 用法错误。
import { readFileSync } from 'node:fs';

const args = process.argv.slice(2), final = args.includes('--final'), file = args.find(a => !a.startsWith('--'));
if (!file) { console.error('用法：node lint.mjs <报告.html> [--final]'); process.exit(2); }
const raw = readFileSync(file, 'utf8');
// 内联进来的组件库（无属性的 <script> / <style>）不算报告内容，先去掉；数据块 <script type="application/json"> 保留
const html = raw.replace(/<script>[\s\S]*?<\/script>/g, '').replace(/<style>[\s\S]*?<\/style>/g, '');
// 去标签时补一个空格：「<b>图 1</b>5 / 8…」不能被读成「图 15」
const text = s => s.replace(/<script[\s\S]*?<\/script>/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
const fails = [], warns = [];

// 组件和必填字段（和 kit.js 的渲染器一一对应；加组件时两边一起加）
const NEED = {
  units: ['total', 'parts'], graph: ['nodes', 'edges'], states: ['main'],
  flow: ['columns', 'steps'], compare: ['a', 'b', 'metrics'], roadmap: ['phases', 'lanes', 'items'],
  scorecard: ['rows'], bars: ['items'],
  line: ['x', 'series'], donut: ['groups'], heatmap: ['rows', 'cols', 'values'], radar: ['axes', 'series']
};
// 场景图没有组件：每份报告按任务现画（SVG / HTML），这里只查它标没标“示意”

// 导航 ↔ 章节
const navBlock = (html.match(/<nav\b[^>]*>([\s\S]*?)<\/nav>/) || [])[1] || '';
const navIds = [...navBlock.matchAll(/href="#([\w-]+)"/g)].map(m => m[1]);
const secs = [...html.matchAll(/<section\b[^>]*class="[^"]*\bsec\b[^"]*"[^>]*id="([\w-]+)"[^>]*>([\s\S]*?)(?=<section\b[^>]*class="[^"]*\bsec\b|<\/main>|<footer\b)/g)].map(m => ({ id: m[1], body: m[2] }));
if (!navIds.length) fails.push('顶栏没有章节导航（<nav> 里的 #锚点）');
if (!secs.length) fails.push('没有找到章节（<section class="sec" id="…">）');
for (const id of navIds) if (!secs.some(s => s.id === id)) fails.push(`导航指向 #${id}，但没有这一节`);
for (const s of secs) if (!navIds.includes(s.id)) fails.push(`#${s.id} 这一节不在导航里`);
if (secs.map(s => s.id).filter(id => navIds.includes(id)).join() !== navIds.filter(id => secs.some(s => s.id === id)).join()) fails.push('导航顺序和章节顺序不一致');

// 标题：一个标题只放一个观点，关键词高亮一处（SKILL.md 第四步）。还是占位的不查，交给「【待填」那一条
const vis = s => [...text(s)].filter(c => /[\p{L}\p{N}]/u.test(c)).length;
// 字数是建议，不是死线：超过建议长度只提示，明显过长（多 10 字以上）才拦；分号、高亮个数这种确定是错的直接拦
const head = (where, inner, max, mark) => {
  if (/【待填/.test(inner)) return;
  const t = text(inner), n = vis(inner), k = (inner.match(/<mark\b/g) || []).length;
  if (n > max + 10) fails.push(`${where}「${t}」${n} 字，太长了（建议 ${max} 字以内）：只留一个判断，解释挪进副标题`);
  else if (n > max) warns.push(`${where}「${t}」${n} 字，比建议的 ${max} 字长：看看是不是塞了两个观点`);
  if (/[；;]/.test(t)) warns.push(`${where}「${t}」里有分号：如果是串了几个观点，只留一个，其余挪进副标题或正文`);
  if (mark && !k) fails.push(`${where}「${t}」没有高亮：把最关键的那个词放进 <mark>`);
  if (mark && k > 1) fails.push(`${where}「${t}」高亮了 ${k} 处：只留最关键的一处`);
};
const heroRe = /<header\b[^>]*class="[^"]*\bhero\b[^"]*"[^>]*>([\s\S]*?)<\/header>/;
const h1 = (((html.match(heroRe) || [])[1] || '').match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/) || [])[1];
if (h1 == null) fails.push('首屏没有论点（hero 里的 h1）：首屏第一句就是这份报告的核心判断');
else head('首屏论点', h1, 24, true);
for (const m of html.matchAll(/<h3\b[^>]*class="[^"]*\bpt\b[^"]*"[^>]*>([\s\S]*?)<\/h3>/g)) head('图前观点', m[1], 24, false);

// 去掉折叠区（<details>，可嵌套）里的内容，只留正文
const outsideDetails = body => {
  let out = '', depth = 0, i = 0, m; const re = /<details\b[^>]*>|<\/details>/g;
  while ((m = re.exec(body))) { if (depth === 0) out += body.slice(i, m.index); depth = Math.max(0, depth + (m[0][1] === '/' ? -1 : 1)); i = re.lastIndex; }
  return depth === 0 ? out + body.slice(i) : out;
};
for (const s of secs) {
  const h2 = s.body.match(/<h2\b[^>]*>([\s\S]*?)<\/h2>/);
  if (!h2) { fails.push(`#${s.id} 没有 h2 结论句`); continue; }
  const t = text(h2[1]);
  if ([...t].length <= 6) warns.push(`#${s.id} 的标题「${t}」太短，像标签不像结论`);
  head(`#${s.id} 的标题`, h2[1], 20, true);
  if (!/<figure\b|class="concl"|class="chk"/.test(s.body)) fails.push(`#${s.id}「${t}」没有视觉锚点（figure / 结论清单 / 待确认清单）`);
  // 图前观点：一节两张以上数据图（图注以「图」开头、不是场景图），每张图前先用一句话说它证明了什么
  const seq2 = [...s.body.matchAll(/<figure\b[\s\S]*?<\/figure>|<h3\b[^>]*class="[^"]*\bpt\b/g)].map(m => m[0]);
  const isData = f => /^<figure/.test(f) && !/^<figure\b[^>]*data-kind="scene"/.test(f) && /^图/.test(text((f.match(/<figcaption\b[^>]*>([\s\S]*?)<\/figcaption>/) || [])[1] || ''));
  const nData = seq2.filter(isData).length;
  // 放进折叠区（<details>）的补充验证不算在正文里
  const nShown = [...outsideDetails(s.body).matchAll(/<figure\b[\s\S]*?<\/figure>/g)].map(m => m[0]).filter(isData).length;
  if (nShown > 5) warns.push(`#${s.id} 正文放了 ${nShown} 张数据图：只留直接支撑本节结论的，补充验证放节末折叠区，明细挪进附录`);
  if (nData >= 2) { let pt = false; for (const f of seq2) { if (!/^<figure/.test(f)) { pt = true; continue; } if (isData(f) && !pt) fails.push(`#${s.id}：${(text(f.match(/<figcaption\b[^>]*>([\s\S]*?)<\/figcaption>/)[1]).match(/^图\s*\d+/) || ['一张图'])[0]} 前面没有图前观点（<h3 class="pt">）：一节两张以上数据图时，每张图前先用一句话说它证明了什么`); pt = false; } }
}

// 标题上方的小标签（impeccable 禁用，SKILL.md 第四步）
if (/class="[^"]*\b(kicker|eyebrow|no)\b/.test(html)) fails.push('标题上方挂了小标签（kicker / eyebrow / .no）：删掉，让标题自己说话；节号写在 h2 的 data-n 上');

// 图注编号（图和表共用一套编号）
let seq = 0;
for (const f of html.matchAll(/<figure\b[\s\S]*?<\/figure>/g)) {
  const cap = f[0].match(/<figcaption\b[^>]*>([\s\S]*?)<\/figcaption>/);
  if (!cap) { fails.push(`有一张图没有图注：${text(f[0]).slice(0, 30)}…`); continue; }
  const m = text(cap[1]).match(/^(图|表)\s*(\d+)/);
  if (!m) { fails.push(`图注没以「图 N / 表 N」开头：${text(cap[1]).slice(0, 30)}…`); continue; }
  if (+m[2] !== ++seq) fails.push(`图表编号不连续：第 ${seq} 张写成了 ${m[1]} ${m[2]}`);
}

// 数据驱动的组件
for (const m of html.matchAll(/data-viz="([\w-]+)"[^>]*>\s*<script type="application\/json">([\s\S]*?)<\/script>/g)) {
  const [, type, raw] = m;
  let spec; try { spec = JSON.parse(raw); } catch (e) { fails.push(`组件 ${type} 的数据不是合法 JSON：${e.message}`); continue; }
  if (!NEED[type]) { fails.push(`不认识的组件：${type}（要先在 kit.js 加渲染器、在这里登记必填字段）`); continue; }
  for (const k of NEED[type]) if (spec[k] == null) fails.push(`组件 ${type} 缺必填字段 ${k}`);
}
// 雷达图各轴量纲不同，必须先归一，并在图注里写怎么归一（SKILL.md 第五步）
for (const f of html.matchAll(/<figure\b[^>]*data-viz="radar"[\s\S]*?<\/figure>/g)) {
  const cap = (f[0].match(/<figcaption\b[^>]*>([\s\S]*?)<\/figcaption>/) || [])[1] || '';
  if (!/归一/.test(text(cap))) fails.push('雷达图的图注没写怎么归一（如“各轴除以三人里的最大值”）');
}
// 画板和场景图：示意的内容要标出来（SKILL.md 第五步）
for (const f of html.matchAll(/<figure\b[^>]*>[\s\S]*?<\/figure>/g)) {
  const tag = f[0].match(/<figure\b[^>]*>/)[0], cap = text((f[0].match(/<figcaption\b[^>]*>([\s\S]*?)<\/figcaption>/) || [])[1] || '');
  const board = tag.match(/data-board="([^"]*)"/);
  if (board && !/示意|截图/.test(board[1])) fails.push(`画板「${(tag.match(/data-title="([^"]*)"/) || [])[1] || ''}」的 data-board 没写“示意”（真实截图写“截图”）`);
  if (/data-kind="scene"/.test(tag) && !/示意|截图/.test(cap + (board ? board[1] : ''))) fails.push(`场景图没写“示意”：${cap.slice(0, 24)}…（图注或画板说明里写明哪些是示意）`);
  if (/data-kind="scene"/.test(tag) && !board && !/data-surface="[^"]+"/.test(tag)) fails.push(`场景图没写画的是哪块真实界面或场合：${cap.slice(0, 24)}…（figure 上加 data-surface，如「班主任的企微电脑端会话窗口」；泳道、时间轴是结构图，不是场景图）`);
}
for (const s of secs) { const n = (s.body.match(/<figure\b[^>]*data-kind="scene"/g) || []).length; if (n > 1) warns.push(`#${s.id} 放了 ${n} 张场景图：讲场景的节一张核心场景图就够`); }
// 时间轴演示是压缩的：整段 10–20 秒（组件库自带的播放器代码不算）
for (const sc of raw.matchAll(/<script\b(?![^>]*application\/json)[^>]*>([\s\S]*?)<\/script>/g)) {
  if (/RK\.timeline = \(/.test(sc[1])) continue;
  for (const call of sc[1].matchAll(/RK\.timeline\s*\(/g)) {
    // 取到这次调用的右括号为止（按括号配对），只在这一段里找 seconds
    let d = 0, j = call.index + call[0].length - 1;
    for (; j < sc[1].length; j++) { const c = sc[1][j]; if (c === '(') d++; else if (c === ')' && --d === 0) break; }
    const v = (sc[1].slice(call.index, j + 1).match(/\bseconds\s*:\s*([^,}\n]+)/) || [])[1];
    if (v == null) continue;
    if (!/^\d+(\.\d+)?$/.test(v.trim())) warns.push(`时间轴的 seconds 不是数字（${v.trim()}），检查不了：演示整段要在 20 秒以内`);
    else if (+v > 20) fails.push(`时间轴演示 ${v.trim()} 秒，超过 20 秒：演示是压缩的，整段 10–20 秒走完，不按真实时长`);
  }
}
const vizCount = (html.match(/data-viz="/g) || []).length, specCount = (html.match(/data-viz="[\w-]+"[^>]*>\s*<script type="application\/json">/g) || []).length;
if (vizCount !== specCount) fails.push(`有 ${vizCount - specCount} 个 data-viz 后面没紧跟数据（<script type="application/json">）`);

// 首屏
const hero = (html.match(heroRe) || [])[1] || '';
if (!/data-viz=|class="figs"/.test(hero)) fails.push('首屏没有证据图或数字列（.evid 里放一张 data-viz 图或 .figs）');
if (!/class="meta"[\s\S]*口径/.test(hero)) fails.push('首屏没有口径行（.meta 里写数据、访谈、口径、稿件）');

// 图片
if (/<img\b[^>]*src="https?:/i.test(html)) fails.push('有远程图片：Artifact 里加载不出来，压成 JPEG 用 data URI 内嵌');
const imgs = (html.match(/<img\b/gi) || []).length;
if (imgs) warns.push(`有 ${imgs} 张 <img>：确认不是数据图或界面截图（这两类用组件画，生图会编数字和品牌）`);

if (!secs.some(s => /口径/.test(text(s.body).slice(0, 300))) && !/口径/.test(navBlock)) warns.push('没有讲数字边界的一节（标题或导航里含“口径”）');
if (/视图|边栏|侧边栏|工作台|界面/.test(text(secs.map(s => s.body).join(' '))) && !/data-board=|data-kind="scene"/.test(html)) warns.push('正文讲到了界面，但没有画界面示意（画板 data-board 或场景图）');
const built = /<style>[\s\S]*报告长页组件库/.test(raw) && !/href="[^"]*kit\.css"/.test(raw);
// 空骨架里的占位、写页面前要交的可视化方案、参考页的示例数据
const todo = (raw.match(/【待填/g) || []).length;
if (todo) (final ? fails : warns).push(`还有 ${todo} 处「【待填」没填`);
// 注释里的表格行（去掉分隔行），每行拆成格子
const rows = label => { const m = raw.match(new RegExp(`<!--\\s*${label}([\\s\\S]*?)-->`)); return m && m[1].split('\n').map(l => l.trim()).filter(l => /^\|/.test(l) && !/^\|[\s\-:|]+$/.test(l)).map(l => l.replace(/^\||\|$/g, '').split('|').map(c => c.trim())); };
const plan = rows('可视化方案'), check = rows('规则对照');
if (!plan) (final ? fails : warns).push('没有可视化方案：源文件开头的注释里写每节回答什么问题、用哪类图、为什么（空骨架里有格式）');
else if (plan.length < 2) (final ? fails : warns).push('可视化方案只有标记，没有逐节写：每节一行，写回答什么问题、用什么图、为什么');
if (!check) (final ? fails : warns).push('没有规则对照：源文件末尾的注释里逐条写每条规则做到了没有、证据在哪，没做到的写原因（空骨架里有格式）');
else if (check.length < 2) (final ? fails : warns).push('规则对照只有标记，没有逐条写：每条规则一行，写做到了没有、证据在哪');
else { const blank = check.slice(1).filter(c => !c[1]).length; if (blank) (final ? fails : warns).push(`规则对照有 ${blank} 条没写做到了没有`); }
if (/示例数据/.test(text(html))) warns.push('页面里有“示例数据”：参考页的数字不能搬进报告');
if (!built) (final ? fails : warns).push('还是源文件：交付前跑 build.mjs 把组件库内联进来');

for (const f of fails) console.log('❌ ' + f);
for (const w of warns) console.log('⚠️ ' + w);
console.log(`${fails.length ? '❌ 不通过' : '✅ 通过'}：${secs.length} 节，${seq} 张图表，${specCount} 个数据组件，${fails.length} 处不通过，${warns.length} 条提示`);
process.exit(fails.length ? 1 : 0);
