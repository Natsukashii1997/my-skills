import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const stat = file => fs.lstatSync(file, { bigint: true, throwIfNoEntry: false });
const same = (a, b) => a && b && a.dev === b.dev && a.ino === b.ino;

// Keep the cleanup target private. Only remove the directory we created, after Chrome exits.
export function createAuditWorkspace() {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'report-audit-'));
  const root = path.join(base, '.');
  const created = stat(root);
  if (!created?.isDirectory()) throw new Error('无法确认本次临时目录');
  // macOS exposes an inode anchor on supported volumes. Chrome needs the ordinary path.
  const vol = '/.vol/' + created.dev + '/' + created.ino;
  const anchor = fs.existsSync(vol) && same(created, stat(vol)) ? vol : root;
  const marker = path.join(anchor, '.audit-owner');
  fs.writeFileSync(marker, '', { flag: 'wx', mode: 0o600 });
  const owner = stat(marker);
  let finished = false;
  function verify() {
    const current = stat(root);
    if (finished || !current?.isDirectory() || !same(created, current) ||
        !same(owner, stat(path.join(root, '.audit-owner')))) {
      throw new Error('临时目录身份已变，停止操作 ' + root);
    }
  }
  return {
    root, anchor,
    preview: path.join(anchor, 'preview.html'),
    profile: path.join(root, 'profile'),
    script(index) {
      if (!Number.isSafeInteger(index) || index < 0) throw new RangeError('无效脚本编号');
      verify();
      return path.join(anchor, 'script-' + index + '.js');
    },
    browserPreview() {
      verify();
      const file = path.join(root, 'preview.html');
      return stat(file)?.isFile() ? file : null;
    },
    cleanup() {
      if (finished) return;
      verify();
      fs.rmSync(base, { recursive: true, force: true });
      finished = true;
    },
  };
}
