import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { measures, prose } from '../skills/report-page/scripts/checks.mjs';
import { parseArgs, asDocument } from '../skills/report-page/scripts/browser.mjs';

const root = new URL('../skills/report-page/', import.meta.url);
const read = file => readFileSync(new URL(file,root),'utf8');

test('技能入口独立，手册、版本与旧项目工具齐全', () => {
  const entry = read('SKILL.md');
  assert.match(entry,/^name: report-page$/m);
  assert.doesNotMatch(entry,/\.\.\/ui-styles/);
  const version = entry.match(/version: "([^"]+)"/)[1];
  assert.equal(version,read('CHANGELOG.md').match(/^## ([0-9.]+) - /m)[1]);
  const refs = [...entry.matchAll(/\]\((references\/[^)]+)\)/g)].map(m=>m[1]);
  assert.ok(refs.includes('references/synthesis.md'));
  for (const file of [...refs,'scripts/build.mjs','scripts/lint.mjs','assets/kit.js','assets/kit.css'])
    assert.ok(read(file).trim().length>0,file);
});

test('区分百分点、相对变化和零分母，复核重复指标', () => {
  const ok = [{rate:'7/8',text:'87.5%'},{pp:'11.8,6.8',text:'−5.0'}];
  assert.equal(measures(ok).verified,2);
  for (const bad of [{rate:'7/8',text:'90%'},{rate:'0/0',text:'0%'},{pp:'11.8,6.8',text:'+5.0'}])
    assert.ok(measures([bad]).errors.length);
  assert.ok(measures([{...ok[0],key:'a'},{key:'a',rate:'1/2',text:'50%'}]).errors.length);
  const warnings=new Set();
  prose('订单量由 100 单增至 105 单，净增 5%。避免一刀切。',warnings,new Set());
  assert.equal(warnings.size,0);
  prose('从 6.8% 升至 11.8%，增长了 5%。',warnings,new Set());
  assert.ok(warnings.size);
});

test('片段保留视口，拒绝无效截图参数', () => {
  assert.match(asDocument('<h1>简报</h1>'),/width=device-width/);
  assert.deepEqual(parseArgs(['报告.html','--dual','--strict']).widths,[1440,400]);
  assert.throws(()=>parseArgs(['报告.html','--widths','400,0']));
  assert.throws(()=>parseArgs(['报告.html','--hash','a/b']));
});

test('每类组件可单独提取，不携带整篇报告', () => {
  const cli=fileURLToPath(new URL('scripts/compose.mjs',root));
  for (const id of ['wecom','bars','segments','lollipop','hourly','dumbbell','scatter','validation','decision','roadmap']) {
    const r=spawnSync(process.execPath,[cli,'--show',id],{encoding:'utf8'});
    assert.equal(r.status,0,id);
    assert.equal(r.stdout.match(/<figure\b/g)?.length,1);
    assert.ok(r.stdout.includes('data-component="'+id+'"'));
    assert.doesNotMatch(r.stdout,/<(?:body|html|header)\b/);
  }
});
