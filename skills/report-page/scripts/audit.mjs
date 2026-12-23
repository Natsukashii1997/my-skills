#!/usr/bin/env node
// node audit.mjs report.html [shots] [--widths 1440,400] [--hash h] [--dual] [--strict] [--no-shots]
import { readFileSync } from 'node:fs';
import { basename } from 'node:path';
import { parseArgs,withBrowser } from './browser.mjs';
import { checkSource,measures,prose } from './checks.mjs';
import { inspect } from './inspect.mjs';

// A large pipe can arrive in several writes. Synchronous reads of fd 0 can raise EAGAIN.
async function readSource(input) {
  if (input!=='-') return readFileSync(input,'utf8');
  const chunks=[];
  for await (const text of process.stdin.setEncoding('utf8')) chunks.push(text);
  return chunks.join('');
}
async function audit(opt) {
  const {input,outDir,widths,hash,strict,motion,noShots}=opt;
  const src=await readSource(input);
  const {htmlErrors,jsErrors,staticWarnings,review}=checkSource(src);
  const warnings=new Set(staticWarnings), notes=new Set(review), runs=[];
  const dual=opt.dual || /data-set-theme\s*=|data-theme\s*=\s*["']?(dark|light)\b/i.test(src);
  const stem=basename(input).replace(/\.html?$/i,'');
  await withBrowser(src,async ({open,evaluate,send,errors,shots})=>{
    const state=()=>evaluate('('+themeState.toString()+')()');
    async function switchTo(theme) {
      const position=await evaluate('('+control.toString()+')('+JSON.stringify(theme)+')');
      if (!position) return '未找到可操作的 '+theme+' 主题控件';
      const before=await state();
      for (const type of ['mouseMoved','mousePressed','mouseReleased']) {
        await send('Input.dispatchMouseEvent',{type,button:'left',clickCount:1,...position});
      }
      await evaluate('new Promise(done=>setTimeout(done,300))');
      const after=await state();
      if (after.theme!==theme || after.colors===before.colors) return '主题控件未实际切换到 '+theme;
    }
    for (const width of widths) {
      const baseHash=['dark','light'].includes(hash)?hash:'';
      const first=baseHash||'dark';
      const order=dual?[first,first==='dark'?'light':'dark']:['single'];
      await open(width,hash,motion);
      let switchIssue;
      for (const [i,target] of order.entries()) {
        if (i) {
          errors.length=0;
          switchIssue=await switchTo(target);
        } else if (dual && (await state()).theme!==target) switchIssue=await switchTo(target);
        await evaluate('document.fonts.ready.then(()=>window.scrollTo({top:0,behavior:"instant"}))');
        const {text,entries,review:flags,visible,...dom}=await evaluate('('+inspect.toString()+')()');
        const suffix=i?target:hash;
        const files=outDir && !noShots?await shots(outDir,stem+(suffix?'-'+suffix:''),width,dom.height):[];
        if (dual && target!==dom.theme) dom.issues.push('期望 '+target+' 实际 '+dom.theme);
        if (switchIssue) dom.issues.push(switchIssue);
        if (!visible) dom.issues.push('页面没有可读正文');
        if (dom.clientWidth!==width) dom.issues.push('布局视口与指定宽度不符');
        prose(text,warnings,notes);
        flags.forEach(v=>notes.add(v));
        const data=measures(entries);
        if (i && dual && !switchIssue) {
          const back=await switchTo(first);
          if (back) dom.issues.push(back);
        }
        runs.push({run:(suffix||'default')+'-'+width,width,...dom,data,files,consoleErrors:errors.length,
          consoleErrorDetails:errors.slice(0,5)});
      }
    }
  });
  const failed=runs.some(r=>r.overflow||r.consoleErrors||r.svgIssues.length||r.zeroBoxes.length||r.data.errors.length||
    r.issues.some(t=>strict || !t.startsWith('SVG '))||strict && r.contrastFails.length);
  const pass=runs.length>0 && !(failed||htmlErrors.length||jsErrors.length||strict && warnings.size);
  return {file:input,pass,htmlErrors,jsErrors,staticWarnings:[...warnings],review:[...notes],
    coverage:{research:'人工复核',numbers:runs.some(r=>r.data.verified)?'只核已绑定比率及百分点':'无可核算绑定',
      screenshots:runs.every(r=>r.files.length>0),dual,strict},runs};
}
function themeState() {
  const textColors=[document.documentElement,document.body,document.querySelector('main,h1,p,section')].filter(Boolean)
    .flatMap(el=>{const s=getComputedStyle(el);return [s.backgroundColor,s.color,s.backgroundImage];});
  return {theme:document.documentElement.dataset.theme,colors:textColors.join('|')};
}
function control(theme) {
  const el=document.querySelector('[data-set-theme="'+theme+'"]') || document.querySelector('[data-toggle-theme],#theme-toggle');
  if (!el) return null;
  const r=el.getBoundingClientRect();
  return r.width && r.height ? {x:r.x+r.width/2,y:r.y+r.height/2}:null;
}
try {
  const result=await audit(parseArgs(process.argv.slice(2)));
  console.log(JSON.stringify(result,null,2));
  process.exitCode=result.pass?0:1;
} catch(e) {
  console.error(JSON.stringify({pass:false,error:e.message}));
  process.exitCode=e.exitCode||3;
}
