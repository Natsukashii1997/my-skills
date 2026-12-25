// 截图、审计用的无头浏览器：CHROME_BIN 优先，其次 Playwright 装在本机的 chrome-headless-shell（版本号最大的）。
// 不自动用正式版 Chrome：后台实例会被 macOS 登记成用户在用的 Chrome，它退出时用户点 Chrome 会弹「已不能再打开」（#284）。
import { accessSync, constants, readdirSync, statSync } from 'node:fs';
import { homedir, userInfo } from 'node:os';
import { join } from 'node:path';

const usable = (file) => { try { accessSync(file, constants.X_OK); return statSync(file).isFile(); } catch { return false; } };
const list = (dir) => { try { return readdirSync(dir); } catch { return []; } };
// 脚本有时在临时 HOME 下跑（#222），所以再从系统账户取一次真正的家目录
const homes = () => { const found = [homedir()]; try { found.push(userInfo().homedir); } catch { /* 容器里可能没有账户记录 */ } return found; };

export function findBrowser(env = process.env) {
  if (env.CHROME_BIN) {
    if (usable(env.CHROME_BIN)) return env.CHROME_BIN;
    throw new Error(`CHROME_BIN 指的不是可执行文件：${env.CHROME_BIN}`);
  }
  const custom = env.PLAYWRIGHT_BROWSERS_PATH;
  const cache = process.platform === 'darwin' ? 'Library/Caches/ms-playwright' : '.cache/ms-playwright';
  const roots = custom && custom !== '0' ? [custom] : homes().map((home) => join(home, cache));
  const revision = (name) => Number(name.split('-')[1]);
  for (const root of roots) {
    const builds = list(root).filter((name) => /^chromium_headless_shell-\d+$/.test(name)).sort((a, b) => revision(b) - revision(a));
    for (const build of builds) for (const sub of list(join(root, build))) {
      const file = join(root, build, sub, 'chrome-headless-shell');
      if (usable(file)) return file;
    }
  }
  throw new Error('找不到 chrome-headless-shell。先运行 npx playwright install chromium-headless-shell，或用 CHROME_BIN 指定浏览器');
}
