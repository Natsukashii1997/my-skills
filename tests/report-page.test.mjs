// report-page：检查脚本（纯 Node，任何环境都跑）和组件库（真浏览器）。
// 真浏览器那组要 Playwright：本机用 UI_PREFLIGHT_PLAYWRIGHT=<装了 @playwright/test 的项目目录> 指过去，
// 或在 ~/Documents/ChatGPT/个人/work/*/ 找到一份；没有就跳过（CI 上没装）。
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { findPlaywright, loadChromium } from '../skills/three-versions/scripts/style-diff.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const skill = path.join(here, '..', 'skills', 'report-page');
const lintJs = path.join(skill, 'scripts', 'lint.mjs');
const buildJs = path.join(skill, 'scripts', 'build.mjs');
const base = /^\/(private\/)?tmp(\/|$)/.test(os.tmpdir()) ? path.join(os.homedir(), '.cache') : os.tmpdir();
const tmp = () => { fs.mkdirSync(base, { recursive: true }); return fs.mkdtempSync(path.join(base, 'report-page-test-')); };
const node = (...args) => spawnSync(process.execPath, args, { encoding: 'utf8' });
const build = (src, dir) => { const out = path.join(dir, 'report.html'); const r = node(buildJs, src, out); assert.equal(r.status, 0, r.stderr); return out; };

// 最小的一份已构建报告：首屏、导航、一节，节里放要测的那张图
const mini = (fig) => `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>/* 报告长页组件库 */</style></head><body>
<header class="top"><nav class="nav"><a href="#s-a">数据口径</a></nav></header><main>
<header class="hero"><h1>论点</h1><div class="evid"><ul class="figs"><li><b>1</b><span>说明</span></li></ul></div><dl class="meta"><div><dt>口径</dt><dd>15 天</dd></div></dl></header>
<section class="sec" id="s-a"><div class="sh"><h2 data-n="01">先讲口径：哪些数字能直接用</h2></div><div class="bd">${fig}</div></section>
</main></body></html>`;
const lintHtml = (html) => { const dir = tmp(); const f = path.join(dir, 'r.html'); fs.writeFileSync(f, html); return node(lintJs, f, '--final'); };
const viz = (type, spec, cap) => `<figure class="fig" data-viz="${type}"><script type="application/json">${JSON.stringify(spec)}</script><figcaption class="cap"><b>图 1</b>${cap}</figcaption></figure>`;
const radar = { series: [{ name: '新人' }, { name: '老手' }], axes: [{ label: '甲', values: [1, 2] }, { label: '乙', values: [3, 1] }, { label: '丙', values: [2, 2] }] };

test('样例构建后 lint --final 通过', () => {
  const r = node(lintJs, build(path.join(skill, 'assets', 'example.src.html'), tmp()), '--final');
  assert.equal(r.status, 0, r.stdout);
  assert.match(r.stdout, /✅ 通过/);
});

test('图注编号：「<b>图 1</b>5 / 8…」不能读成「图 15」', () => {
  const r = lintHtml(mini('<figure class="fig"><div>图</div><figcaption class="cap"><b>图 1</b>5 / 8 的人这样做</figcaption></figure>'));
  assert.equal(r.status, 0, r.stdout);
  assert.doesNotMatch(r.stdout, /编号不连续/);
});

test('雷达图：图注没写怎么归一判不通过，写了就通过', () => {
  const bad = lintHtml(mini(viz('radar', radar, '两个人的画像')));
  assert.equal(bad.status, 1);
  assert.match(bad.stdout, /雷达图的图注没写怎么归一/);
  const ok = lintHtml(mini(viz('radar', radar, '两个人的画像，各轴除以两人里的最大值归一')));
  assert.equal(ok.status, 0, ok.stdout);
});

test('已删除的 dayline 报“不认识的组件”', () => {
  const r = lintHtml(mini(viz('dayline', { hours: Array(24).fill(1), moments: [] }, '一天')));
  assert.equal(r.status, 1);
  assert.match(r.stdout, /不认识的组件：dayline/);
});

test('场景图：画板 note 没写“示意”、hours 不是 24 个，都判不通过', () => {
  const r = lintHtml(mini(viz('scene-day', { board: { title: '某人的电脑', note: '1440 宽' }, hours: Array(23).fill(1), chats: [], moments: [] }, '一天')));
  assert.equal(r.status, 1);
  assert.match(r.stdout, /note 没写“示意”/);
  assert.match(r.stdout, /hours 要正好 24 个数/);
});

test('新组件缺必填字段判不通过', () => {
  const r = lintHtml(mini(viz('heatmap', { rows: ['a'], cols: ['b'] }, '缺 values')));
  assert.equal(r.status, 1);
  assert.match(r.stdout, /组件 heatmap 缺必填字段 values/);
});

// ---------- 真浏览器 ----------
const hasPlaywright = () => { try { return Boolean(findPlaywright()); } catch { return false; } };
const skip = { skip: !hasPlaywright() && '本机没有 Playwright' };

// 一张小场景图：两个会话、两个时刻；hold 调短，减少动态效果那条测试不用等太久
const sceneSpec = {
  board: { title: '测试电脑', note: '示意' }, app: { user: '销售 A' }, hours: Array.from({ length: 24 }, (_, i) => i), hold: 150,
  chats: [
    { id: 'a', name: '客户甲', msgs: [{ t: '07:00', who: '甲', text: '在吗', n: 2 }, { t: '12:00', who: '甲', text: '还有问题' }] },
    { id: 'b', name: '客户群', group: true, last: '昨天的话', time: '昨天', msgs: [{ t: '09:00', who: '乙', text: '群里提问', n: 3 }] }
  ],
  moments: [
    { t: '08:30', title: '晨会', act: { t: '08:32', open: 'a' }, reply: { t: '08:36', text: '早上好，马上处理' } },
    { t: '22:00', title: '收口', act: { t: '22:02' } }
  ]
};
const sceneSrc = (spec) => `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><link rel="stylesheet" href="kit.css"></head><body data-bg="off" style="width:1200px">
<div style="height:1400px"></div><figure class="fig" data-viz="scene-day"><script type="application/json">${JSON.stringify(spec)}</script><figcaption class="cap"><b>图 1</b>测试</figcaption></figure><script src="kit.js"></script></body></html>`;
const sceneState = (page) => page.evaluate(() => {
  const f = document.querySelector('[data-viz="scene-day"]'), q = (s) => f.querySelector(s);
  return {
    clock: q('.sn-clock').textContent, feed: q('.sn-fc').textContent, open: q('.sn-th b').textContent, typing: q('.sn-typed').textContent,
    toast: q('.sn-toast').classList.contains('on'), err: Boolean(f.querySelector('.rk-err')),
    unread: Object.fromEntries([...f.querySelectorAll('.sn-ci')].map((r) => [r.querySelector('b').textContent, r.hidden ? null : (r.querySelector('.sn-u').hidden ? 0 : +r.querySelector('.sn-u').textContent)])),
    bubbles: [...f.querySelectorAll('.sn-m')].map((m) => (m.classList.contains('me') ? '我：' : '') + m.querySelector('.sn-bb').textContent)
  };
});
const seek = (page, m) => page.evaluate((v) => { const r = document.querySelector('[data-viz="scene-day"] input[type=range]'); r.value = v; r.dispatchEvent(new Event('input')); }, m);

test('真浏览器：样例里每个组件都画出来，没有红框、没有脚本报错', skip, async () => {
  const chromium = await loadChromium(findPlaywright());
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' });
    const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await page.route(/^https?:/, (r) => r.abort()); // 不连外网：字体加载不了也要能画
    await page.goto(pathToFileURL(build(path.join(skill, 'assets', 'example.src.html'), tmp())).href);
    const res = await page.evaluate(() => [...document.querySelectorAll('figure[data-viz]')].map((f) => ({ type: f.dataset.viz, err: f.querySelector('.rk-err')?.textContent || '', kids: f.querySelector('.viz')?.childElementCount || 0 })));
    assert.deepEqual(errs, []);
    assert.deepEqual(res.filter((r) => r.err || !r.kids), []);
    for (const t of ['scene-day', 'line', 'donut', 'heatmap', 'radar']) assert.ok(res.some((r) => r.type === t), `样例里没用到 ${t}`);
    // 折线图：聚焦后按方向键读出这一格每组的值
    await page.focus('[data-viz="line"] .lc-plot');
    for (let k = 0; k < 12; k++) await page.keyboard.press('ArrowRight');
    assert.match(await page.textContent('[data-viz="line"] .lc-read'), /^11 时.*老手 A 29\.8%/);
  } finally { await browser.close(); }
});

test('真浏览器：场景图的画面由时间算出，拖到哪一刻就是哪一刻', skip, async () => {
  const chromium = await loadChromium(findPlaywright());
  const dir = tmp(); const src = path.join(dir, 'scene.src.html'); fs.writeFileSync(src, sceneSrc(sceneSpec));
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1200, height: 800 }, reducedMotion: 'reduce' });
    await page.goto(pathToFileURL(build(src, dir)).href);
    let s = await sceneState(page);
    assert.equal(s.err, false);
    assert.deepEqual([s.clock, s.feed, s.open], ['24:00', '2', '客户甲']); // 默认是终态
    await seek(page, 0); s = await sceneState(page);
    assert.deepEqual(s.unread, { 客户甲: null, 客户群: 0 }); // 还没来消息的会话不出现
    await seek(page, 8 * 60 + 31); s = await sceneState(page);
    assert.deepEqual([s.feed, s.toast, s.unread.客户甲], ['1', true, 2]); // 推送了，还没点开
    await seek(page, 8 * 60 + 34); s = await sceneState(page);
    assert.equal(s.open, '客户甲'); assert.equal(s.unread.客户甲, 0); assert.ok(s.typing.length > 0 && s.typing.length < 8, s.typing);
    await seek(page, 9 * 60 + 30); s = await sceneState(page);
    assert.deepEqual(s.bubbles, ['在吗', '我：早上好，马上处理']); assert.equal(s.unread.客户群, 3);
    await seek(page, 12 * 60); s = await sceneState(page);
    assert.equal(s.unread.客户甲, 0); // 正开着的会话来新消息不算未读
  } finally { await browser.close(); }
});

test('真浏览器：减少动态效果时不自动播放，点播放只停在各个时刻和 24:00', skip, async () => {
  const chromium = await loadChromium(findPlaywright());
  const dir = tmp(); const src = path.join(dir, 'scene.src.html'); fs.writeFileSync(src, sceneSrc(sceneSpec));
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1200, height: 800 }, reducedMotion: 'reduce' });
    await page.goto(pathToFileURL(build(src, dir)).href);
    await page.locator('[data-viz="scene-day"]').scrollIntoViewIfNeeded(); await page.waitForTimeout(300);
    assert.equal((await sceneState(page)).clock, '24:00');
    await page.click('[data-viz="scene-day"] [data-a=play]');
    const seen = []; const t0 = Date.now();
    while (Date.now() - t0 < 1200) { const c = (await sceneState(page)).clock; if (seen.at(-1) !== c) seen.push(c); await page.waitForTimeout(25); }
    assert.deepEqual(seen, ['08:36', '22:02', '24:00']);
  } finally { await browser.close(); }
});
