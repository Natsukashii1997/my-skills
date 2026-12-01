#!/usr/bin/env node
// 三版预览页的交付前自查：一次跑完，不靠记得。
//   1. 页面结构：浏览器渲染后每块画板至少有 5 个可见元素，且有 20 字文字或 1 个图像类元素；模板里的 {{占位}} 都换掉了；
//   2. 每版产品界面：借 ui-preflight 的脚本，按 #bare-a / #bare-b / #bare-c 单独打开画板，在 1280、1440 查八项；
//   3. 外壳：借 ui-styles 的 shot.mjs，每版在 1440 和 390 宽各截一张整页图，查横向溢出和页面报错；
//   4. 给了 --original 时，跑 style-diff.mjs 列出三版里原页面没有的字号、颜色、边框、圆角（只列不判，回复里逐个交代）。
// 用法：node check.mjs <三版页面.html> --out <证据目录> [--original <原页面.html 或网址>] [--single]
//   --single：只留一版的改版（SKILL 第 7 步，三版都不满意时），只查 #va。
//   页面按 Artifact 的写法从 <title> 写起；脚本查之前照发布时的样子包一层 doctype 和 head（存成证据目录里的 wrapped/<原文件名>）。
//   Playwright 从 UI_PREFLIGHT_PLAYWRIGHT 指的目录解析；没设就在 ~/Documents/ChatGPT/个人/work/*/ 里找第一个装了 @playwright/test 的项目借用。
// 退出码：0 全部通过；1 有不通过；2 用法或环境错误。证据目录不能在 /tmp（全局坑 G-01）。
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { boardVerdict, boards, countBoard, findPlaywright, loadChromium, MIN_BOARD_ELEMENTS, MIN_BOARD_TEXT, parseArgs, wrap } from './style-diff.mjs';

const here = path.dirname(fs.realpathSync(fileURLToPath(import.meta.url)));
const skills = path.resolve(here, '..', '..');
const PREFLIGHT = path.join(skills, 'ui-preflight', 'scripts', 'ui-preflight.mjs');
const SHOT = path.join(skills, 'ui-styles', 'scripts', 'shot.mjs');

const args = process.argv.slice(2);
const { page, out, original, single, error } = parseArgs(args);
const views = boards(single);
const die = (msg) => { console.error(msg); process.exit(2); };
if (error) die(error);
if (!page || !out) die('用法：node check.mjs <三版页面.html> --out <证据目录> [--original <原页面.html 或网址>] [--single]');
const file = path.resolve(page);
const outDir = path.resolve(out.replace(/^~(?=\/)/, os.homedir()));
if (!fs.existsSync(file)) die(`找不到页面：${file}`);
if (/^\/(private\/)?tmp\//.test(outDir)) die('证据目录不能在 /tmp（G-01），换成项目约定的持久目录');
for (const f of [PREFLIGHT, SHOT]) if (!fs.existsSync(f)) die(`找不到依赖脚本：${f}（three-versions 要和 ui-preflight、ui-styles 放在同一个 skills 目录下）`);

const rows = [];
const add = (item, pass, note, status) => rows.push({ item, pass, note, status });

// 1. 结构：模板占位检查保留源码检查，画板内容按浏览器渲染结果判断。
const html = fs.readFileSync(file, 'utf8');
const holes = [...new Set(html.match(/\{\{[^}]{1,40}\}\}/g) ?? [])];
add('模板占位都换掉了', holes.length === 0, holes.length ? `还有：${holes.slice(0, 5).join('、')}` : '');
fs.mkdirSync(outDir, { recursive: true });
const pw = findPlaywright();
if (!pw) die('找不到 Playwright：设 UI_PREFLIGHT_PLAYWRIGHT=<装了 @playwright/test 的项目目录>');
const chromium = await loadChromium(pw);
if (!chromium) die('找不到 Playwright：设 UI_PREFLIGHT_PLAYWRIGHT=<装了 @playwright/test 的项目目录>');
// Artifact 发布时会给页面包上 doctype 和 head；先生成并使用同一份包装页面。
fs.mkdirSync(path.join(outDir, 'wrapped'), { recursive: true });
const wrapped = path.join(outDir, 'wrapped', path.basename(file));
fs.writeFileSync(wrapped, wrap(html));
const url = pathToFileURL(wrapped).href;
let browser;
try {
  browser = await chromium.launch();
} catch (error) {
  die(`浏览器起不来：${String(error?.message ?? error).split('\n')[0]}`);
}
try {
  for (const v of views) {
    const tab = await browser.newPage();
    try {
      await tab.goto(`${url}#bare-${v}`, { waitUntil: 'load' });
      try {
        await tab.waitForFunction((version) => {
          const root = document.documentElement;
          const target = document.getElementById(`v${version}`);
          return root.classList.contains('bare') && target && !target.hidden
            && [...document.querySelectorAll('.board')].every((board) => board === target || board.hidden);
        }, v, { timeout: 5000 });
      } catch {
        add(`方案 ${v.toUpperCase()} 画板有内容`, false, `模板没切到方案 ${v.toUpperCase()}`);
        continue;
      }
      await tab.evaluate(() => document.fonts?.ready);
      const counts = await tab.evaluate(countBoard, `v${v}`);
      const verdict = boardVerdict({ ...counts, minElements: MIN_BOARD_ELEMENTS, minText: MIN_BOARD_TEXT });
      add(`方案 ${v.toUpperCase()} 画板有内容`, verdict.pass, verdict.note);
    } finally {
      await tab.close();
    }
  }
} finally {
  await browser.close();
}

// 2. 每版产品界面：ui-preflight（1280、1440）
const pre = spawnSync(process.execPath, [PREFLIGHT,
  ...views.flatMap((v) => ['--url', `${url}#bare-${v}`, '--name', v.toUpperCase()]),
  '--out', outDir, '--no-baseline'], { encoding: 'utf8', env: { ...process.env, UI_PREFLIGHT_PLAYWRIGHT: pw }, cwd: path.dirname(file) });
const preOut = (pre.stdout || '') + (pre.stderr || '');
const reportDir = fs.readdirSync(outDir).filter((d) => d.startsWith('ui-preflight-')).sort().pop();
const report = reportDir ? path.join(outDir, reportDir, 'report.md') : '';
add('三版产品界面 ui-preflight（1280、1440）', pre.status === 0, pre.status === 2 ? `环境错误：${preOut.trim().split('\n').slice(-3).join(' ')}` : (report || preOut.trim().split('\n').slice(-2).join(' ')));

// 3. 外壳：shot.mjs（1440、390），每版各截一次
const shotDir = path.join(outDir, 'shell');
for (const v of views) {
  const r = spawnSync(process.execPath, [SHOT, wrapped, shotDir, '--widths', '1440,390', '--hash', v], { encoding: 'utf8' });
  const lines = (r.stdout || '').trim().split('\n').filter((l) => l.startsWith('{'));
  const bad = lines.map((l) => { try { return JSON.parse(l); } catch { return null; } }).filter((j) => j && (j.overflow || j.errors));
  add(`外壳 · 方案 ${v.toUpperCase()}（1440、390）`, r.status === 0, r.status === 0 ? '无横向溢出、无报错' : (bad.map((j) => JSON.stringify(j)).join('；') || (r.stderr || '').trim().split('\n').pop()));
}

// 4. 样式比对（给了 --original 才跑）：只列不判
if (original) {
  const r = spawnSync(process.execPath, [path.join(here, 'style-diff.mjs'), file, '--out', outDir, '--original', original, ...(single ? ['--single'] : [])],
    { encoding: 'utf8', env: { ...process.env, UI_PREFLIGHT_PLAYWRIGHT: pw } });
  const counts = [...(r.stdout || '').matchAll(/^## 方案 (\w)：原页面没有的值（(.+?)）/gm)].map((m) => `${m[1]} ${m[2]}`).join('，');
  add('样式比对：原页面没有的值', r.status === 0, r.status === 0 ? `${counts}；见 ${path.join(outDir, 'style-diff.md')}，回复里逐个交代；脚本不比的宽高、间距等照 SKILL 第 5 步人工补查` : (r.stderr || '').trim().split('\n').pop(), '已生成，待逐个交代');
}

const md = ['# 三版预览自查', '', `页面：${file}`, `时间：${new Date().toISOString()}`, '', '| 检查 | 结果 | 说明 |', '|---|---|---|',
  ...rows.map((r) => `| ${r.item} | ${r.pass ? (r.status || '通过') : '**不通过**'} | ${r.note || ''} |`), '',
  `截图：${shotDir}（外壳）；ui-preflight 的整页和标注截图在它自己的报告目录里。截图要自己打开看，脚本过了不等于好看。`].join('\n');
fs.writeFileSync(path.join(outDir, 'three-versions-check.md'), md + '\n');
console.log(md);
process.exit(rows.every((r) => r.pass) ? 0 : 1);
