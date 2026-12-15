// Serialized into the isolated preview. This is a sample of the rendered state, not WCAG certification.
export function inspect() {
  const all = (selector,root=document)=>[...root.querySelectorAll(selector)];
  const root=document.documentElement;
  const sw=root.scrollWidth, cw=root.clientWidth;
  const offenders=[],contrastFails=[],svgIssues=[],zeroBoxes=[],issues=new Set(),review=new Set();
  const visible=e=>e.checkVisibility?.({opacityProperty:true,visibilityProperty:true}) ??
    (e.getClientRects().length>0 && getComputedStyle(e).visibility!=='hidden');
  function rgba(value) {
    const m=value.match(/^rgba?\(([\d.,\s]+)\)$/);
    if (!m) return null;
    const [r,g,b,a=1]=m[1].split(',').map(Number);
    return [r,g,b,a];
  }
  function blend([r,g,b,a=1],base) {
    return [r,g,b].map((v,i)=>v*a+base[i]*(1-a));
  }
  function luminance(rgb) {
    const [r,g,b]=rgb.slice(0,3).map(c=>c/255).map(c=>c<=.04045?c/12.92:((c+.055)/1.055)**2.4);
    return .2126*r+.7152*g+.0722*b;
  }
  const bgCache=new Map();
  function background(el) {
    if (!el) return getComputedStyle(root).colorScheme==='dark'?[18,18,18]:[255,255,255];
    if (bgCache.has(el)) return bgCache.get(el);
    const st=getComputedStyle(el),color=rgba(st.backgroundColor);
    if (!color || st.backgroundImage!=='none' || st.backdropFilter && st.backdropFilter!=='none')
      review.add('图层、滤镜或渐变需看实图，对比度仅按背景色估算');
    const result=blend(color||[0,0,0,0],background(el.parentElement));
    bgCache.set(el,result);
    return result;
  }
  const seen=new Set();
  for (const el of all('body,body *')) {
    if (el.closest('script,style,template,noscript,[hidden]') || !visible(el)) continue;
    const rect=el.getBoundingClientRect(), st=getComputedStyle(el);
    const label=el.localName+(el.id?'#'+el.id:el.getAttribute('class')?'.'+el.getAttribute('class').split(' ')[0]:'');
    if (el.matches('figure,.vis,section,svg') && st.display!=='contents' && rect.height<1 && !el.closest('.dim'))
      zeroBoxes.push(label);
    if (rect.height<.5 || rect.width<.5) continue;
    if (!el.closest('canvas,.tw,.dt-sc') && (rect.right>cw+1 || rect.left< -1) && offenders.length<6 && sw>cw)
      offenders.push({tag:label,right:Math.round(rect.right),left:Math.round(rect.left)});
    if (el.matches('svg')) {
      const vb=el.viewBox?.baseVal;
      if (vb?.width && vb.width<=32 && vb.height<=32 && Math.max(rect.width,rect.height)>80)
        svgIssues.push({type:'blown-icon',element:label});
      for (const t of all('text',el)) {
        const r=t.getBoundingClientRect();
        if (!r.width || !visible(t)) continue;
        const gap=Math.max(r.right-rect.right,rect.left-r.left,r.bottom-rect.bottom,rect.top-r.top);
        if (gap>4) svgIssues.push({type:'svg-text-clip',overflowPx:Math.round(gap),txt:t.textContent.slice(0,26)});
        if (r.height<9) review.add('SVG 文字偏小，复核窄屏读数');
      }
    }
    const txt=[...el.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent).join('').trim();
    if (!txt || el.closest('svg') && !el.matches('text,tspan') || !/[\p{L}\d]/u.test(txt)) continue;
    if (el.scrollWidth>el.clientWidth+1 && el.clientWidth>0 && ['hidden','clip'].includes(st.overflowX))
      review.add(label+' 可能截字，请检查完整信息是否仍可见');
    const svg=el.matches('text,tspan');
    const fg=rgba(svg?st.fill:st.color);
    if (!fg) {review.add('存在无法自动解析的文字颜色');continue;}
    fg[3]*=Number(st.opacity)*(svg?Number(st.fillOpacity):1);
    const bg=background(el);
    const a=luminance(blend(fg,bg)), b=luminance(bg);
    const ratio=(Math.max(a,b)+.05)/(Math.min(a,b)+.05);
    const px=parseFloat(st.fontSize)*(svg?Math.hypot(el.getScreenCTM()?.a||0,el.getScreenCTM()?.b||0):1);
    const req=px>=24 || px>=56/3 && parseFloat(st.fontWeight)>=700?3:4.5;
    if (ratio<req) {
      const key=[label,fg,bg,req].join('|');
      if (seen.has(key)) continue;
      seen.add(key);
      if (contrastFails.length<25) contrastFails.push({txt:txt.slice(0,26),element:label,ratio:+ratio.toFixed(3),req,fg,bg:bg.map(Math.round)});
    }
  }
  for (const el of all('svg,svg *')) {
    for (const val of [el.getAttribute('fill'),el.getAttribute('stroke'),el.style.fill,el.style.stroke,el.style.stopColor]) {
      if (!val) continue;
      if (/^(?:#|rgba?\(|hsla?\()/i.test(val.trim())) issues.add('SVG 存在固定色值');
      const name=val.match(/var\(\s*(--[\w-]+)\s*\)/)?.[1];
      if (name && !getComputedStyle(el).getPropertyValue(name)) issues.add('SVG 未定义颜色 '+name);
    }
    if (el.localName==='svg' && /(?:fill|stroke|stop-color)\s*:\s*(?:#|rgb|hsl)/i.test(el.outerHTML)) issues.add('SVG 内联样式固定色值');
  }
  const ids=new Set();
  for(const el of all('[id]')) {
    if (ids.has(el.id)) issues.add('重复 id '+el.id);
    ids.add(el.id);
  }
  for(const a of all('nav a[href^="#"]')) if(a.hash && !document.getElementById(decodeURIComponent(a.hash.slice(1))))
    issues.add('无目标导航 '+a.hash);
  const charts=[];
  for (const figure of all('figure[data-component]')) {
    const kind=figure.dataset.component;
    if (!['bars','hourly','scatter'].includes(kind)) continue;
    const plot=figure.querySelector('svg[data-rows]');
    try {
      const rows=JSON.parse(plot.dataset.rows);
      const labels=plot.dataset.labels.split('|');
      const min={bars:3,hourly:5,scatter:7}[kind];
      if (labels.length<min || labels.some(t=>!t.trim()) || kind==='bars' && rows.some(r=>typeof r[0]!=='string'||!r[0].trim()))
        throw Error('缺少图形标签');
      const data=rows.map(row=>kind==='bars'?row.slice(1):row);
      if (!data.length || !data.every(row=>row.length===4 && row.every(v=>Number.isSafeInteger(v)&&v>=0) &&
        (kind==='scatter' ? row[0]>0 && row.slice(1).every(v=>v<=row[0]) :
          row[1]>0 && row[3]>0 && row[0]<=row[1] && row[2]<=row[3]))) throw Error('原始计数无效');
      const totals=(r,i)=>r.reduce((sum,row)=>sum+row[i],0);
      const pair=r=>[totals(r,0)+totals(r,2),totals(r,1)+totals(r,3)];
      let counts,marks;
      if (kind==='bars') {
        counts=[0,1,2,3].map(i=>totals(data,i));
        marks=plot.querySelectorAll('rect').length/2;
      } else if (kind==='scatter') {
        const cuts=JSON.parse(plot.dataset.cut);
        if (cuts.length!==2 || !cuts.every(n=>Number.isFinite(n)&&n>=0&&n<=1)) throw Error('分界无效');
        counts=[0,1,3].map(i=>totals(data,i));
        marks=plot.querySelectorAll('circle').length;
      } else {
        const cut=Number(plot.dataset.cut);
        if (!Number.isInteger(cut)||cut<1||cut>=data.length) throw Error('时间分界无效');
        counts=pair(data.slice(0,cut)).concat(pair(data.slice(cut)));
        marks=plot.querySelectorAll('circle').length/2;
      }
      if (marks!==data.length || /NaN|Infinity/.test(plot.innerHTML)) throw Error('标记与底表不一致');
      const expected=figure.dataset.totals;
      if (!expected) review.add(kind+' 未绑定核对总数');
      else if (counts.join(',')!==expected.replace(/\s/g,'')) throw Error('底表合计与声明不一致');
      charts.push({kind,rows:data.length,counts});
    } catch(e) { issues.add(kind+' 复核失败 '+e.message); }
  }
  const entries=all('[data-rate],[data-pp],[data-metric]').map(e=>({
    rate:e.dataset.rate,pp:e.dataset.pp,key:e.dataset.metric,text:e.textContent.trim()
  }));
  if (document.querySelector('q,blockquote,[data-quote]')) review.add('核查引语来源、语境与脱敏');
  for (const grid of all('.dm-grid[data-counts]')) {
    if (grid.children.length!==200) issues.add('点阵未完整绘制');
  }
  const copy=document.body.cloneNode(true);
  for (const el of all('script,style,pre,code,template,noscript,q,blockquote,[data-quote]',copy)) el.remove();
  for (const el of all('p,li,h1,h2,h3,h4,div,section,td,th,figcaption,button,small,br,text',copy)) el.append('\n');
  return {height:root.scrollHeight,scrollWidth:sw,clientWidth:cw,overflow:sw>cw,offenders,contrastFails,svgIssues,
    zeroBoxes:zeroBoxes.slice(0,10),theme:root.dataset.theme||'single',issues:[...issues],review:[...review],
    charts,entries,text:copy.textContent,visible:document.body.innerText.trim().length};
}
