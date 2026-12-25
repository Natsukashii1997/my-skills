#!/usr/bin/env node
// 全自动 UI 质量审计引擎（零外部依赖，Node ESM + Chrome CDP）：
// 用法：node audit.mjs <页面.html> [截图输出目录] [--widths 1440,400] [--hash h] [--dual] [--no-shots] [--strict]
//
// 一次跑完 9 项机器级硬校验：
//  1. HTML 标签闭合检查（精准定位错配行号）
//  2. 内联 <script> JS 语法校验（node --check）
//  3. 静态文本红线扫描（装饰性 Emoji、数字后用 × 代替「倍」、口语/绝对化词）
//  4. 双主题 SVG 硬编码颜色检查（含 data-theme 切换时排查写死十六进制色）
//  5. 无头 Chrome 双宽（1440px / 400px）横向溢出检测（附越界元素精准定位）+ 控制台报错检测
//  6. 双主题自动全检（检测到主题切换控件或传入 --dual 时，自动额外验证亮色态）
//  7. 真实渲染 WCAG 2.1 对比度计算（逐层合成半透明背景，标出 <4.5:1 小字或 <3.0:1 大字）
//  8. SVG 图标撑爆检测（≤32px viewBox 被撑超 80px）+ SVG 文字溢出视口检测 + 0 高容器检测
//  9. 自动截图输出（供最终肉眼逐片审图）
import { spawn, spawnSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createAuditWorkspace } from './audit-workspace.mjs';
import { findBrowser } from './headless-shell.mjs';
import { basename, join, resolve } from 'node:path';

const args = process.argv.slice(2);
const opt = (name, dflt) => { const i = args.indexOf(name); if (i < 0) return dflt; const v = args[i + 1]; args.splice(i, 2); return v; };
const flag = (name) => { const i = args.indexOf(name); if (i < 0) return false; args.splice(i, 1); return true; };

const widths = opt('--widths', '1440,400').split(',').map(Number);
const hashOpt = opt('--hash', '');
const forceDual = flag('--dual');
const noShots = flag('--no-shots');
const strict = flag('--strict');
const [input, outDir = ''] = args;

if (!input) {
  console.error('用法：node audit.mjs <页面.html> [截图目录] [--widths 1440,400] [--hash h] [--dual] [--no-shots] [--strict]');
  process.exit(2);
}

let browser;
try { browser = findBrowser(); } catch (error) { console.error(error.message); process.exit(3); }

const src = readFileSync(input, 'utf8');
const { anchor, preview, profile, script, browserPreview, cleanup } = createAuditWorkspace();
let browserRunning = false;
process.once('exit', () => {
  if (!browserRunning) cleanup();
  else console.error('浏览器尚未确认退出，保留临时配置', profile);
});

// ---------- 1. Static HTML tag balance ----------
function checkHtmlBalance(html) {
  const VOID = new Set(['area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr']);
  // Strip comments, script/style contents to avoid false positives on `<` inside JS/CSS
  const stripped = html
    .replace(/<!--[\s\S]*?-->/g, m => m.replace(/[^\n]/g, ' '))
    .replace(/<(script|style)\b[^>]*>[\s\S]*?<\/\1>/gi, (m, tag) => {
      const lines = m.split('\n').length - 1;
      return `<${tag}>${'\n'.repeat(lines)}</${tag}>`;
    });
  const stack = [];
  const errs = [];
  const re = /<(\/?)([a-zA-Z][\w:-]*)([^>]*?)(\/?)>/g;
  let match;
  while ((match = re.exec(stripped)) !== null) {
    const [, isClose, rawTag, , selfClose] = match;
    const tag = rawTag.toLowerCase();
    if (VOID.has(tag) || selfClose === '/') continue;
    const line = stripped.slice(0, match.index).split('\n').length;
    if (!isClose) {
      stack.push({ tag, line });
    } else {
      if (stack.length && stack[stack.length - 1].tag === tag) {
        stack.pop();
      } else {
        const top = stack[stack.length - 1];
        errs.push(`L${line}: 遇到 </${tag}>，期望 ${top ? `</${top.tag}> (开于 L${top.line})` : '无'}`);
        const idx = stack.map(x => x.tag).lastIndexOf(tag);
        if (idx >= 0) stack.splice(idx);
      }
    }
  }
  for (const u of stack) errs.push(`L${u.line}: 未闭合标签 <${u.tag}>`);
  return errs;
}

// ---------- 2. Inline JS syntax check ----------
function checkJsSyntax(html) {
  const errs = [];
  const re = /<script\b(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi;
  let m, idx = 0;
  while ((m = re.exec(html)) !== null) {
    idx++;
    const code = m[1].trim();
    if (!code) continue;
    const tmpJs = script(idx);
    writeFileSync(tmpJs, code, { flag: 'wx' });
    const r = spawnSync(process.execPath, ['--check', basename(tmpJs)], { cwd: anchor, encoding: 'utf8' });
    if (r.status !== 0) errs.push(`内联脚本 #${idx} 语法错误: ${(r.stderr || '').trim().split('\n').slice(0, 3).join(' | ')}`);
  }
  return errs;
}

// ---------- 3. Static prose & craft lint ----------
function checkStaticLint(html) {
  const warnings = [];
  const body = html
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, '')
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '')
    .replace(/<pre\b[^>]*>[\s\S]*?<\/pre>/gi, '')
    .replace(/<code\b[^>]*>[\s\S]*?<\/code>/gi, '');
  const textOnly = body.replace(/<[^>]+>/g, ' ');

  // Decorative emoji check (excluding standard geometric/typography symbols like ✓✕→↓·☀☾)
  const emojiMatches = textOnly.match(/[\u{1F300}-\u{1FAFF}]/gu);
  if (emojiMatches && emojiMatches.length > 0) {
    warnings.push(`检测到 ${emojiMatches.length} 处 Emoji 字符（${[...new Set(emojiMatches)].slice(0, 6).join(' ')}），UI 图标请改用线性 SVG`);
  }

  // Chinese multiplier using × after number (exclude dimensions like 1440×900, 12×8, 24×7, 7×24)
  const multMatches = [...textOnly.matchAll(/(?<![0-9×xX])\d+(?:\.\d+)?\s*×(?![\s\d])/g)].map(m => m[0]);
  if (multMatches.length > 0) {
    warnings.push(`检测到疑似用「×」表示倍数（${multMatches.slice(0, 5).join(', ')}），中文倍数请统一写「倍」`);
  }

  // Spoken slang / overclaiming prose
  const slangMatches = textOnly.match(/切碎|补锅|硬扛|石沉大海|直接证伪|彻底杜绝|绝对不可替代|吊打|碾压/g);
  if (slangMatches && slangMatches.length > 0) {
    warnings.push(`检测到口语/绝对化表述（${[...new Set(slangMatches)].join('、')}），请替换为正式书面业务词`);
  }

  // Dual-theme hardcoded SVG colors
  const isDual = /data-theme\s*=|data-set-theme|\[data-theme\s*=\s*["']light["']\]/.test(html);
  if (isDual) {
    const svgs = [...html.matchAll(/<svg\b[^>]*>[\s\S]*?<\/svg>/gi)].map(m => m[0]);
    const hardColors = new Set();
    for (const svg of svgs) {
      for (const cm of svg.matchAll(/\b(?:fill|stroke)\s*=\s*["'](#[0-9a-fA-F]{3,8})["']/g)) {
        hardColors.add(cm[1]);
      }
    }
    if (hardColors.size > 0) {
      warnings.push(`双主题页面内嵌 SVG 存在硬编码色值（${[...hardColors].slice(0, 8).join(', ')}），切换主题可能失灵，请改用 var(--...)`);
    }
  }

  return { warnings, isDual };
}

const htmlErrors = checkHtmlBalance(src);
const jsErrors = checkJsSyntax(src);
const { warnings: staticWarnings, isDual } = checkStaticLint(src);

// ---------- 4. Headless Chrome CDP Live DOM & Visual Audit ----------
const pageHtml = /^\s*<!doctype/i.test(src)
  ? src
  : '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' + src + '</body></html>';
writeFileSync(preview, pageHtml, { flag: 'wx' });
if (outDir && !noShots) mkdirSync(outDir, { recursive: true });

// 相对路径由子进程在已固定身份的工作目录中解析。
mkdirSync(profile);
// --use-mock-keychain / --password-store=basic: keep headless Chrome away from the macOS keychain.
// Without them, a run under a temporary HOME (e.g. tests using `env -i HOME=...`) cannot find the
// default keychain and macOS pops a "keychain not found" dialog (issue #222).
const chrome = spawn(browser, [
  '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
  '--use-mock-keychain', '--password-store=basic',
  '--user-data-dir=./profile', '--remote-debugging-port=0', 'about:blank'
], { cwd: anchor, stdio: 'ignore' });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
browserRunning = Boolean(chrome.pid);
const closed = new Promise(resolveExit => chrome.once('close', () => {
  browserRunning = false;
  resolveExit();
}));
async function stopChrome(signal = 'SIGTERM') {
  if (!browserRunning) return;
  chrome.kill(signal);
  let timer;
  await Promise.race([closed, new Promise(r => { timer = setTimeout(r, 5000); })]);
  clearTimeout(timer);
}
const killTimer = setTimeout(async () => {
  console.error('超时：120 秒内未完成审计');
  await stopChrome('SIGKILL');
  process.exit(3);
}, 120000);

let wsUrl;
for (let i = 0; i < 150 && !wsUrl; i++) {
  await sleep(150);
  try {
    const port = readFileSync(join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0].trim();
    const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    wsUrl = list.find((t) => t.type === 'page')?.webSocketDebuggerUrl;
  } catch {}
}
if (!wsUrl) { console.error('无法连接无头 Chrome'); await stopChrome(); process.exit(3); }

const ws = new WebSocket(wsUrl);
await new Promise((r) => ws.addEventListener('open', r, { once: true }));
let seq = 0;
const pending = new Map();
let consoleErrors = [];
ws.addEventListener('message', (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
  if (m.method === 'Runtime.exceptionThrown') {
    consoleErrors.push(m.params?.exceptionDetails?.text || 'RuntimeException');
  }
  if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
    consoleErrors.push((m.params.args || []).map(a => a.value || a.description || '').join(' '));
  }
});
const send = (method, params = {}) => new Promise((r, j) => {
  const id = ++seq;
  pending.set(id, (m) => (m.error ? j(new Error(m.error.message)) : r(m.result)));
  ws.send(JSON.stringify({ id, method, params }));
});
const evaluate = async (expr) => {
  const res = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
  return res.result?.value;
};

await send('Page.enable');
await send('Runtime.enable');
await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] });

const DOM_AUDIT_FN = `(() => {
  const parseRgba = (s) => {
    if (!s || s === 'transparent') return [0, 0, 0, 0];
    const m = s.match(/rgba?\\(\\s*([\\d.]+)[,\\s]+([\\d.]+)[,\\s]+([\\d.]+)(?:[,\\s/]+([\\d.]+))?\\s*\\)/);
    if (!m) return null;
    return [+m[1], +m[2], +m[3], m[4] === undefined ? 1 : +m[4]];
  };
  const blend = (fg, bg) => {
    const a = fg[3];
    return [fg[0]*a + bg[0]*(1-a), fg[1]*a + bg[1]*(1-a), fg[2]*a + bg[2]*(1-a), 1];
  };
  const relLum = ([r, g, b]) => {
    const f = (c) => { const v = c/255; return v <= 0.03928 ? v/12.92 : Math.pow((v+0.055)/1.055, 2.4); };
    return 0.2126*f(r) + 0.7152*f(g) + 0.0722*f(b);
  };
  const contrast = (c1, c2) => {
    const l1 = relLum(c1), l2 = relLum(c2);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  };
  const effectiveBg = (el) => {
    const chain = [];
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const bg = parseRgba(getComputedStyle(cur).backgroundColor);
      if (bg && bg[3] > 0) chain.push(bg);
      cur = cur.parentElement;
    }
    const isDark = getComputedStyle(document.documentElement).colorScheme.includes('dark') || document.documentElement.dataset.theme === 'dark';
    let acc = isDark ? [9, 11, 14, 1] : [255, 255, 255, 1];
    for (let i = chain.length - 1; i >= 0; i--) acc = blend(chain[i], acc);
    return acc;
  };
  const isVisible = (el) => {
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) < 0.05) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0.5 && r.height > 0.5;
  };

  // 1. Overflow & offenders
  const sw = document.documentElement.scrollWidth;
  const cw = document.documentElement.clientWidth;
  const overflow = sw > cw;
  const offenders = [];
  if (overflow) {
    for (const el of document.querySelectorAll('body *')) {
      if (!isVisible(el)) continue;
      if (el.closest('canvas, .dt-sc, .tw')) continue;
      const r = el.getBoundingClientRect();
      if (r.right > cw + 1) {
        offenders.push({ tag: el.tagName.toLowerCase(), cls: String(el.className || '').slice(0, 32), right: Math.round(r.right), txt: (el.textContent || '').trim().slice(0, 24) });
        if (offenders.length >= 6) break;
      }
    }
  }

  // 2. WCAG Contrast Audit on visible leaf text elements
  const contrastFails = [];
  const seenKeys = new Set();
  for (const el of document.querySelectorAll('body *')) {
    if (!isVisible(el)) continue;
    if (el.closest('svg, script, style, code, pre, [aria-hidden="true"]')) continue;
    // Check if el has direct non-whitespace text node
    let directText = '';
    for (const n of el.childNodes) {
      if (n.nodeType === 3) directText += n.textContent;
    }
    directText = directText.trim();
    if (directText.length < 2) continue;
    // Skip purely decorative symbols/numbers/line numbers (single punctuation or 2-digit index marks)
    if (/^[+·•—–|\\/\\-×✓✕0-9.:#%\\s]{1,4}$/.test(directText)) continue;
    const st = getComputedStyle(el);
    const fgRaw = parseRgba(st.color);
    if (!fgRaw || fgRaw[3] < 0.1) continue;
    const bg = effectiveBg(el);
    const fg = fgRaw[3] < 1 ? blend(fgRaw, bg) : fgRaw;
    const ratio = contrast(fg, bg);
    const fs = parseFloat(st.fontSize) || 14;
    const fw = parseInt(st.fontWeight, 10) || 400;
    const isLarge = fs >= 24 || (fs >= 18.66 && fw >= 700);
    const minReq = isLarge ? 3.0 : 4.45;
    if (ratio < minReq) {
      const key = st.color + '|' + Math.round(bg[0]) + ',' + Math.round(bg[1]) + ',' + Math.round(bg[2]) + '|' + Math.round(fs);
      if (seenKeys.has(key)) continue;
      seenKeys.add(key);
      contrastFails.push({
        ratio: Number(ratio.toFixed(2)),
        req: isLarge ? 3.0 : 4.5,
        fs: Math.round(fs),
        cls: String(el.className || el.tagName).slice(0, 36),
        txt: directText.slice(0, 26),
        fg: st.color,
        bg: 'rgb(' + Math.round(bg[0]) + ',' + Math.round(bg[1]) + ',' + Math.round(bg[2]) + ')'
      });
      if (contrastFails.length >= 12) break;
    }
  }

  // 3. SVG Blown-Up Icon & Text Clipping Audit
  const svgIssues = [];
  for (const svg of document.querySelectorAll('svg')) {
    if (!isVisible(svg)) continue;
    const r = svg.getBoundingClientRect();
    const vb = (svg.getAttribute('viewBox') || '').trim().split(/[\\s,]+/).map(Number);
    if (vb.length === 4 && vb[2] <= 32 && vb[3] <= 32 && (r.width > 80 || r.height > 80)) {
      svgIssues.push({ type: 'blown-icon', vb: svg.getAttribute('viewBox'), rendered: Math.round(r.width) + 'x' + Math.round(r.height), cls: String(svg.parentElement?.className || '').slice(0, 30) });
    }
    // Check text elements overflowing SVG right/left bounds
    for (const t of svg.querySelectorAll('text')) {
      const tr = t.getBoundingClientRect();
      if (tr.width > 0 && (tr.right > r.right + 4 || tr.left < r.left - 4)) {
        svgIssues.push({ type: 'svg-text-clip', txt: (t.textContent || '').trim().slice(0, 24), overflowPx: Math.round(Math.max(tr.right - r.right, r.left - tr.left)) });
        if (svgIssues.length >= 8) break;
      }
    }
  }

  // 4. Zero-height figures/visual blocks
  const zeroBoxes = [];
  for (const el of document.querySelectorAll('figure, .vis, section, svg')) {
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden') continue;
    if (el.closest('[hidden], .dim')) continue;
    const r = el.getBoundingClientRect();
    if (r.height < 1) zeroBoxes.push(el.tagName.toLowerCase() + '.' + String(el.className || '').slice(0, 24));
  }

  return {
    height: document.documentElement.scrollHeight,
    scrollWidth: sw,
    clientWidth: cw,
    overflow,
    offenders,
    contrastFails,
    svgIssues,
    zeroBoxes: zeroBoxes.slice(0, 6),
    theme: document.documentElement.getAttribute('data-theme') || 'single'
  };
})()`;

// Build audit matrix: default hash (or specified hashOpt) × widths; plus light mode at 1440px if dual-theme detected
const runs = [];
for (const w of widths) runs.push({ w, hash: hashOpt, label: `${hashOpt || 'default'}-${w}` });
if ((isDual || forceDual) && hashOpt !== 'light') {
  runs.push({ w: 1440, hash: 'light', label: 'light-1440' });
}

const results = [];
let hasFatal = htmlErrors.length > 0 || jsErrors.length > 0;

for (const run of runs) {
  consoleErrors = [];
  const filePath = browserPreview();
  if (!filePath) {
    console.error('临时预览路径已变，停止审计');
    await stopChrome();
    process.exit(3);
  }
  const url = 'file://' + resolve(filePath) + (run.hash ? '#' + run.hash : '');
  await send('Emulation.setDeviceMetricsOverride', { width: run.w, height: 900, deviceScaleFactor: 1, mobile: run.w < 768 });
  await send('Page.navigate', { url });
  await sleep(500);
  await evaluate('document.fonts.ready.then(() => new Promise(r => setTimeout(r, 900)))');

  // If testing light mode on a page that uses ?theme=light or button toggle instead of #light
  if (run.hash === 'light') {
    await evaluate(`(() => {
      const btn = document.querySelector('[data-set-theme="light"]');
      if (document.documentElement.getAttribute('data-theme') !== 'light') {
        if (btn) btn.click();
        else document.documentElement.setAttribute('data-theme', 'light');
      }
    })()`);
    await sleep(250);
  }

  const dom = await evaluate(DOM_AUDIT_FN);
  const files = [];
  if (outDir && !noShots) {
    const TILE = 8000;
    const parts = Math.ceil(dom.height / TILE);
    const stem = basename(input).replace(/\.html?$/i, '') + (run.hash ? '-' + run.hash : '');
    for (let i = 0; i < parts; i++) {
      const y = i * TILE;
      const h = Math.min(TILE, dom.height - y);
      const png = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true, clip: { x: 0, y, width: run.w, height: h, scale: 1 } });
      const file = join(outDir, parts === 1 ? `${stem}-${run.w}.png` : `${stem}-${run.w}-p${i + 1}.png`);
      writeFileSync(file, Buffer.from(png.data, 'base64'));
      files.push(file);
    }
  }

  const runRes = {
    run: run.label,
    width: run.w,
    theme: dom.theme,
    height: dom.height,
    scrollWidth: dom.scrollWidth,
    overflow: dom.overflow,
    offenders: dom.offenders,
    consoleErrors: consoleErrors.length,
    consoleErrorDetails: consoleErrors.slice(0, 5),
    contrastFails: dom.contrastFails,
    svgIssues: dom.svgIssues,
    zeroBoxes: dom.zeroBoxes,
    files
  };
  results.push(runRes);
  if (dom.overflow || consoleErrors.length > 0 || dom.svgIssues.length > 0 || dom.zeroBoxes.length > 0) hasFatal = true;
  if (strict && (dom.contrastFails.length > 0 || staticWarnings.length > 0)) hasFatal = true;
}

clearTimeout(killTimer);
ws.close();
await stopChrome();

const report = {
  file: input,
  pass: !hasFatal,
  htmlErrors,
  jsErrors,
  staticWarnings,
  runs: results
};
console.log(JSON.stringify(report, null, 2));
process.exit(hasFatal ? 1 : 0);
