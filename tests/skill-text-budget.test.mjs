import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// 盲测定下来的上限：这个 skill 给 AI 读的文字一共多少字节，往上取整到百。
// 想加字，先看能不能做成脚本里的检查或提示；不能，就按 evals.md 里的盲测做法重跑一轮，赢了再调上限。
// 常浩新定的授权边界不等盲测：照加，上限跟着调，提交里写明出处。
const BUDGET = {
  'session-retro': 2000,
  'matt-flow': 16800,
  'decision-inbox': 2200,
  'automation-checkup': 1900,
  'automation-checkup': 2000,
};

// AI 干活时不读这几样，不算
const SKIP = new Set(['CHANGELOG.md', 'evals.md', 'tests', 'scripts', 'agents']);
const SKILLS = fileURLToPath(new URL('../skills/', import.meta.url));

function textFiles(dir) {
  return fs.readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    if (SKIP.has(name)) return [];
    if (fs.statSync(full).isDirectory()) return textFiles(full);
    return /\.(md|markdown|txt)$/i.test(name) ? [full] : [];
  });
}

for (const [name, max] of Object.entries(BUDGET)) {
  test(`${name} · 给 AI 读的文字不超过 ${max} 字节`, () => {
    const sizes = textFiles(path.join(SKILLS, name)).map((f) => [path.relative(SKILLS, f), fs.statSync(f).size]);
    const total = sizes.reduce((sum, [, size]) => sum + size, 0);
    assert.ok(total > 0, `${name} 一个文字文件都没找到，目录是不是改名了`);
    assert.ok(total <= max, `${name} 现在 ${total} 字节，上限 ${max}：${sizes.map(([f, s]) => `${f} ${s}`).join('，')}。`
      + '要加字，先做成脚本里的检查；不行就重跑盲测，赢了再调上限。常浩新定的授权边界照加，上限跟着调，写明出处');
  });
}
