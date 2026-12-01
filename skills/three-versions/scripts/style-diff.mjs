#!/usr/bin/env node
// 样式比对：列出三版实际显示的字号、字重、颜色、渐变、阴影、边框、圆角、SVG 填色和描边里（含 ::before / ::after），原页面没有的值。\n// 只是一张有限的清单：宽高、间距，同一个值挪到别的元素上，脚本都不比，SKILL 第 5 步要人工补查。
// 人自己列「新出现的值」会漏（1.1.0 盲测里漏过颜色、漏过字号），交给脚本取差集，回复照着列。
// 用法：node style-diff.mjs <三版页面.html> --out <证据目录> [--original <原页面.html 或网址>]
//   页面按 Artifact 的写法从 <title> 写起时，先照 check.mjs 包一层 doctype 和 head 再打开（存成证据目录里的 wrapped/<原文件名>）。
//   没给 --original（新页面）时只列每版用到的值，不比。
//   Playwright 的借法和 check.mjs 一样（UI_PREFLIGHT_PLAYWRIGHT，或 ~/Documents/ChatGPT/个人/work/*/ 里第一个装了的项目）。
// 结果写进 <证据目录>/style-diff.md；退出码：0 跑完（有没有新值都是 0，新值要在回复里交代）；2 用法或环境错误。
import fs from 'node:fs';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

export const KINDS = ['字号', '字重', '文字颜色', '底色', '渐变底', '阴影', '边框色', '边框粗细', '圆角', 'SVG 填色', 'SVG 描边'];
export const MIN_BOARD_ELEMENTS = 5;
export const MIN_BOARD_TEXT = 20;
// 不比的（SKILL 第 5 步要求人工补查）：元素宽高和间距；同一个值从一个元素挪到另一个元素（比的是整页的值集合，不是逐个元素）；图片和 canvas 里画的东西。

// 在页面里跑：收集 scope 下所有看得见的元素（含 ::before / ::after）实际显示的值。返回 { 种类: { 值: { n, sample } } }
export function collect(scope) {
  const root = scope ? document.querySelector(scope) : document.body;
  const out = {};
  if (!root) return out;
  const add = (kind, value, el, where = '') => {
    const bucket = (out[kind] ??= {});
    const hit = (bucket[value] ??= { n: 0, sample: '' });
    hit.n += 1;
    if (!hit.sample) {
      const text = (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 14);
      hit.sample = (text || el.tagName.toLowerCase() + (el.classList[0] ? '.' + el.classList[0] : '')) + where;
    }
  };
  const clear = (c) => !c || c === 'transparent' || /^rgba\(\d+, \d+, \d+, 0\)$/.test(c);
  // 祖先透明、隐藏的也算看不见：checkVisibility 会往上查
  const visible = (el) => (el.checkVisibility ? el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })
    : getComputedStyle(el).display !== 'none');
  const box = (cs, el, where, text) => {
    if (text) {
      add('字号', cs.fontSize, el, where);
      add('字重', cs.fontWeight, el, where);
      add('文字颜色', cs.color, el, where);
    }
    if (!clear(cs.backgroundColor)) add('底色', cs.backgroundColor, el, where);
    if (cs.backgroundImage && cs.backgroundImage.includes('gradient')) add('渐变底', cs.backgroundImage, el, where);
    if (cs.boxShadow && cs.boxShadow !== 'none') add('阴影', cs.boxShadow, el, where);
    for (const side of ['Top', 'Right', 'Bottom', 'Left']) {
      if (cs[`border${side}Style`] === 'none' || parseFloat(cs[`border${side}Width`]) === 0) continue;
      if (!clear(cs[`border${side}Color`])) add('边框色', cs[`border${side}Color`], el, where);
      add('边框粗细', cs[`border${side}Width`], el, where);
    }
    for (const corner of ['TopLeft', 'TopRight', 'BottomRight', 'BottomLeft']) {
      const v = cs[`border${corner}Radius`];
      if (v && v !== '0px') add('圆角', v, el, where);
    }
  };
  for (const el of [root, ...root.querySelectorAll('*')]) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const cs = getComputedStyle(el);
    if (el instanceof SVGElement) {
      if (el.tagName.toLowerCase() === 'svg' || el.tagName.toLowerCase() === 'g') continue;
      if (cs.fill && cs.fill !== 'none' && !clear(cs.fill)) add('SVG 填色', cs.fill, el);
      if (cs.stroke && cs.stroke !== 'none' && !clear(cs.stroke)) add('SVG 描边', cs.stroke, el);
      continue;
    }
    box(cs, el, '', [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()));
    for (const p of ['::before', '::after']) {
      const ps = getComputedStyle(el, p);
      if (!ps.content || ps.content === 'none' || ps.content === 'normal' || ps.display === 'none') continue;
      box(ps, el, ` 的 ${p}`, ps.content !== '""' && ps.content !== "''");
    }
  }
  return out;
}

// 纯函数：方案里有、原页面没有的值，按种类列出
export function newValues(original, version) {
  const res = {};
  for (const kind of KINDS) {
    const have = new Set(Object.keys(original[kind] ?? {}));
    const extra = Object.entries(version[kind] ?? {}).filter(([v]) => !have.has(v));
    if (extra.length) res[kind] = extra.map(([value, { n, sample }]) => ({ value, n, sample }));
  }
  return res;
}

export function render({ page, original, versions }) {
  const lines = ['# 样式比对', '', `三版页面：${page}`, `原页面：${original ? original.src : '没有（新页面，只列用到的值）'}`, `时间：${new Date().toISOString()}`, ''];
  if (original) {
    lines.push('## 原页面用到的值', '');
    for (const kind of KINDS) lines.push(`- ${kind}：${Object.keys(original.values[kind] ?? {}).join('、') || '无'}`);
    lines.push('');
  }
  for (const [name, values] of Object.entries(versions)) {
    if (!original) {
      lines.push(`## 方案 ${name} 用到的值`, '');
      for (const kind of KINDS) lines.push(`- ${kind}：${Object.keys(values[kind] ?? {}).join('、') || '无'}`);
      lines.push('');
      continue;
    }
    const extra = newValues(original.values, values);
    const kinds = Object.keys(extra);
    lines.push(`## 方案 ${name}：原页面没有的值（${kinds.length ? kinds.reduce((s, k) => s + extra[k].length, 0) + ' 个' : '没有'}）`, '');
    for (const kind of kinds) for (const e of extra[kind]) lines.push(`- ${kind} ${e.value}：${e.n} 处，如「${e.sample}」`);
    lines.push('');
  }
  if (original) lines.push('回复里逐个交代上面每个新值：是这一版有意加的（为什么），还是要改回原页面的值。', '', '这张清单不全：元素宽高和间距、同一个值挪到了别的元素上、图片和 canvas 里画的东西，脚本都不比，照 SKILL 第 5 步人工补查。');
  return lines.join('\n') + '\n';
}

export function findPlaywright() {
  if (process.env.UI_PREFLIGHT_PLAYWRIGHT) return process.env.UI_PREFLIGHT_PLAYWRIGHT.replace(/^~(?=\/)/, os.homedir());
  const work = path.join(os.homedir(), 'Documents', 'ChatGPT', '个人', 'work');
  for (const d of fs.existsSync(work) ? fs.readdirSync(work) : []) {
    if (fs.existsSync(path.join(work, d, 'node_modules', '@playwright', 'test'))) return path.join(work, d);
  }
  return null;
}

export async function loadChromium(from) {
  const req = createRequire(path.join(from, 'package.json'));
  for (const id of ['@playwright/test', 'playwright']) {
    let file;
    try { file = req.resolve(id); } catch { continue; }
    const mod = await import(pathToFileURL(file).href);
    const chromium = mod.chromium ?? mod.default?.chromium;
    if (chromium) return chromium;
  }
  return null;
}

// 在页面里运行：按实际渲染状态统计画板内容，供 check.mjs 和浏览器测试共用。
export function countBoard(id) {
  let styleId = '__three_versions_count_pointer_events__';
  while (document.getElementById(styleId)) styleId += '_';
  const pointerStyle = document.createElement('style');
  pointerStyle.id = styleId;
  pointerStyle.textContent = '*, *::before, *::after { pointer-events: auto !important; }';
  document.head.append(pointerStyle);
  try {
    const board = document.getElementById(id);
    if (!board) return { found: false, visible: false, text: 0, elements: 0, media: 0 };
    const styles = new WeakMap();
    const styleOf = (el) => {
      if (!styles.has(el)) styles.set(el, getComputedStyle(el));
      return styles.get(el);
    };
    const chainToRoot = (el) => {
      const chain = [];
      for (let node = el; node; node = node.parentElement) chain.push(node);
      return chain;
    };
    const clippedRect = (rect, chain) => {
      let left = rect.left, right = rect.right, top = rect.top, bottom = rect.bottom;
      for (const ancestor of chain) {
        const style = styleOf(ancestor);
        if (style.overflowX === 'visible' && style.overflowY === 'visible') continue;
        const clip = ancestor.getBoundingClientRect();
        if (style.overflowX !== 'visible') { left = Math.max(left, clip.left); right = Math.min(right, clip.right); }
        if (style.overflowY !== 'visible') { top = Math.max(top, clip.top); bottom = Math.min(bottom, clip.bottom); }
        if (right - left < 1 || bottom - top < 1) return null;
      }
      return { left, right, top, bottom, width: right - left, height: bottom - top };
    };
    const passesClipPath = (el, region, chain) => {
      if (!chain.some((node) => styleOf(node).clipPath !== 'none')) return true;
      const points = [
        [(region.left + region.right) / 2, (region.top + region.bottom) / 2],
        [region.left + 1, region.top + 1], [region.right - 1, region.top + 1],
        [region.left + 1, region.bottom - 1], [region.right - 1, region.bottom - 1],
      ];
      return points.some(([x, y]) => {
        const target = document.elementFromPoint(x, y);
        return target && (el === target || el.contains(target));
      });
    };
    const elementFacts = new Map();
    const factsFor = (el) => {
      if (elementFacts.has(el)) return elementFacts.get(el);
      const chain = chainToRoot(el);
      let blocked = false;
      let hasClipPath = false;
      for (const node of chain) {
        const style = styleOf(node);
        if (style.display === 'none' || Number(style.opacity) === 0) blocked = true;
        if (style.clipPath !== 'none') hasClipPath = true;
      }
      const facts = { chain, blocked, hidden: styleOf(el).visibility === 'hidden', hasClipPath };
      elementFacts.set(el, facts);
      return facts;
    };
    const nonClipRegionCache = new Map();
    let scrolledSinceElementRefresh = false;
    const scrollIntoViewAndClearRegions = (el) => {
      el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      nonClipRegionCache.clear();
      scrolledSinceElementRefresh = true;
    };
    const visibleRegion = (el, { ignoreOwnVisibility = false, alreadyScrolled = false } = {}) => {
      const facts = factsFor(el);
      if (facts.hasClipPath && !alreadyScrolled) scrollIntoViewAndClearRegions(el);
      if (!facts.hasClipPath && !ignoreOwnVisibility && nonClipRegionCache.has(el)) return nonClipRegionCache.get(el);
      if (facts.blocked || (!ignoreOwnVisibility && facts.hidden)) {
        if (!facts.hasClipPath && !ignoreOwnVisibility) nonClipRegionCache.set(el, null);
        return null;
      }
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) {
        if (!facts.hasClipPath && !ignoreOwnVisibility) nonClipRegionCache.set(el, null);
        return null;
      }
      const region = clippedRect(rect, facts.chain.slice(1));
      let result = region && region.width >= 1 && region.height >= 1 ? region : null;
      if (result && facts.hasClipPath) {
        if (!passesClipPath(el, result, facts.chain)) result = null;
      }
      if (!facts.hasClipPath && !ignoreOwnVisibility) nonClipRegionCache.set(el, result);
      return result;
    };
    const visible = Boolean(visibleRegion(board, { ignoreOwnVisibility: true }));
    if (!visible) return { found: true, visible: false, text: 0, elements: 0, media: 0 };
    const candidateElements = [...board.querySelectorAll('*')];
    const visibleElementSet = new Set();
    const refreshVisibleElementsAfterScroll = () => {
      if (!scrolledSinceElementRefresh) return;
      for (const el of candidateElements) {
        if (visibleRegion(el, { alreadyScrolled: true })) visibleElementSet.add(el);
      }
      scrolledSinceElementRefresh = false;
    };
    for (const el of candidateElements) {
      if (visibleRegion(el)) visibleElementSet.add(el);
      refreshVisibleElementsAfterScroll();
    }
    const walker = document.createTreeWalker(board, NodeFilter.SHOW_TEXT);
    const textParts = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const parent = node.parentElement;
      if (!parent) continue;
      const facts = factsFor(parent);
      if (facts.hasClipPath) scrollIntoViewAndClearRegions(parent);
      const parentVisible = Boolean(visibleRegion(parent, { alreadyScrolled: facts.hasClipPath }));
      refreshVisibleElementsAfterScroll();
      if (!parentVisible) continue;
      for (let ancestor = parent; ancestor && ancestor !== board; ancestor = ancestor.parentElement) {
        if (visibleRegion(ancestor, { alreadyScrolled: factsFor(ancestor).hasClipPath })) visibleElementSet.add(ancestor);
      }
      const value = node.textContent || '';
      if (!value) continue;
      const range = document.createRange();
      range.selectNodeContents(node);
      const chain = chainToRoot(parent);
      const rects = [...range.getClientRects()];
      const visibleRects = rects.map((rect) => ({ rect, clipped: clippedRect(rect, chain) }));
      if (!facts.hasClipPath && !visibleRects.some(({ clipped }) => clipped && clipped.width >= 1 && clipped.height >= 1)) continue;
      const allFullyVisible = !facts.hasClipPath && visibleRects.length > 0 && visibleRects.every(({ rect, clipped }) => clipped && clipped.width >= 1 && clipped.height >= 1 &&
        rect.left >= clipped.left - 0.5 && rect.top >= clipped.top - 0.5 && rect.right <= clipped.right + 0.5 && rect.bottom <= clipped.bottom + 0.5);
      if (allFullyVisible) {
        textParts.push(value);
        continue;
      }
      let offset = 0;
      for (const char of value) {
        const start = offset;
        offset += char.length;
        range.setStart(node, start);
        range.setEnd(node, offset);
        const charRects = [...range.getClientRects()];
        const charVisible = charRects.some((rect) => {
          const clipped = clippedRect(rect, chain);
          if (!clipped || clipped.width < 1 || clipped.height < 1) return false;
          if (!facts.hasClipPath) return true;
          const target = document.elementFromPoint((rect.left + rect.right) / 2, (rect.top + rect.bottom) / 2);
          return target && (parent === target || parent.contains(target));
        });
        if (charVisible) textParts.push(char);
      }
    }
    const text = textParts.join('').replace(/\s+/g, ' ').trim().length;
    const elements = visibleElementSet.size;
    const media = [...visibleElementSet].filter((el) => ['img', 'svg', 'canvas', 'video'].includes(el.localName.toLowerCase())).length;
    return { found: true, visible: true, text, elements, media };
  } finally {
    pointerStyle.remove();
  }
}

export function boardVerdict({ found, visible, text, elements, media, templateSwitched = true, version = '', minElements = MIN_BOARD_ELEMENTS, minText = MIN_BOARD_TEXT }) {
  const note = `${text} 字、${elements} 个可见元素、${media} 个图像`;
  if (!templateSwitched) return { pass: false, note: `模板没切到方案 ${version.toUpperCase()}` };
  if (!found) return { pass: false, note: `没找到画板；${note}` };
  if (!visible) return { pass: false, note: `画板不可见；${note}` };
  const unmet = [];
  if (elements < minElements) unmet.push(`可见元素不足 ${minElements} 个（${elements}）`);
  if (text < minText && media < 1) unmet.push(`文字不足 ${minText} 字（${text}），且没有图像类元素`);
  return { pass: unmet.length === 0, note: unmet.length ? `${note}；未通过：${unmet.join('；')}` : note };
}

// Artifact 发布时会给页面包上 doctype 和 head；和 check.mjs 同一个写法
export function wrap(html) {
  return /^\s*<!doctype/i.test(html) ? html
    : '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
      + '<style>:root{color-scheme:light;padding-top:env(safe-area-inset-top);padding-bottom:env(safe-area-inset-bottom)}body{margin:0;font:14px system-ui,sans-serif}img{max-width:100%}[hidden]{display:none!important}</style>'
      + '</head><body>' + html + '</body></html>';
}

// 两个脚本共用的参数解析：<页面> --out <目录> [--original <原页面>]，顺序随意。
// 写了选项却没给值（后面没东西，或紧跟着另一个 --选项）时返回 error，不当成没写，免得样式比对被悄悄跳过。
// 只留一版的改版（SKILL 第 7 步，三版都不满意时）用 --single：只查 #va
export const boards = (single) => (single ? ['a'] : ['a', 'b', 'c']);

export function parseArgs(argv) {
  const res = { page: null, out: null, original: null, single: argv.includes('--single'), error: null };
  const taken = new Set();
  for (const [flag, key] of [['--out', 'out'], ['--original', 'original']]) {
    const i = argv.indexOf(flag);
    if (i < 0) continue;
    const v = argv[i + 1];
    if (v === undefined || v.startsWith('--')) { res.error ??= `${flag} 后面要跟一个值`; continue; }
    res[key] = v;
    taken.add(i + 1);
  }
  res.page = argv.find((a, i) => !a.startsWith('--') && !taken.has(i)) ?? null;
  return res;
}

export async function main(argv) {
  const die = (msg) => { console.error(msg); return 2; };
  const { page, out, original: orig, single, error } = parseArgs(argv);
  if (error) return die(error);
  if (!page || !out) return die('用法：node style-diff.mjs <三版页面.html> --out <证据目录> [--original <原页面.html 或网址>]');
  const file = path.resolve(page);
  const outDir = path.resolve(out.replace(/^~(?=\/)/, os.homedir()));
  if (!fs.existsSync(file)) return die(`找不到页面：${file}`);
  if (/^\/(private\/)?tmp\//.test(outDir)) return die('证据目录不能在 /tmp（G-01），换成项目约定的持久目录');
  const origUrl = !orig ? null : /^https?:|^file:/.test(orig) ? orig : fs.existsSync(path.resolve(orig)) ? pathToFileURL(path.resolve(orig)).href : null;
  if (orig && !origUrl) return die(`找不到原页面：${orig}`);
  const pw = findPlaywright();
  const chromium = pw && await loadChromium(pw);
  if (!chromium) return die('找不到 Playwright：设 UI_PREFLIGHT_PLAYWRIGHT=<装了 @playwright/test 的项目目录>');

  fs.mkdirSync(path.join(outDir, 'wrapped'), { recursive: true });
  const wrapped = path.join(outDir, 'wrapped', path.basename(file));
  fs.writeFileSync(wrapped, wrap(fs.readFileSync(file, 'utf8')));
  const url = pathToFileURL(wrapped).href;

  const browser = await chromium.launch();
  try {
    const tab = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const read = async (target, scope) => {
      await tab.goto(target, { waitUntil: 'load' });
      await tab.evaluate(() => document.fonts?.ready);
      return tab.evaluate(collect, scope);
    };
    const original = origUrl ? { src: orig, values: await read(origUrl, null) } : null;
    const versions = {};
    for (const v of boards(single)) versions[v.toUpperCase()] = await read(`${url}#bare-${v}`, `#v${v}`);
    const md = render({ page: file, original, versions });
    fs.writeFileSync(path.join(outDir, 'style-diff.md'), md);
    console.log(md);
    return 0;
  } finally {
    await browser.close();
  }
}

if (process.argv[1] && fs.realpathSync(process.argv[1]) === fs.realpathSync(fileURLToPath(import.meta.url))) {
  process.exit(await main(process.argv.slice(2)));
}
