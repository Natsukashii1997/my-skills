import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// 盲测定下来的上限：SKILL.md 加 references/ 里全部 .md 的字节数。
// 想加字，先看能不能做成脚本里的检查或提示；不能，就按 evals.md 的「盲测记录」重跑一轮，赢了再调上限。
const BUDGET = {
  'session-retro': 1947,
};

const SKILLS = fileURLToPath(new URL('../skills/', import.meta.url));

function textFiles(dir) {
  const refs = path.join(dir, 'references');
  const more = fs.existsSync(refs) ? fs.readdirSync(refs, { recursive: true }).map((f) => path.join(refs, f)) : [];
  return [path.join(dir, 'SKILL.md'), ...more].filter((f) => f.endsWith('.md'));
}

for (const [name, max] of Object.entries(BUDGET)) {
  test(`${name} · 给 AI 读的文字不超过 ${max} 字节`, () => {
    const sizes = textFiles(path.join(SKILLS, name)).map((f) => [path.relative(SKILLS, f), fs.statSync(f).size]);
    const total = sizes.reduce((sum, [, size]) => sum + size, 0);
    assert.ok(total <= max, `${name} 现在 ${total} 字节，上限 ${max}：${sizes.map(([f, s]) => `${f} ${s}`).join('，')}。`
      + '要加字，先做成脚本里的检查；不行就重跑盲测，赢了再调上限');
  });
}
