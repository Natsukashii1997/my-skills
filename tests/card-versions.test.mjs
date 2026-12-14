import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

test('card-versions · 离线行为回归', () => {
  const cwd = fileURLToPath(new URL('../', import.meta.url));
  const run = spawnSync('python3', ['-B', '-m', 'unittest', 'discover', '-s', 'skills/card-versions/tests'],
    { cwd, encoding: 'utf8', timeout: 60000 });
  assert.ifError(run.error);
  assert.equal(run.status, 0, run.stdout + run.stderr);
  assert.match(run.stderr, /Ran [1-9][0-9]* tests?/);
});
