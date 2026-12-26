// 判断脚本是不是被直接运行。技能装机后是符号链接，process.argv[1] 是链接路径、import.meta.url 是真实路径，
// 直接比字符串会不相等：主程序不执行、退出码 0，被当成「通过」。两边都取真实路径再比。
import { realpathSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

export function isMain(metaUrl) {
  try { return Boolean(process.argv[1]) && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(metaUrl)); } catch { return false; }
}
