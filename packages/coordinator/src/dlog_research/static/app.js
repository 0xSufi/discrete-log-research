"use strict";
(() => {
  const REFRESH_MS = 10_000;
  // worker scripts get the page's asset version, so a deploy never leaves a browser on an old worker
  const ASSET_V = (() => { try { return new URL(document.currentScript.src).searchParams.get("v") || ""; } catch { return ""; } })();
  const asset = (path) => (ASSET_V ? `${path}?v=${ASSET_V}` : path);
  const $ = (id) => document.getElementById(id);
  const state = { dash: null, conjectures: null, lean: null, filters: { conj: "all", rho: "all", solver: "all" }, search: "", updated: 0, failed: false };

  // ------------------------------------------------------------------ helpers
  function h(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") node.className = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : String(value));
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }
  const num = (v) => (v === null || v === undefined || v === "" || !Number.isFinite(Number(v)) ? null : Number(v));
  // Numbers: exact with separators below 100,000; compact with 3 significant digits above
  // (1.23M, 25.2B, 4.1T); scientific beyond (1.41 × 10¹⁵).
  const EXACT = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
  const COMPACT = new Intl.NumberFormat(undefined, { notation: "compact", maximumSignificantDigits: 3 });
  const SUPER = "⁰¹²³⁴⁵⁶⁷⁸⁹";
  function int(v) {
    const n = num(v);
    if (n === null) return "—";
    const a = Math.abs(n);
    if (a < 100000) return EXACT.format(Math.round(n));
    if (a < 1e15) return COMPACT.format(n);
    const e = Math.floor(Math.log10(a));
    return `${(n / 10 ** e).toFixed(2)} × 10${[...String(e)].map((d) => SUPER[d]).join("")}`;
  }
  const exact = (v) => (num(v) === null ? "" : EXACT.format(Math.round(Number(v))));
  const rate = (v, unit) => (num(v) === null ? "—" : `${int(v)} ${unit}/s`);
  function pctText(p) {
    const n = num(p);
    if (n === null) return "—";
    if (n === 0) return "0%";
    if (n < 0.1) return "<0.1%";
    return n < 10 ? `${n.toFixed(1)}%` : `${Math.round(n)}%`;
  }
  const tps = (v) => (num(v) === null ? "—" : num(v) < 100 ? Number(v).toFixed(1) : EXACT.format(Math.round(v)));
  function tokens(v) { // context lengths: 131072 -> 128K, 1048576 -> 1M
    const n = num(v);
    if (n === null) return "—";
    if (n >= 1024 && n % 1024 === 0) return n >= 1048576 ? `${+(n / 1048576).toFixed(1)}M` : `${+(n / 1024).toFixed(1)}K`;
    return int(n);
  }
  const fixed = (v, d = 3) => (num(v) === null ? "—" : Number(v).toFixed(d));
  function ago(value) {
    const t = Date.parse(value);
    if (!Number.isFinite(t)) return "—";
    const s = Math.max(0, (Date.now() - t) / 1000);
    if (s < 60) return "just now";
    if (s < 3600) return `${Math.floor(s / 60)} min ago`;
    if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
    return new Date(t).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }
  const time = (value) => h("time", { datetime: value, title: value ? new Date(value).toLocaleString() : "" }, ago(value));
  const TONE = {
    proved: "ok", accepted: "ok", solved: "ok", online: "ok", baseline: "accent",
    falsified: "info", superseded: "info",
    pending: "warn", survived: "warn", open: "warn",
    rejected: "bad", invalid: "bad", crashed: "bad",
  };
  const badge = (status, title, label) => h("span", { class: `badge b-${TONE[status] || "neutral"}`, title }, label || status || "unknown");
  function empty(tbody, cols, text) { tbody.replaceChildren(h("tr", {}, h("td", { colspan: cols, class: "empty" }, text))); }
  function toast(text) {
    const node = $("toast");
    node.textContent = text;
    node.classList.add("show");
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => node.classList.remove("show"), 1800);
  }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); toast("Copied"); }
    catch { toast("Copy failed — select the text manually"); }
  }
  async function getJSON(url) {
    const response = await fetch(url, { headers: { Accept: "application/json" }, cache: "no-store" });
    if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
    return response.json();
  }
  function chips(container, key, options, counts, onChange) {
    container.replaceChildren(...options.map((option) => h("button", {
      type: "button", class: "chip", "aria-pressed": String(state.filters[key] === option),
      onclick: () => { state.filters[key] = option; onChange(); },
    }, option === "all" ? "All" : option, counts && counts[option] !== undefined ? h("span", { class: "n" }, counts[option]) : null)));
  }
  const countBy = (items, field = "status") => items.reduce((acc, item) => { acc[item[field]] = (acc[item[field]] || 0) + 1; acc.all = (acc.all || 0) + 1; return acc; }, {});

  // ------------------------------------------------------------------ data
  async function refresh() {
    try {
      const [dash, community] = await Promise.all([getJSON("/api/dashboard"), getJSON("/api/community")]);
      state.dash = dash;
      state.community = community;
      if (currentView() === "conjectures" || !state.conjectures) state.conjectures = await getJSON("/api/conjectures?limit=500");
      if (currentView() === "proofs" && !state.lean) state.lean = await getJSON("/api/lean");
      if (currentView() === "admin") await loadAdmin();
      state.updated = Date.now();
      state.failed = false;
      $("banner").hidden = true;
      render();
    } catch (error) {
      state.failed = true;
      $("banner").textContent = `Could not reach the coordinator (${error.message}). Showing the last data received; retrying.`;
      $("banner").hidden = false;
    }
    updateLive();
  }
  function updateLive() {
    const live = $("live");
    live.classList.toggle("ok", !state.failed && state.updated > 0);
    live.classList.toggle("err", state.failed);
    $("live-label").textContent = state.failed ? "Offline" : state.updated ? `Updated ${Math.round((Date.now() - state.updated) / 1000)}s ago` : "Connecting…";
  }

  // ------------------------------------------------------------------ routing
  function route() {
    const raw = location.hash.replace(/^#\/?/, "").replace(/^people(?=\/|$)/, "leaderboard");
    const [path, query] = raw.split("?");
    const [view, id] = path.split("/");
    return { view: view || "overview", id, query: new URLSearchParams(query || "") };
  }
  const currentView = () => route().view;
  // docs: table of contents, deep links (#/docs/<section>) and the current section highlighted
  let docsReady = false;
  function initDocs() {
    if (docsReady) return;
    docsReady = true;
    const body = $("docs-body");
    for (const node of document.querySelectorAll(".docs-origin")) node.textContent = `${location.origin}${node.textContent}`;
    for (const node of document.querySelectorAll(".docs-origin-text")) node.textContent = location.origin;
    const sections = [...body.querySelectorAll(":scope > section")];
    $("docs-toc").replaceChildren(...sections.map((s) => h("li", {}, h("a", { href: `#/docs/${s.id.replace(/^doc-/, "")}`, "data-doc": s.id }, s.querySelector("h2").textContent))));
    const spy = new IntersectionObserver((entries) => {
      for (const e of entries) if (e.isIntersecting) for (const a of document.querySelectorAll("[data-doc]")) a.classList.toggle("on", a.dataset.doc === e.target.id);
    }, { rootMargin: "-80px 0px -70% 0px" });
    sections.forEach((s) => spy.observe(s));
  }
  function showDoc(id) {
    initDocs();
    const target = id ? document.getElementById(`doc-${id}`) : null;
    requestAnimationFrame(() => (target ? target.scrollIntoView({ behavior: "smooth", block: "start" }) : window.scrollTo({ top: 0 })));
  }

  // footer: the repository's latest commit, refreshed every 5 minutes
  async function loadBuild() {
    try {
      const v = await getJSON("/api/version");
      if (!v.sha) return;
      const link = $("build-commit");
      link.textContent = v.short;
      link.title = `${v.sha}\n${v.subject || ""}`;
      if (v.url) link.href = v.url; else link.removeAttribute("href");
      $("build-when").textContent = v.date ? `· ${ago(v.date)}` : "";
      $("build-when").title = v.date ? new Date(v.date).toLocaleString() : "";
      $("build").hidden = false;
    } catch { /* footer is cosmetic */ }
  }

  function applyRoute() {
    const { view, id, query } = route();
    const known = ["overview", "conjectures", "rho", "solver", "proofs", "leaderboard", "join", "docs", "admin"];
    const active = known.includes(view) ? view : "overview";
    for (const section of document.querySelectorAll("[data-view]")) section.hidden = section.dataset.view !== active;
    for (const link of document.querySelectorAll("[data-tab]")) {
      if (link.dataset.tab === active) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
    }
    if (active === "conjectures" && query.get("status")) state.filters.conj = query.get("status");
    if (active === "docs") { closeDrawer(false); showDoc(id); return; }
    if (id) openDetail(active, id); else closeDrawer(false);
    if ((active === "proofs" && !state.lean) || (active === "conjectures")) refresh();
    else render();
  }

  // ------------------------------------------------------------------ render
  function render() {
    if (!state.dash) return;
    const view = currentView();
    if (view === "overview") renderOverview();
    if (view === "conjectures") renderConjectures();
    if (view === "rho") renderRho();
    if (view === "solver") renderSolver();
    if (view === "proofs") renderProofs();
    if (view === "leaderboard") renderPeople();
    if (view === "admin") renderAdmin();
    const note = state.dash.announcement;
    $("announce").hidden = !note;
    $("announce").textContent = note || "";
  }

  function stat(label, value, sub, href) {
    return h(href ? "a" : "div", { class: "stat", href }, h("div", { class: "label" }, label), h("div", { class: "value" }, value), h("div", { class: "sub" }, sub));
  }

  function rhoChampion() {
    const rho = state.dash.rho || {};
    return (rho.experiments || []).find((e) => e.id === rho.champion_id);
  }

  function renderOverview() {
    const d = state.dash;
    const counts = (d.conjectures && d.conjectures.counts) || {};
    const total = (d.conjectures && d.conjectures.total) || 0;
    const champ = rhoChampion();
    const tasks = (d.rho && d.rho.tasks) || [];
    const online = (d.workers || []).filter((w) => w.status === "online").length;
    $("stats").replaceChildren(
      stat("Conjectures", int(total), `${counts.proved || 0} proved · ${counts.falsified || 0} falsified`, "#/conjectures"),
      stat("Rho champion", champ && champ.status !== "baseline" ? `${fixed(champ.ops_ratio, 2)}×` : "baseline", champ && champ.status !== "baseline" ? `fewer group ops than its parent (CI ${fixed(champ.ci_low, 2)}–${fixed(champ.ci_high, 2)})` : "no accepted heuristic yet", "#/rho"),
      stat("Distributed tasks", `${tasks.filter((t) => t.status === "solved").length} / ${tasks.length}`, "solved by pooled distinguished points", "#/rho"),
      stat("Solver speedup", `${fixed(d.cumulative_speedup, 2)}×`, `${d.stats.accepted} accepted of ${d.stats.experiments}`, "#/solver"),
      stat("Workers online", int(online), `${d.stats.contributors} contributors`, "#/leaderboard"),
    );
    const events = [];
    for (const c of (d.conjectures && d.conjectures.conjectures) || []) events.push({ track: "Conjecture", status: c.status, title: c.title, at: c.created_at, by: c.contributor, href: `#/conjectures/${c.id}` });
    for (const e of (d.rho && d.rho.experiments) || []) if (e.status !== "baseline") events.push({ track: "Rho", status: e.status, title: e.description, at: e.decided_at || e.created_at, by: e.contributor, href: `#/rho/${e.id}` });
    for (const t of tasks) if (t.status === "solved") events.push({ track: "Rho task", status: "solved", title: `${t.bits}-bit instance solved by collision`, at: t.solved_at, by: t.solved_by, href: "#/rho" });
    for (const e of d.experiments || []) if (e.status !== "baseline") events.push({ track: "Solver", status: e.status, title: e.description, at: e.decided_at || e.created_at, by: e.contributor, href: `#/solver/${e.id}` });
    events.sort((a, b) => Date.parse(b.at || 0) - Date.parse(a.at || 0));
    const shown = events.slice(0, 14);
    $("activity-count").textContent = events.length ? `${events.length} events` : "";
    $("feed").replaceChildren(...(shown.length ? shown.map((e) => h("li", { onclick: () => { location.hash = e.href; } },
      h("span", { class: "track" }, e.track),
      h("span", { class: "feed-title" }, badge(e.status), " ", h("a", { href: e.href, class: "plain-link", style: "text-decoration:none" }, e.title || "Untitled")),
      time(e.at))) : [h("li", { class: "empty" }, "Nothing yet — start a worker from the Join tab.")]));
    $("overview-tasks").replaceChildren(...(tasks.length ? tasks.slice(0, 3).map(taskRow) : [h("p", { class: "muted" }, "No shared puzzles right now.")]));
    renderMission();
    renderPower();
    renderWelcome();
    renderYou();
    const people = (state.community && state.community.people) || [];
    $("overview-people").replaceChildren(...(people.length ? people.slice(0, 5).map(personRow) : [h("p", { class: "muted" }, "Be the first: open the Contribute tab.")]));
  }

  // mission -------------------------------------------------------------------
  function goalValue(g) {
    if (g.fmt === "ratio") return `${fixed(g.value, 2)}${g.unit}`;
    return `${int(Math.min(g.value, g.target))} / ${int(g.target)} ${g.unit}`;
  }
  function ring(progress, label, sub) {
    const r = 52, c = 2 * Math.PI * r;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 128 128");
    svg.innerHTML = `<circle cx="64" cy="64" r="${r}" class="ring-bg"/><circle cx="64" cy="64" r="${r}" class="ring-fg" stroke-dasharray="${(c * progress).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 64 64)"/>`;
    return [svg, h("div", { class: "ring-label" }, h("b", {}, label), h("span", {}, sub))];
  }
  // live compute (home) ------------------------------------------------------------------------
  const meters = { steps: { shown: 0, goal: 0 }, tok: { shown: 0, goal: 0 } };
  let meterFrame = 0, meterLast = 0;
  function animateMeters(now) {
    const dt = meterLast ? Math.min(0.1, (now - meterLast) / 1000) : 0.016;
    meterLast = now;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let moving = false;
    for (const [key, m] of Object.entries(meters)) {
      // glide in log space so 0 -> 3 billion still looks smooth
      const a = Math.log10(1 + m.shown), b = Math.log10(1 + m.goal);
      const next = still ? b : a + (b - a) * (1 - Math.exp(-dt * 3.5));
      m.shown = 10 ** next - 1;
      if (Math.abs(next - b) > 1e-3) moving = true; else m.shown = m.goal;
      const node = document.querySelector(`[data-meter="${key}"]`);
      if (node) node.textContent = key === "tok" ? (m.shown < 100 ? m.shown.toFixed(1) : int(m.shown)) : int(m.shown);
    }
    meterFrame = moving ? requestAnimationFrame(animateMeters) : 0;
  }
  function sparkline(tile, values) {
    const svg = tile.querySelector(".spark");
    const pts = values.length ? values : [0];
    const max = Math.max(...pts, 1e-9);
    const x = (i) => (pts.length === 1 ? 300 : (i * 300) / (pts.length - 1));
    const y = (v) => 52 - (v / max) * 46;
    const line = pts.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    svg.querySelector(".spark-line").setAttribute("d", line);
    svg.querySelector(".spark-area").setAttribute("d", `${line} L300,56 L0,56 Z`);
    const dot = tile.querySelector(".spark-dot"); // HTML, so it stays round while the SVG stretches
    dot.style.left = `${(x(pts.length - 1) / 300) * 100}%`;
    dot.style.top = `${(y(pts.at(-1)) / 56) * 100}%`;
    svg.setAttribute("aria-label", `last ${pts.length} samples, peak ${int(max)}`);
  }
  function renderPower() {
    const p = state.community && state.community.power;
    if (!p) return;
    meters.steps.goal = p.steps_per_s || 0;
    meters.tok.goal = p.tokens_per_s || 0;
    if (!meterFrame) { meterLast = 0; meterFrame = requestAnimationFrame(animateMeters); }
    const live = p.walkers_live + p.models_live;
    $("power-live").classList.toggle("on", live > 0);
    $("power-live-text").textContent = live ? `${int(live)} live` : "idle";
    $("meter-steps-sub").textContent = p.walkers_live ? `${int(p.walkers_live)} device${p.walkers_live === 1 ? "" : "s"} walked in the last minute` : "No walker running · open Contribute → Pro";
    $("meter-tok-sub").textContent = p.models_live ? `${int(p.models_live)} model${p.models_live === 1 ? "" : "s"} reporting · measured by their workers` : "No model reporting its speed";
    const ch = p.change_24h || {};
    for (const key of ["steps", "tok"]) {
      const v = ch[key], node = $(`delta-${key}`);
      const [text, tone, tip] = v === "new" ? ["▲ new", "up", "None at this time yesterday"]
        : v === null || v === undefined ? ["—", "flat", ch.has_baseline ? "Nothing to compare: zero now and yesterday" : "Builds up over the first 24 hours of samples"]
        : Math.abs(v) < 0.5 ? ["● 0%", "flat", "Same as this time yesterday"]
        : [`${v > 0 ? "▲" : "▼"} ${Math.abs(v) >= 1000 ? int(Math.abs(v)) : fixed(Math.abs(v), Math.abs(v) < 10 ? 1 : 0)}%`, v > 0 ? "up" : "down", "Last 10 minutes vs the same time yesterday"];
      node.textContent = text;
      node.className = `delta ${tone}`;
      node.title = `${tip} (24 h change)`;
    }
    sparkline($("meter-steps"), p.history.map((s) => s.steps_per_s));
    sparkline($("meter-tok"), p.history.map((s) => s.tokens_per_s));
    renderPool(p);
  }
  function renderPool(p) {
    const pool = p.pool;
    const total = pool.reduce((n, g) => n + g.devices, 0);
    $("pool-count").textContent = int(total);
    $("pool-total").textContent = `active in the last ${p.pool_window_days} days`;
    const svg = $("pool-donut");
    svg.setAttribute("aria-label", total ? pool.map((g) => `${g.label}: ${g.devices}`).join(", ") : "No devices yet");
    const R = 48, C = 2 * Math.PI * R, gap = pool.length > 1 ? 2.5 : 0;
    const svgEl = (tag, attrs) => { const el = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v); return el; };
    const ring = [svgEl("circle", { class: "donut-track", cx: 60, cy: 60, r: R })];
    let at = 0;
    const slot = (g, i) => (g.label === "CPU only" ? "s6" : `s${i + 1}`); // CPU only is always the grey slot
    pool.forEach((g, i) => {
      const len = total ? (g.devices / total) * C : 0;
      const arc = svgEl("circle", { class: `donut-seg ${slot(g, i)}`, cx: 60, cy: 60, r: R, "stroke-dasharray": `${Math.max(0.5, len - gap)} ${C}`,
        "stroke-dashoffset": -at, transform: "rotate(-90 60 60)" });
      arc.appendChild(svgEl("title", {})).textContent = `${g.label}: ${int(g.devices)} (${int(g.live)} live now)`;
      ring.push(arc);
      at += len;
    });
    svg.replaceChildren(...ring);
    // second donut: devices with a GPU vs CPU only
    const cpu = pool.find((g) => g.label === "CPU only") || { devices: 0, live: 0 };
    const gpu = { devices: total - cpu.devices, live: pool.reduce((n, g) => n + g.live, 0) - cpu.live };
    const procSvg = $("proc-donut");
    const procParts = [svgEl("circle", { class: "donut-track", cx: 60, cy: 60, r: R })];
    let pAt = 0;
    for (const [part, cls, label] of [[gpu, "proc-gpu", "GPU"], [cpu, "s6", "CPU only"]]) {
      const len = total ? (part.devices / total) * C : 0;
      if (!len) continue;
      const arc = svgEl("circle", { class: `donut-seg ${cls}`, cx: 60, cy: 60, r: R, "stroke-dasharray": `${Math.max(0.5, len - (gpu.devices && cpu.devices ? gap : 0))} ${C}`,
        "stroke-dashoffset": -pAt, transform: "rotate(-90 60 60)" });
      arc.appendChild(svgEl("title", {})).textContent = `${label}: ${int(part.devices)} (${int(part.live)} live now)`;
      procParts.push(arc);
      pAt += len;
    }
    procSvg.replaceChildren(...procParts);
    procSvg.setAttribute("aria-label", `GPU ${gpu.devices}, CPU only ${cpu.devices}`);
    $("proc-pct").textContent = total ? pctText((100 * gpu.devices) / total) : "—";
    $("proc-legend").replaceChildren(h("li", {}, h("span", { class: "sw proc-gpu" }), "GPU", h("b", {}, int(gpu.devices))),
      h("li", {}, h("span", { class: "sw s6" }), "CPU only", h("b", {}, int(cpu.devices))));
    $("pool-legend").replaceChildren(...(pool.length ? pool.map((g, i) => h("li", { title: g.includes ? g.includes.join(", ") : "" },
      h("span", { class: `sw ${g.label === "CPU only" ? "s6" : `s${i + 1}`}` }), h("span", { class: "pl-name" }, g.label),
      h("span", { class: "pl-pct" }, pctText((100 * g.devices) / total)), h("b", {}, int(g.devices)),
      g.live ? h("span", { class: "pl-live" }, `${int(g.live)} live`) : h("span", { class: "pl-live off" }, "")))
      : [h("li", { class: "muted" }, "No hardware has joined yet")]));
  }

  // theme: system / light / dark, remembered per browser -----------------------------------------
  function applyTheme(choice) {
    const root = document.documentElement;
    if (choice === "light" || choice === "dark") root.dataset.theme = choice; else delete root.dataset.theme;
    try { if (choice === "system") localStorage.removeItem("dlog.theme"); else localStorage.setItem("dlog.theme", choice); } catch { /* private mode */ }
    for (const b of document.querySelectorAll("[data-theme-choice]")) b.setAttribute("aria-pressed", String(b.dataset.themeChoice === choice));
  }
  function initTheme() {
    let saved = "system";
    try { saved = localStorage.getItem("dlog.theme") || "system"; } catch { /* private mode */ }
    applyTheme(saved);
    for (const b of document.querySelectorAll("[data-theme-choice]")) b.addEventListener("click", () => applyTheme(b.dataset.themeChoice));
  }

  function renderMission() {
    const m = state.community && state.community.mission;
    if (!m) return;
    $("mission-goal").textContent = m.goal;
    $("mission-ring").setAttribute("aria-label", `${m.done} of ${m.total} goalposts reached`);
    $("mission-ring").replaceChildren(...ring(m.progress, `${m.done}/${m.total}`, "goalposts"));
    const next = m.next;
    $("mission-next").replaceChildren(...(next ? [
      h("div", { class: "next-label" }, "Next goalpost"),
      h("div", { class: "next-body" },
        h("div", {}, h("b", {}, next.title), h("div", { class: "muted small" }, next.hint)),
        h("div", { class: "next-progress" }, h("div", { class: "bar" }, h("span", { style: `width:${(100 * next.progress).toFixed(1)}%` })), h("span", { class: "small" }, goalValue(next))),
        h("a", { class: "btn", href: "#/join" }, "Help with this")),
    ] : [h("b", {}, "Every goalpost reached! 🎉")]));
    $("roadmap").replaceChildren(...m.stages.map((stage, i) => h("div", { class: `stage${stage.done ? " done" : ""}${stage.goalposts.includes(next) || (next && stage.name === next.stage) ? " current" : ""}` },
      h("div", { class: "stage-head" }, h("span", { class: "stage-n" }, stage.done ? "✓" : String(i + 1)), h("b", {}, stage.name)),
      h("ul", {}, ...stage.goalposts.map((g) => h("li", { class: g.done ? "done" : "", title: g.hint },
        h("span", { class: "check" }, g.done ? "✓" : ""),
        h("div", { class: "gp" }, h("span", {}, g.title),
          g.done ? null : h("div", { class: "gp-bar" }, h("span", { style: `width:${(100 * g.progress).toFixed(1)}%` })),
          h("span", { class: "gp-value muted" }, goalValue(g)))))))));
  }
  function renderWelcome() {
    const seen = localStorage.getItem("dlog.welcome.dismissed") || identity();
    $("welcome").hidden = Boolean(seen);
  }
  function me() {
    const id = identity();
    if (!id || !state.community) return null;
    return { id, person: state.community.people.find((p) => p.handle.toLowerCase() === id.handle.toLowerCase()) };
  }
  function renderYou() {
    const mine = me();
    const box = $("you");
    if (!mine) { box.hidden = true; return; }
    box.hidden = false;
    const p = mine.person;
    if (!p) {
      box.replaceChildren(avatar(mine.id.handle), h("div", { class: "you-body" }, h("b", {}, `Hi ${mine.id.handle}!`), h("div", { class: "muted small" }, "No verified results yet. Start the walker or pose a conjecture to earn your first badge.")), h("a", { class: "btn", href: "#/join" }, "Contribute"));
      return;
    }
    const nextBadge = p.badges.filter((b) => b.next && b.tier !== "special").sort((a, b) => b.progress - a.progress)[0];
    box.replaceChildren(avatar(p.handle),
      h("div", { class: "you-body" }, h("b", {}, `You: ${p.handle}`), h("span", { class: "muted" }, ` · rank ${p.rank} · ${int(p.stats.points)} points · ${p.earned} badges`),
        h("div", { class: "badge-row" }, ...p.badges.filter((b) => b.earned).map(badgePill)),
        nextBadge ? h("div", { class: "muted small" }, `Next: ${nextBadge.label} ${nextBadge.earned ? "upgrade" : ""} at ${int(nextBadge.next)} (${int(nextBadge.value)} now)`) : null),
      h("a", { class: "link", href: `#/leaderboard/${encodeURIComponent(p.handle)}` }, "Your profile →"));
  }

  // people helpers ---------------------------------------------------------------
  function hue(text) { let x = 0; for (const ch of text) x = (x * 31 + ch.charCodeAt(0)) % 360; return x; }
  function avatar(handle, size = "") {
    const initials = handle.replace(/[^A-Za-z0-9]/g, " ").trim().split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase() || "?";
    return h("span", { class: `avatar ${size}`, style: `--h:${hue(handle)}`, "aria-hidden": "true" }, initials);
  }
  function badgePill(b) {
    return h("span", { class: `bdg t-${b.tier || "none"}${b.earned ? "" : " locked"}`, title: `${b.label}${b.tier && b.tier !== "special" ? ` (${b.tier})` : ""}: ${b.description}` }, h("span", { class: "bdg-i" }, b.icon), b.label);
  }
  function modelChip(m) {
    if (!m) return null;
    const size = m.params ? `${m.params >= 1 ? fixed(m.params, m.params % 1 ? 1 : 0) : fixed(m.params * 1000, 0) + "M"}${m.params >= 1 ? "B" : ""}${m.active ? ` (${fixed(m.active, 0)}B active)` : ""}` : "";
    const source = { endpoint: "reported by the endpoint", name: "read from the model name", declared: "declared by the contributor" }[m.params_source] || "not reported by the endpoint";
    const extra = [m.tokens_per_s ? `${tps(m.tokens_per_s)} tok/s` : null, m.runs_on ? `on ${m.runs_on}` : null].filter(Boolean).join(" · ");
    return h("span", { class: `model-chip s-${m.size.key}`, title: `${m.display_name || m.name}: ${m.size.label}${size ? `, ${size} parameters` : ""} (size ${source})${m.context_length ? `, ${tokens(m.context_length)}-token context` : ""}${m.quantization ? `, ${m.quantization}` : ""}${extra ? `; ${extra}` : ""}` },
      h("b", {}, m.family), " ", m.human ? "" : m.name, h("span", { class: "size" }, m.human ? "Human mind" : `${m.size.label}${size ? ` · ${size}` : ""}${m.params_source === "declared" ? " (declared)" : ""}`),
      extra ? h("span", { class: "chip-extra" }, extra) : null);
  }
  function deviceChip(d) {
    const icon = { "gpu-cluster": "▦", gpu: "▣", workstation: "▤", computer: "▢", phone: "▯", tablet: "▭", "laptop-or-desktop": "◎" }[d.kind] || "▢";
    return h("span", { class: `device-chip k-${d.kind}`, title: `${d.worker} (${d.source === "browser" ? "reported by the browser" : "read from the machine by the worker"}): ${d.label}` },
      h("span", { class: "dev-i" }, icon), h("b", {}, d.kind_label), " ", h("span", { class: "muted" }, d.label));
  }
  function personRow(p) {
    return h("a", { class: "person-row", href: `#/leaderboard/${encodeURIComponent(p.handle)}` }, h("span", { class: "rank" }, `#${p.rank}`), avatar(p.handle, "sm"),
      h("span", { class: "pr-main" }, h("b", {}, p.handle), h("span", { class: "pr-badges" }, ...p.badges.filter((b) => b.earned).slice(0, 6).map((b) => h("span", { class: `bdg-dot t-${b.tier}`, title: b.label }, b.icon)))),
      h("span", { class: "pr-pts" }, int(p.stats.points), h("small", {}, " pts")));
  }

  function taskPct(t) {
    const expected = Number(t.expected_steps) || Math.sqrt(Math.PI * Number(t.q) / 2);
    return { expected, pct: (100 * Number(t.steps_estimate ?? t.steps_total)) / expected };
  }
  function isEc(t) { return (t.kind || "safe-prime") !== "safe-prime"; }
  function taskName(t) {
    return isEc(t) ? (t.display || t.kind) : `${t.bits}-bit group`;
  }
  function contributorsLine(t, top = 3) {
    const list = (t.contributors || []).slice(0, top).map((c) => `${c.contributor} (${int(c.points)})`).join(", ");
    const others = (t.contributors_count || 0) - Math.min(top, (t.contributors || []).length);
    return list ? `${list}${others > 0 ? ` and ${int(others)} other${others === 1 ? "" : "s"}` : ""}` : "no points yet";
  }
  function taskRow(t) {
    const { expected, pct } = taskPct(t);
    return h("a", { class: `task ${t.status}`, href: `#/rho/t${t.id}` },
      h("div", {}, h("b", {}, taskName(t)), h("span", { class: "muted" }, ` · task #${t.id}`)),
      badge(t.status),
      h("div", { class: "bar", title: `${pctText(pct)} of the expected √(πq/2) steps, estimated from verified points` }, h("span", { style: `width:${Math.min(100, pct).toFixed(1)}%` })),
      h("div", { class: "meta" }, `${pctText(pct)} of expected work · ${int(t.points_count)} verified points (≈${int(t.steps_estimate)} of ~${int(expected)} steps) · ${int(t.contributors_count || 0)} contributors: ${contributorsLine(t)}`,
        t.solution ? ` · x = ${t.solution}` : ""));
  }
  const PAGE = 10;
  async function renderTaskHistory() {
    const offset = state.taskOffset || 0;
    let page;
    try { page = await getJSON(`/api/rho/tasks/page?status=solved&limit=${PAGE}&offset=${offset}`); } catch { return; }
    $("task-history-count").textContent = page.total ? `${int(page.total)} solved` : "";
    const tbody = $("task-history").tBodies[0];
    if (!page.tasks.length) empty(tbody, 7, "No puzzle solved yet.");
    else tbody.replaceChildren(...page.tasks.map((t) => h("tr", { class: "clickable", onclick: () => { location.hash = `#/rho/t${t.id}`; } },
      h("td", { class: "id" }, `#${t.id}`), h("td", { class: "num" }, taskName(t)), h("td", {}, time(t.solved_at)), h("td", {}, t.contributors.find((c) => c.worker === t.solved_by)?.contributor || t.solved_by || "—"),
      h("td", { class: "num" }, int(t.contributors_count)), h("td", { class: "num" }, int(t.points_count)), h("td", { class: "num" }, pctText(taskPct(t).pct)))));
    pager($("task-pager"), page.total, offset, PAGE, (next) => { state.taskOffset = next; renderTaskHistory(); });
  }
  function pager(node, total, offset, size, go) {
    if (total <= size) { node.replaceChildren(); return; }
    node.replaceChildren(
      h("button", { type: "button", class: "chip", disabled: offset === 0 ? "" : null, onclick: () => go(Math.max(0, offset - size)) }, "← Newer"),
      h("span", { class: "muted small" }, `${int(offset + 1)}–${int(Math.min(total, offset + size))} of ${int(total)}`),
      h("button", { type: "button", class: "chip", disabled: offset + size >= total ? "" : null, onclick: () => go(offset + size) }, "Older →"));
  }
  async function showTask(id, offset = 0) {
    const t = await getJSON(`/api/rho/tasks/${encodeURIComponent(id)}?limit=25&offset=${offset}`);
    if (isEc(t) && !state.curves) { try { state.curves = (await getJSON("/api/curves")).curves; } catch { state.curves = []; } }
    const cv = (state.curves || []).find((c) => c.key === t.kind);
    const eqLatex = cv ? (cv.a === 0
      ? `y^2 = x^3 + ${cv.b.length <= 4 ? parseInt(cv.b, 16) : "b"}`
      : `y^2 = x^3 ${cv.a < 0 ? "- " + -cv.a : "+ " + cv.a}x + b`) + String.raw`,\qquad \text{over } \mathbb{F}_p` : null;
    const { expected, pct } = taskPct(t);
    const tableBox = h("div", {});
    tableBox.replaceChildren(h("div", { class: "table-wrap" }, h("table", { class: "table compact" },
      h("thead", {}, h("tr", {}, h("th", { class: "num" }, "#"), h("th", {}, "Contributor"), h("th", {}, "Worker"), h("th", { class: "num" }, "Verified points"), h("th", { class: "num" }, "Share"))),
      h("tbody", {}, ...(t.contributors.length ? t.contributors.map((c, i) => h("tr", {}, h("td", { class: "num" }, offset + i + 1), h("td", {}, h("a", { class: "link", href: `#/leaderboard/${encodeURIComponent(c.contributor)}` }, c.contributor)),
        h("td", { class: "sub" }, c.worker, c.worker === t.solved_by ? " ✦ final point" : ""), h("td", { class: "num" }, int(c.points)), h("td", { class: "num" }, t.points_count ? `${(100 * c.points / t.points_count).toFixed(1)}%` : "—"))) : [h("tr", {}, h("td", { colspan: "5", class: "muted" }, "No points yet."))])))),
      h("div", { class: "pager", id: "drawer-pager" }));
    openDrawer(`Task #${t.id} · ${t.status}`, isEc(t) ? `${t.display || t.kind} real-parameter walk (self-generated challenge)` : `${t.bits}-bit shared puzzle`, [
      t.status === "solved" ? h("div", { class: "callout ok" }, isEc(t) ? `Solved: x = ${t.solution}, checked by the coordinator (x·G = h on ${t.display || t.kind}). Final point from ${t.solved_by}.` : `Solved: x = ${t.solution}, checked by the coordinator (g^x = h mod p). Final point from ${t.solved_by}.`)
        : isEc(t) ? h("div", { class: "callout info" }, `Open. A full solve of ${t.display || t.kind} is ~2^${Math.log2(expected).toFixed(1)} group operations — out of reach by design, and this challenge is self-generated (no real key). The bar measures pooled walking: verified distinguished points, i.e. the network's throughput and walk quality, never progress toward a break.`)
        : h("div", { class: "callout info" }, `Open. ${pctText(pct)} of the expected work is done (estimated from verified points). Solving is random, so it can finish well before or after 100%.`),
      section("Progress", h("div", { class: "bar" }, h("span", { style: `width:${Math.min(100, pct).toFixed(1)}%` })),
        facts([["Verified points", int(t.points_count)], ["Estimated steps", `≈${int(t.steps_estimate)}`], ["Expected steps", `~${int(expected)}`], ["Reported steps", int(t.steps_total)],
          ["Contributors", int(t.contributors_count)], ["Distinguished", `1 in 2^${t.theta_bits}`]])),
      section(`Contributors (${int(t.contributors_count)})`, tableBox),
      isEc(t)
        ? section("Curve", mathBlock(eqLatex), cv ? facts([
            ["field prime p", cv.p],
            ...(cv.a !== 0 ? [["b", cv.b]] : []),
            ["group order n", cv.n],
            ["generator G", `(${cv.gx}, ${cv.gy})`],
            ["expected full-solve work", `~2^${cv.expected_steps_log2} group operations`],
            ["h (encoded 2x + parity)", t.h],
          ]) : facts([["curve", t.display || t.kind], ["h (encoded)", t.h], ["q = group order", t.q]]))
        : section("Instance", facts([["p", t.p], ["g", t.g], ["h", t.h], ["q = (p−1)/2", t.q]])),
    ]);
    pager($("drawer-pager"), t.contributors_count, offset, 25, (next) => showTask(id, next));
  }

  // conjectures --------------------------------------------------------------
  function conjectureEvidence(c) {
    if (c.status === "falsified" && c.counterexample) return `n = ${c.counterexample.n}: value ${c.counterexample.lhs} vs claimed ${c.counterexample.rhs}`;
    if (c.status === "proved") return `Lean · ${(c.axioms || []).some((a) => a.includes("native_decide")) ? "native_decide" : "kernel-checked"}`;
    return c.server_note || "";
  }
  function renderConjectures() {
    const data = state.conjectures || state.dash.conjectures || { conjectures: [] };
    const items = data.conjectures || [];
    const options = ["all", "proved", "falsified", "survived", "open", "invalid"];
    chips($("conj-filters"), "conj", options, countBy(items), renderConjectures);
    const q = state.search.trim().toLowerCase();
    const rows = items.filter((c) => (state.filters.conj === "all" || c.status === state.filters.conj)
      && (!q || `${c.title} ${c.statement}`.toLowerCase().includes(q)));
    const tbody = $("conj-table").tBodies[0];
    if (!rows.length) return empty(tbody, 6, items.length ? "No conjectures match." : "No conjectures yet. Start a worker with --mode conjecture.");
    tbody.replaceChildren(...rows.map((c) => h("tr", { class: "clickable", onclick: () => { location.hash = `#/conjectures/${c.id}`; } },
      h("td", { class: "id" }, `#${c.id}`), h("td", {}, badge(c.status, c.server_note, c.status === "proved" && c.proof_scope === "general" ? "proved · general" : null)),
      h("td", {}, h("div", { class: "title" }, c.title), c.statement ? h("div", { class: "sub" }, c.statement.length > 180 ? c.statement.slice(0, 180) + "…" : c.statement) : null),
      h("td", { class: "sub" }, conjectureEvidence(c)), h("td", {}, c.contributor), h("td", {}, time(c.created_at)))));
    const notes = state.dash.research_notes || [];
    $("notes-count").textContent = `${notes.length}`;
    $("notes").replaceChildren(...(notes.length ? notes.map((n) => h("div", { class: "note", onclick: () => showNote(n) },
      h("div", { class: "title" }, n.title), h("div", { class: "sub muted" }, `${n.topic} · ${n.contributor} · ${n.model} · `, time(n.created_at)))) : [h("p", { class: "muted" }, "No notes.")]));
  }

  // rho -------------------------------------------------------------------------
  function renderRho() {
    const rho = state.dash.rho || { experiments: [], tasks: [] };
    $("rho-min").textContent = fixed(rho.min_ratio, 2);
    const champ = rhoChampion();
    const card = $("rho-champion");
    if (champ) {
      const v = champ.verification || {};
      card.replaceChildren(
        h("p", { class: "kicker" }, `Current champion · #${champ.id}`), h("h2", {}, champ.description),
        h("div", { class: "facts" },
          h("div", {}, h("b", {}, champ.ops_ratio ? `${fixed(champ.ops_ratio, 3)}×` : "—"), "fewer ops than parent"),
          h("div", {}, h("b", {}, champ.ci_low ? `${fixed(champ.ci_low, 2)}–${fixed(champ.ci_high, 2)}` : "—"), "95% CI"),
          h("div", {}, h("b", {}, v.candidate ? int(v.candidate.mean_ops) : "—"), "mean group ops (hidden)"),
          h("div", {}, h("b", {}, champ.contributor), "author")));
      card.onclick = () => { location.hash = `#/rho/${champ.id}`; };
    }
    const curveChamps = rho.curve_campaigns || [];
    const champIds = new Set([rho.champion_id, ...curveChamps.map((c) => c.champion_id)]);
    $("rho-curve-champions").replaceChildren(...curveChamps.map((c) =>
      h("a", { class: "champion mini", href: `#/rho/${c.champion_id}` },
        h("p", { class: "kicker" }, `${c.kind} champion · #${c.champion_id}`),
        h("h2", {}, c.description),
        h("div", { class: "facts" },
          h("div", {}, h("b", {}, c.ops_ratio ? `${fixed(c.ops_ratio, 3)}×` : "—"), "ops per step vs parent"),
          h("div", {}, h("b", {}, c.ci_low ? `${fixed(c.ci_low, 2)}–${fixed(c.ci_high, 2)}` : "—"), "95% CI")))));
    const open = rho.tasks.filter((t) => t.status === "open");
    $("rho-tasks").replaceChildren(...(open.length ? open.map(taskRow) : [h("p", { class: "muted" }, "No open puzzle right now. The coordinator opens the next one after a solve (or an admin creates one with POST /api/rho/tasks).")]));
    renderTaskHistory();
    const items = rho.experiments || [];
    chips($("rho-filters"), "rho", ["all", "accepted", "rejected", "pending", "superseded", "crashed", "baseline"], countBy(items), renderRho);
    const rows = items.filter((e) => state.filters.rho === "all" || e.status === state.filters.rho);
    const tbody = $("rho-table").tBodies[0];
    if (!rows.length) return empty(tbody, 7, "No experiments match.");
    tbody.replaceChildren(...rows.map((e) => {
      const v = e.verification || {};
      const suite = e.kind && e.kind !== "safe-prime" ? e.kind : "safe-prime";
      return h("tr", { class: "clickable", onclick: () => { location.hash = `#/rho/${e.id}`; } },
        h("td", { class: "id" }, `#${e.id}${champIds.has(e.id) ? " ★" : ""}`), h("td", {}, badge(e.status, e.reason)),
        h("td", {}, h("div", { class: "title" }, e.description),
          h("div", { class: "sub" }, suite, e.reason ? ` · ${e.reason}` : "")),
        h("td", { class: `num ${num(e.ci_low) > 1 ? "good" : ""}` }, e.ops_ratio ? `${fixed(e.ops_ratio, 3)}×` : "—"),
        h("td", { class: "sub" }, e.ci_low ? `${fixed(e.ci_low, 2)} – ${fixed(e.ci_high, 2)}` : "—"),
        h("td", { class: "num" }, v.candidate && v.candidate.mean_ops ? int(v.candidate.mean_ops) : (v.candidate && v.candidate.mean_ops_per_step ? `${fixed(v.candidate.mean_ops_per_step, 2)}/step` : "—")), h("td", {}, e.contributor));
    }));
  }

  // solver ----------------------------------------------------------------------
  function renderSolver() {
    const d = state.dash;
    $("solver-min").textContent = `${fixed(d.campaign.min_speedup, 2)}×`;
    const c = d.champion || {};
    const card = $("solver-champion");
    card.replaceChildren(h("p", { class: "kicker" }, `Current champion · #${c.id ?? "—"}`), h("h2", {}, c.description || "—"),
      h("div", { class: "facts" }, h("div", {}, h("b", {}, `${fixed(d.cumulative_speedup, 3)}×`), "cumulative speedup"),
        h("div", {}, h("b", {}, c.contributor || "—"), "author"), h("div", {}, h("b", {}, d.campaign.suite_id), "suite")));
    card.onclick = () => { if (c.id) location.hash = `#/solver/${c.id}`; };
    drawChart($("solver-chart"), d.timeline || []);
    const items = d.experiments || [];
    chips($("solver-filters"), "solver", ["all", "accepted", "rejected", "pending", "superseded", "invalid", "crashed", "baseline"], countBy(items), renderSolver);
    const rows = items.filter((e) => state.filters.solver === "all" || e.status === state.filters.solver);
    const tbody = $("solver-table").tBodies[0];
    if (!rows.length) return empty(tbody, 6, "No experiments match.");
    tbody.replaceChildren(...rows.map((e) => h("tr", { class: "clickable", onclick: () => { location.hash = `#/solver/${e.id}`; } },
      h("td", { class: "id" }, `#${e.id}`), h("td", {}, badge(e.status, e.reason)),
      h("td", {}, h("div", { class: "title" }, e.description), e.reason ? h("div", { class: "sub" }, e.reason) : null),
      h("td", { class: `num ${num(e.speedup) >= d.campaign.min_speedup && e.status === "accepted" ? "good" : ""}` }, e.status === "baseline" ? "1.000×" : num(e.speedup) ? `${fixed(e.speedup)}×` : "—"),
      h("td", {}, e.contributor), h("td", {}, time(e.created_at)))));
  }
  function drawChart(container, timeline) {
    const NS = "http://www.w3.org/2000/svg";
    const s = (tag, attrs) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); return n; };
    if (timeline.length < 2) { container.replaceChildren(h("p", { class: "muted" }, timeline.length ? "Only the baseline so far — accepted improvements will chart here." : "No data.")); return; }
    const W = 600, H = 160, P = 28;
    const ys = timeline.map((t) => Number(t.cumulative_speedup) || 1);
    const max = Math.max(...ys) * 1.05, min = Math.min(1, ...ys);
    const x = (i) => P + (i * (W - 2 * P)) / (timeline.length - 1);
    const y = (v) => H - P - ((v - min) * (H - 2 * P)) / (max - min || 1);
    const pts = ys.map((v, i) => `${x(i)},${y(v)}`);
    const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Cumulative speedup reaches ${ys.at(-1).toFixed(2)}×` });
    svg.append(s("line", { x1: P, x2: W - P, y1: H - P, y2: H - P, class: "axis" }),
      s("path", { d: `M${pts[0]} L${pts.join(" L")} L${x(ys.length - 1)},${H - P} L${x(0)},${H - P} Z`, class: "area" }),
      s("polyline", { points: pts.join(" "), class: "line" }));
    const label = s("text", { x: W - P, y: y(ys.at(-1)) - 8, "text-anchor": "end" }); label.textContent = `${ys.at(-1).toFixed(2)}×`;
    const base = s("text", { x: P, y: H - 8 }); base.textContent = "baseline";
    svg.append(label, base);
    container.replaceChildren(svg);
  }

  // proofs ------------------------------------------------------------------------
  async function recheckAllRefutations(button) {
    const out = $("refute-all-result");
    button.disabled = true;
    try {
      const list = (await getJSON("/api/conjectures?status=falsified&limit=500")).conjectures || [];
      let confirmed = 0, done = 0;
      const problems = [];
      const started = performance.now();
      for (const item of list) {
        const c = await getJSON(`/api/conjectures/${item.id}`);
        const r = await refuteCheck(c.spec || {}, c.counterexample || {});
        done++;
        if (r.ok && r.refuted && r.agrees) confirmed++; else problems.push(`#${c.id}: ${refuteVerdict(r, (c.spec || {}).relation)[1]}`);
        out.textContent = `Re-checking in your browser… ${done} / ${list.length}`;
      }
      out.className = `small ${problems.length ? "bad-text" : "ok-text"}`;
      out.textContent = `${confirmed} / ${list.length} refutations confirmed by your browser in ${((performance.now() - started) / 1000).toFixed(1)} s` + (problems.length ? ` · ${problems.join(" · ")}` : "");
    } catch (error) {
      out.textContent = `Could not finish: ${error.message}`;
    } finally {
      button.disabled = false;
    }
  }

  function renderProofs() {
    const lean = state.lean;
    const tbody = $("proof-table").tBodies[0];
    if (!lean || lean.available === false) {
      $("proof-stats").replaceChildren();
      empty(tbody, 5, "Proof status not available. Run scripts/lean_status.py on the coordinator.");
    } else {
      $("proofs-paper").textContent = `Machine-checked in Lean 4 + Mathlib. Reference: ${lean.paper}. Last checked ${new Date(lean.checked_at).toLocaleString()}.`;
      const clean = (lean.theorems || []).filter((t) => t.axioms && t.axioms.every((a) => ["propext", "Classical.choice", "Quot.sound"].includes(a)));
      $("proof-stats").replaceChildren(
        stat("Build", lean.build_ok ? "passing" : "failing", (lean.build_tail || []).join(" ")),
        stat("Theorems", `${clean.length} / ${(lean.theorems || []).length}`, "use only the standard axioms"),
        stat("No placeholders", lean.forbidden_words_clean ? "yes" : "no", "no admitted goals, no custom axioms"),
        stat("Hypotheses", int((lean.hypotheses || []).length), "premises of the complexity bound only"),
        lean.replay ? stat("Independent replay", lean.replay.ok ? "passing" : "failing", `leanchecker re-checked ${lean.replay.modules.length} modules`) : null,
        stat("Proofs re-checked", "…", "nightly: Lean, then leanchecker"));
      getProofChecks().then((pc) => {
        const tile = $("proof-stats").lastElementChild;
        tile.replaceWith(stat("Proofs re-checked", pc.checked_at ? `${pc.passed} / ${pc.total}` : "not yet", pc.checked_at ? `nightly: Lean, then leanchecker · ${ago(pc.checked_at)}` : "nightly: Lean, then leanchecker"));
      }).catch(() => {});
      const KIND = { proved: ["proved", "ok"], conditional: ["conditional", "warn"], certificate: ["certificate", "accent"] };
      tbody.replaceChildren(...lean.theorems.map((t) => h("tr", {},
        h("td", {}, h("div", { class: "title" }, t.title), h("code", { class: "sub" }, t.name)),
        h("td", {}, h("span", { class: `badge b-${KIND[t.kind][1]}` }, KIND[t.kind][0])),
        h("td", { class: "sub" }, t.statement), h("td", { class: "sub" }, t.reference),
        h("td", { class: "axioms" }, t.axioms ? t.axioms.join(", ") : "not checked"))));
      $("hypotheses").replaceChildren(...(lean.hypotheses || []).map((x) => h("li", {}, h("code", {}, x.name), ` — ${x.statement} (${x.status})`)));
    }
    const proved = ((state.conjectures || state.dash.conjectures || {}).conjectures || []).filter((c) => c.status === "proved");
    $("proved-conjectures").replaceChildren(...(proved.length ? proved.map((c) => h("li", {}, h("a", { class: "link", href: `#/conjectures/${c.id}` }, `#${c.id} ${c.title}`), h("span", { class: "muted small" }, ` · ${c.contributor}`))) : [h("li", { class: "muted" }, "None yet.")]));
  }

  // people ------------------------------------------------------------------------
  function renderPeople() {
    const d = state.dash;
    const c = state.community || { people: [], models: [], badge_catalog: [] };
    const mine = me();
    const CARDS = 64; // 8 x 8 per page
    const cardOffset = Math.min(state.peopleOffset || 0, Math.max(0, Math.floor((c.people.length - 1) / CARDS) * CARDS));
    const live = c.people.filter((p) => p.live).length;
    $("people-live").textContent = c.people.length ? `${int(live)} live now · ${int(c.people.length)} contributors` : "";
    $("people-cards").replaceChildren(...(c.people.length ? c.people.slice(cardOffset, cardOffset + CARDS).map((p) => {
      const isMe = mine && mine.person === p;
      const model = p.headline_model;
      const earned = p.badges.filter((b) => b.earned);
      return h("a", { class: `person-card${isMe ? " me" : ""}${p.rank <= 3 ? ` top top-${p.rank}` : ""}`, href: `#/leaderboard/${encodeURIComponent(p.handle)}`,
        title: `${p.handle} · rank ${p.rank} · ${int(p.stats.points)} points` },
        h("div", { class: "pc-top" }, h("span", { class: "pc-rank" }, `#${p.rank}`), presenceDot(p)),
        avatar(p.handle),
        h("div", { class: "pc-name" }, p.handle, isMe ? h("span", { class: "you-tag" }, "you") : null),
        h("div", { class: "pc-pts" }, h("b", {}, int(p.stats.points)), " pts"),
        h("div", { class: "pc-model" }, model ? h("span", { class: `size-pill s-${model.size.key}` }, model.human ? "Human" : model.size.label) : h("span", { class: "size-pill s-unknown" }, "CPU"),
          model && !model.human ? h("span", { class: "pc-mname" }, model.display_name || model.name) : null),
        speedTag(p.speed),
        h("div", { class: "pc-badges" }, ...earned.slice(0, 5).map((b) => h("span", { class: `bdg-i${b.tier ? ` t-${b.tier}` : ""}`, title: b.label }, b.icon)),
          earned.length > 5 ? h("span", { class: "muted small" }, `+${earned.length - 5}`) : null));
    }) : [h("p", { class: "muted" }, "No contributors yet.")]));
    pager($("people-pager"), c.people.length, cardOffset, CARDS, (next) => { state.peopleOffset = next; renderPeople(); });

    const tbody = $("model-table").tBodies[0];
    if (!c.models.length) empty(tbody, 11, "No model has contributed yet.");
    else tbody.replaceChildren(...c.models.map((m) => h("tr", {},
      h("td", {}, h("div", { class: "title" }, m.human ? "Human (browser form)" : m.name), h("div", { class: "sub" }, m.family)),
      h("td", {}, h("span", { class: `size-pill s-${m.size.key}` }, m.size.label), m.params ? h("div", { class: "sub" }, `${fixed(m.params, m.params % 1 ? 1 : 0)}B${m.active ? `, ${fixed(m.active, 0)}B active` : ""}${m.params_source ? ` · ${m.params_source === "endpoint" ? "from endpoint" : m.params_source === "declared" ? "declared" : "from name"}` : ""}`) : (m.human ? null : h("div", { class: "sub" }, "endpoint doesn't report it"))),
      h("td", {}, m.human ? "—" : h("div", {}, m.runs_on || h("span", { class: "muted" }, "not reported"), m.tokens_per_s ? h("div", { class: "sub" }, `${tps(m.tokens_per_s)} tokens/s measured`) : null)),
      h("td", {}, h("div", { class: "avatars" }, ...m.contributors.map((handle) => h("a", { href: `#/leaderboard/${encodeURIComponent(handle)}`, title: handle }, avatar(handle, "xs"))))),
      h("td", { class: "num" }, int(m.conjectures)), h("td", { class: "num" }, int(m.proved)), h("td", { class: "num" }, int(m.falsified)),
      h("td", { class: "num" }, m.settle_rate === null ? "—" : `${Math.round(100 * m.settle_rate)}%`),
      h("td", { class: "num" }, int(m.rho)), h("td", { class: "num" }, int(m.rho_accepted)), h("td", { class: "num" }, h("b", {}, int(m.score))))));

    const specials = [["♛", "Rho champion", "Author of the current best rho algorithm"], ["⚑", "Pioneer", "One of the first three contributors"],
      ["◎", "Browser volunteer", "Contributed straight from a browser tab"], ["✎", "Human insight", "Posed a conjecture by hand that Lean proved"],
      ["★", "Small but mighty", "Proved a conjecture with a model under 16B parameters"], ["◈", "Polyglot", "Used three or more model families"],
      ["▣", "GPU powered", "Runs a worker on a machine with a dedicated GPU"], ["▯", "Pocket researcher", "Contributed from a phone or tablet"]];
    $("badge-catalog").replaceChildren(
      ...c.badge_catalog.map((b) => h("div", { class: "cat-row" }, h("span", { class: "bdg-i big" }, b.icon), h("div", {}, h("b", {}, b.label), h("div", { class: "muted small" }, b.description),
        h("div", { class: "tiers small" }, h("span", { class: "t-bronze" }, `Bronze ${int(b.thresholds[0])}`), h("span", { class: "t-silver" }, `Silver ${int(b.thresholds[1])}`), h("span", { class: "t-gold" }, `Gold ${int(b.thresholds[2])}`))))),
      ...specials.map(([icon, label, text]) => h("div", { class: "cat-row" }, h("span", { class: "bdg-i big special" }, icon), h("div", {}, h("b", {}, label), h("div", { class: "muted small" }, text)))));

    const workers = d.workers || [];
    $("worker-count").textContent = `${workers.filter((w) => w.status === "online").length} online of ${workers.length}`;
    const wt = $("worker-table").tBodies[0];
    if (!workers.length) empty(wt, 5, "No workers registered.");
    else wt.replaceChildren(...workers.map((w) => h("tr", {}, h("td", { class: "title" }, w.name), h("td", {}, w.contributor),
      h("td", { class: "sub" }, (w.capabilities && (w.capabilities.mode || w.capabilities.suite)) || "—"), h("td", {}, badge(w.status)), h("td", {}, time(w.last_seen)))));
  }

  function presenceDot(p, withText = false) {
    const label = p.live ? `Live now via ${p.via}` : p.last_seen ? `Offline · last active ${ago(p.last_seen)}` : "Offline";
    return h("span", { class: `presence${p.live ? " live" : ""}`, title: label, "aria-label": label },
      h("span", { class: "presence-dot" }), withText ? h("span", {}, p.live ? `Live · ${p.via}` : p.last_seen ? `Last active ${ago(p.last_seen)}` : "Offline") : (p.live ? h("span", {}, "Live") : null));
  }
  function speedTag(s, long = false) {
    if (!s) return h("div", { class: "pc-speed none", title: "No model throughput reported" }, "— tok/s");
    const when = s.measured_at ? `measured ${ago(s.measured_at)}` : "startup benchmark";
    return h("div", { class: `pc-speed${s.live ? " live" : ""}`, title: `${tps(s.tokens_per_s)} tokens/s${s.model ? ` · ${s.model}` : ""} · ${when}` },
      "⚡ ", h("b", {}, tps(s.tokens_per_s)), " tok/s", long ? h("span", { class: "muted" }, ` · ${s.live ? "live" : when}`) : null);
  }

  function showProfile(p) {
    const t = p.breakdown || {};
    openDrawer(`Rank ${p.rank} · ${int(p.stats.points)} points`, p.handle, [
      h("div", { class: "profile-head" }, avatar(p.handle, "lg"), h("div", {}, presenceDot(p, true), p.speed ? speedTag(p.speed, true) : null, h("div", { class: "muted small" }, "Joined ", time(p.joined)), h("div", { class: "badge-row" }, ...p.badges.filter((b) => b.earned).map(badgePill)))),
      section("Hardware", p.devices && p.devices.length ? h("div", { class: "pc-models" }, ...p.devices.map(deviceChip))
        : h("p", { class: "muted" }, "No hardware reported.")),
      section("Models", p.models.length ? h("div", { class: "table-wrap" }, h("table", { class: "table compact" },
        h("thead", {}, h("tr", {}, h("th", {}, "Model"), h("th", { class: "num" }, "Conjectures"), h("th", { class: "num" }, "Proved"), h("th", { class: "num" }, "Refuted"), h("th", { class: "num" }, "Rho ideas"), h("th", { class: "num" }, "Accepted"))),
        h("tbody", {}, ...p.models.map((m) => h("tr", {}, h("td", {}, modelChip(m)), h("td", { class: "num" }, int(m.conjectures)), h("td", { class: "num" }, int(m.proved)), h("td", { class: "num" }, int(m.falsified)), h("td", { class: "num" }, int(m.rho)), h("td", { class: "num" }, int(m.rho_accepted)))))))
        : h("p", { class: "muted" }, "Contributes compute only (no language model).")),
      section("Badges", h("div", { class: "badge-progress" }, ...p.badges.map((b) => h("div", { class: `bp${b.earned ? "" : " locked"}` },
        h("span", { class: `bdg-i big t-${b.tier || "none"}` }, b.icon),
        h("div", {}, h("b", {}, b.label), b.tier ? h("span", { class: `tier t-${b.tier}` }, b.tier) : null, h("div", { class: "muted small" }, b.description),
          b.tier === "special" ? null : h("div", { class: "bp-bar" }, h("div", { class: "bar" }, h("span", { style: `width:${(100 * Math.min(1, b.progress)).toFixed(1)}%` })),
            h("span", { class: "small muted" }, b.next ? `${int(b.value)} / ${int(b.next)} for ${["bronze", "silver", "gold"][["bronze", "silver", "gold"].indexOf(b.tier) + 1] || "bronze"}` : `${int(b.value)}, top tier`))))))),
      section("Contributions", facts([["Conjectures proved", int(p.stats.proved)], ["Conjectures refuted", int(p.stats.falsified)], ["Rho ideas accepted", int(t.rho_accepted || 0)],
        ["Rho ideas verified", int(t.rho_verified || 0)], ["Verification runs", int(p.stats.reviews)], ["Distinguished points", int(p.stats.dp_points)], ["Puzzles solved", int(p.stats.dp_collisions)]])),
      h("p", {}, h("a", { class: "link", href: `#/conjectures?status=all` }, "Browse conjectures →")),
    ]);
  }

  // admin ------------------------------------------------------------------------
  const ADMIN_KEY = "dlog.admin.key";
  const adminKey = () => sessionStorage.getItem(ADMIN_KEY);
  async function adminApi(method, path, body) {
    const response = await fetch(path, { method, headers: { "X-Admin-Key": adminKey() || "", ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
    const data = await response.json().catch(() => ({}));
    if (response.status === 403 || response.status === 429) {
      sessionStorage.removeItem(ADMIN_KEY);
      state.admin = null;
      throw new Error(typeof data.detail === "string" ? data.detail : "not signed in");
    }
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `HTTP ${response.status}`);
    return data;
  }
  async function loadAdmin() {
    if (!adminKey()) { state.admin = null; return; }
    try {
      const [overview, people, traffic] = await Promise.all([adminApi("GET", "/api/admin/overview"), adminApi("GET", "/api/admin/contributors"),
        adminApi("GET", `/api/admin/analytics?days=${state.trafficDays || 30}`).catch(() => null)]);
      state.admin = { overview, people, traffic };
    } catch (error) {
      $("admin-login-error").textContent = error.message;
    }
  }
  // A button whose label changes keeps one size: every label sits in the same grid cell and only
  // the current one is visible, so the button is always as wide as its longest label.
  function setLabel(button, labels, active) {
    if (button.dataset.labels !== labels.join("\u0001")) {
      button.dataset.labels = labels.join("\u0001");
      button.classList.add("fixed-label");
      button.replaceChildren(...labels.map((text) => h("span", { class: "lbl" }, text)));
    }
    labels.forEach((text, i) => button.children[i].classList.toggle("on", text === active));
  }
  function confirmButton(label, action, danger = true) {
    const button = h("button", { type: "button", class: `chip${danger ? " danger" : ""}` });
    const labels = [label, `Confirm ${label.toLowerCase()}?`];
    setLabel(button, labels, label);
    let armed = false;
    button.addEventListener("click", async () => {
      if (!armed) { armed = true; setLabel(button, labels, labels[1]); setTimeout(() => { armed = false; setLabel(button, labels, label); }, 4000); return; }
      button.disabled = true;
      try { await action(); toast(`${label}: done`); } catch (error) { toast(error.message); }
      await loadAdmin(); renderAdmin();
    });
    return button;
  }
  // admin traffic dashboard ---------------------------------------------------------------------
  const regionNames = (() => { try { return new Intl.DisplayNames(["en"], { type: "region" }); } catch { return null; } })();
  function countryLabel(code) {
    if (code === "??" || code === "XX") return ["🌐", "Unknown"];
    if (code === "T1") return ["🧅", "Tor"];
    const flag = /^[A-Z]{2}$/.test(code) ? String.fromCodePoint(...[...code].map((ch) => 0x1f1a5 + ch.charCodeAt(0))) : "🏳";
    let name = code;
    try { name = (regionNames && regionNames.of(code)) || code; } catch { /* unknown code */ }
    return [flag, name];
  }
  function delta(now, before) {
    if (!before) return now ? "first visitors today" : "no visits yet";
    const d = Math.round((100 * (now - before)) / before);
    return `${d >= 0 ? "▲" : "▼"} ${Math.abs(d)}% vs yesterday`;
  }
  function renderTraffic(t) {
    const panel = $("admin-traffic");
    panel.hidden = !t;
    if (!t) return;
    for (const b of panel.querySelectorAll("[data-days]")) b.setAttribute("aria-pressed", String(Number(b.dataset.days) === t.days));
    const k = t.kpis;
    $("traffic-note").textContent = t.note;
    $("traffic-kpis").replaceChildren(
      stat("Visitors today", int(k.visitors_today), delta(k.visitors_today, k.visitors_yesterday)),
      stat("Page views today", int(k.views_today), delta(k.views_today, k.views_yesterday)),
      stat("Visitors, 7 days", int(k.visitors_7d), `${int(k.visitors_period)} in ${t.days} days`),
      stat("Countries", int(k.countries), `in ${t.days} days`),
      stat("AI over MCP today", int(k.mcp_today), `calls · ${int(k.api_today)} API calls`),
      stat("New contributors", int(k.signups_period), `in ${t.days} days`));
    // daily line chart: one axis (counts), two series
    const svg = $("traffic-daily"), W = 640, H = 200, P = { l: 34, r: 8, t: 10, b: 6 };
    const days = t.daily, n = days.length;
    const max = Math.max(4, ...days.map((d) => Math.max(d.visitors, d.views)));
    const top = (() => { const step = 10 ** Math.floor(Math.log10(max)); return Math.ceil(max / step) * step; })();
    const X = (i) => P.l + (n === 1 ? (W - P.l - P.r) / 2 : (i * (W - P.l - P.r)) / (n - 1));
    const Y = (v) => P.t + (1 - v / top) * (H - P.t - P.b);
    const el = (tag, attrs, text) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [a, v] of Object.entries(attrs)) e.setAttribute(a, v); if (text !== undefined) e.textContent = text; return e; };
    const parts = [];
    for (const v of [0, top / 2, top]) {
      parts.push(el("line", { class: "tgrid", x1: P.l, x2: W - P.r, y1: Y(v), y2: Y(v) }));
      parts.push(el("text", { class: "tylabel", x: P.l - 6, y: Y(v) + 4 }, int(v)));
    }
    const path = (key) => days.map((d, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(d[key]).toFixed(1)}`).join(" ");
    parts.push(el("path", { class: "tarea", d: `${path("visitors")} L${X(n - 1)},${Y(0)} L${X(0)},${Y(0)} Z` }));
    parts.push(el("path", { class: "tline s2", d: path("views") }));
    parts.push(el("path", { class: "tline s1", d: path("visitors") }));
    const cursor = el("line", { class: "tcursor", x1: 0, x2: 0, y1: P.t, y2: H - P.b, visibility: "hidden" });
    parts.push(cursor);
    const slot = (W - P.l - P.r) / Math.max(1, n - 1);
    days.forEach((d, i) => {
      const hit = el("rect", { class: "thit", x: X(i) - slot / 2, y: 0, width: slot, height: H });
      hit.addEventListener("mouseenter", () => {
        cursor.setAttribute("x1", X(i)); cursor.setAttribute("x2", X(i)); cursor.setAttribute("visibility", "visible");
        const tip = $("traffic-tip");
        tip.hidden = false;
        tip.replaceChildren(h("b", {}, new Date(`${d.day}T00:00:00Z`).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" })),
          h("div", {}, h("span", { class: "sw s1" }), ` ${int(d.visitors)} visitors`), h("div", {}, h("span", { class: "sw s2" }), ` ${int(d.views)} page views`),
          h("div", { class: "muted" }, `${int(d.mcp)} MCP · ${int(d.api)} API · ${int(d.signups)} sign-ups`));
        tip.style.left = `${(X(i) / W) * 100}%`;
      });
      hit.addEventListener("mouseleave", () => { cursor.setAttribute("visibility", "hidden"); $("traffic-tip").hidden = true; });
      parts.push(hit);
    });
    svg.replaceChildren(...parts);
    const fmtDay = (s) => new Date(`${s}T00:00:00Z`).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
    $("traffic-xaxis").replaceChildren(...[0, Math.floor((n - 1) / 2), n - 1].map((i) => h("span", {}, fmtDay(days[i].day))));
    // hours
    const hmax = Math.max(1, ...t.hourly);
    $("traffic-hours").replaceChildren(...t.hourly.map((v, hr) => h("div", { class: `thour${hr === t.hour_now ? " now" : ""}${hr > t.hour_now ? " future" : ""}`, title: `${String(hr).padStart(2, "0")}:00 UTC · ${int(v)} requests` },
      h("span", { style: `height:${v ? Math.max(4, (100 * v) / hmax) : 0}%` }))));
    // countries
    const cmax = Math.max(1, ...t.countries.map((c) => c.visitors));
    $("traffic-country-count").textContent = t.countries.length ? `top ${t.countries.length} · ${t.days} days` : "";
    $("traffic-countries").tBodies[0].replaceChildren(...(t.countries.length ? t.countries.map((c) => {
      const [flag, name] = countryLabel(c.country);
      return h("tr", {}, h("td", {}, h("div", { class: "tc-name" }, h("span", { class: "flag", "aria-hidden": "true" }, flag), h("span", {}, name)),
        h("div", { class: "tc-bar" }, h("span", { style: `width:${(100 * c.visitors) / cmax}%` }))),
        h("td", { class: "num" }, int(c.visitors)), h("td", { class: "num" }, int(c.views)), h("td", { class: "num" }, int(c.mcp)));
    }) : [h("tr", {}, h("td", { colspan: 4, class: "muted" }, "No visits recorded yet."))]));
    // devices
    const DEV = [["desktop", "Desktop", "s1"], ["mobile", "Mobile", "s2"], ["app", "Apps & AI clients", "s3"], ["bot", "Bots", "s6"]];
    const dtotal = DEV.reduce((s, [key]) => s + (t.devices[key] || 0), 0);
    $("traffic-devices").replaceChildren(...(dtotal ? DEV.filter(([key]) => t.devices[key]).map(([key, label, cls]) => h("div", { class: `tseg-part ${cls}`, style: `flex-grow:${t.devices[key]}`, title: `${label}: ${int(t.devices[key])}` })) : [h("div", { class: "tseg-empty" })]));
    $("traffic-devices-legend").replaceChildren(...DEV.map(([key, label, cls]) => h("li", {}, h("span", { class: `sw ${cls}` }), h("span", {}, label), h("b", {}, int(t.devices[key] || 0)),
      h("span", { class: "muted small" }, dtotal ? pctText((100 * (t.devices[key] || 0)) / dtotal) : ""))));
    const KIND = [["page", "Page loads"], ["api", "API calls"], ["mcp", "MCP calls"]];
    $("traffic-kinds").replaceChildren(...KIND.map(([key, label]) => h("div", {}, h("b", {}, int(t.kinds[key] || 0)), h("span", { class: "muted small" }, label))));
  }

  function renderAdmin() {
    const signedIn = Boolean(state.admin);
    $("admin-login").hidden = signedIn;
    $("admin-body").hidden = !signedIn;
    $("admin-signout").hidden = !signedIn;
    if (!signedIn) return;
    const { overview, people, traffic } = state.admin;
    renderTraffic(traffic);
    const sv = overview.server, c = overview.counts;
    $("admin-stats").replaceChildren(
      stat("Server load", sv.load ? sv.load.map((v) => fixed(v, 1)).join(" / ") : "—", `${sv.cpus} CPUs · up ${Math.round(sv.uptime_s / 3600)} h`),
      stat("Memory free", sv.mem_available_gb ? `${fixed(sv.mem_available_gb, 0)} GB` : "—", sv.mem_total_gb ? `of ${fixed(sv.mem_total_gb, 0)} GB` : ""),
      stat("Database", sv.db_mb !== undefined ? `${fixed(sv.db_mb, 1)} MB` : "—", sv.disk_free_gb !== undefined ? `${fixed(sv.disk_free_gb, 0)} GB disk free` : ""),
      stat("Contributors", int(c.contributors), `${int(c.banned)} banned · ${int(c.workers_active_24h)} workers active today`),
      stat("Content", int(c.conjectures), `conjectures · ${int(c.rho_experiments)} rho ideas · ${int(c.stored_points)} points stored`));
    const fields = $("admin-settings-fields");
    if (!fields.dataset.ready || state.adminSettingsStale) {
      fields.replaceChildren(...overview.settings.map((st) => st.type === "bool"
        ? h("label", { class: "choice inline setting" }, h("input", { type: "checkbox", name: st.key, checked: st.value ? true : null }), h("span", {}, h("b", {}, st.description)))
        : h("label", { class: "setting" }, h("b", {}, st.description), st.key === "announcement"
          ? h("textarea", { name: st.key, rows: "2", maxlength: "500", placeholder: "No announcement" }, st.value)
          : h("input", { name: st.key, type: st.type === "int" ? "number" : "text", value: st.value, min: st.type === "int" ? "0" : null }))));
      fields.dataset.ready = "1";
      state.adminSettingsStale = false;
    }
    const tasks = ((state.dash.rho || {}).tasks || []).filter((t) => t.status === "open");
    $("admin-tasks").replaceChildren(...(tasks.length ? tasks.map((t) => h("div", { class: "admin-row" }, h("span", {}, h("b", {}, `#${t.id} · ${taskName(t)}`), h("span", { class: "muted small" }, ` · ${int(t.points_count)} points from ${int(t.contributors_count || 0)} contributors`)),
      confirmButton("Delete", () => adminApi("DELETE", `/api/admin/tasks/${t.id}`)))) : [h("p", { class: "muted small" }, "No open puzzle.")]));
    $("admin-people-count").textContent = `${people.length} contributors`;
    const tbody = $("admin-people").tBodies[0];
    if (!people.length) empty(tbody, 6, "Nobody yet.");
    else tbody.replaceChildren(...people.map((p) => h("tr", {},
      h("td", {}, h("div", { class: "title" }, p.handle), h("div", { class: "sub" }, "joined ", time(p.joined))),
      h("td", { class: "num" }, int(p.points)), h("td", { class: "num" }, int(p.conjectures)),
      h("td", {}, ...p.workers.map((w) => h("div", { class: "admin-worker" }, h("span", { class: w.revoked ? "muted strike" : "" }, `${w.name}`), h("span", { class: "muted small" }, ` ${w.mode || ""}`),
        w.revoked ? h("span", { class: "badge b-neutral" }, "revoked") : confirmButton("Revoke", () => adminApi("POST", `/api/admin/workers/${encodeURIComponent(w.id)}/revoke`))))),
      h("td", {}, p.banned ? h("span", { class: "badge b-bad", title: p.ban_reason || "" }, "banned") : h("span", { class: "badge b-ok" }, "active")),
      h("td", { class: "admin-actions" },
        p.banned ? confirmButton("Unban", () => adminApi("POST", `/api/admin/contributors/${encodeURIComponent(p.handle)}/unban`), false)
          : confirmButton("Ban", () => adminApi("POST", `/api/admin/contributors/${encodeURIComponent(p.handle)}/ban`, { reason: "banned by admin" })),
        confirmButton("Erase", () => adminApi("DELETE", `/api/admin/contributors/${encodeURIComponent(p.handle)}`))))));
    const lt = $("admin-log").tBodies[0];
    if (!overview.log.length) empty(lt, 4, "No admin actions yet.");
    else lt.replaceChildren(...overview.log.map((e) => h("tr", {}, h("td", {}, time(e.at)), h("td", { class: "title" }, e.action),
      h("td", { class: "sub" }, Object.entries(e.detail || {}).map(([k, v]) => `${k}: ${v}`).join(" · ")), h("td", { class: "sub" }, e.ip))));
  }
  function initTraffic() {
    for (const b of document.querySelectorAll("#admin-traffic [data-days]")) b.addEventListener("click", async () => {
      state.trafficDays = Number(b.dataset.days);
      try { state.admin.traffic = await adminApi("GET", `/api/admin/analytics?days=${state.trafficDays}`); renderTraffic(state.admin.traffic); } catch (error) { toast(error.message); }
    });
  }
  function initAdmin() {
    initTraffic();
    $("admin-login").addEventListener("submit", async (event) => {
      event.preventDefault();
      sessionStorage.setItem(ADMIN_KEY, $("admin-key").value.trim());
      $("admin-key").value = "";
      $("admin-login-error").textContent = "";
      await loadAdmin();
      renderAdmin();
    });
    $("admin-signout").addEventListener("click", () => { sessionStorage.removeItem(ADMIN_KEY); state.admin = null; renderAdmin(); });
    $("admin-settings").addEventListener("submit", async (event) => {
      event.preventDefault();
      const changes = {};
      for (const st of state.admin.overview.settings) {
        const input = event.target.elements[st.key];
        changes[st.key] = st.type === "bool" ? input.checked : st.type === "int" ? Number(input.value) : input.value;
      }
      try { await adminApi("PUT", "/api/admin/settings", changes); toast("Settings saved"); state.adminSettingsStale = true; } catch (error) { toast(error.message); }
      await loadAdmin(); renderAdmin(); refresh();
    });
    $("admin-task-create").addEventListener("click", async () => {
      const kind = $("admin-task-kind").value;
      const body = kind === "safe-prime" ? { bits: Number($("admin-task-bits").value) } : { kind };
      try { const t = await adminApi("POST", "/api/rho/tasks", body); toast(`Opened ${taskName(t)} puzzle #${t.id}`); } catch (error) { toast(error.message); }
      await refresh(); await loadAdmin(); renderAdmin();
    });
    $("admin-task-kind").addEventListener("change", () => {
      $("admin-task-bits").disabled = $("admin-task-kind").value !== "safe-prime";
    });
    $("admin-conj-delete").addEventListener("click", async () => {
      const id = Number($("admin-conj-id").value);
      if (!id) return;
      try { await adminApi("DELETE", `/api/admin/conjectures/${id}`); toast(`Removed conjecture #${id}`); $("admin-conj-id").value = ""; } catch (error) { toast(error.message); }
      await loadAdmin(); renderAdmin(); refresh();
    });
  }

  // ------------------------------------------------------------------ drawer
  let lastFocus = null;
  function openDrawer(kicker, title, nodes) {
    $("drawer-kicker").textContent = kicker;
    $("drawer-title").textContent = title;
    $("drawer-body").replaceChildren(...nodes.filter(Boolean));
    if ($("drawer").hidden) lastFocus = document.activeElement;
    $("drawer").hidden = false;
    $("scrim").hidden = false;
    $("drawer-close").focus();
  }
  function closeDrawer(updateHash = true) {
    if ($("drawer").hidden) return;
    $("drawer").hidden = true;
    $("scrim").hidden = true;
    if (updateHash) { const { view } = route(); history.replaceState(null, "", view === "overview" ? "#/" : `#/${view}`); }
    if (lastFocus) lastFocus.focus();
  }
  const section = (title, ...content) => h("section", {}, h("h3", {}, title), ...content);
  const facts = (pairs) => h("dl", { class: "facts-grid" }, ...pairs.filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v))));
  const pre = (text) => h("pre", { class: "block" }, text);
  const copyButton = (text, label = "Copy") => h("button", { type: "button", class: "copy", style: "position:static", onclick: () => copy(text) }, label);

  async function openDetail(view, id) {
    openDrawer("Loading", `#${id}`, [h("p", { class: "muted" }, "Loading…")]);
    try {
      if (view === "conjectures" || view === "join") showConjecture(await getJSON(`/api/conjectures/${encodeURIComponent(id)}`));
      else if (view === "rho" && /^t\d+$/.test(id)) await showTask(id.slice(1));
      else if (view === "rho") showRho(await getJSON(`/api/rho/experiments/${encodeURIComponent(id)}`));
      else if (view === "solver") showSolver(await getJSON(`/api/experiments/${encodeURIComponent(id)}`));
      else if (view === "leaderboard") {
        if (!state.community) state.community = await getJSON("/api/community");
        const person = state.community.people.find((p) => p.handle === decodeURIComponent(id));
        if (person) showProfile(person); else throw new Error("no such contributor");
      }
      else closeDrawer(false);
    } catch (error) {
      openDrawer("Error", `#${id}`, [h("div", { class: "callout bad" }, `Could not load this record: ${error.message}`)]);
    }
  }

  // Independent re-check of refutations in this browser: static/refute-check.js is a separate
  // JavaScript implementation of the field and quantities, run in a Web Worker.
  let refuteWorker = null, refuteSeq = 0;
  const refutePending = new Map();
  function refuteCheck(spec, counterexample) {
    if (!refuteWorker) {
      refuteWorker = new Worker(asset("/static/refute-check.js"));
      refuteWorker.onmessage = (e) => { const done = refutePending.get(e.data.id); if (done) { refutePending.delete(e.data.id); done(e.data); } };
    }
    return new Promise((resolve) => { const id = ++refuteSeq; refutePending.set(id, resolve); refuteWorker.postMessage({ id, spec, counterexample }); });
  }
  function refuteVerdict(r, relation) {
    if (r.ok && r.refuted && r.agrees) return ["ok", `Confirmed by your browser: the value is ${r.lhs}, but the conjecture says ${relation} ${r.rhs}, so it is false, exactly as the coordinator found (${r.ms} ms).`];
    if (r.ok && r.refuted) return ["warn", `Your browser also finds the relation false, but with different numbers (value ${r.lhs}, claim ${r.rhs}). Worth a look.`];
    if (r.ok) return ["bad", `Your browser could NOT confirm this refutation: it computes value ${r.lhs} and claim ${r.rhs}, which satisfy the relation.`];
    return ["warn", r.unsupported ? `Not re-checked in the browser: ${r.reason}.` : `The browser re-check could not run: ${r.reason}`];
  }
  let proofChecks = null, proofChecksAt = 0;
  async function getProofChecks() {
    if (!proofChecks || Date.now() - proofChecksAt > 5 * 60 * 1000) { proofChecks = await getJSON("/api/proof-checks"); proofChecksAt = Date.now(); }
    return proofChecks;
  }

  function mathBlock(latex) {
    if (!latex || !window.katex) return null;
    const el = h("div", { class: "math-block" });
    try { window.katex.render(latex, el, { displayMode: true, throwOnError: true }); return el; }
    catch { return null; }
  }
  function showConjecture(c) {
    const spec = c.spec || {};
    const verdict = {
      proved: ["ok", c.proof_scope === "general"
        ? "Proved in Lean as ONE universally quantified statement (∀ n in the range) and re-checked by the coordinator."
        : "Proved in Lean and re-checked by the coordinator."],
      falsified: ["info", "Refuted: the coordinator re-evaluated the counterexample below."],
      survived: ["warn", "Survived every Python check; no Lean proof (yet)."],
      open: ["warn", "Not refuted, not proved."], invalid: ["bad", "Rejected: not a well-formed conjecture."],
    }[c.status] || ["warn", c.status];
    const cx = c.counterexample;
    const checked = (c.falsification && c.falsification.checked) || [];
    const browserBox = c.status === "falsified" && cx ? h("div", { class: "callout neutral" }, "Re-checking in your browser…") : null;
    if (browserBox) refuteCheck(spec, cx).then((r) => { const [tone, text] = refuteVerdict(r, spec.relation); browserBox.className = `callout ${tone}`; browserBox.textContent = text; });
    const proofBox = c.status === "proved" && c.proof_file ? h("ul", { class: "plain checks" },
      h("li", {}, (c.server_note || "").includes("leanchecker") ? "✓ At submission: compiled by Lean, then replayed by leanchecker." : "✓ At submission: compiled and checked by Lean."),
      h("li", { id: "proof-nightly" }, "Nightly re-check: loading…"),
      h("li", {}, "Check it yourself: download the .lean file below; the commands are at its top.")) : null;
    if (proofBox) getProofChecks().then((pc) => {
      const r = (pc.results || {})[String(c.id)], li = proofBox.querySelector("#proof-nightly");
      li.textContent = !r ? "Nightly re-check: not run yet for this proof."
        : r.ok ? `✓ Nightly re-check ${ago(pc.checked_at)}: Lean ${r.replayed ? "and leanchecker both" : ""} passed again (${r.seconds} s).`
          : `✗ Nightly re-check ${ago(pc.checked_at)} FAILED: ${(r.error || "").split("\n").pop()}`;
    }).catch(() => {});
    const nodes = [
      h("div", { class: `callout ${verdict[0]}` }, verdict[1], c.server_note && !["proved", "falsified"].includes(c.status) ? ` ${c.server_note}` : "", c.status === "proved" && (c.axioms || []).some((a) => a.includes("native_decide")) ? " Evaluated with native_decide (trusts the Lean compiler)." : ""),
      c.statement || c.statement_latex ? section("Statement", mathBlock(c.statement_latex),
        c.statement ? h("p", { class: c.statement_latex ? "muted small" : "" }, c.statement) : null) : null,
      section("Machine form", facts([["Quantity", spec.quantity], ["Relation", spec.relation], ["Right-hand side", spec.rhs ? JSON.stringify(spec.rhs) : null],
        ["Factor base", spec.factor_base ? JSON.stringify(spec.factor_base) : null], ["Curve B", spec.B], ["n range", spec.n_range ? spec.n_range.join(" … ") : null],
        ["Model", c.model], ["Seeds", (c.seeds || []).join(", ")], ["By", c.contributor], ["Points", c.points]])),
      cx ? section("Counterexample", facts([["n", cx.n], ["Value", cx.lhs], ["Claimed relation", `${spec.relation} ${cx.rhs}`], ["Factor base", JSON.stringify(cx.factor_base)]])) : null,
      checked.length ? section(`Python checks (${checked.length})`, h("div", { class: "table-wrap" }, h("table", { class: "table" },
        h("thead", {}, h("tr", {}, h("th", {}, "n"), h("th", { class: "num" }, "Value"), h("th", { class: "num" }, "Claim"), h("th", {}, "Note"))),
        h("tbody", {}, checked.map((r) => h("tr", {}, h("td", {}, r.n), h("td", { class: "num" }, r.lhs ?? "—"), h("td", { class: "num" }, r.rhs ?? "—"), h("td", { class: "sub" }, r.skipped || (r.undetermined ? "undetermined" : "")))))))) : null,
      c.lean_statement ? section("Lean statement", pre(c.lean_statement)) : null,
      browserBox ? section("Independent re-check, in your browser", browserBox,
        h("p", { class: "muted small" }, "This page recomputes the counterexample with its own JavaScript implementation of the field and the quantity, separate from the coordinator's Python code.")) : null,
      proofBox ? section("Independent checks", proofBox) : null,
      c.proof_file ? section("Proof file", h("div", { class: "row-actions" }, copyButton(c.proof_file, "Copy proof"),
        h("a", { class: "btn btn-sm secondary", href: `/api/conjectures/${c.id}/proof.lean`, download: `Conj${c.id}.lean` }, "Download .lean")),
        pre(c.proof_file), h("p", { class: "axioms" }, `Axioms: ${(c.axioms || []).join(", ")}`)) : null,
      (c.attempts || []).length ? section(`Proof attempts (${c.attempts.length})`, h("ul", { class: "plain" }, c.attempts.map((a) => h("li", {}, badge(a.ok ? "proved" : "rejected"), ` ${a.prover}: `, h("code", {}, a.tactic || "—"), a.seconds ? h("span", { class: "muted small" }, ` · ${a.seconds}s`) : null)))) : null,
    ];
    openDrawer(`Conjecture #${c.id} · ${c.status}`, c.title, nodes);
  }

  function opsBlock(label, m) {
    if (!m) return null;
    return [label, `${int(m.mean_ops)} (${int(m.ops_ci95 && m.ops_ci95[0])} – ${int(m.ops_ci95 && m.ops_ci95[1])})`];
  }
  function showRho(e) {
    const v = e.verification_metrics || {};
    const p = e.public_metrics || {};
    const cases = v.cases || [];
    const isEc = e.kind && e.kind !== "safe-prime";
    const tone = { accepted: "ok", rejected: "bad", superseded: "info", pending: "warn", crashed: "bad", invalid: "bad", baseline: "info" }[e.status] || "warn";
    const rateBlock = (label, m) => (m && m.mean_ops_per_step !== undefined) ? [label, `${fixed(m.mean_ops_per_step, 3)} ops/step`] : null;
    openDrawer(`Rho experiment #${e.id} · ${e.status}`, e.description, [
      h("div", { class: `callout ${tone}` }, e.reason || (e.status === "baseline" ? "The original champion." : e.status)),
      section("Hidden-suite verification", facts([["Campaign", e.kind || "safe-prime"],
        ["Ops ratio (parent / candidate)", e.ops_ratio ? `${fixed(e.ops_ratio)}×` : "—"], ["95% CI", e.ci_low ? `${fixed(e.ci_low)} – ${fixed(e.ci_high)}` : "—"],
        ...(isEc ? [rateBlock("Candidate ops/step", v.candidate), rateBlock("Parent ops/step", v.parent)]
                 : [opsBlock("Candidate mean ops", v.candidate), opsBlock("Parent mean ops", v.parent), ["Correct", v.total ? `${v.correct} / ${v.total}` : null]]),
        ["Candidate mean ms", v.candidate ? fixed(v.candidate.mean_ms, 1) : null]].filter(Boolean))),
      p.candidate ? section("Author's public-case run", facts([["Ops ratio", `${fixed(p.ops_ratio)}×`],
        ...(isEc ? [rateBlock("Candidate ops/step", p.candidate), rateBlock("Parent ops/step", p.parent)]
                 : [opsBlock("Candidate mean ops", p.candidate), opsBlock("Parent mean ops", p.parent)])].filter(Boolean))) : null,
      facts([["Author", e.contributor], ["Model", e.model], ["Parent", e.parent_id ? `#${e.parent_id}` : null], ["Submitted", new Date(e.created_at).toLocaleString()]]),
      cases.length ? section(`Per-case ${isEc ? "walk counts" : "operation counts"} (${cases.length})`, h("div", { class: "table-wrap" }, h("table", { class: "table" },
        h("thead", {}, h("tr", {}, h("th", {}, "Case"), h("th", { class: "num" }, "Parent"), h("th", { class: "num" }, "Candidate"), isEc ? h("th", { class: "num" }, "Steps (p/c)") : h("th", {}, "OK"))),
        h("tbody", {}, cases.slice(0, 60).map((c) => h("tr", {}, h("td", { class: "sub" }, c.id.split("-").slice(-2).join("-")), h("td", { class: "num" }, int(c.parent_ops)), h("td", { class: "num" }, int(c.candidate_ops)),
          isEc ? h("td", { class: "num sub" }, `${int(c.parent_steps)} / ${int(c.candidate_steps)}`) : h("td", {}, c.correct ? "✓" : "✗"))))))) : null,
      e.source ? section("Source", h("div", {}, copyButton(e.source, "Copy source")), pre(e.source)) : null,
    ]);
  }
  function showSolver(e) {
    const v = e.verification_metrics || {};
    const tone = { accepted: "ok", rejected: "bad", superseded: "info", pending: "warn", baseline: "info" }[e.status] || "bad";
    openDrawer(`Solver experiment #${e.id} · ${e.status}`, e.description, [
      h("div", { class: `callout ${tone}` }, e.reason || (e.status === "baseline" ? "The original solver." : e.status)),
      facts([["Verified speedup", e.status === "baseline" ? "1.000×" : `${fixed(e.speedup)}×`], ["Correct", v.total ? `${v.correct} / ${v.total}` : null],
        ["Candidate median ms", v.candidate_median_ms !== undefined ? fixed(v.candidate_median_ms, 2) : null], ["Parent median ms", v.parent_median_ms !== undefined ? fixed(v.parent_median_ms, 2) : null],
        ["Author", e.contributor], ["Parent", e.parent_id ? `#${e.parent_id}` : null], ["Submitted", new Date(e.created_at).toLocaleString()]]),
      e.source ? section("Source", h("div", {}, copyButton(e.source, "Copy source")), pre(e.source)) : null,
    ]);
  }
  function showNote(n) {
    openDrawer(`Research note · ${n.topic}`, n.title, [
      h("div", { class: "callout warn" }, "Unverified model-written proposal. Not a result."),
      facts([["Author", n.contributor], ["Model", n.model], ["Hardware", n.hardware], ["Template", n.template], ["Created", new Date(n.created_at).toLocaleString()]]),
      section("Note", h("pre", { class: "block", style: "white-space:pre-wrap" }, n.body)),
    ]);
  }

  // ------------------------------------------------------------------ join
  function updateJoin() {
    const f = $("join-form");
    const data = new FormData(f);
    const mode = data.get("mode");
    const llm = f.elements.llm.checked;
    f.querySelector(".llm-fields").hidden = !llm;
    const parts = ["dlog-worker", `--server ${location.origin}`, `--contributor ${data.get("handle") || "your-handle"}`, `--name ${data.get("worker") || "my-machine"}`, `--mode ${mode}`];
    if (llm) parts.push(`--llm-base-url ${data.get("base")}`, `--model ${data.get("model")}`);
    if (llm && data.get("params")) parts.push(`--model-params ${data.get("params")}`);
    if (llm && data.get("llmhw")) parts.push(`--llm-hardware "${data.get("llmhw").replace(/"/g, "")}"`);
    else {
      parts.push("--no-llm");
      if (mode === "rho" || mode === "all") parts.push("--rho-kinds verify,dp");
    }
    if (!f.elements.docker.checked) parts.push("--unsafe-subprocess");
    $("cmd-run").textContent = parts.join(" \\\n  ");
  }


  // ------------------------------------------------------------------ browser contribution
  const ID_KEY = `dlog.browser.${location.host}`;
  const identity = () => { try { return JSON.parse(localStorage.getItem(ID_KEY)); } catch { return null; } };
  function renderIdentity() {
    const id = identity();
    $("handle").value = id ? id.handle : ($("handle").value || `guest-${Math.random().toString(16).slice(2, 6)}`);
    $("handle").disabled = Boolean(id);
    $("identity-save").hidden = Boolean(id);
    $("identity-reset").hidden = !id;
    $("identity-status").textContent = id ? `Contributing as ${id.handle} (browser worker ${id.name}). Results appear on the Leaderboard.` : "Pick a handle. Results you produce here are credited to it on the Leaderboard.";
  }
  async function ensureIdentity() {
    const existing = identity();
    if (existing) return existing;
    const handle = $("handle").value.trim();
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{1,31}$/.test(handle)) throw new Error("Handle must be 2–32 letters, digits, dots, dashes or underscores.");
    const name = `browser-${Math.random().toString(16).slice(2, 8)}`;
    const response = await fetch("/api/workers/register", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ contributor: handle, name, capabilities: { mode: "browser", agent: navigator.userAgent.slice(0, 120) }, registration_key: $("reg-key").value || null }) });
    if (response.status === 403) { $("reg-key").hidden = false; throw new Error("This coordinator needs a registration key — enter it next to your handle."); }
    if (!response.ok) throw new Error(`Registration failed (HTTP ${response.status}).`);
    const credentials = await response.json();
    const id = { handle: credentials.contributor || handle, name, token: credentials.token };
    localStorage.setItem(ID_KEY, JSON.stringify(id));
    renderIdentity();
    reportDevice();
    return id;
  }
  async function authed(url, body) {
    const id = await ensureIdentity();
    const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${id.token}` }, body: JSON.stringify(body) });
    if (response.status === 401) { localStorage.removeItem(ID_KEY); renderIdentity(); throw new Error("Your browser token is no longer valid — join again."); }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `HTTP ${response.status}`);
    return data;
  }

  function cleanGpu(text) {
    if (!text) return null;
    const angle = text.match(/^ANGLE \([^,]*,\s*(.+?)(?:\s*\(0x[0-9a-f]+\))?(?:\s+Direct3D.*|,\s*[^,]*\))?$/i);
    return (angle ? angle[1] : text).replace(/\s*\(0x[0-9a-f]+\)/gi, "").replace(/^ANGLE Metal Renderer:\s*/i, "").replace(/\/PCIe\/SSE2/i, "").replace(/\s+/g, " ").trim().slice(0, 80);
  }
  function deviceInfo() {
    const ua = navigator.userAgent;
    const uad = navigator.userAgentData;
    const mobile = uad ? uad.mobile : /Mobi|Android|iPhone/.test(ua);
    const info = { kind: /iPad|Tablet/.test(ua) ? "tablet" : mobile ? "phone" : "laptop-or-desktop",
      cores: navigator.hardwareConcurrency || null, memory_gb: navigator.deviceMemory || null,
      platform: (uad && uad.platform) || (/Windows/.test(ua) ? "Windows" : /Mac/.test(ua) ? "macOS" : /Android/.test(ua) ? "Android" : /Linux/.test(ua) ? "Linux" : null) };
    try {
      const gl = document.createElement("canvas").getContext("webgl");
      const ext = gl && gl.getExtension("WEBGL_debug_renderer_info");
      if (ext) info.gpu = cleanGpu(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL));
    } catch { /* no WebGL */ }
    if (walker.arch) info.arch = walker.arch.slice(0, 60);
    if (walker.rate) { info.steps_per_s = walker.rate; info.engine = walker.engine; }
    return info;
  }
  function describeDevice(d) {
    return [d.gpu, d.cores ? `${d.cores} threads` : null, d.memory_gb ? `≥${d.memory_gb} GB memory` : null, d.platform, d.steps_per_s ? `${rate(d.steps_per_s, "steps")}${d.engine === "webgpu" ? " on the GPU" : ""}` : null].filter(Boolean).join(" · ") || "nothing detectable";
  }
  async function reportDevice() {
    if (!identity()) return;
    const share = $("share-device").checked;
    localStorage.setItem("dlog.share.device", share ? "1" : "0");
    try { await authed("/api/workers/profile", { device: share ? deviceInfo() : {} }); } catch { /* cosmetic */ }
  }

  const walker = { running: false, worker: null, steps: 0, points: 0, walks: {}, engine: "gpu" in navigator ? "webgpu" : "cpu",
    target: localStorage.getItem("dlog.walk.target") || "" };
  function setWalkState(text, tone) {
    const node = $("walk-state");
    node.textContent = text;
    node.title = text;
    node.className = `badge b-${tone || "neutral"}`;
  }
  function runOnce(task, walk, seconds) {
    return new Promise(async (resolve, reject) => {
      // curve tasks use the curve CPU walker unless WebGPU is available; runBatch falls back
      // to the curve CPU worker if GPU setup or the GPU shader fails. Safe-prime keeps its engine.
      const file = isEc(task)
        ? (walker.engine === "webgpu" ? "/static/dp-ec-gpu-worker-v2.js" : "/static/dp-ec-worker.js")
        : (walker.engine === "webgpu" ? "/static/dp-gpu-worker.js" : "/static/dp-worker.js");
      if (walker.worker && walker.workerFile !== file) { walker.worker.terminate(); walker.worker = null; }
      if (!walker.worker) { walker.worker = new Worker(asset(file)); walker.workerFile = file; }
      const message = { task, walk, seconds, maxPoints: 20000 };
      if (isEc(task)) {
        if (!state.curves) { try { state.curves = (await getJSON("/api/curves")).curves; } catch { state.curves = []; } }
        const cv = (state.curves || []).find((c) => c.key === task.kind);
        if (!cv) return reject(new Error(`no parameters for curve ${task.kind}`));
        message.curve = cv;
      }
      walker.worker.onmessage = (event) => event.data && event.data.error ? reject(new Error(event.data.error)) : resolve(event.data);
      walker.worker.onerror = (event) => reject(new Error(event.message || "walker failed"));
      walker.worker.postMessage(message);
    });
  }
  const GPU_HELP = "To use your GPU in Chrome or Edge: turn on Settings → System → “Use graphics acceleration when available”, open chrome://gpu and check that WebGPU says “Hardware accelerated”, then reload this page. On Linux, if it still fails, enable chrome://flags/#enable-vulkan. Safari 26+ and Firefox 141+ also support WebGPU.";
  // WebGPU reports vendor and architecture in lower case ("nvidia blackwell", "amd rdna-3")
  function prettyGpu(name) {
    if (!name) return "";
    const VENDORS = { nvidia: "NVIDIA", amd: "AMD", ati: "AMD", intel: "Intel", apple: "Apple", qualcomm: "Qualcomm", arm: "Arm", microsoft: "Microsoft" };
    return String(name).trim().split(/\s+/).map((w) => {
      const lower = w.toLowerCase();
      if (VENDORS[lower]) return VENDORS[lower];
      if (/^rdna-?\d*$/.test(lower)) return lower.replace(/^rdna-?/, "RDNA ").trim();
      if (/^gen-?\d/.test(lower)) return lower.replace(/^gen-?/, "Gen ");
      if (/^[a-z]/.test(w) && w === lower) return w[0].toUpperCase() + w.slice(1);
      return w;
    }).join(" ");
  }
  function showEngine(adapter) {
    if (adapter) walker.adapter = adapter;
    const [kind, detail] = walker.engine === "webgpu" ? ["GPU", prettyGpu(walker.adapter) || "WebGPU"] : ["CPU", walker.gpuReason ? "one core (no GPU)" : "one core"];
    $("walk-engine").replaceChildren(h("span", { class: "engine-kind" }, kind), h("span", { class: "engine-name", title: detail }, detail));
  }
  function gpuNote() {
    const note = $("walk-note");
    if (walker.engine === "webgpu") {
      note.textContent = "Runs on your GPU with WebGPU. It stops when you close this page.";
      return;
    }
    note.replaceChildren(h("b", {}, "Running on the CPU: "), `${walker.gpuReason || "this browser has no WebGPU"}. `, GPU_HELP, " ",
      h("button", { type: "button", class: "chip", onclick: () => checkGpu(true) }, "Check again"));
  }
  async function probeGpu() {
    if (!navigator.gpu) return { ok: false, reason: "this browser has no WebGPU" };
    try {
      const adapter = await navigator.gpu.requestAdapter({ powerPreference: "high-performance" });
      if (!adapter) return { ok: false, reason: "the browser gave this page no GPU (hardware acceleration may be off, or the GPU is blocklisted)" };
      const info = adapter.info || {};
      const name = [info.vendor, info.architecture].filter(Boolean).map((x) => x[0].toUpperCase() + x.slice(1)).join(" ") || "WebGPU";
      walker.arch = [info.vendor, info.architecture].filter(Boolean).join(" ") || null;
      if (info.isFallbackAdapter || /swiftshader|llvmpipe|software/i.test(`${info.vendor} ${info.description}`))
        return { ok: false, reason: `only a software GPU is available (${name}), which is slower than the CPU walker` };
      return { ok: true, name };
    } catch (error) {
      return { ok: false, reason: `WebGPU failed: ${error.message}` };
    }
  }
  async function checkGpu(userAsked = false) {
    if (walker.running && !userAsked) return;
    const result = await probeGpu();
    const engine = result.ok ? "webgpu" : "cpu";
    if (engine !== walker.engine && walker.worker) { walker.worker.terminate(); walker.worker = null; }
    walker.engine = engine;
    walker.gpuReason = result.ok ? null : result.reason;
    showEngine(result.name);
    gpuNote();
    if (userAsked) toast(result.ok ? `GPU ready: ${result.name}` : `Still no GPU: ${result.reason}`);
  }
  async function runBatch(task, walk, seconds) {
    const result = await runOnce(task, walk, seconds);
    if (result.error && walker.engine === "webgpu") {
      // no usable WebGPU: fall back to the CPU walker for the rest of the session
      if (walker.worker) { walker.worker.terminate(); walker.worker = null; }
      walker.engine = "cpu";
      walker.gpuReason = result.error === "webgpu-unavailable" ? "the browser gave this page no GPU" : `the GPU walker failed: ${result.error}`;
      showEngine();
      gpuNote();
      return runOnce(task, walk, seconds);
    }
    if (result.error) throw new Error(result.error);
    showEngine(walker.adapter || result.adapter);
    return result;
  }
  function showTaskProgress(task) {
    const pct = Math.min(100, taskPct(task).pct);
    $("walk-progress").textContent = `${pctText(pct)} of expected`;
    $("walk-bar").style.width = `${pct.toFixed(1)}%`;
    $("walk-task").replaceChildren(h("b", {}, isEc(task) ? `Task #${task.id}: ${task.display || task.kind}` : `Task #${task.id}: ${task.bits}-bit group`),
      h("span", { class: "muted" }, isEc(task)
        ? ` · ${int(task.points_count)} points from everyone so far · walk the curve: each step is a point addition (a full solve is ~2^128 ops — this measures pooled walking)`
        : ` · ${int(task.points_count)} points from everyone so far · find x with g^x = h mod p`));
  }
  function updateWalkTargets(open) {
    const select = $("walk-target");
    const signature = open.map((t) => t.id).join(",");
    if (select.dataset.signature === signature) { select.value = walker.target || ""; return; }
    select.dataset.signature = signature;
    select.replaceChildren(
      h("option", { value: "" }, "Auto (smallest safe-prime)"),
      ...open.map((t) => h("option", { value: String(t.id) }, `#${t.id} · ${taskName(t)}`)));
    select.value = walker.target || "";
  }
  // Populate choices before the walker starts, so every open curve is visible immediately.
  getJSON("/api/rho/tasks").then((tasks) => updateWalkTargets(tasks.filter((t) => t.status === "open"))).catch(() => {});
  $("walk-target").addEventListener("change", (event) => {
    walker.target = event.target.value;
    if (walker.target) { localStorage.setItem("dlog.walk.target", walker.target); }
    else { localStorage.removeItem("dlog.walk.target"); }
    // Apply the new target on the next batch; never reuse a prefetched batch of another task.
    if (walker.ahead) { walker.ahead.promise.catch(() => {}); walker.ahead = null; }
    if (walker.worker) { walker.worker.terminate(); walker.worker = null; walker.workerFile = null; }
    walker.walks = {};
  });
  async function walkLoop() {
    while (walker.running) {
      const tasks = await getJSON("/api/rho/tasks");
      const open = tasks.filter((t) => t.status === "open");
      updateWalkTargets(open);
      // An explicit selection wins; Auto prefers the winnable safe-prime puzzle, then curves.
      let task = walker.target ? open.find((t) => String(t.id) === walker.target) : null;
      if (!task) {
        if (walker.target) { walker.target = ""; localStorage.removeItem("dlog.walk.target"); }
        task = open.filter((t) => !isEc(t)).sort((a, b) => a.bits - b.bits)[0] || open[0];
      }
      if (!task) {
        setWalkState("waiting for a task", "warn");
        if (!walker.solvedNote) $("walk-message").textContent = "No open rho task right now. This tab will start walking as soon as one is created.";
        await new Promise((resolve) => setTimeout(resolve, 15000));
        continue;
      }
      walker.solvedNote = false;
      showTaskProgress(task);
      walker.walks[task.id] = walker.walks[task.id] || await getJSON(`/api/rho/tasks/${task.id}/walk`);
      setWalkState("walking", "ok");
      const duty = power.duty();
      // at full power the next batch is already walking on the GPU while this one uploads
      if (walker.ahead && walker.ahead.taskId !== task.id) { await walker.ahead.promise.catch(() => {}); walker.ahead = null; } // finish, then drop, a batch of a closed task
      const batch = walker.ahead ? await walker.ahead.promise : await runBatch(task, walker.walks[task.id], duty >= 1 ? 3 : 2);
      walker.ahead = null;
      if (!walker.running) return;
      if (duty >= 1 && !walker.solvedNote) walker.ahead = { taskId: task.id, promise: runBatch(task, walker.walks[task.id], 3) };
      walker.steps += batch.steps;
      $("walk-rate").textContent = rate(batch.steps / (batch.ms / 1000), "steps");
      walker.busyRate = batch.steps / (batch.ms / 1000);
      if (!walker.rate) { walker.rate = Math.round(batch.steps / (batch.ms / 1000)); reportDevice(); }
      $("walk-steps").textContent = int(walker.steps);
      $("walk-steps").title = `${exact(walker.steps)} steps`;
      setWalkState("submitting", "accent");
      const chunks = [];
      for (let i = 0; i < Math.max(1, batch.points.length); i += 5000) chunks.push(batch.points.slice(i, i + 5000));
      const parts = await Promise.all(chunks.map((points, i) => authed(`/api/rho/tasks/${task.id}/points`,
        { points, steps: Math.round((batch.steps * points.length) / Math.max(1, batch.points.length)) || (i ? 0 : batch.steps) })));
      const result = parts.reduce((acc, r) => ({ ...r, ...acc, accepted: (acc.accepted || 0) + (r.accepted || 0), duplicates: (acc.duplicates || 0) + (r.duplicates || 0),
        rejected: (acc.rejected || 0) + (r.rejected || 0), solved: acc.solved || r.solved, solution: acc.solution || r.solution, collision: acc.collision || r.collision }), {});
      walker.points += result.accepted || 0;
      $("walk-points").textContent = int(walker.points);
      if (result.solved) {
        walker.solvedNote = true;
        $("walk-message").replaceChildren(h("b", { class: "good" }, result.collision ? `You solved task #${task.id}! ` : `Task #${task.id} was solved. `),
          result.collision ? "Your distinguished point collided with another contributor's, and the coordinator recovered " : "The coordinator recovered ", h("code", {}, `x = ${result.solution}`), ". Moving on to the next open task…");
        refresh();
      } else {
        $("walk-message").textContent = `Last batch: ${int(result.accepted)} new points accepted${result.duplicates ? `, ${int(result.duplicates)} duplicates` : ""}${result.rejected ? `, ${int(result.rejected)} rejected` : ""}.`;
      }
      if (duty < 1) {
        setWalkState("resting", "neutral");
        await new Promise((resolve) => { walker.rest = setTimeout(resolve, batch.ms * (1 / duty - 1)); });
      }
    }
  }
  // power knob: duty cycle 5-100 %, with an animated speed readout ------------------------------
  const power = (() => {
    const MIN = 5, MAX = 100, START = -135, SWEEP = 270, CX = 60, CY = 60, R = 50;
    const still = matchMedia("(prefers-reduced-motion: reduce)");
    let value = Number(localStorage.getItem("dlog.walk.power")) || 25;
    let shown = value, speedShown = 0, flowSpeed = 0, flowX = 0, last = 0, frame = 0;
    const polar = (deg) => { const a = (deg - 90) * Math.PI / 180; return [CX + R * Math.cos(a), CY + R * Math.sin(a)]; };
    const arc = (from, to) => {
      const [x1, y1] = polar(from), [x2, y2] = polar(to);
      return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${R} ${R} 0 ${to - from > 180 ? 1 : 0} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
    };
    const name = (v) => (v >= 100 ? "Max" : v >= 70 ? "Turbo" : v >= 40 ? "Balanced" : "Eco");
    const angleOf = (v) => START + SWEEP * (v - MIN) / (MAX - MIN);
    function set(v, save = true) {
      value = Math.round(Math.min(MAX, Math.max(MIN, v)));
      const knob = $("power-knob");
      knob.setAttribute("aria-valuenow", value);
      knob.setAttribute("aria-valuetext", `${value}%, ${name(value)}`);
      $("power-name").textContent = name(value);
      for (const b of document.querySelectorAll("[data-power]")) b.classList.toggle("on", Number(b.dataset.power) === value);
      if (save) localStorage.setItem("dlog.walk.power", value);
      kick();
    }
    function target() { // average speed this setting gives: measured busy speed x share of time busy
      return walker.busyRate ? walker.busyRate * value / 100 : 0;
    }
    function draw(now) {
      const dt = last ? Math.min(0.1, (now - last) / 1000) : 0.016;
      last = now;
      const ease = (k) => 1 - Math.exp(-dt * k);
      shown += (value - shown) * (still.matches ? 1 : ease(14));
      const goal = target();
      speedShown += (goal - speedShown) * (still.matches ? 1 : ease(5));
      // stripes move faster with speed (log scale), dimly when idle
      const wantFlow = (walker.running ? 1 : 0.25) * (12 + 26 * Math.log10(1 + (goal || value * 1e4)) * value / 100);
      flowSpeed += (wantFlow - flowSpeed) * ease(3);
      if (!still.matches) flowX = (flowX + flowSpeed * dt) % 320; // multiple of the 32px stripe period: no visible jump
      $("knob-fill").setAttribute("d", arc(START, Math.max(START + 0.01, angleOf(shown))));
      $("knob-pointer").setAttribute("transform", `rotate(${angleOf(shown).toFixed(2)} 60 60)`);
      $("power-value").textContent = `${Math.round(shown)}%`;
      $("power-speed").textContent = goal ? int(speedShown) : "—";
      $("power-speed").classList.toggle("empty", !goal);
      $("power-hint").textContent = !walker.busyRate ? "Start to measure this device"
        : `${walker.running ? "average while walking" : "expected average"} · ${walker.engine === "webgpu" ? "GPU" : "CPU"} at ${value}%`;
      const flow = $("power-flow");
      flow.style.setProperty("--flow-x", `${flowX.toFixed(1)}px`);
      flow.style.setProperty("--flow-strength", (0.35 + 0.65 * value / 100).toFixed(3));
      const settled = Math.abs(value - shown) < 0.05 && Math.abs(goal - speedShown) <= Math.max(1, goal * 1e-4);
      frame = (settled && (still.matches || !document.querySelector("#pro-mode:not([hidden])"))) ? 0 : requestAnimationFrame(draw);
    }
    function kick() { if (!frame) { last = 0; frame = requestAnimationFrame(draw); } }
    function init() {
      $("knob-track").setAttribute("d", arc(START, START + SWEEP));
      const knob = $("power-knob");
      const fromPointer = (event) => {
        const box = knob.getBoundingClientRect();
        let deg = Math.atan2(event.clientX - (box.left + box.width / 2), -(event.clientY - (box.top + box.height / 2))) * 180 / Math.PI;
        if (deg > 135 && deg <= 180) deg = 135; else if (deg < -135) deg = -135; // dead zone at the bottom
        set(MIN + (MAX - MIN) * (deg - START) / SWEEP);
      };
      knob.addEventListener("pointerdown", (event) => { knob.setPointerCapture(event.pointerId); knob.classList.add("grab"); fromPointer(event); });
      knob.addEventListener("pointermove", (event) => { if (knob.hasPointerCapture(event.pointerId)) fromPointer(event); });
      const release = (event) => { knob.classList.remove("grab"); if (knob.hasPointerCapture(event.pointerId)) knob.releasePointerCapture(event.pointerId); };
      knob.addEventListener("pointerup", release);
      knob.addEventListener("pointercancel", release);
      knob.addEventListener("wheel", (event) => { event.preventDefault(); set(value + (event.deltaY < 0 ? 5 : -5)); }, { passive: false });
      knob.addEventListener("keydown", (event) => {
        const step = { ArrowUp: 5, ArrowRight: 5, ArrowDown: -5, ArrowLeft: -5, PageUp: 25, PageDown: -25 }[event.key];
        if (step) { event.preventDefault(); set(value + step); }
        else if (event.key === "Home") { event.preventDefault(); set(MIN); }
        else if (event.key === "End") { event.preventDefault(); set(MAX); }
      });
      for (const b of document.querySelectorAll("[data-power]")) b.addEventListener("click", () => set(Number(b.dataset.power)));
      set(value, false);
      setInterval(() => { if (walker.running || frame === 0) kick(); }, 500); // keep the flow alive while walking
    }
    return { init, duty: () => value / 100, kick };
  })();

  // in-browser language model: WebLLM on WebGPU, run in a module worker ----------------------------
  const WEBLLM = "/static/vendor/web-llm/0.2.89/index.js";
  const BROWSER_MODELS = [
    { id: "Qwen3.5-0.8B-q4f16_1-MLC", name: "Qwen3.5-0.8B", params: "0.8B", gpu: 1.6, note: "Fastest, weakest" },
    { id: "Qwen3.5-2B-q4f16_1-MLC", name: "Qwen3.5-2B", params: "2B", gpu: 2.2, note: "Recommended" },
    { id: "Qwen3.5-4B-q4f16_1-MLC", name: "Qwen3.5-4B", params: "4B", gpu: 3.9, note: "Smarter; a recent GPU" },
    { id: "Qwen3.5-9B-q4f16_1-MLC", name: "Qwen3.5-9B", params: "9B", gpu: 6.4, note: "Best; 8 GB+ GPU memory" },
  ];
  // without a usable GPU the model runs on the CPU (llama.cpp in WebAssembly): only a small one is practical
  const WLLAMA = "/static/vendor/wllama/4.0.0/index.js";
  const CPU_MODELS = [
    { id: "cpu:Qwen3.5-0.8B-Q4_K_M", name: "Qwen3.5-0.8B", params: "0.8B", cpu: true, size: 0.53, note: "Runs on the CPU",
      url: "https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/main/Qwen3.5-0.8B-Q4_K_M.gguf" },
  ];
  const LLM_LABELS = ["Download and start", "Load and start", "Start", "Loading…", "Stop"];
  const QUANTITIES = [
    ["decomp2_count", "the number of targets x in F_{2^n} that decompose as P1 ± P2 ± X = 0 with x1, x2 in V (t = 2)"],
    ["fb_size", "|V|, the number of factor-base elements"],
    ["decomp3_count", "the number of targets reachable by a chained t = 3 decomposition over V"],
  ];
  const FACTOR_BASES = [
    [{ kind: "lowdeg", k: 3 }, "V = span{1, a, a^2} (the paper's low-degree base, k = 3)"],
    [{ kind: "lowdeg", k: 4 }, "V = span{1, a, ..., a^3} (low-degree, k = 4)"],
    [{ kind: "lowdeg", k: "n//3" }, "V = low-degree span with k = n // 3"],
    [{ kind: "shifted", k: 3, shift: 1 }, "V = span{a, a^2, a^3} (low-degree shifted by 1, k = 3)"],
    [{ kind: "shifted", k: 4, shift: 2 }, "V = span{a^2, ..., a^5} (shifted by 2, k = 4)"],
    [{ kind: "frobenius", k: 3, power: 1 }, "V = {v^2 : v in span{1, a, a^2}} (Frobenius twist, k = 3)"],
    [{ kind: "random", k: 3 }, "V = a random 3-dimensional subspace (three fixed seeds; a claim must hold for all)"],
  ];
  const PROPOSAL_SCHEMA = { type: "object", properties: {
    title: { type: "string" }, statement: { type: "string" }, relation: { type: "string", enum: ["==", "<=", ">=", "<", ">"] },
    rhs: { type: "string" }, n_lo: { type: "integer" }, n_hi: { type: "integer" } }, required: ["title", "statement", "relation", "rhs", "n_lo", "n_hi"] };
  const bm = { engine: null, loadedId: null, running: false, busy: false, tally: { n: 0, falsified: 0, proved: 0, survived: 0, invalid: 0 }, tps: 0, reported: 0 };
  const bmModels = () => (bm.gpu === false ? CPU_MODELS : BROWSER_MODELS);
  const bmModel = () => { const list = bmModels(); return list.find((m) => m.id === localStorage.getItem("dlog.llm.model")) || list[list === CPU_MODELS ? 0 : 1]; };
  function bmState(text, tone) { const n = $("llm-state"); n.textContent = text; n.title = text; n.className = `badge b-${tone || "neutral"}`; }
  // The rho walker and the in-tab model both want this device's GPU, so only one runs at a time:
  // whichever is active disables the other's start controls and says why.
  const llmActive = () => bm.running || bm.busy;
  function syncExclusive() {
    const walking = walker.running, modelling = llmActive();
    $("llm-toggle").disabled = (bm.busy && !bm.running) || (walking && !bm.running);
    $("walk-toggle").disabled = modelling && !walking;
    $("llm-lock").hidden = !walking || bm.running;
    $("walk-lock").hidden = !modelling || walking;
  }
  function bmButton() {
    setLabel($("llm-toggle"), LLM_LABELS, bm.running ? "Stop" : bm.busy ? "Loading…" : bm.loadedId === bmModel().id ? "Start" : bmCached.has(bmModel().id) ? "Load and start" : "Download and start");
    syncExclusive();
  }
  // models this browser already downloaded (its cache), so the button says Load instead of Download
  const bmCached = new Set();
  async function bmCheckCache() {
    try {
      if (bm.gpu !== false && "caches" in self) { // WebLLM keeps each model in Cache Storage "webllm/model"
        // complete only if the index (tensor-cache.json) and every weight shard it lists are stored
        const cache = await caches.open("webllm/model");
        const urls = new Set((await cache.keys()).map((r) => r.url));
        for (const m of BROWSER_MODELS) {
          for (const id of [m.id, m.id.replace("q4f16_1", "q4f32_1")]) {
            const base = [...urls].find((u) => u.includes(`/${id}/`) && /\/(tensor|ndarray)-cache\.json$/.test(u));
            if (!base) continue;
            const index = await (await cache.match(base)).json();
            const dir = base.slice(0, base.lastIndexOf("/") + 1);
            if ((index.records || []).every((r) => urls.has(dir + r.dataPath))) { bmCached.add(m.id); break; }
          }
        }
      }
      if (bm.gpu === false && navigator.storage && navigator.storage.getDirectory) { // wllama: its own cache, keyed by URL
        const cache = new (await import(WLLAMA)).CacheManager();
        const stored = new Set((await cache.list()).map((e) => e.name || e.key));
        for (const m of CPU_MODELS) if (stored.has(await cache.getNameFromURL(m.url))) bmCached.add(m.id);
      }
    } catch { /* no cache access: keep saying Download */ }
    renderBrowserModels(); bmButton();
  }
  function renderBrowserModels() {
    const chosen = bmModel();
    $("llm-cpu-note").hidden = bm.gpu !== false;
    $("llm-models").replaceChildren(...bmModels().map((m) => h("button", { type: "button", role: "radio", class: "llm-model", "aria-checked": String(m.id === chosen.id),
      disabled: bm.running || bm.busy || walker.running ? "" : null, onclick: () => { localStorage.setItem("dlog.llm.model", m.id); renderBrowserModels(); bmButton(); } },
      h("b", {}, m.name), h("span", { class: "size-pill" }, m.params), h("span", { class: "llm-mem" }, `${m.cpu ? `${m.size} GB download · CPU` : `~${m.gpu} GB GPU memory`}${bmCached.has(m.id) ? " · downloaded" : ""}`), h("span", { class: "muted small" }, m.note))));
  }
  // Lite: searchable model list; sizes are the published parameter counts (total-Aactive for MoE)
  // built-in fallback; replaced by the coordinator's daily copy of the model directory (/api/models)
  let MODEL_CATALOG = [
    ["Anthropic", [["claude-opus-5-5", "Claude Opus 5.5"], ["claude-sonnet-5-5", "Claude Sonnet 5.5"], ["claude-haiku-5-5", "Claude Haiku 5.5"], ["claude-fable-5-2", "Claude Fable 5.2"]]],
    ["OpenAI", [["gpt-5", "GPT-5"], ["gpt-5-mini", "GPT-5 mini"], ["gpt-oss-120b", "gpt-oss-120b", "117B-A5.1B"], ["gpt-oss-20b", "gpt-oss-20b", "21B-A3.6B"]]],
    ["Google", [["gemini-2.5-pro", "Gemini 2.5 Pro"], ["gemini-2.5-flash", "Gemini 2.5 Flash"], ["gemma-3-27b", "Gemma 3 27B", "27B"], ["gemma-3-12b", "Gemma 3 12B", "12B"], ["gemma-3-4b", "Gemma 3 4B", "4B"]]],
    ["xAI", [["grok-4", "Grok 4"]]],
    ["Qwen", [["qwen3-235b-a22b", "Qwen3 235B-A22B", "235B-A22B"], ["qwen3-coder-480b-a35b", "Qwen3-Coder 480B-A35B", "480B-A35B"], ["qwen3-next-80b-a3b", "Qwen3-Next 80B-A3B", "80B-A3B"],
      ["qwen3-32b", "Qwen3 32B", "32B"], ["qwen3-30b-a3b", "Qwen3 30B-A3B", "30B-A3B"], ["qwen3-14b", "Qwen3 14B", "14B"], ["qwen3-8b", "Qwen3 8B", "8B"], ["qwen3-4b", "Qwen3 4B", "4B"],
      ["qwen3.5-9b", "Qwen3.5 9B", "9B"], ["qwen3.5-4b", "Qwen3.5 4B", "4B"], ["qwen3.5-2b", "Qwen3.5 2B", "2B"], ["qwen3.5-0.8b", "Qwen3.5 0.8B", "0.8B"]]],
    ["DeepSeek", [["deepseek-v3", "DeepSeek-V3", "671B-A37B"], ["deepseek-r1", "DeepSeek-R1", "671B-A37B"]]],
    ["Meta", [["llama-4-maverick", "Llama 4 Maverick", "400B-A17B"], ["llama-4-scout", "Llama 4 Scout", "109B-A17B"], ["llama-3.3-70b", "Llama 3.3 70B", "70B"], ["llama-3.1-405b", "Llama 3.1 405B", "405B"], ["llama-3.1-8b", "Llama 3.1 8B", "8B"]]],
    ["Mistral", [["mistral-small-3.1", "Mistral Small 3.1", "24B"], ["magistral-small", "Magistral Small", "24B"], ["devstral-small", "Devstral Small", "24B"], ["mistral-nemo", "Mistral NeMo", "12B"], ["mixtral-8x7b", "Mixtral 8x7B", "47B-A13B"]]],
    ["Moonshot", [["kimi-k2", "Kimi K2", "1T-A32B"]]],
    ["Amazon", [["ergo", "Ergo", "1.1T-A55B"]]],
    ["Thinking Machines", [["inkling", "Inkling", "975B-A41B"], ["inkling-small", "Inkling-Small", "276B-A12B"]]],
    ["Zhipu", [["glm-4.5", "GLM-4.5", "355B-A32B"], ["glm-4.5-air", "GLM-4.5-Air", "106B-A12B"]]],
    ["MiniMax", [["minimax-m2", "MiniMax-M2", "230B-A10B"]]],
    ["Microsoft", [["phi-4", "Phi-4", "14B"], ["phi-4-mini", "Phi-4-mini", "3.8B"]]],
  ].flatMap(([vendor, models]) => models.map(([id, name, size]) => ({ id, name, vendor, size: size || null, open: Boolean(size), popular: true })));
  function initModelCombo() {
    const input = $("model-input"), list = $("model-list"), form = $("mcp-form");
    getJSON("/api/models").then((r) => {
      if (r.models && r.models.length) MODEL_CATALOG = r.models;
      const note = $("model-source");
      if (note && r.updated) { note.textContent = `${r.models.length} models · updated ${ago(new Date(r.updated * 1000).toISOString())}`; note.title = r.source; }
    }).catch(() => {});
    let active = -1, shown = [];
    const fill = (m) => {
      input.value = m.id;
      form.elements.params.value = m.size || "";
      form.elements.params.placeholder = m.size ? "" : m.open ? "not listed: enter it if you know it" : "not published by the vendor";
      close();
    };
    const close = () => { list.hidden = true; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); };
    const mark = (i) => {
      active = i;
      [...list.querySelectorAll("[role=option]")].forEach((li, j) => li.setAttribute("aria-selected", String(j === i)));
      const node = list.querySelector(`#mo-${i}`);
      if (node) { input.setAttribute("aria-activedescendant", node.id); node.scrollIntoView({ block: "nearest" }); }
    };
    const open = () => {
      const q = input.value.trim().toLowerCase();
      const words = q.split(/\s+/).filter(Boolean);
      // nothing typed: the major labs' current models; typing searches the whole directory
      shown = words.length ? MODEL_CATALOG.filter((m) => words.every((w) => `${m.name} ${m.id} ${m.vendor}`.toLowerCase().includes(w)))
        : MODEL_CATALOG.filter((m) => m.popular);
      if (words.length) { // within each lab: exact name, then names containing the query as a word, newest first
        const lab = new Map(); MODEL_CATALOG.forEach((m) => lab.has(m.vendor) || lab.set(m.vendor, lab.size));
        const score = (m) => { const n = m.name.toLowerCase(); return n === q ? 0 : n.startsWith(q) || n.includes(` ${q}`) || n.endsWith(q) ? 1 : 2; };
        shown.sort((a, b) => lab.get(a.vendor) - lab.get(b.vendor) || score(a) - score(b) || (b.created || 0) - (a.created || 0));
      }
      const custom = q && !MODEL_CATALOG.some((m) => m.id === q) ? [{ id: input.value.trim(), name: `Use “${input.value.trim()}”`, vendor: "Other", size: null, custom: true }] : [];
      shown = [...shown, ...custom];
      const nodes = [];
      let vendor = null;
      shown.forEach((m, i) => {
        if (m.vendor !== vendor) { vendor = m.vendor; nodes.push(h("li", { class: "combo-group", role: "presentation" }, vendor)); }
        nodes.push(h("li", { id: `mo-${i}`, role: "option", "aria-selected": "false", class: m.custom ? "custom" : "",
          onmousedown: (e) => { e.preventDefault(); fill(m); } },
          h("span", { class: "mo-name" }, m.name), h("span", { class: "mo-size" }, m.custom ? "" : m.size || (m.open ? "open" : "closed"))));
      });
      list.replaceChildren(...(nodes.length ? nodes : [h("li", { class: "combo-empty" }, "No match")]));
      list.hidden = false; input.setAttribute("aria-expanded", "true");
      mark(shown.length ? 0 : -1);
    };
    input.addEventListener("focus", open);
    input.addEventListener("input", () => { form.elements.params.value = ""; open(); });
    input.addEventListener("blur", () => { setTimeout(close, 0); const m = MODEL_CATALOG.find((x) => x.id === input.value.trim().toLowerCase()); if (m && !form.elements.params.value) form.elements.params.value = m.size || ""; });
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { e.preventDefault(); if (list.hidden) open(); else mark(Math.min(shown.length - 1, active + 1)); }
      else if (e.key === "ArrowUp") { e.preventDefault(); mark(Math.max(0, active - 1)); }
      else if (e.key === "Enter" && !list.hidden && active >= 0) { e.preventDefault(); fill(shown[active]); }
      else if (e.key === "Escape") close();
    });
    $("model-combo").querySelector(".combo-caret").addEventListener("mousedown", (e) => { e.preventDefault(); input.focus(); if (list.hidden) open(); else close(); });
  }

  async function mcpTool(name, args) {
    const id = await ensureIdentity();
    const response = await fetch("/mcp", { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${id.token}` },
      body: JSON.stringify({ jsonrpc: "2.0", id: Date.now(), method: "tools/call", params: { name, arguments: args } }) });
    const data = await response.json();
    if (data.error) throw new Error(data.error.message);
    const text = data.result.content[0].text;
    let value = text;
    try { value = JSON.parse(text); } catch { /* plain text */ }
    if (data.result.isError) { const error = new Error(typeof value === "string" ? value : JSON.stringify(value)); error.retry = /rate limit|busy|limit/i.test(text); throw error; }
    return value;
  }
  const pick = (list) => list[Math.floor(Math.random() * list.length)];
  async function bmExperiment() {
    const [quantity, qText] = pick(QUANTITIES);
    const [fb, fbText] = pick(FACTOR_BASES);
    const rows = [];
    for (const n of [8, 9, 10, 11, 12]) {
      const r = await mcpTool("explore", { quantity, factor_base: fb, n });
      const values = Object.entries(r).filter(([k]) => k === "value" || k.startsWith("seed")).map(([k, v]) => (k === "value" ? `${v}` : `${k}: ${v}`)).join(", ");
      rows.push(`n=${n}, k=${r.k}: ${values}`);
    }
    return { quantity, qText, fb, fbText, rows };
  }
  async function bmPropose(x, avoid) {
    const user = [
      "Field F_{2^n} (n = 8..16), curve Y^2 + XY = X^3 + 1.", `Factor base: ${x.fbText}.`, `Quantity: ${x.qText}.`, "", "Exact values:", ...x.rows, "",
      "Propose ONE precise conjecture about this quantity that should hold for every n in a range within 8..16 (the coordinator checks every n in the range, up to 16, not only those above).",
      "rhs is an integer expression in n and k using + - * // % ** and pow2(x), ceil_div(a, b), min(a, b), max(a, b).",
      "Prefer a general pattern (an exact formula or a tight bound) over restating one value.",
      avoid.length ? `Already refuted, do not repeat: ${avoid.join("; ")}` : "",
      "Reply with JSON: title, statement, relation (==, <=, >=, <, >), rhs, n_lo, n_hi."].filter((line) => line !== null).join("\n");
    const stream = $("llm-stream");
    stream.textContent = "";
    const started = performance.now();
    let tokens = 0, text = "", usage = null;
    const messages = [{ role: "system", content: "You are a careful mathematician who finds exact patterns in data. Reply with JSON only." },
      { role: "user", content: user }];
    const chunks = bm.kind === "cpu"
      ? await bm.engine.createChatCompletion({ messages, stream: true, temperature: 0.8, max_tokens: 320, chat_template_kwargs: { enable_thinking: false } })
      : await bm.engine.chat.completions.create({ messages, stream: true, stream_options: { include_usage: true }, temperature: 0.8, max_tokens: 320,
        response_format: { type: "json_object", schema: JSON.stringify(PROPOSAL_SCHEMA) }, extra_body: { enable_thinking: false } });
    for await (const chunk of chunks) {
      if (!bm.running) { if (bm.kind !== "cpu") bm.engine.interruptGenerate(); break; }
      const delta = chunk.choices && chunk.choices[0] && chunk.choices[0].delta && chunk.choices[0].delta.content;
      if (delta) { text += delta; tokens++; stream.textContent = text.replace(/<think>\s*(<\/think>)?\s*/g, "").trimStart(); }
      if (chunk.usage) usage = chunk.usage;
      const live = tokens / Math.max(0.05, (performance.now() - started) / 1000);
      if (tokens > 4) { bm.tps = live; $("llm-tps").textContent = tps(live); }
    }
    if (usage && usage.extra && usage.extra.decode_tokens_per_s) { bm.tps = usage.extra.decode_tokens_per_s; $("llm-tps").textContent = tps(bm.tps); }
    if (bm.tps && Date.now() - bm.reported > 15000) {
      bm.reported = Date.now();
      authed("/api/workers/profile", { throughput: { tokens_per_s: Math.round(bm.tps * 10) / 10 } }).catch(() => {});
    }
    const match = text.replace(/<think>[\s\S]*?(<\/think>|$)/g, "").match(/\{[\s\S]*\}/);
    if (!match) throw new Error("the model did not return JSON");
    return JSON.parse(match[0]);
  }
  function bmTally(status) {
    bm.tally.n++;
    if (bm.tally[status] !== undefined) bm.tally[status]++;
    for (const [key, id] of [["n", "llm-n"], ["falsified", "llm-refuted"], ["proved", "llm-proved"], ["survived", "llm-survived"], ["invalid", "llm-invalid"]]) $(id).textContent = int(bm.tally[key]);
  }
  async function bmLoop() {
    const avoid = [];
    while (bm.running) {
      try {
        bmState("exploring", "accent");
        const x = await bmExperiment();
        $("llm-task").replaceChildren(h("div", { class: "llm-io-label", title: `${x.fbText} · ${x.quantity}` }, h("b", {}, x.fbText), h("span", { class: "muted" }, ` · ${x.quantity}`)), h("pre", {}, x.rows.join("\n")));
        bmState("thinking", "accent");
        const p = await bmPropose(x, avoid.slice(-6));
        if (!bm.running) break;
        const lo = Math.min(16, Math.max(8, Number(p.n_lo) || 8)), hi = Math.min(16, Math.max(lo, Number(p.n_hi) || 12));
        // small models garble the operator ("====", "≤", "=<"): map it onto one the coordinator accepts
        const op = String(p.relation || "").replace(/\s/g, "").replace(/≤|=</g, "<=").replace(/≥|=>/g, ">=");
        p.relation = /<=/.test(op) ? "<=" : />=/.test(op) ? ">=" : /^<+$/.test(op) ? "<" : /^>+$/.test(op) ? ">" : "==";
        const conjecture = { title: String(p.title || "untitled").slice(0, 120), statement: String(p.statement || "").slice(0, 500), quantity: x.quantity,
          factor_base: x.fb, relation: p.relation, rhs: { expr: String(p.rhs || "") }, n_range: [lo, hi], B: 1 };
        bmState("checking", "warn");
        $("llm-verdict").replaceChildren(h("span", { class: "muted" }, "The coordinator is checking the claim…"));
        let verdict;
        for (;;) {
          try { verdict = await mcpTool("submit_conjecture", { conjecture }); break; } catch (error) {
            if (!error.retry || !bm.running) throw error;
            bmState("hourly limit", "warn");
            $("llm-verdict").replaceChildren(h("span", { class: "muted" }, "Hourly limit for hand-checked conjectures reached; retrying in a minute."));
            await new Promise((resolve) => setTimeout(resolve, 60000));
          }
        }
        bmTally(verdict.status);
        if (verdict.status === "falsified") avoid.push(conjecture.title);
        const tone = { proved: "ok", falsified: "info", survived: "warn", invalid: "bad" }[verdict.status] || "neutral";
        $("llm-verdict").replaceChildren(h("span", {}, badge(verdict.status), " ", h("b", {}, conjecture.title), ` · ${conjecture.relation} ${conjecture.rhs.expr}, n ${lo}–${hi}`,
          verdict.points ? h("span", { class: "good" }, ` · +${int(verdict.points)} points`) : null, verdict.note ? h("div", { class: "muted small" }, verdict.note) : null));
        $("llm-log").prepend(h("li", { class: `t-${tone}` }, badge(verdict.status), " ", verdict.id ? h("a", { class: "link", href: `#/conjectures/${verdict.id}` }, conjecture.title) : conjecture.title));
        while ($("llm-log").children.length > 8) $("llm-log").lastChild.remove();
        await new Promise((resolve) => setTimeout(resolve, 4000));
      } catch (error) {
        if (!bm.running) break;
        $("llm-verdict").replaceChildren(h("span", { class: "bad" }, `Round skipped: ${error.message}`));
        await new Promise((resolve) => setTimeout(resolve, 5000));
      }
    }
    bmState(bm.engine ? "loaded" : "idle", "neutral");
  }
  async function bmStart() {
    if (walker.running) { toast("Stop the rho walk first: it and the model share this device's GPU."); return; }
    const model = bmModel();
    await ensureIdentity();
    if (bm.loadedId !== model.id && model.cpu) {
      bm.busy = true; bmButton(); renderBrowserModels();
      $("llm-progress").hidden = false;
      bmState(bmCached.has(model.id) ? "loading" : "downloading", "accent");
      try {
        const lib = await import(WLLAMA);
        if (bm.engine && bm.kind === "cpu") await bm.engine.exit();
        bm.engine = new lib.Wllama({ default: "/static/vendor/wllama/4.0.0/wllama.wasm" });
        bm.kind = "cpu";
        await bm.engine.loadModelFromUrl(model.url, { n_ctx: 2048, n_gpu_layers: 0, progressCallback: ({ loaded, total }) => {
          $("llm-bar").style.width = `${total ? Math.round((100 * loaded) / total) : 0}%`;
          $("llm-progress-text").textContent = `${bmCached.has(model.id) ? "Loading" : "Downloading"} ${model.name}: ${(loaded / 1e6).toFixed(0)} of ${(total / 1e6).toFixed(0)} MB${bmCached.has(model.id) ? " from this browser's cache" : " (cached after the first time)"}`;
        } });
        bm.loadedId = model.id; bmCached.add(model.id);
        $("llm-progress-text").textContent = "";
      } catch (error) {
        bm.busy = false; bmButton(); renderBrowserModels(); bmState("error", "bad");
        $("llm-progress-text").textContent = `Could not load the model: ${(error && (error.message || String(error))) || "unknown error"}`;
        return;
      }
      bm.busy = false;
      $("llm-progress").hidden = true;
    }
    if (bm.loadedId !== model.id) {
      bm.busy = true; bmButton(); renderBrowserModels();
      $("llm-progress").hidden = false;
      bmState(bmCached.has(model.id) ? "loading" : "downloading", "accent");
      try {
        // q4f16 builds need the GPU's shader-f16 feature; without it use the q4f32 build of the same model
        const adapter = await navigator.gpu.requestAdapter({ powerPreference: "high-performance" });
        const modelId = adapter && adapter.features.has("shader-f16") ? model.id : model.id.replace("q4f16_1", "q4f32_1");
        const lib = await import(WEBLLM);
        if (bm.engine) { await (bm.kind === "cpu" ? bm.engine.exit() : bm.engine.unload()); bm.engine = null; }
        bm.kind = "webgpu";
        const worker = new Worker(asset("/static/llm-worker.js"), { type: "module" });
        bm.engine = await lib.CreateWebWorkerMLCEngine(worker, modelId, { initProgressCallback: (r) => {
          $("llm-bar").style.width = `${Math.round(100 * (r.progress || 0))}%`;
          $("llm-progress-text").textContent = r.text ? r.text.replace(/\s+/g, " ").slice(0, 140) : "";
        } });
        bm.loadedId = model.id; bmCached.add(model.id);
      } catch (error) {
        bm.busy = false; bmButton(); renderBrowserModels(); bmState("error", "bad");
        $("llm-progress-text").textContent = `Could not load the model: ${(error && (error.message || String(error))) || "unknown error"}`;
        return;
      }
      bm.busy = false;
      $("llm-progress").hidden = true;
    }
    authed("/api/workers/profile", { llm: model.name, llm_meta: { id: model.name, params: parseFloat(model.params), params_source: "declared",
      host: { local: true, declared: model.cpu ? `browser · CPU (${navigator.hardwareConcurrency || "?"} threads)` : `browser · WebGPU${walker.adapter ? ` · ${prettyGpu(walker.adapter)}` : ""}` } } }).catch(() => {});
    bm.running = true;
    $("llm-live").hidden = false; $("llm-io").hidden = false;
    bmButton(); renderBrowserModels();
    bmLoop().finally(() => { bm.running = false; bmButton(); renderBrowserModels(); });
  }
  function bmStop() {
    bm.running = false;
    if (bm.engine && bm.kind !== "cpu") bm.engine.interruptGenerate();
    bmButton(); renderBrowserModels();
  }
  function initBrowserModel() {
    renderBrowserModels();
    bmButton();
    probeGpu().then((result) => { bm.gpu = result.ok; bm.gpuReason = result.reason; renderBrowserModels(); bmButton(); bmCheckCache(); }); // no GPU: offer the CPU model
    $("llm-toggle").addEventListener("click", () => (bm.running ? bmStop() : bmStart().catch((error) => toast(error.message))));
  }

  const WALK_LABELS = ["Start contributing", "Stop"];
  function startWalking() {
    if (llmActive()) { toast("Stop the AI model first: it and the walk share this device's GPU."); return; }
    walker.running = true;
    setLabel($("walk-toggle"), WALK_LABELS, "Stop");
    renderBrowserModels(); bmButton();
    setWalkState("starting", "accent");
    walkLoop().catch((error) => {
      $("walk-message").textContent = error.message;
      setWalkState("error", "bad");
      stopWalking(false);
    });
  }
  function stopWalking(resetState = true) {
    walker.running = false;
    clearTimeout(walker.rest);
    if (walker.worker) { walker.worker.terminate(); walker.worker = null; }
    walker.ahead = null; // its worker is gone, so it would never resolve
    setLabel($("walk-toggle"), WALK_LABELS, "Start contributing");
    if (resetState) setWalkState("stopped", "neutral");
    renderBrowserModels(); bmButton();
  }

  const EXAMPLES = {
    "True: |V| = 2^k for the paper's factor base": { title: "Low-degree factor base has 2^k elements", quantity: "fb_size", relation: "==", kind: "lowdeg", k: "3", rhs_mode: "expr", expr: "pow2(k)", n_lo: 8, n_hi: 9 },
    "False: every target decomposes": { title: "Every target decomposes over the paper's factor base", quantity: "decomp2_count", relation: "==", kind: "lowdeg", k: "ceil(n/2)", rhs_mode: "expr", expr: "pow2(n)", n_lo: 8, n_hi: 10 },
    "Open question: shifted vs low-degree basis": { title: "Shifted bases never beat the low-degree basis", quantity: "decomp2_count", relation: "<=", kind: "shifted", k: "4", rhs_mode: "fb", kind2: "lowdeg", k2: "4", n_lo: 8, n_hi: 12 },
    "Frobenius twist preserves counts": { title: "Frobenius-twisted basis decomposes as many targets", quantity: "decomp2_count", relation: "==", kind: "frobenius", k: "3", power: 1, rhs_mode: "fb", kind2: "lowdeg", k2: "3", n_lo: 8, n_hi: 9 },
  };
  function fbSpec(kind, k, form) {
    const spec = { kind, k: /^\d+$/.test(String(k).trim()) ? Number(k) : String(k).trim() };
    if (kind === "shifted") spec.shift = Number(form ? form.shift.value : 1);
    if (kind === "frobenius") spec.power = Number(form ? form.power.value : 1);
    if (kind === "power_image") spec.exponent = Number(form ? form.exponent.value : 3);
    return spec;
  }
  function conjectureFromForm() {
    const f = $("conj-form").elements;
    const rhs = f.rhs_mode.value === "expr" ? { expr: f.expr.value.trim() } : { factor_base: fbSpec(f.kind2.value, f.k2.value, null) };
    const out = { title: f.title.value.trim() || "Untitled conjecture", statement: f.statement.value.trim(), quantity: f.quantity.value,
      factor_base: fbSpec(f.kind.value, f.k.value, f), B: 1, relation: f.relation.value, rhs, n_range: [Number(f.n_lo.value), Number(f.n_hi.value)] };
    if (f.quantity.value === "unsat_degree" || f.quantity.value === "decomp3_count") out.t = f.quantity.value === "decomp3_count" ? 3 : Number(f.t.value);
    return out;
  }
  function updateConjForm() {
    const f = $("conj-form").elements;
    for (const label of $("conj-form").querySelectorAll(".param")) label.hidden = label.dataset.for !== f.kind.value;
    for (const label of $("conj-form").querySelectorAll(".rhs-expr")) label.hidden = f.rhs_mode.value !== "expr";
    for (const label of $("conj-form").querySelectorAll(".rhs-fb")) label.hidden = f.rhs_mode.value !== "fb";
    $("conj-form").querySelector(".t-field").hidden = f.quantity.value !== "unsat_degree";
    $("conj-json").textContent = JSON.stringify(conjectureFromForm(), null, 1);
  }
  function loadExample(name) {
    const example = EXAMPLES[name];
    if (!example) return;
    const f = $("conj-form").elements;
    for (const [key, value] of Object.entries(example)) if (f[key]) f[key].value = value;
    f.statement.value = "";
    updateConjForm();
  }
  async function submitConjecture(event) {
    event.preventDefault();
    const box = $("conj-result");
    const button = $("conj-submit");
    button.disabled = true;
    box.hidden = false;
    box.className = "conj-result callout info";
    box.textContent = "The coordinator is checking your claim: exhaustive computation first, then a Lean proof if it survives. This takes a few seconds to a minute…";
    try {
      const result = await authed("/api/conjectures/evaluate", { conjecture: conjectureFromForm() });
      const tone = { proved: "ok", falsified: "info", invalid: "bad" }[result.status] || "warn";
      const text = { proved: "Proved in Lean.", falsified: "Refuted — a counterexample was found.", survived: "Survived every check but has no Lean proof yet.", open: "Not refuted, not proved.", invalid: "Not a valid conjecture." }[result.status] || result.status;
      box.className = `conj-result callout ${tone}`;
      box.replaceChildren(h("b", {}, text), " ", result.points ? `+${result.points} points. ` : "", result.note ? `${result.note}. ` : "",
        result.id ? h("a", { class: "link", href: `#/join/${result.id}` }, "Open the full record →") : null);
      refresh();
    } catch (error) {
      box.className = "conj-result callout bad";
      box.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }
  function dismissWelcome() {
    localStorage.setItem("dlog.welcome.dismissed", "1");
    $("welcome").hidden = true;
  }
  // lite mode: MCP connection --------------------------------------------------------
  const MCP_KEY = `dlog.mcp.${location.host}`;
  let mcpClient = "claude";
  function mcpConnection() { try { return JSON.parse(localStorage.getItem(MCP_KEY)); } catch { return null; } }
  function setMode(mode) {
    localStorage.setItem("dlog.contribute.mode", mode);
    $("lite-mode").hidden = mode !== "lite";
    $("pro-mode").hidden = mode !== "pro";
    for (const b of document.querySelectorAll(".mode-switch button")) b.setAttribute("aria-selected", String(b.dataset.mode === mode));
  }
  function renderMcp() {
    const conn = mcpConnection();
    $("mcp-plain-url").textContent = `${location.origin}/mcp`;
    $("mcp-wait").hidden = Boolean(conn);
    $("mcp-details").hidden = !conn;
    if (!conn) return;
    const url = `${location.origin}/mcp?key=${conn.key}`;
    const name = "discrete-log-research";
    const variants = {
      claude: ["In Claude (web or desktop): Settings → Connectors → Add custom connector. Name it, paste this URL, then enable it in a chat.", url],
      "claude-code": ["Run this in a terminal, then start Claude Code:", `claude mcp add --transport http ${name} "${url}"`],
      json: ["Add this to your MCP settings (Cursor: ~/.cursor/mcp.json · VS Code: .vscode/mcp.json under \"servers\"):", JSON.stringify({ mcpServers: { [name]: { url } } }, null, 2)],
      url: [`Connected as ${conn.handle} with ${conn.model}. Any MCP client that speaks Streamable HTTP can use:`, url],
    };
    const [howto, snippet] = variants[mcpClient];
    $("mcp-howto").textContent = howto;
    $("mcp-snippet").textContent = snippet;
    for (const b of document.querySelectorAll(".mcp-tabs button")) b.setAttribute("aria-selected", String(b.dataset.client === mcpClient));
  }
  async function createMcp(event) {
    event.preventDefault();
    const f = event.target.elements;
    const model = f.model.value.trim();
    try {
      const response = await fetch("/api/workers/register", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ contributor: f.handle.value.trim(), name: `mcp-${model.slice(0, 40)}`.replace(/\s+/g, "-"), capabilities: { mode: "mcp", llm: model, llm_params: f.params.value.trim() || null } }) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `HTTP ${response.status}`);
      localStorage.setItem(MCP_KEY, JSON.stringify({ key: data.token, handle: data.contributor, model }));
      renderMcp();
      toast("Connection created. Add it to your AI app (step 2).");
    } catch (error) { toast(error.message); }
  }

  function initContribute() {
    for (const b of document.querySelectorAll(".mode-switch button")) b.addEventListener("click", () => setMode(b.dataset.mode));
    checkGpu();
    setMode(localStorage.getItem("dlog.contribute.mode") || "lite");
    for (const b of document.querySelectorAll(".mcp-tabs button")) b.addEventListener("click", () => { mcpClient = b.dataset.client; renderMcp(); });
    $("mcp-form").addEventListener("submit", createMcp);
    $("mcp-copy").addEventListener("click", () => copy($("mcp-snippet").textContent));
    const saved = mcpConnection();
    if (saved) { $("mcp-form").elements.handle.value = saved.handle; $("mcp-form").elements.model.value = saved.model; }
    renderMcp();
    renderIdentity();
    $("identity-save").addEventListener("click", () => ensureIdentity().catch((error) => toast(error.message)));
    $("identity-reset").addEventListener("click", () => { stopWalking(); localStorage.removeItem(ID_KEY); $("handle").value = ""; renderIdentity(); });
    $("share-device").checked = localStorage.getItem("dlog.share.device") !== "0";
    $("device-summary").textContent = describeDevice(deviceInfo());
    $("share-device").addEventListener("change", reportDevice);
    power.init();
    initModelCombo();
    initBrowserModel();
    setLabel($("walk-toggle"), WALK_LABELS, "Start contributing");
    $("welcome-close").addEventListener("click", dismissWelcome);
    $("welcome-later").addEventListener("click", dismissWelcome);
    $("walk-toggle").addEventListener("click", () => { if (walker.running) stopWalking(); else startWalking(); });
    const select = $("conj-example");
    for (const name of Object.keys(EXAMPLES)) select.append(h("option", { value: name }, name));
    select.addEventListener("change", () => { loadExample(select.value); select.value = ""; });
    $("conj-form").addEventListener("input", updateConjForm);
    $("conj-form").addEventListener("change", updateConjForm);
    $("conj-form").addEventListener("submit", submitConjecture);
    updateConjForm();
    window.addEventListener("beforeunload", (event) => { if (walker.running) { event.preventDefault(); event.returnValue = ""; } });
  }

  // ------------------------------------------------------------------ boot
  function boot() {
    const name = document.documentElement.dataset.appName;
    if (name) { $("app-name").setAttribute("aria-label", `${name}, home`); document.title = name; }
    $("refresh").addEventListener("click", refresh);
    $("drawer-close").addEventListener("click", () => closeDrawer());
    $("scrim").addEventListener("click", () => closeDrawer());
    document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeDrawer(); });
    $("conj-search").addEventListener("input", (event) => { state.search = event.target.value; renderConjectures(); });
    $("join-form").addEventListener("input", updateJoin);
    $("join-form").addEventListener("submit", (event) => event.preventDefault());
    for (const button of document.querySelectorAll("[data-copy]")) button.addEventListener("click", () => copy($(button.dataset.copy).textContent.replace(/ \\\n\s+/g, " ")));
    window.addEventListener("hashchange", applyRoute);
    updateJoin();
    initTheme();
    $("refute-all").addEventListener("click", (e) => recheckAllRefutations(e.currentTarget));
    loadBuild();
    setInterval(loadBuild, 5 * 60 * 1000);
    initContribute();
    initAdmin();
    applyRoute();
    refresh();
    setInterval(() => { if (!document.hidden) refresh(); }, REFRESH_MS);
    setInterval(updateLive, 1000);
  }
  boot();
})();
