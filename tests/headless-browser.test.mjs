// 技能脚本选无头浏览器的规则（#284）：用 chrome-headless-shell 或 CHROME_BIN，macOS 上不自动选正式版 Chrome。
import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { findBrowser } from '../skills/ui-styles/scripts/headless-shell.mjs';

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const python = (skill, module, name) => (env) => execFileSync('python3', ['-B', '-c',
  `import sys; sys.path.insert(0, sys.argv[1]); import ${module}; print(${module}.${name}[0])`, path.join(REPO, 'skills', skill, 'scripts')],
{ env: { ...process.env, CHROME_BIN: '', ...env }, encoding: 'utf8' }).trim();
const node = (file, name) => (env) => execFileSync(process.execPath, ['--input-type=module', '-e',
  `import { ${name} } from ${JSON.stringify(path.join(REPO, file))}; console.log(${name}())`],
{ env: { ...process.env, CHROME_BIN: '', ...env }, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
const pickers = {
  'ui-styles': node('skills/ui-styles/scripts/headless-shell.mjs', 'findBrowser'),
  'report-page': node('skills/report-page/scripts/browser.mjs', 'findChrome'),
  'excel-aura': python('excel-aura', 'aura', 'CHROME'),
  'lark-doc-refine': python('lark-doc-refine', 'check_svg', 'CHROME_CANDIDATES'),
};

const cache = (t) => {
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'headless-browser-')));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const add = (build, mode = 0o755) => {
    const dir = path.join(root, build, 'chrome-headless-shell-mac-arm64');
    fs.mkdirSync(dir, { recursive: true });
    const file = path.join(dir, 'chrome-headless-shell');
    fs.writeFileSync(file, '', { mode });
    return file;
  };
  return { root, add };
};

for (const [skill, pick] of Object.entries(pickers)) {
  test(`${skill}：按版本号取最大的 chrome-headless-shell，不能执行的跳过，CHROME_BIN 优先`, (t) => {
    const { root, add } = cache(t);
    add('chromium_headless_shell-999');
    const newest = add('chromium_headless_shell-1248');
    add('chromium_headless_shell-1300', 0o644);
    const own = add('my-browser');
    assert.equal(pick({ PLAYWRIGHT_BROWSERS_PATH: root }), newest);
    assert.equal(pick({ PLAYWRIGHT_BROWSERS_PATH: root, CHROME_BIN: own }), own);
  });
}

test('一个都没有时报错并给出安装命令；CHROME_BIN 指错时不悄悄换别的', (t) => {
  const { root } = cache(t);
  assert.throws(() => findBrowser({ PLAYWRIGHT_BROWSERS_PATH: root }), /npx playwright install chromium-headless-shell/);
  assert.throws(() => findBrowser({ PLAYWRIGHT_BROWSERS_PATH: root, CHROME_BIN: path.join(root, 'missing') }), /CHROME_BIN/);
  assert.throws(() => findBrowser({ PLAYWRIGHT_BROWSERS_PATH: root, CHROME_BIN: root }), /CHROME_BIN/);
});

test('仓库脚本不启动正式版 Chrome', () => {
  const banned = /\/Applications\/Google\\* Chrome\.app|open\s+(-\w+\s+)*-a\s+["']?Google\\* Chrome|channel\s*[:=]\s*["']chrome["']/;
  for (const bad of ['/Applications/Google Chrome.app/x', '/Applications/Google\\ Chrome.app/x', 'open -g -a "Google Chrome"', "channel: 'chrome'"]) assert.match(bad, banned);
  const files = execFileSync('git', ['ls-files', '-z', '--', '*.mjs', '*.js', '*.cjs', '*.ts', '*.sh', '*.py'], { cwd: REPO, encoding: 'utf8' })
    .split('\0').filter((file) => file && file !== 'tests/headless-browser.test.mjs');
  assert.ok(files.includes('skills/report-page/scripts/browser.mjs'));
  assert.deepEqual(files.filter((file) => banned.test(fs.readFileSync(path.join(REPO, file), 'utf8'))), []);
});
