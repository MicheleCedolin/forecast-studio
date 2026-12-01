/* Forecast Studio interface: dependency-free (vanilla JS). Data is always written with textContent (innerHTML is never used). */
(() => {
"use strict";

// ================================================================================================ helpers
const TOKEN = document.querySelector('meta[name="tsf-token"]').content;
// replaceChildren/append: filter out null/false so they are not written to the DOM as the text "null"; flatten arrays.
for (const name of ["replaceChildren", "append"]) {
  const orig = Element.prototype[name];
  Element.prototype[name] = function (...kids) { return orig.apply(this, kids.flat(Infinity).filter(k => k != null && k !== false)); };
}
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const NS = "http://www.w3.org/2000/svg";

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return e;
}
function svg(tag, attrs, ...kids) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    // Theme colours: SVG presentation attributes cannot use var(), the style property can, and it follows a theme change live.
    if ((k === "fill" || k === "stroke") && typeof v === "string" && v.startsWith("var(")) e.style.setProperty(k, v);
    else e.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return e;
}

// Numbers, dates and metric names: shared/format.js (TsfFormat), the same code as the browser edition (UI review 28 Nov, H4/M4).
// True minus sign, a fixed number of decimals per measure, ISO dates.
const F = window.TsfFormat;
const nf1 = { format: v => F.num(v, 1) }, nf2 = { format: v => F.num(v, 2) };
const nf2fix = nf2, nf3fix = { format: v => F.num(v, 3) }, nf1fix = nf1;
const fmt = v => F.sig(v, 4);
const fint = v => F.int(v);
const fpct = (v, d) => F.pct(v, d == null ? 1 : d);
const fmtM = F.metric;
const mName = k => (S.models && S.models.metrics[k] ? S.models.metrics[k].name : F.metricName(k));
const FREQ = { "4_seconds": "4-second", minutely: "minutely", "10_minutes": "10-minute", "15_minutes": "15-minute", half_hourly: "half-hourly",
  hourly: "hourly", daily: "daily", weekly: "weekly", monthly: "monthly", quarterly: "quarterly", yearly: "yearly" };
const frq = f => FREQ[f] || f || "—";
const ENGINE_NAME = { python: "Python", r: "R", cpp: "C++" };
const ALL_ENGINES = ["python", "r", "cpp"];
// The engines the Model step offers. Owner's decision (29 Nov 2026): the Windows package ships the C++ engine only, so
// there (system.cpp_only) only the engines that are available are shown, and the C++ engine is the default.
let ENGINES = ALL_ENGINES.slice();
function applyEngineSet() {
  if (S.sys && S.sys.cpp_only) {
    const av = ALL_ENGINES.filter(k => S.sys.engines[k] && S.sys.engines[k].available);
    ENGINES = av.length ? av : ["cpp"];
  } else ENGINES = ALL_ENGINES.slice();
}
const enginePreference = () => (S.sys && S.sys.cpp_only ? ["cpp", "r", "python"] : ["python", "cpp", "r"]);
const ENGINE_SHORT = { python: "Py", r: "R", cpp: "C++" };
const STAGE = { loading: "Reading data", prepare: "Preparing data", forecasting: "Generating forecasts", fitting: "Fitting models",
  metrics: "Computing error measures", writing: "Writing files", done: "Done", finished: "Forecasts ready", starting: "Starting" };

async function api(path, body) {
  const o = { method: body !== undefined ? "POST" : "GET", headers: { "X-TSF-Token": TOKEN } };
  if (body !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(body); }
  const r = await fetch("/api/" + path, o);
  let j = null;
  try { j = await r.json(); } catch (_) { /* body is not JSON */ }
  if (!r.ok) {
    const msg = (j && j.error) || "Request failed (HTTP " + r.status + ")";
    if (r.status === 403 && /token|Host header/i.test(msg)) sessionBanner(msg);
    throw new Error(msg);
  }
  return j;
}
// UI review L11: a rejected token (the server was restarted) or Host is not a passing toast: every later request fails
// too, so a persistent banner offers the one fix, reloading the page.
function sessionBanner(msg) {
  if ($("#session-banner")) return;
  const b = el("div", { id: "session-banner", class: "session-banner", role: "alert" },
    el("span", { text: msg.replace(/\.?\s*Reload the page\.?$/i, ".") + " The application was probably restarted; this page has an old session key. " }),
    el("button", { type: "button", class: "btn small", onclick: () => location.reload() }, "Reload page"));
  document.body.prepend(b);
}
const fileUrl = (runId, key) => `/api/runs/${encodeURIComponent(runId)}/file/${encodeURIComponent(key)}?t=${encodeURIComponent(TOKEN)}`;
const store = {
  get(k) { try { return JSON.parse(localStorage.getItem("tsfs." + k)); } catch (_) { return null; } },
  set(k, v) { try { localStorage.setItem("tsfs." + k, JSON.stringify(v)); } catch (_) { /* storage may be disabled */ } },
};
let toastTimer = null;
function toast(msg, bad) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast" + (bad ? " bad" : ""); t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, bad ? 7000 : 3500);
}
function bindNoteSheet() {
  const btn = $("#margin-toggle"), saved = store.get("noteOpen");
  const apply = open => {
    document.body.classList.toggle("note-collapsed", !open);
    $("#margin").classList.toggle("collapsed", !open);
    btn.textContent = open ? "Collapse note" : "Open note"; btn.setAttribute("aria-expanded", String(open));
  };
  let open = saved == null ? window.innerWidth > 760 : !!saved;
  apply(open);
  btn.addEventListener("click", () => { open = !open; store.set("noteOpen", open); apply(open); });
}
// Where the margin note is: in the right column on wide screens, a panel at the bottom below 1180 px (UI review M7).
const wideNote = () => window.innerWidth > 1180;
const noteWhere = () => (wideNote() ? "in the right margin" : "in the note panel at the bottom of the screen");
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

// ================================================================================================ durum
const S = {
  sys: null, models: null, datasets: null,
  filter: "",
  detail: null, detailErr: null,
  sel: { dataset: null, method: null, engine: "python" },
  settings: { mode: "test", horizon: "", lag: "", integer: "auto", missing: "error", max_series: "", seed: "1", workers: "1", metrics: null, origins: "1", origin_step: "", intervals: new Set() },
  params: {},
  est: null, estBusy: false, estSeq: 0, confirmLong: false,
  job: null, pollTimer: null,
  run: null,            // { id, detail, series, errors, hist, ... }
  view: "work",
  history: null, compare: new Set(), cmpMetric: "MASE", cmpStat: "mean",
  autoOff: false,
};
const model = id => S.models.models.find(m => m.id === id);
const curModel = () => (S.sel.method ? model(S.sel.method) : null);
const entry = id => (S.datasets ? S.datasets.items.find(d => d.id === id) : null);
const BIG = 40e6;

// ================================================================================================ kenar notu
// UI review L4: a click (or Enter/Space on a row) PINS that item's note. While a note is pinned, hovering or focusing another
// item does not replace it: a short preview (title and lead) appears below it. "unpin" or Escape returns to hover notes.
// The margin itself is not a live region (H3); pinning and unpinning are announced once through #note-live.
const Note = {
  node: null, base: null, hovering: false, pin: null,   // pin: { name, build, elm, id }
  set(n) { this.node.replaceChildren(n); },
  restore() { this.hovering = false; if (this.pin) this.showPin(); else this.set(this.base ? this.base() : introNote()); },
  refresh() { if (!this.hovering) this.restore(); },
  showPin(preview) {
    // The bar (with its unpin button) is built once per pin and never re-inserted, so keyboard focus on "unpin" survives the
    // focusout/hover redraws of the note below it.
    if (!this.pin.bar) {
      const unpin = el("button", { type: "button", class: "linkish unpin", "aria-label": `Unpin the note on ${this.pin.name}`, title: "Unpin (Esc)",
        onclick: () => this.unpin(true) }, "unpin");
      this.pin.bar = el("p", { class: "pinbar" }, "pinned: ", el("b", { text: this.pin.name }), " · ", unpin);
    }
    const bar = this.pin.bar, kids = [this.pin.build()];
    if (preview) {
      const h = preview.querySelector ? preview.querySelector("h3") : null, lead = preview.querySelector ? preview.querySelector(".lead") : null;
      kids.push(el("section", { class: "notepreview", "aria-label": "Preview" }, el("p", { class: "pv-head", text: "Preview (click to pin it instead)" }),
        el("p", { class: "pv-title", text: h ? h.textContent : "" }), lead && lead.textContent ? el("p", { class: "pv-lead", text: lead.textContent }) : null));
    }
    if (this.node.firstChild === bar) { while (bar.nextSibling) bar.nextSibling.remove(); this.node.append(...kids); }
    else this.node.replaceChildren(bar, ...kids);
  },
  pinTo(name, build, elm) {
    const same = this.pin && this.pin.name === name;
    this.pin = { name, build, elm, id: elm.getAttribute("data-id"), bar: same ? this.pin.bar : null }; this.hovering = false; this.showPin();
    if (!same) announce(`Note pinned: ${name}. Press Escape to unpin.`);
  },
  unpin(focusBack, quiet) {
    if (!this.pin) return;
    const { elm, id } = this.pin, inMargin = $("#margin").contains(document.activeElement);
    this.pin = null; this.restore();
    if (!quiet) announce("Note unpinned. It follows the pointer and keyboard focus again.");
    if (focusBack || inMargin) {
      const back = elm && elm.isConnected ? elm : id ? $$(`[data-id="${CSS.escape(id)}"]`).find(x => x.getAttribute("tabindex") != null) : null;
      if (back && back.getAttribute("aria-disabled") !== "true") back.focus({ preventScroll: true }); else $("#margin").focus({ preventScroll: true });
    }
  },
};
function announce(msg) { const r = $("#note-live"); if (!r) return; r.textContent = ""; setTimeout(() => { r.textContent = msg; }, 30); }
const noteName = n => { const h = n && n.querySelector ? n.querySelector("h3") : null; return h ? h.textContent : "note"; };
// Roving tabindex for a radiogroup (UI review H3): the whole list is ONE Tab stop; Up/Down/Home/End move focus between rows,
// Enter or Space selects. (Selection does not follow focus, because selecting a dataset loads it.)
function roving(group, rowSel) {
  const rows = () => $$(rowSel, group).filter(r => r.getAttribute("aria-disabled") !== "true");
  const all = rows();
  if (!all.length) return group;
  const cur = all.find(r => r.getAttribute("aria-checked") === "true") || all[0];
  all.forEach(r => r.setAttribute("tabindex", r === cur ? "0" : "-1"));
  group.addEventListener("keydown", ev => {
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(ev.key)) return;
    const list = rows(), i = list.indexOf(document.activeElement);
    if (i < 0) return;
    ev.preventDefault();
    const j = ev.key === "Home" ? 0 : ev.key === "End" ? list.length - 1 : Math.max(0, Math.min(list.length - 1, i + (ev.key === "ArrowDown" ? 1 : -1)));
    list[i].setAttribute("tabindex", "-1"); list[j].setAttribute("tabindex", "0"); list[j].focus();
  });
  return group;
}
// Keep keyboard focus on the same row when a list is redrawn (otherwise it falls back to <body>).
function keptFocus(sel) { const a = document.activeElement; return a && a.matches && a.matches(sel) ? a.getAttribute("data-id") : null; }
function restoreFocus(sel, id) { if (!id) return; const r = $$(sel).find(x => x.getAttribute("data-id") === id); if (r) { r.setAttribute("tabindex", "0"); r.focus({ preventScroll: true }); } }
// UI review L4: after a click scrolls the page, the resting pointer lands on another row; its mouseenter must not replace
// the note of what was just selected. Hover notes also carry a small "Selected: …" line so the selection stays visible.
let autoScrollAt = 0;
const autoScroll = (node, opts) => { if (!node) return; autoScrollAt = Date.now(); node.scrollIntoView(opts); };
function selectedLine() {
  const d = S.sel.dataset, m = S.sel.method && S.models ? model(S.sel.method) : null;
  if (!d && !m) return null;
  return el("p", { class: "selnote" }, el("span", { text: "Selected: " }), [d ? dsName(d) : null, m ? `${m.name} (${ENGINE_NAME[S.sel.engine]})` : null].filter(Boolean).join(", "));
}
function bindNote(elm, build) {
  const show = () => {
    const n = build();
    Note.hovering = true;
    if (Note.pin) { if (noteName(n) === Note.pin.name) Note.restore(); else Note.showPin(n); return; }   // L4: preview, not replace
    const sl = selectedLine(); if (sl && n && n.prepend) n.prepend(sl); Note.set(n);
  };
  const on = ev => { if (ev && ev.type === "mouseenter" && Date.now() - autoScrollAt < 900) return; show(); };
  const off = () => Note.restore();
  // The innermost bound item wins (an engine button inside a model row); links keep their own meaning.
  const pin = ev => { if (ev.tsfNotePinned || (ev.target.closest && ev.target.closest("a[href]"))) return; ev.tsfNotePinned = true; Note.pinTo(noteName(build()), build, elm); };
  elm.addEventListener("mouseenter", on);
  elm.addEventListener("focusin", on);
  elm.addEventListener("mouseleave", off);
  elm.addEventListener("focusout", off);
  elm.addEventListener("click", pin);
  elm.addEventListener("keydown", ev => { if ((ev.key === "Enter" || ev.key === " ") && ev.target === elm) pin(ev); });
  return elm;
}
const runIn = (head, text, cls) => el("p", { class: cls || "" }, el("b", { class: "run-in" }, head + " "), text);
function refList(refs) {
  if (!refs || !refs.length) return null;
  return el("ul", { class: "refs" }, refs.map(r => el("li", {},
    r.url ? el("a", { href: r.url, target: "_blank", rel: "noopener noreferrer" }, r.text) : r.text,
    el("span", { class: "tag" + (r.verified ? " ok" : "") }, r.verified ? "citation verified" : "citation to be verified"))));
}
function introNote() {
  return el("div", {},
    el("h3", { text: "Margin note" }),
    el("p", { class: "lead", text: "Hover over (or keyboard-focus) a model, setting or measure and its explanation appears here. Click or tap it (or press Enter) to pin the note; Esc unpins it." }),
    el("p", { text: "Work through the steps: choose the data, look at its series features if you like, choose the model, change settings if needed, check the pre-run summary and start the run. Every run is saved together with its settings so it can be reproduced. Learn (next to Past runs) explains every model, measure and feature." }),
    el("p", { class: "hint", text: "All model explanations and references appear in this panel; references whose details have not been verified are flagged." }));
}
function modelNote(m, engine) {
  const e = engine || S.sel.engine;
  return el("div", {},
    el("h3", { text: m.name }),
    el("p", { class: "lead", text: m.summary }),
    runIn("How it works.", m.how),
    runIn("When to use.", m.use),
    runIn("Caution.", m.caution, "caution"),
    el("div", { class: "kv" },
      ALL_ENGINES.map(k => m.engines[k] && m.engines[k].supported ? el("div", {}, el("b", { text: ENGINE_NAME[k] + " engine: " }),
        (m.engines[k].available ? "" : "not available on this machine. ") + (m.engines[k].note || "")) : null),
      el("div", {}, el("b", { text: "Run time: " }), m.cost)),
    refList(m.refs));
}
function paramNote(p, m) {
  const rng = (p.min != null || p.max != null) ? `${p.min != null ? p.min : "…"} – ${p.max != null ? p.max : "…"}` : null;
  const def = p.default != null ? String(p.default) : (p.placeholder ? p.placeholder + " (library default)" : "empty");
  return el("div", {},
    el("h3", { text: p.label }), el("p", { class: "lead", text: m.name }),
    el("p", { text: p.help }),
    el("div", { class: "kv" }, el("div", {}, el("b", { text: "Default: " }), def), rng ? el("div", {}, el("b", { text: "Range: " }), rng) : null,
      el("div", {}, el("b", { text: "Applies to: " }), p.engines.map(x => ENGINE_NAME[x]).join(", "))));
}
function metricNote(k) {
  const mi = S.models.metrics[k];
  if (!mi) return introNote();
  return el("div", {}, el("h3", { text: mi.name }), el("p", { class: "lead", text: "Unit: " + mi.unit }), el("p", { text: mi.text }),
    runIn("Caution.", mi.caution, "caution"),
    refList(S.models.metric_refs));
}
const SETTING_NOTES = {
  horizon: ["Forecast horizon", "The LAST this-many observations of every series are held out as the test set; the model is trained on the rest and forecasts these steps. If left empty, the horizon from the dataset catalogue (or the file header) is used."],
  lag: ["Lag", "Global models learn the next value from the last 'lag' observations. For catalogue datasets the value comes from the reference study (or is marked 'suggested', which is not an evidence-based choice). Not used by local models."],
  max_series: ["Number of series", "Runs only the first N series (for a quick trial). If left empty, all series are run. A small trial before a long run is recommended."],
  integer: ["Round to integers", "Rounds forecasts to the nearest integer. For count data (car_parts, M5, ...) the catalogue turns this ON, as in the reference study. Intermittent-demand methods forecast a flat demand rate (often below 0.5); rounding turns it into 0 and every forecast becomes 0."],
  missing: ["Missing values", "What to do about missing values in the training part. By default the run does not start, because the choice affects the results and we do not change data silently."],
  seed: ["Seed", "Reproducibility for methods that involve randomness. Most classical methods are deterministic; the seed is still written to the manifest."],
  workers: ["Workers", "In the Python engine, series are run in this many parallel processes. The C++ engine uses this many threads (1 = all CPU cores). The R engine runs on a single core on Windows. With 8 GB of memory we suggest 1-2 for Python."],
  metrics: ["Measures", "The error measures to compute. Hover over a measure name to see its definition and what to watch out for."],
  origins: ["Forecast origins (rolling origin)", "With more than one origin the model is fitted and evaluated several times: at the usual split, and again with the last step, 2 x step, ... observations removed. Each fit sees only the data before its origin. Per-series measures are the mean over the origins, which gives steadier rankings than a single split (Tashman, 2000). The run takes about as many times longer. Series shorter than horizon + 2 + (origins - 1) x step are left out."],
  intervals: ["Prediction intervals", "Adds prediction intervals at the chosen levels and scores them (coverage, MSIS, weighted quantile loss). The intervals are split-conformal: the model is also fitted one horizon earlier, and its errors there, scaled per series like MASE and pooled across series for each forecast step, set the interval around the final forecast. This works the same for every engine and method, costs one extra fit and leaves out series shorter than two horizons plus two."],
  mode: ["Test a method or forecast the future", "Test a method: the last H observations of every series are held out, the model is fitted on the rest and its forecasts are scored against them (the Results show error measures). Forecast the future: the model is fitted on every observation and forecasts H steps beyond the end of the data; there is nothing to score, so the Results show the forecast, its dates and, if chosen, the 80% and 95% prediction intervals. The intervals are split-conformal, calibrated on the model's errors over the last H observations."],
  origin_step: ["Step between origins", "How many observations each earlier origin moves back. Empty: the horizon, so the test windows do not overlap."],
};
function settingNote(k, extra) {
  const [t, x] = SETTING_NOTES[k];
  return () => el("div", {}, el("h3", { text: t }), el("p", { text: x }), extra ? extra() : null);
}

// ================================================================================================ start-up
async function init() {
  Note.node = $("#margin-body");
  bindNoteSheet();
  Note.base = null; Note.restore();
  document.addEventListener("keydown", ev => { if (ev.key === "Escape" && Note.pin && !ev.defaultPrevented) Note.unpin(false); });
  try {
    const [sys, models, ds] = await Promise.all([api("system"), api("models"), api("datasets")]);
    S.sys = sys; S.models = models; S.datasets = ds; S.queue = sys.queue || [];
    applyEngineSet();
    if (S.sys.cpp_only) S.sel.engine = "cpp";
  } catch (e) {
    $("#sheet").replaceChildren(el("p", { class: "note err", text: "Could not reach the server: " + e.message + ". Reload the page; if that does not help, restart the application." }));
    return;
  }
  S.settings.metrics = new Set(S.models.metric_defaults);
  S.addon = !!(S.sys.settings && S.sys.settings.comparison_addon);
  // A run started before a reload (or in another tab) is still going on the server: pick it up again (UI review H2).
  if (S.sys.job && S.sys.job.status === "running") S.job = S.sys.job;
  renderStatus(); renderVeri(); renderFeatures(); renderModel(); renderAyarlar(); renderKosu(); renderSonuc();
  if (S.job && S.job.status === "running") pollJob();
  bindRail();
  let lastW = window.innerWidth;
  window.addEventListener("resize", debounce(() => { if (window.innerWidth !== lastW) { lastW = window.innerWidth; if (S.run && S.run.series) renderChart(false); if (S.run && S.run.hist) renderHist(); if (S.pca.data) drawPca(); } }, 250));
  const saved = store.get("sel");
  if (saved) {
    if (saved.method && model(saved.method)) {
      S.sel.engine = saved.engine && ENGINES.includes(saved.engine) ? saved.engine : enginePreference()[0];
      if (saved.engineFor && typeof saved.engineFor === "object") S.engineFor = { ...saved.engineFor };
      selectModel(saved.method, true);
      const more = S.addon && Array.isArray(saved.ticked) ? saved.ticked.filter(id => id !== saved.method && model(id) && isAvail(model(id))) : [];
      if (more.length) { S.ticked.push(...more); syncSelection(); }
    }
    if (saved.dataset && entry(saved.dataset) && ["ok", "user"].includes(entry(saved.dataset).status)) selectDataset(saved.dataset, true);
  }
  refreshHistoryCount();
}

// ================================================================================================ rail, status bar
function renderStatus() {
  const sys = S.sys;
  const eng = k => {
    const e = sys.engines[k];
    return bindNote(el("span", { class: "st", tabindex: 0 }, el("i", { class: "dot" + (e.available ? "" : " off") }),
      `${ENGINE_NAME[k]} engine ${e.available ? "ready" : "unavailable"}`), () => el("div", {}, el("h3", { text: ENGINE_NAME[k] + " engine" }),
      el("p", { text: e.message })));
  };
  const mem = sys.free_memory_gb;
  // UI review M7: on a phone the status is one compact line ("Engines: Py ✓ R ✗ C++ ✓ · 3.1 GB free").
  const compact = el("span", { class: "st st-compact" }, "Engines: " + ENGINES.filter(k => sys.engines[k]).map(k => `${ENGINE_SHORT[k]} ${sys.engines[k].available ? "✓" : "✗"}`).join("  ") +
    (mem == null ? "" : ` · ${nf1.format(mem)} GB free`));
  $("#status").replaceChildren(compact, ...ENGINES.filter(k => sys.engines[k]).map(eng),
    el("span", { class: "st" }, el("i", { class: "dot" + (mem != null && mem < 1.5 ? " warn" : "") }), mem == null ? "Free memory unknown" : `Free memory ${nf1.format(mem)} GB`),
    el("button", { type: "button", class: "linkish", onclick: async () => {
      try { S.sys = await api("system?refresh=1"); S.models = await api("models"); applyEngineSet(); renderStatus(); renderModel(); renderKosuDebounced(); toast("Status refreshed."); } catch (e) { toast(e.message, true); } } }, "Refresh"));
}
function bindRail() {
  $("#view-history").addEventListener("click", () => setView("history"));
  $("#view-learn").addEventListener("click", () => setView("learn"));
  $("#view-work").addEventListener("click", () => setView("work"));
  let armed = false;
  const quit = async ev => {
    if (!armed) { armed = true; ev.target.textContent = "Sure? Quit"; setTimeout(() => { armed = false; ev.target.textContent = "Quit application"; }, 4000); return; }
    try { await api("shutdown", {}); } catch (_) { /* the connection drops while the server shuts down */ }
    document.body.replaceChildren(el("p", { class: "note", style: "margin:40px auto;max-width:520px", text: "Forecast Studio has been closed. You can close this tab." }));
  };
  $("#quit").addEventListener("click", quit);
  const qf = $("#quit-foot"); if (qf) qf.addEventListener("click", quit);
  // UI review L5: a step link also works from Past runs and Learn (it returns to the workspace first).
  $$(".steps a").forEach(a => a.addEventListener("click", ev => {
    if (S.view === "work") return;
    ev.preventDefault(); setView("work");
    requestAnimationFrame(() => { const t = $("#" + a.dataset.step); if (t) t.scrollIntoView(); });
  }));
  const secs = $$("#view-work-body .sec");
  const io = new IntersectionObserver(es => {
    for (const e of es) if (e.isIntersecting && S.view === "work") markStep(e.target.id);
  }, { rootMargin: "-20% 0px -65% 0px" });
  secs.forEach(s => io.observe(s));
}
function markStep(id) {
  $$(".steps a").forEach(a => {
    const on = a.dataset.step === id;
    a.classList.toggle("here", on);
    if (on) a.setAttribute("aria-current", "step"); else a.removeAttribute("aria-current");
  });
}
function updateRail() {
  const d = S.sel.dataset ? entry(S.sel.dataset) : null, m = curModel();
  const done = { veri: !!S.sel.dataset, ozellik: !!(S.feat.data && S.feat.data.status === "ready"), model: !!m, ayarlar: !!(S.sel.dataset && m), kosu: !!(S.run), sonuc: !!S.run };
  $$(".steps a").forEach(a => a.classList.toggle("done", !!done[a.dataset.step]));
  const p = $("#picked"); p.replaceChildren();
  if (d) p.append(el("div", {}, el("span", { text: "Data" }), el("b", { text: d.id.replace(/^upload:/, "") })));
  if (m && isStudy()) p.append(el("div", {}, el("span", { text: "Models (study)" }), S.ticked.map(id => el("b", { text: `${methodName(id)} (${ENGINE_SHORT[rowEngine(model(id))]})` }))));
  else if (m) p.append(el("div", {}, el("span", { text: "Model" }), el("b", { text: m.name }), el("span", { text: ENGINE_NAME[S.sel.engine] + " engine" })));
}
function setView(v) {
  if (S.view !== v) Note.unpin(false, true);          // a pinned note belongs to the view it was pinned in
  S.view = v;
  if (v !== "learn" && Note.base === learnNote) { Note.base = S.learn.prevBase || null; Note.restore(); }
  for (const k of ["work", "history", "learn"]) { $(`#view-${k}-body`).hidden = v !== k; $(`#view-${k}`).hidden = v === k; }
  if (v !== "work") markStep(null);                    // UI review L5: no "here" step outside the workspace
  if (v === "history") renderHistory();
  if (v === "learn") renderLearn();
  // UI review M2: charts drawn while the workspace was hidden had no width; draw them again at the real size.
  if (v === "work") requestAnimationFrame(() => { if (S.run && S.run.series) renderChart(false); if (S.run && S.run.hist) renderHist(); if (S.pca.data) drawPca(); });
  window.scrollTo({ top: 0 });
}
async function refreshHistoryCount() {
  try { const r = await api("runs"); S.history = r; $("#history-count").textContent = r.runs.length ? `(${r.runs.length})` : ""; } catch (_) { /* not important */ }
}

// ================================================================================================ section heading
function secHead(id, n, title, lead) {
  return [el("h2", { id: "h-" + id }, el("span", { class: "n", text: String(n) }), title), el("p", { class: "lead", text: lead })];
}

// ================================================================================================ 1 DATA
// Owner's decision (29 Nov 2026): no bundle filter chips. The datasets in the data folder form the list; the catalogue
// entries that are not there are folded away under "More datasets from the Monash archive", each with its Zenodo record.
S.moreOpen = false;
const present = d => d.status !== "missing";
function dsMatch(d) {
  const q = S.filter.trim().toLowerCase();
  return !q || (d.id + " " + (d.title || "")).toLowerCase().includes(q);
}
async function refreshDatasets(quiet) {
  try { S.datasets = await api("datasets"); renderVeri(); if (!quiet) toast("Dataset list refreshed."); } catch (e) { toast(e.message, true); }
}
function renderVeri() {
  const sec = $("#veri");
  const n = S.datasets.items.filter(present).length;
  sec.replaceChildren(
    ...secHead("veri", 1, "Data", "Choose the dataset to work on, or upload your own."),
    el("div", { class: "toolbar" },
      el("input", { type: "search", class: "search", placeholder: "Search: name or domain", "aria-label": "Search datasets", value: S.filter,
        oninput: ev => { S.filter = ev.target.value; renderDatasetList(); } }),
      el("span", { class: "hint", text: `${n} dataset${n === 1 ? "" : "s"} in the data folder.` }),
      el("button", { type: "button", class: "linkish", onclick: () => refreshDatasets() }, "Refresh")),
    el("div", { id: "dlist" }),
    el("div", { id: "ddetail" }),
    el("div", { id: "dmore" }),
    uploadBlock(),
    liveBlock());
  renderDatasetList(); renderDetail();
}
function renderDatasetList() {
  const rank = d => (d.status === "user" ? 0 : d.status === "ok" ? 1 : 2);
  const items = S.datasets.items.filter(d => present(d) && dsMatch(d)).sort((a, b) => rank(a) - rank(b));
  const list = el("div", { class: "list", role: "radiogroup", "aria-label": "Datasets" },
    el("div", { class: "drow head" }, el("span", { text: "Name" }), el("span", { class: "d", text: "Domain" }), el("span", { class: "m", text: "Frequency" }), el("span", { class: "m", text: "Series" }), el("span", { class: "m", text: "Status" })),
    items.length ? items.map(d => {
      const ok = d.status === "ok" || d.status === "user";
      const on = S.sel.dataset === d.id;
      const row = el("div", { class: "drow" + (ok ? "" : " dim"), role: "radio", "aria-checked": String(on), tabindex: ok ? 0 : -1, "aria-disabled": ok ? null : "true", "data-id": d.id,
        onclick: () => ok && selectDataset(d.id), onkeydown: ev => { if (ok && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); selectDataset(d.id); } } },
        el("span", { class: "t" }, on ? el("span", { class: "hl", text: d.id.replace(/^upload:/, "") }) : d.id.replace(/^upload:/, "")),
        el("span", { class: "d", text: d.title || "" }),
        el("span", { class: "m", text: d.frequency ? frq(d.frequency) : "—" }),
        el("span", { class: "m", text: d.n_series != null ? fint(d.n_series) : "—" }),
        el("span", { class: "m" + (ok ? "" : " pen"), text: d.status === "ok" ? "ready" : d.status === "user" ? "uploaded" : "size mismatch" }));
      return bindNote(row, () => datasetNote(d));
    }) : el("p", { class: "empty", text: S.filter.trim() ? "No matching dataset in the data folder." : "No dataset in the data folder yet: download one from the list below, or upload your own." }));
  const focusId = keptFocus("#dlist .drow");
  $("#dlist").replaceChildren(roving(list, ".drow[role=radio]"));
  restoreFocus("#dlist .drow", focusId);
  renderMoreDatasets();
}
const fsize = b => (b >= 1e6 ? nf1.format(b / 1e6) + " MB" : fint(Math.max(1, Math.round(b / 1e3))) + " kB");
function renderMoreDatasets() {
  const host = $("#dmore"); if (!host) return;
  const all = S.datasets.items.filter(d => !present(d));
  if (!all.length) { host.replaceChildren(); return; }
  const items = all.filter(dsMatch);
  const dir = S.datasets.data_dir || (S.sys && S.sys.data_dir) || "the data folder";
  const openBtn = el("button", { type: "button", class: "btn small ghost", onclick: async () => {
    try { const r = await api("open_data_folder", {}); toast(r.opened ? `Opened ${r.path}` : `Data folder: ${r.path}`); } catch (e) { toast(e.message, true); } } }, "Open data folder");
  const det = el("details", { class: "more-ds", open: S.moreOpen || null, ontoggle: ev => { S.moreOpen = ev.target.open; } },
    el("summary", { text: `More datasets from the Monash archive (download) — ${all.length}` }),
    el("p", { class: "dl-how" }, "Download the .zip, unzip the .tsf into ", el("code", { class: "path", text: dir }), " and press Refresh — or use Upload.",
      el("span", { class: "dl-btns" }, openBtn, el("button", { type: "button", class: "btn small ghost", onclick: () => refreshDatasets() }, "Refresh"))),
    el("div", { class: "dllist", role: "list", "aria-label": "Datasets to download" },
      el("div", { class: "dlrow head", "aria-hidden": "true" }, el("span", { text: "Name" }), el("span", { class: "d", text: "Domain" }), el("span", { class: "m f", text: "Frequency" }),
        el("span", { class: "m n", text: "Series" }), el("span", { class: "m", text: "File size" }), el("span", { class: "m", text: "Download" })),
      items.length ? items.map(d => {
        const zen = d.source_url && d.source_url.startsWith("https://zenodo.org/records/");
        const link = d.source_url ? el("a", { href: d.source_url, target: "_blank", rel: "noopener", title: d.source_note || `${d.file} on Zenodo` }, zen ? "Zenodo" : /^https:\/\/github\.com\/[^/]+\/[^/]+\/releases\//.test(d.source_url) ? "GitHub release" : "Source")
          : el("span", { class: "pen", title: d.source_note || "", text: "no link" });
        const row = el("div", { class: "dlrow", role: "listitem", "data-id": d.id },
          el("span", { class: "t", text: d.id }), el("span", { class: "d", text: d.title || "" }),
          el("span", { class: "m f", text: d.frequency ? frq(d.frequency) : "—" }), el("span", { class: "m n", text: d.n_series != null ? fint(d.n_series) : "—" }),
          el("span", { class: "m", text: fsize(d.bytes) }), el("span", { class: "m", }, link));
        return bindNote(row, () => el("div", {}, el("h3", { text: d.id }), el("p", { class: "lead", text: d.title || "" }),
          el("div", { class: "kv" }, el("div", {}, el("b", { text: "File: " }), d.file), el("div", {}, el("b", { text: "Size: " }), fsize(d.bytes) + " (unzipped)")),
          d.source_url ? el("p", {}, el("a", { href: d.source_url, target: "_blank", rel: "noopener" }, d.source_url)) : null,
          d.source_note ? runIn("Source.", d.source_note) : runIn("How.", `Download ${d.file.replace(/\.tsf$/, ".zip")} from the record, unzip ${d.file} into the data folder and press Refresh.`)));
      }) : el("p", { class: "empty", text: "No matching dataset." })));
  host.replaceChildren(det);
}
function datasetNote(d) {
  const nodes = [el("h3", { text: d.id.replace(/^upload:/, "") }), el("p", { class: "lead", text: d.title || "" })];
  nodes.push(el("div", { class: "kv" }, el("div", {}, el("b", { text: "File: " }), d.file), el("div", {}, el("b", { text: "Size: " }), nf1.format(d.bytes / 1e6) + " MB")));
  if (d.status === "size_mismatch") nodes.push(runIn("Size mismatch.", "The file in the data folder does not have the size given in the catalogue (possibly a different version or a broken download); download it again from its source.", "caution"));
  if (d.kind === "catalog") {
    nodes.push(el("p", {}, d.lag != null ? `Lag: ${d.lag} (${d.lag_origin === "study" ? "from the reference study" : "suggested, not in the reference study"}). ` : "No lag suggestion in the catalogue. ",
      d.integer_conversion ? "Rounding to integers is ON in the reference study." : "Rounding to integers is off."));
    if (d.bytes > BIG) nodes.push(runIn("Large file.", "The pre-run check reads the whole file; we only do this when you ask (Run step).", "caution"));
  }
  return el("div", {}, nodes);
}
async function selectDataset(id, silent) {
  S.sel.dataset = id; S.detail = null; S.detailErr = null; S.est = null; S.autoOff = false;
  persistSel();
  renderDatasetList(); renderDetail(); renderFeatures(); renderModelList(); updateRail(); refreshStale();
  try {
    S.detail = await api("dataset/" + encodeURIComponent(id));
  } catch (e) { S.detailErr = e.message; if (!silent) toast(e.message, true); }
  if (S.sel.dataset !== id) return;
  applyDatasetDefaults();
  renderDetail(); renderModel(); renderAyarlar(); renderKosu(); renderKosuDebounced(); updateRail();
  if (!silent) autoScroll($("#ddetail"), { block: "nearest", behavior: "smooth" });
}
function applyDatasetDefaults() {
  const d = S.detail, m = curModel();
  if (!d || !m) return;
  if (m.task === "global" && !S.settings.lag && d.lag == null && d.lag_suggestion) S.settings.lag = String(d.lag_suggestion);
  const inter = m.group === "aralikli";
  if (inter && d.integer_conversion && S.settings.integer === "auto") { S.settings.integer = "off"; S.autoOff = true; }
}
const PROFILE = [["smooth", "smooth", "var(--ink)"], ["erratic", "erratic", "#6f93c9"], ["intermittent", "intermittent", "var(--hl)"], ["lumpy", "lumpy", "var(--pen)"], ["all_zero", "all zero", "var(--rule)"]];
function renderDetail() {
  const host = $("#ddetail");
  if (!S.sel.dataset) { host.replaceChildren(el("p", { class: "empty", text: "Choose a dataset; its summary and sample series appear here." })); return; }
  if (S.detailErr) { host.replaceChildren(el("p", { class: "note err", text: S.detailErr })); return; }
  if (!S.detail) { host.replaceChildren(el("p", { class: "empty", text: "Reading data summary…" })); return; }
  const d = S.detail, st = d.stats, pv = d.preview;
  const lens = st ? (st.len_min === st.len_max ? fint(st.len_min) : `${fint(st.len_min)}–${fint(st.len_max)}`) : (pv.len_min === pv.len_max ? fint(pv.len_min) : `${fint(pv.len_min)}–${fint(pv.len_max)}`);
  const fact = (k, v, sm) => el("div", {}, el("dt", { text: k }), el("dd", {}, v, sm ? el("small", { text: " " + sm }) : null));
  const prof = pv.profile;
  host.replaceChildren(
    el("dl", { class: "facts" },
      fact("Frequency", frq(d.frequency)), fact("Forecast horizon", d.horizon != null ? fint(d.horizon) : "none"),
      fact("Series", st ? fint(st.n_series) : "?", st ? null : "(no summary)"), fact("Length", lens, st ? null : "(first " + pv.n_read + " series)"),
      fact("Missing values", st ? fpct(st.missing_share, 2) : "?"), fact("Share of zeros", fpct(st ? st.zero_share : pv.zero_share, 1))),
    d.stats_note ? el("p", { class: "hint", text: d.stats_note }) : null,
    d.data_source ? el("p", { class: "hint dsrc" }, sourceLine(d.data_source) + ". Request: ", (d.data_source.urls || []).slice(0, 1).map(u => el("code", { text: u })),
      (d.data_source.urls || []).length > 1 ? ` and ${d.data_source.urls.length - 1} more` : "") : null,
    d.consistency.map(w => el("p", { class: "note soft", text: w })),
    xregBlock(d),
    prof.n ? bindNote(el("div", { class: "profile", tabindex: 0 },
      el("div", { class: "hint", text: `Demand pattern (first ${prof.n} series)` }),
      el("div", { class: "bar", role: "img", "aria-label": "Distribution of demand patterns" }, PROFILE.map(([k, , c]) => prof.share[k] > 0 ? el("i", { style: `width:${prof.share[k] * 100}%;background:${c}` }) : null)),
      el("div", { class: "legend" }, PROFILE.filter(([k]) => prof.counts[k] > 0).map(([k, l, c]) => el("span", {}, el("i", { class: "sw", style: `background:${c}` }), `${l} ${fpct(prof.share[k], 0)}`)))),
      () => profileNote()) : null,
    el("div", { class: "sparks" }, pv.series.map(s => spark(s))),
  );
}
// External regressors (tsfstudio/xreg.py) for "ARIMA with external regressors": what the dataset has, and an upload.
function xregBlock(d) {
  const x = d.xreg, info = el("span", { class: "hint" });
  const input = el("input", { type: "file", accept: ".csv", hidden: true, onchange: async ev => {
    const f = ev.target.files[0]; ev.target.value = "";
    if (!f) return;
    info.textContent = ` Checking ${f.name}…`;
    try {
      const r = await fetch(`/api/upload?name=${encodeURIComponent(f.name)}&xreg_for=${encodeURIComponent(d.id)}`,
        { method: "POST", headers: { "X-TSF-Token": TOKEN }, body: f });
      const j = await r.json();
      if (!r.ok || !j.ok) { info.textContent = " " + ((j.errors || []).join(" ") || j.error || "The file was not accepted."); info.className = "note err"; return; }
      S.detail.xreg = j.xreg; renderDetail(); toast(`Regressors: ${j.xreg.names.join(", ")}`);
    } catch (e) { info.textContent = " " + e.message; info.className = "note err"; }
  } });
  const what = !x ? "No external regressors." : x.error ? `Regressor file ${x.file}: ${x.error}` :
    `External regressors (${x.file}): ${x.names.join(", ")}.`;
  return bindNote(el("p", { class: x && x.error ? "note err" : "hint", tabindex: 0 }, what + " ",
    el("button", { type: "button", class: "btn ghost small", onclick: () => input.click() }, x ? "Replace" : "Add regressors"), input, info),
    () => el("div", {}, el("h3", { text: "External regressors" }),
      el("p", { class: "lead", text: "Explanatory variables such as prices, promotions or holidays, used by “ARIMA with external regressors”." }),
      el("p", { text: "A CSV file with a date column, an optional series_name column (empty = every series) and one column per regressor. " +
        "It must hold a value for every training date and for the whole forecast horizon (for a forecast of the future: the dates after the data)." }),
      runIn("Caution.", "A test run takes the regressor values of the test window as known in advance; if they are forecasts themselves, the accuracy shown is optimistic.", "caution")));
}
function profileNote() {
  const r = S.models.ref_table.syntetos2005cat;
  return el("div", {}, el("h3", { text: "Demand pattern" }),
    el("p", { class: "lead", text: "Each series is assigned to one of four classes by its average demand interval (ADI) and the variability of its non-zero demands (CV²)." }),
    el("p", { text: "ADI < 1.32 and CV² < 0.49: smooth. ADI < 1.32, CV² ≥ 0.49: erratic. ADI ≥ 1.32, CV² < 0.49: intermittent. ADI ≥ 1.32, CV² ≥ 0.49: lumpy. Series that are all zero are counted separately." }),
    runIn("How to use it.", "If most series are intermittent or lumpy, try the Croston family (Intermittent demand group); for smooth series, classical methods such as ETS/Theta are the usual choice."),
    runIn("Caution.", "Only the first series of the dataset are scanned; the thresholds are the suggested cut-off values for classification, not evidence for choosing a model.", "caution"),
    refList([r]));
}
function spark(s) {
  const ys = s.y.filter(v => v != null);
  const lo = Math.min(...ys), hi = Math.max(...ys), W = 240, H = 44, n = s.y.length;
  let dd = "", pen = false;
  s.y.forEach((v, i) => { if (v == null) { pen = false; return; } const x = (i / Math.max(1, n - 1)) * W, y = H - 3 - ((v - lo) / (hi - lo || 1)) * (H - 8); dd += (pen ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1); pen = true; });
  return el("div", { class: "spark" }, svg("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img", "aria-label": "Series " + s.name },
    svg("path", { d: dd, fill: "none", stroke: "var(--ink)", "stroke-width": "1.3", "vector-effect": "non-scaling-stroke" })), `${s.name} · ${fint(s.n)} observations`.replace(" · ", ", "));
}

function uploadBlock() {
  const info = el("div", { id: "upinfo" });
  const fill = el("input", { type: "checkbox", id: "fillgaps" });
  const input = el("input", { type: "file", accept: ".tsf,.xlsx,.xlsm", hidden: true, onchange: ev => { if (ev.target.files[0]) doUpload(ev.target.files[0], fill.checked, info); ev.target.value = ""; } });
  const box = el("div", { class: "upload" },
    el("h3", { text: "Use your own data" }),
    el("p", { text: "Upload a .tsf file or an Excel (.xlsx) file that follows the template; Excel is converted to .tsf automatically and a validation report appears below." }),
    el("div", { class: "row-actions" },
      el("button", { type: "button", id: "upbtn", class: "btn ghost small", onclick: () => input.click() }, "Choose file"),
      el("a", { href: `/api/template.xlsx?t=${encodeURIComponent(TOKEN)}`, download: "forecast_studio_template.xlsx" }, "Download the Excel template"),
      el("label", { class: "hint", style: "display:inline-flex;gap:6px;align-items:center" }, fill, "In Excel, fill missing dates with missing values")),
    input, info);
  ["dragenter", "dragover"].forEach(t => box.addEventListener(t, ev => { ev.preventDefault(); box.classList.add("drag"); }));
  ["dragleave", "drop"].forEach(t => box.addEventListener(t, ev => { ev.preventDefault(); box.classList.remove("drag"); }));
  box.addEventListener("drop", ev => { const f = ev.dataTransfer.files[0]; if (f) doUpload(f, fill.checked, info); });
  bindNote(box, () => el("div", {}, el("h3", { text: "Use your own data" }),
    el("p", { text: "TSF (Monash format) or Excel based on the template. Excel may be in long (series, date, value) or wide format; frequency and horizon are read from the 'Meta' sheet." }),
    runIn("Validation.", "The converter reports missing dates, ordering and name adjustments. If there is an error the file is not uploaded and the reason is shown."),
    runIn("Privacy.", "The file is only copied into the 'uploads' folder on this computer.")));
  return box;
}
async function doUpload(file, fill, info) {
  // UI review M12: XMLHttpRequest reports upload progress (fetch does not); "Choose file" is disabled meanwhile.
  const mb = file.size / 1e6;
  const bar = el("progress", { max: 100, value: 0, "aria-label": "Upload progress", style: "width:220px;vertical-align:middle" });
  const pct = el("span", { class: "hint", text: " 0%" });
  info.replaceChildren(el("p", { class: "hint" }, `Uploading ${file.name} (${mb >= 1 ? nf1.format(mb) + " MB" : fint(file.size / 1e3) + " kB"})… `, bar, pct));
  const pickBtn = $("#upbtn"); if (pickBtn) pickBtn.disabled = true;
  try {
    const j = await new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open("POST", `/api/upload?name=${encodeURIComponent(file.name)}&fill_gaps=${fill ? 1 : 0}`);
      x.setRequestHeader("X-TSF-Token", TOKEN);
      x.upload.onprogress = ev => { if (ev.lengthComputable) { const p = Math.round(ev.loaded / ev.total * 100); bar.value = p; pct.textContent = p < 100 ? ` ${p}%` : " checking the file…"; } };
      x.onload = () => { let body = null; try { body = JSON.parse(x.responseText); } catch (_) { /* not JSON */ }
        if (x.status >= 200 && x.status < 300 && body) resolve(body); else reject(new Error((body && body.error) || `Upload failed (HTTP ${x.status})`)); };
      x.onerror = () => reject(new Error("Upload failed: the connection to the server was lost."));
      x.send(file);
    });
    const lines = [...(j.errors || []).map(e => "ERROR: " + e), ...(j.warnings || []).map(w => "WARNING: " + w)];
    if (!j.ok) { info.replaceChildren(el("p", { class: "note err", text: "The file was not uploaded." }), el("div", { class: "report bad", text: lines.join("\n") || "Unknown error." })); return; }
    info.replaceChildren(el("p", { class: "note soft", text: `Uploaded: ${j.id.replace(/^upload:/, "")}.` + (j.info && j.info.n_series ? ` ${j.info.n_series} series, ${frq(j.info.frequency)} frequency, horizon ${j.info.horizon}.` : "") }),
      lines.length ? el("div", { class: "report", text: lines.join("\n") }) : null);
    S.datasets = await api("datasets");
    renderVeri(); $("#upinfo").replaceWith(info.cloneNode(true));
    selectDataset(j.id);
  } catch (e) { info.replaceChildren(el("p", { class: "note err", text: e.message })); }
  finally { const b = $("#upbtn"); if (b) b.disabled = false; }
}

// ---- live data from open sources (shared/livedata.js; owner's decision 29 Nov 2026). Offered only while the computer is
// online; the fetched .tsf goes through the upload path (POST /api/upload_live) with its source, so everything after it is
// unchanged and every run's manifest.json records "data_source" (source, request URLs, UTC fetch time).
S.live = null;
function liveBlock() {
  if (S.live) { syncLive(); return S.live; }        // the same node across re-renders: the picker keeps its choices
  if (!window.LiveData) return el("div");
  const info = el("div", { id: "liveinfo" });
  const picker = window.LiveData.picker(document, { idPrefix: "dlive", fetchText: liveFetchText, onData: r => liveUpload(r, info) });
  const box = el("div", { class: "upload livebox", id: "livebox" },
    el("h3", { text: "Online source" }),
    el("p", { text: "Fetch live data from an open source: ECB exchange rates, CoinGecko crypto prices, World Bank indicators, Eurostat, or a CSV file on the web. The data is saved as a .tsf file in your uploads, with the source, the request address and the fetch time." }),
    el("p", { class: "note soft", id: "liveoff", hidden: true, text: "You are offline. Online sources need an internet connection; the datasets above and your own files work as usual." }),
    picker, info);
  bindNote(box, () => el("div", {}, el("h3", { text: "Online source" }),
    el("p", { text: "A small, fixed choice per source. Only the request recorded in the .tsf header is sent to the source; nothing about your other data leaves this computer." }),
    runIn("Reproducibility.", "The .tsf header and the run's manifest.json record the source, the full request address(es) and the UTC fetch time. Sources revise their data, so keep the .tsf with your results."),
    runIn("Gaps.", "Exchange rates are calendar-daily: a day without an ECB rate keeps the last published rate. In the other sources an absent period is a missing value (see Missing values in Settings).")));
  S.live = box;
  const sync = () => syncLive();
  window.addEventListener("online", sync); window.addEventListener("offline", sync);
  syncLive();
  return box;
}
function syncLive() {
  if (!S.live) return;
  const on = navigator.onLine !== false;
  const p = S.live.querySelector(".live"); if (p) p.hidden = !on;
  const off = S.live.querySelector("#liveoff"); if (off) off.hidden = on;
}
// A CSV address: first the browser itself (works when the file's server allows CORS), else this application fetches it
// (POST /api/fetch: public http/https addresses only, 20 MB, no local or private network addresses).
async function liveFetchText(url) {
  try {
    const r = await fetch(url);
    if (r.ok) return await r.text();
    if (r.status !== 0) throw Object.assign(new Error(`The server answered HTTP ${r.status}.`), { kind: "http" });
  } catch (e) { if (e && e.kind) throw e; }
  const j = await api("fetch", { url });
  return j.text;
}
async function liveUpload(r, info) {
  info.replaceChildren(el("p", { class: "hint", text: "Saving the data to your uploads…" }));
  let j;
  try { j = await api("upload_live", { name: r.tsf.name, text: r.tsf.text, source: r.source }); }
  catch (e) { info.replaceChildren(el("p", { class: "note err", text: "The data could not be saved: " + e.message })); return; }
  const lines = [...(j.errors || []).map(e => "ERROR: " + e), ...(j.warnings || []).map(w => "WARNING: " + w)];
  if (!j.ok) { info.replaceChildren(el("p", { class: "note err", text: "The data was not saved." }), el("div", { class: "report bad", text: lines.join("\n") || "Unknown error." })); return; }
  info.replaceChildren(el("p", { class: "note soft", text: `Saved as ${dsName(j.id)} in your uploads and selected.` }), lines.length ? el("div", { class: "report", text: lines.join("\n") }) : null);
  S.datasets = await api("datasets");
  renderVeri();
  selectDataset(j.id);
}
const sourceLine = src => `Data fetched from ${src.title || src.id} at ${String(src.fetched_utc || "?").replace("T", " ").replace("Z", " UTC")}`;

// ================================================================================================ 2 MODEL
// UI review H1/H3: a compact list with search, filter chips, a "Suggested for <dataset>" group on top and the models that
// need extra packages folded away. Each row has its own engine choice.
// Owner's decision (29 Nov 2026): the app is simple by default: one model, one run, so the list is a single-choice list
// (radio semantics, one Tab stop, Up/Down between rows). With the comparison add-on on (Past runs; saved in the runs
// folder's _settings.json) it becomes a checkbox list: several ticked models make a study, one server job running them in
// turn with the same settings, and Past runs adds the ranking block.
S.ticked = [];                 // method ids in tick order; the first is the "primary" model (its note and model settings)
S.engineFor = {};              // method id -> engine chosen in its row
S.mf = { q: "", avail: true, eng: new Set(), suggested: false };
S.addon = false;               // comparison add-on (server setting comparison_addon); off: one model, one run
const isStudy = () => S.addon && S.ticked.length > 1;
const rowRole = () => (S.addon ? "checkbox" : "radio");
const engOk = (m, k) => !!(m.engines[k] && m.engines[k].supported && m.engines[k].available);
const isAvail = m => ENGINES.some(k => engOk(m, k));
function defaultEngine(m) {
  if (engOk(m, S.sel.engine)) return S.sel.engine;
  return enginePreference().find(k => ENGINES.includes(k) && engOk(m, k)) || ENGINES.find(k => m.engines[k] && m.engines[k].supported) || ENGINES[0];
}
function rowEngine(m) { const e = S.engineFor[m.id]; return e && ENGINES.includes(e) && m.engines[e] && m.engines[e].supported ? e : defaultEngine(m); }
// Suggested for the selected data: the catalogue's recommended local and global methods, plus the Croston family when
// most profiled series are intermittent or lumpy. Returns id -> reason.
function suggested() {
  const d = S.detail, out = new Map(); if (!d || !S.models) return out;
  for (const id of d.study_methods || []) out.set(id, { tag: "study", text: "used in the reference study" });
  for (const id of [...(d.recommended_local || []), ...(d.recommended_global || [])]) if (!out.has(id))
    out.set(id, d.kind === "catalog" ? { tag: "catalogue", text: "recommended in the dataset catalogue" } : { tag: "frequency", text: "suggested for this frequency" });
  const pr = d.preview && d.preview.profile;
  const inter = pr && pr.n ? (pr.share.intermittent || 0) + (pr.share.lumpy || 0) : 0;
  if (inter > 0.5) for (const m of S.models.models) if (m.group === "aralikli" && !out.has(m.id)) out.set(m.id, { tag: "intermittent", text: `${fpct(inter, 0)} of the series are intermittent or lumpy` });
  for (const id of [...out.keys()]) if (!model(id)) out.delete(id);
  return out;
}
function engineButtons(m) {
  const cur = rowEngine(m);
  return el("span", { class: "e engseg", role: "group", "aria-label": `Engine for ${m.name}` }, ENGINES.filter(k => m.engines[k]).map(k => {
    const e = m.engines[k];
    if (!e.supported) return el("span", { class: "eng no", title: `${m.name} is not offered in the ${ENGINE_NAME[k]} engine`, text: ENGINE_SHORT[k] });
    const b = el("button", { type: "button", tabindex: -1, class: "eng" + (e.available ? "" : " miss"), "aria-pressed": String(cur === k), disabled: !e.available,
      title: e.available ? `Run ${m.name} with the ${ENGINE_NAME[k]} engine` : `${ENGINE_NAME[k]} engine: not installed`,
      onclick: ev => { ev.stopPropagation(); setRowEngine(m.id, k); } }, ENGINE_SHORT[k]);
    return bindNote(b, () => el("div", {}, el("h3", { text: ENGINE_NAME[k] + " engine" }), el("p", { class: "lead", text: m.name }), el("p", { text: e.note || "" }),
      e.available ? null : runIn("Unavailable.", (S.sys.engines[k] && S.sys.engines[k].message) || "", "caution")));
  }));
}
function mrow(m, reason) {
  const on = S.ticked.includes(m.id), avail = isAvail(m);
  const row = el("div", { class: "mrow" + (avail ? "" : " dim"), role: rowRole(), "aria-checked": String(on), tabindex: -1, "data-id": m.id,
    "aria-label": `${m.name}${reason ? ", " + reason.text : ""}${avail ? `, ${ENGINE_NAME[rowEngine(m)]} engine` : ", needs extra packages"}`,
    "aria-keyshortcuts": "Space ArrowLeft ArrowRight",
    onclick: ev => { if (!ev.target.closest(".engseg")) toggleModel(m.id); },
    onkeydown: ev => {
      if (ev.key === " " || ev.key === "Enter") { ev.preventDefault(); toggleModel(m.id); }
      else if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") {       // the row's engine, without extra tab stops
        const opts = ENGINES.filter(k => engOk(m, k)); if (opts.length < 2) return;
        ev.preventDefault();
        const i = opts.indexOf(rowEngine(m)); setRowEngine(m.id, opts[(i + (ev.key === "ArrowRight" ? 1 : opts.length - 1)) % opts.length]);
      }
    } },
    el("span", { class: "box", "aria-hidden": "true" }),
    el("span", { class: "t" }, on ? el("span", { class: "hl", text: m.name }) : m.name, reason ? el("span", { class: "why", title: reason.text, text: reason.tag }) : null),
    el("span", { class: "s", text: m.summary }),
    engineButtons(m));
  return bindNote(row, () => modelNote(m, rowEngine(m)));
}
function renderModel() {
  const sec = $("#model");
  const chip = (label, on, click, title) => el("button", { type: "button", class: "chip", "aria-pressed": String(on), title,
    onclick: () => { click(); requestAnimationFrame(() => { const b = $$("#model .chip").find(x => x.textContent === label); if (b) b.focus(); }); } }, label);
  const ds = S.sel.dataset ? dsName(S.sel.dataset) : null;
  sec.replaceChildren(
    ...secHead("model", 3, "Model", S.addon ? `Tick one method, or several to compare them in one study (comparison add-on). Its explanation appears ${noteWhere()}; each row has its own engine choice.`
      : `Choose one method. Its explanation appears ${noteWhere()}; each row has its own engine choice.`),
    ENGINES.length < 2 ? null : el("p", { class: "eng-legend" }, el("span", { class: "eng", "aria-pressed": "true" }, "Py"), "engine that will run it", el("span", { class: "eng" }, "R"), "other engine on offer",
      el("span", { class: "eng no" }, "C++"), "not offered", el("span", { class: "eng miss" }, "R"), "not installed"),
    el("div", { class: "toolbar mtools" },
      el("input", { type: "search", class: "search", placeholder: "Search: name or idea", "aria-label": "Search models", value: S.mf.q,
        oninput: ev => { S.mf.q = ev.target.value; renderModelList(); } }),
      el("div", { class: "chips-row", role: "group", "aria-label": "Filter models" },
        S.sys.cpp_only ? null : chip("Available only", S.mf.avail, () => { S.mf.avail = !S.mf.avail; renderModel(); }, "Hide the models that need packages this computer does not have"),
        ENGINES.length < 2 ? null : ENGINES.map(k => chip(ENGINE_SHORT[k], S.mf.eng.has(k), () => { S.mf.eng.has(k) ? S.mf.eng.delete(k) : S.mf.eng.add(k); renderModel(); }, `Only models the ${ENGINE_NAME[k]} engine offers`)),
        ds ? chip("Suggested for this data", S.mf.suggested, () => { S.mf.suggested = !S.mf.suggested; renderModel(); }, `Only the models suggested for ${ds}`) : null)),
    el("div", { id: "mlist" }),
    el("div", { id: "studybar", class: "studybar", "aria-live": "polite" }));
  renderModelList();
}
function renderModelList() {
  const host = $("#mlist"); if (!host) return;
  const focusId = keptFocus("#model .mrow");
  const q = S.mf.q.trim().toLowerCase();
  const sug = suggested();
  const match = m => (!q || (m.id + " " + m.name + " " + m.summary).toLowerCase().includes(q)) &&
    (!S.mf.eng.size || [...S.mf.eng].some(k => m.engines[k] && m.engines[k].supported)) && (!S.mf.suggested || sug.has(m.id));
  const all = S.models.models.filter(match);
  const hidden = S.mf.avail ? all.filter(m => !isAvail(m)) : [];
  const shown = all.filter(m => !hidden.includes(m));
  const top = shown.filter(m => sug.has(m.id));
  const blocks = [];
  if (top.length) blocks.push(el("div", { class: "group sugg" }, el("h3", { text: `Suggested for ${dsName(S.sel.dataset)}` }),
    el("p", { text: "From the dataset catalogue (the reference study's methods) and the demand profile of the data." }), top.map(m => mrow(m, sug.get(m.id)))));
  for (const g of S.models.groups) {
    const ms = shown.filter(m => m.group === g.id && !sug.has(m.id));
    if (ms.length) blocks.push(el("div", { class: "group" }, el("h3", { text: g.title }), el("p", { text: g.text }), ms.map(m => mrow(m))));
  }
  if (hidden.length) blocks.push(el("details", { class: "group unavail" }, el("summary", { text: `${hidden.length} model${hidden.length === 1 ? " needs" : "s need"} extra packages` }),
    el("p", { text: S.sys.cpp_only ? "These need the Python engine (or R), which this package does not include; they work from a source installation (see the README). Their notes say which engine they need."
      : "These are not installed on this computer; their notes say which package or engine they need." }), hidden.map(m => mrow(m, sug.get(m.id)))));
  host.replaceChildren(blocks.length ? roving(el("div", { class: "groups", role: S.addon ? "group" : "radiogroup", "aria-label": "Models" }, blocks), `.mrow[role=${rowRole()}]`)
    : el("p", { class: "empty", text: "No model matches the search and filters." }));
  restoreFocus("#model .mrow", focusId);
  renderStudyBar();
}
function renderStudyBar() {
  const host = $("#studybar"); if (!host) return;
  const ms = S.ticked.map(model).filter(Boolean);
  if (!ms.length) { host.replaceChildren(el("p", { class: "hint", text: S.addon ? "No model ticked yet." : "No model chosen yet." })); return; }
  if (!S.addon) { host.replaceChildren(el("p", {}, el("b", { text: "Model: " }), `${ms[0].name} (${ENGINE_NAME[rowEngine(ms[0])]} engine).`)); return; }
  host.replaceChildren(el("p", {},
    el("b", { text: ms.length === 1 ? "1 model: " : `Study of ${ms.length} models: ` }),
    ms.map(m => `${m.name} (${ENGINE_SHORT[rowEngine(m)]})`).join(", "),
    ms.length > 1 ? el("span", { class: "hint", text: ". They run one after another with the same settings; the comparison opens when they are done. " }) : el("span", { class: "hint", text: ". Tick more to compare them in one study. " }),
    el("button", { type: "button", class: "linkish", onclick: () => { S.ticked = []; syncSelection(); } }, "Clear")));
}
function setRowEngine(id, k) {
  S.engineFor[id] = k;
  if (!S.addon) S.ticked = [id];                    // single choice: choosing a row's engine chooses that row
  else if (!S.ticked.includes(id)) S.ticked.push(id);
  syncSelection(true);
}
function toggleModel(id) {
  const m = model(id); if (!m) return;
  if (!isAvail(m)) { toast(`${m.name} needs packages that are not installed; its note says which.`, true); return; }
  if (!S.addon) { if (S.ticked.length !== 1 || S.ticked[0] !== id) { S.ticked = [id]; syncSelection(true); } return; }
  const i = S.ticked.indexOf(id);
  if (i >= 0) S.ticked.splice(i, 1); else S.ticked.push(id);
  syncSelection(i < 0);
}
// After the ticks or a row engine changed: the primary model drives the single-run path, its note and its settings.
function syncSelection(changedPrimaryEngine) {
  const first = S.ticked[0] ? model(S.ticked[0]) : null;
  if (!first) {
    S.sel.method = null; S.params = {}; persistSel();
    Note.base = null; Note.restore();
    renderModel(); renderAyarlar(); renderKosuDebounced(); updateRail(); refreshStale();
    return;
  }
  const eng = rowEngine(first);
  if (S.sel.method !== first.id || S.sel.engine !== eng || changedPrimaryEngine) applyPrimary(first.id, eng);
  else { persistSel(); renderModel(); renderAyarlar(); renderKosuDebounced(); updateRail(); refreshStale(); }
}
function persistSel() { store.set("sel", { ...S.sel, ticked: S.ticked, engineFor: S.engineFor }); }
function applyPrimary(id, engine) {
  const m = model(id);
  const changed = S.sel.method !== id || S.sel.engine !== engine;
  S.sel.method = id; S.sel.engine = engine;
  if (changed) {
    if (m.group !== "aralikli" && S.settings.integer === "off" && S._autoOffSet) S.settings.integer = "auto";
    S._autoOffSet = false; S.autoOff = false;
    resetParams();
    if (m.group === "aralikli" && S.detail && S.detail.integer_conversion && S.settings.integer === "auto") { S.settings.integer = "off"; S.autoOff = true; S._autoOffSet = true; }
    applyDatasetDefaults();
  }
  persistSel();
  Note.hovering = false; Note.base = () => (curModel() ? modelNote(curModel()) : introNote()); Note.restore();
  renderModel(); renderAyarlar(); renderKosuDebounced(); updateRail(); refreshStale();
}
// The single-model entry point (restored selection, "Load these settings"): exactly this model with the current engine.
function selectModel(id, silent) {
  const m = model(id); if (!m) return;
  S.ticked = [id];
  S.engineFor[id] = m.engines[S.sel.engine] && m.engines[S.sel.engine].supported ? S.sel.engine : defaultEngine(m);
  applyPrimary(id, rowEngine(m));
  if (!silent) autoScroll($("#studybar"), { block: "nearest", behavior: "smooth" });
}
function resetParams() {
  const m = curModel(); S.params = {};
  if (!m) return;
  for (const p of m.params) if (p.engines.includes(S.sel.engine)) S.params[p.key] = p.default == null ? "" : String(p.default);
}

// Comparison add-on (owner's decision 29 Nov 2026): off by default, kept in the runs folder (_settings.json, GET/POST
// /api/settings) so it is the same in every browser on this computer. On: several models per study, ranking in Past runs.
async function setAddon(on) {
  try { const st = await api("settings", { comparison_addon: !!on }); S.addon = !!st.comparison_addon; }
  catch (e) { toast("The setting could not be saved: " + e.message, true); return; }
  if (S.sys) S.sys.settings = { ...(S.sys.settings || {}), comparison_addon: S.addon };
  if (!S.addon && S.ticked.length > 1) { S.ticked = S.ticked.slice(0, 1); syncSelection(); }
  else { renderModel(); renderKosuDebounced(); }
  if (S.view === "history") renderHistory();
  toast(S.addon ? "Comparison add-on on: tick several models for a study; Past runs ranks the runs you tick." : "Comparison add-on off: one model, one run.");
}
function addonToggle() {
  const id = "addon-cb";
  return el("div", { class: "addon" },
    el("label", { for: id }, el("input", { type: "checkbox", id, checked: S.addon, onchange: ev => setAddon(ev.target.checked) }), el("b", { text: " Comparison add-on" })),
    el("span", { class: "hint", text: " Off by default. On: tick several models in the Model step to run them as one study, and rank the runs ticked here (mean ranks, Friedman/Nemenyi test, critical-difference chart). Most work needs neither: download the forecasts and compare them where you like." }));
}

// ================================================================================================ 3 AYARLAR
function field(label, input, noteBuilder, changed, reset) {
  const f = el("div", { class: "field" + (changed ? " changed" : "") }, el("label", {}, el("span", { text: label }), reset || null), input);
  return noteBuilder ? bindNote(f, noteBuilder) : f;
}
function renderAyarlar() {
  const sec = $("#ayarlar");
  const m = curModel();
  if (!m) { sec.replaceChildren(...secHead("ayarlar", 4, "Settings", "Choose a model first."), el("p", { class: "empty", text: "Settings appear here according to the model you choose." })); return; }
  const d = S.detail, s = S.settings;
  const global = m.task === "global";
  const dsKind = d ? (d.kind || (entry(S.sel.dataset) || {}).kind) : null;      // UI review M5
  const inp = (key, type, ph, extra) => el("input", { type, value: s[key], placeholder: ph || "", min: extra && extra.min, step: extra && extra.step || "1", inputmode: "numeric",
    oninput: ev => { s[key] = ev.target.value; ev.target.closest(".field").classList.toggle("changed", ev.target.value !== ""); renderKosuDebounced(); } });
  const intSeg = el("div", { class: "seg", role: "group", "aria-label": "Round to integers" }, [["auto", "Dataset default" + (d ? ` (${d.integer_conversion ? "on" : "off"})` : "")], ["on", "On"], ["off", "Off"]].map(([v, l]) =>
    el("button", { type: "button", "aria-pressed": String(s.integer === v), onclick: () => { s.integer = v; S.autoOff = false; renderAyarlar(); renderKosuDebounced(); } }, l)));
  const effRound = s.integer === "on" || (s.integer === "auto" && d && d.integer_conversion);
  const roundWarn = m.group === "aralikli" && effRound ? el("p", { class: "note", text: "Rounding is on: the Croston family produces a flat demand rate (often below 0.5); once rounded, every forecast becomes 0. Choose Off." }) : null;
  const autoNote = S.autoOff && s.integer === "off" ? el("p", { class: "note soft", text: "This method is meant for intermittent demand, so we turned rounding off for you. You can change it above if you wish." }) : null;
  const missSel = el("select", { onchange: ev => { s.missing = ev.target.value; renderKosuDebounced(); } },
    S.models.missing_policies.map(p => el("option", { value: p.value, selected: s.missing === p.value }, p.label)));
  const maxQuick = el("div", { class: "quick" }, [["20", "20"], ["100", "100"], ["", "All"]].map(([v, l]) => el("button", { type: "button", class: "btn ghost small",
    onclick: () => { s.max_series = v; renderAyarlar(); renderKosuDebounced(); } }, l)));
  const metricsBox = el("div", { class: "chips", role: "group", "aria-label": "Measures" }, (S.models.metric_all || S.models.metric_defaults).map(k => bindNote(el("label", {},
    el("input", { type: "checkbox", checked: s.metrics.has(k), onchange: ev => { ev.target.checked ? s.metrics.add(k) : s.metrics.delete(k); renderKosuDebounced(); } }), S.models.metrics[k].name), () => metricNote(k))));
  const future = s.mode === "future";
  // UI review M8: the purpose of the run first, as in the browser edition.
  const modeSeg = bindNote(el("div", { class: "field modefield" }, el("div", { class: "lab", text: "Purpose" }),
    el("div", { class: "seg big", role: "group", "aria-label": "Purpose of the run" }, [["test", "Test a method"], ["future", "Forecast the future"]].map(([v, l]) =>
      el("button", { type: "button", "aria-pressed": String(s.mode === v), onclick: () => setMode(v) }, l))),
    el("p", { class: "hint", text: future ? "Fits on every observation and forecasts beyond the end of the data; nothing is scored." : "Holds out the last observations of every series and scores the forecasts against them." })),
    settingNote("mode"));
  sec.replaceChildren(
    ...secHead("ayarlar", 4, "Settings", (dsKind === "catalog" ? "Defaults come from the reference study (dataset catalogue)" : "Defaults come from the data file header") + "; edit only what you want to change."),
    modeSeg,
    el("div", { class: "grid3 sub" },
      field(future ? "Steps to forecast" : "Forecast horizon", inp("horizon", "number", d && d.horizon != null ? String(d.horizon) + (dsKind === "catalog" ? " (reference study)" : " (data)") : "from dataset", { min: 1 }), settingNote("horizon"), s.horizon !== ""),
      global ? field("Lag", inp("lag", "number", d && d.lag != null ? String(d.lag) + (dsKind === "catalog" ? " (reference study)" : " (data)") : "required", { min: 1 }), settingNote("lag", () => d && d.lag_suggestion && d.lag == null ? el("p", { class: "hint", text: `Suggestion: ${d.lag_suggestion} (based on the seasonal period; not evidence-based).` }) : null), s.lag !== "") : null,
      field("Number of series", el("div", {}, inp("max_series", "number", "all", { min: 1 }), maxQuick), settingNote("max_series"), s.max_series !== "")),
    el("div", { class: "grid2 sub" },
      bindNote(el("div", { class: "field" }, el("div", { class: "lab", text: "Round to integers" }), intSeg, roundWarn, autoNote), settingNote("integer")),
      field("Missing values", missSel, () => {
        const pol = S.models.missing_policies.find(p => p.value === s.missing);
        return el("div", {}, el("h3", { text: SETTING_NOTES.missing[0] }), el("p", { text: SETTING_NOTES.missing[1] }), pol ? runIn(pol.label + ".", pol.help) : null);
      })),
    future ? null : el("div", { class: "sub" }, bindNote(el("div", { class: "field" }, el("div", { class: "lab", text: "Measures" }), metricsBox), settingNote("metrics"))),
    el("details", { class: "adv", open: future || (s.origins !== "1" && s.origins !== "") || s.intervals.size ? true : null }, el("summary", { text: future ? "Prediction intervals" : "Rolling origin and prediction intervals" }),
      el("div", { class: "grid3 sub" },
        future ? null : field("Forecast origins", inp("origins", "number", "1", { min: 1 }), settingNote("origins"), s.origins !== "1" && s.origins !== ""),
        future ? null : field("Step between origins", inp("origin_step", "number", "horizon", { min: 1 }), settingNote("origin_step"), s.origin_step !== ""),
        field("Prediction intervals", el("div", { class: "chips", role: "group", "aria-label": "Prediction interval levels" }, [80, 90, 95].map(lv => el("label", {},
          el("input", { type: "checkbox", checked: s.intervals.has(lv), onchange: ev => { ev.target.checked ? s.intervals.add(lv) : s.intervals.delete(lv); renderKosuDebounced(); } }), `${lv}%`))),
          settingNote("intervals"), s.intervals.size > 0))),
    el("details", { class: "adv" }, el("summary", { text: "Seed and workers" }),
      el("div", { class: "grid3 sub" },
        field("Seed", inp("seed", "number", "1", { min: 0 }), settingNote("seed"), s.seed !== "1"),
        field("Workers", inp("workers", "number", "1", { min: 1 }), settingNote("workers"), s.workers !== "1")),
      el("p", { class: "hint", text: `This computer has ${S.sys.cpu || "?"} cores.` })),
    el("div", { id: "mparams" }));
  renderAyarlarParams();
}
function renderAyarlarParams() {
  const host = $("#mparams"); if (!host) return;
  const m = curModel(); if (!m) { host.replaceChildren(); return; }
  if (isStudy()) {                                    // UI review H1: one set of settings for the whole study
    host.replaceChildren(el("h3", { text: "Model settings" }),
      el("p", { class: "note soft", text: `In a study every method runs with its own default model settings (the values in its note), so the comparison is like for like. Tick a single method to change its settings.` }));
    return;
  }
  const ps = m.params.filter(p => p.engines.includes(S.sel.engine));
  const mk = p => {
    const cur = S.params[p.key] ?? "";
    const dflt = p.default == null ? "" : String(p.default);
    const changed = cur !== dflt;
    let input;
    const set = v => { S.params[p.key] = v; renderKosuDebounced(); };
    const mark = ev => { const ch = ev.target.value !== dflt; ev.target.closest(".field").classList.toggle("changed", ch); reset.hidden = !ch; };
    if (p.kind === "choice") input = el("select", { onchange: ev => { set(ev.target.value); mark(ev); } }, p.choices.map(c => el("option", { value: c.value, selected: cur === c.value }, c.label)));
    else if (p.kind === "bool") input = el("select", { onchange: ev => { set(ev.target.value); mark(ev); } }, el("option", { value: "false", selected: cur !== "true" }, "No"), el("option", { value: "true", selected: cur === "true" }, "Yes"));
    else input = el("input", { type: "number", value: cur, placeholder: p.placeholder || "", min: p.min, max: p.max, step: p.step || (p.kind === "int" ? 1 : "any"), oninput: ev => { set(ev.target.value); mark(ev); } });
    const reset = el("button", { type: "button", class: "linkish reset", hidden: !changed, onclick: () => { S.params[p.key] = dflt; renderAyarlarParams(); renderKosuDebounced(); } }, "back to default");
    return field(p.label, input, () => paramNote(p, m), changed, reset);
  };
  const main = ps.filter(p => !p.advanced), adv = ps.filter(p => p.advanced);
  host.replaceChildren(
    el("h3", { text: "Model settings" }), el("p", { class: "hint", text: m.name + " (" + ENGINE_NAME[S.sel.engine] + " engine)" }),
    ps.length ? null : el("p", { class: "empty", text: "This method has no adjustable parameters." }),
    main.length ? el("div", { class: "grid2" }, main.map(mk)) : null,
    adv.length ? el("details", { class: "adv" }, el("summary", { text: "Advanced" }), el("div", { class: "grid2 sub" }, adv.map(mk))) : null);
}

// ================================================================================================ 4 RUN
function buildConfig() { return buildConfigFor(S.sel.method, S.sel.engine, true); }
// One run's configuration; in a study every pair gets the same settings and its own default model settings (withParams false).
function buildConfigFor(method, engine, withParams) {
  const s = S.settings, m = model(method), params = {};
  if (m && withParams) for (const p of m.params) {
    if (!p.engines.includes(engine)) continue;
    const v = S.params[p.key];
    if (v === undefined || v === "") continue;
    params[p.key] = p.kind === "bool" ? v === "true" : v;
  }
  let integer = s.integer;          // a study mixing methods: intermittent-demand methods get rounding off, as for a single run
  if (!withParams && m && m.group === "aralikli" && s.integer === "auto" && S.detail && S.detail.integer_conversion) integer = "off";
  const future = s.mode === "future";
  return { dataset: S.sel.dataset, engine, method, mode: s.mode, horizon: s.horizon, lag: m && m.task === "global" ? s.lag : "", integer_conversion: integer, missing_policy: s.missing,
    max_series: s.max_series, seed: s.seed, workers: s.workers, metrics: [...s.metrics], params, origins: future ? "1" : s.origins, origin_step: future ? "" : s.origin_step, intervals: [...s.intervals] };
}
const studyPairs = () => S.ticked.map(id => [id, rowEngine(model(id))]);
function setMode(v) {
  const s = S.settings;
  if (s.mode === v) return;
  s.mode = v;
  if (v === "future" && !s.intervals.size) { s.intervals = new Set([80, 95]); S._autoIntervals = true; }
  if (v === "test" && S._autoIntervals) { s.intervals = new Set(); S._autoIntervals = false; }
  renderAyarlar(); renderKosuDebounced(); refreshStale();
}
// Load a past run's configuration into the workspace (UI review M4): dataset, model, engine, settings and parameters.
async function loadSettings(m) {
  const c = m.config || {}, dsId = m.dataset && m.dataset.id;
  if (!dsId || !entry(dsId)) { toast(`The dataset of this run (${dsId || "?"}) is not available in this data folder.`, true); return; }
  if (!model(c.method)) { toast(`The method of this run (${c.method}) is not known to this version.`, true); return; }
  S.sel.engine = c.engine || "python";
  selectModel(c.method, true);
  await selectDataset(dsId, true);
  const str = v => (v == null ? "" : String(v));
  Object.assign(S.settings, {
    horizon: str(c.horizon), lag: str(c.lag), missing: c.missing_policy || "error", max_series: str(c.max_series),
    seed: str(c.seed == null ? 1 : c.seed), workers: str(c.workers == null ? 1 : c.workers),
    origins: str(c.origins == null ? 1 : c.origins), origin_step: str(c.origin_step), intervals: new Set(c.intervals || []),
    integer: c.integer_conversion == null ? "auto" : (c.integer_conversion ? "on" : "off"), mode: c.mode === "future" ? "future" : "test",
  });
  if (Array.isArray(c.metrics)) S.settings.metrics = new Set(c.metrics.filter(k => S.models.metrics[k]));
  S.params = {};
  for (const [k, v] of Object.entries(c.params || {})) {
    if (v && typeof v === "object" && !Array.isArray(v)) for (const [k2, v2] of Object.entries(v)) S.params[`${k}.${k2}`] = String(v2);
    else S.params[k] = typeof v === "boolean" ? String(v) : String(v);
  }
  setView("work"); renderModel(); renderAyarlar(); renderKosuDebounced(); updateRail(); refreshStale();
  autoScroll($("#ayarlar"), { behavior: "smooth" });
  toast(`Settings loaded from ${runLabel(m)}. Check them, then start a run.`);
}
const renderKosuDebounced = debounce(() => refreshEstimate(false), 550);
function ready() { return !!(S.sel.dataset && S.sel.method); }
function methodAvailable() {
  if (isStudy()) return studyPairs().every(([id, e]) => engOk(model(id), e));
  const m = curModel(); return !!(m && m.engines[S.sel.engine] && m.engines[S.sel.engine].available);
}
async function refreshEstimate(manual, probe) {
  if (!ready()) { S.est = null; renderKosu(); return; }
  const ds = entry(S.sel.dataset);
  if (!manual && ds && ds.bytes > BIG) { S.est = { needsManual: true }; renderKosu(); return; }
  if (!methodAvailable()) { S.est = null; renderKosu(); return; }
  if (S.settings.mode !== "future" && S.settings.metrics.size === 0) { S.est = { ok: false, error: "Select at least one measure." }; renderKosu(); return; }
  const seq = ++S.estSeq; S.estBusy = true; renderKosu();
  try {
    if (isStudy()) {
      // A study: one pre-run check per model (same settings), summed (UI review H1).
      const rows = [];
      for (const [id, e] of studyPairs()) {
        let r;
        try { r = await api("estimate", { config: buildConfigFor(id, e, false), probe: false }); } catch (err) { r = { ok: false, error: err.message }; }
        if (seq !== S.estSeq) return;
        rows.push({ method: id, engine: e, est: r });
      }
      const oks = rows.filter(x => x.est.ok);
      const secs = oks.reduce((a, x) => a + ((x.est.runtime && x.est.runtime.seconds) || 0), 0);
      S.est = { ok: oks.length === rows.length, study: rows, error: oks.length === rows.length ? null : "Some models cannot run with these settings; see the table.",
        seconds: secs, long_running: secs > 900 || oks.some(x => x.est.long_running), blocked: oks.some(x => x.est.blocked), base: oks[0] ? oks[0].est : null };
    } else {
      const r = await api("estimate", { config: buildConfig(), probe: !!probe });
      if (seq !== S.estSeq) return;
      S.est = r;
    }
  } catch (e) { if (seq !== S.estSeq) return; S.est = { ok: false, error: e.message }; }
  S.estBusy = false; S.confirmLong = false; renderKosu();
}
function preRows(est, dl) {
  const row = (k, v) => { dl.append(el("dt", { text: k }), el("dd", {}, v)); };
  const total = S.detail && S.detail.stats ? S.detail.stats.n_series : null;
  row("Series", `${fint(est.n_series_run)}` + (total && est.n_series_run < total ? ` (of ${fint(total)})` : "") + (est.excluded ? `, ${est.excluded} series excluded` : ""));
  row(est.mode === "future" ? "Steps beyond the data" : "Horizon", fint(est.horizon));
  if (est.intervals && est.intervals.length) row("Prediction intervals", est.intervals.map(l => l + "%").join(", ") + (est.mode === "future" ? " (split conformal, calibrated on the last " + est.horizon + " observations)" : " (split conformal)"));
  if (est.origins > 1) row("Rolling origin", `${est.origins} origins, ${fint(est.origin_step)} observations apart`);
  row("Seasonality", est.seasonality.map(x => nf2.format(x)).join(", "));
  return row;
}
function renderKosu() {
  const sec = $("#kosu");
  const m = curModel(), est = S.est, running = S.job && S.job.status === "running", study = isStudy(), future = S.settings.mode === "future";
  const parts = [...secHead("kosu", 5, "Run", study ? "A study runs the ticked models one after another with the same settings; the pre-run check below adds up their estimated times."
    : "Before you start, the pre-run check shows the estimated time and memory; long runs ask for your confirmation.")];
  if (!ready()) parts.push(el("p", { class: "empty", text: "Once a dataset and a model are chosen, the pre-run check appears here." }));
  else if (!methodAvailable()) {
    const e = m.engines[S.sel.engine];
    parts.push(el("p", { class: "note err", text: study ? "A ticked model is not available in its chosen engine on this machine." : `${m.name} is not available in the ${ENGINE_NAME[S.sel.engine]} engine on this machine.` + (e && e.supported ? " " + ((S.sys.engines[S.sel.engine].message) || "") : " This method does not exist in that engine.") }));
  } else if (S.estBusy) parts.push(el("p", { class: "empty", text: study ? `Preparing the pre-run check for ${S.ticked.length} models…` : "Preparing the pre-run check…" }));
  else if (est && est.needsManual) parts.push(el("p", { class: "note soft", text: "This data file is large; the pre-run check reads all of it (a few seconds to minutes, and it uses memory)." }),
    el("div", { class: "row-actions" }, el("button", { type: "button", class: "btn ghost", onclick: () => refreshEstimate(true) }, "Run pre-run check")));
  else if (est && est.study) {
    const dl = el("dl", {});
    if (est.base) { const row = preRows(est.base, dl); row("Models", fint(est.study.length)); row("Run time", est.seconds ? `about ${mmss(est.seconds)} in total (sum of the estimates below)` : "unknown"); }
    parts.push(el("div", { class: "pre" }, dl),
      el("div", { class: "tablewrap" }, el("table", { class: "t studytab" },
        el("thead", {}, el("tr", {}, el("th", { text: "Model" }), el("th", { text: "Engine" }), el("th", { text: "Series" }), el("th", { text: "Estimated time" }), el("th", { text: "Note" }))),
        el("tbody", {}, est.study.map(x => el("tr", {}, el("td", { class: "name", text: methodName(x.method) }), el("td", { text: ENGINE_NAME[x.engine] }),
          el("td", { text: x.est.ok ? fint(x.est.n_series_run) : "—" }), el("td", { text: x.est.ok && x.est.runtime ? mmss(x.est.runtime.seconds) : "—" }),
          el("td", { class: x.est.ok ? "" : "pen", text: x.est.ok ? (x.est.warnings || []).slice(0, 1).join(" ") : x.est.error })))))),
      est.blocked ? el("p", { class: "note err", text: "Memory looks insufficient for at least one model; the study cannot start. Reduce the number of series or untick that model." }) : null);
  } else if (est && !est.ok) parts.push(el("p", { class: "note err", text: est.error }));
  else if (est) {
    const dl = el("dl", {});
    const row = preRows(est, dl);
    row("Rounding", est.integer_conversion ? "on" : "off"); if (est.lag != null) row("Lag", fint(est.lag));
    if (est.runtime) row("Run time", est.runtime.message);
    if (est.memory) row("Memory", est.memory.message);
    parts.push(el("div", { class: "pre" }, dl), est.warnings.map(w => el("p", { class: "note", text: w })),
      est.blocked ? el("p", { class: "note err", text: "Memory looks insufficient; the run cannot start. Reduce the number of series (Settings) or close other applications." }) : null);
  }
  const needConfirm = !!(est && (est.ok || est.study) && est.long_running);
  if (needConfirm) parts.push(el("label", { class: "confirm" }, el("input", { type: "checkbox", checked: S.confirmLong, onchange: ev => { S.confirmLong = ev.target.checked; renderKosu(); } }),
    el("span", { text: study ? "This study will take long; I have read the time estimates above and confirm that it should start." : "This run will take long; I have read the time estimate above and confirm that it should start." })));
  const runnable = ready() && methodAvailable() && est && est.ok && !est.blocked && (!needConfirm || S.confirmLong);
  const canRun = runnable && !running;
  const canProbe = !study && ready() && methodAvailable() && !running && !S.estBusy && (!est || !est.needsManual) && curModel().task === "local";
  const label = study ? `Start study (${S.ticked.length} models)` : future ? "Start forecast" : "Start run";
  parts.push(el("div", { class: "row-actions" },
    el("button", { type: "button", class: "btn big", disabled: !canRun, onclick: () => startRun(false) }, label),
    // the queue (service.py): while a run is going, this one can wait its turn and starts by itself
    running ? el("button", { type: "button", class: "btn ghost", disabled: !runnable, onclick: () => startRun(true),
      title: "Starts by itself when the runs before it have finished" }, "Add to queue") : null,
    study ? null : el("button", { type: "button", class: "btn ghost", disabled: !canProbe, onclick: () => refreshEstimate(true, true),
      title: "Measures the time with a real trial run on 8 series" }, "Measure time (8 series)")));
  if (S.queue && S.queue.length) parts.push(el("div", { class: "hint" }, el("b", { text: "Queue: " }),
    S.queue.map((q, k) => el("span", {}, k ? "; " : "", `${q.position}. ${runText(q.dataset, q.method, q.engine)} `,
      el("button", { type: "button", class: "btn ghost small", onclick: () => api(`jobs/${q.id}/cancel`, {}).then(refreshQueue).catch(e => toast(e.message, true)) }, "Remove")))));
  parts.push(el("div", { id: "progress" }));
  sec.replaceChildren(...parts);
  renderProgress(true);
}
async function startRun(queue) {
  try {
    const j = isStudy()
      ? await api("study", { configs: studyPairs().map(([id, e]) => buildConfigFor(id, e, false)), confirm_long: S.confirmLong, queue })
      : await api("run", { config: buildConfig(), confirm_long: S.confirmLong, queue });
    if (j.status === "queued") { toast(`Added to the queue (position ${j.position}); it starts by itself.`); refreshQueue(); return; }
    S.job = j;
    S.run = null; renderSonuc(); renderKosu(); pollJob();
  } catch (e) { toast(e.message, true); }
}
// The waiting jobs (GET /api/queue). When the running job ends, the next one has started on the server: follow it.
async function refreshQueue() {
  try { S.queue = (await api("queue")).queue; } catch (_) { return; }
  renderKosu();
}
async function followNextJob() {
  await refreshQueue();
  let sys;
  try { sys = await api("system"); } catch (_) { return; }
  S.queue = sys.queue || [];
  if (sys.job && (!S.job || sys.job.id !== S.job.id)) { S.job = sys.job; renderKosu(); pollJob(); }
}
// UI review M8 (22 Nov): one failed poll no longer stops progress for good; retry with backoff, then say the server is unreachable.
function pollJob(failures = 0) {
  clearTimeout(S.pollTimer);
  S.pollTimer = setTimeout(async () => {
    let j;
    try { j = await api("jobs/" + S.job.id); }
    catch (e) {
      if (failures < 5) return pollJob(failures + 1);
      const host = $("#progress");
      if (host) host.replaceChildren(el("p", { class: "note err", text: "Lost contact with the server (" + e.message + "). Is the Forecast Studio window still open? " },
        el("button", { type: "button", class: "btn ghost small", onclick: () => pollJob(0) }, "Try again")));
      return;
    }
    S.job = j;
    renderProgress();
    if (S.job.status === "running") return pollJob(0);
    renderKosu();
    if (S.queue && S.queue.length) setTimeout(followNextJob, 400);
    if (S.job.status === "done" && S.job.study) {
      // UI review H1: a finished study opens the comparison of its runs (the last run is also loaded into Results)
      const ids = S.job.study.run_ids;
      if (ids.length) await loadRun(ids[ids.length - 1]);
      S.compare = new Set(ids); refreshHistoryCount();
      if (ids.length > 1) { setView("history"); toast(`Study finished: ${ids.length} runs. Their comparison and ranking are below the list.`); }
      else $("#sonuc").scrollIntoView({ behavior: "smooth" });
    } else if (S.job.status === "done") { await loadRun(S.job.run_id); refreshHistoryCount(); focusResults(); }
  }, failures ? Math.min(600 * 2 ** failures, 8000) : 600);
}
// UI review M9: after a run, focus moves to the Results heading (it is a programmatic focus target, tabindex -1).
function focusResults() {
  const h = $("#h-sonuc"); if (!h) return;
  h.setAttribute("tabindex", "-1");
  $("#sonuc").scrollIntoView({ behavior: "smooth" });
  h.focus({ preventScroll: true });
}
// Durations (UI review M2): short runs are not "0:00": below 10 s one decimal, below a minute whole seconds, then m:ss.
const mmss = F.duration;
// UI review M9: progress is one <progress> element whose value and text are updated in place (not a block rebuilt every
// poll); stage changes are announced once through a separate polite live region.
function renderProgress(rebuild) {
  const host = $("#progress"); if (!host) return;
  const j = S.job;
  if (!j) { host.replaceChildren(); return; }
  if (j.status === "running") {
    let box = $(".progress", host);
    if (rebuild || !box || box.dataset.job !== j.id) {
      box = el("div", { class: "progress", "data-job": j.id },
        el("div", { class: "hint pg-what" }), el("div", { class: "pg-text" }),
        el("progress", { class: "pg-bar", max: 100, "aria-label": "Run progress" }),
        el("span", { class: "sr-only pg-live", "aria-live": "polite" }),
        el("ol", { class: "pg-items" }),
        el("div", { class: "row-actions", style: "margin-top:10px" }, el("button", { type: "button", class: "btn ghost small pg-cancel",
          onclick: () => api(`jobs/${j.id}/cancel`, {}).then(v => { S.job = v; renderProgress(); }).catch(e => toast(e.message, true)) }, "Cancel")));
      host.replaceChildren(box);
    }
    const st = j.study;
    const what = j.dataset ? (st ? `Study on ${dsName(j.dataset)}: model ${st.i} of ${st.n}, ${methodName(j.method)} (${ENGINE_NAME[j.engine] || j.engine})`
      : (j.mode === "future" ? "Forecasting the future: " : "Running: ") + runText(j.dataset, j.method, j.engine)) : "";
    $(".pg-what", box).textContent = what;
    const stage = STAGE[String(j.stage).split(" (")[0]] || j.stage;
    $(".pg-text", box).textContent = `${stage}` + (j.total > 1 ? `: series ${fint(j.done)} / ${fint(j.total)}` : "") + `, elapsed ${mmss(j.elapsed)}`;
    const bar = $(".pg-bar", box);
    if (j.total > 1) { bar.max = j.total; bar.value = Math.min(j.done, j.total); } else bar.removeAttribute("value");
    const live = $(".pg-live", box), key = (st ? `Model ${st.i} of ${st.n}. ` : "") + stage;
    if (live.dataset.key !== key) { live.dataset.key = key; live.textContent = key + "."; }
    const ol = $(".pg-items", box);
    if (st) {
      const mark = { done: "✓", error: "✗", running: "…", waiting: "", skipped: "–", cancelled: "–" };
      const sig = st.items.map(it => it.status).join(",");
      if (ol.dataset.sig !== sig) {
        ol.dataset.sig = sig;
        ol.replaceChildren(...st.items.map(it => el("li", { class: "pg-" + it.status }, el("span", { class: "mk", text: mark[it.status] || "" }),
          `${methodName(it.method)} (${ENGINE_SHORT[it.engine] || it.engine})`, it.error ? el("span", { class: "pen", text: " " + it.error }) : null)));
      }
    } else ol.hidden = true;
    const cb = $(".pg-cancel", box); cb.disabled = !!j.cancelling; cb.textContent = j.cancelling ? "Cancelling…" : "Cancel";
  } else if (j.status === "error") host.replaceChildren(el("p", { class: "note err", text: (j.study ? "Study failed: " : "Run failed: ") + j.error }));
  else if (j.status === "cancelled") host.replaceChildren(el("p", { class: "note soft", text: j.study ? `Study cancelled after ${j.study.run_ids.length} of ${j.study.n} models; their runs are in Past runs.` : "Run cancelled." }));
  else if (j.study) host.replaceChildren(el("p", { class: "note soft" }, `Study finished (${mmss(j.elapsed)}): ${j.study.run_ids.length} of ${j.study.n} models. ` + (j.error ? j.error + " " : ""),
    el("button", { type: "button", class: "linkish", onclick: () => { S.compare = new Set(j.study.run_ids); setView("history"); } }, "Open the comparison")));
  else if (runIsStale()) host.replaceChildren(el("p", { class: "note", text: `The last run (${runLabel(S.run.detail.manifest)}) finished. Its results below do not match your current selection; start a run to get results for ${selLabel()}.` }));
  else host.replaceChildren(el("p", { class: "note soft", text: `Run finished (${mmss(j.elapsed)}). Results are below.` }));
}

// ================================================================================================ 5 RESULTS
// Method names, not ids, in labels (UI review L1).
const methodName = id => { const mm = S.models && id ? model(id) : null; return mm ? mm.name : (id || "?"); };
const dsName = id => String(id || "?").replace(/^upload:/, "");
const runText = (ds, method, engine) => `${dsName(ds)}, ${methodName(method)} (${ENGINE_NAME[engine] || engine || "?"})`;
function runLabel(m) { const c = m.config, d = m.dataset; return runText(d.id, c.method, c.engine); }
// True when the shown run was made with a different dataset/method/engine than the current selection (UI review H4).
function runIsStale() {
  if (!S.run || !S.run.detail) return false;
  const m = S.run.detail.manifest;
  if (!S.sel.dataset || !S.sel.method) return false;              // nothing chosen yet: an opened run is not "stale"
  if (isStudy()) return m.dataset.id !== S.sel.dataset || !studyPairs().some(([id, e]) => id === m.config.method && e === m.config.engine);
  return m.dataset.id !== S.sel.dataset || m.config.method !== S.sel.method || m.config.engine !== S.sel.engine;
}
function selLabel() { return runText(S.sel.dataset, S.sel.method, S.sel.engine); }
function renderStaleNote() {
  const host = $("#stalenote"); if (!host) return;
  host.replaceChildren(...(runIsStale() ? [el("p", { class: "note err", text: `These results are from an earlier run (${runLabel(S.run.detail.manifest)}), not from your current selection (${selLabel()}). Start a run to replace them.` })] : []));
}
function refreshStale() { renderStaleNote(); if (S.job) renderProgress(); }
async function loadRun(id) {
  try {
    const detail = await api("runs/" + encodeURIComponent(id));
    const names = (await api(`runs/${encodeURIComponent(id)}/names`)).names;
    S.run = { id, detail, names, series: null, errors: null, sort: null, desc: true, q: "", offset: 0, hist: null, histMetric: null, cur: null };
    const cols = detail.metrics_columns;
    S.run.histMetric = cols.includes("MASE") ? "MASE" : cols[0];
    S.run.shortMetric = S.run.histMetric;
    renderSonuc(); updateRail();
    await Promise.all(detail.future ? [showSeries(names[0])] : [loadErrors(), loadHist(), showSeries(names[0])]);
  } catch (e) { toast(e.message, true); }
}
async function loadErrors() {
  const r = S.run; if (!r) return;
  const qs = new URLSearchParams({ offset: r.offset, limit: 20, q: r.q || "" });
  if (r.sort) { qs.set("sort", r.sort); qs.set("dir", r.desc ? "desc" : "asc"); }
  r.errors = await api(`runs/${encodeURIComponent(r.id)}/errors?${qs}`);
  renderErrorTable();
}
async function loadHist() {
  const r = S.run; if (!r) return;
  r.hist = await api(`runs/${encodeURIComponent(r.id)}/hist?metric=${encodeURIComponent(r.histMetric)}`);
  renderHist();
}
async function showSeries(name) {
  const r = S.run; if (!r || !name) return;
  try { r.series = await api(`runs/${encodeURIComponent(r.id)}/series?name=${encodeURIComponent(name)}`); r.cur = name; renderChart(true); } catch (e) { toast(e.message, true); }
}
function renderSonuc() {
  const sec = $("#sonuc");
  const r = S.run;
  const head = secHead("sonuc", 6, "Results", r && r.detail.future ? "A forecast of the future: the chart shows each series with its forecast and intervals; the files hold the forecast table."
    : "When a run finishes, the summary, diagnostics, a sample-series chart and per-series errors appear here.");
  if (!r) { sec.replaceChildren(...head, el("p", { class: "empty", text: S.job && S.job.status === "running" ? "Run in progress…" : "No results yet. Start a run or open one from Past runs." })); return; }
  const m = r.detail.manifest, d = r.detail, dg = d.diagnostics || {};
  const fact = (k, v, flag) => el("div", { class: flag ? "flag" : "" }, el("dt", { text: k }), el("dd", {}, v));
  const fbs = d.fallbacks || [], nfb = (m.fallbacks && m.fallbacks.count) || 0;
  const cfg = m.config || {}, eng = m.engine || {}, sw = m.software || {};
  const kv = (k, v) => (v == null || v === "" ? null : el("div", {}, el("dt", { text: k }), el("dd", { text: String(v) })));
  const params = cfg.params && Object.keys(cfg.params).length ? Object.entries(cfg.params).map(([k, v]) => `${k} = ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ") : "library defaults";
  const versions = Object.entries(eng.versions || {}).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join(", ");
  const warns = (m.warnings || []);
  const flagZero = dg.series_all_zero_forecast_share != null && dg.series_all_zero_forecast_share > 0.5;
  const diagItem = (k, v, flag, note) => bindNote(el("div", { class: flag ? "flag" : "", tabindex: 0 }, el("dt", { text: k }), el("dd", { text: v })), note);
  sec.replaceChildren(...head,
    el("div", { id: "stalenote", role: "status" }),
    el("p", { class: "rtitle" }, d.future ? "Forecast of the future: " : null, el("span", { class: "hl", text: runLabel(m) })),
    el("p", { class: "rsub", text: r.id }),
    m.data_source ? el("p", { class: "hint dsrc", text: sourceLine(m.data_source) + " (recorded in manifest.json)." }) : null,
    el("div", { class: "row-actions" }, el("button", { type: "button", class: "btn ghost small", onclick: () => loadSettings(m) }, "Load these settings into the workspace")),
    el("dl", { class: "facts" }, fact("Series", fint(m.dataset.n_series_run)), fact(d.future ? "Steps beyond the data" : "Horizon", fint(m.config.effective_horizon)), fact("Run time", mmss(m.engine.elapsed_sec || 0)),
      fact("Fallback forecasts", fint(nfb), nfb > 0), fact("Rounding", m.config.effective_integer_conversion ? "on" : "off")),
    // UI review M3: which series fell back to the seasonal-naive forecast, and why.
    nfb > 0 ? el("details", { class: "fbdetails" },
      el("summary", { text: `${fint(nfb)} series received the fallback forecast (seasonal naive) instead of ${cfg.method}. Show which and why` }),
      el("div", { class: "tablewrap" }, el("table", { class: "t" }, el("thead", {}, el("tr", {}, el("th", { text: "Series" }), el("th", { text: "Reason" }))),
        el("tbody", {}, fbs.map(f => el("tr", {}, el("td", { class: "name", text: f.series_name || String(f.series_index) }), el("td", { text: f.message || "" })))))),
      nfb > fbs.length ? el("p", { class: "hint", text: `Showing the first ${fbs.length}. The full list is in fallbacks.csv (Files, below).` }) : null) : null,
    // UI review M4: what produced these numbers, without opening manifest.json.
    el("details", { class: "runcfg" }, el("summary", { text: "Run configuration (for reproducing this result)" }),
      el("dl", { class: "kvlist" },
        kv("Method / engine", `${cfg.method} / ${ENGINE_NAME[cfg.engine] || cfg.engine}`), kv("Parameters", params),
        kv("Horizon", cfg.effective_horizon), kv("Seasonal periods", (cfg.effective_seasonality || []).map(p => +(+p).toFixed(4)).join(", ")),
        kv("Lag", cfg.lag), kv("Prediction intervals", cfg.intervals && cfg.intervals.length ? cfg.intervals.map(l => l + "%").join(", ") + " (split conformal)" : null), kv("Forecast origins", cfg.origins > 1 ? `${cfg.origins} (step ${m.split.origin_step})` : null), kv("Seed", cfg.seed), kv("Workers", cfg.workers), kv("Missing values", cfg.missing_policy),
        kv("Series limit", cfg.max_series || "all"), kv("Measures", (cfg.metrics || []).join(", ")),
        kv("Data file SHA-256", m.dataset && m.dataset.sha256),
        kv("Data source", m.data_source && `${m.data_source.title || m.data_source.id}, fetched ${m.data_source.fetched_utc}: ${(m.data_source.urls || []).join(" ")}`),
        kv("Engine versions", versions),
        kv("Forecast Studio", sw.tsfstudio && `${sw.tsfstudio} (Python ${sw.python}, ${sw.platform || ""})`), kv("Created (UTC)", (m.created_utc || "").replace("T", " ").slice(0, 19)))),
    warns.length ? el("div", { id: "runwarn", tabindex: "-1" }, warns.map(w => el("p", { class: "note", text: w }))) : null,
    flagZero ? el("p", { class: "note err", text: `${fpct(dg.series_all_zero_forecast_share, 0)} of the series received only 0 forecasts. MAE, MASE and WAPE can make this look good; SMAPE approaches exactly 2.0.` + (m.config.effective_integer_conversion ? " Turn off rounding to integers and run again." : " Rounding is already off, so the forecasts themselves are zero (typical for a naive method on sparse series); do not rely on these measures alone.") }) : null,
    d.future ? futureBlock(r) : resultTables(r, m, d, dg, flagZero, diagItem),
    el("h3", { text: "Sample series" }), el("div", { id: "chartbar" }), el("div", { id: "chart", class: "chart" }),
    d.future ? null : [el("h3", { text: "Error distribution" }), el("div", { id: "histbar" }), el("div", { id: "hist", class: "chart" }),
      el("h3", { text: "Errors by series" }), el("div", { id: "errtable" })],
    el("h3", { text: "Files" }),
    // UI review M8: one line per file, and the whole run as one zip
    el("div", { class: "row-actions" }, el("a", { class: "btn ghost small", href: `/api/runs/${encodeURIComponent(r.id)}/zip?t=${encodeURIComponent(TOKEN)}`, download: `${r.id}.zip` }, "Download all (.zip)"),
      // one printable page (app/report.py); opens in a new tab, where the browser can print it or save it as PDF
      el("a", { class: "btn ghost small", href: `/api/runs/${encodeURIComponent(r.id)}/report?t=${encodeURIComponent(TOKEN)}`, target: "_blank", rel: "noopener" }, "Report (print / PDF)")),
    el("dl", { class: "files" }, d.files.map(f => el("div", {}, el("dt", {}, el("a", { href: fileUrl(r.id, f.key), download: f.name }, f.name)), el("dd", { text: f.about || "" })))));
  renderStaleNote();
  renderChartBar();
}
function futureBlock(r) {
  return el("p", { class: "note soft", text: "A forecast beyond the end of the data has no actual values yet, so there are no error measures. forecast_table.csv (Files, below) has one row per series and step with its date" +
    (((r.detail.manifest.config || {}).intervals || []).length ? " and the prediction-interval bounds." : ".") });
}
function resultTables(r, m, d, dg, flagZero, diagItem) {
  return [el("h3", { text: "Summary" }),
    m.split && m.split.origins > 1 ? el("p", { class: "note soft", text: `Rolling origin: ${m.split.origins} forecast origins, ${m.split.origin_step} observations apart. Each series' measures are the mean over its origins; the chart and the forecast files show the latest origin, and the files ending in "by_origin" hold every origin.` }) : null,
    el("div", { class: "tablewrap" }, summaryTable(d.summary)),
    m.wrmsse ? el("p", { class: m.wrmsse.complete ? "note soft" : "note" }, el("b", { text: `WRMSSE ${nf3fix.format(m.wrmsse.value)}` }), ` (M5 measure over the 12 levels of the product and store hierarchy; weights: ${m.wrmsse.weights}` + (m.wrmsse.weights.startsWith("unit") ? ", not the official dollar weights: place M5's sell_prices.csv and calendar.csv in the data folder's m5 subfolder for those" : "") + "). " + (m.wrmsse.complete ? "Per-level values are in wrmsse.csv." : "Only part of the dataset was run, so the hierarchy is incomplete and the value is not comparable with M5 results.")) : null,
    el("h3", { text: "Forecast diagnostics" }),
    el("dl", { class: "diag" },
      diagItem("Share of zero forecasts", fpct(dg.zero_forecast_share, 1), flagZero, () => diagNote("zero_f")),
      diagItem("Share of zero actuals", fpct(dg.zero_actual_share, 1), false, () => diagNote("zero_a")),
      diagItem("Total bias", F.signedPct(dg.bias_pct, 1), false, () => diagNote("bias")),
      diagItem("Mean forecast / actual", `${fmtM("MAE", dg.mean_forecast)} / ${fmtM("MAE", dg.mean_actual)}`, false, () => diagNote("mean")))];
}
function diagNote(k) {
  const T = {
    zero_f: ["Share of zero forecasts", "The proportion of forecasts that equal 0 in the test window. With intermittent demand, when forecasts are rounded or a flat rate stays small, this share approaches 1; such a model can look good on error measures but is useless for an inventory decision."],
    zero_a: ["Share of zero actuals", "The proportion of test-window points where actual demand is 0; it indicates how intermittent the data are."],
    bias: ["Total bias", "(Σ forecast − Σ actual) / Σ actual. Negative: systematic under-forecasting (stock-out risk); positive: over-forecasting (excess-stock risk). This is a preliminary indicator; inventory outcomes such as service level and stock cost are not computed in this version."],
    mean: ["Mean forecast / actual", "The mean of forecasts and of actuals over the test points; useful for seeing the scale of the bias."],
  }[k];
  return el("div", {}, el("h3", { text: T[0] }), el("p", { text: T[1] }), refList([S.models.ref_table.hyndman2006]));
}
function summaryTable(rows) {
  const best = {};
  const t = el("table", { class: "t" }, el("thead", {}, el("tr", {}, ["Measure", "Mean", "Median", "Unit", "Valid series", "Excluded"].map(h => el("th", { text: h, class: h === "Unit" ? "unit" : null })))),
    el("tbody", {}, rows.map(r => bindNote(el("tr", { tabindex: 0 }, el("td", { class: "name", text: mName(r.Metric) }),
      el("td", { text: fmtM(r.Metric, r.Mean) }), el("td", { text: fmtM(r.Metric, r.Median) }), el("td", { class: "unit", text: (S.models.metrics[r.Metric] || {}).unit || "" }),
      el("td", { text: fint(r.N_valid) }), el("td", { text: fint(r.N_excluded) })), () => metricNote(r.Metric)))));
  return t;
}
// ---- series chart
function niceTicks(lo, hi, n) {
  const span = hi - lo, raw = span / Math.max(1, n), p = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / p;
  const step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p, out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(+v.toPrecision(12));
  return out;
}
// Axis labels: one number of decimals per axis, from the tick step, so labels line up (UI review M4); true minus sign.
function tickFmt(ticks) {
  const st = ticks.length > 1 ? Math.abs(ticks[1] - ticks[0]) : Math.abs(ticks[0] || 1);
  const d = st > 0 ? Math.max(0, Math.min(6, -Math.floor(Math.log10(st) + 1e-9))) : 0;
  return v => F.num(v, d);
}
function renderChartBar() {
  const r = S.run; if (!r) return;
  const cols = r.detail.metrics_columns;
  const datalist = el("datalist", { id: "snames" }, r.names.slice(0, 3000).map(n => el("option", { value: n })));
  const input = el("input", { type: "text", class: "search", style: "width:150px", list: "snames", value: r.cur || "", "aria-label": "Series name",
    onchange: ev => { if (r.names.includes(ev.target.value)) showSeries(ev.target.value); else toast("No series with this name.", true); } });
  const step = k => { const i = r.names.indexOf(r.cur); showSeries(r.names[(i + k + r.names.length) % r.names.length]); };
  const pick = async which => {
    const nv = r.detail.summary.find(x => x.Metric === r.shortMetric)?.N_valid || 1;
    const off = which === "max" ? 0 : which === "min" ? 0 : Math.floor(nv / 2);
    const res = await api(`runs/${encodeURIComponent(r.id)}/errors?sort=${encodeURIComponent(r.shortMetric)}&dir=${which === "min" || which === "med" ? "asc" : "desc"}&offset=${off}&limit=1`);
    if (res.rows[0]) showSeries(res.rows[0].series_name);
  };
  $("#chartbar").replaceChildren(el("div", { class: "chartbar" },
    el("button", { type: "button", class: "btn ghost small", onclick: () => step(-1), "aria-label": "Previous series" }, "‹"), input,
    el("button", { type: "button", class: "btn ghost small", onclick: () => step(1), "aria-label": "Next series" }, "›"), datalist,
    r.detail.future ? null : [el("span", { class: "hint", text: "Show the series with:" }),
    // UI review M9: one select instead of three buttons (the toolbar wrapped to ~190 px on a phone)
    el("select", { "aria-label": "Which series to show", onchange: ev => { if (ev.target.value) pick(ev.target.value); ev.target.value = ""; } },
      el("option", { value: "" }, "choose…"), el("option", { value: "max" }, "highest error"), el("option", { value: "med" }, "median error"),
      el("option", { value: "min" }, "lowest error")),
    el("span", { class: "hint", text: "by" }),
    el("select", { "aria-label": "Measure", onchange: ev => { r.shortMetric = ev.target.value; } }, cols.map(c => el("option", { value: c, selected: c === r.shortMetric }, mName(c))))]),
    chartLegend(r.detail && r.detail.future, ((r.detail.manifest.config || {}).intervals || []).length > 0));
  if (r.series) renderChart(false);
}
function chartLegend(future, intervals) {
  const sw = (w, ...kids) => svg("svg", { width: w, height: 12, "aria-hidden": "true" }, ...kids);
  return el("div", { class: "legend-line" },
    el("span", {}, sw(26, svg("line", { x1: 0, x2: 26, y1: 6, y2: 6, stroke: "var(--pencil)", "stroke-width": 1.5 })), "history"),
    future ? null : el("span", {}, sw(26, svg("line", { x1: 0, x2: 26, y1: 6, y2: 6, stroke: "var(--ink)", "stroke-width": 2 }), svg("circle", { cx: 13, cy: 6, r: 3, fill: "var(--ink)" })), "actual (test)"),
    el("span", {}, sw(26, svg("line", { x1: 0, x2: 26, y1: 6, y2: 6, stroke: "var(--blue)", "stroke-width": 2 }), svg("circle", { cx: 13, cy: 6, r: 3, fill: "var(--white)", stroke: "var(--blue)", "stroke-width": 1.6 })), "forecast"),
    !intervals ? null : el("span", {}, sw(26, svg("line", { x1: 0, x2: 26, y1: 3, y2: 3, stroke: "var(--blue)", "stroke-width": 1, "stroke-dasharray": "3 2" }), svg("line", { x1: 0, x2: 26, y1: 9, y2: 9, stroke: "var(--blue)", "stroke-width": 1, "stroke-dasharray": "3 2" })), "interval bounds"),
    el("span", {}, sw(18, svg("rect", { class: "band-sw", x: 0, y: 1, width: 18, height: 10 }), svg("line", { x1: 0, x2: 18, y1: 1, y2: 1, stroke: "var(--hl)", "stroke-width": 2 })), future ? "beyond the data" : "forecast horizon"));
}
// The series chart (UI review M1–M3): a light horizon band with a highlighter rule on top, a solid forecast line with
// hollow markers, dashed interval bounds, real dates on the first / cut-off / last ticks when the data has timestamps, and
// a readout that follows the pointer (mouse, pen or touch) or the keyboard (Left/Right, Home/End on the focused chart).
function renderChart(sweep) {
  const r = S.run, d = r && r.series, host = $("#chart"); if (!host || !d) return;
  const input = $("#chartbar input"); if (input) input.value = d.name;
  const W = Math.round(Math.max(330, Math.min(780, (host.clientWidth || 780) - 2))), narrow = W < 520, H = narrow ? 270 : 310, m = { l: narrow ? 46 : 58, r: 14, t: 22, b: 34 };
  const hist = d.history, nh = hist.length, H_ = d.horizon, N = nh + H_;
  const test = d.test || [], future = !!d.future, band = d.band, dates = d.dates && d.dates.length === N ? d.dates : null;
  const vals = [...hist, ...test, ...d.forecast, ...(band ? [...band.lower, ...band.upper] : [])].filter(v => v != null && Number.isFinite(v));
  if (!vals.length) { host.replaceChildren(el("p", { class: "empty", text: "No data to plot for this series." })); return; }
  let lo = Math.min(...vals), hi = Math.max(...vals); if (lo === hi) { lo -= 1; hi += 1; }
  const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
  const iw = W - m.l - m.r, step = iw / N;
  const x = i => m.l + (i + 0.5) * step, y = v => m.t + (1 - (v - lo) / (hi - lo)) * (H - m.t - m.b);
  const path = (arr, off) => { let s = "", pen = false; arr.forEach((v, i) => { if (v == null) { pen = false; return; } s += (pen ? "L" : "M") + x(i + off).toFixed(1) + " " + y(v).toFixed(1); pen = true; }); return s; };
  const yt = niceTicks(lo, hi, 5);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", tabindex: 0, class: "series-svg",
    "aria-label": `Series ${d.name}: history${future ? "" : ", test actuals"} and a ${H_}-step forecast. Use the Left and Right arrow keys to read the values.` });
  const bx = x(nh) - step / 2;
  g.append(svg("rect", { class: "band", x: bx, y: m.t, width: H_ * step, height: H - m.t - m.b }),
    svg("line", { x1: bx, x2: bx + H_ * step, y1: m.t + 1, y2: m.t + 1, stroke: "var(--hl)", "stroke-width": 2 }));
  const yf = tickFmt(yt);
  yt.forEach(v => { g.append(svg("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: "var(--rule-soft)", "stroke-width": 1 }), svg("text", { x: m.l - 8, y: y(v) + 4, "text-anchor": "end" }, yf(v))); });
  g.append(svg("line", { x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b, stroke: "var(--ink)", "stroke-width": 1 }));
  const tick = (px, label, anchor) => g.append(svg("line", { x1: px, x2: px, y1: H - m.b, y2: H - m.b + 4, stroke: "var(--ink)" }),
    svg("text", { x: px, y: H - m.b + 17, "text-anchor": anchor || "middle" }, label));
  const cutLabel = future ? "end of data" : "cut-off";
  if (dates) {
    // dates: the first observation shown, the cut-off (last training point) and the horizon end; nothing in between
    // (labels that would overlap are dropped: about 6 px per character at this size)
    const cutText = narrow ? dates[nh - 1] : `${dates[nh - 1]} (${cutLabel})`, wEnd = dates[N - 1].length * 6;
    tick(x(0), dates[0], "start");
    if (nh > 0 && bx - cutText.length * 6 > x(0) + dates[0].length * 6 + 6 && x(N - 1) - wEnd > bx + 6) tick(bx, cutText, "end");
    else if (nh > 0) g.append(svg("line", { x1: bx, x2: bx, y1: H - m.b, y2: H - m.b + 4, stroke: "var(--ink)" }));
    tick(x(N - 1), dates[N - 1], "end");
  } else {
    // steps relative to the cut-off (t−10, t−20 …), horizon end t+H
    const stepx = Math.max(1, Math.round(nh / 5 / 5) * 5 || 1);
    for (let j = 1; j * stepx < nh; j++) tick(x(nh - j * stepx) - step / 2, "t" + F.MINUS + (j * stepx));
    g.append(svg("text", { x: bx - 4, y: H - m.b + 17, "text-anchor": "end" }, cutLabel));
    g.append(svg("text", { x: x(N - 1) + step / 2 - 2, y: H - m.b + 17, "text-anchor": "end" }, "t+" + H_));
  }
  g.append(svg("line", { x1: bx, x2: bx, y1: m.t, y2: H - m.b, stroke: "var(--ink)", "stroke-width": 1, "stroke-dasharray": "2 3" }));
  if (band) {                                         // prediction interval: a faint area and dashed bounds
    let s = "", ok = true;
    band.upper.forEach((v, i) => { if (v == null) ok = false; else s += (s ? "L" : "M") + x(nh + i).toFixed(1) + " " + y(v).toFixed(1); });
    for (let i = band.lower.length - 1; i >= 0; i--) { const v = band.lower[i]; if (v == null) ok = false; else s += "L" + x(nh + i).toFixed(1) + " " + y(v).toFixed(1); }
    if (ok && s) g.append(svg("path", { d: s + "Z", fill: "var(--blue)", opacity: 0.1, stroke: "none" }));
    for (const arr of [band.lower, band.upper]) g.append(svg("path", { d: path(arr, nh), fill: "none", stroke: "var(--blue)", "stroke-width": 1.2, "stroke-dasharray": "4 3" }));
  }
  g.append(svg("path", { d: path(hist, 0), fill: "none", stroke: "var(--pencil)", "stroke-width": 1.5 }));
  if (test.length) {
    g.append(svg("path", { d: path(test, nh), fill: "none", stroke: "var(--ink)", "stroke-width": 2 }));
    test.forEach((v, i) => v != null && g.append(svg("circle", { cx: x(nh + i), cy: y(v), r: 3, fill: "var(--ink)" })));
  }
  g.append(svg("path", { d: path(d.forecast, nh), fill: "none", stroke: "var(--blue)", "stroke-width": 2.2 }));
  d.forecast.forEach((v, i) => v != null && g.append(svg("circle", { cx: x(nh + i), cy: y(v), r: 3.2, fill: "var(--white)", stroke: "var(--blue)", "stroke-width": 1.7 })));
  // interaction: one crosshair index for pointer and keyboard; the text goes to a polite live line under the chart
  const cross = svg("line", { y1: m.t, y2: H - m.b, stroke: "var(--blue)", "stroke-width": 1, opacity: 0 });
  g.append(cross);
  const readLine = el("p", { class: "readout-line", "aria-live": "polite" }, " ");
  const v4 = v => fmt(v);
  let cur = null;
  const show = i => {
    cur = Math.max(0, Math.min(N - 1, i));
    cross.setAttribute("x1", x(cur)); cross.setAttribute("x2", x(cur)); cross.setAttribute("opacity", 1);
    const when = dates ? dates[cur] + ": " : "";
    if (cur < nh) readLine.textContent = `${when}${dates ? "" : `t${F.MINUS}${nh - cur}: `}history ${hist[cur] == null ? "—" : v4(hist[cur])}`;
    else {
      const k = cur - nh, a = test[k], f = d.forecast[k];
      readLine.textContent = `${when}${dates ? "" : `t+${k + 1}: `}` + (future ? "" : `actual ${v4(a)}, `) + `forecast ${v4(f)}` +
        (band ? `, ${band.level}% interval ${v4(band.lower[k])} to ${v4(band.upper[k])}` : "") + (!future && a != null && f != null ? `, error ${v4(f - a)}` : "");
    }
  };
  const hide = () => { cross.setAttribute("opacity", 0); };
  const ov = svg("rect", { x: m.l, y: m.t, width: iw, height: H - m.t - m.b, fill: "transparent", style: "touch-action: pan-y" });
  const at = ev => { const bb = g.getBoundingClientRect(), px = (ev.clientX - bb.left) / bb.width * W; return Math.floor((px - m.l) / step); };
  ov.addEventListener("pointermove", ev => show(at(ev)));
  ov.addEventListener("pointerdown", ev => show(at(ev)));
  ov.addEventListener("pointerleave", ev => { if (ev.pointerType === "mouse") hide(); });
  g.addEventListener("keydown", ev => {
    const k = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
    if (k) { ev.preventDefault(); show(cur == null ? nh : cur + k * (ev.shiftKey ? 10 : 1)); }
    else if (ev.key === "Home") { ev.preventDefault(); show(0); }
    else if (ev.key === "End") { ev.preventDefault(); show(N - 1); }
  });
  g.addEventListener("focus", () => { if (cur == null) show(nh); });
  g.append(ov);
  host.className = "chart" + (sweep ? " sweep" : "");
  host.replaceChildren(g, readLine);
  if (d.note) host.append(el("p", { class: "note soft", text: d.note }));
  if (band) host.append(el("p", { class: "hint", style: "margin:6px 10px 0", text: `Dashed lines: the ${band.level}% prediction interval (split conformal).` + (d.band_moved ? ` ${d.band_moved} bounds fell on the wrong side of the forecast on the calibration window and were moved to the forecast.` : "") }));
  const er = d.errors || {};
  if (Object.keys(er).length) host.append(el("p", { class: "hint", style: "margin:6px 10px 8px", text: "This series: " + Object.entries(er).map(([k, v]) => `${mName(k)} ${fmtM(k, v)}`).join(", ") }));
}
// ---- distribution
// UI review M3: mean and median are named in a legend line under the chart (not as text in the plot, where they collided
// with the bars and each other); the bars and reference lines carry the same colours.
function renderHist() {
  const r = S.run, h = r && r.hist, host = $("#hist"); if (!host) return;
  const cols = r.detail.metrics_columns;
  $("#histbar").replaceChildren(el("div", { class: "chartbar" }, el("span", { class: "hint", text: "Measure:" }),
    el("select", { "aria-label": "Distribution measure", onchange: ev => { r.histMetric = ev.target.value; loadHist(); } }, cols.map(c => el("option", { value: c, selected: c === r.histMetric }, mName(c)))),
    h && h.n ? el("span", { class: "hint", text: `${fint(h.n)} series` + (h.clipped ? `; the highest ${fint(h.clipped)} series are left out of view (above the 98th percentile)` : "") }) : null));
  if (!h || !h.n) { host.replaceChildren(el("p", { class: "empty", text: "No valid values for this measure." })); return; }
  const W = Math.round(Math.max(330, Math.min(780, (host.clientWidth || 780) - 2))), H = W < 520 ? 200 : 220, m = { l: 40, r: 14, t: 14, b: 34 }, iw = W - m.l - m.r, ih = H - m.t - m.b;
  const mx = Math.max(...h.counts), n = h.counts.length, bw = iw / n, lo = h.edges[0], hi = h.edges[n];
  const x = v => m.l + (v - lo) / (hi - lo) * iw, y = c => m.t + (1 - c / mx) * ih;
  const mf = v => fmtM(r.histMetric, v);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Distribution of ${mName(r.histMetric)} over ${h.n} series: mean ${mf(h.mean)}, median ${mf(h.median)}` });
  niceTicks(0, mx, 4).forEach(v => g.append(svg("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: "var(--rule-soft)" }), svg("text", { x: m.l - 8, y: y(v) + 4, "text-anchor": "end" }, fint(v))));
  h.counts.forEach((c, i) => g.append(svg("rect", { x: m.l + i * bw + 1, y: y(c), width: Math.max(1, bw - 2), height: ih - (y(c) - m.t), fill: "var(--ink)", opacity: 0.78 }, svg("title", {}, `${mf(h.edges[i])} – ${mf(h.edges[i + 1])}: ${c} series`))));
  g.append(svg("line", { x1: m.l, x2: W - m.r, y1: m.t + ih, y2: m.t + ih, stroke: "var(--ink)" }));
  const xt = niceTicks(lo, hi, 6), xf = tickFmt(xt);
  xt.forEach(v => g.append(svg("text", { x: x(v), y: H - m.b + 17, "text-anchor": "middle" }, xf(v))));
  const mark = (v, dash, color) => { if (v >= lo && v <= hi) g.append(svg("line", { x1: x(v), x2: x(v), y1: m.t, y2: m.t + ih, stroke: color, "stroke-width": 2, "stroke-dasharray": dash })); };
  mark(h.mean, "", "var(--pen)"); mark(h.median, "4 3", "var(--blue)");
  const key = (color, dash, label, v) => el("span", {}, svg("svg", { width: 22, height: 12, "aria-hidden": "true" }, svg("line", { x1: 0, x2: 22, y1: 6, y2: 6, stroke: color, "stroke-width": 2, "stroke-dasharray": dash })), `${label} ${mf(v)}`);
  host.replaceChildren(g, el("div", { class: "legend-line hist-key" }, key("var(--pen)", "", "mean", h.mean), key("var(--blue)", "4 3", "median", h.median)));
}
// ---- error table
function renderErrorTable() {
  const r = S.run, e = r && r.errors, host = $("#errtable"); if (!host || !e) return;
  const cols = e.columns;
  // UI review M7: a real button in each sortable header (Enter and Space work, one tab stop per column)
  // aria-sort only on the sorted column (UI review M6; also the ARIA practice for unsorted columns)
  const th = c => el("th", { class: "sortable", "aria-sort": r.sort === c ? (r.desc ? "descending" : "ascending") : null },
    el("button", { type: "button", class: "thbtn", onclick: () => { if (r.sort === c) r.desc = !r.desc; else { r.sort = c; r.desc = true; } r.offset = 0; loadErrors(); } },
      c === "series_name" ? "Series" : mName(c), r.sort === c ? (r.desc ? " ↓" : " ↑") : ""));
  const open = name => { showSeries(name); $("#chartbar").scrollIntoView({ behavior: "smooth", block: "center" }); };
  const page = Math.floor(r.offset / 20) + 1, pages = Math.max(1, Math.ceil(e.total / 20));
  host.replaceChildren(
    el("div", { class: "chartbar" }, el("input", { type: "search", class: "search", style: "width:190px", placeholder: "Search series name", value: r.q || "", "aria-label": "Search series",
      onchange: ev => { r.q = ev.target.value; r.offset = 0; loadErrors(); } }), el("span", { class: "hint", text: `${fint(e.total)} series; click a header to sort` })),
    el("div", { class: "tablewrap" }, el("table", { class: "t" }, el("thead", {}, el("tr", {}, cols.map(th))),
      el("tbody", {}, e.rows.map(row => el("tr", { class: "clickrow", style: "cursor:pointer", onclick: ev => { if (!ev.target.closest("button")) open(row.series_name); } },
        cols.map(c => c === "series_name"
          ? el("td", { class: "name" }, el("button", { type: "button", class: "linkish", title: "Open the series chart", onclick: () => open(row.series_name) }, row[c]))
          : el("td", { text: fmtM(c, row[c]) }))))))),
    el("div", { class: "pager" }, el("button", { type: "button", class: "btn ghost small", disabled: r.offset <= 0, onclick: () => { r.offset = Math.max(0, r.offset - 20); loadErrors(); } }, "‹ Previous"),
      el("span", { text: `Page ${page} / ${pages}` }),
      el("button", { type: "button", class: "btn ghost small", disabled: page >= pages, onclick: () => { r.offset += 20; loadErrors(); } }, "Next ›"),
      el("span", { class: "hint", text: "Click a row to open the series chart." })));
}

// ================================================================================================ HISTORY and comparison
async function openRun(id, then) {
  setView("work");                                    // UI review M2: the workspace is visible before the charts are drawn
  await loadRun(id);
  if (then === "warnings" && $("#runwarn")) { $("#runwarn").scrollIntoView({ block: "center" }); $("#runwarn").focus({ preventScroll: true }); }
  else $("#sonuc").scrollIntoView();
}
async function renderHistory() {
  const host = $("#view-history-body");
  host.replaceChildren(el("section", { class: "sec" }, el("h2", {}, "Past runs"), el("p", { class: "empty", text: "Reading…" })));
  try { S.history = await api("runs"); } catch (e) { host.replaceChildren(el("p", { class: "note err", text: e.message })); return; }
  const runs = S.history.runs;
  $("#history-count").textContent = runs.length ? `(${runs.length})` : "";
  const metricKeys = [...new Set(runs.flatMap(r => Object.keys(r.summary || {})))];
  const head = el("div", { class: "runrow head" }, el("span", {}), el("span", { text: "Data, method" }), el("span", { text: "Date" }), el("span", { class: "m", text: "Series" }),
    el("span", { class: "m", text: "SMAPE" }), el("span", { class: "m", text: "MASE" }), el("span", { class: "m", text: "Run time" }), el("span", {}));
  const rows = runs.map(r => {
    const cb = el("input", { type: "checkbox", checked: S.compare.has(r.run_id), "aria-label": "Compare " + runText(r.dataset, r.method, r.engine),
      onchange: ev => { ev.target.checked ? S.compare.add(r.run_id) : S.compare.delete(r.run_id); renderCompare(runs, metricKeys); } });
    const nw = r.n_warnings || 0;
    return el("div", { class: "runrow" }, cb,
      el("span", { class: "t" }, runText(r.dataset, r.method, r.engine),
        r.mode === "future" ? el("span", { class: "tagm", text: "forecast" }) : null,
        // UI review L2: a plural that agrees, and a link to the run's warnings
        nw ? el("button", { type: "button", class: "linkish warnlink", onclick: () => openRun(r.run_id, "warnings") }, `${nw} warning${nw === 1 ? "" : "s"}`) : null),
      el("span", { text: (r.created || "").replace("T", " ").slice(0, 16) }), el("span", { class: "m", text: fint(r.n_series) }),
      el("span", { class: "m", text: fmtM("SMAPE", r.summary.SMAPE && r.summary.SMAPE.mean) }), el("span", { class: "m", text: fmtM("MASE", r.summary.MASE && r.summary.MASE.mean) }),
      el("span", { class: "m", text: r.elapsed != null ? mmss(r.elapsed) : "—" }),
      el("button", { type: "button", class: "linkish", onclick: () => openRun(r.run_id) }, "Open"));
  });
  host.replaceChildren(el("section", { class: "sec" },
    el("h2", {}, "Past runs"),
    // UI review L3: the folder name only; the full path (with the user name) is in the tooltip
    el("p", { class: "lead" }, "Runs on this computer, in the folder ", el("b", { class: "folder", title: S.history.runs_dir, tabindex: 0, text: S.history.runs_dir_name || "runs" }),
      S.addon ? ". Tick the boxes to compare and rank them." : ". Tick the boxes to compare their measures."),
    addonToggle(),
    runs.length ? el("div", { class: "list tall" }, head, rows) : el("p", { class: "empty", text: "No runs yet. Start your first run in the workspace." }),
    el("div", { id: "compare" })));
  renderCompare(runs, metricKeys);
}
// ---- comparison and ranking (UI review H2)
S.rank = { key: null, data: null, err: null, bench: undefined };
function renderCompare(runs, metricKeys) {
  const host = $("#compare"); if (!host) return;
  const sel = runs.filter(r => S.compare.has(r.run_id));
  if (sel.length < 2) { host.replaceChildren(el("p", { class: "empty", text: sel.length ? "Tick at least two runs to compare." : "" })); return; }
  if (!S.addon) { simpleCompare(host, sel, runs, metricKeys); return; }
  const metrics = (S.models.metric_all || S.models.metric_defaults).filter(k => metricKeys.includes(k) && sel.some(r => r.summary[k]));
  const stat = S.cmpStat;
  const cm = metrics.includes(S.cmpMetric) ? S.cmpMetric : (metrics.includes("MASE") ? "MASE" : metrics[0]);
  const ids = sel.map(r => r.run_id);
  const key = ids.join(",") + "|" + cm + "|" + (S.rank.bench || "");
  const rk = S.rank.key === key ? S.rank.data : null;
  if (S.rank.key !== key) loadRank(ids, cm, runs, metricKeys, key);
  const ok = rk && rk.comparable;
  const oneDs = new Set(sel.map(r => r.dataset)).size === 1;
  const label = r => (oneDs ? `${methodName(r.method)} (${ENGINE_NAME[r.engine] || r.engine})` : runText(r.dataset, r.method, r.engine));
  // per measure: the position of each run by mean rank (1 = best); the fill only marks a significant leader
  const pos = {};
  if (ok) for (const k of metrics) { const mm = rk.measures[k]; if (mm && mm.order) pos[k] = Object.fromEntries(mm.order.map((id, i) => [id, i + 1])); }
  const rel = ok && rk.relative ? rk.relative[cm] : null;
  const mr = ok && rk.measures[cm] ? rk.measures[cm] : null;
  const cell = (r, k) => {
    const v = r.summary[k] && r.summary[k][stat], p = pos[k] && pos[k][r.run_id], mm = ok ? rk.measures[k] : null;
    const lead = p === 1, sig = lead && mm && mm.significant;
    return el("td", { class: (lead ? "first" : "") + (sig ? " best" : ""), title: p ? `mean rank ${F.num(mm.mean_rank[r.run_id], 2)} (position ${p} of ${sel.length})` + (sig ? "; significantly better than the others" : "") : null },
      fmtM(k, v), p ? el("sup", { class: "rk", text: String(p) }) : null);
  };
  const vals = sel.map(r => r.summary[cm] ? r.summary[cm][stat] : null);
  const mx = Math.max(...vals.filter(v => v != null).map(Math.abs), 1e-12);
  const benchSel = el("select", { "aria-label": "Relative to", onchange: ev => { S.rank.bench = ev.target.value || "-"; renderCompare(runs, metricKeys); } },
    el("option", { value: "-", selected: rk && !rk.benchmark }, "none"),
    sel.map(r => el("option", { value: r.run_id, selected: rk && rk.benchmark === r.run_id }, `${methodName(r.method)} (${ENGINE_SHORT[r.engine] || r.engine})`)));
  host.replaceChildren(
    el("h3", { text: oneDs ? `Comparison on ${dsName(sel[0].dataset)}` : "Comparison" }),
    rk && !rk.comparable ? el("p", { class: "note" }, el("b", { text: "No ranking: " }), rk.reason) : null,
    S.rank.err ? el("p", { class: "note err", text: S.rank.err }) : null,
    el("div", { class: "chartbar" },
      el("div", { class: "seg", role: "group", "aria-label": "Statistic" }, [["mean", "Mean"], ["median", "Median"]].map(([k, l]) => el("button", { type: "button", "aria-pressed": String(stat === k), onclick: () => { S.cmpStat = k; renderCompare(runs, metricKeys); } }, l))),
      el("span", { class: "hint", text: "Measure for ranks and chart:" }),
      el("select", { "aria-label": "Measure for ranks and chart", onchange: ev => { S.cmpMetric = ev.target.value; renderCompare(runs, metricKeys); } }, metrics.map(k => el("option", { value: k, selected: k === cm }, mName(k)))),
      ok ? [el("span", { class: "hint", text: "relative to" }), benchSel] : null),
    el("p", { class: "hint", text: !rk ? "Ranking…" : ok ? "Small numbers: position by mean rank over the series (1 = best; lower is better, for ME and Percent bias closer to 0, for coverage closer to its level). Bold: first place. Highlighted: first place and significantly better than every other run (see Ranking below)."
      : "Positions and highlights need comparable runs." }),
    el("div", { class: "tablewrap" }, el("table", { class: "t cmp" },
      el("thead", {}, el("tr", {}, el("th", { text: "Run" }),
        ok && mr ? el("th", { class: "xtra", text: `Mean rank (${mName(cm)})` }) : null,
        ok && rel ? el("th", { class: "xtra", text: `Relative ${mName(cm)}` }) : null,
        metrics.map(k => el("th", { text: mName(k) })))),
      el("tbody", {}, sel.map(r => el("tr", {}, el("td", { class: "name", text: label(r) }),
        ok && mr ? el("td", { class: "xtra", text: F.num(mr.mean_rank[r.run_id], 2) }) : null,
        ok && rel ? el("td", { class: "xtra", text: rel[r.run_id] == null ? "—" : F.num(rel[r.run_id], 3) }) : null,
        metrics.map(k => cell(r, k))))))),
    ok && rel ? el("p", { class: "hint", text: `Relative ${mName(cm)}: geometric mean over the series of each run's ${mName(cm)} divided by that of ${label(sel.find(r => r.run_id === rk.benchmark))}; below 1 is better than the benchmark (Davydenko & Fildes, 2013).` }) : null,
    ok ? rankBlock(rk, sel, cm) : null,
    el("h3", { text: `${mName(cm)} by run` }),
    el("div", { class: "bars" }, sel.map((r, i) => el("div", { class: "b" + (ok && mr && mr.significant && mr.leader === r.run_id ? " best" : "") },
      el("span", { text: label(r) }), el("div", {}, el("i", { style: `width:${vals[i] == null ? 0 : Math.max(0.5, Math.abs(vals[i]) / mx * 100)}%` })), el("span", { text: fmtM(cm, vals[i]) })))));
}
// The default comparison: the mean (or median) of every measure side by side and one bar chart; no ranks, no tests and no
// "best" fill (a highlighted minimum of a few runs is mostly noise). The ranking is the comparison add-on.
function simpleCompare(host, sel, runs, metricKeys) {
  const metrics = (S.models.metric_all || S.models.metric_defaults).filter(k => metricKeys.includes(k) && sel.some(r => r.summary[k]));
  const stat = S.cmpStat;
  const oneDs = new Set(sel.map(r => r.dataset)).size === 1;
  const label = r => (oneDs ? `${methodName(r.method)} (${ENGINE_NAME[r.engine] || r.engine})` : runText(r.dataset, r.method, r.engine));
  const cm = metrics.includes(S.cmpMetric) ? S.cmpMetric : (metrics.includes("MASE") ? "MASE" : metrics[0]);
  const vals = sel.map(r => r.summary[cm] ? r.summary[cm][stat] : null);
  const mx = Math.max(...vals.filter(v => v != null).map(Math.abs), 1e-12);
  host.replaceChildren(
    el("h3", { text: oneDs ? `Comparison on ${dsName(sel[0].dataset)}` : "Comparison" }),
    oneDs ? null : el("p", { class: "note", text: "The selected runs use different datasets; comparing the measures directly may not be meaningful." }),
    new Set(sel.map(r => r.horizon)).size > 1 ? el("p", { class: "note", text: "The runs have different forecast horizons." }) : null,
    el("div", { class: "chartbar" },
      el("div", { class: "seg", role: "group", "aria-label": "Statistic" }, [["mean", "Mean"], ["median", "Median"]].map(([k, l]) => el("button", { type: "button", "aria-pressed": String(stat === k), onclick: () => { S.cmpStat = k; renderCompare(runs, metricKeys); } }, l))),
      el("span", { class: "hint", text: "Measure for the chart:" }),
      el("select", { "aria-label": "Measure for the chart", onchange: ev => { S.cmpMetric = ev.target.value; renderCompare(runs, metricKeys); } }, metrics.map(k => el("option", { value: k, selected: k === cm }, mName(k))))),
    el("p", { class: "hint", text: `${stat === "mean" ? "Mean" : "Median"} over the series of each run. Lower is better; for ME and Percent bias closer to 0, for coverage closer to its level.` }),
    el("div", { class: "tablewrap" }, el("table", { class: "t cmp" },
      el("thead", {}, el("tr", {}, el("th", { text: "Run" }), metrics.map(k => el("th", { text: mName(k) })))),
      el("tbody", {}, sel.map(r => el("tr", {}, el("td", { class: "name", text: label(r) }),
        metrics.map(k => el("td", { text: fmtM(k, r.summary[k] && r.summary[k][stat]) }))))))),
    el("h3", { text: `${mName(cm)} by run` }),
    el("div", { class: "bars" }, sel.map((r, i) => el("div", { class: "b" },
      el("span", { text: label(r) }), el("div", {}, el("i", { style: `width:${vals[i] == null ? 0 : Math.max(0.5, Math.abs(vals[i]) / mx * 100)}%` })), el("span", { text: fmtM(cm, vals[i]) })))));
}
async function loadRank(ids, metric, runs, metricKeys, key) {
  S.rank.key = key; S.rank.data = null; S.rank.err = null;
  const b = S.rank.bench === "-" ? "-" : (S.rank.bench && ids.includes(S.rank.bench) ? S.rank.bench : "");
  try {
    const d = await api(`rank?runs=${encodeURIComponent(ids.join(","))}&metric=${encodeURIComponent(metric)}` + (b && b !== "-" ? `&benchmark=${encodeURIComponent(b)}` : ""));
    if (S.rank.key !== key) return;
    if (b === "-" && d.comparable) { d.benchmark = null; d.relative = {}; }
    S.rank.data = d;
  } catch (e) { if (S.rank.key !== key) return; S.rank.err = "Ranking failed: " + e.message; S.rank.data = { comparable: false, reason: e.message }; }
  if (S.view === "history") renderCompare(runs, metricKeys);
}
function rankBlock(rk, sel, cm) {
  const mm = rk.measures[cm];
  if (!mm || mm.error) return el("p", { class: "note", text: mm ? mm.error : "No ranking for this measure." });
  const k = sel.length;
  const p = mm.p_value;
  const ptxt = p == null ? null : (p < 0.001 ? "p < 0.001" : `p = ${F.num(p, 3)}`);
  const leaderRun = sel.find(r => r.run_id === mm.leader);
  const verdict = mm.test === "friedman"
    ? `Friedman test over ${fint(mm.n_blocks)} series: ${ptxt}. ` + (p < rk.alpha ? `The runs differ. Nemenyi critical difference CD = ${F.num(mm.cd, 2)} ranks: runs joined by a bar below are not significantly different (α = ${rk.alpha}).`
      : `The runs are not significantly different (α = ${rk.alpha}); treat the order as a tie.`)
    : mm.test === "wilcoxon" ? `Wilcoxon signed-rank test over ${fint(mm.n_blocks)} series: ${ptxt}. ` + (p < rk.alpha ? `${methodName(leaderRun.method)} is significantly better (α = ${rk.alpha}).` : `The difference is not significant (α = ${rk.alpha}); treat it as a tie.`)
    : `Too few series for a test (${fint(mm.n_blocks)}).`;
  return el("div", { class: "rankblock" },
    el("h3", { text: `Ranking by ${mName(cm)}` }),
    el("p", {}, verdict, mm.n_dropped ? ` ${fint(mm.n_dropped)} series without a value in every run are left out.` : ""),
    k >= 3 && mm.cd != null ? el("div", { class: "chart cdchart", id: "cdchart" }, cdChart(mm, sel)) : null,
    el("p", { class: "hint", text: "Ranks are computed per series (1 = best, ties share the mean rank) and averaged (Demšar, 2006). The test and the critical difference use the series as blocks." }));
}
// Critical-difference diagram (Demšar 2006): an axis of mean ranks (1 at the left = best), each run on its rank with an elbow
// to its name, a CD bar, and thick bars joining runs whose mean ranks differ by less than CD.
function cdChart(mm, sel) {
  const host = $("#compare");
  const W = Math.round(Math.max(330, Math.min(780, (host && host.clientWidth ? host.clientWidth : 780) - 2))), k = sel.length;
  const runsBy = Object.fromEntries(sel.map(r => [r.run_id, r]));
  const short = t => (W < 520 && t.length > 14 ? t.slice(0, 13) + "…" : t);
  const items = mm.order.map(id => ({ id, r: mm.mean_rank[id], name: `${short(methodName(runsBy[id].method))} (${ENGINE_SHORT[runsBy[id].engine] || runsBy[id].engine})` }));
  const half = Math.ceil(k / 2), rowH = 20, top = 46, axisY = top;
  const H = top + 26 + Math.max(half, k - half) * rowH + 10;
  const longest = Math.max(...items.map(it => it.name.length + 5));
  const ml = Math.min(W * 0.4, Math.max(60, longest * 6.4 + 14)), mr = ml, x = r => ml + (r - 1) / Math.max(1, k - 1) * (W - ml - mr);
  const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Critical-difference diagram: ${items.map(it => `${it.name} mean rank ${F.num(it.r, 2)}`).join("; ")}. CD ${F.num(mm.cd, 2)}.` });
  g.append(svg("line", { x1: x(1), x2: x(k), y1: axisY, y2: axisY, stroke: "var(--ink)", "stroke-width": 1.2 }));
  for (let r = 1; r <= k; r++) g.append(svg("line", { x1: x(r), x2: x(r), y1: axisY - 5, y2: axisY, stroke: "var(--ink)" }), svg("text", { x: x(r), y: axisY - 9, "text-anchor": "middle" }, String(r)));
  // the CD bar, from rank 1
  const cdw = x(1 + mm.cd) - x(1);
  g.append(svg("line", { x1: x(1), x2: x(1) + cdw, y1: 14, y2: 14, stroke: "var(--pen)", "stroke-width": 2 }),
    svg("line", { x1: x(1), x2: x(1), y1: 10, y2: 18, stroke: "var(--pen)", "stroke-width": 2 }), svg("line", { x1: x(1) + cdw, x2: x(1) + cdw, y1: 10, y2: 18, stroke: "var(--pen)", "stroke-width": 2 }),
    svg("text", { x: x(1) + cdw + 6, y: 18, style: "fill: var(--pen)" }, `CD = ${F.num(mm.cd, 2)}`));
  // cliques: maximal runs of consecutive (by rank) methods whose spread is below CD
  const cl = [];
  for (let i = 0; i < k; i++) { let j = i; while (j + 1 < k && items[j + 1].r - items[i].r < mm.cd) j++; if (j > i && !cl.some(c => c[0] <= i && c[1] >= j)) cl.push([i, j]); }
  cl.forEach(([i, j], n) => g.append(svg("line", { x1: x(items[i].r) - 3, x2: x(items[j].r) + 3, y1: axisY + 8 + n * 5, y2: axisY + 8 + n * 5, stroke: "var(--ink)", "stroke-width": 3.2, "stroke-linecap": "round" })));
  const y0 = axisY + 14 + cl.length * 5;
  items.forEach((it, i) => {
    const left = i < half, row = left ? i : k - 1 - i, yy = y0 + 12 + row * rowH, xr = x(it.r);
    const xe = left ? ml - 8 : W - mr + 8;
    g.append(svg("path", { d: `M${xr} ${axisY} V${yy} H${xe}`, fill: "none", stroke: "var(--pencil)", "stroke-width": 1 }),
      svg("circle", { cx: xr, cy: axisY, r: 3, fill: i === 0 ? "var(--hl)" : "var(--ink)", stroke: "var(--ink)" }),
      svg("text", { x: left ? xe - 4 : xe + 4, y: yy + 4, "text-anchor": left ? "end" : "start", class: "cdlab" }, `${it.name} ${F.num(it.r, 2)}`));
  });
  return g;
}

// ================================================================================================ series features
const FSETS = [["basic", "Basic", "Length, level, spread, share of zeros, ADI and CV² with the demand class, Box-Cox λ."],
  ["catch22", "catch22", "The 22 canonical time-series characteristics of Lubba et al. (2019), computed by the C++ library."],
  ["tsfeatures", "tsfeatures", "The tsfeatures set of the ranking study (Hyndman et al.): shifts, autocorrelations, entropy, Holt parameters, Hurst, unit-root tests, nonlinearity, lumpiness, stability and STL trend/seasonal strength, ported from R and checked against the study's values. Slower: about a second per long series."]];
const FSTAGE = { loading: "Reading data", basic: "Basic features", catch22: "catch22 features", tsfeatures: "tsfeatures" };
S.feat = { sets: new Set(["basic", "catch22"]), study: false, data: null, job: null, err: null, busy: false };
const featQuery = () => `dataset=${encodeURIComponent(S.sel.dataset)}&sets=${[...S.feat.sets].join(",")}&study=${S.feat.study ? 1 : 0}`;
function featuresNote() {
  return el("div", {}, el("h3", { text: "Series features" }),
    el("p", { class: "lead", text: "One row of descriptive features per series of the selected dataset, for describing the data and relating it to forecast accuracy." }),
    el("p", { text: "catch22 (Lubba et al., 2019, Data Mining and Knowledge Discovery 33) is a set of 22 features selected from the hctsa library for being informative and little redundant. Each is computed on the z-scored series." }),
    runIn("Ranking study values.", "The catch22 values stored with the ranking study came from an Rcatch22 build whose FFT was faulty (every twiddle factor equal to 1). Tick “Reproduce the study’s catch22 values” to get exactly those numbers; leave it off for correct catch22. Seven features differ between the two.", "caution"),
    el("p", { text: "Series shorter than 10 points, constant series and series with missing values get empty catch22 values." }));
}
// Step 2 of the flow (owner's decision, 29 Nov 2026, as in the browser edition): the features of the dataset chosen in step 1.
function renderFeatures() {
  const host = $("#ozellik"); if (!host) return;
  const head = secHead("ozellik", 2, "Series features", "Describe every series of the chosen dataset: compute its features, read their summary and see the series on a map of principal components. Optional; the forecast steps below do not need it.");
  bindNote(head[0], featuresNote);
  if (!S.sel.dataset) {
    S.feat.data = null; S.pca.data = null;
    host.replaceChildren(...head, el("p", { class: "empty", text: "Choose a dataset in step 1 first." }));
    updateRail();
    return;
  }
  if (S.feat.ds !== S.sel.dataset) { S.feat.ds = S.sel.dataset; S.pca.focus = null; }
  const ds = dsName(S.sel.dataset);
  const setBoxes = FSETS.map(([k, l, help]) => bindNote(el("label", { class: "chk" }, el("input", { type: "checkbox", checked: S.feat.sets.has(k),
    onchange: ev => { ev.target.checked ? S.feat.sets.add(k) : S.feat.sets.delete(k); loadFeatures(); } }), " " + l),
    () => el("div", {}, el("h3", { text: l }), el("p", { text: help }))));
  const study = bindNote(el("label", { class: "chk", id: "feat-study" }, el("input", { type: "checkbox", checked: S.feat.study, disabled: !S.feat.sets.has("catch22"),
    onchange: ev => { S.feat.study = ev.target.checked; loadFeatures(); } }), " Reproduce the study’s catch22 values"), featuresNote);
  host.replaceChildren(...head,
    el("p", {}, "Dataset: ", el("b", { text: ds })),
    el("div", { class: "toolbar" }, setBoxes, study,
      el("button", { type: "button", class: "btn", id: "feat-go", disabled: !S.feat.sets.size || S.feat.busy, onclick: startFeatures }, "Compute features")),
    el("div", { id: "feat-progress" }), el("div", { id: "feat-body" }));
  loadFeatures();
}
async function loadFeatures() {
  const btn = $("#feat-go"); if (btn) btn.disabled = !S.feat.sets.size || S.feat.busy;
  const chk = $("#feat-study input"); if (chk) chk.disabled = !S.feat.sets.has("catch22");
  S.feat.data = null; S.feat.err = null; S.pca.data = null;
  const q = featQuery(), seq = S.feat.seq = (S.feat.seq || 0) + 1;
  if (S.feat.sets.size && S.sel.dataset) {
    try { const d = await api("features?" + q); if (seq !== S.feat.seq) return; S.feat.data = d; } catch (e) { if (seq !== S.feat.seq) return; S.feat.err = e.message; }
  }
  renderFeatureBody(); updateRail();
}
async function startFeatures() {
  try {
    S.feat.job = await api("features", { dataset: S.sel.dataset, sets: [...S.feat.sets], study_fft: S.feat.study });
    S.feat.busy = true; $("#feat-go").disabled = true; pollFeatures();
  } catch (e) { toast(e.message, true); }
}
async function pollFeatures() {
  const j = S.feat.job; if (!j) return;
  let v;
  try { v = await api("jobs/" + j.id); } catch (e) { S.feat.busy = false; toast(e.message, true); return; }
  S.feat.job = v;
  const host = $("#feat-progress");
  if (v.status === "running") {
    if (host) host.replaceChildren(el("p", { class: "hint" }, `${FSTAGE[v.stage] || v.stage}${v.total ? ` ${fint(v.done)}/${fint(v.total)}` : ""}, ${mmss(v.elapsed)} `,
      el("button", { type: "button", class: "linkish", onclick: () => api(`jobs/${v.id}/cancel`, {}).catch(() => {}) }, v.cancelling ? "Cancelling…" : "Cancel")));
    setTimeout(pollFeatures, 700);
    return;
  }
  S.feat.busy = false;
  if (host) host.replaceChildren(v.status === "error" ? el("p", { class: "note err", text: v.error }) :
    v.status === "cancelled" ? el("p", { class: "hint", text: "Cancelled." }) : el("p", { class: "hint", text: `Done in ${mmss(v.elapsed)}.` }));
  loadFeatures();
}
function renderFeatureBody() {
  const host = $("#feat-body"); if (!host) return;
  const d = S.feat.data;
  if (!S.feat.sets.size) { host.replaceChildren(el("p", { class: "empty", text: "Tick at least one feature set." })); return; }
  if (S.feat.err) { host.replaceChildren(el("p", { class: "note err", text: S.feat.err })); return; }
  if (!d) { host.replaceChildren(el("p", { class: "empty", text: "Reading…" })); return; }
  if (d.status !== "ready") { host.replaceChildren(el("p", { class: "empty", text: "Not computed yet for this choice of feature sets. Press “Compute features”." })); return; }
  const byName = Object.fromEntries(d.summary.map(s => [s.name, s]));
  // One formatter per feature, with its decimals chosen from that feature's values, so a column lines up (UI review M4).
  const colFmt = {};
  d.columns.forEach((c, j) => { colFmt[c] = F.column(d.rows.map(r => r[j])); });
  // UI review L10: long catch22 names may break after "_" (full name in the title); data-l labels the numbers when a narrow
  // column turns each row into a card.
  const nameCell = n => el("td", { class: "name", title: n }, ...n.split("_").flatMap((part, i, a) => (i < a.length - 1 ? [part + "_", el("wbr")] : [part])));
  const SUMCOLS = [["Missing", "Number of series without a value"], ["Mean"], ["SD", "Standard deviation"], ["Min", "Minimum"], ["Median"], ["Max", "Maximum"], ["Distinct", "Number of distinct values"]];
  const sumRow = n => {
    const s = byName[n];
    if (s.levels) return el("tr", {}, nameCell(n), el("td", { "data-l": "Missing", text: fint(s.missing) }),
      el("td", { class: "lv", colspan: 6, "data-l": "Levels", text: Object.entries(s.levels).map(([k, c]) => `${k} ${fint(c)}`).join(", ") }));
    return el("tr", {}, nameCell(n), el("td", { "data-l": "Missing", text: fint(s.missing) }),
      ["mean", "sd", "min", "median", "max"].map((k, i) => el("td", { "data-l": SUMCOLS[i + 1][0], text: colFmt[n](s[k]) })),
      el("td", { "data-l": "Distinct", text: fint(s.distinct) }));
  };
  const groups = FSETS.filter(([k]) => d.groups[k] && d.groups[k].length);
  const nPrev = Math.min(d.rows.length, 200);
  host.replaceChildren(
    el("p", {}, `${fint(d.n_series)} series, ${d.columns.length} features. Stored ${F.isoDateTime(d.updated * 1000)}. `,
      el("a", { href: `/api/features/file?${featQuery()}&t=${encodeURIComponent(TOKEN)}`, download: "" }, "Download CSV")),
    el("details", { class: "adv featsumfold" }, el("summary", { text: `Summary of every feature (${d.columns.length})` }),
    el("div", { class: "tablewrap featsum-wrap" }, el("table", { class: "t featsum" },
      el("colgroup", {}, el("col", { class: "c-n" }), el("col", { class: "c-cnt" }), [1, 2, 3, 4, 5].map(() => el("col", { class: "c-num" })), el("col", { class: "c-cnt" })),
      el("thead", {}, el("tr", {}, el("th", { scope: "col", text: "Feature" }), SUMCOLS.map(([h, t]) => el("th", { scope: "col", title: t || null, text: h })))),
      groups.map(([k, l]) => el("tbody", {}, el("tr", { class: "grp" }, el("th", { colspan: 8, scope: "colgroup", text: l })), d.groups[k].map(sumRow)))))),
    // UI review L10: the wide values table is folded away; the summary above is what most readers need.
    el("details", { class: "adv featvals" }, el("summary", { text: `Values per series (first ${fint(nPrev)} series, ${d.columns.length} columns; scrolls sideways)` }),
      el("div", { class: "tablewrap tall" }, el("table", { class: "t" },
        el("thead", {}, el("tr", {}, el("th", { text: "Series" }), d.columns.map(c => el("th", { text: c })))),
        el("tbody", {}, d.rows.slice(0, nPrev).map((r, i) => el("tr", {}, el("td", { class: "name", text: d.index[i] }),
          r.map((v, j) => el("td", { text: colFmt[d.columns[j]](v) })))))))),
    el("div", { id: "pca" }));
  loadPca();
}

// ------------------------------------------------------------------------------------------------ PCA of the features
// Palette: validated (dataviz validator, all-pairs, app surfaces) for at most three categorical slots in a scatter;
// further levels fold into "Other". Sequential: one blue ramp, light-to-dark on light, receding-to-bright on dark.
const PCA_CAT = { light: ["#2a78d6", "#eb6834", "#1baf7a"], dark: ["#3987e5", "#d95926", "#199e70"] };
const PCA_SEQ = { light: ["#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#104281"], dark: ["#1c5cab", "#2a78d6", "#5598e7", "#86b6ef", "#b7d3f6"] };
const PCA_OTHER = "#898781";
const CAT_ORDER = ["smooth", "intermittent", "erratic", "lumpy"];
S.pca = { data: null, err: null, color: null, mode: "2d", ax: [0, 1], yaw: -0.6, pitch: 0.35, focus: null, arrows: false, pts: [], seq: 0 };
const cssVar = k => getComputedStyle(document.body).getPropertyValue(k).trim();
const isDark = () => { const c = cssVar("--white").replace("#", ""); if (c.length < 6) return false; return (parseInt(c.slice(0, 2), 16) + parseInt(c.slice(2, 4), 16) + parseInt(c.slice(4, 6), 16)) / 3 < 128; };
async function loadPca() {
  const host = $("#pca"); if (!host) return;
  if (S.pca.color == null) S.pca.color = S.feat.sets.has("basic") ? "feature:demand_class" : "";
  const seq = ++S.pca.seq;
  try {
    const d = await api(`features/pca?${featQuery()}&color=${encodeURIComponent(S.pca.color)}`);
    if (seq !== S.pca.seq) return;
    S.pca.data = d; S.pca.err = null;
  } catch (e) {
    if (seq !== S.pca.seq) return;
    if (S.pca.color) { S.pca.color = ""; toast(e.message, true); return loadPca(); }
    S.pca.data = null; S.pca.err = e.message;
  }
  renderPca();
}
function pcaColorOptions(d) {
  const o = d.options, opts = [el("option", { value: "" }, "None")];
  const cats = o.categorical.map(c => el("option", { value: "feature:" + c }, c));
  opts.push(el("optgroup", { label: "Feature" }, cats, o.numeric.map(c => el("option", { value: "feature:" + c }, c))));
  if (o.runs.length) {
    opts.push(el("optgroup", { label: "Forecast error of a run" }, o.runs.flatMap(r => r.metrics.map(m =>
      el("option", { value: `run:${r.run_id}:${m}` }, `${m}, ${r.method} (${ENGINE_NAME[r.engine] || r.engine}) ${(r.created || "").slice(0, 10)}`)))));
    const models = new Set(o.runs.map(r => r.method + "|" + r.engine));
    if (models.size >= 2) {
      const ms = [...new Set(o.runs.flatMap(r => r.metrics))];
      opts.push(el("optgroup", { label: "Most accurate model per series" }, ms.map(m => el("option", { value: "best:" + m }, `lowest ${m}`))));
    }
  }
  for (const g of opts) for (const op of (g.tagName === "OPTGROUP" ? [...g.children] : [g])) op.selected = op.value === S.pca.color;
  return opts;
}
// The colour of every point plus the legend, from the server's colour column.
function pcaColors(d) {
  const mode = isDark() ? "dark" : "light", c = d.color, n = d.names.length;
  if (!c) return { col: new Array(n).fill(cssVar("--ink") || "#12294b"), legend: null };
  if (c.kind === "cat") {
    const counts = {}; c.values.forEach(v => { if (v != null) counts[v] = (counts[v] || 0) + 1; });
    const order = c.models || CAT_ORDER;
    const levels = Object.keys(counts).sort((a, b) => { const ia = order.indexOf(a), ib = order.indexOf(b); return (ia < 0 ? 1e9 : ia) - (ib < 0 ? 1e9 : ib) || a.localeCompare(b); });
    const slot = {}; levels.slice(0, 3).forEach((l, i) => { slot[l] = PCA_CAT[mode][i]; });
    const other = levels.slice(3);
    const col = c.values.map(v => (v == null ? null : slot[v] || PCA_OTHER));
    const items = levels.slice(0, 3).map(l => ({ key: l, label: l, color: slot[l], n: counts[l] }));
    if (other.length) items.push({ key: "__other", label: "Other: " + other.join(", "), color: PCA_OTHER, n: other.reduce((s, l) => s + counts[l], 0), members: other });
    return { col, legend: { kind: "cat", title: c.label, items, missing: c.values.filter(v => v == null).length } };
  }
  const v = c.values, idx = v.map((x, i) => [x, i]).filter(([x]) => x != null && Number.isFinite(x)).sort((a, b) => a[0] - b[0]);
  const stops = PCA_SEQ[mode], rgb = h => [1, 3, 5].map(k => parseInt(h.slice(k, k + 2), 16));
  const ramp = t => { const p = t * (stops.length - 1), k = Math.min(stops.length - 2, Math.floor(p)), f = p - k, a = rgb(stops[k]), b = rgb(stops[k + 1]); return `rgb(${a.map((x, j) => Math.round(x + (b[j] - x) * f)).join(",")})`; };
  const col = new Array(n).fill(null);
  idx.forEach(([, i], r) => { col[i] = ramp(idx.length > 1 ? r / (idx.length - 1) : 0.5); });
  const q = p => (idx.length ? idx[Math.min(idx.length - 1, Math.round(p * (idx.length - 1)))][0] : null);
  return { col, legend: { kind: "num", title: c.label, stops, lo: q(0), mid: q(0.5), hi: q(1), missing: n - idx.length } };
}
function renderPca() {
  const host = $("#pca"); if (!host) return;
  const d = S.pca.data;
  const head = el("h3", { text: "Principal components" });
  if (S.pca.err) { host.replaceChildren(head, el("p", { class: "note err", text: S.pca.err })); return; }
  if (!d || d.status !== "ready") { host.replaceChildren(head, el("p", { class: "empty", text: "Reading…" })); return; }
  const pcs = d.explained.map((e, i) => `PC${i + 1}`);
  const axSel = k => el("select", { "aria-label": k ? "Vertical axis" : "Horizontal axis", onchange: ev => { S.pca.ax[k] = +ev.target.value; drawPca(); } },
    pcs.map((p, i) => el("option", { value: i, selected: S.pca.ax[k] === i }, p)));
  const seg = el("div", { class: "seg", role: "group", "aria-label": "View" }, [["2d", "2D"], ["3d", "3D"]].map(([k, l]) =>
    el("button", { type: "button", "aria-pressed": String(S.pca.mode === k), onclick: () => { S.pca.mode = k; renderPca(); } }, l)));
  const colorSel = el("select", { "aria-label": "Colour by", onchange: ev => { S.pca.color = ev.target.value; S.pca.focus = null; loadPca(); } }, pcaColorOptions(d));
  const ctl = el("div", { class: "chartbar" }, seg,
    S.pca.mode === "2d" ? [el("span", { class: "hint", text: "x" }), axSel(0), el("span", { class: "hint", text: "y" }), axSel(1),
      el("label", { class: "chk" }, el("input", { type: "checkbox", checked: S.pca.arrows, onchange: ev => { S.pca.arrows = ev.target.checked; drawPca(); } }), " Loadings")] :
      el("span", { class: "hint", text: "Drag, or use the arrow keys, to turn the cloud." }),
    el("span", { class: "hint", text: "Colour" }), colorSel);
  const canvas = el("canvas", { class: "pca-canvas", tabindex: 0, role: "img",
    "aria-label": `Scatter of the series on the principal components, ${d.names.length} points` });
  const tip = el("div", { class: "pca-tip", hidden: true });
  const wrap = el("div", { class: "pca-wrap" }, canvas, tip);
  bindPcaCanvas(canvas, tip);
  const top = (j, k = 6) => d.features.map((f, i) => [f, d.loadings[i][j]]).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, k);
  host.replaceChildren(head,
    el("p", { class: "hint", text: `Standardised features (correlation PCA), ${d.features.length} features used. Explained variance: ${d.explained.map((e, i) => `PC${i + 1} ${fpct(e, 1)}`).join(", ")}.` + (d.dropped.length ? ` Left out (constant or mostly missing): ${d.dropped.join(", ")}.` : "") }),
    ctl, wrap, el("div", { id: "pca-legend", class: "pca-legend" }),
    d.color && d.color.matched != null && d.color.matched < d.names.length ? el("p", { class: "note soft", text: `${d.names.length - d.color.matched} series have no value in that run (it covered fewer series or names differ); they are drawn hollow.` }) : null,
    el("h3", { text: "Strongest loadings" }),
    el("div", { class: "tablewrap" }, el("table", { class: "t loadings" },
      el("colgroup", {}, pcs.map(() => [el("col", { class: "ln" }), el("col", { class: "lv" })])),
      el("thead", {}, el("tr", {}, pcs.map(p => el("th", { colspan: 2, text: p })))),
      el("tbody", {}, [0, 1, 2, 3, 4, 5].map(r => el("tr", {}, pcs.map((p, j) => { const t = top(j)[r]; return t ? [el("td", { class: "name", text: t[0] }), el("td", { text: nf2fix.format(t[1]) })] : [el("td"), el("td")]; })))))),
    el("p", {}, el("button", { type: "button", class: "btn ghost small", onclick: downloadScores }, "Download scores (CSV)")));
  S.pca.colors = pcaColors(d);
  renderPcaLegend();
  drawPca();
}
function renderPcaLegend() {
  const host = $("#pca-legend"), lg = S.pca.colors && S.pca.colors.legend; if (!host) return;
  if (!lg) { host.replaceChildren(); return; }
  const miss = lg.missing ? el("span", { class: "hint" }, el("i", { class: "sw hollow" }), ` no value ${fint(lg.missing)}`) : null;
  if (lg.kind === "cat") {
    host.replaceChildren(el("span", { class: "hint", text: lg.title + ":" }), lg.items.map(it => el("button", { type: "button", class: "lg", "aria-pressed": String(S.pca.focus === it.key),
      title: "Show this group on top, dim the rest", onclick: () => { S.pca.focus = S.pca.focus === it.key ? null : it.key; renderPcaLegend(); drawPca(); } },
      el("i", { class: "sw", style: `background:${it.color}` }), `${it.label} ${fint(it.n)}`)), miss);
  } else {
    host.replaceChildren(el("span", { class: "hint", text: lg.title + ":" }), el("span", { class: "hint", text: fmt(lg.lo) }),
      el("i", { class: "ramp", style: `background:linear-gradient(90deg,${lg.stops.join(",")})` }), el("span", { class: "hint", text: fmt(lg.hi) }),
      el("span", { class: "hint", text: `(colour by rank; median ${fmt(lg.mid)})` }), miss);
  }
}
function downloadScores() {
  const d = S.pca.data; if (!d) return;
  const q = s => (/[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s);
  const lines = ["series," + d.explained.map((e, i) => "PC" + (i + 1)).join(",") + (d.color ? "," + q(d.color.label) : "")];
  d.names.forEach((nm, i) => lines.push([q(nm), ...d.scores[i], ...(d.color ? [d.color.values[i] == null ? "" : q(String(d.color.values[i]))] : [])].join(",")));
  const a = el("a", { href: URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" })), download: `${S.sel.dataset.replace(/^upload:/, "")}_pca_scores.csv` });
  document.body.append(a); a.click(); a.remove();
}
function bindPcaCanvas(cv, tip) {
  let drag = null;
  cv.addEventListener("pointerdown", ev => { if (S.pca.mode !== "3d") return; drag = [ev.clientX, ev.clientY]; cv.setPointerCapture(ev.pointerId); });
  cv.addEventListener("pointerup", () => { drag = null; });
  cv.addEventListener("pointermove", ev => {
    if (drag) {
      S.pca.yaw += (ev.clientX - drag[0]) * 0.01; S.pca.pitch = Math.max(-1.5, Math.min(1.5, S.pca.pitch + (ev.clientY - drag[1]) * 0.01));
      drag = [ev.clientX, ev.clientY]; tip.hidden = true; drawPca(); return;
    }
    const r = cv.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top;
    let best = null, bd = 81;
    for (const p of S.pca.pts) { const dd = (p.x - x) ** 2 + (p.y - y) ** 2; if (dd < bd) { bd = dd; best = p; } }
    if (!best) { tip.hidden = true; return; }
    const d = S.pca.data, i = best.i, c = d.color;
    tip.replaceChildren(el("b", { text: d.names[i] }), el("div", { text: d.scores[i].map((s, j) => `PC${j + 1} ${nf2fix.format(s)}`).join("  ") }),
      c ? el("div", { text: `${c.label}: ${c.values[i] == null ? "no value" : typeof c.values[i] === "number" ? fmt(c.values[i]) : c.values[i]}` }) : null);
    tip.hidden = false;
    tip.style.left = Math.min(x + 12, r.width - 200) + "px"; tip.style.top = (y + 12) + "px";
  });
  cv.addEventListener("pointerleave", () => { tip.hidden = true; });
  cv.addEventListener("keydown", ev => {
    if (S.pca.mode !== "3d") return;
    const k = { ArrowLeft: [-0.1, 0], ArrowRight: [0.1, 0], ArrowUp: [0, -0.1], ArrowDown: [0, 0.1] }[ev.key];
    if (!k) return;
    ev.preventDefault(); S.pca.yaw += k[0]; S.pca.pitch = Math.max(-1.5, Math.min(1.5, S.pca.pitch + k[1])); drawPca();
  });
}
function drawPca() {
  const cv = $(".pca-canvas"), d = S.pca.data; if (!cv || !d || !S.pca.colors) return;
  const W = cv.parentElement.clientWidth, H = Math.round(Math.min(520, Math.max(300, W * 0.62))), dpr = window.devicePixelRatio || 1;
  cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + "px"; cv.style.height = H + "px";
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  const ink = cssVar("--ink"), muted = cssVar("--pencil"), grid = cssVar("--rule-soft") || cssVar("--rule"), axis = cssVar("--rule"), surf = cssVar("--white");
  g.font = "12px " + (cssVar("--sans") || "sans-serif");      // UI review L10: the page's LM Sans, not system-ui
  const { col, legend } = S.pca.colors;
  const focusOf = i => { if (!S.pca.focus || !legend || legend.kind !== "cat") return true; const v = d.color.values[i]; const it = legend.items.find(t => t.key === S.pca.focus); return it.members ? it.members.includes(v) : v === S.pca.focus; };
  let pts = [];
  if (S.pca.mode === "2d") {
    const [a, b] = S.pca.ax, L = 52, R = 16, T = 14, B = 40;
    const xs = d.scores.map(s => s[a]), ys = d.scores.map(s => s[b]);
    const pad = (lo, hi) => { const r = (hi - lo) || 1; return [lo - r * 0.04, hi + r * 0.04]; };
    const [x0, x1] = pad(Math.min(...xs), Math.max(...xs)), [y0, y1] = pad(Math.min(...ys), Math.max(...ys));
    const X = v => L + (v - x0) / (x1 - x0) * (W - L - R), Y = v => H - B - (v - y0) / (y1 - y0) * (H - T - B);
    g.strokeStyle = grid; g.lineWidth = 1; g.fillStyle = muted; g.textAlign = "right"; g.textBaseline = "middle";
    const yts = niceTicks(y0, y1, 5), yfm = tickFmt(yts), xts = niceTicks(x0, x1, 6), xfm = tickFmt(xts);
    for (const t of yts) { if (t < y0 || t > y1) continue; g.beginPath(); g.moveTo(L, Y(t) + 0.5); g.lineTo(W - R, Y(t) + 0.5); g.stroke(); g.fillText(yfm(t), L - 6, Y(t)); }
    g.textAlign = "center"; g.textBaseline = "top";
    for (const t of xts) { if (t < x0 || t > x1) continue; g.beginPath(); g.moveTo(X(t) + 0.5, T); g.lineTo(X(t) + 0.5, H - B); g.stroke(); g.fillText(xfm(t), X(t), H - B + 6); }
    g.strokeStyle = axis; g.beginPath(); g.moveTo(L, H - B + 0.5); g.lineTo(W - R, H - B + 0.5); g.stroke();
    g.fillStyle = muted; g.fillText(`PC${a + 1} (${fpct(d.explained[a], 1)})`, (L + W - R) / 2, H - 16);
    g.save(); g.translate(14, (T + H - B) / 2); g.rotate(-Math.PI / 2); g.textBaseline = "middle"; g.fillText(`PC${b + 1} (${fpct(d.explained[b], 1)})`, 0, 0); g.restore();
    pts = d.scores.map((s, i) => ({ i, x: X(s[a]), y: Y(s[b]), z: 0 }));
    drawPoints(g, pts, col, focusOf, surf, muted);
    if (S.pca.arrows) {
      const cx = X(0), cy = Y(0), ext = 0.8 * Math.min(Math.max(Math.abs(x0), Math.abs(x1)) * (W - L - R) / (x1 - x0), Math.max(Math.abs(y0), Math.abs(y1)) * (H - T - B) / (y1 - y0));
      const ld = d.features.map((f, i) => [f, d.loadings[i][a], d.loadings[i][b]]).sort((p, q) => Math.hypot(q[1], q[2]) - Math.hypot(p[1], p[2])).slice(0, 6);
      const m = Math.max(...ld.map(t => Math.hypot(t[1], t[2])), 1e-9);
      g.strokeStyle = ink; g.fillStyle = ink; g.lineWidth = 1.5; g.textBaseline = "middle";
      for (const [f, u, v] of ld) {
        const ex = cx + u / m * ext, ey = cy - v / m * ext;
        g.beginPath(); g.moveTo(cx, cy); g.lineTo(ex, ey); g.stroke();
        g.textAlign = u >= 0 ? "left" : "right"; g.fillText(f, ex + (u >= 0 ? 4 : -4), ey);
      }
    }
  } else {
    const cy = Math.cos(S.pca.yaw), sy = Math.sin(S.pca.yaw), cp = Math.cos(S.pca.pitch), sp = Math.sin(S.pca.pitch);
    const rot = ([x, y, z]) => { const x1 = x * cy + z * sy, z1 = -x * sy + z * cy; return [x1, y * cp - z1 * sp, y * sp + z1 * cp]; };
    const ext = Math.max(...d.scores.flatMap(s => s.slice(0, 3).map(Math.abs)), 1e-9);
    const sc = Math.min(W, H) * 0.42 / ext, ox = W / 2, oy = H / 2;
    const P = v => { const r = rot(v); return [ox + r[0] * sc, oy - r[1] * sc, r[2]]; };
    g.lineWidth = 1; g.textAlign = "center"; g.textBaseline = "middle";
    for (let j = 0; j < 3; j++) {
      const e = [0, 0, 0]; e[j] = ext; const [ax2, ay2] = P(e), n = [0, 0, 0]; n[j] = -ext; const [bx, by] = P(n);
      g.strokeStyle = axis; g.beginPath(); g.moveTo(bx, by); g.lineTo(ax2, ay2); g.stroke();
      g.fillStyle = muted; g.fillText(`PC${j + 1} (${fpct(d.explained[j], 1)})`, ax2 + (ax2 - ox) * 0.06, ay2 + (ay2 - oy) * 0.06);
    }
    pts = d.scores.map((s, i) => { const [x, y, z] = P([s[0], s[1], s[2] || 0]); return { i, x, y, z }; }).sort((p, q) => p.z - q.z);
    drawPoints(g, pts, col, focusOf, surf, muted);
  }
  S.pca.pts = pts;
}
function drawPoints(g, pts, col, focusOf, surf, muted) {
  const pass = on => { for (const p of pts) {
    if (focusOf(p.i) !== on) continue;
    g.globalAlpha = on ? 1 : 0.15; g.beginPath(); g.arc(p.x, p.y, 4, 0, 2 * Math.PI);
    const c = col[p.i];
    if (c) { g.fillStyle = c; g.fill(); g.lineWidth = 1; g.strokeStyle = surf; g.stroke(); }
    else { g.lineWidth = 1.2; g.strokeStyle = muted; g.stroke(); }
  } };
  pass(false); pass(true); g.globalAlpha = 1;
}

// ================================================================================================ Learn
// The browser edition's Learn tab in this app: the models an available engine offers (in the package: the C++ engine's), every
// measure, the series features and the references, from the server (GET /api/learn, built from models_info like web/learn.json).
S.learn = { data: null, err: null, q: "" };
const learnNote = () => el("div", {}, el("h3", { text: "Learn" }),
  el("p", { class: "lead", text: "How each model of this installation works, when to use it and what to watch for, with its references; the measures and the series features." }),
  el("p", { text: "Nothing here runs a computation. The texts are the ones the margin note shows in the workspace and the browser edition's Learn tab shows." }),
  el("p", { class: "hint", text: "“citation verified” marks a reference matched against a bibliographic record page; check the others before citing them." }));
async function renderLearn() {
  const host = $("#view-learn-body");
  if (Note.base !== learnNote) S.learn.prevBase = Note.base;
  Note.base = learnNote; Note.restore();
  if (!S.learn.data && !S.learn.err) {
    host.replaceChildren(el("section", { class: "sec learn" }, el("h2", {}, "Learn"), el("p", { class: "empty", text: "Reading…" })));
    try { S.learn.data = await api("learn"); } catch (e) { S.learn.err = e.message; }
  }
  if (S.view !== "learn") return;
  if (S.learn.err) { host.replaceChildren(el("section", { class: "sec learn" }, el("h2", {}, "Learn"), el("p", { class: "note err", text: S.learn.err }))); return; }
  const L = S.learn.data, order = Object.keys(L.references);
  const cite = keys => el("span", { class: "cites" }, keys.map((k, i) => [i ? ", " : null, el("a", { href: "#ref-" + k, onclick: ev => { ev.preventDefault(); jumpRef(k); } }, `[${order.indexOf(k) + 1}]`)]));
  const dl = rows => el("dl", { class: "ldl" }, rows.filter(r => r && r[1]).map(([k, v]) => [el("dt", { text: k }), el("dd", {}, v)]));
  const modelItem = m => el("details", { class: "litem", id: "learn-" + m.id, "data-q": `${m.id} ${m.name} ${m.summary} ${m.how} ${m.use}`.toLowerCase() },
    el("summary", {}, el("span", { class: "ln", text: m.name }), el("span", { class: "lid", text: ` ${m.id}` }),
      el("span", { class: "leng", text: `${m.task === "global" ? "global · " : ""}${m.engines.join(", ")}` })),
    el("p", { class: "lead", text: m.summary }),
    dl([["How it works", m.how], ["When to use it", m.use], ["Watch for", m.caution], ["Engines here", m.engines.join(", ")], ["Run time", m.cost],
      ["References", m.refs.length ? cite(m.refs) : null]]));
  const metricItem = m => el("details", { class: "litem", id: "learn-metric-" + m.id, "data-q": `${m.id} ${m.name} ${m.text}`.toLowerCase() },
    el("summary", {}, el("span", { class: "ln", text: m.name }), el("span", { class: "lid", text: ` ${m.unit}` }), m.default ? el("span", { class: "leng", text: "default" }) : null),
    dl([["Definition", m.text], ["Watch for", m.caution]]));
  const ch = L.characteristics;
  const block = (title, note, items, refKeys, open) => el("details", { class: "litem", open: !!open },
    el("summary", {}, el("span", { class: "ln", text: title })), note ? el("p", { text: note }) : null,
    el("dl", { class: "ldl" }, items.map(it => [el("dt", { class: "code", text: it.id }), el("dd", { text: it.text })])),
    el("p", { class: "hint" }, "Sources: ", cite(refKeys)));
  const nModels = L.models.length;
  const groups = L.groups.map(g => el("div", { class: "lgroup", "data-group": g.id }, el("h4", { text: g.name }), el("p", { class: "hint", text: g.text }),
    L.models.filter(m => m.group === g.id).map(modelItem)));
  const search = el("input", { type: "search", class: "search", id: "learn-q", placeholder: "Search models and measures", "aria-label": "Search models and measures", value: S.learn.q,
    oninput: ev => { S.learn.q = ev.target.value; filterLearn(); } });
  host.replaceChildren(el("section", { class: "sec learn" },
    el("h2", {}, "Learn"),
    el("p", { class: "lead", text: L.cpp_only ? "The models of this package (C++ engine), the measures and the series features: how each works, when to use it, what to watch for, and the references."
      : "The models the engines of this installation offer, the measures and the series features: how each works, when to use it, what to watch for, and the references." }),
    el("div", { class: "toolbar" }, search, el("span", { class: "hint", id: "learn-count", "aria-live": "polite" })),
    el("p", { class: "ljump" }, el("a", { href: "#learn-models" }, `Models (${nModels})`), " · ", el("a", { href: "#learn-metrics" }, `Measures (${L.metrics.length})`), " · ",
      el("a", { href: "#learn-chars" }, "Series features"), " · ", el("a", { href: "#learn-refs" }, `References (${order.length})`)),
    el("h3", { id: "learn-models", text: "Models" }), groups, el("p", { class: "empty", id: "learn-none-m", hidden: true, text: "No model matches the search." }),
    el("h3", { id: "learn-metrics", text: "Measures" }), el("div", { class: "lgroup", id: "learn-mlist" }, L.metrics.map(metricItem)),
    el("p", { class: "empty", id: "learn-none-x", hidden: true, text: "No measure matches the search." }),
    el("p", { class: "hint" }, "Sources of the definitions: ", cite(L.metric_refs)),
    el("h3", { id: "learn-chars", text: "Series features" }),
    el("div", { class: "lgroup" },
      block("Demand pattern (four classes)", "Every series is put in one of four classes from two numbers: how often demand occurs (ADI) and how much its size varies (CV²). The intermittent-demand methods are made for the intermittent and lumpy classes.", ch.classes, ch.class_refs, true),
      block(`Descriptive features (${ch.basic.length})`, "Simple summaries of each series, computed after leaving out missing values.", ch.basic, ch.basic_refs),
      block(`catch22 (${ch.catch22.length} features)`, "A set of 22 features chosen from several thousand candidates for telling time series apart while overlapping little. Each is computed on the standardised series. Series with fewer than 10 observations, constant series and series with missing values get no value.", ch.catch22, ch.catch22_refs),
      block("tsfeatures (about 40 features)", "The features of the R package tsfeatures, computed as in the ranking study: on the scaled series, with the seasonal periods of the data's frequency. Slower than the others.", ch.tsfeatures, ch.tsfeatures_refs),
      el("details", { class: "litem" }, el("summary", {}, el("span", { class: "ln", text: "How to read the map (principal components)" })),
        ch.map.map(t => el("p", { text: t })), el("p", { class: "hint" }, "Sources: ", cite(ch.map_refs)))),
    el("h3", { id: "learn-refs", text: "References" }),
    el("ol", { class: "refs lrefs" }, order.map(k => { const r = L.references[k]; return el("li", { id: "ref-" + k },
      r.url ? el("a", { href: r.url, target: "_blank", rel: "noopener noreferrer" }, r.text) : r.text,
      el("span", { class: "tag" + (r.verified ? " ok" : "") }, r.verified ? "citation verified" : "citation to be verified")); }))));
  filterLearn();
}
function jumpRef(k) {
  const li = document.getElementById("ref-" + k); if (!li) return;
  li.scrollIntoView({ block: "center" }); li.classList.add("flash"); setTimeout(() => li.classList.remove("flash"), 1600);
}
function filterLearn() {
  const q = S.learn.q.trim().toLowerCase(), words = q.split(/\s+/).filter(Boolean);
  const hit = d => words.every(w => d.getAttribute("data-q").includes(w));
  let nm = 0, nx = 0;
  $$("#view-learn-body .lgroup[data-group]").forEach(g => { let k = 0; $$(".litem", g).forEach(d => { const on = hit(d); d.hidden = !on; if (on) k++; }); g.hidden = !k; nm += k; });
  $$("#learn-mlist .litem").forEach(d => { const on = hit(d); d.hidden = !on; if (on) nx++; });
  const L = S.learn.data;
  $("#learn-none-m").hidden = nm > 0; $("#learn-none-x").hidden = nx > 0;
  $("#learn-count").textContent = q ? `${nm} of ${L.models.length} models, ${nx} of ${L.metrics.length} measures` : "";
}

init();
})();
