"use strict";
// Press: verdict marks, the printed stage and the colour wash.
const FRAME = "M1 1h14v14H1zM2.5 2.5v11h11v-11z";
const MARK = {
  bad: "M1 1h14v14H1zM4.6 5.7 6.9 8 4.6 10.3 5.7 11.4 8 9.1 10.3 11.4 11.4 10.3 9.1 8 11.4 5.7 10.3 4.6 8 6.9 5.7 4.6z",
  warn: FRAME + "M4 4v8h8z",
  unsure: FRAME + "M4 7.2h1.6v1.6H4zM7.2 7.2h1.6v1.6H7.2zM10.4 7.2H12v1.6h-1.6z",
  good: FRAME + "M4.3 8.1 5.4 7 7.2 8.8 10.6 5.1 11.7 6.2 7.2 11z",
};
function mark(kind) {
  const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg"), path = document.createElementNS(ns, "path");
  svg.setAttribute("viewBox", "0 0 16 16"); svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", MARK[kind]); path.setAttribute("fill", "currentColor"); path.setAttribute("fill-rule", "evenodd");
  svg.append(path);
  return svg;
}

// 4 by 4 ordered dither. A dot prints where the tone is stronger than its threshold.
const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5].map((n) => (n + 0.5) / 16);
const threshold = (x, y) => BAYER[(y % 4) * 4 + x % 4];
const calmMotion = matchMedia("(prefers-reduced-motion: reduce)");
function inkOf(node, name) {
  const hex = getComputedStyle(node).getPropertyValue("--" + name).trim().slice(1);
  return [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16));
}

/* One canvas pixel per printed dot, scaled up by CSS. The canvas covers its flooded band, edge to edge.
   scene({cols, rows, cell, at}) returns tone(x, y): above 0 prints in white, below 0 in the overprint ink,
   0 stays clear and undefined takes the background shade.
   at(element) gives that element's box in dots. The first drawing develops like a print; later ones are
   immediate. Ink gathers under the pointer, always in the dark ink so that white text stays readable. */
function stage(canvas, scene) {
  const host = canvas.parentElement, ctx = canvas.getContext("2d");
  let cols = 0, rows = 0, cell = 4, tones = null, level = 0, frame = 0, glow = 0, wanted = 0, px = 0, py = 0;
  function measure() {
    const box = host.getBoundingClientRect(), wide = document.documentElement.clientWidth;
    cell = wide < 704 ? 3 : 4;
    cols = Math.ceil(wide / cell); rows = Math.ceil(box.height / cell);
    if (!box.width || !rows) { tones = null; return false; }
    canvas.width = cols; canvas.height = rows;
    Object.assign(canvas.style, {left: -box.left + "px", width: cols * cell + "px", height: rows * cell + "px"});
    const at = (el) => {
      const r = el.getBoundingClientRect();
      return {x0: Math.round(r.left / cell), y0: Math.round((r.top - box.top) / cell), x1: Math.round(r.right / cell), y1: Math.round((r.bottom - box.top) / cell)};
    };
    const tone = scene({cols, rows, cell, at});
    tones = new Float32Array(cols * rows);
    for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
      // a corner of overprint gives the flat colour some depth
      const shade = Math.max(0, x / cols * 0.6 + y / rows * 0.8 - 0.86) * 0.95;
      tones[y * cols + x] = tone(x, y) ?? -shade;
    }
    return true;
  }
  function draw() {
    if (!tones) return;
    const image = ctx.createImageData(cols, rows), light = inkOf(host, "on-flood"), dark = inkOf(host, "overprint");
    const reach = 92 / cell;
    for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
      const i = y * cols + x;
      let tone = tones[i];
      if (glow > 0.01 && tone <= 0) {
        const near = 1 - Math.hypot(x - px, y - py) / reach;
        if (near > 0) tone = Math.min(tone, -near * glow * 0.8);
      }
      if (Math.abs(tone) * level <= threshold(x, y)) continue;
      image.data.set(tone > 0 ? light : dark, i * 4);
      image.data[i * 4 + 3] = 255;
    }
    ctx.putImageData(image, 0, 0);
  }
  function step(now) {
    frame = 0;
    if (started) level = 1 - (1 - Math.min(1, (now - started) / 800)) ** 3;
    if (level >= 1) started = 0;
    glow += (wanted - glow) * 0.16;
    if (Math.abs(wanted - glow) < 0.01) glow = wanted;
    draw();
    if (started || glow !== wanted) run();
  }
  function run() { if (!frame) frame = requestAnimationFrame(step); }
  let started = 0, developed = false;
  const redraw = () => { if (measure()) draw(); };
  new ResizeObserver(() => {
    if (!measure()) return;
    if (developed || calmMotion.matches) { level = 1; started = 0; draw(); } else { started = performance.now(); run(); }
    developed = true;
  }).observe(host);
  host.addEventListener("pointermove", (e) => {
    if (e.pointerType !== "mouse" || calmMotion.matches) return;
    px = e.clientX / cell; py = (e.clientY - host.getBoundingClientRect().top) / cell; wanted = 1; run();
  });
  host.addEventListener("pointerleave", () => { wanted = 0; run(); });
  document.fonts.ready.then(() => { if (developed) redraw(); });
  return redraw;
}

/* The wash: the flood runs down over the whole page, the page changes underneath, and it lifts off again.
   Never holds up the work: without animation frames (a hidden tab, Reduce Motion) it just finishes. */
function wash() {
  let sheet = null;
  function sweep(ms, covering) {
    if (calmMotion.matches || document.hidden) return Promise.resolve();
    const edge = [...document.querySelectorAll(".flood.runs")].find((n) => n.getClientRects().length);
    const top = Math.max(0, Math.floor(edge ? edge.getBoundingClientRect().bottom : 0)), cell = 8;
    const tall = innerHeight - top;
    if (tall <= 0) return Promise.resolve();
    const cols = Math.ceil(innerWidth / cell), rows = Math.ceil(tall / cell), canvas = document.createElement("canvas"), ctx = canvas.getContext("2d");
    canvas.className = "wash"; canvas.width = cols; canvas.height = rows; canvas.setAttribute("aria-hidden", "true");
    Object.assign(canvas.style, {top: top + "px", width: cols * cell + "px", height: rows * cell + "px"});
    const colour = inkOf(document.documentElement, "flood");
    const paint = (t) => {
      const image = ctx.createImageData(cols, rows), have = covering ? t : 1 - t;       // how much is covered, from the top
      for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
        if (have * 1.5 - y / rows * 0.5 - 0.001 < threshold(x, y)) continue;
        const i = (y * cols + x) * 4;
        image.data.set(colour, i); image.data[i + 3] = 255;
      }
      ctx.putImageData(image, 0, 0);
    };
    paint(0);
    if (sheet) sheet.remove();
    sheet = canvas;
    document.body.append(canvas);
    return new Promise((done) => {
      const start = performance.now(), end = () => { if (!covering) canvas.remove(); done(); };
      const spare = setTimeout(end, ms + 400);
      const step = (now) => {
        const t = Math.min(1, Math.max(0, (now - start) / ms));
        paint(t * t * (3 - 2 * t));
        if (t < 1) requestAnimationFrame(step); else { clearTimeout(spare); end(); }
      };
      requestAnimationFrame(step);
    });
  }
  return {cover: () => sweep(320, true), lift: () => sweep(720, false), clear: () => { if (sheet) sheet.remove(); sheet = null; }};
}

/* The strip above the results: one tile for each item, in the order of the paper. A shortcut for the mouse;
   the list below says the same, so it is hidden from assistive tech and skipped by the keyboard. */
function strip(list, items, go) {
  list.classList.toggle("dense", items.length > 48);
  list.replaceChildren(...items.map((item, i) => {
    const li = document.createElement("li"), a = document.createElement("a");
    li.className = "v-" + item.kind; li.style.setProperty("--i", i);
    a.href = "#" + item.id; a.tabIndex = -1; a.title = item.title; a.textContent = item.label;
    a.onclick = (e) => { e.preventDefault(); go(item); };
    li.append(a);
    return li;
  }));
}
function goTo(node) {
  node.scrollIntoView({block: "start", behavior: calmMotion.matches ? "auto" : "smooth"});
  node.classList.add("hit"); setTimeout(() => node.classList.remove("hit"), 1600);
}
