import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

// 只把审计所需的子路径交给调用方。清理前核对创建时的目录身份。
export function createAuditWorkspace() {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'ui-audit-'));
  const preview = path.join(work, 'preview.html');
  const root = path.dirname(preview);
  const created = fs.lstatSync(root, { bigint: true });
  let finished = false;
  return {
    preview,
    profile: path.join(work, 'profile'),
    script(index) {
      if (!Number.isSafeInteger(index) || index < 0) throw new RangeError('无效脚本编号');
      return path.join(work, 'script-' + index + '.js');
    },
    cleanup() {
      if (finished) return;
      finished = true;
      try {
        const now = fs.lstatSync(root, { bigint: true, throwIfNoEntry: false });
        if (!now) return;
        if (!now.isDirectory() || created.dev !== now.dev || created.ino !== now.ino) {
          console.error('目录身份已变，保留现场', root);
          return;
        }
        fs.rmSync(work, { recursive: true, force: true });
        if (fs.lstatSync(root, { throwIfNoEntry: false })) console.error('临时目录仍在', root);
      } catch (error) {
        console.error('临时目录未确认清理', root, error.code);
      }
    },
  };
}
