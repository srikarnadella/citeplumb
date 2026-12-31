"use strict";
// Everything that comes from a file is put on the page with textContent only.
const $ = (id) => document.getElementById(id);
const token = location.hash.slice(1) || sessionStorage.getItem("token") || "";
if (token) sessionStorage.setItem("token", token);
history.replaceState(null, "", "/");

const LIMIT = 40 * 1024 * 1024;
const LABEL = {not_supported: "Not supported", partly: "Partly supported", couldnt_check: "Couldn't check", supported: "Supported",
  "wrong context": "Wrong context", "not found": "Not found", ambiguous: "Ambiguous", traced: "Traced"};
const LEVEL = {not_supported: "bad", "wrong context": "bad", partly: "warn", "not found": "warn",
  couldnt_check: "unsure", ambiguous: "unsure", supported: "good", traced: "good"};
const LEVELS = ["bad", "warn", "unsure", "good"];
let paper = new Map(), sources = new Map(), results = new Map(), plan = null, claude = "unasked", report = null, items = [], filter = "all";
let generation = 0;

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function show(id, yes = true) { $(id).hidden = !yes; }
function fail(message) {
  $("error").textContent = message;
  show("error", Boolean(message));
  if (message) $("error").focus();
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      headers: {"X-Citeplumb-Token": token, "Content-Type": "application/json"},
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("citeplumb is not running any more. Start it again, and use the page it opens.");
  }
  if (response.status === 403) throw new Error("This page is from an earlier run. Start citeplumb again and use the page it opens.");
  if (!response.ok) throw new Error((await response.json()).error || "Something went wrong.");
  return response;
}

async function checkClaude() {
  const box = $("claude");
  try { claude = (await (await api("/api/status")).json()).state; }
  catch (e) { fail(e.message); return; }
  box.replaceChildren();
  show("claude", claude !== "ready");
  if (claude === "ready") { updateRun(); return; }
  const say = (strong, rest, command) => {
    const p = el("p");
    p.append(el("strong", strong), " " + rest);
    box.append(p);
    if (command) box.append(el("code", command));
  };
  if (claude === "missing") {
    say("Claude Code is not installed.", "it reads your sources for the citation check. Open Terminal, run this, then run claude and sign in:", "curl -fsSL https://claude.ai/install.sh | bash");
  } else if (claude === "signed_out") {
    say("Claude Code is not signed in.", "Open Terminal, run this, and follow the steps:", "claude auth login");
  } else {
    say("Could not tell whether Claude Code is signed in.", "You can still run. If checks fail, open Terminal, run claude, and sign in. An old version may need: claude update");
  }
  const again = el("button", "Check again");
  again.type = "button";
  again.onclick = checkClaude;
  box.append(again, el("span", "The number check and the example work without it.", "mute"));
  updateRun();
}

function listFiles() {
  for (const [map, id] of [[paper, "paper-list"], [sources, "source-list"], [results, "result-list"]]) {
    $(id).replaceChildren(...[...map.keys()].map((name) => el("li", name)));
  }
  show("clear", paper.size + sources.size + results.size > 0);
}

function addFiles(map, files) {
  const wanted = map === paper ? /\.(tex|latex|ltx|md|markdown|bib)$|^citeplumb-aliases\.json$/i : map === sources ? /\.(pdf|txt|md)$/i : /\.(csv|tsv|json|jsonl|log|txt|out)$/i;
  const skipped = [];
  let added = 0;
  for (const {path, file} of files) {
    const name = map === results ? path : file.name;
    if (wanted.test(name) && !/(^|\/)\./.test(path)) { map.set(name, file); added++; }
    else skipped.push(name);
  }
  listFiles();
  // a folder holds all sorts of files, so say so only if nothing in it was of use
  fail(skipped.length && (map !== results || !added) ? `Not added (wrong kind of file for this box): ${skipped.join(", ")}` : "");
  if ([...paper.keys()].some((n) => !/\.(bib|json)$/i.test(n))) prepare({});
  else if (paper.size && !skipped.length) fail("Now add your paper too: a .tex or .md file.");
}

// drop the shared top folder, so that file names match the command line
function shared(map) {
  const all = [...map], top = all.length ? all[0][0].split("/")[0] + "/" : "";
  return all.every(([name]) => name.startsWith(top)) && top !== "/" && all[0]?.[0].includes("/") ? all.map(([name, file]) => [name.slice(top.length), file]) : all;
}

function encode([name, file]) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve({name, data: reader.result.slice(reader.result.indexOf(",") + 1)});
    reader.onerror = () => reject(new Error(`Could not read ${file.name}. Try choosing it instead.`));
    reader.readAsDataURL(file);
  });
}

async function prepare(extra) {
  const mine = ++generation;
  show("plan", false); show("results", false);
  try {
    let body = extra;
    if (!extra.example) {
      const all = [...paper.values(), ...sources.values(), ...results.values()];
      if (all.reduce((sum, f) => sum + f.size, 0) > LIMIT) throw new Error("Those files are over 40 MB in total. Remove some files.");
      body = {...extra, paper: await Promise.all([...paper].map(encode)),
              sources: await Promise.all([...sources].map(encode)), results: await Promise.all(shared(results).map(encode))};
    }
    const result = await (await api("/api/prepare", body)).json();
    if (mine !== generation) return;
    plan = result;
    renderPlan();
  } catch (e) {
    if (mine === generation) fail(e.message);
  }
}

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

function calls() {
  const n = plan.with_file + ($("fetch").checked && !plan.example ? plan.with_fetch : 0);
  return Math.min(n, Math.max(0, Number($("max-calls").value) || 0));
}

function updateRun() {
  if (!plan) return;
  const n = calls(), readable = plan.with_file + ($("fetch").checked ? plan.with_fetch : 0);
  const blocked = !plan.example && (claude === "missing" || claude === "signed_out");
  const cites = $("do-cites"), numbers = $("do-numbers");
  $("cites-text").textContent = !plan.checks ? "None found in this paper." : `${plan.checks} found. ` + (blocked ? "Needs Claude Code, see below."
    : `Up to ${plural(n, "Claude call")}.` + (readable > n ? ` The limit leaves ${readable - n} unchecked; raise it in Settings.` : "")
      + (plan.can_cite ? "" : " Without a .bib or sources, all would come back as couldn't check."));
  $("numbers-text").textContent = !plan.result_files ? "Add your results to check these." : plan.numbers
    ? `${plan.numbers} found, against ${plural(plan.result_files, "results file")}. No Claude calls.` : "No result numbers found in this paper.";
  cites.disabled = !plan.checks || blocked;
  numbers.disabled = !plan.result_files || !plan.numbers;
  if (cites.disabled) cites.checked = false;
  if (numbers.disabled) numbers.checked = false;
  $("run").disabled = !cites.checked && !numbers.checked;
  $("plan-side").hidden = !cites.checked;
  show("versions", numbers.checked && (plan.versions || []).length > 0);
}

function renderPlan() {
  show("plan");
  const downloads = plan.sources.filter((s) => s.how === "fetch").length;
  show("fetch-row", downloads > 0);
  $("fetch-text").textContent = `Download ${plural(downloads, "missing source")} from arXiv or open-access sites. Only the paper's address is requested.`;
  $("main").replaceChildren(...plan.papers.map((name) => new Option(name, name, false, name === plan.main)));
  show("main-row", plan.papers.length > 1);

  $("do-cites").checked = plan.example || plan.can_cite;
  $("do-numbers").checked = plan.numbers > 0;
  const notes = [...plan.warnings];
  if (plan.checks && !plan.bib.length) notes.push("No .bib file added, so nothing can be downloaded and titles are unknown.");
  if (plan.unmatched.length) notes.push(`These source files match no citation key, so they will not be used: ${plan.unmatched.join(", ")}`);
  $("notes").replaceChildren(...notes.map((n) => el("li", n)));

  const versions = plan.versions || [];
  const tick = (name) => {
    const label = el("label", undefined, "check"), box = el("input");
    box.type = "checkbox";
    box.value = name;
    label.append(box, el("code", name));
    return label;
  };
  $("version-list").replaceChildren(...versions.slice(0, 8).map(tick));
  if (versions.length > 8) {
    const more = el("details");
    more.append(el("summary", `${versions.length - 8} more`), ...versions.slice(8).map(tick));
    $("version-list").append(more);
  }
  const missing = plan.sources.filter((s) => s.how === "none");
  const box = $("missing");
  box.replaceChildren();
  if (missing.length && !plan.example) {
    box.append(el("p", `${plural(missing.length, "source")} not available. Attach a file, or these will show as "couldn't check".`));
    for (const item of missing) {
      const row = el("div", undefined, "need"), info = el("div"), button = el("button", "Attach file");
      info.append(el("code", item.key), el("div", item.title || (item.in_bib ? "" : "Not found in your .bib"), "mute"));
      button.type = "button";
      button.setAttribute("aria-label", `Attach file for ${item.key}`);
      button.onclick = () => attach(item);
      row.append(info, button);
      box.append(row);
    }
  }
  updateRun();
  if (plan.example) { show("plan", false); run(); return; }        // nothing to decide, so go straight to the results
  $("plan-h").focus({preventScroll: true});
  $("plan").scrollIntoView({block: "nearest"});
}

function attach(item) {
  const input = el("input");
  input.type = "file";
  input.accept = ".pdf,.txt,.md";
  input.onchange = () => {
    const file = input.files[0];
    if (!file) return;
    const suffix = (file.name.match(/\.(pdf|txt|md)$/i) || [".txt"])[0].toLowerCase();
    const name = item.filename + suffix;
    sources.set(name, new File([file], name));
    addFiles(sources, []);
  };
  input.click();
}

function lock(running) {
  for (const id of ["paper-input", "source-input", "folder-input", "result-input", "pick-folder", "pick-files", "example", "clear", "run"]) $(id).disabled = running;
}

async function run() {
  fail("");
  lock(true);
  try {
    await api("/api/start", {job: plan.job, citations: $("do-cites").checked, numbers: $("do-numbers").checked, model: $("model").value, fetch: $("fetch").checked,
                             max_calls: Number($("max-calls").value),
                             runs: [...document.querySelectorAll("#version-list input:checked")].map((box) => box.value)});
  } catch (e) { lock(false); updateRun(); fail(e.message); return; }
  await colour.cover();
  for (const id of ["hero", "plan", "add", "claude", "help"]) show(id, false);
  show("progress"); drawProgress(0, 1);
  window.scrollTo(0, 0); colour.clear();
  shownAt = performance.now();
  $("bar").value = 0; $("current").textContent = "Starting"; $("stop").disabled = false;
  $("progress-h").focus({preventScroll: true});
  poll(plan.job);
}

let shownAt = 0;
async function poll(job) {
  let status;
  try { status = await (await api(`/api/job/${job}`)).json(); }
  catch (e) { finish(); showForm(); show("plan"); fail(e.message); return; }
  if (status.state === "running") {
    $("bar").max = status.total || 1;
    $("bar").value = Math.max(0, status.done - 1);
    drawProgress(status.done, status.total || 1);
    $("current").textContent = status.stopping ? "Stopping after the current step"
      : status.total ? `${status.done} of ${status.total}: ${status.judging ? "asking Claude about" : "getting"} ${status.current}` : "Tracing the numbers";
    setTimeout(() => poll(job), 500);
    return;
  }
  // a quick run still shows what it did, instead of a flash
  const rest = 900 - (performance.now() - shownAt);
  if (status.state === "done" && rest > 0 && !calmMotion.matches) {
    $("bar").max = $("bar").value = status.total || 1; drawProgress(status.total || 1, status.total || 1);
    $("current").textContent = `${status.done} of ${status.total}`;
    await new Promise((ok) => setTimeout(ok, rest));
  }
  finish();
  if (status.state === "failed") { showForm(); show("plan"); fail(`The check stopped: ${status.error}`); return; }
  report = status.report;
  filter = "all";
  items = order(report);
  $("results").classList.add("reveal");
  show("help"); renderResults();
  colour.lift();
  // the printing-in happens once, not again on every filter
  setTimeout(() => $("results").classList.remove("reveal"), 2600);
}

function finish() { lock(false); show("progress", false); updateRun(); }
function showForm() {
  show("results", false); show("hero"); show("add"); show("help");
  show("claude", claude !== "ready" && claude !== "unasked");
}

/* Every claim of both kinds, in the order of the paper. */
function order(r) {
  const all = ["citations", "numbers"].flatMap((kind) => (r[kind] ? r[kind].claims : []).map((c) => ({kind, c, level: LEVEL[c.verdict] || "unsure"})));
  const files = [...new Set(all.map((i) => i.c.file))].sort((a, b) => (b === r.input) - (a === r.input));
  all.sort((a, b) => files.indexOf(a.c.file) - files.indexOf(b.c.file) || a.c.line - b.c.line);
  all.forEach((item, i) => { item.id = `r${i}`; });
  return all;
}

// what it comes to, in one line; the same words as headline() in report.py
function headline() {
  const t = report.totals, total = items.length, look = t.bad + t.warn;
  if (!total) return "Nothing was checked";
  if (look) return `${look} of ${plural(total, "claim")} ${look === 1 ? "needs" : "need"} another look`;
  if (t.unsure) return `${t.unsure} of ${plural(total, "claim")} couldn't be settled`;
  return total === 1 ? "The claim holds up" : `All ${total} claims hold up`;
}

function covered() {
  return [["citations", "Citations"], ["numbers", "Numbers"]].map(([kind, noun]) => {
    const part = report[kind];
    if (!part) return `${noun} were not checked. ${report.not_run[kind] || ""}`;
    const n = part.claims.length, good = items.filter((i) => i.kind === kind && i.level === "good").length;
    return `${noun}: ${good} of ${n} hold up` + (part.not_checked ? `, ${part.not_checked} more skipped as not results.` : ".");
  }).join(" ");
}

function renderResults() {
  show("results");
  show("demo", report.example);
  show("change", !plan.example);
  $("results-h").textContent = headline();
  $("covered").textContent = covered();
  $("caveat").textContent = [report.citations && "Citation verdicts are a model's opinion, to help you decide what to reread.",
    report.numbers && "Traced means consistent with that cell, not proven correct."].filter(Boolean).join(" ");
  strip($("strip"), items.map((i) => ({id: i.id, kind: i.level, label: i.kind === "citations" ? `[${i.c.key}]` : i.c.text, title: `line ${i.c.line}: ${LABEL[i.c.verdict]}`})), (tile) => {
    if (!$(tile.id)) { filter = "all"; renderResults(); }
    goTo($(tile.id).closest("article"));
  });
  const tests = {all: () => true, citations: (i) => i.kind === "citations", numbers: (i) => i.kind === "numbers",
    look: (i) => i.level === "bad" || i.level === "warn", unsure: (i) => i.level === "unsure", good: (i) => i.level === "good"};
  const tabs = [["all", "All"], ["citations", "Citations"], ["numbers", "Numbers"], ["look", "Need a look", "bad"], ["unsure", "Unsettled", "unsure"], ["good", "Hold up", "good"]];
  $("filters").replaceChildren(...tabs.map(([key, label, level], n) => {
    const button = el("button");
    button.type = "button";
    if (level) { button.className = `v-${level}`; button.append(mark(level)); }
    button.append(label, el("b", String(items.filter(tests[key]).length)));
    button.setAttribute("aria-pressed", String(key === filter));
    button.onclick = () => { filter = key; renderResults(); $("filters").children[n].focus(); };
    return button;
  }));
  const warnings = ["citations", "numbers"].flatMap((kind) => report[kind] ? report[kind].warnings : []);
  const notes = report.numbers && report.numbers.note ? [report.numbers.note] : [];
  $("warnings").replaceChildren(...[...new Set([...notes, ...warnings])].map((w) => el("li", w)));

  shown = [];
  const rows = cards(items.filter(tests[filter]));
  const part = (title, ...levels) => {
    const list = rows.filter((r) => levels.includes(r.level)).sort((a, b) => LEVELS.indexOf(a.level) - LEVELS.indexOf(b.level));
    return list.length ? [el("h3", title, "group"), ...list.map((r) => r.node)] : [];
  };
  $("cards").replaceChildren(...part("Look at these first", "bad", "warn"), ...part("Check these yourself", "unsure"), ...part("These hold up", "good"));
  if (!rows.length) $("cards").append(el("p", "Nothing in this group.", "none mute"));
  shown.forEach(trace);
  if (filter === "all") {
    $("results-h").focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
}

/* One row for each citation, and one for each sentence or table row with numbers in it. */
function cards(list) {
  const groups = new Map(), rows = [];
  for (const item of list) {
    if (item.kind === "citations") { rows.push({level: item.level, node: citation(item)}); continue; }
    const c = item.c, key = [c.file, c.line, c.kind === "table" ? c.caption : c.context].join("|");
    if (!groups.has(key)) { groups.set(key, []); rows.push({group: groups.get(key)}); }
    groups.get(key).push(item);
  }
  return rows.map((r) => r.group ? {level: LEVELS.find((l) => r.group.some((i) => i.level === l)), node: numbers(r.group)} : r);
}

const sentenceCase = (text) => text.charAt(0).toUpperCase() + text.slice(1);

function badgeOf(verdict) {
  const badge = el("span", undefined, `verdict v-${LEVEL[verdict]}`);
  badge.append(mark(LEVEL[verdict]), LABEL[verdict]);
  return badge;
}

function citation({c: r, id, level}) {
  const article = el("article", undefined, "cite " + (level === "good" ? "fine" : "look")), verdict = el("div"), claim = el("div"), source = el("div");
  article.id = id;
  verdict.append(badgeOf(r.verdict), el("code", `${r.file}, line ${r.line}`, "where"));
  // point out the citation being checked where it stands in the sentence
  const text = el("p", undefined, "claim"), at = r.sentence.indexOf(r.key);
  if (at < 0) text.textContent = r.sentence;
  else text.append(r.sentence.slice(0, at), el("code", r.key), r.sentence.slice(at + r.key.length));
  const cited = el("p", "Cites ", "cited");
  if (r.title) cited.append(r.title);
  else cited.append(el("code", r.key));
  claim.append(text, cited);
  source.append(el("p", sentenceCase(r.reason), "why"));
  if (r.quote) {
    source.append(el("blockquote", r.quote, r.quote_verified ? "" : "unfound"),
      el("p", r.quote_verified ? "Quote found in the source." : "Quote NOT found in the source; do not rely on it.", "mute"));
  }
  if (r.source) {
    const file = el("p", "Source: ", "mute");
    file.append(el("code", r.source), r.abstract_only ? " (abstract only)" : "");
    source.append(file);
  }
  article.append(verdict, claim, source);
  return article;
}

function source(s, lead, expected) {
  const d = el("div", undefined, expected ? "src expected" : "src"), way = el("div");
  way.append(el("div", lead, "lead"), el("code", s.file + ", " + s.row + ", " + s.column));
  const labels = Object.entries(s.labels).filter(([k]) => k !== "metric" && !/^(run|key)\d+$/.test(k)).map(([k, v]) => k + "=" + v);
  if (s.derived) labels.push(s.derived);
  if (labels.length) way.append(el("div", labels.join(", "), "lead"));
  d.append(el("b", String(Number(s.value.toPrecision(6)))), way);
  return d;
}
/* A traced number: the value it was rounded from and where that is, on one line. */
function from(s) {
  const p = el("p", undefined, "from"), labels = Object.entries(s.labels).filter(([k]) => k !== "metric" && !/^(run|key)\d+$/.test(k)).map(([k, v]) => k + "=" + v);
  p.append(el("b", String(Number(s.value.toPrecision(6)))), el("code", s.file + ", " + s.row + ", " + s.column));
  if (s.derived) labels.push(s.derived);
  if (labels.length) p.append(el("span", labels.join(", "), "mute"));
  return p;
}
/* The claim as written, plus the <mark> made for each number in it. */
function sentence(claims) {
  const first = claims[0], box = el("div"), marks = new Map();
  const point = c => { const m = el("mark", c.text, "v-" + LEVEL[c.verdict]); marks.set(c, m); return m; };
  if (first.kind === "table") {
    if (first.caption) box.append(el("p", first.caption, "caption"));
    for (const c of claims) {
      const line = el("div", undefined, "cellrow");
      line.append(el("span", c.cell.replace(" | ", ", ")), point(c));
      box.append(line);
    }
    return [box, marks];
  }
  const p = el("p", undefined, "claim"), chars = [...first.context];    // positions from the server count code points
  let at = 0;
  for (const c of [...claims].sort((a, b) => a.start - b.start)) {
    if (c.start < at) continue;
    p.append(chars.slice(at, c.start).join(""), point(c));
    at = c.start + [...c.text].length;
  }
  p.append(chars.slice(at).join(""));
  box.append(p);
  return [box, marks];
}
/* The trace: a line from each number to what was found for it. Decoration for sighted readers;
   the finding repeats the number in text. */
const NS = "http://www.w3.org/2000/svg";
function trace(card) {
  const {svg, links, left} = card;
  if (!card.article.isConnected || !svg.getClientRects().length) return;
  const base = card.article.getBoundingClientRect(), gutter = left.getBoundingClientRect().right - base.left;
  const top = base.top + card.article.clientTop, perLine = new Map(), shapes = [];
  links.forEach(([markEl, head, kind], i) => {
    const m = markEl.getBoundingClientRect(), h = head.getBoundingClientRect();
    const lane = perLine.get(m.bottom) || 0;
    perLine.set(m.bottom, lane + 1);
    const inRow = markEl.parentElement.className === "cellrow";
    const x0 = inRow ? m.right - base.left : m.left - base.left + m.width / 2, y0 = (inRow ? m.top + m.height / 2 : m.bottom) - top;
    const y1 = inRow ? y0 : y0 + 4 + lane * 3, x1 = gutter + 25 - (i % 6) * 3, y2 = h.top - top + h.height / 2, x2 = h.left - base.left - 5;
    const group = document.createElementNS(NS, "g"), path = document.createElementNS(NS, "path"), end = document.createElementNS(NS, "rect");
    group.setAttribute("class", "v-" + kind);
    path.setAttribute("pathLength", "1");
    path.setAttribute("d", `M${x0} ${y0}V${y1}H${x1}V${y2}H${x2}`);
    for (const [k, v] of Object.entries({x: x2 - 5, y: y2 - 2.5, width: 5, height: 5})) end.setAttribute(k, v);
    group.append(path, end);
    shapes.push(group);
  });
  svg.replaceChildren(...shapes);
}
let shown = [];
new ResizeObserver(() => shown.forEach(trace)).observe($("cards"));
document.fonts.ready.then(() => shown.forEach(trace));

function numbers(list) {
  const claims = list.map((i) => i.c), fine = list.every((i) => i.level === "good");
  const article = el("article", undefined, "num " + (fine ? "fine" : "look")), [left, marks] = sentence(claims), right = el("div"), links = [];
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "traces"); svg.setAttribute("aria-hidden", "true");
  for (const {c, id, level} of list) {
    const f = el("div", undefined, "finding"), head = el("div", undefined, "finding-head"), why = sentenceCase(c.reason) + ".";
    f.id = id;
    head.append(badgeOf(c.verdict), el("b", c.text));
    f.append(head);
    if (fine) {
      head.querySelector(".verdict").lastChild.replaceWith(el("span", LABEL[c.verdict], "vh"));
      c.sources.slice(0, 3).forEach((s) => f.append(from(s)));
      if (c.derived) f.append(el("p", why, "note mute"));
    } else {
      f.append(el("p", why));
      const found = level === "good" ? "Came from" : c.verdict === "ambiguous" ? "Could be" : "This value is at";
      c.sources.slice(0, 3).forEach((s) => f.append(source(s, found)));
      if (level !== "good") c.expected.slice(0, 2).forEach((s) => f.append(source(s, "The sentence points to", true)));
    }
    right.append(f);
    if (marks.has(c)) links.push([marks.get(c), head, level]);
  }
  article.append(el("code", `${claims[0].file}, line ${claims[0].line}`, "where"), left, right, svg);
  shown.push({article, svg, links, left});
  return article;
}

async function save(kind) {
  try {
    const blob = await (await api(`/api/job/${plan.job}/report.${kind}`)).blob();
    const link = el("a");
    link.href = URL.createObjectURL(blob);
    link.download = `citeplumb-report.${kind}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  } catch (e) { fail(e.message); }
}

function reset() {
  generation++;
  paper = new Map(); sources = new Map(); results = new Map(); plan = null; report = null;
  listFiles(); fail("");
  show("plan", false); showForm();
}

async function walk(entry, prefix, out) {
  if (out.length > 5000 || entry.name.startsWith(".") || entry.name === "node_modules") return;
  if (entry.isFile) { out.push({path: prefix + entry.name, file: await new Promise((ok, no) => entry.file(ok, no))}); return; }
  const reader = entry.createReader();
  for (;;) {
    const batch = await new Promise((ok, no) => reader.readEntries(ok, no));
    if (!batch.length) break;
    for (const child of batch) await walk(child, prefix + entry.name + "/", out);
  }
}
const listed = (files) => [...files].map((file) => ({path: file.webkitRelativePath || file.name, file}));
for (const [input, map] of [["paper-input", () => paper], ["source-input", () => sources], ["folder-input", () => results], ["result-input", () => results]]) {
  $(input).onchange = (e) => { addFiles(map(), listed(e.target.files)); e.target.value = ""; };
}
$("pick-folder").onclick = () => $("folder-input").click();
$("pick-files").onclick = () => $("result-input").click();
for (const [zone, map] of [["paper-drop", () => paper], ["source-drop", () => sources], ["result-drop", () => results]]) {
  $(zone).ondragover = (e) => { e.preventDefault(); $(zone).classList.add("over"); };
  $(zone).ondragleave = (e) => { if (!$(zone).contains(e.relatedTarget)) $(zone).classList.remove("over"); };
  $(zone).ondrop = async (e) => {
    e.preventDefault(); $(zone).classList.remove("over");
    if ($("paper-input").disabled) return;
    const entries = [...e.dataTransfer.items].map((i) => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean), loose = listed(e.dataTransfer.files);
    try {
      const out = [];
      if (entries.length) for (const entry of entries) await walk(entry, "", out);
      addFiles(map(), entries.length ? out : loose);
    } catch { fail("Those files could not be read. Try choosing them instead."); }
  };
}
// a file dropped beside the boxes must not navigate away
for (const type of ["dragover", "drop"]) window.addEventListener(type, (e) => e.preventDefault());
$("example").onclick = () => { reset(); prepare({example: true}); };
$("clear").onclick = reset;
$("change").onclick = () => { showForm(); prepare({}); };
$("again").onclick = () => { reset(); window.scrollTo(0, 0); $("paper-input").focus(); };
$("run").onclick = run;
$("stop").onclick = async () => { $("stop").disabled = true; try { await api("/api/stop", {job: plan.job}); } catch (e) { fail(e.message); } };
$("max-calls").oninput = updateRun;
$("fetch").onchange = $("do-cites").onchange = $("do-numbers").onchange = updateRun;
$("main").onchange = () => prepare({main: $("main").value});
$("save-html").onclick = () => save("html");
$("save-json").onclick = () => save("json");
$("quit").onclick = async () => {
  try { await api("/api/quit", {}); } catch (e) { fail(e.message); return; }
  document.querySelector("main").replaceChildren(el("p", "citeplumb has stopped. You can close this tab.", "results-head flood runs headline"));
  $("quit").hidden = true;
};

/* The stage: a planted error from the example, held in a citation's brackets, with a plumb line down to the cell it
   was really rounded from. While checking, the brackets hold one line for each citation. */
function brackets(box) {
  const thick = box.thick, arm = thick * 2.6, tall = box.y1 - box.y0;
  const on = (x, y) => {
    if (y < box.y0 || y >= box.y1 || x < box.x0 || x >= box.x1) return false;
    const edge = Math.min(x - box.x0, box.x1 - 1 - x);
    return edge < thick || (edge < arm && (y < box.y0 + thick || y >= box.y1 - thick));
  };
  return (x, y) => {
    if (on(x, y)) return 1.05 - 0.62 * ((y - box.y0) / tall) ** 1.5;
    for (let d = 1; d <= thick; d++) if (on(x - d, y - d)) return -(1 - (d - 1) / thick);
    return x > box.x0 && x < box.x1 && y > box.y0 && y < box.y1 ? 0 : undefined;        // plain colour behind the words
  };
}
// the brackets are as deep as they are thick, and the depth has to fit in the box too
function held(box, cell) {
  const thick = cell === 3 ? 6 : 8;
  return {...box, x1: box.x1 - thick, y1: box.y1 - thick, thick};
}
$("stamp").prepend(mark("bad"));
stage($("plate"), ({cols, rows, cell, at}) => {
  const outer = held(at($("numeral")), cell), frame = brackets(outer), cellBox = at($("place").querySelector(".here")), text = "85.2%", deep = outer.thick;
  const gap = Math.round(outer.thick * 2.1), box = {x0: outer.x0 + gap, x1: outer.x1 - gap + deep, y0: outer.y0, y1: outer.y1 - Math.round(deep * 0.6)};
  // print the numeral from a tiny offscreen drawing of it
  const type = document.createElement("canvas"), t = type.getContext("2d", {willReadFrequently: true});
  type.width = cols; type.height = rows;
  const face = n => `900 ${n}px "Schibsted Grotesk",system-ui,sans-serif`;
  t.font = face(100);
  const size = Math.min((box.y1 - box.y0 - 10) / 0.74, 100 * (box.x1 - box.x0 - deep) / t.measureText(text).width);
  t.font = face(size);
  const base = Math.round(box.y0 + (box.y1 - box.y0 - size * 0.72) / 2 + size * 0.72) - 2;
  t.fillText(text, box.x0 - size * 0.04, base);
  const px = t.getImageData(0, 0, cols, rows).data;
  const solid = (x, y) => x >= 0 && y >= 0 && x < cols && px[(y * cols + x) * 4 + 3] > 120;
  // the plumb line: straight down from the number to its cell, with the bob at the end
  const px0 = Math.round((cellBox.x0 + cellBox.x1) / 2), top = base + 2, tip = cellBox.y0 - 1, bob = cell === 3 ? 7 : 9;
  const plumb = (x, y) => {
    if (y < top || y > tip) return false;
    const up = tip - y, half = up < bob ? Math.floor(up / 2) : up < bob + 3 ? Math.floor(bob / 2) : 0;
    return Math.abs(x - px0) <= half;
  };
  return (x, y) => {
    if (plumb(x, y)) return 1.05;
    if (solid(x, y)) return 1.05 - 0.6 * Math.max(0, (y - base + size * 0.72) / (size * 0.72)) ** 1.6;
    for (let d = 1; d <= deep; d++) if (solid(x - d, y - d)) return -(1 - (d - 1) / deep);
    return frame(x, y);
  };
});
let doneNow = 0, totalNow = 1;
const redrawProgress = stage($("progress-plate"), ({at, cell}) => {
  const box = held(at($("lines")), cell), frame = brackets(box);
  const x0 = box.x0 + box.thick * 2, x1 = box.x1 - box.thick * 2, y0 = box.y0 + box.thick * 1.8, y1 = box.y1 - box.thick * 1.8;
  const count = Math.max(1, Math.min(totalNow, Math.floor((y1 - y0) / 4))), pitch = (y1 - y0) / count, tall = Math.max(2, Math.min(Math.round(pitch * 0.5), 8));
  const at0 = doneNow * count / totalNow;
  return (x, y) => {
    const n = Math.floor((y - y0) / pitch), top = y0 + n * pitch + (pitch - tall) / 2;
    if (n >= 0 && n < count && x >= x0 && y >= top && y < top + tall && x < x0 + (x1 - x0) * [1, 0.86, 0.95, 0.7, 0.9, 0.78][n % 6])
      return n >= at0 ? 0.2 : n >= Math.ceil(at0) - 1 ? 1 : 0.6;
    return frame(x, y);
  };
});
function drawProgress(done, total) {
  if (done === doneNow && total === totalNow) return;
  doneNow = done; totalNow = total; redrawProgress();
}
const colour = wash();
checkClaude();
