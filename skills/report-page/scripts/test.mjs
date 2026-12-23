#!/usr/bin/env node
// Local CLI regressions. A rejected example must fail for the intended reason.
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
import {measures} from './checks.mjs';
const cli=fileURLToPath(new URL('./audit.mjs',import.meta.url));
const cases=[
  ['<h1>检查两期记录</h1>'],
  ['<p>订单量由 100 单增至 105 单，净增 5%。</p>'],
  ['<p>分群试点，避免一刀切。</p>'],
  ['<ul><li>甲<li>乙</ul><script type="application/json">{"n":104}</script>'],
  ['<h1>可读内容</h1>','主题控件',{broken:true}],
  ['<div>可读内容</div>','overflow',{css:'@media(max-width:480px){html[data-theme=light] div{width:900px}}'}],
  ['<p>内容</p>','布局视口',{css:'body{width:840px}',viewport:false}],
  ['<p>测试内容</p>','主题控件',{dual:false}],
  ['<p>从 6.8% 升至 11.8%，增长了 5%。</p>','比率变动'],
  ['<h1>强化留痕必然根治退款</h1>','笼统判断'],
  ['<p id="a"></p><script>document.getElementById("a").textContent="彻底杜绝炸锅"</script>','口语'],
  ['<p>当前点位 3.6×</p>','中文倍率'],
  ['<p style="background:white;color:#777;font-size:16px">浅灰文字</p>','contrastFails'],
  ['<p style="background:white;color:white">78%</p>','contrastFails'],
  ['<svg width="120" height="20" viewBox="0 0 120 20"><text x="0" y="42">界外文字</text></svg>','svg-text-clip'],
  ['<p data-rate="7/8">90%</p>','比率或百分点'],
  ['<b data-rate="7/8">87.5%</b><span data-pp="6.8,11.8">+5.0</span>'],
  ['<div>错误结构','未闭合'],
  ['<p>复核</p><script>throw Error("合成测试")</script>','consoleErrors'],
  ['<svg width="150" height="150" viewBox="0 0 24 24"></svg>','blown-icon'],
  ['<figure></figure>','zeroBoxes']
];
function page(body,{dual=true,broken=false,viewport=true,css=''}={}) {
  const toggle=['light','dark'].map(t=>'<button data-set-theme="'+t+'" onclick="document.documentElement.dataset.theme=\''+t+'\'">'+t+'</button>').join('');
  return '<!doctype html><html lang="zh-CN"'+(dual?' data-theme="dark"':'')+'><head><meta charset="utf-8">'+
    (viewport?'<meta name="viewport" content="width=device-width, initial-scale=1">':'')+
    '<style>body{color:black;background:white}html[data-theme=light] body{color:#111;background:#eee}'+css+
    '</style></head><body>'+(dual?(broken?'<button data-set-theme="light">亮色</button>':toggle):'')+body+'</body></html>';
}
assert.equal(measures([{rate:'201/20000',text:'1.01%'},{pp:'11.8,6.8',text:'−5.0'}]).verified,2);
assert.equal(measures([{rate:'0/0',text:'0%'},{pp:'11.8,6.8',text:'+5.0'}]).errors.length,2);
for (const [i,[body,reason,options]] of cases.entries()) {
  const p=spawnSync(process.execPath,[cli,'-','--strict','--dual'],{input:page(body,options),encoding:'utf8',timeout:135000});
  assert.equal(p.status,reason?1:0,p.stderr||'用例 '+(i+1)+' 退出码异常');
  const result=JSON.parse(p.stdout);
  assert.equal(result.pass,!reason);
  assert.equal(result.runs.length,4);
  const failures=[...result.staticWarnings,...result.htmlErrors,...result.jsErrors];
  for (const r of result.runs) {
    failures.push(...r.issues,...r.data.errors,...r.svgIssues.map(x=>x.type));
    for (const k of ['overflow','consoleErrors','zeroBoxes','contrastFails']) if (r[k]?.length || +r[k]>0) failures.push(k);
  }
  if (reason) assert(failures.some(t=>t.includes(reason)),'用例 '+(i+1)+' 原因不匹配 '+failures.join(' '));
  console.log(i+1,reason||'合法页面');
}
const large=spawnSync(process.execPath,[cli,'-','--dual','--strict','--widths','400'],{
  input:page('<!--'+'记录'.repeat(40000)+'--><h1>完整读入</h1><p data-rate="1/4">20%</p>'),
  encoding:'utf8',timeout:135000
});
assert.equal(large.status,1,large.stderr);
assert(large.stdout.includes('比率或百分点不匹配'),'应读到大文件末尾的错误');
console.log('通过大文件管道、',cases.length,'个页面与数值边界检查');
