import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// 删掉参考文件以后，说明和脚本里还叫人去看它，AI 会扑空。只认 references/ 和 examples/：scripts/ 常指别的项目里的。
const SKILLS = fileURLToPath(new URL('../skills/', import.meta.url));
const SKIP = new Set(['CHANGELOG.md', 'evals.md', 'tests', 'node_modules', '__pycache__', '.DS_Store']);
const MENTION = /(?<![\w./~$}>-])(?:references|examples)\/[\w./-]+\.\w+/g;

function files(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).filter((entry) => !SKIP.has(entry.name))
    .flatMap((entry) => (entry.isDirectory() ? files(path.join(dir, entry.name)) : [path.join(dir, entry.name)]))
    .filter((file) => /\.(md|py|mjs|js|sh|txt|ya?ml)$/.test(file));
}

test('说明和脚本里提到的参考文件、示例都在', () => {
  let seen = 0;
  const missing = [];
  for (const skill of fs.readdirSync(SKILLS).map((name) => path.join(SKILLS, name)).filter((dir) => fs.statSync(dir).isDirectory())) {
    for (const file of files(skill)) {
      for (const [mention] of fs.readFileSync(file, 'utf8').matchAll(MENTION)) {
        seen += 1;
        if (![skill, path.dirname(file)].some((from) => fs.existsSync(path.join(from, mention)))) {
          missing.push(`${path.relative(SKILLS, file)} 提到 ${mention}`);
        }
      }
    }
  }
  assert.ok(seen > 20, `只找到 ${seen} 处，匹配规则是不是失灵了`);
  assert.deepEqual(missing, [], '这些文件已经不在了：把指引改掉，或把文件放回来');
});
