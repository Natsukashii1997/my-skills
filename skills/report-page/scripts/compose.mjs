#!/usr/bin/env node
// 一份设计源。只取通用壳与明确选用的交互，示例正文绝不自动进入新报告。
import { readFileSync, writeFileSync } from 'node:fs';

const ref = readFileSync(new URL('../assets/reference.html', import.meta.url), 'utf8');
const figures = new Map([...ref.matchAll(/<figure\b[^>]*data-component="([\w-]+)"[^>]*>[\s\S]*?<\/figure>/g)]
  .map(m => [m[1], m[0]]));
const esc = s => s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
function attr(tag,key) {
  return tag.match(new RegExp("\\s"+key+"\\s*=\\s*([\"'])(.*?)\\1",'i'))?.[2];
}
// Keep a style family if any of its class names occur, including dynamically created classes.
function styles(html,body,selected) {
  if (/<script\b/i.test(body)) return html;
  const classes=new Set([...body.matchAll(/\sclass\s*=\s*(['"])(.*?)\1/gi)].flatMap(m=>m[2].split(/\s+/)));
  return html.replace(/\/\* BEGIN style-([\w-]+) \*\/[\s\S]*?\/\* END style-\1 \*\//g,(block,key)=>{
    if (['navigation','hero','sections','figures','charts'].includes(key) || selected.has(key)) return block;
    for(const [,cls] of block.matchAll(/\.([a-z][\w-]*)/gi)) if (classes.has(cls) && !['acc','amb','alt','g2','g3','card','wrap','sec','hero','bd','lead','on','active','dot','nav','sub','muted','warn','top','in','mid','ok'].includes(cls)) return block;
    return '';
  });
}
function build(body,title) {
  if (!/<h1\b/i.test(body) || /<(html|head|body)\b/i.test(body)) throw Error('请提供带 h1 的正文片段');
  const nav = [], ids = new Set(), selected = new Set();
  for (const [tag] of body.matchAll(/<section\b[^>]*>/gi)) {
    if (!attr(tag,'class')?.split(/\s+/).includes('sec')) continue;
    const id = attr(tag,'id'), label = attr(tag,'data-nav');
    if (!label || !/^[a-z][\w-]*$/i.test(id || '') || ids.has(id)) throw Error('section.sec 缺简短 data-nav 或唯一英文 id');
    ids.add(id);
    nav.push('<a href="#'+id+'">'+esc(label)+'</a>');
  }
  for (const [tag] of body.matchAll(/<figure\b[^>]*>/gi)) {
    const name = attr(tag,'data-component');
    if (!name) continue;
    if (!figures.has(name)) throw Error('未知组件 '+name);
    if (selected.has(name) && ['wecom','hourly','decision'].includes(name)) throw Error(name+' 仅支持一个实例');
    selected.add(name);
  }
  if (/\bdata-counts\s*=/.test(body)) selected.add('dots');
  const head = ref.slice(0,ref.indexOf('<body>')).replace(/<title>.*?<\/title>/,()=>'<title>'+esc(title)+'</title>');
  const theme = ref.match(/<div class="theme-sw"[\s\S]*?<\/div>/)?.[0];
  if (['bars','hourly','scatter'].some(k=>selected.has(k))) selected.add('plot');
  const script = ref.slice(ref.lastIndexOf('<script>'),ref.lastIndexOf('</body>'))
    .replace(/\/\* BEGIN (\w+) \*\/[\s\S]*?\/\* END \1 \*\//g,(block,key)=>selected.has(key)?block:'');
  for (const name of selected) {
    if (['bars','hourly','scatter','wecom','decision','plot','dots'].includes(name) && !script.includes('/* BEGIN '+name+' */'))
      throw Error('找不到组件脚本 '+name);
  }
  if (!theme || !head.includes('<style>') || !script.includes('rk-bg') || !head.includes('<title>'))
    throw Error('母版壳不完整');
  return styles(head,body,selected)+'<body>\n<header class="top"><div class="in"><div class="brand"><i class="dot"></i>'+
    esc(title)+'</div><nav class="nav" id="nav">'+nav.join('')+'</nav>'+theme+'</div></header>\n'+
    body+'\n'+script+'</body>\n</html>\n';
}
const [file,out,title] = process.argv.slice(2);
if (file === '--show' && figures.has(out)) console.log(figures.get(out));
else if (file && out && title && file !== '--show')
  writeFileSync(out,build(readFileSync(file,'utf8'),title),{flag:'wx'});
else {
  console.error('compose.mjs <正文片段> <新文件> <标题> 或 --show '+[...figures.keys()].join('|'));
  process.exitCode=2;
}
