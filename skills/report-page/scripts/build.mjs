#!/usr/bin/env node
// 把报告源文件里的组件库引用换成内联内容，产出一个单文件 HTML（Artifact、Beam、飞书都能直接发）。
// 用法：node build.mjs <报告源文件.html> <输出.html>
// 源文件里写：<link rel="stylesheet" href="kit.css"> 和 <script src="kit.js"></script>（路径随意，只认文件名），
// 组件库一律从本 skill 的 assets/ 取，不用把 kit 复制到项目里；组件库更新后重跑一次就是新版。
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const [src, out] = process.argv.slice(2);
if (!src || !out) { console.error('用法：node build.mjs <报告源文件.html> <输出.html>'); process.exit(2); }
const kit = join(dirname(fileURLToPath(import.meta.url)), '..', 'assets');
let html = readFileSync(src, 'utf8'), n = 0;
html = html.replace(/<link rel="stylesheet" href="[^"]*kit\.css">/, () => { n++; return `<style>\n${readFileSync(join(kit, 'kit.css'), 'utf8')}\n</style>`; });
html = html.replace(/<script src="[^"]*kit\.js"><\/script>/, () => { n++; return `<script>\n${readFileSync(join(kit, 'kit.js'), 'utf8').replace(/<\/script/gi, '<\\/script')}\n</script>`; });
if (n !== 2) { console.error(`没找到组件库引用（kit.css 和 kit.js 都要有），只换了 ${n} 处`); process.exit(1); }
try { writeFileSync(out, html, { flag: 'wx' }); }
catch (err) {
  if (err.code !== 'EEXIST') throw err;
  console.error('目标已存在，请指定新路径。原文件未改动。');
  process.exit(1);
}
console.log(`已生成 ${out}（${(html.length / 1024).toFixed(0)} KB）`);
