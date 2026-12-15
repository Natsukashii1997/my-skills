#!/usr/bin/env node
// node shot.mjs <页面.html> [输出目录] [--widths 1440,400] [--hash ch] [--motion]
// 每个宽度输出一行 JSON。退出码 0 通过，1 页面有问题，2 参数错误，3 运行失败。
import { readFileSync } from 'node:fs';
import { basename } from 'node:path';
import { parseArgs, withBrowser } from './browser.mjs';

try {
  const { input, outDir, widths, hash, motion } = parseArgs(process.argv.slice(2), true);
  const stem = basename(input).replace(/\.html?$/i, '') + (hash ? '-' + hash : '');
  await withBrowser(readFileSync(input, 'utf8'), async ({ open, evaluate, errors, shots }) => {
    for (const width of widths) {
      await open(width, hash, motion);
      const { height, scrollWidth, clientWidth } = await evaluate(`(() => {
        const { scrollHeight: height, scrollWidth, clientWidth } = document.documentElement;
        return { height, scrollWidth, clientWidth };
      })()`);
      const files = await shots(outDir || '.', stem, width, height);
      const overflow = scrollWidth > clientWidth;
      // A missing viewport declaration can hide overflow by laying out 980 CSS px on a 400 px screen.
      const viewportMismatch = clientWidth !== width;
      if (viewportMismatch || overflow || errors.length) process.exitCode = 1;
      console.log(JSON.stringify({
        width, clientWidth, height, scrollWidth, overflow, viewportMismatch, consoleErrors: errors.length,
        consoleErrorDetails: errors.slice(0, 5), files
      }));
    }
  });
} catch (error) {
  console.error(error.message);
  process.exitCode = error.exitCode || 3;
  if (process.exitCode === 2) {
    console.error('用法：node shot.mjs <页面.html> [输出目录] [--widths 1440,400] [--hash ch] [--motion]');
  }
}
