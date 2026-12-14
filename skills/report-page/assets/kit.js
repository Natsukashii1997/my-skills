/* 报告长页组件库 · 脚本（report-page kit）
   用法：<figure class="fig" data-viz="组件名"><script type="application/json">{…数据…}</script><figcaption class="cap">…</figcaption></figure>
   页面加载后按 data-viz 找到渲染器，把数据画成图，插在图注前面。数据写错时在原位显示红框，不会整页空白。
   组件清单和每种数据的字段见 references/components.md。场景图不在这里：每份报告按任务现画（SVG / HTML），
   这里只给通用底座：画板（data-board）和时间轴播放器（RK.timeline）。 */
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
RK.icon = icon; // 线性图标：现画的场景和界面里用它，不用表情或字符当图标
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
  const MAX = s.max || 8, L = Math.log2(MAX), A = s.a, B = s.b, anyF = s.metrics.some(m => m.focus); // 有行标了 focus，其余行压成中性色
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
    if (m.even) bar = `<span class="cp-even${anyF && m.focus ? ' on' : ''}">${esc(m.evenText || `在${B.name}区间内`)}</span>`;
    else {
      const w = Math.min(Math.abs(m.lr) / L, 1) * 50, left = m.lr > 0, k = left ? m.r : 1 / m.r;
      const t = anyF && !m.focus ? 'mute' : left ? A.tone : B.tone, who = left ? A.name : B.name;
      const lab = `${esc(who)} ×${k.toFixed(1)}`;
      // 条够长就把字放进条里（字的底色就是条本身），不够长放在条外
      bar = w > 30 ? `<span class="cp-bar ${left ? 'l' : 'r'} ${tone(t)}" style="width:${w}%"><span class="cp-in">${lab}</span></span>`
        : `<span class="cp-bar ${left ? 'l' : 'r'} ${tone(t)}" style="width:${w}%"></span><span class="cp-lab ${tone(t)}" style="${left ? `right:calc(50% + ${w}% + 8px)` : `left:calc(50% + ${w}% + 8px)`}">${lab}</span>`;
    }
    return `<div class="cp-row"><div class="nm">${esc(m.name)}<small>${esc(m.unit || '')}${m.note ? ` · ${esc(m.note)}` : ''}</small></div><div class="cp-trk">${grid}${bar}</div><div class="cp-vals"><b>${esc(A.name)} ${esc(fa(m.a, m))}</b><br><i>${esc(B.name)} ${esc(m.lo === m.hi ? f(m.lo, m) : `${f(m.lo, m)}–${f(m.hi, m)}`)}</i></div></div>`;
  };
  const scale = [...ticks.slice().reverse().map(k => [50 - pos(k), `×${k}`]), [50, '一样'], ...ticks.map(k => [50 + pos(k), `×${k}`])].map(([x, t]) => `<span style="left:${x}%${x < 3 ? ';transform:none' : x > 97 ? ';transform:translateX(-100%)' : ''}">${t}</span>`).join('');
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
    s.items.map(i => `<div class="br-row ${tone(i.tone)}"><div class="lb">${esc(i.label)}${i.sub ? `<small>${esc(i.sub)}</small>` : ''}</div><div class="br-trk"><i style="width:${pct(i.value, mx)}"></i></div><div class="v">${esc(fmtN(i.value, s.dp))}${esc(s.unit || '')}</div><div class="tag">${i.tag ? '→ ' + esc(i.tag) : ''}</div></div>`).join('');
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

/* ---------- 通用底座一：画板。现画的产品界面（HTML / SVG，按电脑版 1440 宽写）装进去，页面上整体等比缩放，可切到原尺寸。
   写法：<figure class="fig" data-board="1440 宽 · 数据为示意" data-title="今日视图"><div>…界面…</div><figcaption>…</figcaption></figure>
   画的是什么、长什么样全由这份报告自己决定；画板只管外框和缩放 ---------- */
const boardify = fig => {
  const note = fig.dataset.board || '', W = +fig.dataset.w || 1440;
  const content = [...fig.children].find(c => !/^(FIGCAPTION|SCRIPT)$/.test(c.tagName) && !c.classList.contains('tlc'));
  if (!content) { fig.insertAdjacentHTML('afterbegin', '<p class="rk-err">画板里没有内容：data-board 的 figure 里放一个装着界面的元素</p>'); return; }
  if (!/示意|截图/.test(note)) { fig.insertAdjacentHTML('afterbegin', '<p class="rk-err">画板的 data-board 要写明“示意”（或真实“截图”）</p>'); return; }
  const bd = document.createElement('div'); bd.className = 'board';
  bd.innerHTML = `<div class="wbar"><b>${esc(fig.dataset.title || '')}</b><span>${esc(note)}</span><button class="btn zoom" type="button">按 100% 看</button></div><div class="vp"><div class="art" style="width:${W}px"></div></div>`;
  fig.insertBefore(bd, content); bd.querySelector('.art').appendChild(content);
  const vp = bd.querySelector('.vp'), art = bd.querySelector('.art'), z = bd.querySelector('.zoom');
  const fit = () => { if (bd.classList.contains('full')) { vp.style.height = ''; return; } const k = Math.min(1, vp.clientWidth / W); art.style.transform = `scale(${k})`; vp.style.height = Math.ceil((+fig.dataset.h || art.offsetHeight) * k) + 'px'; };
  new ResizeObserver(fit).observe(vp); new ResizeObserver(fit).observe(art);
  z.addEventListener('click', () => { bd.classList.toggle('full'); z.textContent = bd.classList.contains('full') ? '缩放到页面宽' : '按 100% 看'; fit(); });
};

/* ---------- 通用底座二：时间轴播放器。给现画的交互场景用：场景自己画（SVG / HTML），播放器只管时间。
   RK.timeline(容器, {render(t, {playing}), start, end, marks:[{t, until, label}], density, format, ticks, seconds, hold, autoplay})
   render 按 t 画出这一刻的画面，返回这一刻的旁白（可不返回）。默认停在终点（完整终态）。
   演示是压缩的：整段固定 seconds 秒（默认 12，上限 20），和场景里真实过了多久无关；每个关键时刻（t 到 until）各占约 1 秒，
   其余时间按长短分给关键时刻之间的空档。能暂停、重播、拖动、跳到关键时刻；
   开了「减少动态效果」不连续走，只逐个跳到每个关键时刻处理完（until）的样子 ---------- */
RK.timeline = (host, o) => {
  if (!host || typeof o?.render !== 'function') throw new Error('RK.timeline(容器, {render}) 要给容器和 render(t)');
  const A = o.start ?? 0, B = o.end ?? 1440, span = B - A;
  const fmt = o.format || (m => m >= 1440 ? '24:00' : `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(Math.floor(m % 60)).padStart(2, '0')}`);
  const K = (o.marks || []).map((k, i) => ({...k, i, done: k.until ?? k.t})).sort((a, b) => a.t - b.t);
  const D = o.density, dmx = D ? Math.max(...D, 1) : 0;
  const ticks = o.ticks || (span === 1440 && A === 0 ? [0, 180, 360, 540, 720, 900, 1080, 1260, 1440].map(t => ({t, label: String(t / 60)})) : [0, .25, .5, .75, 1].map(k => ({t: A + span * k, label: fmt(A + span * k)})));
  const at = t => ((t - A) / span * 100).toFixed(3) + '%';
  const wrap = document.createElement('div'); wrap.className = 'tlc';
  wrap.innerHTML = `<div class="tlc-top"><button class="btn pri" type="button" data-a="play">${icon('play')}<span>${esc(o.playLabel || '播放')}</span></button><button class="btn" type="button" data-a="replay">${icon('redo')}重播</button><b class="tlc-now"></b>
      ${K.length ? `<span class="tlc-jump" role="group" aria-label="跳到关键时刻">${K.map(k => `<button class="btn" type="button" data-j="${k.i}"><time>${esc(fmt(k.t))}</time> ${esc(k.label || '')}</button>`).join('')}</span>` : ''}</div>
    <div class="tlc-trk"><div class="tlc-rail" aria-hidden="true">${D ? `<div class="tlc-dens" style="grid-template-columns:repeat(${D.length},minmax(0,1fr))">${D.map(v => `<i style="height:${Math.max(4, v / dmx * 100).toFixed(1)}%"></i>`).join('')}</div>` : ''}${K.map(k => `<span class="tlc-mk" style="left:${at(k.t)}">${k.i + 1}</span>`).join('')}</div><input type="range" min="${A}" max="${B}" step="${o.step || 1}" value="${B}" aria-label="拖动时间"></div>
    <div class="tlc-ax" aria-hidden="true">${ticks.map(x => { const k = (x.t - A) / span; return `<span style="left:${at(x.t)}${k < .03 ? ';transform:none' : k > .97 ? ';transform:translateX(-100%)' : ''}">${esc(x.label)}</span>`; }).join('')}</div>
    <p class="tlc-say" aria-live="polite"></p>`;
  const cap = host.querySelector(':scope > figcaption'); cap ? host.insertBefore(wrap, cap) : host.appendChild(wrap);
  const q = s => wrap.querySelector(s), now = q('.tlc-now'), say = q('.tlc-say'), range = q('input'), pb = q('[data-a=play]');
  const st = {t: B, playing: false, raf: 0, last: 0};
  const draw = t => { t = Math.max(A, Math.min(B, t)); st.t = t; const s = o.render(t, {playing: st.playing && !reduce}); now.textContent = fmt(t); range.value = t; if (s != null) say.textContent = s; };
  // 压缩演示：先排一张“场景时间 → 演示毫秒”的分段表，关键时刻的窗口各占 W 毫秒，空档按长短分剩下的时间
  if (o.seconds > 20) console.warn('RK.timeline：seconds 上限 20 秒，演示是压缩的，不按真实时长走；已按 20 秒播');
  const T = Math.max(1, Math.min(20, o.seconds || 12)) * 1000, pad = span / 400, W = Math.min(1200, T * .5 / Math.max(1, K.length));
  const win = [];
  for (const k of K) { const a = Math.max(A, k.t - pad), b = Math.min(B, k.done + pad), l = win.at(-1); if (l && a <= l.b) { l.b = Math.max(l.b, b); l.ms += W; } else win.push({a, b, ms: W}); }
  const segs = []; let x = A;
  for (const w of win) { if (w.a > x) segs.push({a: x, b: w.a}); segs.push(w); x = w.b; }
  if (x < B) segs.push({a: x, b: B});
  const gap = segs.filter(g => g.ms == null), gapLen = gap.reduce((n, g) => n + g.b - g.a, 0), rest = Math.max(T * .3, T - win.reduce((n, w) => n + w.ms, 0));
  if (gap.length) gap.forEach(g => { g.ms = rest * (g.b - g.a) / gapLen; });
  else { const tot = win.reduce((n, w) => n + w.ms, 0); win.forEach(w => { w.ms = w.ms * T / tot; }); } // 窗口盖满全程：整段时间按比例分给窗口，总长仍是 T
  const setBtn = on => { pb.querySelector('svg').innerHTML = ICON[on ? 'pause' : 'play']; pb.querySelector('span').textContent = on ? '暂停' : (o.playLabel || '播放'); };
  const stop = () => { st.playing = false; cancelAnimationFrame(st.raf); clearTimeout(st.raf); setBtn(false); };
  const frame = ts => {
    if (!st.playing) return;
    let dt = Math.max(0, ts - st.last), n = st.t; st.last = ts;
    while (dt > 0 && n < B) {
      const g = segs.find(s => n >= s.a && n < s.b) || segs.at(-1), rate = (g.b - g.a) / Math.max(1, g.ms), need = (g.b - n) / rate;
      if (dt < need) { n += dt * rate; dt = 0; } else { n = g.b; dt -= need; }
    }
    draw(n);
    if (n >= B) { stop(); return; }
    st.raf = requestAnimationFrame(frame);
  };
  const stepPlay = () => { const seq = [...K.map(k => k.done), B]; let k = seq.findIndex(x => x > st.t); if (k < 0) k = 0; const go = () => { if (!st.playing) return; draw(seq[k++]); if (k >= seq.length) { stop(); return; } st.raf = setTimeout(go, o.hold ?? 1600); }; go(); };
  const play = () => { if (st.t >= B) draw(A); st.playing = true; setBtn(true); if (reduce) { stepPlay(); return; } st.last = performance.now(); st.raf = requestAnimationFrame(frame); };
  document.addEventListener('visibilitychange', () => { if (!document.hidden) st.last = performance.now(); });
  pb.addEventListener('click', () => st.playing ? stop() : play());
  q('[data-a=replay]').addEventListener('click', () => { stop(); draw(A); play(); });
  wrap.querySelectorAll('[data-j]').forEach(b => b.addEventListener('click', () => { stop(); draw(K[+b.dataset.j].done); }));
  range.addEventListener('input', () => { stop(); draw(+range.value); });
  draw(B);
  if (o.autoplay) onceVisible(host, () => { draw(A); play(); }, .45);
  return {seek: t => { stop(); draw(t); }, play, stop};
};

/* 报告自己的脚本（现画的交互场景等）写在 RK.ready 里：等页面和画板都准备好再跑 */
RK.ready = fn => { document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', fn) : fn(); };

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
  host.className = 'viz' + (fig.dataset.frame === 'none' ? '' : ' frame');
  fig.insertBefore(host, fig.querySelector('figcaption'));
  try {
    const js = fig.querySelector('script[type="application/json"]');
    if (!js) throw new Error('缺少数据：<script type="application/json">');
    if (!RK[type]) throw new Error('没有这个组件');
    RK[type](host, JSON.parse(js.textContent), fig);
  } catch (e) { host.className = 'viz'; host.innerHTML = `<p class="rk-err">组件 ${esc(type)} 画不出来：${esc(e.message)}</p>`; console.error(type, e); }
};
const boot = () => { background(); navigation(); document.querySelectorAll('figure[data-board]').forEach(boardify); document.querySelectorAll('[data-viz]').forEach(mount); };
document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', boot) : boot();
})();
