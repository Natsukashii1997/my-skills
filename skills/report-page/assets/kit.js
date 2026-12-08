/* 报告长页组件库 · 脚本（report-page kit）
   用法：<figure class="fig" data-viz="组件名"><script type="application/json">{…数据…}</script><figcaption class="cap">…</figcaption></figure>
   页面加载后按 data-viz 找到渲染器，把数据画成图，插在图注前面。数据写错时在原位显示红框，不会整页空白。
   组件清单和每种数据的字段见 references/components.md。 */
(() => {
'use strict';
const RK = window.RK = window.RK || {};
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const TONES = ['acc','acc2','risk','cat','mute'];
const tone = t => 't-' + (TONES.includes(t) ? t : 'acc');
const P = d => `<path d="${d}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>`;
const ICON = {
  chat: P('M4 5h16v11H9l-4 4v-4H4z'), user: '<circle cx="12" cy="8" r="4" fill="none" stroke="currentColor" stroke-width="1.8"/>' + P('M4 20c1.5-4 4.5-6 8-6s6.5 2 8 6'),
  cal: '<rect x="4" y="5" width="16" height="15" rx="2" fill="none" stroke="currentColor" stroke-width="1.8"/>' + P('M4 10h16M9 3v4M15 3v4'),
  grid: P('M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z'), search: '<circle cx="11" cy="11" r="6" fill="none" stroke="currentColor" stroke-width="1.8"/>' + P('M16 16l4 4'),
  bell: P('M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20h4'), edit: P('M5 19l1-4 9.5-9.5 3 3L9 18zM13.5 7.5l3 3'),
  tag: P('M4 4h8l8 8-8 8-8-8z') + '<circle cx="8.5" cy="8.5" r="1.6" fill="currentColor"/>', next: P('M9 6l6 6-6 6'),
  play: '<path d="M8 5l11 7-11 7z" fill="currentColor"/>', pause: '<path d="M7 5h4v14H7zM13 5h4v14h-4z" fill="currentColor"/>',
  redo: P('M5.5 13a6.5 6.5 0 1 0 1.8-5.6M6 3.5V8h4.5'), diamond: '<path d="M12 3l9 9-9 9-9-9z" fill="currentColor"/>',
  arr: P('M2 12h18M16 8l4 4-4 4')
};
const icon = (n, cls = 'ic') => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICON[n] || ''}</svg>`;
const pct = (v, of) => (v / of * 100).toFixed(3) + '%';
const onceVisible = (el, fn, th = .4) => { if (reduce) return; const io = new IntersectionObserver(es => { if (es[0].isIntersecting) { io.disconnect(); fn(); } }, {threshold: th}); io.observe(el); };
const need = (s, keys) => keys.forEach(k => { if (s[k] == null) throw new Error(`缺少字段 ${k}`); });

/* ---------- 份额格：一格代表固定数量，按份额上色 ---------- */
RK.units = (h, s) => {
  need(s, ['total', 'parts']);
  const per = s.per || 1, n = s.cells || Math.ceil(s.total / per);
  let cells = '', used = 0;
  s.parts.forEach((p, i) => { const c = i === s.parts.length - 1 ? n - used : Math.round(n * p.share); used += c; cells += `<i class="${tone(p.tone)}${p.hollow ? ' hollow' : ''}"></i>`.repeat(Math.max(0, c)); });
  h.innerHTML = (s.title ? `<div class="fh"><b>${esc(s.title)}</b>${s.unitNote ? `<span>${esc(s.unitNote)}</span>` : ''}</div>` : '') +
    `<div class="units"><div class="u-grid" style="--cols:${s.cols || 35}" role="img" aria-label="${esc(s.aria || s.title || '')}">${cells}</div>` +
    `<div class="u-legend">${s.parts.map(p => `<div class="u-part ${tone(p.tone)}"><b>${esc(p.big)}</b><span>${esc(p.label)}</span>${p.sub ? `<small>${esc(p.sub)}</small>` : ''}</div>`).join('')}</div></div>`;
};

/* ---------- 对象关系图：按网格自动排位、自动走线，点一个对象看它连着谁 ---------- */
RK.graph = (h, s) => {
  need(s, ['nodes', 'edges']);
  const W = s.w || 1100, Ht = s.h || 540, cols = s.cols || 3, rows = s.rows || 3, cw = W / cols, ch = Ht / rows;
  const N = {};
  s.nodes.forEach(n => {
    const w = n.w || (n.kind === 'core' ? (s.coreW || 280) : (s.nodeW || 236));
    const hh = 34 + (n.fields || []).length * 21 + (n.warn ? 21 : 0) + 8;
    const cx = cw * (n.col + .5), cy = ch * (n.row + .5);
    N[n.id] = {...n, w, h: hh, cx, cy, l: cx - w / 2, r: cx + w / 2, t: cy - hh / 2, b: cy + hh / 2};
  });
  const E = s.edges.map((e, i) => {
    const A = N[e.from], B = N[e.to]; if (!A || !B) throw new Error(`连线 ${e.from} → ${e.to} 找不到对象`);
    const dx = B.cx - A.cx, dy = B.cy - A.cy, horiz = Math.abs(dx) > 2;
    return {...e, i, A, B, dx, dy, horiz, sa: horiz ? (dx > 0 ? 'r' : 'l') : (dy > 0 ? 'b' : 't'), sb: horiz ? (dx > 0 ? 'l' : 'r') : (dy > 0 ? 't' : 'b')};
  });
  const ports = {};
  E.forEach(e => { [[e.A, e.sa, e.B], [e.B, e.sb, e.A]].forEach(([n, side, o], k) => { (ports[n.id + side] = ports[n.id + side] || []).push({e, k, o}); }); });
  Object.values(ports).forEach(list => {
    const vert = ['l', 'r'].includes(list[0].k ? list[0].e.sb : list[0].e.sa);
    list.sort((p, q) => vert ? p.o.cy - q.o.cy : p.o.cx - q.o.cx);
    list.forEach((p, j) => { const off = (j - (list.length - 1) / 2) * 24; p.e[p.k ? 'pb' : 'pa'] = off; });
  });
  const at = (n, side, off) => side === 'l' ? [n.l, n.cy + off] : side === 'r' ? [n.r, n.cy + off] : side === 't' ? [n.cx + off, n.t] : [n.cx + off, n.b];
  const edges = E.map(e => {
    const [x1, y1] = at(e.A, e.sa, e.pa || 0), [x2, y2] = at(e.B, e.sb, e.pb || 0);
    let d, lx, ly, anchor;
    if (e.horiz) {
      const mx = (x1 + x2) / 2;
      d = Math.abs(y1 - y2) < 1 ? `M${x1} ${y1}H${x2}` : `M${x1} ${y1}H${mx}V${y2}H${x2}`;
      if (Math.abs(y1 - y2) < 1) { lx = mx; ly = y1 - 8; anchor = 'middle'; } else { lx = mx + (e.dx > 0 ? 8 : -8); ly = (y1 + y2) / 2 + 4; anchor = e.dx > 0 ? 'start' : 'end'; }
    } else {
      const my = (y1 + y2) / 2;
      d = Math.abs(x1 - x2) < 1 ? `M${x1} ${y1}V${y2}` : `M${x1} ${y1}V${my}H${x2}V${y2}`;
      lx = x1 + 10; ly = my + 4; anchor = 'start';
    }
    return `<path class="ed" data-e="${e.i}" d="${d}"/><text class="el" data-e="${e.i}" x="${lx}" y="${ly}" text-anchor="${anchor}">${esc(e.label || '')}</text>`;
  }).join('');
  const nodes = Object.values(N).map(n => `<g class="nd k-${esc(n.kind || 'biz')}" data-id="${esc(n.id)}" tabindex="0" role="button" aria-label="${esc(n.title)}"><rect x="${n.l}" y="${n.t}" width="${n.w}" height="${n.h}" rx="8"/><text class="nt" x="${n.l + 16}" y="${n.t + 28}">${esc(n.title)}</text>${(n.fields || []).map((f, j) => `<text class="nf" x="${n.l + 16}" y="${n.t + 52 + j * 21}">${esc(f)}</text>`).join('')}${n.warn ? `<text class="nw" x="${n.l + 16}" y="${n.t + 52 + (n.fields || []).length * 21}">${esc(n.warn)}</text>` : ''}</g>`).join('');
  const lg = (s.legend || []).map(x => `<span><i class="k-${esc(x.kind)}"></i>${esc(x.label)}</span>`).join('');
  h.innerHTML = `<div class="gr"><div class="tw"><svg viewBox="0 0 ${W} ${Ht}" role="img" aria-label="${esc(s.aria || '')}">${edges}${nodes}</svg></div>${lg ? `<div class="lg" style="margin-top:14px">${lg}</div>` : ''}<p class="gr-info" aria-live="polite">${esc(s.hint || '点一个对象，看它和谁有关系。')}</p></div>`;
  const gr = h.querySelector('.gr'), info = h.querySelector('.gr-info');
  let pinned = null;
  const show = id => {
    gr.querySelectorAll('.hl,.on').forEach(x => x.classList.remove('hl', 'on'));
    if (!id) { gr.classList.remove('focus'); info.textContent = s.hint || '点一个对象，看它和谁有关系。'; return; }
    gr.classList.add('focus');
    const n = N[id], rel = E.filter(e => e.from === id || e.to === id);
    gr.querySelector(`.nd[data-id="${CSS.escape(id)}"]`).classList.add('hl', 'on');
    rel.forEach(e => { gr.querySelectorAll(`[data-e="${e.i}"]`).forEach(x => x.classList.add('hl')); const o = e.from === id ? e.to : e.from; gr.querySelector(`.nd[data-id="${CSS.escape(o)}"]`).classList.add('hl'); });
    info.innerHTML = `<b>${esc(n.title)}</b>：${esc((n.fields || []).join(' · '))}${n.note ? `。${esc(n.note)}` : ''}${rel.length ? `<br>连着：${rel.map(e => esc(N[e.from === id ? e.to : e.from].title.split(' ')[0] + '（' + e.label + '）')).join('、')}` : ''}`;
  };
  gr.querySelectorAll('.nd').forEach(g => {
    const id = g.dataset.id;
    g.addEventListener('pointerenter', () => { if (!pinned) show(id); });
    g.addEventListener('focus', () => show(id));
    g.addEventListener('click', () => { pinned = pinned === id ? null : id; show(pinned || id); });
    g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); g.dispatchEvent(new Event('click')); } });
  });
  gr.querySelector('svg').addEventListener('pointerleave', () => { if (!pinned) show(null); });
};

/* ---------- 状态机：主线 + 掉出主线的分支，每个状态标出冒出哪类待办 ---------- */
RK.states = (h, s) => {
  need(s, ['main']);
  const arr = `<svg class="sa" viewBox="0 0 24 24" aria-hidden="true">${ICON.arr}</svg>`;
  const st = ([l, t]) => `<span class="st"><span>${esc(l)}</span><small>${esc(t || '')}</small></span>`;
  h.innerHTML = (s.title ? `<h3 class="h3">${esc(s.title)}</h3>` : '') +
    `<ol class="states">${s.main.map((x, i) => `<li>${i ? arr : ''}${st(x)}</li>`).join('')}</ol>` +
    (s.branch ? `<ol class="states off"><li class="lbl">${esc(s.branch.lead)}</li>${s.branch.items.map(x => `<li>${arr}${st(x)}</li>`).join('')}</ol>` : '');
};

/* ---------- 链路 + 逐步演示：一个真实例子从数据走到动作，再写回 ---------- */
RK.flow = (h, s) => {
  need(s, ['columns', 'steps']);
  const n = s.columns.length, tpl = s.colWidths || `repeat(${n - 1},minmax(0,1fr)) minmax(0,1.2fr)`;
  const human = new Set(s.steps.filter(x => x.actor === 'human').flatMap(x => x.on));
  const colHtml = (c, ci) => {
    const body = c.card ? `<div class="fl-card" data-id="${esc(c.card.id || 'card')}"><div class="hd">${c.card.pp ? `<span class="pp ${esc(c.card.pp.toLowerCase())}">${esc(c.card.pp)}</span>` : ''}<span>${esc(c.card.head)}</span></div><b>${esc(c.card.who)}</b>${c.card.quote ? `<q>“${esc(c.card.quote)}”</q>` : ''}${(c.card.notes || []).map(x => `<small>${esc(x)}</small>`).join('')}</div>`
      : `<ul>${c.nodes.map(x => `<li class="fn${human.has(x.id) ? ' human' : ''}" data-id="${esc(x.id || '')}">${x.code ? `<code>${esc(x.label)}</code>` : `<b>${esc(x.label)}</b>`}${x.sub ? `<small>${esc(x.sub)}</small>` : ''}</li>`).join('')}</ul>`;
    return `<div class="fl-col${ci < n - 1 ? ' arrow' : ''}"><p class="h5">${esc(c.title)}</p>${body}</div>`;
  };
  const N = s.steps.length;
  h.innerHTML = `<div class="fl"><div class="fl-ctl"><button class="btn pri" type="button" data-a="play">${icon('play')}<span>播放</span></button><button class="btn" type="button" data-a="replay">${icon('redo')}重播</button><button class="btn" type="button" data-a="next">下一步${icon('next')}</button><span class="pg"></span></div>
    <div class="fl-grid" style="grid-template-columns:${tpl}">${s.columns.map(colHtml).join('')}${s.loop ? `<div class="fl-loop" data-id="loop" style="grid-column:2/-1"><span>${esc(s.loop)}</span></div>` : ''}</div>
    <div class="fl-steps" aria-live="polite"><p data-s="0">${esc(s.intro || '点“播放”逐步看，或按“下一步”。')}</p>${s.steps.map((x, i) => `<p data-s="${i + 1}"${x.actor === 'human' ? ' class="human"' : ''}><b>${esc(x.title || '')}</b>${esc(x.text)}</p>`).join('')}</div></div>`;
  const marks = [...h.querySelectorAll('[data-id]')], texts = [...h.querySelectorAll('.fl-steps p')], pg = h.querySelector('.pg'), pb = h.querySelector('[data-a=play]');
  let cur = N, timer = null;
  const show = k => {
    cur = k; const lit = new Set(s.steps.slice(0, k).flatMap(x => x.on));
    marks.forEach(m => m.classList.toggle('on', lit.has(m.dataset.id)));
    texts.forEach(t => t.classList.toggle('on', +t.dataset.s === k));
    pg.textContent = `第 ${k} / ${N} 步`;
  };
  const setBtn = on => { pb.querySelector('svg').innerHTML = ICON[on ? 'pause' : 'play']; pb.querySelector('span').textContent = on ? '暂停' : '播放'; };
  const stop = () => { clearInterval(timer); timer = null; setBtn(false); };
  const play = () => { if (cur >= N) show(0); setBtn(true); timer = setInterval(() => { show(cur + 1); if (cur >= N) stop(); }, s.interval || 2000); };
  h.addEventListener('click', e => {
    const b = e.target.closest('[data-a]'); if (!b) return;
    if (b.dataset.a === 'play') timer ? stop() : play();
    if (b.dataset.a === 'replay') { stop(); show(0); play(); }
    if (b.dataset.a === 'next') { stop(); show(cur >= N ? 0 : cur + 1); }
  });
  show(N);
};

/* ---------- 两组差多少倍：中轴两侧，条越长差得越多；落在对方区间内的标“差不多” ---------- */
RK.compare = (h, s) => {
  need(s, ['a', 'b', 'metrics']);
  const MAX = s.max || 8, L = Math.log2(MAX), A = s.a, B = s.b;
  const pos = k => (Math.log2(k) / L * 50);
  const rows = s.metrics.map(m => {
    const [lo, hi] = Array.isArray(m.b) ? m.b : [m.b, m.b], mid = (lo + hi) / 2, r = m.a / mid;
    return {...m, lo, hi, r, lr: Math.log2(r), even: m.a >= lo && m.a <= hi};
  }).sort((x, y) => (y.even ? 0 : y.lr) - (x.even ? 0 : x.lr));
  const fa = (v, m) => `${v}${m.suffix || ''}`, f = (v, m) => `${m.dp != null ? Number(v).toFixed(m.dp) : v}${m.suffix || ''}`; // dp 只管区间的小数位，单个值照原样
  const ticks = [2, 4, 8].filter(k => k <= MAX);
  const grid = ticks.flatMap(k => [50 - pos(k), 50 + pos(k)]).map(x => `<i style="position:absolute;top:0;bottom:0;left:${x}%;border-left:1px dashed var(--line)"></i>`).join('');
  const row = m => {
    let bar;
    if (m.even) bar = `<span class="cp-even">${esc(m.evenText || `在${B.name}区间内`)}</span>`;
    else {
      const w = Math.min(Math.abs(m.lr) / L, 1) * 50, left = m.lr > 0, k = left ? m.r : 1 / m.r;
      const t = left ? A.tone : B.tone, who = left ? A.name : B.name;
      const lab = `${esc(who)} ×${k.toFixed(1)}`;
      // 条够长就把字放进条里（字的底色就是条本身），不够长放在条外
      bar = w > 30 ? `<span class="cp-bar ${left ? 'l' : 'r'} ${tone(t)}" style="width:${w}%"><span class="cp-in">${lab}</span></span>`
        : `<span class="cp-bar ${left ? 'l' : 'r'} ${tone(t)}" style="width:${w}%"></span><span class="cp-lab ${tone(t)}" style="${left ? `right:calc(50% + ${w}% + 8px)` : `left:calc(50% + ${w}% + 8px)`}">${lab}</span>`;
    }
    return `<div class="cp-row"><div class="nm">${esc(m.name)}<small>${esc(m.unit || '')}${m.note ? ` · ${esc(m.note)}` : ''}</small></div><div class="cp-trk">${grid}${bar}</div><div class="cp-vals"><b>${esc(A.name)} ${esc(fa(m.a, m))}</b><br><i>${esc(B.name)} ${esc(m.lo === m.hi ? f(m.lo, m) : `${f(m.lo, m)}–${f(m.hi, m)}`)}</i></div></div>`;
  };
  const scale = [...ticks.slice().reverse().map(k => [50 - pos(k), `×${k}`]), [50, '一样'], ...ticks.map(k => [50 + pos(k), `×${k}`])].map(([x, t]) => `<span style="left:${x}%">${t}</span>`).join('');
  h.innerHTML = `<div class="lg" style="margin-bottom:14px"><span class="${tone(A.tone)}"><i></i>${esc(A.name)}（${esc(A.n || '')}）</span><span class="${tone(B.tone)}"><i></i>${esc(B.name)}（${esc(B.n || '')}）</span>${s.legendNote ? `<span>${esc(s.legendNote)}</span>` : ''}</div>
    <div class="cp-head"><span>指标</span><div class="cp-axis"><span>← ${esc(A.name)}更高</span><span>${esc(B.name)}更高 →</span></div><span>两组的值</span></div>${rows.map(row).join('')}
    <div class="cp-scale"><span></span><div>${scale}</div><span></span></div>`;
};

/* ---------- 分期泳道：列是分期（宽度按工期），行是工作类别，最后一行是每期的验收线 ---------- */
RK.roadmap = (h, s) => {
  need(s, ['phases', 'lanes', 'items']);
  const ph = s.phases, total = ph.reduce((t, p) => t + p.weeks, 0);
  const tpl = `9em ${ph.map(p => `minmax(0,${p.weeks}fr)`).join(' ')}`;
  let acc = 0; const marks = [[0, `第 0 ${s.unit || '周'}`]];
  ph.forEach((p, i) => { acc += p.weeks; marks.push([acc, i === ph.length - 1 && p.open ? '持续' : String(acc)]); });
  const cell = (c, cls, html) => `<div class="${cls}" data-c="${c}">${html}</div>`;
  let g = `<div class="rm-lane"></div><div class="rm-wk" style="grid-column:2/-1">${marks.map(([w, t], i) => `<span style="left:${pct(w, total)};${i === marks.length - 1 ? 'transform:translateX(-100%)' : i === 0 ? 'transform:none' : ''}">${esc(t)}</span>`).join('')}</div>`;
  g += `<div class="rm-lane">${esc(s.phaseLabel || '分期')}</div>` + ph.map((p, i) => cell(i, 'rm-ph' + (p.open ? ' rm-open' : ''), `<b>${esc(p.id)}</b><span>${esc(p.name)}</span><small>${esc(p.span || '')}</small>`)).join('');
  s.lanes.forEach(l => {
    const ln = typeof l === 'string' ? l : l.name;
    g += `<div class="rm-lane">${esc(ln)}</div>` + ph.map((p, i) => cell(i, p.open ? 'rm-open' : '', s.items.filter(it => it.phase === p.id && it.lane === ln).map(it => `<span class="rm-it${it.pre ? ' pre' : ''}">${esc(it.label)}</span>`).join(''))).join('');
  });
  g += `<div class="rm-lane">${esc(s.gateLabel || '验收线')}</div>` + ph.map((p, i) => cell(i, 'rm-gate', `<b><svg viewBox="0 0 24 24" aria-hidden="true">${ICON.diamond}</svg>${esc(p.id)} 验收</b><p>${esc(p.gate || '')}</p>`)).join('');
  h.innerHTML = `<div class="rm-wrap"><div class="rm-grid" style="grid-template-columns:${tpl}">${g}</div></div>${s.legend ? `<p class="cap" style="margin-top:10px">${esc(s.legend)}</p>` : ''}`;
  const cells = [...h.querySelectorAll('[data-c]')];
  cells.forEach(c => { c.addEventListener('pointerenter', () => cells.forEach(x => x.classList.toggle('hov', x.dataset.c === c.dataset.c))); });
  h.querySelector('.rm-grid').addEventListener('pointerleave', () => cells.forEach(x => x.classList.remove('hov')));
};

/* ---------- 能力评分表：每项能力的期次、数据代价、能不能验收、主要风险，可按期筛 ---------- */
RK.scorecard = (h, s) => {
  need(s, ['rows']);
  const C = Object.assign({name: '能力', phase: '哪一期', cost: '数据代价', verify: '能拿现有数据验收吗', risk: '主要风险'}, s.cols || {});
  const LV = ['', '低', '中', '高'];
  const VF = {yes: ['能', '<circle cx="12" cy="12" r="7" fill="var(--acc)"/>'], part: ['部分', '<circle cx="12" cy="12" r="6.2" fill="none" stroke="var(--acc2)" stroke-width="1.6"/><path d="M12 5.8a6.2 6.2 0 0 1 0 12.4z" fill="var(--acc2)"/>'], no: ['不能', '<circle cx="12" cy="12" r="6.2" fill="none" stroke="var(--line3)" stroke-width="1.6"/>']};
  const phases = [...new Set(s.rows.map(r => r.phase))];
  const row = r => { const v = VF[r.verify] || VF.no; return `<div class="sc-row" data-p="${esc(r.phase)}"><div class="nm"><b>${esc(r.name)}</b><small>${esc(r.objects || '')}</small></div><div><span class="chip">${esc(r.phase)}</span></div><div><span class="sc-lv">${LV[r.cost] || ''}</span><div class="sc-meter" aria-hidden="true">${[1, 2, 3].map(k => `<i class="${k <= r.cost ? 'on' : ''}"></i>`).join('')}</div><span class="ex">${esc(r.costNote || '')}</span></div><div><span class="sc-v"><svg viewBox="0 0 24 24" aria-hidden="true">${v[1]}</svg>${v[0]}</span><span class="ex">${esc(r.verifyNote || '')}</span></div><div class="rk">${esc(r.risk || '')}</div></div>`; };
  h.innerHTML = `<div class="sc-f" role="group" aria-label="按期筛选"><button class="btn" type="button" aria-pressed="true" data-f="">全部</button>${phases.map(p => `<button class="btn" type="button" aria-pressed="false" data-f="${esc(p)}">${esc(p)}</button>`).join('')}</div>
    <div class="sc-head"><span>${esc(C.name)}</span><span>${esc(C.phase)}</span><span>${esc(C.cost)}</span><span>${esc(C.verify)}</span><span>${esc(C.risk)}</span></div>${s.rows.map(row).join('')}`;
  h.querySelector('.sc-f').addEventListener('click', e => {
    const b = e.target.closest('[data-f]'); if (!b) return;
    h.querySelectorAll('[data-f]').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
    h.querySelectorAll('.sc-row').forEach(r => r.classList.toggle('hide', !!b.dataset.f && r.dataset.p !== b.dataset.f));
  });
};

/* ---------- 横条：同一口径下几类东西的大小，右边可挂一个“对应到哪里” ---------- */
RK.bars = (h, s) => {
  need(s, ['items']);
  const mx = s.max || Math.max(...s.items.map(i => i.value));
  h.innerHTML = (s.title ? `<div class="fh"><b>${esc(s.title)}</b>${s.unitNote ? `<span>${esc(s.unitNote)}</span>` : ''}</div>` : '') +
    s.items.map(i => `<div class="br-row ${tone(i.tone)}"><div class="lb">${esc(i.label)}${i.sub ? `<small>${esc(i.sub)}</small>` : ''}</div><div class="br-trk"><i style="width:${pct(i.value, mx)}"></i></div><div class="v">${esc(i.value)}${esc(s.unit || '')}</div><div class="tag">${i.tag ? '→ ' + esc(i.tag) : ''}</div></div>`).join('');
};

/* ---------- 数据图共用：刻度取整、数字格式、图头（标题 + 图例） ---------- */
const niceStep = x => { const p = 10 ** Math.floor(Math.log10(x)), f = x / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p; };
const fmtN = (v, dp) => dp == null ? String(v) : Number(v).toFixed(dp);
const figHead = (s, legend = '') => s.title || s.unitNote || legend ? `<div class="fh">${s.title ? `<b>${esc(s.title)}</b>` : ''}${s.unitNote ? `<span>${esc(s.unitNote)}</span>` : ''}${legend ? `<span class="lg">${legend}</span>` : ''}</div>` : '';

/* ---------- 折线 / 面积 / 柱：一条横轴（时段、日期）上一到几组数怎么变；悬停或方向键看每一格的值 ---------- */
RK.line = (h, s) => {
  need(s, ['x', 'series']);
  const X = s.x, n = X.length, S = s.series, unit = s.unit || '';
  S.forEach((se, i) => { if (!Array.isArray(se.values) || se.values.length !== n) throw new Error(`series[${i}].values 要和 x 一样长（${n} 个）`); });
  const top = s.max || (v => { const st = niceStep(v / 4); return Math.ceil(v / st) * st; })(Math.max(...S.flatMap(se => se.values))), step = s.step || niceStep(top / 4);
  const W = 1000, HH = 300, xp = i => (i + .5) / n * W, yp = v => HH - v / top * HH;
  const cols = S.filter(se => se.type === 'col'), bw = W / n * .72, cw = bw / Math.max(1, cols.length);
  const svg = S.map(se => {
    const t = tone(se.tone);
    if (se.type === 'col') { const j = cols.indexOf(se); return se.values.map((v, i) => `<rect class="lc-col ${t}" x="${(xp(i) - bw / 2 + j * cw).toFixed(2)}" y="${yp(v).toFixed(2)}" width="${Math.max(1, cw - 2).toFixed(2)}" height="${(HH - yp(v)).toFixed(2)}"/>`).join(''); }
    const pts = se.values.map((v, i) => `${xp(i).toFixed(2)},${yp(v).toFixed(2)}`);
    return (se.type === 'area' ? `<path class="lc-area ${t}" d="M${xp(0).toFixed(2)},${HH}L${pts.join('L')}L${xp(n - 1).toFixed(2)},${HH}Z"/>` : '') + `<path class="lc-ln ${t}${se.dash ? ' dash' : ''}" d="M${pts.join('L')}"/>`;
  }).join('');
  let grid = ''; for (let v = 0; v <= top + 1e-9; v += step) grid += `<i class="lc-g" style="bottom:${(v / top * 100).toFixed(2)}%"><span>${+v.toFixed(4)}${esc(unit)}</span></i>`;
  const every = s.xEvery || Math.ceil(n / 12);
  const xl = X.map((x, i) => i % every ? '' : `<span style="left:${((i + .5) / n * 100).toFixed(2)}%">${esc(x)}</span>`).join('');
  const bands = (s.bands || []).map(b => `<div class="lc-band" style="left:${(b.from / n * 100).toFixed(2)}%;width:${((b.to - b.from) / n * 100).toFixed(2)}%"><span>${esc(b.label || '')}</span></div>`).join('');
  const marks = (s.marks || []).map(mk => { const se = S[mk.s || 0], v = se.values[mk.i]; return `<span class="lc-mk ${tone(se.tone)}${mk.side ? ' ' + esc(mk.side) : ''}" style="left:${((mk.i + .5) / n * 100).toFixed(2)}%;bottom:${(v / top * 100).toFixed(2)}%"><b>${esc(mk.text ?? fmtN(v, s.dp) + unit)}</b></span>`; }).join('');
  const lg = S.map(se => `<span class="${tone(se.tone)}"><i class="lc-sw${se.dash ? ' dash' : ''}${se.type === 'col' ? ' col' : ''}"></i>${esc(se.name)}</span>`).join('');
  const hint = s.hint || '把鼠标放到图上，或点一下图再按左右方向键，看每一格的值。';
  h.innerHTML = figHead(s, S.length > 1 || s.legend ? lg : '') + `<div class="lc"><div class="lc-plot" tabindex="0" role="img" aria-label="${esc(s.aria || s.title || '')}">${grid}${bands}<svg viewBox="0 0 ${W} ${HH}" preserveAspectRatio="none" aria-hidden="true">${svg}</svg>${marks}<i class="lc-x" hidden></i>${S.map(se => `<i class="lc-dot ${tone(se.tone)}" hidden></i>`).join('')}</div><div class="lc-xa" aria-hidden="true">${xl}</div><p class="lc-read" aria-live="polite">${esc(hint)}</p></div>`;
  const plot = h.querySelector('.lc-plot'), gx = h.querySelector('.lc-x'), dots = [...h.querySelectorAll('.lc-dot')], rd = h.querySelector('.lc-read');
  let cur = -1;
  const show = i => {
    cur = i; const on = i >= 0; gx.hidden = !on; dots.forEach(d => { d.hidden = !on; }); plot.classList.toggle('hov', on);
    if (!on) { rd.textContent = hint; return; }
    const x = ((i + .5) / n * 100).toFixed(2) + '%'; gx.style.left = x;
    dots.forEach((d, k) => { d.style.left = x; d.style.bottom = (S[k].values[i] / top * 100).toFixed(2) + '%'; });
    rd.innerHTML = `<b>${esc(X[i])}${esc(s.xUnit || '')}</b>` + S.map(se => `<span class="${tone(se.tone)}"><i class="lc-sw${se.dash ? ' dash' : ''}${se.type === 'col' ? ' col' : ''}"></i>${esc(se.name)} <em>${esc(fmtN(se.values[i], s.dp))}${esc(unit)}</em></span>`).join('');
  };
  plot.addEventListener('pointermove', e => { const r = plot.getBoundingClientRect(); show(Math.max(0, Math.min(n - 1, Math.floor((e.clientX - r.left) / r.width * n)))); });
  plot.addEventListener('pointerleave', () => { if (document.activeElement !== plot) show(-1); });
  plot.addEventListener('blur', () => show(-1));
  plot.addEventListener('keydown', e => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { e.preventDefault(); show(cur < 0 ? 0 : Math.max(0, Math.min(n - 1, cur + (e.key === 'ArrowRight' ? 1 : -1)))); }
    else if (e.key === 'Escape') show(-1);
  });
};

/* ---------- 环形：一个整体分成几份（≤5 份）；几个整体并排比构成。同一种颜色的份按顺序自动由深到浅 ---------- */
RK.donut = (h, s) => {
  need(s, ['groups']);
  const dp = s.dp ?? 1, AL = [78, 58, 42, 30, 20], R = 40, CIR = 2 * Math.PI * R;
  const ring = (g, gi) => {
    if (!Array.isArray(g.parts) || !g.parts.length) throw new Error(`groups[${gi}] 缺 parts`);
    if (g.parts.length > 5) throw new Error('环形图最多 5 份；份数多用横条 bars');
    const tot = g.parts.reduce((t, p) => t + p.value, 0), seen = {};
    let off = 0;
    const P = g.parts.map((p, j) => {
      const tn = TONES.includes(p.tone) ? p.tone : 'cat', a = AL[Math.min(4, seen[tn] = (seen[tn] ?? -1) + 1)], L = tot ? p.value / tot * CIR : 0, gap = L > 3 ? 1.4 : 0;
      const seg = L ? `<circle class="dnt-s ${tone(tn)}" data-j="${j}" r="${R}" cx="50" cy="50" style="--a:${a}%" stroke-dasharray="${(L - gap).toFixed(3)} ${(CIR - L + gap).toFixed(3)}" stroke-dashoffset="${(-off).toFixed(3)}"/>` : '';
      off += L; return {p, j, a, tn, seg, pc: tot ? p.value / tot * 100 : 0};
    });
    return `<div class="dnt-g"><p class="dnt-t"><b>${esc(g.name || '')}</b>${g.sub ? `<span>${esc(g.sub)}</span>` : ''}</p><div class="dnt-b">
      <div class="dnt-r"><svg viewBox="0 0 100 100" role="img" aria-label="${esc(`${g.name || ''}：${P.map(x => `${x.p.label} ${x.pc.toFixed(dp)}%`).join('，')}`)}"><circle class="dnt-bg" r="${R}" cx="50" cy="50"/><g transform="rotate(-90 50 50)">${P.map(x => x.seg).join('')}</g></svg><div class="dnt-c"><b>${esc(g.center ?? tot.toLocaleString('zh-CN'))}</b><span>${esc(g.centerLabel ?? s.unit ?? '')}</span></div></div>
      <ul class="dnt-l">${P.map(x => `<li class="${tone(x.tn)}" data-j="${x.j}" tabindex="0" style="--a:${x.a}%"><i></i><span>${esc(x.p.label)}</span><b>${x.pc.toFixed(dp)}%</b></li>`).join('')}</ul></div></div>`;
  };
  h.innerHTML = figHead(s) + `<div class="dnt">${s.groups.map(ring).join('')}</div>`;
  h.querySelectorAll('.dnt-g').forEach(g => {
    const hl = j => g.querySelectorAll('[data-j]').forEach(x => x.classList.toggle('dim', j != null && x.dataset.j !== j));
    g.addEventListener('pointerover', e => { const t = e.target.closest('[data-j]'); hl(t ? t.dataset.j : null); });
    g.addEventListener('pointerleave', () => hl(null));
    g.addEventListener('focusin', e => hl(e.target.dataset.j ?? null));
    g.addEventListener('focusout', () => hl(null));
  });
};

/* ---------- 热力图：两个维度交叉（行 × 列），颜色越深值越大；可加一列“两组差多少” ---------- */
RK.heatmap = (h, s) => {
  need(s, ['rows', 'cols', 'values']);
  const R = s.rows, Cl = s.cols, V = s.values, unit = s.unit || '', dp = s.dp ?? 1, D = s.diff, lo = 6, hi = 42;
  if (V.length !== R.length || V.some(r => !Array.isArray(r) || r.length !== Cl.length)) throw new Error(`values 要是 ${R.length} 行 × ${Cl.length} 列`);
  if (D && !(Array.isArray(D.plus) && Array.isArray(D.minus))) throw new Error('diff 要写 plus 和 minus（列序号数组）');
  const lab = x => typeof x === 'string' ? {name: x} : x, mx = s.max || Math.max(...V.flat());
  const mean = (r, ix) => ix.reduce((t, i) => t + r[i], 0) / ix.length;
  const th = x => `${esc(lab(x).name)}${lab(x).sub ? `<small>${esc(lab(x).sub)}</small>` : ''}`;
  const body = V.map((r, i) => `<tr><th scope="row">${th(R[i])}</th>${r.map((v, j) => `<td class="hm-c ${tone(s.tone)}" style="--a:${(lo + (hi - lo) * Math.max(0, v) / mx).toFixed(1)}%">${esc(fmtN(v, dp))}</td>`).join('')}${D ? (d => `<td class="hm-d ${tone(d >= 0 ? D.plusTone || 'acc2' : D.minusTone || 'acc')}">${d >= 0 ? '+' : '−'}${Math.abs(d).toFixed(dp)}</td>`)(mean(r, D.plus) - mean(r, D.minus)) : ''}</tr>`).join('');
  const lg = `<span class="hm-lg ${tone(s.tone)}">${[0, .25, .5, .75, 1].map(k => `<i style="--a:${(lo + (hi - lo) * k).toFixed(1)}%"></i>`).join('')}<span>0 → ${esc(fmtN(mx, dp))}${esc(unit)}</span></span>`;
  h.innerHTML = figHead(s, lg) + `<div class="hm-w"><table class="hm"><thead><tr><th scope="col"><span class="hm-vh">${esc(s.rowTitle || '')}</span></th>${Cl.map(c => `<th scope="col">${th(c)}</th>`).join('')}${D ? `<th scope="col" class="hm-dh"><span>${esc(D.label || '差')}</span>${D.sub ? `<small>${esc(D.sub)}</small>` : ''}</th>` : ''}</tr></thead><tbody>${body}</tbody></table></div>`;
};

/* ---------- 雷达图：两三个对象在多个维度上的画像。各轴先按“三者里的最大值 = 外圈”归一，旁边列出原始值 ---------- */
RK.radar = (h, s) => {
  need(s, ['axes', 'series']);
  const Ax = s.axes, S = s.series, N = Ax.length;
  if (N < 3) throw new Error('雷达图至少 3 个轴');
  Ax.forEach((a, i) => { if (!Array.isArray(a.values) || a.values.length !== S.length) throw new Error(`axes[${i}].values 要和 series 一样多（${S.length} 个）`); });
  const nv = Ax.map(a => { const m = s.norm === 'none' ? (s.max || 100) : Math.max(...a.values); return a.values.map(v => m > 0 ? Math.max(0, v) / m : 0); });
  const VW = 480, VH = 400, cx = 240, cy = 200, R = 128, ang = i => -Math.PI / 2 + i * 2 * Math.PI / N, pt = (i, r) => [cx + Math.cos(ang(i)) * r, cy + Math.sin(ang(i)) * r];
  const poly = k => Ax.map((_, i) => pt(i, R * nv[i][k]).map(v => v.toFixed(1)).join(',')).join(' ');
  const svg = [.25, .5, .75, 1].map(k => `<polygon class="rd-g" points="${Ax.map((_, i) => pt(i, R * k).map(v => v.toFixed(1)).join(',')).join(' ')}"/>`).join('') +
    Ax.map((_, i) => { const [x, y] = pt(i, R); return `<line class="rd-g" x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}"/>`; }).join('') +
    S.map((se, k) => `<g class="rd-s ${tone(se.tone)}${se.dash ? ' dash' : ''}" data-k="${k}"><polygon points="${poly(k)}"/>${Ax.map((_, i) => { const [x, y] = pt(i, R * nv[i][k]); return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.5"/>`; }).join('')}</g>`).join('');
  const labels = Ax.map((a, i) => { const [x, y] = pt(i, R + 18), c = Math.cos(ang(i)); return `<span class="rd-lb ${Math.abs(c) < .3 ? 'c' : c > 0 ? 'l' : 'r'}${Math.sin(ang(i)) < -.9 ? ' t' : Math.sin(ang(i)) > .9 ? ' b' : ''}" style="left:${(x / VW * 100).toFixed(2)}%;top:${(y / VH * 100).toFixed(2)}%">${esc(a.label)}</span>`; }).join('');
  const sw = se => `<i class="rd-sw${se.dash ? ' dash' : ''}"></i>`;
  const tbl = `<table class="rd-t"><thead><tr><th scope="col">${esc(s.axisTitle || '维度')}</th>${S.map((se, k) => `<th scope="col" class="${tone(se.tone)}" data-k="${k}">${sw(se)}${esc(se.name)}</th>`).join('')}</tr></thead><tbody>${Ax.map((a, i) => `<tr><th scope="row">${esc(a.label)}${a.note ? `<small>${esc(a.note)}</small>` : ''}</th>${a.values.map((v, k) => `<td${nv[i][k] === 1 ? ' class="mx"' : ''}>${esc(fmtN(v, a.dp))}${esc(a.unit || '')}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  h.innerHTML = figHead(s) + `<div class="rd"><div class="rd-v"><svg viewBox="0 0 ${VW} ${VH}" role="img" aria-label="${esc(s.aria || s.title || '')}">${svg}</svg>${labels}</div>${tbl}</div>`;
  const rd = h.querySelector('.rd');
  const hl = k => rd.querySelectorAll('[data-k]').forEach(x => x.classList.toggle('dim', k != null && x.dataset.k !== k));
  rd.addEventListener('pointerover', e => { const t = e.target.closest('[data-k]'); hl(t ? t.dataset.k : null); });
  rd.addEventListener('pointerleave', () => hl(null));
};

/* ---------- 产品画板：1440 宽的产品界面整体等比缩放，可切到原尺寸 ---------- */
const board = (h, b, inner) => {
  need(b || {}, ['title', 'note']);
  if (!/示意/.test(b.note)) throw new Error('画板的 note 要写明“示意”');
  h.innerHTML = `<div class="board"><div class="wbar"><b>${esc(b.title)}</b><span>${esc(b.note)}</span><button class="btn zoom" type="button">按 100% 看</button></div><div class="vp"><div class="art">${inner}</div></div></div>`;
  const bd = h.firstChild, vp = bd.querySelector('.vp'), art = bd.querySelector('.art'), H = b.h || 900, z = bd.querySelector('.zoom');
  const fit = () => { if (bd.classList.contains('full')) { vp.style.height = ''; return; } const k = vp.clientWidth / 1440; art.style.transform = `scale(${k})`; vp.style.height = Math.round(H * k) + 'px'; };
  new ResizeObserver(fit).observe(vp);
  z.addEventListener('click', () => { bd.classList.toggle('full'); z.textContent = bd.classList.contains('full') ? '缩放到页面宽' : '按 100% 看'; fit(); });
};
const appHead = a => `<div class="ah"><span class="logo">${esc(a.name)}</span><span class="tabs">${(a.tabs || []).map(t => `<span${t === a.active ? ' class="on"' : ''}>${esc(t)}</span>`).join('')}</span><span class="dt">${esc(a.date || '')}</span><span class="sr">${icon('search')}${esc(a.search || '搜索')}</span>${icon('bell', 'bell')}<span class="me">${esc(a.user || '')}</span></div>`;
const stepper = st => `<ol class="stp" style="--n:${st.steps.length}">${st.steps.map((x, i) => `<li class="${i < st.current ? 'dn' : i === st.current ? 'cur' : ''}">${esc(x)}</li>`).join('')}</ol>`;

RK['mock-workbench'] = (h, s) => {
  need(s, ['board', 'app', 'list', 'detail', 'side']);
  const L = s.list, D = s.detail, S = s.side;
  const tier = t => `<div class="tier"><p class="tt2 ${tone(t.tone)}"><i></i><b>${esc(t.name)}</b><span>${t.rows.length}</span><small>${esc(t.hint || '')}</small></p>${t.rows.map(r => `<div class="row${r.on ? ' on' : ''}"><span><b>${esc(r.name)}</b><span class="idt">${esc(r.tag || '')}</span></span><p>${esc(r.why)}</p><time class="${t.tone === 'risk' ? 't-risk' : ''}">${esc(r.when || '')}</time></div>`).join('')}</div>`;
  const inner = `<div class="app wb">${appHead(s.app)}<div class="wb-b">
    <section class="pnl wb-list"><header class="ph"><p class="h6">${esc(L.title)}</p><small>${esc(L.hint || '')}</small><span class="cnt">${esc(L.count ?? '')}</span></header>${L.tiers.map(tier).join('')}${L.more ? `<p class="more2">${esc(L.more)}<span>${esc(L.moreAction || '展开全部')}</span></p>` : ''}</section>
    <section class="pnl cd"><header class="cd-h"><div><b>${esc(D.name)}</b><span class="idt">${esc(D.tag || '')}</span>${(D.chips || []).map(c => `<span class="ctag${c.hi ? ' hi' : ''}">${esc(c.text)}</span>`).join('')}</div><p>${esc(D.line || '')}</p>${D.action ? `<span class="bt">${esc(D.action)}</span>` : ''}</header>
      <div class="cd-k">${(D.stats || []).map(x => `<div${x.warn ? ' class="warn"' : ''}><small>${esc(x.k)}</small><b>${esc(x.v)}</b><span>${esc(x.s || '')}</span></div>`).join('')}</div>
      <p class="h6 cd-t">${esc(D.convoTitle || '最近对话')}<span>看全部</span></p><div class="cv">${(D.messages || []).map(m => `<div class="msg2${m.me ? ' me' : ''}${m.promise ? ' prom' : ''}"><span class="who">${esc(m.who)} · ${esc(m.time)}</span>${esc(m.text)}${m.promise ? `<em>${esc(m.promise)}</em>` : ''}</div>`).join('')}</div>
      ${D.needs ? `<p class="h6 cd-t">${esc(D.needsTitle || '需求')}</p><div class="chips">${D.needs.map(x => `<span>${esc(x)}</span>`).join('')}</div>` : ''}
      ${D.risks ? `<p class="h6 cd-t">风险提示</p><ul class="rk2">${D.risks.map(r => `<li>${esc(r.text)}<span class="lv${r.hi ? ' hi' : ''}">${esc(r.level)}</span></li>`).join('')}</ul>` : ''}</section>
    <section class="pnl ac2"><p class="h6">${esc(S.stageTitle || '当前阶段')}</p>${stepper(S.stage)}<p class="h6">${esc(S.actionsTitle || '快捷操作')}<small>${esc(S.actionsHint || '')}</small></p>${S.actions.map(a => `<div class="qa${a.on ? ' on' : ''}"><svg class="q" viewBox="0 0 24 24" aria-hidden="true">${ICON[a.icon] || ICON.edit}</svg><b>${esc(a.label)}</b><span>写入：${esc(a.writes)}</span><svg class="go" viewBox="0 0 24 24" aria-hidden="true">${ICON.next}</svg></div>`).join('')}${S.memo ? `<p class="h6">${esc(S.memoTitle || '备注')}<span>编辑</span></p><p class="memo">${esc(S.memo)}</p><p class="memo-s">${esc(S.memoBy || '')}</p>` : ''}</section>
  </div></div>`;
  board(h, {h: 900, ...s.board}, inner);
};

RK['mock-calendar'] = (h, s) => {
  need(s, ['board', 'app', 'year', 'month', 'events', 'legend']);
  const T = {}; s.legend.forEach(x => { T[x.type] = x.tone; });
  const d0 = new Date(s.year, s.month - 1, 1), ws = s.weekStart ?? 1;
  const start = new Date(d0); start.setDate(1 - ((d0.getDay() - ws + 7) % 7));
  const key = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const WD = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  let cells = [0, 1, 2, 3, 4, 5, 6].map(i => `<div class="wd">${WD[(i + ws) % 7]}</div>`).join('');
  for (let i = 0; i < 42; i++) {
    const d = new Date(start); d.setDate(start.getDate() + i); const k = key(d);
    const lbl = (d.getDate() === 1 || i === 0) ? `${d.getMonth() + 1}/${d.getDate()}` : d.getDate();
    const ev = (s.events[k] || []).map(([t, l]) => `<span class="cev ${tone(T[t])}">${esc(l)}</span>`).join('');
    cells += `<div class="dc${d.getMonth() !== s.month - 1 ? ' out' : ''}${k === s.today ? ' td' : ''}"><span class="d">${lbl}</span>${s.past && s.past[k] ? `<p class="pc">${esc(s.past[k])}</p>` : ''}${ev}</div>`;
  }
  const md = k => { const [, m, d] = k.split('-'); return `${+m}/${d}`; };
  const U = s.upcoming;
  let tl = '';
  if (U) {
    const t0 = new Date(U.from), span = U.days || 14;
    tl = U.items.map((it, j) => { const di = Math.round((new Date(it.date) - t0) / 864e5); const x = (di / (span - 1) * 100).toFixed(2); const al = di >= span - 1 ? ' ae' : di === 0 ? ' as' : ''; return `<span class="p ${tone(T[it.type])}" style="left:${x}%"></span><span class="l ${j % 2 ? 'dn' : 'up'}${al} ${tone(T[it.type])}" style="left:${x}%"><b>${md(it.date)}</b>${esc(it.label)}</span>`; }).join('');
  }
  const inner = `<div class="app cal">${appHead(s.app)}<div class="cal-b">
    <section class="pnl cal-m"><div class="cal-t"><b>${esc(s.title || `${s.year} 年 ${s.month} 月`)}</b><span class="nv"><span class="bt">上月</span><span class="bt">今天</span><span class="bt">下月</span></span><span class="lg2">${s.legend.map(x => `<span class="${tone(x.tone)}"><i></i>${esc(x.label)}</span>`).join('')}</span></div><div class="cal-g">${cells}</div></section>
    <aside class="pnl cal-s"><p class="h6">${esc(s.keyTitle || '本月关键节点')}</p><ol class="kn">${(s.keyNodes || []).map(n => `<li class="${tone(T[n.type])}"><time>${md(n.date)}</time><b>${esc(n.label)}</b><span>${esc(n.sub || '')}</span></li>`).join('')}</ol>${s.totals ? `<p class="h6">${esc(s.totalsTitle || '本月合计')}</p><div class="ms">${s.totals.map(t => `<div><b>${esc(t.v)}</b><span>${esc(t.label)}</span></div>`).join('')}</div>` : ''}</aside></div>
    ${U ? `<div class="cal-f"><b>${esc(U.title)}<small>${esc(U.note || '')}</small></b><div class="tl14">${tl}</div></div>` : '<div></div>'}</div>`;
  board(h, {h: 900, ...s.board}, inner);
};

RK['mock-chat'] = (h, s) => {
  need(s, ['board', 'chats', 'thread', 'side']);
  const T = s.thread, S = s.side;
  let items = '', grp = '';
  const msg = m => m.day ? `<span class="dv">${esc(m.day)}</span>` : `<div class="msg${m.me ? ' me' : ''}"><span class="mh">${esc(m.who)} ${esc(m.time)}</span><div class="bb">${esc(m.text)}</div>${m.tag ? `<span class="tag">${esc(m.tag)}</span>` : ''}</div>`;
  T.items.forEach(m => { if (m.hl) grp += msg(m); else { if (grp) { items += `<div class="hlg"><span class="why">${esc(T.why || '')}</span>${grp}</div>`; grp = ''; } items += msg(m); } });
  if (grp) items += `<div class="hlg"><span class="why">${esc(T.why || '')}</span>${grp}</div>`;
  const inner = `<div class="app wc"><nav class="wc-rail">${(s.rail || ['chat', 'user', 'cal', 'grid']).map((n, i) => `<svg class="${i ? '' : 'on'}" viewBox="0 0 24 24" aria-hidden="true">${ICON[n]}</svg>`).join('')}</nav>
    <aside class="wc-list"><div class="wc-s">${icon('search')}搜索</div>${s.chats.map(c => `<div class="wc-ci${c.on ? ' on' : ''}"><b>${esc(c.name)}</b><time>${esc(c.time)}</time><p>${esc(c.last)}</p>${c.unread ? `<span class="u">${esc(c.unread)}</span>` : ''}</div>`).join('')}</aside>
    <main class="wc-chat"><header class="wc-ch">${esc(T.title)}<small>${esc(T.members || '')}</small></header><div class="wc-msgs">${items}</div><div class="wc-in">${esc(T.input || '')}</div></main>
    <aside class="wc-side"><header class="sd-h"><b>${esc(S.name)}</b><span>${esc(S.tag || '')}</span><p>${esc(S.line || '')}</p></header>${S.stage ? stepper(S.stage) : ''}
      ${S.alert ? `<div class="sd-al"><b>${esc(S.alert.title)}</b><p>${esc(S.alert.text)}</p><div>${(S.alert.actions || []).map((a, i) => `<span class="bt${i ? '' : ' pri'}">${esc(a)}</span>`).join('')}</div></div>` : ''}
      ${S.summary ? `<section class="sd-sum"><p class="h6">${esc(S.summary.title)}<span>纠正</span></p><ul>${S.summary.items.map(x => `<li>${esc(x)}</li>`).join('')}</ul></section>` : ''}
      <section class="sd-act"><p class="h6">${esc(S.actions.title)}</p><ol>${S.actions.items.map(a => `<li${a.on ? ' class="on"' : ''}><b>${esc(a.label)}</b><span>${esc(a.hint || '')}</span></li>`).join('')}</ol></section>
      ${S.foot ? `<p class="sd-ft">${esc(S.foot)}</p>` : ''}</aside></div>`;
  board(h, {h: 900, ...s.board}, inner);
};

/* ---------- 场景图：一位销售的一天。按电脑桌面画：左边企微会话，右边工作台；
   时钟往前走，客户消息一条条进来（会话列表未读数涨），到点工作台推卡片，销售点开、回复（人的动作用琥珀色）。
   任一时刻的画面都由“时间 → 状态”算出来，所以能播放、暂停、拖动、跳到某个时刻；默认显示一天结束时的完整终态 ---------- */
RK['scene-day'] = (h, s) => {
  need(s, ['board', 'hours', 'chats', 'moments']);
  const H = s.hours; if (!Array.isArray(H) || H.length !== 24) throw new Error('hours 要正好 24 个数');
  const toMin = t => { const [a, b] = String(t).split(':').map(Number); if (!(a >= 0 && a <= 24)) throw new Error(`时间写错了：${t}`); return a * 60 + (b || 0); };
  const hm = m => m >= 1440 ? '24:00' : `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(Math.floor(m % 60)).padStart(2, '0')}`;
  const A = s.app || {}, me = A.user || '我';
  const C = s.chats.map((c, i) => ({...c, i})), byId = Object.fromEntries(C.map(c => [c.id, c]));
  const M = s.moments.map((mo, i) => {
    const open = mo.act && mo.act.open;
    if (open && !byId[open]) throw new Error(`第 ${i + 1} 个时刻要打开的会话 ${open} 不存在`);
    if (mo.reply && !open) throw new Error(`第 ${i + 1} 个时刻有 reply，但 act.open 没写回复的是哪个会话`);
    const t = toMin(mo.t), act = mo.act ? toMin(mo.act.t) : t + 2, rep = mo.reply ? toMin(mo.reply.t) : null;
    if (act < t || (rep != null && rep <= act)) throw new Error(`第 ${i + 1} 个时刻的时间要按 推送 ≤ 点开 < 回复 排`);
    return {...mo, i, tm: t, am: act, rm: rep, open, typeAt: rep != null ? act + Math.min(1, (rep - act) / 3) : null};
  });
  const RANK = {push: 0, msg: 1, act: 2, rep: 3}, EV = [];
  C.forEach(c => (c.msgs || []).forEach(x => EV.push({k: 'msg', m: toMin(x.t), c: c.id, x})));
  M.forEach(mo => { EV.push({k: 'push', m: mo.tm, mo}, {k: 'act', m: mo.am, mo}); if (mo.rm != null) EV.push({k: 'rep', m: mo.rm, mo}); });
  EV.sort((a, b) => a.m - b.m || RANK[a.k] - RANK[b.k]);

  // 时间 → 状态：把 m 之前发生的事件按顺序过一遍
  const at = m => {
    const S = {n: 0, open: s.open || null, unread: {}, last: {}, live: {}, card: M.map(() => ''), cardT: M.map(() => ''), toast: -1, cur: 'rest', say: s.intro || '', typing: ''};
    C.forEach(c => { S.unread[c.id] = c.unread || 0; S.last[c.id] = {text: c.last || '', time: c.time || '', m: -1}; S.live[c.id] = []; });
    for (const e of EV) {
      if (e.m > m) break;
      S.n++;
      if (e.k === 'msg') {
        const x = e.x; S.live[e.c].push(x); S.last[e.c] = {text: (byId[e.c].group && x.who ? x.who + '：' : '') + x.text, time: x.t, m: e.m};
        if (x.me) S.unread[e.c] = 0; else if (S.open !== e.c) S.unread[e.c] += x.n || 1;
        if (x.say) S.say = x.say;
      } else if (e.k === 'push') {
        const mo = e.mo; S.card[mo.i] = 'new'; S.toast = mo.i; S.say = mo.say || `${mo.t} 工作台推来「${mo.title}」${mo.sub ? '：' + mo.sub : ''}`;
      } else if (e.k === 'act') {
        const mo = e.mo; S.card[mo.i] = 'open'; S.cardT[mo.i] = hm(mo.am); S.toast = -1; S.cur = mo.rm != null ? 'toast' : 'c' + mo.i;
        if (mo.open) { S.open = mo.open; S.unread[mo.open] = 0; }
        if (mo.act && mo.act.say) S.say = mo.act.say;
      } else {
        const mo = e.mo, x = {t: hm(mo.rm), who: me, text: mo.reply.text, me: true};
        S.live[mo.open].push(x); S.last[mo.open] = {text: (byId[mo.open].group ? me + '：' : '') + x.text, time: x.t, m: e.m};
        S.card[mo.i] = 'done'; S.cardT[mo.i] = x.t; S.cur = 'send';
        if (mo.reply.say) S.say = mo.reply.say;
      }
    }
    const ty = M.find(mo => mo.rm != null && m >= mo.typeAt && m < mo.rm);
    if (ty) { const ch = [...ty.reply.text], k = (m - ty.typeAt) / (ty.rm - ty.typeAt); S.typing = ch.slice(0, Math.max(1, Math.ceil(k * ch.length))).join(''); S.cur = 'input'; }
    return S;
  };

  const rowHtml = c => `<div class="sn-ci" data-c="${esc(c.id)}"><b>${esc(c.name)}</b><time></time><p></p><span class="sn-u"></span></div>`;
  const cardHtml = mo => `<li class="sn-card" data-i="${mo.i}"><p class="sn-ch"><time>${esc(mo.t)}</time><b>${esc(mo.title)}</b><span class="sn-st"></span></p>${mo.sub ? `<p class="sn-sub">${esc(mo.sub)}</p>` : ''}<ul>${(mo.lines || []).map(l => `<li>${esc(l)}</li>`).join('')}</ul>${mo.fact ? `<p class="sn-fact">${esc(mo.fact)}</p>` : ''}</li>`;
  const inner = `<div class="app sn" style="height:${s.board.h || 860}px">
    <div class="sn-bar">${icon('user')}<b>${esc(me)}</b><span>${esc(A.org || '')}</span><span class="sn-date">${esc(A.date || '')}</span><b class="sn-clock">24:00</b></div>
    <div class="sn-desk">
      <section class="sn-win sn-wc" aria-label="会话窗口"><header class="sn-wh"><b>${esc(A.chatApp || '企业微信')}</b><span>${esc(s.counter || '今日客户来信')} <em class="sn-cnt">0</em> ${esc(s.unit || '条')}</span></header>
        <div class="sn-wcb"><nav class="sn-rail">${['chat', 'user', 'cal', 'grid'].map((n, i) => `<svg class="${i ? '' : 'on'}" viewBox="0 0 24 24" aria-hidden="true">${ICON[n]}</svg>`).join('')}</nav>
          <aside class="sn-list"><div class="sn-search">${icon('search')}搜索</div><div class="sn-rows">${C.map(rowHtml).join('')}</div></aside>
          <div class="sn-chat"><header class="sn-th"><b></b><small></small></header><div class="sn-msgs"></div><div class="sn-in"><p class="sn-typed"></p><span class="sn-send">发送</span></div></div></div></section>
      <section class="sn-win sn-wb" aria-label="工作台窗口"><header class="sn-wh"><b>${esc(A.name || '工作台')}</b><span>${esc(s.feedTitle || '今日推送')} <em class="sn-fc">0</em> / ${M.length}</span></header>
        <p class="sn-empty">${esc(s.empty || '还没有推送。')}</p><ol class="sn-feed">${M.slice().reverse().map(cardHtml).join('')}</ol></section>
      <div class="sn-toast">${icon('bell')}<div><small>${esc(A.name || '工作台')} · <time></time></small><b></b><span></span></div></div>
    </div>
    <div class="sn-cur"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 2.5l15.5 10.2-6.9 1.4-3.8 6.4z"/></svg><i></i></div>
  </div>`;
  board(h, {h: 860, ...s.board}, inner);
  const mx = Math.max(...H);
  h.insertAdjacentHTML('beforeend', `<div class="sn-ctl">
    <div class="sn-top"><button class="btn pri" type="button" data-a="play">${icon('play')}<span>播放这一天</span></button><button class="btn" type="button" data-a="replay">${icon('redo')}重播</button>
      <span class="sn-now"><b>24:00</b><span>${esc(s.counter || '今日客户来信')} <em class="sn-cnt">0</em> ${esc(s.unit || '条')}</span></span>
      <span class="sn-jump" role="group" aria-label="跳到推送时刻">${M.map(mo => `<button class="btn" type="button" data-j="${mo.i}"><time>${esc(mo.t)}</time> ${esc(mo.short || mo.title)}</button>`).join('')}</span></div>
    <div class="sn-trk"><div class="sn-rail2" aria-hidden="true"><div class="sn-dens">${H.map(v => `<i style="height:${Math.max(4, v / mx * 100).toFixed(1)}%"></i>`).join('')}</div>${M.map(mo => `<span class="sn-mk" style="left:${pct(mo.tm, 1440)}">${mo.i + 1}</span>`).join('')}</div><input type="range" min="0" max="1440" step="1" value="1440" aria-label="拖动时间（0 到 24 时）"></div>
    <div class="sn-ax" aria-hidden="true">${[0, 3, 6, 9, 12, 15, 18, 21, 24].map(x => `<span style="left:${pct(x, 24)}">${x}</span>`).join('')}</div>
    <p class="sn-say" aria-live="polite"></p></div>`);

  const q = sel => h.querySelector(sel), Q = sel => [...h.querySelectorAll(sel)];
  const root = q('.sn'), rows = Object.fromEntries(Q('.sn-ci').map(el => [el.dataset.c, el])), cards = Q('.sn-card').sort((a, b) => a.dataset.i - b.dataset.i);
  const clocks = Q('.sn-clock, .sn-now b'), cnts = Q('.sn-cnt'), fc = q('.sn-fc'), empty = q('.sn-empty');
  const msgs = q('.sn-msgs'), thT = q('.sn-th b'), thS = q('.sn-th small'), typed = q('.sn-typed'), send = q('.sn-send'), toast = q('.sn-toast'), cur = q('.sn-cur'), say = q('.sn-say'), range = q('input[type=range]'), pb = q('[data-a=play]');
  const rel = el => { let x = 0, y = 0; for (let e = el; e && e !== root; e = e.offsetParent) { x += e.offsetLeft; y += e.offsetTop; } return [x, y]; };
  const spot = {
    rest: () => { const [x, y] = rel(msgs); return [x + msgs.offsetWidth * .62, y + msgs.offsetHeight * .45]; },
    toast: () => { const [x, y] = rel(toast); return [x + 120, y + 40]; },
    input: () => { const [x, y] = rel(typed); return [x + Math.min(typed.scrollWidth + 6, typed.offsetWidth - 10), y + 14]; },
    send: () => { const [x, y] = rel(send); return [x + send.offsetWidth / 2, y + send.offsetHeight / 2]; }
  };
  const spotOf = k => k[0] === 'c' ? (el => { const [x, y] = rel(el); return [x + 150, y + 26]; })(cards[+k.slice(1)]) : spot[k]();
  const bubble = x => x.day ? `<span class="sn-dv">${esc(x.day)}</span>` : `<div class="sn-m${x.me ? ' me' : ''}"><span class="sn-mh">${esc(x.who || '')} ${esc(x.t || '')}</span><div class="sn-bb">${esc(x.text)}</div></div>`;
  const kick = (el, c) => { if (!el) return; el.classList.remove(c); void el.offsetWidth; el.classList.add(c); };
  const st = {m: 1440, playing: false, raf: 0, last: 0}, sig = {list: '', type: ''};
  let prev = null;
  const draw = (S, m) => {
    clocks.forEach(el => { el.textContent = hm(m); });
    let c = 0; H.forEach((v, i) => { const a = i * 60; if (m >= a + 60) c += v; else if (m > a) c += v * (m - a) / 60; });
    cnts.forEach(el => { el.textContent = Math.round(c).toLocaleString('zh-CN'); });
    range.value = m;
    const oc = S.open && byId[S.open];
    if (sig.list !== S.n + '|' + S.open) {
      sig.list = S.n + '|' + S.open;
      C.slice().sort((a, b) => S.last[b.id].m - S.last[a.id].m || a.i - b.i).forEach((c, j) => {
        const el = rows[c.id], L = S.last[c.id], u = S.unread[c.id], b = el.querySelector('.sn-u');
        el.style.order = j; el.hidden = !L.text; el.classList.toggle('on', S.open === c.id);
        el.querySelector('time').textContent = L.time; el.querySelector('p').textContent = el.querySelector('p').title = L.text;
        b.textContent = u > 99 ? '99+' : u || ''; b.hidden = !u;
      });
      thT.textContent = oc ? oc.name : ''; thS.textContent = oc ? (oc.members || '') : '';
      typed.dataset.ph = oc ? `发送给 ${oc.name}` : '';
      const live = oc ? S.live[oc.id] : [];
      msgs.innerHTML = oc ? [...(oc.history || []), ...(live.length && s.today ? [{day: s.today}] : []), ...live].map(bubble).join('') : `<p class="sn-none">${esc(s.idle || '还没打开会话')}</p>`;
      // 像聊天窗口滚到最底：放不下的旧消息整条去掉，不留半截
      while (msgs.scrollHeight > msgs.clientHeight + 1 && msgs.children.length > 1) msgs.firstElementChild.remove();
      let pushed = 0;
      cards.forEach((el, i) => {
        const k = S.card[i]; if (k) pushed++;
        el.classList.toggle('in', !!k); el.classList.toggle('new', k === 'new'); el.classList.toggle('hum', k === 'open' || k === 'done');
        el.querySelector('.sn-st').textContent = k === 'new' ? '刚推送' : k === 'open' ? `${M[i].open ? '已点开' : '已看过'} ${S.cardT[i]}` : k === 'done' ? `已回复 ${S.cardT[i]}` : '';
      });
      fc.textContent = pushed; empty.hidden = pushed > 0;
      if (S.toast >= 0) { const mo = M[S.toast]; toast.querySelector('time').textContent = mo.t; toast.querySelector('b').textContent = mo.title; toast.querySelector('span').textContent = mo.sub || ''; }
      toast.classList.toggle('on', S.toast >= 0);
      say.textContent = S.say;
    }
    if (sig.type !== S.typing + '|' + S.cur + '|' + sig.list) {
      sig.type = S.typing + '|' + S.cur + '|' + sig.list;
      typed.textContent = S.typing; root.classList.toggle('typing', !!S.typing);
      const [x, y] = spotOf(S.cur); cur.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`;
    }
  };
  // 只在播放时加的过渡：新消息的会话闪一下、卡片滑进来、通知弹出、点击处一圈涟漪
  const fx = S => {
    if (!prev || reduce || !st.playing) return;
    C.forEach(c => { if (S.last[c.id].m !== prev.last[c.id].m && S.open !== c.id && S.unread[c.id]) kick(rows[c.id], 'bump'); });
    M.forEach((mo, i) => { if (S.card[i] === 'new' && prev.card[i] !== 'new') kick(cards[i], 'pop'); });
    if (S.toast >= 0 && S.toast !== prev.toast) kick(toast, 'pop');
    if (S.cur !== prev.cur && S.cur !== 'input') kick(cur, 'clk');
    if (S.open && prev.open === S.open && S.live[S.open].length > prev.live[S.open].length) kick(msgs.lastElementChild, 'pop');
  };
  const update = m => { m = Math.max(0, Math.min(1440, m)); st.m = m; const S = at(m); draw(S, m); fx(S); prev = S; };
  // 平时 seconds 秒走完 24 小时；每个推送时刻前后放慢 slow 倍，让“推送 → 点开 → 打字 → 发送”看得清
  const v0 = 1440 / ((s.seconds || 12) * 1000), slow = s.slow || 40, Z = M.map(mo => [mo.tm - .5, (mo.rm ?? mo.am) + 1.5]);
  const setBtn = on => { pb.querySelector('svg').innerHTML = ICON[on ? 'pause' : 'play']; pb.querySelector('span').textContent = on ? '暂停' : '播放这一天'; };
  const stop = () => { st.playing = false; cancelAnimationFrame(st.raf); clearTimeout(st.raf); setBtn(false); };
  const frame = t => {
    if (!st.playing) return;
    const dt = Math.min(64, t - st.last); st.last = t;
    const p = st.m; let n = p + dt * (Z.some(([a, b]) => p >= a && p < b) ? v0 / slow : v0);
    const z = Z.find(([a]) => a > p && a <= n); if (z) n = z[0];
    update(n);
    if (n >= 1440) { stop(); return; }
    st.raf = requestAnimationFrame(frame);
  };
  // 减少动态效果：不连续走，逐个跳到四个时刻处理完的样子，每处停一下
  const stepPlay = () => { const seq = [...M.map(mo => mo.rm ?? mo.am), 1440]; let k = seq.findIndex(x => x > st.m); if (k < 0) k = 0; const go = () => { if (!st.playing) return; update(seq[k++]); if (k >= seq.length) { stop(); return; } st.raf = setTimeout(go, s.hold ?? 1600); }; go(); };
  const play = () => { if (st.m >= 1440) update(0); st.playing = true; setBtn(true); if (reduce) { stepPlay(); return; } st.last = performance.now(); st.raf = requestAnimationFrame(frame); };
  pb.addEventListener('click', () => st.playing ? stop() : play());
  q('[data-a=replay]').addEventListener('click', () => { stop(); update(0); play(); });
  Q('[data-j]').forEach(b => b.addEventListener('click', () => { stop(); const mo = M[+b.dataset.j]; update(mo.rm ?? mo.am); }));
  range.addEventListener('input', () => { stop(); update(+range.value); });
  update(1440);
  if (document.fonts) document.fonts.ready.then(() => { sig.type = ''; update(st.m); });
  onceVisible(h, () => { update(0); play(); }, .45);
};

/* ---------- 背景：一团缓慢漂移的青色光 + 极淡的横线；减少动态效果时只画一帧 ---------- */
const background = () => {
  if (document.body.dataset.bg === 'off') return;
  const c = document.createElement('canvas'); c.id = 'rk-bg'; c.setAttribute('aria-hidden', 'true'); document.body.prepend(c);
  const ctx = c.getContext('2d'), S = .5; let W = 0, H = 0, t = 0, last = 0;
  const rs = () => { W = c.width = Math.ceil(innerWidth * S); H = c.height = Math.ceil(innerHeight * S); if (reduce) draw(0); };
  let seed = 7; const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  const pts = Array.from({length: 26}, (_, k) => ({a: rnd() * 6.283, r: .25 + rnd() * .9, sp: (.00035 + rnd() * .0007) * (k % 2 ? 1 : -1), o: .05 + rnd() * .09}));
  function draw(ts) {
    if (!reduce && ts - last < 33) { requestAnimationFrame(draw); return; }
    last = ts; t++;
    ctx.clearRect(0, 0, W, H);
    const cx = W * .7, cy = H * .52, R = Math.min(W, H) * .62;
    for (const p of pts) {
      if (!reduce) p.a += p.sp * 2;
      const x = cx + Math.cos(p.a) * R * p.r, y = cy + Math.sin(p.a * .8) * R * p.r * .6, g = ctx.createRadialGradient(x, y, 0, x, y, R * .38);
      g.addColorStop(0, `rgba(121,227,189,${p.o})`); g.addColorStop(1, 'rgba(121,227,189,0)');
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, R * .38, 0, 6.283); ctx.fill();
    }
    ctx.strokeStyle = 'rgba(236,235,230,.045)'; ctx.lineWidth = 1;
    for (let k = 0; k < 14; k++) { const y = Math.round(((k * H / 14) + (reduce ? 0 : t * .08)) % H) + .5; ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }
    if (!reduce) requestAnimationFrame(draw);
  }
  addEventListener('resize', rs); rs(); if (!reduce) requestAnimationFrame(draw);
};

/* ---------- 顶栏导航：点击平滑滚动，当前节高亮 ---------- */
const navigation = () => {
  const nav = document.querySelector('.nav'); if (!nav) return;
  const links = [...nav.querySelectorAll('a[href^="#"]')];
  nav.addEventListener('click', e => { const a = e.target.closest('a'); if (!a) return; const t = document.querySelector(a.getAttribute('href')); if (!t) return; e.preventDefault(); t.scrollIntoView({behavior: reduce ? 'auto' : 'smooth'}); });
  const spy = new IntersectionObserver(es => es.forEach(en => {
    if (!en.isIntersecting) return;
    links.forEach(l => { const on = l.getAttribute('href') === '#' + en.target.id; l.classList.toggle('on', on); if (on) nav.scrollTo({left: l.offsetLeft - nav.clientWidth / 2 + l.clientWidth / 2, behavior: reduce ? 'auto' : 'smooth'}); });
  }), {rootMargin: '-35% 0px -60% 0px'});
  document.querySelectorAll('section.sec[id]').forEach(s => spy.observe(s));
};

const mount = fig => {
  const type = fig.dataset.viz, host = document.createElement('div');
  host.className = 'viz' + (/^(mock|scene)-/.test(type) || fig.dataset.frame === 'none' ? '' : ' frame');
  fig.insertBefore(host, fig.querySelector('figcaption'));
  try {
    const js = fig.querySelector('script[type="application/json"]');
    if (!js) throw new Error('缺少数据：<script type="application/json">');
    if (!RK[type]) throw new Error('没有这个组件');
    RK[type](host, JSON.parse(js.textContent), fig);
  } catch (e) { host.className = 'viz'; host.innerHTML = `<p class="rk-err">组件 ${esc(type)} 画不出来：${esc(e.message)}</p>`; console.error(type, e); }
};
const boot = () => { background(); navigation(); document.querySelectorAll('[data-viz]').forEach(mount); };
document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', boot) : boot();
})();
