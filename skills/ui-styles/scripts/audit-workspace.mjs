import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

// 临时路径可能被复用。文件和浏览器用目录本身的引用，原名只用于核对与收尾。
export function createAuditWorkspace() {
  if (typeof fs.mkdtempDisposableSync !== 'function') throw new Error('审计临时目录需要 Node.js 24.4 或更高版本');
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'ui-audit-'));
  const stat = p => fs.lstatSync(p, { bigint: true, throwIfNoEntry: false });
  const created = stat(root);
  const owns = s => s?.isDirectory() && s.dev === created.dev && s.ino === created.ino;
  const fd = fs.openSync(root, fs.constants.O_RDONLY | fs.constants.O_DIRECTORY | fs.constants.O_NOFOLLOW);
  // macOS 的卷文件编号在改名后仍指向同一目录。持有描述符，避免编号复用。
  const mac = process.platform === 'darwin';
  const anchor = mac ? `/.vol/${created.dev}/${created.ino}` : `/proc/${process.pid}/fd/${fd}`;
  try {
    if (!owns(fs.fstatSync(fd, { bigint: true })) || !owns(fs.statSync(anchor, { bigint: true }))) {
      throw new Error('无法核对审计目录身份');
    }
  } catch (error) {
    fs.closeSync(fd);
    throw error;
  }
  let finished = false;
  return {
    root, anchor,
    preview: path.join(anchor, 'preview.html'),
    profile: path.join(anchor, 'profile'),
    script(index) {
      if (!Number.isSafeInteger(index) || index < 0) throw new RangeError('无效脚本编号');
      return path.join(anchor, 'script-' + index + '.js');
    },
    // Chrome 的 file URL 需要普通路径。仅供读取，核对目录及文件后才导航。
    browserPreview() {
      const file = path.join(root, 'preview.html');
      try {
        if (!owns(stat(root))) return null;
        const target = stat(file);
        const source = stat(path.join(anchor, 'preview.html'));
        return target?.isFile() && source?.isFile() && target.dev === source.dev && target.ino === source.ino
          ? file : null;
      } catch { return null; }
    },
    cleanup() {
      if (finished) return;
      finished = true;
      let bin;
      try {
        if (!owns(stat(root)) || (!mac && fs.realpathSync.native(anchor) !== fs.realpathSync.native(root))) {
          console.error('目录身份已变，保留现场', root);
          return;
        }
        // 不再用原名递归清理。先移入独占隔离目录，核对实际移入的对象后才回收。
        bin = fs.mkdtempDisposableSync(path.join(os.tmpdir(), 'ui-audit-bin-'));
        const moved = path.join(bin.path, 'workspace');
        fs.renameSync(mac ? anchor : root, moved);
        if (!owns(stat(moved))) {
          console.error('移入的目录身份已变，保留现场', moved);
          return;
        }
        bin.remove();
        if (stat(bin.path)) console.error('临时目录仍在', bin.path);
      } catch (error) {
        console.error('临时目录未确认清理', bin?.path ?? root, error.code);
      } finally {
        fs.closeSync(fd);
      }
    },
  };
}
