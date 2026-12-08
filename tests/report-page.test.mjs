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
const build = (src, dir) => { const out = path.join(dir, path.basename(src).replace('.src', '')); const r = node(buildJs, src, out); assert.equal(r.status, 0, r.stderr); return out; };

// 最小的一份已构建报告：可视化方案、首屏、导航、一节；body 换成要测的内容
const PLAN = '<!-- 可视化方案\n| 节 | 回答的问题 | 种类 | 用什么画 | 为什么 |\n| 01 | 哪些数字能用 | 数据 | bars | 比大小 |\n-->';
const CHECK = '<!-- 规则对照\n| 规则 | 做到了没有 | 证据 |\n| 首屏 | 做到 | lint 通过 |\n-->';
const H1 = '新人回得慢，<mark>慢在第一句</mark>', H2 = '先讲口径：哪些数字<mark>能直接用</mark>';
const mini = (body, plan = PLAN, h1 = H1, h2 = H2, check = CHECK) => `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">${plan}<style>/* 报告长页组件库 */</style></head><body>
<header class="top"><nav class="nav"><a href="#s-a">数据口径</a></nav></header><main>
<header class="hero"><h1>${h1}</h1><div class="evid"><ul class="figs"><li><b>1</b><span>说明</span></li></ul></div><dl class="meta"><div><dt>口径</dt><dd>15 天</dd></div></dl></header>
<section class="sec" id="s-a"><div class="sh"><h2 data-n="01">${h2}</h2></div><div class="bd">${body}</div></section>
</main>${check}</body></html>`;
const lintHtml = (html, final = true) => { const dir = tmp(); const f = path.join(dir, 'r.html'); fs.writeFileSync(f, html); return final ? node(lintJs, f, '--final') : node(lintJs, f); };
const viz = (type, spec, cap) => `<figure class="fig" data-viz="${type}"><script type="application/json">${JSON.stringify(spec)}</script><figcaption class="cap"><b>图 1</b>${cap}</figcaption></figure>`;
const scene = (attrs, cap, n = 1) => `<figure class="fig" data-kind="scene"${attrs}><div><svg viewBox="0 0 10 10"></svg></div><figcaption class="cap"><b>图 ${n}</b>${cap}</figcaption></figure>`;
const radar = { series: [{ name: '新人' }, { name: '老手' }], axes: [{ label: '甲', values: [1, 2] }, { label: '乙', values: [3, 1] }, { label: '丙', values: [2, 2] }] };

test('填好的最小报告 lint --final 通过', () => {
  const r = lintHtml(mini(viz('bars', { items: [{ label: '甲', value: 1 }] }, '甲最多')));
  assert.equal(r.status, 0, r.stdout);
  assert.match(r.stdout, /✅ 通过/);
});

test('空骨架：--final 拦下「【待填」，平时只提示', () => {
  const out = build(path.join(skill, 'assets', 'starter.src.html'), tmp());
  const fin = node(lintJs, out, '--final');
  assert.equal(fin.status, 1);
  assert.match(fin.stdout, /处「【待填」没填/);
  const draft = node(lintJs, out);
  assert.equal(draft.status, 0, draft.stdout);
});

test('没有可视化方案：--final 不通过', () => {
  const r = lintHtml(mini(viz('bars', { items: [{ label: '甲', value: 1 }] }, '甲最多'), ''));
  assert.equal(r.status, 1);
  assert.match(r.stdout, /没有可视化方案/);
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

test('已删除的场景组件都报“不认识的组件”', () => {
  for (const t of ['dayline', 'scene-day', 'mock-chat', 'mock-workbench', 'mock-calendar']) {
    const r = lintHtml(mini(viz(t, { board: { title: 'x', note: '示意' } }, '一天')));
    assert.equal(r.status, 1, t);
    assert.match(r.stdout, new RegExp(`不认识的组件：${t}`));
  }
});

test('画板和场景图：没写“示意”判不通过，写了就通过', () => {
  const noBoard = lintHtml(mini(scene(' data-board="1440 宽" data-title="今日视图"', '销售在看今日视图')));
  assert.equal(noBoard.status, 1);
  assert.match(noBoard.stdout, /画板「今日视图」的 data-board 没写“示意”/);
  const noCap = lintHtml(mini(scene('', '班主任在教室门口回家长消息')));
  assert.equal(noCap.status, 1);
  assert.match(noCap.stdout, /场景图没写“示意”/);
  const ok = lintHtml(mini(scene(' data-board="1440 宽 · 数据为示意" data-title="今日视图"', '销售在看今日视图')));
  assert.equal(ok.status, 0, ok.stdout);
});

test('一节放两张场景图给提示，不拦', () => {
  const r = lintHtml(mini(scene(' data-surface="企微会话窗口"', '示意：上午', 1) + scene(' data-surface="企微会话窗口"', '示意：下午', 2)));
  assert.equal(r.status, 0, r.stdout);
  assert.match(r.stdout, /放了 2 张场景图/);
});

test('新组件缺必填字段判不通过', () => {
  const r = lintHtml(mini(viz('heatmap', { rows: ['a'], cols: ['b'] }, '缺 values')));
  assert.equal(r.status, 1);
  assert.match(r.stdout, /组件 heatmap 缺必填字段 values/);
});

test('字号层级：主标题、小标题 / 图前观点、副标题、正文、小字，相邻两级差 1.2 倍以上', () => {
  const css = fs.readFileSync(path.join(skill, 'assets', 'kit.css'), 'utf8');
  const tok = (n) => { const m = css.match(new RegExp(`--${n}:\\s*(?:clamp\\(\\s*)?([\\d.]+)px`)); assert.ok(m, `kit.css 缺 --${n}`); return +m[1]; };
  const rule = (sel) => { const m = css.match(new RegExp(`(?:^|\\n)${sel.replace('.', '\\.')}\\{[^}]*font-size:\\s*([^;}]+)`)); assert.ok(m, `kit.css 缺 ${sel} 的字号`); const v = m[1].trim(); const r = v.match(/^var\(--([\w-]+)\)$/); return r ? tok(r[1]) : parseFloat(v); };
  const lv = [['主标题 h2（最小值）', tok('fs-1')], ['小标题 .h3', rule('.h3')], ['图前观点 .pt', rule('.pt')], ['副标题 .lead', rule('.lead')], ['正文', tok('fs-3')], ['小字', tok('fs-4')]];
  assert.equal(lv[1][1], lv[2][1], '小标题和图前观点同一级');
  for (const [i, [name, px]] of lv.entries()) {
    if (i === 0 || i === 2) continue;
    const [pn, pp] = lv[i === 3 ? 2 : i - 1];
    assert.ok(pp / px >= 1.2, `${pn} ${pp}px 和 ${name} ${px}px 只差 ${(pp / px).toFixed(2)} 倍`);
  }
});

test('标题：h2 明显过长、带分号、没高亮或高亮两处都判不通过；略超建议长度只提示', () => {
  const body = viz('bars', { items: [{ label: '甲', value: 1 }] }, '甲最多');
  const soft = lintHtml(mini(body, PLAN, H1, '聊天记录里近一半时间花在<mark>固定事务</mark>上，用户最常找排课和老师'));
  assert.equal(soft.status, 0, soft.stdout); assert.match(soft.stdout, /比建议的 20 字长/);
  const cases = [
    ['聊天记录里近一半时间花在<mark>固定事务</mark>上，用户最常找的是排课和老师，找老师最难一次办完', /太长了（建议 20 字以内）/],
    ['这些职能都要留；<mark>谁来做</mark>已有方向', /分号/],
    ['事务执行占了一半聊天时间', /没有高亮/],
    ['<mark>事务执行</mark>占了<mark>一半</mark>聊天时间', /高亮了 2 处/],
  ];
  for (const [h2, re] of cases) { const r = lintHtml(mini(body, PLAN, H1, h2)); assert.equal(r.status, 1, h2); assert.match(r.stdout, re, h2); }
  assert.equal(lintHtml(mini(body, PLAN, H1, '事务执行占了<mark>一半</mark>聊天时间')).status, 0);
});

test('首屏论点：h1 明显过长或没高亮判不通过；略超建议长度只提示', () => {
  const body = viz('bars', { items: [{ label: '甲', value: 1 }] }, '甲最多');
  const soft = lintHtml(mini(body, PLAN, '班主任工作以事务执行为主，岗位价值集中在<mark>协调、判断与责任承接</mark>'));
  assert.equal(soft.status, 0, soft.stdout); assert.match(soft.stdout, /首屏论点.*比建议的 24 字长/);
  const long = lintHtml(mini(body, PLAN, '固定事务占了班主任近一半的聊天时间，而离不开人的部分只有一成多，<mark>其余都可以交给 AI</mark>'));
  assert.equal(long.status, 1); assert.match(long.stdout, /首屏论点.*太长了（建议 24 字以内）/);
  const plain = lintHtml(mini(body, PLAN, '班主任的时间多花在事务执行上'));
  assert.equal(plain.status, 1); assert.match(plain.stdout, /首屏论点.*没有高亮/);
});

test('图前观点：一节两张以上数据图，每张图前都要有一句观点；只有一张时标题就是观点', () => {
  const fig = (n) => `<figure class="fig" data-viz="bars"><script type="application/json">{"items":[{"label":"甲","value":${n}}]}</script><figcaption class="cap"><b>图 ${n}</b>按条数算</figcaption></figure>`;
  const pt = (t) => `<h3 class="pt">${t}</h3>`;
  const miss = lintHtml(mini(pt('排课是<mark>第一大需求</mark>') + fig(1) + fig(2)));
  assert.equal(miss.status, 1); assert.match(miss.stdout, /图 2 前面没有图前观点/);
  const ok = lintHtml(mini(pt('排课是<mark>第一大需求</mark>') + fig(1) + pt('找老师的事<mark>最难一次办完</mark>') + fig(2)));
  assert.equal(ok.status, 0, ok.stdout);
  assert.equal(lintHtml(mini(fig(1))).status, 0);
  const long = lintHtml(mini(pt('学生和家长主动找班主任最常为了排课，其次是找老师和换老师，再其次是问学情和续费购买') + fig(1) + pt('办成率低') + fig(2)));
  assert.equal(long.status, 1); assert.match(long.stdout, /图前观点.*太长了（建议 24 字以内）/);
});

test('一节超过 5 张数据图给提示：核心论证之外的挪进附录', () => {
  const figs = [1, 2, 3, 4, 5, 6].map((n) => `<h3 class="pt">第 ${n} 个观点</h3><figure class="fig" data-viz="bars"><script type="application/json">{"items":[{"label":"甲","value":1}]}</script><figcaption class="cap"><b>图 ${n}</b>按条数算</figcaption></figure>`).join('');
  const r = lintHtml(mini(figs));
  assert.equal(r.status, 0, r.stdout); assert.match(r.stdout, /正文放了 6 张数据图/);
  // 补充验证放进折叠区（<details>）的不算：规则就是让它们挪进折叠区
  const folded = figs.split('<h3 class="pt">第 5').join('<details><summary>补充验证</summary><h3 class="pt">第 5') + '</details>';
  const f = lintHtml(mini(folded));
  assert.equal(f.status, 0, f.stdout); assert.doesNotMatch(f.stdout, /张数据图/);
});

test('场景图要写画的是哪块真实界面或场合（data-surface）；画板算写了', () => {
  const bad = lintHtml(mini(scene('', '示意：学生来问、导师没回')));
  assert.equal(bad.status, 1); assert.match(bad.stdout, /场景图没写画的是哪块真实界面/);
  assert.equal(lintHtml(mini(scene(' data-surface="班主任的企微电脑端会话窗口"', '示意：学生来问'))).status, 0);
  assert.equal(lintHtml(mini(scene(' data-board="1440 宽 · 示意" data-title="企微电脑端"', '学生来问'))).status, 0);
});

test('演示秒数超过 20 判不通过', () => {
  const play = (sec) => mini(scene(' data-surface="企微会话窗口"', '示意')) .replace('</body>', `<script>RK.ready(() => RK.timeline(document.querySelector('figure'), {render: () => '', seconds: ${sec}}));</script></body>`);
  const bad = lintHtml(play(90));
  assert.equal(bad.status, 1); assert.match(bad.stdout, /演示 90 秒/);
  assert.equal(lintHtml(play(14)).status, 0);
});

test('规则对照：--final 时没有或没填完就不通过，平时只提示', () => {
  const body = viz('bars', { items: [{ label: '甲', value: 1 }] }, '甲最多');
  const none = lintHtml(mini(body, PLAN, H1, H2, ''));
  assert.equal(none.status, 1); assert.match(none.stdout, /没有规则对照/);
  assert.equal(lintHtml(mini(body, PLAN, H1, H2, ''), false).status, 0);
  const todo = lintHtml(mini(body, PLAN, H1, H2, '<!-- 规则对照\n| 首屏 | 【待填】 | |\n-->'));
  assert.equal(todo.status, 1); assert.match(todo.stdout, /「【待填」/);
});

// ---------- 真浏览器 ----------
const hasPlaywright = () => { try { return Boolean(findPlaywright()); } catch { return false; } };
const skip = { skip: !hasPlaywright() && '本机没有 Playwright' };
const open = async (browser, file, reducedMotion = 'reduce') => {
  const page = await browser.newPage({ viewport: { width: 1200, height: 800 }, reducedMotion });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route(/^https?:/, (r) => r.abort()); // 不连外网：字体加载不了也要能画
  await page.goto(pathToFileURL(file).href);
  return { page, errs };
};

test('真浏览器：参考页里每个组件都画出来，没有红框、没有脚本报错', skip, async () => {
  const browser = await (await loadChromium(findPlaywright())).launch();
  try {
    const { page, errs } = await open(browser, build(path.join(skill, 'assets', 'gallery.src.html'), tmp()));
    const res = await page.evaluate(() => [...document.querySelectorAll('figure[data-viz]')].map((f) => ({ type: f.dataset.viz, err: f.querySelector('.rk-err')?.textContent || '', kids: f.querySelector('.viz')?.childElementCount || 0 })));
    assert.deepEqual(errs, []);
    assert.deepEqual(res.filter((r) => r.err || !r.kids), []);
    assert.deepEqual([...new Set(res.map((r) => r.type))].sort(), ['bars', 'compare', 'donut', 'flow', 'graph', 'heatmap', 'line', 'radar', 'roadmap', 'scorecard', 'states', 'units']);
    await page.focus('[data-viz="line"] .lc-plot');
    for (let k = 0; k < 12; k++) await page.keyboard.press('ArrowRight');
    assert.match(await page.textContent('[data-viz="line"] .lc-read'), /^11 时.*老手 A 29\.8%/);
  } finally { await browser.close(); }
});

// 一张现画的小场景：一个 SVG 文本随时间变；两个关键时刻；画板包着它
const sceneSrc = `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><link rel="stylesheet" href="kit.css"></head><body data-bg="off">
<div style="height:1400px"></div>
<figure class="fig" id="sc" data-kind="scene" data-board="1440 宽 · 示意" data-title="测试画面"><div style="height:300px"><svg viewBox="0 0 1440 300" width="1440" height="300"><text id="lbl" x="20" y="40" fill="var(--ink)">24:00</text></svg></div><figcaption class="cap"><b>图 1</b>示意</figcaption></figure>
<script src="kit.js"></script>
<script>
RK.ready(() => {
  window.calls = [];
  window.tl = RK.timeline(document.getElementById('sc'), {
    hold: 150, density: [1, 2, 3, 4],
    marks: [{ t: 510, until: 516, label: '晨会' }, { t: 1320, label: '收口' }],
    render: (t) => { window.calls.push(t); const s = String(Math.floor(t / 60)).padStart(2, '0') + ':' + String(Math.floor(t % 60)).padStart(2, '0'); document.getElementById('lbl').textContent = t >= 1440 ? '24:00' : s; return t >= 516 ? '晨会处理完' : '还没到晨会'; }
  });
});
</script></body></html>`;
const sceneState = (page) => page.evaluate(() => ({ lbl: document.getElementById('lbl').textContent, now: document.querySelector('.tlc-now').textContent, say: document.querySelector('.tlc-say').textContent, range: document.querySelector('.tlc input').value }));

test('真浏览器：画板包住现画的界面并按宽度缩放；播放器默认终态，拖动和跳转都由 render 画出', skip, async () => {
  const dir = tmp(); const src = path.join(dir, 'scene.src.html'); fs.writeFileSync(src, sceneSrc);
  const browser = await (await loadChromium(findPlaywright())).launch();
  try {
    const { page, errs } = await open(browser, build(src, dir));
    const b = await page.evaluate(() => { const fig = document.getElementById('sc'), art = fig.querySelector('.board .art'); return { inArt: Boolean(art && art.querySelector('#lbl')), vp: fig.querySelector('.vp').getBoundingClientRect().height, scale: art.style.transform, cap: fig.lastElementChild.tagName, ctlBeforeCap: fig.querySelector('.tlc').nextElementSibling?.tagName }; });
    assert.equal(b.inArt, true); assert.ok(b.vp > 0 && b.vp < 300, String(b.vp)); assert.match(b.scale, /scale\(0\.\d+\)/);
    assert.deepEqual([b.cap, b.ctlBeforeCap], ['FIGCAPTION', 'FIGCAPTION']);
    let s = await sceneState(page);
    assert.deepEqual([s.lbl, s.now, s.say], ['24:00', '24:00', '晨会处理完']);
    await page.evaluate(() => { const r = document.querySelector('.tlc input'); r.value = 600; r.dispatchEvent(new Event('input')); });
    s = await sceneState(page); assert.deepEqual([s.lbl, s.now], ['10:00', '10:00']);
    await page.evaluate(() => { const r = document.querySelector('.tlc input'); r.value = 300; r.dispatchEvent(new Event('input')); });
    assert.equal((await sceneState(page)).say, '还没到晨会');
    await page.click('[data-j="0"]'); assert.equal((await sceneState(page)).now, '08:36');
    await page.click('.board .zoom'); assert.equal(await page.evaluate(() => document.querySelector('.board').classList.contains('full')), true);
    assert.deepEqual(errs, []);
  } finally { await browser.close(); }
});

test('真浏览器：减少动态效果时不自动播放，点播放只停在各个关键时刻和终点', skip, async () => {
  const dir = tmp(); const src = path.join(dir, 'scene.src.html'); fs.writeFileSync(src, sceneSrc.replace("hold: 150,", "hold: 150, autoplay: true,"));
  const browser = await (await loadChromium(findPlaywright())).launch();
  try {
    const { page } = await open(browser, build(src, dir));
    await page.locator('#sc').scrollIntoViewIfNeeded(); await page.waitForTimeout(300);
    assert.equal((await sceneState(page)).now, '24:00');
    await page.click('#sc [data-a=play]');
    const seen = []; const t0 = Date.now();
    while (Date.now() - t0 < 1200) { const c = (await sceneState(page)).now; if (seen.at(-1) !== c) seen.push(c); await page.waitForTimeout(25); }
    assert.deepEqual(seen, ['08:36', '22:00', '24:00']);
  } finally { await browser.close(); }
});

test('真浏览器：开着动效时 autoplay 进入视口自动从头播', skip, async () => {
  const dir = tmp(); const src = path.join(dir, 'scene.src.html'); fs.writeFileSync(src, sceneSrc.replace("hold: 150,", "hold: 150, autoplay: true,"));
  const browser = await (await loadChromium(findPlaywright())).launch();
  try {
    const { page } = await open(browser, build(src, dir), 'no-preference');
    assert.equal((await sceneState(page)).now, '24:00');
    await page.locator('#sc').scrollIntoViewIfNeeded(); await page.waitForTimeout(700);
    const s = await sceneState(page);
    assert.notEqual(s.now, '24:00'); assert.equal(await page.textContent('#sc [data-a=play] span'), '暂停');
  } finally { await browser.close(); }
});

test('真浏览器：整段演示按 seconds 走完，不因关键时刻的处理窗口长就拖慢', skip, async () => {
  // 复现 0.5.0 的问题：关键时刻 t 到 until 的整个窗口都放慢 40 倍，窗口长时（这里 6.5 小时）演示要拖几十秒
  const dir = tmp(); const src = path.join(dir, 'scene.src.html');
  fs.writeFileSync(src, sceneSrc.replace("hold: 150, density: [1, 2, 3, 4],", "hold: 150, seconds: 3,").replace("{ t: 510, until: 516, label: '晨会' }", "{ t: 510, until: 900, label: '晨会' }"));
  const browser = await (await loadChromium(findPlaywright())).launch();
  try {
    const { page } = await open(browser, build(src, dir), 'no-preference');
    await page.click('#sc [data-a=play]');
    const t0 = Date.now(); let mid = '';
    while (Date.now() - t0 < 8000) {
      if (!mid && Date.now() - t0 > 1200) mid = (await sceneState(page)).now;
      if ((await page.textContent('#sc [data-a=play] span')) !== '暂停') break;
      await page.waitForTimeout(50);
    }
    const took = Date.now() - t0;
    assert.notEqual(mid, '24:00', '1.2 秒时还不该播完');
    assert.ok(took > 2400 && took < 4500, `seconds: 3 应该 3 秒左右播完，实际 ${took} 毫秒`);
    assert.equal((await sceneState(page)).now, '24:00');
  } finally { await browser.close(); }
});

test('真浏览器：中性色（mute）的文字对比度不低于 3:1（大字）', skip, async () => {
  // 复现：t-mute 的 --t 是半透明灰线色，份额格图例的大字、徽标等用 color: var(--t) 时对比度只有 2.8
  const dir = tmp(); const src = path.join(dir, 'mute.src.html');
  fs.writeFileSync(src, `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><link rel="stylesheet" href="kit.css"></head><body data-bg="off">
<figure class="fig" data-viz="units"><script type="application/json">{"total":100,"cells":10,"cols":10,"parts":[{"label":"兑现","share":0.36,"tone":"acc","big":"35.6%"},{"label":"未兑现","share":0.64,"tone":"mute","big":"64.4%"}]}</script><figcaption class="cap"><b>图 1</b>示意</figcaption></figure>
<span class="bdg t-mute">只看方向</span><script src="kit.js"></script></body></html>`);
  const browser = await (await loadChromium(findPlaywright())).launch();
  try {
    const { page } = await open(browser, build(src, dir));
    const res = await page.evaluate(() => {
      const rgb = (s) => s.match(/[\d.]+/g).map(Number);
      const lum = ([r, g, b]) => [r, g, b].map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }).reduce((a, v, i) => a + v * [0.2126, 0.7152, 0.0722][i], 0);
      const bg = [17, 19, 24]; // --panel 一带的底色
      return ['.u-part.t-mute b', '.bdg.t-mute'].map((sel) => {
        const [r, g, b, a = 1] = rgb(getComputedStyle(document.querySelector(sel)).color);
        const c = [r, g, b].map((v, i) => v * a + bg[i] * (1 - a));
        const L1 = lum(c), L2 = lum(bg);
        return [sel, +((Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05)).toFixed(2)];
      });
    });
    for (const [sel, ratio] of res) assert.ok(ratio >= 3, `${sel} 对比度 ${ratio}`);
  } finally { await browser.close(); }
});

test('真浏览器：横条按 dp 显示小数；时间轴两端的刻度字不出界', skip, async () => {
  // 复现（第二轮盲测 E4）：横条把 41.0 显示成 41；时间轴最左的刻度字居中对在 0% 上，被切掉半截
  const dir = tmp(); const src = path.join(dir, 'fmt.src.html');
  fs.writeFileSync(src, sceneSrc.replace('<div style="height:1400px"></div>', '<figure class="fig" data-viz="bars"><script type="application/json">{"unit":"%","dp":1,"items":[{"label":"班主任","value":41},{"label":"系统","value":22.1}]}</script><figcaption class="cap"><b>图 0</b>示意</figcaption></figure>'));
  const browser = await (await loadChromium(findPlaywright())).launch();
  try {
    const { page } = await open(browser, build(src, dir));
    assert.deepEqual(await page.$$eval('.br-row .v', (els) => els.map((e) => e.textContent.trim())), ['41.0%', '22.1%']);
    const r = await page.evaluate(() => { const ax = document.querySelector('.tlc-ax').getBoundingClientRect(), sp = [...document.querySelectorAll('.tlc-ax span')].map((s) => s.getBoundingClientRect()); return { axL: ax.left, axR: ax.right, first: sp[0].left, last: sp.at(-1).right }; });
    assert.ok(r.first >= r.axL - 0.5, `最左刻度出界：${r.first} < ${r.axL}`);
    assert.ok(r.last <= r.axR + 0.5, `最右刻度出界：${r.last} > ${r.axR}`);
  } finally { await browser.close(); }
});

test('真浏览器：倍数对比能只亮观点说的那一行（focus），其余压成中性色', skip, async () => {
  // 复现（第二轮盲测 E4 图 16）：compare 的颜色只能按两组设，图前观点只说一行时没法只亮那一行
  const dir = tmp(); const src = path.join(dir, 'cp.src.html');
  fs.writeFileSync(src, `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><link rel="stylesheet" href="kit.css"></head><body data-bg="off">
<figure class="fig" data-viz="compare"><script type="application/json">{"a":{"name":"跟进","tone":"acc"},"b":{"name":"没跟进","tone":"acc2"},"metrics":[{"name":"学习跟进","a":12,"b":3,"focus":true},{"name":"关系维护","a":6,"b":3}]}</script><figcaption class="cap"><b>图 1</b>示意</figcaption></figure>
<script src="kit.js"></script></body></html>`);
  const browser = await (await loadChromium(findPlaywright())).launch();
  try {
    const { page } = await open(browser, build(src, dir));
    const rows = await page.$$eval('.cp-row', (els) => els.map((r) => [r.querySelector('.nm').firstChild.textContent, r.querySelector('.cp-bar').className]));
    assert.deepEqual(rows.map(([n, c]) => [n, /t-mute/.test(c)]), [['学习跟进', false], ['关系维护', true]]);
  } finally { await browser.close(); }
});

// ---------- ChatGPT 第 1 轮审查（PR #206）提出的问题，先复现 ----------
const playTook = async (page, extra = async () => {}) => {
  await page.click('#sc [data-a=play]');
  const t0 = Date.now();
  await extra();
  while (Date.now() - t0 < 9000) { if ((await page.textContent('#sc [data-a=play] span')) !== '暂停') break; await page.waitForTimeout(40); }
  return Date.now() - t0;
};
test('真浏览器：关键时刻窗口盖满全程（单个、重叠、贴边）时整段仍按 seconds 播完（审查 P1-01）', skip, async () => {
  const cases = {
    单个盖满: "marks: [{ t: 0, until: 1440, label: '全天' }],",
    重叠盖满: "marks: [{ t: 0, until: 800, label: '上午' }, { t: 700, until: 1440, label: '下午' }],",
    首尾贴边: "marks: [{ t: 0, until: 720, label: '前半' }, { t: 720, until: 1440, label: '后半' }],",
  };
  const browser = await (await loadChromium(findPlaywright())).launch();
  try {
    for (const [name, marks] of Object.entries(cases)) {
      const dir = tmp(); const src = path.join(dir, 'scene.src.html');
      fs.writeFileSync(src, sceneSrc.replace("hold: 150, density: [1, 2, 3, 4],", 'hold: 150, seconds: 3,').replace(/marks: \[[^\]]*\],/, marks));
      const { page } = await open(browser, build(src, dir), 'no-preference');
      const took = await playTook(page);
      assert.ok(took > 2500 && took < 4000, `${name}：seconds: 3 应该 3 秒左右播完，实际 ${took} 毫秒`);
      await page.close();
    }
  } finally { await browser.close(); }
});
test('真浏览器：主线程卡顿时不丢播放时间，整段仍接近 seconds（审查 P2-05）', skip, async () => {
  const dir = tmp(); const src = path.join(dir, 'scene.src.html');
  fs.writeFileSync(src, sceneSrc.replace("hold: 150, density: [1, 2, 3, 4],", 'hold: 150, seconds: 3,'));
  const browser = await (await loadChromium(findPlaywright())).launch();
  try {
    const { page } = await open(browser, build(src, dir), 'no-preference');
    const took = await playTook(page, async () => { for (let i = 0; i < 8; i++) { await page.evaluate(() => { const e = performance.now() + 200; while (performance.now() < e); }); await page.waitForTimeout(60); } });
    assert.ok(took < 3600, `卡顿 8 次各 200 毫秒，整段应仍在 3 秒左右，实际 ${took} 毫秒`);
  } finally { await browser.close(); }
});
test('真浏览器：倍数对比的 focus 对落在区间内的行也生效（审查 P2-06）', skip, async () => {
  const dir = tmp(); const src = path.join(dir, 'cp.src.html');
  fs.writeFileSync(src, `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><link rel="stylesheet" href="kit.css"></head><body data-bg="off">
<figure class="fig" data-viz="compare"><script type="application/json">{"a":{"name":"甲","tone":"acc"},"b":{"name":"乙","tone":"acc2"},"metrics":[{"name":"回复率","a":5,"b":[4,6],"focus":true},{"name":"客户数","a":8,"b":2}]}</script><figcaption class="cap"><b>图 1</b>示意</figcaption></figure>
<script src="kit.js"></script></body></html>`);
  const browser = await (await loadChromium(findPlaywright())).launch();
  try {
    const { page } = await open(browser, build(src, dir));
    assert.equal(await page.$eval('.cp-even', (e) => e.classList.contains('on')), true);
    assert.match(await page.$eval('.cp-row:nth-of-type(2) .cp-bar, .cp-bar', (e) => e.className), /t-mute/);
  } finally { await browser.close(); }
});
test('标题里的分号只提示，不拦（审查 P2-01）', () => {
  const body = viz('bars', { items: [{ label: '甲', value: 1 }] }, '甲最多');
  const r = lintHtml(mini(body, PLAN, H1, '「先排课；再说别的」是<mark>常态</mark>'));
  assert.equal(r.status, 0, r.stdout); assert.match(r.stdout, /分号/);
});
test('演示秒数只查 RK.timeline 的调用，带属性的脚本也查（审查 P2-02）', () => {
  const base = mini(scene(' data-surface="企微会话窗口"', '示意'));
  const other = lintHtml(base.replace('</body>', '<script>const cfg = {seconds: 60};</script></body>'));
  assert.equal(other.status, 0, other.stdout);
  const mod = lintHtml(base.replace('</body>', "<script type=\"module\">RK.timeline(document.querySelector('figure'), {render: () => '', seconds: 45});</script></body>"));
  assert.equal(mod.status, 1); assert.match(mod.stdout, /演示 45 秒/);
});
test('首屏没有 h1 判不通过；hero 多带一个类名也认（审查 P2-03）', () => {
  const body = viz('bars', { items: [{ label: '甲', value: 1 }] }, '甲最多');
  const noH1 = lintHtml(mini(body).replace(/<h1>[\s\S]*?<\/h1>/, ''));
  assert.equal(noH1.status, 1); assert.match(noH1.stdout, /首屏没有论点/);
  const cls = lintHtml(mini(body, PLAN, '班主任工作以事务执行为主').replace('<header class="hero">', '<header class="hero dark">'));
  assert.equal(cls.status, 1); assert.match(cls.stdout, /首屏论点.*没有高亮/);
});
test('--final 时规则对照、可视化方案只有标记没有内容判不通过（审查 P2-04）', () => {
  const body = viz('bars', { items: [{ label: '甲', value: 1 }] }, '甲最多');
  const emptyCheck = lintHtml(mini(body, PLAN, H1, H2, '<!-- 规则对照 -->'));
  assert.equal(emptyCheck.status, 1); assert.match(emptyCheck.stdout, /规则对照.*没有逐条/);
  const blankCell = lintHtml(mini(body, PLAN, H1, H2, '<!-- 规则对照\n| 规则 | 做到了没有 | 证据 |\n| 首屏 |  | |\n-->'));
  assert.equal(blankCell.status, 1); assert.match(blankCell.stdout, /规则对照.*没写做到了没有/);
  const emptyPlan = lintHtml(mini(body, '<!-- 可视化方案 -->'));
  assert.equal(emptyPlan.status, 1); assert.match(emptyPlan.stdout, /可视化方案.*没有逐节/);
});
test('嵌套折叠区里的图不算进正文张数（审查 P3-01）', () => {
  const fig = (n) => `<h3 class="pt">第 ${n} 个观点</h3><figure class="fig" data-viz="bars"><script type="application/json">{"items":[{"label":"甲","value":1}]}</script><figcaption class="cap"><b>图 ${n}</b>按条数算</figcaption></figure>`;
  const html = [1, 2, 3].map(fig).join('') + '<details><summary>补充</summary><details><summary>更多</summary>' + fig(4) + '</details>' + fig(5) + fig(6) + fig(7) + '</details>';
  const r = lintHtml(mini(html));
  assert.equal(r.status, 0, r.stdout); assert.doesNotMatch(r.stdout, /张数据图/);
});
