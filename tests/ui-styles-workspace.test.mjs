import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createAuditWorkspace } from '../skills/ui-styles/scripts/audit-workspace.mjs';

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
  a.cleanup();
  a.cleanup();
  assert.equal(fs.existsSync(dir), false);
  assert.equal(fs.readFileSync(b.preview, 'utf8'), '页面');
  assert.equal(fs.readFileSync(path.join(b.profile, 'cache'), 'utf8'), '样本');
  b.cleanup();
  assert.equal(fs.existsSync(path.dirname(b.preview)), false);
});

test('原位置被其他目录占用时保留替代目录', t => {
  const a = createAuditWorkspace();
  const dir = path.dirname(a.preview);
  const moved = dir + '-moved';
  fs.renameSync(dir, moved);
  fs.mkdirSync(dir);
  t.after(() => {
    fs.unlinkSync(a.preview);
    fs.rmdirSync(dir);
    fs.rmdirSync(moved);
  });
  fs.writeFileSync(a.preview, '另一个任务');
  a.cleanup();
  assert.equal(fs.readFileSync(a.preview, 'utf8'), '另一个任务');
});
