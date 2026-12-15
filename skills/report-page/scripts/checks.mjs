// Source integrity, prose and explicit metric bindings. Browser checks run separately.
import { spawnSync } from 'node:child_process';

export function checkSource(src) {
  const htmlErrors=[], jsErrors=[], staticWarnings=[], review=[], stack=[];
  const empty = new Set('area base br col embed hr img input link meta param source track wbr'.split(' '));
  const optional = new Set('html head body li dt dd p rt rp optgroup option colgroup thead tbody tfoot tr td th'.split(' '));
  const raw = /^(script|style|textarea|title)$/;
  const tags = /<!--[\s\S]*?-->|<(\/?)([a-z][\w:-]*)(?=[\s/>])((?:"[^"]*"|'[^']*'|[^"'<>])*)>/gi;
  let m,line=1,last=0;
  while ((m=tags.exec(src))) {
    line+=src.slice(last,m.index).split('\n').length-1;
    last=m.index;
    if (!m[2]) continue;
    const name=m[2].toLowerCase(), attr=m[3], where='L'+line+' '+name;
    if (empty.has(name)) continue;
    if (m[1]) {
      while (stack.length && stack.at(-1).name!==name && optional.has(stack.at(-1).name)) stack.pop();
      if (stack.at(-1)?.name===name) stack.pop();
      else htmlErrors.push(where+' 闭合不匹配，当前 '+(stack.at(-1)?.where || '无'));
      continue;
    }
    if (attr.endsWith('/') && (name==='svg' || name==='math' || stack.some(x=>['svg','math'].includes(x.name)))) continue;
    if (!raw.test(name)) { stack.push({name,where}); continue; }
    const end=new RegExp('</'+name+'\\s*>','ig');
    end.lastIndex=tags.lastIndex;
    const close=end.exec(src);
    if (!close) { htmlErrors.push(where+' 未闭合'); break; }
    const code=src.slice(tags.lastIndex,close.index);
    tags.lastIndex=end.lastIndex;
    if (name!=='script' || !code.trim() || /\ssrc\s*=/i.test(attr)) continue;
    const type=(attr.match(/\stype\s*=\s*["']?([^"'\s;>]+)/i)?.[1]||'').toLowerCase();
    if (/json$|^(importmap|speculationrules)$/.test(type)) {
      try { JSON.parse(code); } catch { jsErrors.push(where+' JSON 格式无效'); }
    } else if (!type || type==='module' || /(?:java|ecma)script/.test(type)) {
      const result=spawnSync(process.execPath,['--check','--input-type='+(type==='module'?'module':'commonjs'),'-'],
        {input:code, encoding:'utf8',timeout:10000});
      if (result.status!==0) jsErrors.push(where+' 语法检查失败 '+(result.stderr?.split('\n')[0]||''));
    }
  }
  for (const t of stack) if (!optional.has(t.name)) htmlErrors.push(t.where+' 未闭合');
  if (/<(?:script|img|iframe|source|video|audio|embed)\b[^>]*\s(?:src|poster)\s*=\s*["']?(?!data:)[^\s"'>]+|<link\b[^>]*\bhref\s*=\s*["']?(?!data:)[^\s"'>]+|@import\s+|url\(\s*['"]?(?:https?:|\/\/)/i.test(src))
    staticWarnings.push('发现独立文件外的资源引用');
  if (/(?:\/Users\/|\/home\/|[a-z]:\\Users\\)[^/\\\s"']+[\\/]|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)1[3-9]\d{9}(?!\d)|(?<!\d)\d{6}(19|20)\d{9}[\dX](?!\d)/i.test(src))
    staticWarnings.push('需移除或人工核实可能识别个人的内容（含隐藏数据）');
  return {htmlErrors,jsErrors,staticWarnings,review};
}

export function prose(text, warnings, review) {
  const cleaned=text.replace(/(?:原话|摘录|引语|转述)[：:]\s*[“「][^”」\n]{1,240}[”」]/g,s=>{
    if (/一刀切|炸锅|根治|扯皮|必然/.test(s)) review.add('复核引语忠实度及来源');
    return '';
  });
  const tests=[
    [/[\u{1F300}-\u{1FAFF}]/u,'装饰符号请改用线性 SVG'],
    [/\d+(?:\.\d+)?\s*×(?=\s*(?:[，。；、！？.,;!?）)]|$))/m,'中文倍率请写「倍」'],
    [/炸锅|爆雷|起火点|引爆点|悬单|硬签烂单|盲写|扯皮|背黑锅|土办法|堆人救火|事后救火|拍胸脯|折腾|连失三关|最后一根稻草|解药|切碎|补锅|硬扛|石沉大海|吊打|碾压|盯死|做死|掐掉|糊弄|止血/,'口语'],
    [/硬卡口|硬卡点|刚性卡点|控断层|带病立项|集中显性化|责任边界失焦|高敏语义前置捕获|穿透表层|整体崩塌/,'空泛或夸张表述'],
    [/严守证据强度边界|口径统一自洽|统计口径全文一致|按阶段三对齐|阶段一锁定|阶段二访谈|Grilling\s*访谈|两条线并行取证/,'内部过程用语'],
    [/(?<!不|非|未|避免|反对|不能|并非|不能说)(?:一刀切|直接证伪|彻底杜绝|彻底消除|绝对不可替代|完全具备可复制性|必然(?:导致|提升|根治|消除)|根治)/,'检查笼统判断']
  ];
  for (const [re,label] of tests) {
    const m=cleaned.match(re);
    if (m) warnings.add(label+' '+m[0]);
  }
  for (const m of cleaned.matchAll(/(\d+(?:\.\d+)?)\s*[%％]\s*(?:→|到|至|升至|降至|增加到|下降到)\s*(\d+(?:\.\d+)?)\s*[%％][ ，,]*(净增|增[长加]|上升|提高|下降|减少|降低)了?\s*([+-]?\d+(?:\.\d+)?)\s*([%％]|个百分点)/g)) {
    const from=+m[1], delta=+m[2]-from;
    const change=m[5]==='个百分点'?delta:100*delta/from;
    const down=/下降|减少|降低/.test(m[3]);
    if (!Number.isFinite(change) || (down ? change>=0 : change<=0) || !rounded(m[4],Math.abs(change)))
      warnings.add('比率变动需复算 '+m[0]);
  }
  if (/净增\s*[+＋]?\d+(?:\.\d+)?[%％]|飙升|失控|护城河|杜绝|证明|显著|必然|一定能|消除|大幅提升/.test(cleaned))
    review.add('复核比率定义、绝对措辞及因果依据');
}
function rounded(s,n) {
  const scale=10**(s.split('.')[1]?.length || 0);
  const raw=Math.abs(n)*scale;
  const actual=Math.round(Number(s)*scale);
  return Number.isSafeInteger(actual) && Math.round(raw+Number.EPSILON*raw)*Math.sign(n)===actual;
}
// Compare decimals with integer arithmetic. Round half away from zero, at displayed precision.
function matchesDisplay(num,source,isRate) {
  const [a,b]=source.split(isRate?'/':',');
  const places=s=>s.split('.')[1]?.length||0;
  const scale=10n**BigInt(Math.max(places(a),places(b)));
  const integer=s=>BigInt(s.replace('.',''));
  const base=s=>integer(s)*(scale/10n**BigInt(places(s)));
  const n=(isRate?100n*base(a):base(b)-base(a))*10n**BigInt(places(num));
  const d=isRate?base(b):scale;
  return (n+(n<0n?-1n:1n)*(d/2n))/d===integer(num);
}
export function measures(entries) {
  const errors=[], seen=new Map();
  let verified=0;
  for (const {rate,pp,key,text} of entries) {
    const value=text.replace(/\s+/g,'').replaceAll('−','-').replace('％','%');
    if (key) {
      const signature=[value,rate,pp].join('|');
      if (seen.has(key) && seen.get(key)!==signature) errors.push(key+' 同名指标值不一致');
      seen.set(key,signature);
    }
    if (rate==null && pp==null) continue;
    const isRate=rate!=null, source=isRate?rate:pp;
    const [a,b]=source.split(isRate?'/':',').map(Number);
    const format=isRate?/^\d+\/\d+$/:/^-?\d+(\.\d+)?,-?\d+(\.\d+)?$/;
    const num=value.replace(isRate?/%$/:/个百分点$/,'');
    if (rate!=null && pp!=null || !format.test(source) || ![a,b].every(Number.isFinite) || isRate && (![a,b].every(Number.isSafeInteger) || b<=0 || a>b || !value.endsWith('%')) ||
        !/^[+-]?\d+(\.\d+)?$/.test(num) || num.length>100 || source.length>200 || !matchesDisplay(num,source,isRate))
      errors.push((key||source)+' 比率或百分点不匹配');
    else verified++;
  }
  return {verified,errors,metrics:seen.size};
}
