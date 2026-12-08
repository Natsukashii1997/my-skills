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

/* ---------- 一天的场景：时间指针走过 24 小时，柱子随时间点亮，到点推送卡片 ---------- */
RK.dayline = (h, s) => {
  need(s, ['hours', 'moments']);
  const H = s.hours; if (!Array.isArray(H) || H.length !== 24) throw new Error('hours 要正好 24 个数');
  const toMin = t => { const [a, b] = String(t).split(':').map(Number); return a * 60 + (b || 0); };
  const M = s.moments.map((m, i) => ({...m, i, min: toMin(m.t)}));
  const mx = Math.max(...H), pk = new Set(s.peaks || []), unit = s.unit || '条', total = H.reduce((a, b) => a + b, 0);
  let night = '';
  if (s.night) {
    const [a, b] = s.night, sum = H.reduce((t, v, i) => t + ((i >= a || i < b) ? v : 0), 0);
    night = `<div class="dl-nt" style="left:0;width:${pct(b, 24)}"></div><div class="dl-nt" style="left:${pct(a, 24)};right:0"></div><span class="dl-ntl" style="left:0">${esc(s.nightLabel || '夜间')} ${a}–${String(b).padStart(2, '0')} 时 · ${sum} ${esc(unit)}</span>`;
  }
  h.innerHTML = `<div class="dl">
    <div class="dl-top"><div class="dl-clock"><b>24:00</b><span>${esc(s.counter || '已来信')} <em>${total.toLocaleString('zh-CN')}</em> ${esc(unit)}</span></div>
      <div class="dl-ctl"><button class="btn pri" type="button" data-a="play">${icon('play')}<span>播放这一天</span></button><button class="btn" type="button" data-a="replay">${icon('redo')}重播</button><input type="range" min="0" max="1440" step="5" value="1440" aria-label="拖动时间"></div></div>
    <div class="dl-body"><div class="dl-chart">
      <div class="fh"><b>${esc(s.title || '')}</b><span class="lg"><span><i style="background:#59626E"></i>已过的时段</span><span><i style="background:var(--acc)"></i>当天尖峰</span><span><i style="background:var(--bar)"></i>还没到</span></span></div>
      <div class="dl-plot" role="img" aria-label="${esc(s.aria || '')}">${night}<div class="dl-cols">${H.map((v, i) => `<div class="dl-c${pk.has(i) ? ' pk' : ''}"><i style="height:${(v / mx * 100).toFixed(2)}%"></i>${pk.has(i) ? `<em style="bottom:${(v / mx * 100).toFixed(2)}%"><span class="hh">${i} 时 </span>${v}</em>` : ''}</div>`).join('')}</div><div class="dl-cur" style="left:100%;opacity:0"></div></div>
      <div class="dl-ax">${H.map((_, i) => `<span>${i % 3 === 0 ? i : ''}</span>`).join('')}</div>
      <div class="dl-mkrow">${M.map(m => `<span class="dl-mk in" style="left:${pct(m.min, 1440)}">${m.i + 1}</span>`).join('')}</div>
    </div><div class="dl-feed"><p class="h5">${esc(s.feedTitle || '工作台推送')}<span>${M.length} 张</span></p><ol class="dl-cards">${M.map(m => `<li class="dl-card in"><p class="h6"><span class="n">${m.i + 1}</span><time>${esc(m.t)}</time>${esc(m.title)}</p>${m.sub ? `<p class="sub">${esc(m.sub)}</p>` : ''}<ul>${(m.lines || []).map(l => `<li>${esc(l)}</li>`).join('')}</ul>${m.fact ? `<p class="fact">${esc(m.fact)}</p>` : ''}</li>`).join('')}</ol></div></div></div>`;
  const q = sel => h.querySelector(sel), cols = [...h.querySelectorAll('.dl-c')], cards = [...h.querySelectorAll('.dl-card')], mks = [...h.querySelectorAll('.dl-mk')];
  const clock = q('.dl-clock b'), cnt = q('.dl-clock em'), cur = q('.dl-cur'), range = q('input[type=range]'), pb = q('[data-a=play]');
  const st = {m: 1440, playing: false, raf: 0, last: 0, hold: 0};
  const update = m => {
    m = Math.max(0, Math.min(1440, m)); st.m = m;
    clock.textContent = m >= 1440 ? '24:00' : `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(Math.floor(m % 60)).padStart(2, '0')}`;
    let c = 0; H.forEach((v, i) => { const a = i * 60; if (m >= a + 60) c += v; else if (m > a) c += v * (m - a) / 60; });
    cnt.textContent = Math.round(c).toLocaleString('zh-CN');
    cols.forEach((el, i) => { el.classList.toggle('past', m >= (i + 1) * 60); el.classList.toggle('now', m < 1440 && m >= i * 60 && m < (i + 1) * 60); });
    cur.style.left = pct(m, 1440); cur.style.opacity = m >= 1440 ? 0 : 1;
    let last = -1;
    M.forEach((mo, j) => { const on = m >= mo.min; if (on) last = j; cards[j].classList.toggle('in', on); mks[j].classList.toggle('in', on); });
    cards.forEach((el, j) => el.classList.toggle('cur', j === last && m < 1440));
    range.value = m;
  };
  const speed = 1440 / ((s.seconds || 18) * 1000);
  const setBtn = on => { pb.querySelector('svg').innerHTML = ICON[on ? 'pause' : 'play']; pb.querySelector('span').textContent = on ? '暂停' : '播放这一天'; };
  const stop = () => { st.playing = false; cancelAnimationFrame(st.raf); clearTimeout(st.raf); setBtn(false); };
  const pop = j => { if (reduce) return; const el = cards[j]; el.classList.remove('pop'); void el.offsetWidth; el.classList.add('pop'); };
  const frame = t => {
    if (!st.playing) return;
    const dt = Math.min(64, t - st.last); st.last = t;
    if (st.hold > 0) st.hold -= dt;
    else {
      const prev = st.m; let next = prev + dt * speed;
      const hit = M.find(mo => mo.min > prev && mo.min <= next);
      if (hit) { next = hit.min; st.hold = s.hold ?? 1200; }
      update(next); if (hit) pop(hit.i);
      if (next >= 1440) { stop(); return; }
    }
    st.raf = requestAnimationFrame(frame);
  };
  // 减少动态效果：不连续扫过，直接逐个跳到推送时刻，每处停一下
  const stepPlay = () => { const seq = [...M.map(mo => mo.min), 1440]; let k = 0; const go = () => { if (!st.playing) return; update(seq[k++]); if (k >= seq.length) { stop(); return; } st.raf = setTimeout(go, s.hold ?? 1200); }; go(); };
  const play = () => { if (st.m >= 1440) update(0); st.playing = true; setBtn(true); if (reduce) { stepPlay(); return; } st.last = performance.now(); st.raf = requestAnimationFrame(frame); };
  pb.addEventListener('click', () => st.playing ? stop() : play());
  q('[data-a=replay]').addEventListener('click', () => { stop(); update(0); play(); });
  range.addEventListener('input', () => { stop(); update(+range.value); });
  update(1440);
  onceVisible(h, () => { update(0); play(); }, .45);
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
  host.className = 'viz' + (type.startsWith('mock-') || fig.dataset.frame === 'none' ? '' : ' frame');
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
