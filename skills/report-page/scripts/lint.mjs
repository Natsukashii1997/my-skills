#!/usr/bin/env node
// 报告长页结构检查：按 SKILL.md 的骨架查一份报告页 HTML，只读不改。
// 用法：node lint.mjs <报告页.html> [--final]
//   --final  交付前用：模板里的三版预览外壳（.pv）还在就算不通过
// 查什么（❌ 不通过 / ⚠️ 提示）：
//   ❌ 顶栏导航的每个锚点都对得上一节，每一节都在导航里，顺序一致
//   ❌ 每一节有章节头（.no 编号 + h2 结论句），且有一个视觉锚点（figure、结论清单、待确认清单之一）
//   ❌ 每个 figure 有图注，图注以「图 N」或「表 N」开头；图和表共用一套编号，从 1 连续、不重复
//   ❌ 每块产品画板（.board）写了 data-h，画板栏里写了「示意」
//   ❌ 首屏有关键数字（.kpis）和口径行（.meta 里有“口径”）
//   ❌ 没有远程图片（Artifact 里加载不出来）
//   ⚠️ h2 太短（≤ 6 个字），像标签不像结论
//   ⚠️ 有 <img>：确认它不是数据图或界面截图（这两类要用 HTML / SVG 画）
//   ⚠️ 没有「数据口径」类的一节（标题或导航里含“口径”）
//   ⚠️ 讲到界面却没有画板：正文出现“视图 / 边栏 / 工作台 / 页面”但没有 .board
// 退出码：0 全部通过（可以有提示）；1 有不通过；2 用法错误。
import { readFileSync } from 'node:fs';

const args = process.argv.slice(2);
const final = args.includes('--final');
const file = args.find((a) => !a.startsWith('--'));
if (!file) { console.error('用法：node lint.mjs <报告页.html> [--final]'); process.exit(2); }
const html = readFileSync(file, 'utf8');
const text = (s) => s.replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim();
const fails = [], warns = [];

// 导航 ↔ 章节
const navBlock = (html.match(/<nav\b[^>]*>([\s\S]*?)<\/nav>/) || [])[1] || '';
const navIds = [...navBlock.matchAll(/href="#([\w-]+)"/g)].map((m) => m[1]);
const secs = [...html.matchAll(/<section\b[^>]*class="[^"]*\bsec\b[^"]*"[^>]*id="([\w-]+)"[^>]*>([\s\S]*?)(?=<section\b[^>]*class="[^"]*\bsec\b|<\/main>|<footer\b)/g)]
  .map((m) => ({ id: m[1], body: m[2] }));
if (!navIds.length) fails.push('顶栏没有章节导航（<nav> 里的 #锚点）');
if (!secs.length) fails.push('没有找到章节（<section class="sec" id="…">）');
for (const id of navIds) if (!secs.some((s) => s.id === id)) fails.push(`导航指向 #${id}，但没有这一节`);
for (const s of secs) if (!navIds.includes(s.id)) fails.push(`#${s.id} 这一节不在导航里`);
const order = secs.map((s) => s.id).filter((id) => navIds.includes(id));
if (order.join() !== navIds.filter((id) => order.includes(id)).join()) fails.push('导航顺序和章节顺序不一致');

// 每节：章节头 + 视觉锚点
for (const s of secs) {
  const no = s.body.match(/class="no"[^>]*>([\s\S]*?)<\//);
  const h2 = s.body.match(/<h2\b[^>]*>([\s\S]*?)<\/h2>/);
  if (!no || !h2) { fails.push(`#${s.id} 缺章节头（.no 编号和 h2 结论句）`); continue; }
  const t = text(h2[1]);
  if ([...t].length <= 6) warns.push(`#${s.id} 的标题「${t}」太短，像标签不像结论`);
  if (!/<figure\b|class="concl"|class="chk"/.test(s.body)) fails.push(`#${s.id}「${t}」没有视觉锚点（figure / 结论清单 / 待确认清单）`);
}

// 图注编号
const figs = [...html.matchAll(/<figure\b[\s\S]*?<\/figure>/g)].map((m) => m[0]);
let seq = 0;
for (const f of figs) {
  const cap = f.match(/<figcaption\b[^>]*>([\s\S]*?)<\/figcaption>/);
  if (!cap) { fails.push(`有一张图没有图注：${text(f).slice(0, 30)}…`); continue; }
  const m = text(cap[1]).match(/^(图|表)\s*(\d+)/);
  if (!m) { fails.push(`图注没有以「图 N / 表 N」开头：${text(cap[1]).slice(0, 30)}…`); continue; }
  seq += 1;
  if (+m[2] !== seq) fails.push(`图表编号不连续：第 ${seq} 张写成了 ${m[1]} ${m[2]}`);
}

// 产品画板
for (const b of html.matchAll(/<div class="board"([^>]*)>([\s\S]*?<div class="wbar">[\s\S]*?<\/div>)/g)) {
  if (!/data-h="\d+"/.test(b[1])) fails.push('有一块画板没写 data-h（画板的实际高度）');
  if (!/示意/.test(b[2])) fails.push(`画板「${text(b[2]).slice(0, 20)}」的栏里没写“示意”`);
}

// 首屏
const hero = (html.match(/<header class="hero">([\s\S]*?)<\/header>/) || [])[1] || '';
if (!/class="kpis"/.test(hero)) fails.push('首屏没有关键数字（.kpis）');
if (!/class="meta"[\s\S]*口径/.test(hero)) fails.push('首屏没有口径行（.meta 里写数据窗口、样本、口径）');

// 图片
if (/<img\b[^>]*src="https?:/i.test(html)) fails.push('有远程图片：Artifact 里加载不出来，压成 JPEG 用 data URI 内嵌');
const imgs = (html.match(/<img\b/gi) || []).length;
if (imgs) warns.push(`有 ${imgs} 张 <img>：确认不是数据图或界面截图（这两类要用 HTML / SVG 画，生图会编数字和品牌）`);

// 口径节、界面画板
if (!secs.some((s) => /口径/.test(s.body.slice(0, 400))) && !/口径/.test(navBlock)) warns.push('没有讲数字边界的一节（标题或导航里含“口径”）');
const bodyText = text(secs.map((s) => s.body).join(' '));
if (/视图|边栏|侧边栏|工作台|页面|界面/.test(bodyText) && !/class="board"/.test(html)) warns.push('正文讲到了界面，但没有一块模拟视图画板（.board）');

// 预览外壳
if (/class="[^"]*\bpv\b/.test(html)) (final ? fails : warns).push('三版预览外壳（.pv-bar / .pv-tr）还在：交付的报告要删掉');

for (const f of fails) console.log('❌ ' + f);
for (const w of warns) console.log('⚠️ ' + w);
console.log(`${fails.length ? '❌ 不通过' : '✅ 通过'}：${secs.length} 节，${figs.length} 张图表，${fails.length} 处不通过，${warns.length} 条提示`);
process.exit(fails.length ? 1 : 0);
