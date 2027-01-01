// The hand: pre-rendered frames of one flick, placed so the pencil tip lands on real text.
(() => {
const D = window.HAND, $ = s => document.querySelector(s);
const hero = $('.hero'), sheet = $('#sheet'), svg = $('.marks'), box = $('#hand'), note = $('#note');
if (!D || !hero) return;
const still = matchMedia('(prefers-reduced-motion: reduce)');
const SAY = {
  tree: ['bad', 'Not supported', 'The source is about birds and measures no temperatures.', '[1], word for word', 'counts bird species in city parks and does not measure temperature', 1],
  every: ['warn', 'Partly supported', 'The gain is for read-heavy workloads only, not every workload.', '[2], word for word', 'On write-heavy workloads we observed no measurable improvement.', 1],
  ok: ['good', 'Traced', 'Agrees with one result, after rounding.', 'eval.csv, row 3', 'accuracy = 0.8423'],
  val: ['bad', 'Wrong context', '85.2% exists, but it is the validation score. The sentence says test.', 'train.log, line 1', 'val_accuracy = 0.8519'],
  none: ['bad', 'Not found', 'No result rounds to 0.812. The sentence points to another value.', 'eval.csv, row 4', 'f1 = 0.8655'],
};
const n = D.tips.length, frames = D.tips.map((_, i) => { const m = new Image(); m.src = `assets/hand/${String(i).padStart(2, '0')}.webp`; return m; });
const cv = document.createElement('canvas'), cx = cv.getContext('2d');
let W = 0, turn = 0, cur = null, run = 0, shown = -1;
const st = { x: 0, y: 0, a: .4 };

function size() {
  const small = innerWidth <= 900;
  W = small ? Math.min(760, Math.max(560, innerWidth * 1.35)) : Math.min(1240, Math.max(820, innerWidth * .68));
  turn = (small ? 74 : 6) * Math.PI / 180;
  box.style.setProperty('--hw', W + 'px');
  const r = Math.min(devicePixelRatio || 1, 2), w = Math.min(D.w, Math.round(W * r));
  if (cv.width !== w) { cv.width = w; cv.height = Math.round(w * D.h / D.w); shown = -1; }
}
function draw() {
  let i = Math.round(Math.max(0, Math.min(1, st.a)) * (n - 1));
  if (!frames[i].complete || !frames[i].naturalWidth) i = frames.findIndex(f => f.complete && f.naturalWidth);
  if (i < 0) return;
  if (i !== shown) { cx.clearRect(0, 0, cv.width, cv.height); cx.drawImage(frames[i], 0, 0, cv.width, cv.height); shown = i; }
  // interpolate the tip between frames so it never slips off the line
  const f = Math.max(0, Math.min(1, st.a)) * (n - 1), t = D.tips[i], h = W * D.h / D.w;
  const tx = t[0] * W, ty = t[1] * h, c = Math.cos(turn), s = Math.sin(turn);
  box.style.transform = `translate(${st.x - (tx * c - ty * s)}px,${st.y - (tx * s + ty * c)}px) rotate(${turn}rad)`;
}
// a pencil stroke under each line of the marked words, slightly uneven
function strokes(btn) {
  const o = sheet.getBoundingClientRect(), h = hero.getBoundingClientRect(), out = [];
  const rects = [...btn.querySelector('.mk').getClientRects()].filter(r => r.width > 3);
  for (const r of rects) {
    const x0 = r.left - o.left - 2, x1 = r.right - o.left + 3, y = r.bottom - o.top - r.height * .06;
    const pts = [], k = Math.max(4, Math.round((x1 - x0) / 9));
    for (let i = 0; i <= k; i++) pts.push([x0 + (x1 - x0) * i / k, y + Math.sin(i * .55 + x0) * .9 - i / k * 2.4]);
    out.push({ pts, ox: o.left - h.left, oy: o.top - h.top });
  }
  return out;
}
const path = p => 'M' + p.map(q => q.map(v => v.toFixed(1)).join(' ')).join('L');
const tween = (ms, f, id) => new Promise(ok => {
  const t0 = performance.now();
  (function step(t) { if (id !== run) return ok(false); const p = Math.max(0, Math.min(1, (t - t0) / ms)); f(p); draw(); p < 1 ? requestAnimationFrame(step) : ok(true); })(t0);
});
const io = p => p < .5 ? 2 * p * p : 1 - (2 - 2 * p) ** 2 / 2, out = p => 1 - (1 - p) ** 3, mix = (a, b, p) => a + (b - a) * p;

function say(k) {
  const [m, v, why, where, text, q] = SAY[k];
  note.querySelector('.m').dataset.m = m; note.querySelector('b').textContent = v;
  note.querySelector('.why').textContent = why; note.querySelector('.src span').textContent = where;
  note.querySelector('code').textContent = text; note.querySelector('.src').classList.toggle('quote', !!q);
}
const REST = { x: 16, y: 5, a: .62 };
async function point(btn, instant) {
  const id = ++run; cur = btn; size();
  const S = strokes(btn), last = S[S.length - 1], e = last.pts[last.pts.length - 1];
  svg.replaceChildren();
  const add = () => { const p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('stroke-width', '3.4'); svg.append(p); return p; };
  document.querySelectorAll('.claim').forEach(b => b.setAttribute('aria-pressed', b === btn));
  if (instant || still.matches) {
    S.forEach(s => add().setAttribute('d', path(s.pts))); say(btn.dataset.k);
    st.x = e[0] + last.ox + REST.x; st.y = e[1] + last.oy + REST.y; st.a = REST.a; draw(); return;
  }
  const f = S[0], x0 = f.pts[0][0] + f.ox, y0 = f.pts[0][1] + f.oy, a = { ...st };
  // drift over with the wrist cocked
  if (!await tween(520, p => { const q = io(p); st.x = mix(a.x, x0 + 46, q); st.y = mix(a.y, y0 - 58, q) - Math.sin(p * 3.14) * 16; st.a = mix(a.a, .02, q); }, id)) return;
  if (!await tween(110, () => {}, id)) return;
  // the flick
  if (!await tween(230, p => { const q = p < .8 ? 1.06 * out(p / .8) : mix(1.06, 1, (p - .8) / .2); st.x = mix(x0 + 46, x0, q); st.y = mix(y0 - 58, y0, Math.min(q, 1)); st.a = Math.min(1, q * .92); }, id)) return;
  say(btn.dataset.k);
  for (const s of S) {
    const el = add(), k = s.pts.length - 1;
    if (s !== f) { const b = { ...st }; if (!await tween(170, p => { st.x = mix(b.x, s.pts[0][0] + s.ox, io(p)); st.y = mix(b.y, s.pts[0][1] + s.oy, io(p)) - Math.sin(p * 3.14) * 8; }, id)) return; }
    if (!await tween(120 + 20 * k, p => {
      const u = io(p) * k, i = Math.min(k - 1, Math.floor(u)), q = [0, 1].map(j => mix(s.pts[i][j], s.pts[i + 1][j], u - i));
      el.setAttribute('d', path([...s.pts.slice(0, i + 1), q])); st.x = q[0] + s.ox; st.y = q[1] + s.oy; st.a = mix(.92, .74, p);
    }, id)) return;
  }
  const b = { ...st };
  await tween(480, p => { const q = out(p); st.x = mix(b.x, e[0] + last.ox + REST.x, q); st.y = mix(b.y, e[1] + last.oy + REST.y, q); st.a = mix(b.a, REST.a, q); }, id);
}
const claims = [...document.querySelectorAll('.claim')], by = k => claims.find(b => b.dataset.k === k);
claims.forEach(b => b.addEventListener('click', () => { touched = true; point(b); }));
let touched = false, w0 = innerWidth;
addEventListener('resize', () => { if (cur && innerWidth !== w0) { w0 = innerWidth; point(cur, true); } });

const ready = m => m.decode ? m.decode().catch(() => {}) : new Promise(r => m.complete ? r() : (m.onload = m.onerror = r));
(async () => {
  await Promise.all([document.fonts ? document.fonts.ready : 0, ready(frames[Math.round(REST.a * (n - 1))])]);
  size(); box.replaceChildren(cv); box.classList.add('on');
  const first = new URLSearchParams(location.search).get('mark');
  if (still.matches || first) return point(by(first) || by('val'), true);
  const h = hero.getBoundingClientRect(), o = sheet.getBoundingClientRect();
  st.x = o.left - h.left + o.width * .62; st.y = o.top - h.top + 40; st.a = .1; draw();
  await Promise.all(frames.map(ready));
  if (touched) return;
  await point(by('every'));                       // two marks, once, then it rests
  await new Promise(r => setTimeout(r, 1500));
  if (!touched) point(by('val'));
})();
})();
