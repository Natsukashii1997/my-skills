#!/usr/bin/env node
// 报告长页结构检查：按 SKILL.md 的规则查一份报告（源文件或 build.mjs 生成的单文件都行），只读不改。
// 用法：node lint.mjs <报告.html> [--final]
//   --final  交付前用：还没内联组件库（没跑 build.mjs）就算不通过
// ❌ 不通过：导航和章节对不上；某节没有 h2 或没有视觉锚点；图注没以「图 N / 表 N」开头或编号不连续；
//            data-viz 的数据不是合法 JSON、组件名不认识、缺必填字段；画板（data-board）和场景图（data-kind="scene"）没写「示意」；
//            雷达图图注没写怎么归一；首屏没有证据图或数字列、没有口径行；标题上方挂小标签（kicker / eyebrow）；远程图片；
//            --final 时：还有「【待填」、没有「可视化方案」、没内联组件库
// ⚠️ 提示：h2 太短像标签；有 <img>；没有讲数字边界的一节；正文讲到界面却没有画板；一节放了两张以上场景图；留着参考页的「示例数据」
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

for (const s of secs) {
  const h2 = s.body.match(/<h2\b[^>]*>([\s\S]*?)<\/h2>/);
  if (!h2) { fails.push(`#${s.id} 没有 h2 结论句`); continue; }
  const t = text(h2[1]);
  if ([...t].length <= 6) warns.push(`#${s.id} 的标题「${t}」太短，像标签不像结论`);
  if (!/<figure\b|class="concl"|class="chk"/.test(s.body)) fails.push(`#${s.id}「${t}」没有视觉锚点（figure / 结论清单 / 待确认清单）`);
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
}
for (const s of secs) { const n = (s.body.match(/<figure\b[^>]*data-kind="scene"/g) || []).length; if (n > 1) warns.push(`#${s.id} 放了 ${n} 张场景图：讲场景的节一张核心场景图就够`); }
const vizCount = (html.match(/data-viz="/g) || []).length, specCount = (html.match(/data-viz="[\w-]+"[^>]*>\s*<script type="application\/json">/g) || []).length;
if (vizCount !== specCount) fails.push(`有 ${vizCount - specCount} 个 data-viz 后面没紧跟数据（<script type="application/json">）`);

// 首屏
const hero = (html.match(/<header class="hero">([\s\S]*?)<\/header>/) || [])[1] || '';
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
if (!/<!--\s*可视化方案/.test(raw)) (final ? fails : warns).push('没有可视化方案：源文件开头的注释里写每节回答什么问题、用哪类图、为什么（空骨架里有格式）');
if (/示例数据/.test(text(html))) warns.push('页面里有“示例数据”：参考页的数字不能搬进报告');
if (!built) (final ? fails : warns).push('还是源文件：交付前跑 build.mjs 把组件库内联进来');

for (const f of fails) console.log('❌ ' + f);
for (const w of warns) console.log('⚠️ ' + w);
console.log(`${fails.length ? '❌ 不通过' : '✅ 通过'}：${secs.length} 节，${seq} 张图表，${specCount} 个数据组件，${fails.length} 处不通过，${warns.length} 条提示`);
process.exit(fails.length ? 1 : 0);
