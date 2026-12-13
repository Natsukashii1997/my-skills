import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { createAuditWorkspace } from '../skills/ui-styles/scripts/audit-workspace.mjs';

// 独立测试目录由测试夹具回收。非 macOS 没有卷文件编号，必须保留而不能按原名清理。
const previous = process.env.TMPDIR;
const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'audit-suite-'));
process.env.TMPDIR = scratch;
test.after(() => {
  if (previous === undefined) delete process.env.TMPDIR;
  else process.env.TMPDIR = previous;
  fs.rmSync(scratch, { recursive: true, force: true });
});

test('每次审计只清理自己的临时页面、脚本和浏览器目录', t => {
  const a = createAuditWorkspace();
  t.after(() => a.cleanup());
  const b = createAuditWorkspace();
  t.after(() => b.cleanup());
  const dir = path.dirname(a.preview);
  assert.notEqual(dir, path.dirname(b.preview));
  assert.equal(a.preview, path.join(dir, 'preview.html'));
  assert.equal(a.profile, path.join(dir, 'profile'));
  assert.equal(a.script(2), path.join(dir, 'script-2.js'));
  assert.throws(() => a.script('../outside'));
  for (const w of [a, b]) {
    fs.writeFileSync(w.preview, '页面');
    fs.mkdirSync(w.profile);
    fs.writeFileSync(path.join(w.profile, 'cache'), '样本');
    fs.writeFileSync(w.script(2), '1');
  }
  assert.equal(a.browserPreview(), path.join(a.root, 'preview.html'));
  a.cleanup();
  a.cleanup();
  assert.equal(fs.existsSync(a.root), process.platform !== 'darwin');
  assert.equal(fs.readFileSync(b.preview, 'utf8'), '页面');
  assert.equal(fs.readFileSync(path.join(b.profile, 'cache'), 'utf8'), '样本');
  b.cleanup();
  assert.equal(fs.existsSync(b.root), process.platform !== 'darwin');
});

test('原位置被其他目录占用时保留替代目录', t => {
  const a = createAuditWorkspace();
  const dir = a.root;
  const moved = dir + '-moved';
  fs.renameSync(dir, moved);
  fs.mkdirSync(dir);
  t.after(() => {
    fs.unlinkSync(path.join(dir, 'preview.html'));
    fs.rmdirSync(dir);
    fs.rmdirSync(moved);
  });
  fs.writeFileSync(path.join(dir, 'preview.html'), '另一个任务');
  a.cleanup();
  assert.equal(fs.readFileSync(path.join(dir, 'preview.html'), 'utf8'), '另一个任务');
});

test('工作区原名被重新使用时，预览、脚本和配置仍指向本次目录', t => {
  const a = createAuditWorkspace();
  const dir = a.root;
  const other = fs.mkdtempSync(path.join(path.dirname(dir), 'ui-test-other-'));
  const moved = dir + '-moved';
  fs.renameSync(dir, moved);
  fs.symlinkSync(other, dir, 'dir');
  t.after(() => {
    fs.unlinkSync(dir);
    fs.renameSync(moved, dir);
    a.cleanup();
    fs.rmSync(other, { recursive: true, force: true });
  });
  fs.writeFileSync(a.preview, '预览', { flag: 'wx' });
  fs.writeFileSync(a.script(0), '脚本', { flag: 'wx' });
  fs.mkdirSync(a.profile);
  assert.deepEqual(fs.readdirSync(other), []);
  assert.equal(a.browserPreview(), null);
  assert.equal(fs.readFileSync(path.join(moved, 'preview.html'), 'utf8'), '预览');
  assert.equal(fs.statSync(a.profile).ino, fs.statSync(path.join(moved, 'profile')).ino);
});

test('清理已经开始后有人复用原名，仍保留新目录和新内容', t => {
  const a = createAuditWorkspace();
  const dir = a.root;
  const other = dir + '-new';
  const original = dir + '-moved';
  fs.mkdirSync(other);
  fs.writeFileSync(path.join(other, 'keep'), '另一个任务');
  fs.writeFileSync(a.preview, '本次预览');
  const inspect = fs.lstatSync;
  let switched = false;
  t.mock.method(fs, 'lstatSync', function (file, ...args) {
    const result = inspect(file, ...args);
    if (!switched && file === dir) {
      switched = true;
      fs.renameSync(dir, original);
      fs.renameSync(other, dir);
    }
    return result;
  });
  t.after(() => {
    fs.lstatSync.mock.restore();
    for (const p of [dir, original, other]) fs.rmSync(p, { recursive: true, force: true });
  });
  a.cleanup();
  assert.equal(switched, process.platform === 'darwin');
  assert.equal(fs.readFileSync(path.join(switched ? dir : other, 'keep'), 'utf8'), '另一个任务');
});

test('回收时其他任务接管中转目录的名字，保留新目录和文件', t => {
  const parent = os.tmpdir();
  const a = createAuditWorkspace();
  fs.writeFileSync(a.preview, '样本', { flag: 'wx' });
  const moved = path.join(parent, 'original');
  const replacement = path.join(parent, 'replacement');
  fs.mkdirSync(replacement);
  fs.writeFileSync(path.join(replacement, 'keep'), '独立样本');
  let reused;
  const inspect = fs.lstatSync;
  t.mock.method(fs, 'lstatSync', (file, ...args) => {
    const result = inspect(file, ...args);
    if (!reused && path.basename(file) === 'workspace') {
      reused = path.dirname(file);
      fs.renameSync(reused, moved);
      fs.renameSync(replacement, reused);
    }
    return result;
  });
  a.cleanup();
  fs.lstatSync.mock.restore();
  assert.equal(fs.readFileSync(path.join(reused ?? replacement, 'keep'), 'utf8'), '独立样本');
  assert.equal(fs.existsSync(a.root), process.platform !== 'darwin');
});
