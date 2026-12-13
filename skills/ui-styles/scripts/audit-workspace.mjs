import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

// 临时路径可能被复用。文件和浏览器用目录本身的引用，原名只用于核对与收尾。
export function createAuditWorkspace() {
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
      try {
        if (!mac || !owns(stat(root)) || !owns(stat(anchor))) {
          console.error('无法核实，保留现场', root);
          return;
        }
        // 只按持有的卷文件编号清理。即使原名被其他目录复用也只会命中本次目录。
        fs.rmSync(anchor, { recursive: true, force: true });
        if (stat(anchor)) console.error('临时目录仍在', root);
      } catch (error) {
        console.error('临时目录未确认清理', root, error.code);
      } finally {
        fs.closeSync(fd);
      }
    },
  };
}
