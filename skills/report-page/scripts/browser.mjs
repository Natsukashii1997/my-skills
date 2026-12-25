// Both CLIs use a fresh headless Chrome process. CDP travels over child pipes, not a TCP port.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { env } from 'node:process';
import { pathToFileURL } from 'node:url';
import { setTimeout as sleep } from 'node:timers/promises';
import { createAuditWorkspace } from './audit-workspace.mjs';

export function parseArgs(argv, shotOnly = false) {
  const invalid = message => { throw Object.assign(new Error(message), { exitCode: 2 }); };
  const positional = [], seen = new Set();
  const opts = { widths: [1440, 400], hash: '', dual: false, noShots: false, strict: false, motion: false };
  const flags = shotOnly ? ['--motion'] : ['--motion', '--dual', '--no-shots', '--strict'];
  for (let i = 0; i < argv.length; i++) {
    const key = argv[i];
    if (key === '--') { positional.push(...argv.slice(i + 1)); break; }
    if (!key.startsWith('-') || key==='-' && !shotOnly) { positional.push(key); continue; }
    if (seen.has(key)) invalid('参数重复 ' + key);
    seen.add(key);
    if (flags.includes(key)) opts[key === '--no-shots' ? 'noShots' : key.slice(2)] = true;
    else if (key === '--widths') {
      const values = (argv[++i] || '').split(',');
      if (values.some(v => !/^[1-9]\d*$/.test(v) || Number(v) > 8192)) invalid('--widths 需为逗号分隔的 1–8192 整数');
      opts.widths = [...new Set(values.map(Number))];
    } else if (key === '--hash') {
      opts.hash = (argv[++i] || '').replace(/^#/, '');
      if (!/^[\p{L}\p{N}_][\p{L}\p{N}_.-]{0,79}$/u.test(opts.hash)) invalid('--hash 需为短锚点名称');
    } else invalid('未知参数 ' + key);
  }
  if (!positional[0] || positional.length > 2) invalid('请指定一个 HTML 文件和一个可选的截图目录');
  return { input: positional[0], outDir: positional[1] || '', ...opts };
}

export function asDocument(src) {
  if (/^\s*<!doctype\b/i.test(src)) return src;
  if (/^\s*<(html|head|body)\b/i.test(src)) return '<!doctype html>\n' + src;
  return '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">' +
    '<meta name="viewport" content="width=device-width,initial-scale=1"></head><body>' + src + '</body></html>';
}

// Playwright's chrome-headless-shell, newest revision first. The account's own home is checked too,
// because these CLIs may run under a temporary HOME (issue #222).
function headlessShells() {
  const custom = env.PLAYWRIGHT_BROWSERS_PATH, homes = [os.homedir()];
  try { homes.push(os.userInfo().homedir); } catch { /* no account record, e.g. in a container */ }
  const cache = process.platform === 'darwin' ? 'Library/Caches/ms-playwright' : '.cache/ms-playwright';
  const roots = custom && custom !== '0' ? [custom] : homes.map(home => path.join(home, cache));
  const list = dir => { try { return fs.readdirSync(dir); } catch { return []; } };
  const revision = name => Number(name.split('-')[1]);
  return roots.flatMap(root => list(root).filter(name => /^chromium_headless_shell-\d+$/.test(name))
    .sort((a, b) => revision(b) - revision(a))
    .flatMap(name => list(path.join(root, name)).map(sub => path.join(root, name, sub, 'chrome-headless-shell'))));
}

// Only browser installation paths are consulted. An explicit CHROME_BIN takes precedence.
// The regular Google Chrome.app is never picked on macOS: a background instance registers as the user's
// Chrome, and clicking Chrome while it exits shows "not open anymore" (issue #284).
export function findChrome() {
  const windows = process.platform === 'win32';
  const names = windows ? ['chrome.exe', 'chromium.exe'] :
    ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'chrome'];
  const locations = windows
    ? [env.ProgramFiles, env['ProgramFiles(x86)'], env.LOCALAPPDATA].filter(Boolean)
      .flatMap(dir => ['Google/Chrome/Application/chrome.exe', 'Chromium/Application/chrome.exe'].map(p => path.join(dir, p)))
    : [...headlessShells(), '/Applications/Chromium.app/Contents/MacOS/Chromium', '/usr/bin/google-chrome',
       '/usr/bin/chromium', '/usr/bin/chromium-browser', '/snap/bin/chromium'];
  const fromPath = (env.PATH || '').split(path.delimiter).filter(Boolean)
    .flatMap(dir => names.map(name => path.join(dir, name)));
  const file = (env.CHROME_BIN ? [env.CHROME_BIN] : locations.concat(fromPath)).find(candidate => {
    try {
      fs.accessSync(candidate, fs.constants.X_OK);
      return fs.statSync(candidate).isFile();
    } catch { return false; }
  });
  if (!file) throw new Error('未找到可用的无头浏览器。先运行 npx playwright install chromium-headless-shell，或将 CHROME_BIN 指向浏览器程序');
  return path.resolve(file);
}

// Chrome frames JSON messages with a NUL byte. UTF-8 and frame boundaries may span multiple reads.
function connect(child, onEvent) {
  const [, , , input, output] = child.stdio;
  let sequence = 0, failure;
  const chunks = [];
  const pending = new Map();
  function stop(error) {
    failure = error;
    for (const p of pending.values()) p.reject(error);
    pending.clear();
  }
  child.on('error', stop);
  child.once('close', code => stop(new Error('Chrome 已退出，退出码 ' + code)));
  input.on('error', stop);
  output.on('error', stop);
  output.setEncoding('utf8');
  output.on('data', chunk => {
    // A single PNG reply may span hundreds of chunks. Only join on a complete frame.
    let start = 0, end;
    while ((end = chunk.indexOf('\0', start)) !== -1) {
      chunks.push(chunk.slice(start, end));
      const raw = chunks.join('');
      chunks.length = 0;
      start = end + 1;
      if (!raw) continue;
      let msg;
      try { msg = JSON.parse(raw); } catch { stop(new Error('Chrome 调试消息格式无效')); return; }
      if (!msg.id) { onEvent(msg); continue; }
      const p = pending.get(msg.id);
      if (!p) continue;
      pending.delete(msg.id);
      if (msg.error) p.reject(new Error(p.method + ' ' + msg.error.message));
      else p.resolve(msg.result);
    }
    if (start < chunk.length) chunks.push(chunk.slice(start));
  });
  return function call(method, params = {}, sessionId) {
    if (failure) return Promise.reject(failure);
    return new Promise((resolve, reject) => {
      const id = ++sequence;
      pending.set(id, { method, resolve, reject });
      input.write(JSON.stringify({ id, method, params, sessionId }) + '\0');
    });
  };
}

function watchPage(errors, loaded) {
  return ({ method, params: p }) => {
    if (method === 'Page.lifecycleEvent' && p.name === 'load') loaded.add(p.loaderId);
    if (method === 'Runtime.exceptionThrown') {
      errors.push(p.exceptionDetails.exception?.description?.split('\n')[0] || p.exceptionDetails.text);
    } else if (method === 'Runtime.consoleAPICalled' && p.type === 'error') {
      errors.push(p.args.map(arg => arg.value ?? arg.description ?? arg.type).join(' ').slice(0, 300));
    } else if (method === 'Network.loadingFailed' && p.blockedReason === 'inspector') {
      errors.push('离线检查已拦截外部资源 ' + p.type);
    } else if (method === 'Network.loadingFailed' && !p.canceled) {
      errors.push('资源加载失败 ' + p.type + ' ' + (p.blockedReason || p.errorText));
    } else if (method === 'Network.webSocketCreated') {
      errors.push('离线检查禁止 WebSocket');
    }
  };
}

async function captureShots(send, outDir, stem, width, height) {
  if (!stem || path.basename(stem) !== stem || !Number.isSafeInteger(height) || height < 1) {
    throw new Error('截图名称或高度无效');
  }
  fs.mkdirSync(outDir, { recursive: true });
  const files = [], tile = 8000;
  for (let y = 0; y < height; y += tile) {
    const clip = { x: 0, y, width, height: Math.min(tile, height - y), scale: 1 };
    const { data } = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true, clip });
    const suffix = height > tile ? '-p' + (y / tile + 1) : '';
    const file = path.join(outDir, stem + '-' + width + suffix + '.png');
    const prior = fs.lstatSync(file, { throwIfNoEntry: false });
    if (prior && (!prior.isFile() || prior.nlink !== 1)) throw new Error('截图目标不是独立普通文件 ' + file);
    fs.writeFileSync(file, Buffer.from(data, 'base64'), { flag: prior ? 'w' : 'wx' });
    files.push(file);
  }
  return files;
}

export async function withBrowser(src, run) {
  const chrome = findChrome();
  const work = createAuditWorkspace();
  const errors = [], loaded = new Set();
  let child, closed, call, timer;
  const controller = new AbortController();
  const cancel = () => controller.abort(new Error('浏览器任务被中断'));
  async function execute() {
    fs.writeFileSync(work.preview, asDocument(src), { flag: 'wx', mode: 0o600 });
    fs.mkdirSync(work.profile, { mode: 0o700 });
    // --use-mock-keychain / --password-store=basic: avoid the macOS "keychain not found" dialog
    // when run under a temporary HOME (issue #222).
    // chrome-headless-shell renders in software by default; --enable-gpu keeps gradients as full Chrome draws them.
    child = spawn(chrome, [
      '--headless=new', ...(process.platform === 'darwin' ? ['--enable-gpu'] : []), '--hide-scrollbars', '--no-first-run', '--no-default-browser-check',
      '--use-mock-keychain', '--password-store=basic',
      '--disable-background-networking', '--disable-component-update', '--disable-sync',
      '--disable-extensions', '--host-resolver-rules=MAP * ~NOTFOUND',
      '--user-data-dir=' + work.profile, '--remote-debugging-pipe', 'about:blank'
    ], { stdio: ['ignore', 'ignore', 'ignore', 'pipe', 'pipe'], windowsHide: true });
    closed = new Promise(resolve => child.once('close', () => resolve(true)));
    call = connect(child, watchPage(errors, loaded));
    await call('Browser.setDownloadBehavior', { behavior: 'deny' });
    const { targetId } = await call('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await call('Target.attachToTarget', { targetId, flatten: true });
    const send = (method, params) => call(method, params, sessionId);
    for (const domain of ['Page', 'Runtime', 'Network']) await send(domain + '.enable');
    await send('Network.setBlockedURLs', { urls: ['http://*', 'https://*', 'ws://*', 'wss://*'] });
    await send('Network.emulateNetworkConditions', { offline: true, latency: 0, downloadThroughput: -1, uploadThroughput: -1 });
    await send('Page.setLifecycleEventsEnabled', { enabled: true });

    async function evaluate(expression) {
      const { result, exceptionDetails } = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
      if (exceptionDetails) throw new Error(exceptionDetails.exception?.description || exceptionDetails.text);
      return result.value;
    }
    async function navigate(url) {
      loaded.clear();
      const { errorText, loaderId } = await send('Page.navigate', { url });
      if (errorText) throw new Error('页面加载失败 ' + errorText);
      while (loaderId && !loaded.has(loaderId)) await sleep(20, undefined, { signal: controller.signal });
    }
    async function open(width, hash = '', motion = false) {
      // Going via blank ensures a fresh document even for a hash-only theme change.
      await navigate('about:blank');
      await send('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: 1, mobile: width < 768 });
      await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: motion ? 'no-preference' : 'reduce' }] });
      errors.length = 0;
      const file = work.browserPreview();
      if (!file) throw new Error('临时预览缺失');
      const url = pathToFileURL(file);
      url.hash = hash;
      await navigate(url.href);
      await sleep(motion ? 1500 : 250, undefined, { signal: controller.signal });
      const ready = await evaluate(`(async () => {
        await document.fonts.ready;
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done())));
        return location.href.split('#')[0];
      })()`);
      if (ready !== pathToFileURL(file).href) throw new Error('浏览器未加载本次预览文件');
    }
    return run({ send, evaluate, open, errors, shots: (...args) => captureShots(send, ...args) });
  }

  try {
    for (const signal of ['SIGTERM', 'SIGINT']) process.once(signal, cancel);
    const interrupted = new Promise((_, reject) => {
      controller.signal.addEventListener('abort', () => reject(controller.signal.reason), { once: true });
      timer = setTimeout(() => controller.abort(new Error('浏览器任务超过 120 秒')), 120000);
    });
    return await Promise.race([execute(), interrupted]);
  } finally {
    clearTimeout(timer);
    try {
      if (child) {
        const stopped = ms => Promise.race([closed, sleep(ms, false, { ref: false })]);
        call?.('Browser.close').catch(() => {});
        if (!await stopped(3000)) child.kill('SIGTERM');
        if (!await stopped(2000)) child.kill('SIGKILL');
        if (!await stopped(2000)) throw new Error('未确认 Chrome 退出，保留本次临时目录 ' + work.root);
      }
      work.cleanup();
    } finally {
      for (const signal of ['SIGTERM', 'SIGINT']) process.removeListener(signal, cancel);
    }
  }
}
