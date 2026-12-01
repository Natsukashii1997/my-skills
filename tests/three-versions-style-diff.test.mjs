// three-versions 的样式比对：纯函数在任何环境都跑；真浏览器那组要 Playwright，
// 本机用 UI_PREFLIGHT_PLAYWRIGHT=<装了 @playwright/test 的项目目录> 指过去，或在 ~/Documents/ChatGPT/个人/work/*/ 找到一份；没有就跳过（CI 上没装）。
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { boardVerdict, boards, countBoard, findPlaywright, loadChromium, main, newValues, parseArgs, render, wrap } from '../skills/three-versions/scripts/style-diff.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const testCache = path.join(here, '.cache');
const vals = (o) => Object.fromEntries(Object.entries(o).map(([k, vs]) => [k, Object.fromEntries(vs.map((v) => [v, { n: 1, sample: 'x' }]))]));

test('画板纯判定：元素门槛、文字或图像门槛、缺失画板、模板状态说明和说明数字', () => {
  assert.equal(boardVerdict({ found: true, visible: true, text: 40, elements: 4, media: 0 }).pass, false);
  assert.equal(boardVerdict({ found: true, visible: true, text: 2, elements: 5, media: 1 }).pass, true);
  assert.equal(boardVerdict({ found: false, visible: false, text: 0, elements: 0, media: 0 }).pass, false);
  assert.deepEqual(boardVerdict({ found: true, visible: true, text: 0, elements: 0, media: 0, templateSwitched: false, version: 'b' }), { pass: false, note: '模板没切到方案 B' });
  assert.equal(boardVerdict({ found: true, visible: true, text: 23, elements: 7, media: 2 }).note, '23 字、7 个可见元素、2 个图像');
});

test('原页面没有的值才算新值：16px 原有、15px 新出现', () => {
  const res = newValues(vals({ 字号: ['16px', '12px'] }), vals({ 字号: ['16px', '15px'], 文字颜色: ['rgb(1, 2, 3)'] }));
  assert.deepEqual(res.字号.map((e) => e.value), ['15px']);
  assert.deepEqual(res.文字颜色.map((e) => e.value), ['rgb(1, 2, 3)']);
});

test('三版和原页面用的值一样：没有新值', () => {
  const same = vals({ 字号: ['16px'], 圆角: ['4px'] });
  assert.deepEqual(newValues(same, same), {});
});

test('没给原页面（新页面）：只列用到的值，不说「原页面没有」', () => {
  const md = render({ page: 'p.html', original: null, versions: { A: vals({ 字号: ['14px'] }) } });
  assert.match(md, /方案 A 用到的值/);
  assert.match(md, /字号：14px/);
  assert.doesNotMatch(md, /原页面没有的值/);
});

test('从 <title> 写起的页面包上 doctype；已有 doctype 的不动', () => {
  assert.match(wrap('<title>x</title><p>y</p>'), /^<!doctype html>.*<body><title>x<\/title>/s);
  assert.equal(wrap('<!doctype html><p>y</p>'), '<!doctype html><p>y</p>');
});

test('参数解析：不写 --original 时页面路径照样认出来（第五轮盲测 E2 撞上的错），顺序随意', () => {
  assert.deepEqual(parseArgs(['p.html', '--out', 'o']), { page: 'p.html', out: 'o', original: null, single: false, error: null });
  assert.deepEqual(parseArgs(['--out', 'o', 'p.html']), { page: 'p.html', out: 'o', original: null, single: false, error: null });
  assert.deepEqual(parseArgs(['p.html', '--original', 'old.html', '--out', 'o']), { page: 'p.html', out: 'o', original: 'old.html', single: false, error: null });
  assert.equal(parseArgs(['--out', 'o']).page, null);
  assert.equal(parseArgs(['p.html', '--single', '--out', 'o']).single, true);
  assert.equal(parseArgs(['p.html', '--single', '--out', 'o']).page, 'p.html');
  assert.deepEqual(boards(true), ['a']);
  assert.deepEqual(boards(false), ['a', 'b', 'c']);
});

test('参数解析：写了 --original 或 --out 却没给值，报错，不当成没写（审查 TV151-P1-03）', () => {
  assert.match(parseArgs(['p.html', '--out', 'o', '--original']).error, /--original 后面要跟一个值/);
  assert.match(parseArgs(['p.html', '--original', '--out', 'o']).error, /--original 后面要跟一个值/);
  assert.match(parseArgs(['p.html', '--out']).error, /--out 后面要跟一个值/);
});

test('check.mjs 写了 --original 却没给值：退出码 2，不悄悄跳过样式比对', () => {
  fs.mkdirSync(testCache, { recursive: true });
  const page = path.join(testCache, 'tv-page.html');
  fs.mkdirSync(path.dirname(page), { recursive: true });
  fs.writeFileSync(page, '<title>x</title>');
  try {
    const r = spawnSync(process.execPath, [path.join(here, '..', 'skills', 'three-versions', 'scripts', 'check.mjs'), page, '--out', path.join(testCache, 'tv-none'), '--original'], { encoding: 'utf8' });
    assert.equal(r.status, 2);
    assert.match(r.stderr, /--original 后面要跟一个值/);
  } finally {
    fs.rmSync(page, { force: true });
  }
});

test('check.mjs 不写 --original 时不报用法错误', () => {
  const r = spawnSync(process.execPath, [path.join(here, '..', 'skills', 'three-versions', 'scripts', 'check.mjs'), path.join(here, 'no-such.html'), '--out', path.join(os.homedir(), '.cache', 'tv-none')], { encoding: 'utf8' });
  assert.equal(r.status, 2);
  assert.match(r.stderr, /找不到页面/);
  assert.doesNotMatch(r.stderr, /用法/);
});

function hasPlaywright() {
  try { return Boolean(findPlaywright()); } catch { return false; }
}

const shellFile = path.join(here, '..', 'skills', 'three-versions', 'assets', 'shell.html');
function fixtureShell({ a, b, c }) {
  let html = fs.readFileSync(shellFile, 'utf8')
    .replace('<!-- 方案 A 的产品界面，按 1440 宽画 -->', a)
    .replace('<!-- 方案 B -->', b)
    .replace('<!-- 方案 C -->', c)
    .replace(/\{\{[^}]*\}\}/g, '测试内容');
  return html;
}

test('真浏览器：每版新开页面直接加载 bare 哈希；首次载入不依赖延迟的 hashchange 处理', { skip: !hasPlaywright() && '本机没有 Playwright' }, async () => {
  const chromium = await loadChromium(findPlaywright());
  assert.ok(chromium);
  const base = /^\/(private\/)?tmp(\/|$)/.test(os.tmpdir()) ? path.join(os.homedir(), '.cache') : os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const dir = fs.mkdtempSync(path.join(base, 'tv-board-test-'));
  const browser = await chromium.launch();
  try {
    const source = fixtureShell({ a: '<div id="generated-a"></div>', b: '<div id="generated-b"></div>', c: '<div id="generated-c"></div>' });
    const script = `document.querySelector('#va').innerHTML=${JSON.stringify('<p>此处的文字由脚本生成，确保画板内容按渲染结果参与计数。</p><div style="width:24px;height:24px"></div><span style="display:block;width:24px;height:24px"></span><section style="width:24px;height:24px"></section><aside style="width:24px;height:24px"></aside>')};
      document.querySelector('#vb').innerHTML=${JSON.stringify('<p style="display:none">' + '隐藏内容'.repeat(30) + '</p><p style="opacity:0">' + '透明内容'.repeat(30) + '</p>' + '<i style="display:none;width:24px;height:24px"></i><b style="opacity:0;width:24px;height:24px"></b><em style="display:none;width:24px;height:24px"></em>')};
      document.querySelector('#vc').innerHTML=${JSON.stringify('<p>C 版独有的渲染文字内容，用来确认哈希打开的是正确画板。</p><div style="width:24px;height:24px"></div><span style="display:block;width:24px;height:24px"></span><section style="width:24px;height:24px"></section><aside style="width:24px;height:24px"></aside>')};`;
    const delayHash = `<script>const addListener=window.addEventListener;window.addEventListener=function(type,listener,...args){if(type==='hashchange')return addListener.call(this,type,function(...eventArgs){setTimeout(()=>listener.apply(this,eventArgs),300)},...args);return addListener.call(this,type,listener,...args)}</script>`;
    const renderBoards = `<script>${script}</script>`;
    const html = source.replace('<script>\n(function(){', `${delayHash}${renderBoards}<script>\n(function(){`);
    const file = path.join(dir, 'three.html');
    fs.writeFileSync(file, wrap(html));
    const url = pathToFileURL(file).href;
    for (const v of ['a', 'b', 'c']) {
      const tab = await browser.newPage();
      await tab.goto(`${url}#bare-${v}`, { waitUntil: 'load' });
      await tab.evaluate(() => document.fonts?.ready);
      const counts = await tab.evaluate(countBoard, `v${v}`);
      assert.equal(counts.visible, true, `#bare-${v} 应显示对应画板`);
      assert.equal(boardVerdict(counts).pass, v !== 'b');
      if (v === 'a' || v === 'c') {
        assert.ok(counts.text >= 20);
        assert.ok(counts.elements >= 5);
      }
      if (v === 'b') assert.equal(counts.elements, 0);
      assert.equal(await tab.locator(`#v${v}`).isVisible(), true);
      await tab.close();
    }
  } finally {
    await browser.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('真浏览器：SVG 计为图像类，文字不足时仍可通过', { skip: !hasPlaywright() && '本机没有 Playwright' }, async () => {
  const chromium = await loadChromium(findPlaywright());
  const base = /^\/(private\/)?tmp(\/|$)/.test(os.tmpdir()) ? path.join(os.homedir(), '.cache') : os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const dir = fs.mkdtempSync(path.join(base, 'tv-svg-board-test-'));
  const browser = await chromium.launch();
  try {
    const html = fixtureShell({ a: '<svg width="24" height="24" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/></svg>' + '<div style="width:24px;height:24px"></div>'.repeat(4), b: '', c: '' });
    const file = path.join(dir, 'svg.html');
    fs.writeFileSync(file, wrap(html));
    const tab = await browser.newPage();
    await tab.goto(`${pathToFileURL(file).href}#bare-a`, { waitUntil: 'load' });
    await tab.evaluate(() => document.fonts?.ready);
    const counts = await tab.evaluate(countBoard, 'va');
    assert.equal(counts.text < 20, true);
    assert.ok(counts.elements >= 5);
    assert.ok(counts.media >= 1);
    assert.equal(boardVerdict(counts).pass, true);
  } finally {
    await browser.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('真浏览器：透明文字、外层透明、溢出裁剪、clip-path 和极小缩放不计入内容', { skip: !hasPlaywright() && '本机没有 Playwright' }, async () => {
  const chromium = await loadChromium(findPlaywright());
  const base = /^\/(private\/)?tmp(\/|$)/.test(os.tmpdir()) ? path.join(os.homedir(), '.cache') : os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const dir = fs.mkdtempSync(path.join(base, 'tv-visibility-test-'));
  const browser = await chromium.launch();
  try {
    const invisibleDivs = '<div style="width:20px;height:20px"></div>'.repeat(5);
    const clipped = '<div style="position:absolute;left:1500px;top:0;width:80px;height:80px">裁剪外文字</div>'
      + '<div style="clip-path:inset(100%);width:80px;height:80px">裁剪文字</div>'
      + '<div style="transform:scale(0.001);width:800px;height:800px">缩小文字</div>'
      + '<div style="width:80px;height:30px;overflow:hidden;text-indent:-9999px">父元素裁剪文字不能计入</div>';
    const html = fixtureShell({ a: '', b: '', c: '' })
      .replace('</script>', `document.querySelector('#va').innerHTML=${JSON.stringify(`<p style="opacity:0">${'透明文字'.repeat(25)}</p>${invisibleDivs}`)};document.querySelector('#vb').innerHTML=${JSON.stringify(invisibleDivs)};document.querySelector('#vc').innerHTML=${JSON.stringify(clipped)};</script>`)
      .replace('</head>', '<style>.win[hidden-test]{opacity:0}</style></head>');
    const file = path.join(dir, 'visibility.html');
    fs.writeFileSync(file, wrap(html));
    const tab = await browser.newPage();
    const url = pathToFileURL(file).href;
    await tab.goto(`${url}#bare-a`, { waitUntil: 'load' });
    let result = await tab.evaluate(countBoard, 'va');
    assert.equal(result.text < 20, true);
    assert.equal(boardVerdict(result).pass, false);
    await tab.evaluate(() => { document.body.style.opacity = '0'; });
    result = await tab.evaluate(countBoard, 'va');
    assert.equal(result.visible, false);
    assert.equal(boardVerdict(result).pass, false);
    await tab.evaluate(() => { document.body.style.opacity = ''; });
    await tab.goto(`${url}#bare-c`, { waitUntil: 'load' });
    result = await tab.evaluate(countBoard, 'vc');
    assert.equal(result.elements, 1);
    assert.equal(result.text, 0);
    await tab.close();
  } finally {
    await browser.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('真浏览器：部分露出的文本按字符计数、visibility 可覆盖继承、clip-path 忽略 pointer-events', { skip: !hasPlaywright() && '本机没有 Playwright' }, async () => {
  const chromium = await loadChromium(findPlaywright());
  const base = /^\/(private\/)?tmp(\/|$)/.test(os.tmpdir()) ? path.join(os.homedir(), '.cache') : os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const dir = fs.mkdtempSync(path.join(base, 'tv-countboard-edge-test-'));
  const browser = await chromium.launch();
  try {
    const html = fixtureShell({
      a: '<div style="width:90px;height:24px;overflow:hidden;white-space:nowrap">' + '部分裁剪文本'.repeat(30) + '</div>' + '<i style="display:inline-block;width:20px;height:20px"></i>'.repeat(5),
      b: '<div style="visibility:hidden"><span style="visibility:visible">显式可见的后代文字足够长，可以计入当前方案的可见文字。</span><span>继承隐藏的后代文字不应计入</span></div>',
      c: '<div style="width:320px;height:320px;clip-path:circle(45%);pointer-events:none;display:flex;align-items:center;justify-content:center;text-align:center;font-size:16px;line-height:20px"><span style="max-width:240px">圆形裁剪测试需要让足够多的文字在圆心区域完整显示并参与可见内容计数检查</span></div>',
    });
    const file = path.join(dir, 'edge.html');
    fs.writeFileSync(file, wrap(html));
    const url = pathToFileURL(file).href;
    const inspectVersion = async (version) => {
      const tab = await browser.newPage();
      try {
        await tab.goto(`${url}#bare-${version}`, { waitUntil: 'load' });
        await tab.waitForFunction((v) => {
          const target = document.getElementById(`v${v}`);
          return document.documentElement.classList.contains('bare') && target && !target.hidden
            && [...document.querySelectorAll('.board')].every((board) => board === target || board.hidden);
        }, version, { timeout: 5000 });
        await tab.evaluate(() => document.fonts?.ready);
        const counts = await tab.evaluate(countBoard, `v${version}`);
        const temporaryStyles = await tab.locator('style[id^="__three_versions_count_pointer_events__"]').count();
        return { counts, temporaryStyles };
      } finally {
        await tab.close();
      }
    };
    let { counts } = await inspectVersion('a');
    assert.ok(counts.text > 0 && counts.text < 60);
    assert.equal(boardVerdict(counts).pass, false);
    ({ counts } = await inspectVersion('b'));
    assert.ok(counts.text >= 20);
    assert.ok(counts.elements >= 1);
    assert.ok(counts.text < 80, 'visibility:hidden 且未覆盖的子元素文字不计入');
    const cResult = await inspectVersion('c');
    counts = cResult.counts;
    assert.ok(counts.text >= 20);
    assert.ok(counts.elements >= 1);
    assert.equal(cResult.temporaryStyles, 0);
  } finally {
    await browser.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('真浏览器：画板根节点 visibility:hidden 时仍统计显式可见后代', { skip: !hasPlaywright() && '本机没有 Playwright' }, async () => {
  const chromium = await loadChromium(findPlaywright());
  const base = /^\/(private\/)?tmp(\/|$)/.test(os.tmpdir()) ? path.join(os.homedir(), '.cache') : os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const dir = fs.mkdtempSync(path.join(base, 'tv-board-root-visibility-test-'));
  const browser = await chromium.launch();
  try {
    const visibleContent = '<p style="visibility:visible">画板根节点隐藏时显式可见的后代文字依然应该被计入。</p>'
      + '<div style="visibility:visible;width:20px;height:20px"></div>'.repeat(5);
    const hiddenContent = '<p>画板根节点隐藏时没有覆盖可见性的后代文字不应被计入。</p>'
      + '<div style="width:20px;height:20px"></div>'.repeat(5);
    const html = fixtureShell({ a: visibleContent, b: hiddenContent, c: '' })
      .replace('<div class="board" id="va"', '<div class="board" id="va" style="visibility:hidden"')
      .replace('<div class="board" id="vb"', '<div class="board" id="vb" style="visibility:hidden"');
    const file = path.join(dir, 'root-visibility.html');
    fs.writeFileSync(file, wrap(html));
    const url = pathToFileURL(file).href;
    const inspect = async (version) => {
      const tab = await browser.newPage();
      try {
        await tab.goto(`${url}#bare-${version}`, { waitUntil: 'load' });
        await tab.waitForFunction((v) => {
          const target = document.getElementById(`v${v}`);
          return document.documentElement.classList.contains('bare') && target && !target.hidden
            && [...document.querySelectorAll('.board')].every((board) => board === target || board.hidden);
        }, version, { timeout: 5000 });
        await tab.evaluate(() => document.fonts?.ready);
        return await tab.evaluate(countBoard, `v${version}`);
      } finally {
        await tab.close();
      }
    };
    const visibleCounts = await inspect('a');
    assert.ok(visibleCounts.text >= 20);
    assert.ok(visibleCounts.elements >= 6);
    assert.equal(boardVerdict(visibleCounts).pass, true);
    const inheritedHiddenCounts = await inspect('b');
    assert.equal(inheritedHiddenCounts.text, 0);
    assert.equal(inheritedHiddenCounts.elements, 0);
    assert.equal(boardVerdict(inheritedHiddenCounts).pass, false);
  } finally {
    await browser.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('真浏览器：clip-path 挖空逐字符排除文字，远距离裁剪区域滚动后仍都计数', { skip: !hasPlaywright() && '本机没有 Playwright' }, async () => {
  const chromium = await loadChromium(findPlaywright());
  const base = /^\/(private\/)?tmp(\/|$)/.test(os.tmpdir()) ? path.join(os.homedir(), '.cache') : os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const dir = fs.mkdtempSync(path.join(base, 'tv-board-clip-scroll-test-'));
  const browser = await chromium.launch();
  try {
    const ringText = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789abcdefgh';
    const ring = '<svg width="0" height="0"><defs><clipPath id="text-holes" clipPathUnits="userSpaceOnUse"><path fill-rule="evenodd" d="M0 0H320V60H0Z M80 0H110V60H80Z M210 0H240V60H210Z"/></clipPath></defs></svg>'
      + `<div style="width:320px;height:60px;overflow:hidden;clip-path:url(#text-holes);font:16px/24px monospace;white-space:nowrap"><span>${ringText}</span></div>`;
    const clipText = '这片裁剪区域中的文字应该可以在滚动后被准确计数';
    const distant = `<div style="width:260px;height:120px;clip-path:circle(48%);display:flex;align-items:center;justify-content:center">${clipText}</div>`
      + '<div style="height:1600px"></div>'
      + `<div style="width:260px;height:120px;clip-path:circle(48%);display:flex;align-items:center;justify-content:center">${clipText}</div>`;
    const html = fixtureShell({ a: ring, b: distant, c: '' });
    const file = path.join(dir, 'clip-scroll.html');
    fs.writeFileSync(file, wrap(html));
    const url = pathToFileURL(file).href;
    const inspect = async (version) => {
      const tab = await browser.newPage();
      try {
        await tab.goto(`${url}#bare-${version}`, { waitUntil: 'load' });
        await tab.waitForFunction((v) => {
          const target = document.getElementById(`v${v}`);
          return document.documentElement.classList.contains('bare') && target && !target.hidden
            && [...document.querySelectorAll('.board')].every((board) => board === target || board.hidden);
        }, version, { timeout: 5000 });
        await tab.evaluate(() => document.fonts?.ready);
        return await tab.evaluate(countBoard, `v${version}`);
      } finally {
        await tab.close();
      }
    };
    const ringCounts = await inspect('a');
    assert.ok(ringCounts.text > 0 && ringCounts.text < ringText.length, `clip-path 挖空后字数 ${ringCounts.text}`);
    const distantCounts = await inspect('b');
    assert.ok(distantCounts.text >= 30, `两个远距离区域的文字应都计入，实际 ${distantCounts.text}`);
    assert.ok(distantCounts.elements >= 2, `两个远距离裁剪元素都应计入，实际 ${distantCounts.elements}`);
  } finally {
    await browser.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('真浏览器：clip-path 滚动后重新统计先前缓存为不可见的普通元素和文字', { skip: !hasPlaywright() && '本机没有 Playwright' }, async () => {
  const chromium = await loadChromium(findPlaywright());
  const base = /^\/(private\/)?tmp(\/|$)/.test(os.tmpdir()) ? path.join(os.homedir(), '.cache') : os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const dir = fs.mkdtempSync(path.join(base, 'tv-board-scroll-cache-test-'));
  const browser = await chromium.launch();
  try {
    const ordinaryText = '普通元素中的这段文字应在裁剪区域滚动后重新检查并计入内容。';
    const clipText = '后方 clip-path 区域滚动后也应计入文字内容。';
    const content = '<div style="height:200px;overflow:auto;width:320px">'
      + '<div style="height:300px"></div>'
      + `<div id="ordinary" style="height:40px"><p>${ordinaryText}</p></div>`
      + '<div style="height:60px"></div>'
      + `<div id="clip" style="height:100px;width:260px;clip-path:circle(48%);display:flex;align-items:center;justify-content:center">${clipText}</div>`
      + '</div>';
    const html = fixtureShell({ a: content, b: '', c: '' });
    const file = path.join(dir, 'scroll-cache.html');
    fs.writeFileSync(file, wrap(html));
    const tab = await browser.newPage();
    try {
      await tab.goto(`${pathToFileURL(file).href}#bare-a`, { waitUntil: 'load' });
      await tab.waitForFunction(() => {
        const target = document.getElementById('va');
        return document.documentElement.classList.contains('bare') && target && !target.hidden
          && [...document.querySelectorAll('.board')].every((board) => board === target || board.hidden);
      }, undefined, { timeout: 5000 });
      await tab.evaluate(() => document.fonts?.ready);
      const counts = await tab.evaluate(countBoard, 'va');
      // 圆形裁剪区只露出 clipText 的一部分（折行后圆外的字本来就看不见），所以只要求普通元素的文字完整计入、再加上至少 1 个裁剪区里的字；
      // 修复前普通元素被缓存成不可见，只能数到裁剪区里的字（实测 20），修复后实测 49。
      assert.ok(counts.text > ordinaryText.length,
        `普通元素的文字应完整计入，另有裁剪区里露出的字，实际 ${counts.text}`);
      assert.ok(counts.elements >= 4, `应包含普通元素及其段落和裁剪区域，实际 ${counts.elements}`);
    } finally {
      await tab.close();
    }
  } finally {
    await browser.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('真浏览器：clip-path 滚动后重新检查先前不可见的图片并计入图像', { skip: !hasPlaywright() && '本机没有 Playwright' }, async () => {
  const chromium = await loadChromium(findPlaywright());
  const base = /^\/(private\/)?tmp(\/|$)/.test(os.tmpdir()) ? path.join(os.homedir(), '.cache') : os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const dir = fs.mkdtempSync(path.join(base, 'tv-board-scroll-image-test-'));
  const browser = await chromium.launch();
  try {
    const ordinaryText = '滚动后的普通文字也应重新检查并计入画板内容统计。';
    const content = '<div style="height:200px;overflow:auto;scroll-behavior:smooth;width:320px">'
      + '<div style="height:300px"></div>'
      + '<img id="scroll-revealed-image" width="48" height="48" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==">'
      + `<p style="margin:0;line-height:20px">${ordinaryText}</p>`
      + '<div style="height:20px"></div>'
      + '<div style="height:100px;width:200px;clip-path:circle(48%)"></div>'
      + '</div>';
    const html = fixtureShell({ a: content, b: '', c: '' });
    const file = path.join(dir, 'scroll-image.html');
    fs.writeFileSync(file, wrap(html));
    const tab = await browser.newPage();
    try {
      await tab.goto(`${pathToFileURL(file).href}#bare-a`, { waitUntil: 'load' });
      await tab.waitForFunction(() => {
        const target = document.getElementById('va');
        return document.documentElement.classList.contains('bare') && target && !target.hidden
          && [...document.querySelectorAll('.board')].every((board) => board === target || board.hidden);
      }, undefined, { timeout: 5000 });
      await tab.evaluate(() => document.fonts?.ready);
      const counts = await tab.evaluate(countBoard, 'va');
      assert.ok(counts.media >= 1, `滚动后图片应计入图像，实际 ${counts.media}`);
      assert.ok(counts.text >= ordinaryText.length, `滚动后文字应计入，实际 ${counts.text}`);
      assert.ok(counts.elements >= 2, `滚动后图片和文字元素应计入，实际 ${counts.elements}`);
    } finally {
      await tab.close();
    }
  } finally {
    await browser.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('check.mjs：Playwright 模块存在但浏览器启动失败时退出码为 2', () => {
  fs.mkdirSync(testCache, { recursive: true });
  const dir = fs.mkdtempSync(path.join(testCache, 'tv-launch-error-'));
  try {
    const pkg = path.join(dir, 'node_modules', 'playwright');
    fs.mkdirSync(pkg, { recursive: true });
    fs.writeFileSync(path.join(dir, 'package.json'), '{}');
    fs.writeFileSync(path.join(pkg, 'index.js'), "exports.chromium={launch:async()=>{throw new Error('browser binary missing\\nextra detail')}};");
    fs.writeFileSync(path.join(pkg, 'package.json'), '{"main":"index.js"}');
    const page = path.join(dir, 'page.html');
    fs.writeFileSync(page, '<title>test</title>');
    const result = spawnSync(process.execPath, [path.join(here, '..', 'skills', 'three-versions', 'scripts', 'check.mjs'), page, '--out', path.join(dir, 'out')], {
      encoding: 'utf8', env: { ...process.env, UI_PREFLIGHT_PLAYWRIGHT: dir },
    });
    assert.equal(result.status, 2);
    assert.match(result.stderr, /浏览器起不来：browser binary missing/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('真浏览器：类名重名把字号从 16 改成 15，脚本列出 15px', { skip: !hasPlaywright() && '本机没有 Playwright' }, async () => {
  const base = /^\/(private\/)?tmp(\/|$)/.test(os.tmpdir()) ? path.join(os.homedir(), '.cache') : os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const dir = fs.mkdtempSync(path.join(base, 'tv-diff-test-'));
  try {
    fs.writeFileSync(path.join(dir, 'orig.html'), '<!doctype html><style>body{font:16px sans-serif;color:#222}</style><p>张小雨</p><p style="font-size:12px">咨询</p>');
    const board = (id, css) => `<div class="board" id="${id}"><style>#${id} .name{${css}}</style><p class="name">张小雨</p><p style="font-size:12px">咨询</p></div>`;
    fs.writeFileSync(path.join(dir, 'three.html'), '<title>三版</title><style>body{font:16px sans-serif;color:#222}</style>'
      + board('va', 'font-size:16px') + board('vb', 'font-size:15px') + board('vc', 'font-size:16px;color:#c00'));
    const out = path.join(dir, 'out');
    const code = await main([path.join(dir, 'three.html'), '--out', out, '--original', path.join(dir, 'orig.html')]);
    assert.equal(code, 0);
    const md = fs.readFileSync(path.join(out, 'style-diff.md'), 'utf8');
    assert.match(md, /## 方案 A：原页面没有的值（没有）/);
    assert.match(md, /## 方案 B：原页面没有的值（1 个）\n\n- 字号 15px：1 处，如「张小雨」/);
    assert.match(md, /## 方案 C：原页面没有的值（1 个）\n\n- 文字颜色 rgb\(204, 0, 0\)/);
    assert.match(md, /这张清单不全/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('真浏览器：渐变、阴影、四个角的圆角、伪元素、SVG 填色都列出；祖先透明的不收', { skip: !hasPlaywright() && '本机没有 Playwright' }, async () => {
  const base = /^\/(private\/)?tmp(\/|$)/.test(os.tmpdir()) ? path.join(os.homedir(), '.cache') : os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const dir = fs.mkdtempSync(path.join(base, 'tv-diff-test-'));
  try {
    fs.writeFileSync(path.join(dir, 'orig.html'), '<!doctype html><style>body{font:16px sans-serif;color:#222}</style><p>原页面</p>');
    const vd = '<p style="background:linear-gradient(#ff0,#fff)">渐变</p><p style="box-shadow:0 1px 2px #000">阴影</p>'
      + '<p style="border-radius:0 6px 0 0">右上角</p><p class="tip">伪元素</p><style>.tip::after{content:"!";color:#0a0}</style>'
      + '<svg width="10" height="10"><path d="M0 0h10v10z" fill="#00f"/></svg><div style="opacity:0"><p style="color:#f0f">藏起来</p></div>';
    const board = (id, inner) => `<div class="board" id="${id}">${inner}</div>`;
    fs.writeFileSync(path.join(dir, 'three.html'), '<title>三版</title><style>body{font:16px sans-serif;color:#222}</style>'
      + board('va', vd) + board('vb', '<p>原页面</p>') + board('vc', '<p>原页面</p>'));
    const out = path.join(dir, 'out');
    assert.equal(await main([path.join(dir, 'three.html'), '--out', out, '--original', path.join(dir, 'orig.html')]), 0);
    const a = fs.readFileSync(path.join(out, 'style-diff.md'), 'utf8').split('## 方案 B')[0];
    assert.match(a, /渐变底 linear-gradient/);
    assert.match(a, /阴影 rgb\(0, 0, 0\) 0px 1px 2px/);
    assert.match(a, /圆角 6px/);
    assert.match(a, /文字颜色 rgb\(0, 170, 0\).*::after/);
    assert.match(a, /SVG 填色 rgb\(0, 0, 255\)/);
    assert.doesNotMatch(a, /rgb\(255, 0, 255\)/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
