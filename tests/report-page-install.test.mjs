import test from 'node:test';
import assert from 'node:assert/strict';
import * as fs from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';

const repo = fileURLToPath(new URL('../', import.meta.url));
const skill = join(repo, 'skills/report-page');
const scratch = () => fs.mkdtempSync(join(tmpdir(), 'report-page-install-'));
const text = path => fs.readFileSync(path, 'utf8');

test('E4 旧长页只生成新本地副本，原件、已有输出和发布文件不动', () => {
  const dir = scratch(), src = join(dir, '旧稿.src.html'), out = join(dir, '新稿.html');
  const before = '<!-- 可视化方案：展示旧图形、导航和画板以验证组件兼容性 -->' + text(join(skill, 'assets/gallery.src.html'));
  fs.writeFileSync(src, before);
  const cli = (name,...args) => spawnSync(process.execPath,[join(skill,'scripts',name+'.mjs'),...args],{encoding:'utf8'});
  assert.equal(cli('build', src, out).status, 0);
  assert.equal(cli('lint', out, '--final').status, 0);
  assert.doesNotMatch(text(out), /(?:href="kit\.css"|src="kit\.js")/);
  fs.writeFileSync(out,'已交付');
  for (const target of [out,src]) {
    assert.notEqual(cli('build', src, target).status, 0);
    assert.equal(text(src), before);
    assert.equal(text(out), '已交付');
  }
  const entry = text(join(skill, 'SKILL.md'));
  for (const word of ['build.mjs','lint.mjs','新路径','不自行发布','不覆盖已发布的 Artifact','明确授权'])
    assert.ok(entry.includes(word), word);
});

test('安装只给 Hermes 两个隔离副本，重跑、升级和冲突均可验证', {skip:process.platform==='win32'}, () => {
  const home = scratch(), root = join(home,'repo'), src = join(root,'skills/report-page');
  fs.mkdirSync(src,{recursive:true});
  fs.cpSync(join(repo,'scripts'),join(root,'scripts'),{recursive:true});
  const roots = ['.hermes/skills','.hermes/profiles/agumon/skills','.agents/skills'];
  for (const r of roots) fs.mkdirSync(join(home,r),{recursive:true});
  const [a,b,c] = roots.map(r=>join(home,r,'report-page'));
  const entry = d=>join(d,'SKILL.md');
  const write = (d,id)=>fs.writeFileSync(entry(d),'name: report-page\n'+id);
  const run = ()=>spawnSync('sh',[join(root,'scripts/link.sh')],{cwd:root,env:{...process.env,HOME:home},encoding:'utf8'});
  fs.writeFileSync(join(root,'links.tsv'),roots.map(r=>'report-page\t~/'+r+'\n').join(''));
  write(src,'A');
  const first=run();assert.equal(first.status,0,first.stderr);
  assert.equal(fs.realpathSync(c),fs.realpathSync(src));
  assert.equal(new Set([a,b,c].map(p=>fs.realpathSync(p))).size,3);
  const previous=fs.realpathSync(a);
  assert.equal(run().status,0);
  assert.equal(fs.realpathSync(a),previous);
  write(src,'B');
  assert.equal(run().status,0);
  assert.notEqual(fs.realpathSync(a),previous);
  assert.equal(text(entry(a)),text(entry(src)));
  write(a,'本地变化');
  assert.equal(text(entry(b)),text(entry(src)));
  assert.notEqual(text(entry(a)),text(entry(src)));
  assert.notEqual(run().status,0);
  assert.match(text(entry(a)),/本地变化/);
  const other=join(home,'.cursor/skills');
  fs.mkdirSync(other,{recursive:true});
  const external=join(other,'report-page');
  fs.symlinkSync(previous,external);
  fs.writeFileSync(join(root,'links.tsv'),'report-page\t~/.cursor/skills\n');
  assert.notEqual(run().status,0);
  assert.equal(fs.realpathSync(external),previous);
});
