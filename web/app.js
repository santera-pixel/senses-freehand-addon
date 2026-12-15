/* Senses panel. Vanilla JS, no build step. */
(() => {
"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const human = (n) => { n = Number(n || 0); return n >= 1e6 ? (n / 1e6).toFixed(2) + "M" : n >= 1000 ? (n / 1000).toFixed(1) + "k" : String(Math.round(n)); };
function fmtDur(s) {
  s = Math.max(0, Math.round(Number(s) || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : m ? `${m}m ${String(x).padStart(2, "0")}s` : `${x}s`;
}
function fmtTs(s) {
  s = Math.max(0, Math.round(Number(s) || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}`;
}
function ago(ts) {
  const d = Math.max(0, (Date.now() / 1000) - ts);
  return d < 60 ? `${Math.round(d)}s ago` : d < 3600 ? `${Math.round(d / 60)}m ago` : d < 86400 ? `${Math.round(d / 3600)}h ago` : `${Math.round(d / 86400)}d ago`;
}
const ICON_FILM = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="3" y="5.5" width="18" height="13" rx="2"></rect><path d="M10 9.3v5.4l4.4-2.7L10 9.3Z" fill="currentColor" stroke="none"></path></svg>`;
const ICON_SOUND = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M4 10v4M8 6v12M12 8v8M16 4v16M20 9v6" stroke-linecap="round"></path></svg>`;

let S = null, CATALOG = [], INTENTS = {};
let openJobId = null, openJob = null, openUnit = 0;
let composer = { path: null, meta: null, intent: null, question: "", model: "auto", tier: null, mode: "auto", resolution: "low" };
let plan = null, planSeq = 0, planTimer = null, refreshSeq = 0;
let themePref = "auto";
try { themePref = localStorage.getItem("senses.theme") || "auto"; } catch (e) { /* private mode */ }
{ const fromUrl = new URLSearchParams(location.search).get("theme");
  if (fromUrl === "light" || fromUrl === "dark") themePref = fromUrl; }

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
  const r = await fetch(path, init);
  const data = await r.json().catch(() => ({}));
  if (!r.ok || data.ok === false) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}
function toast(text, kind = "") {
  const el = document.createElement("div");
  el.className = "toast " + kind; el.textContent = text;
  $("toasts").appendChild(el);
  setTimeout(() => el.remove(), 3200);
}
const modelOf = (id) => (S && S.models.find((m) => m.id === id)) || CATALOG.find((m) => m.id === id) || { short: id, name: id };
const intentOf = (k) => (INTENTS[k] || { label: k, verb: k, blurb: "", kinds: [] });

/* ---- theme ------------------------------------------------------------------------------ */
function applyTheme() {
  const root = document.documentElement;
  if (themePref === "auto") root.removeAttribute("data-theme"); else root.setAttribute("data-theme", themePref);
  const next = themePref === "auto" ? "light" : themePref === "light" ? "dark" : "auto";
  $("theme-btn").textContent = `Theme: ${themePref}`;
  $("theme-btn").title = `Page theme is ${themePref}. Click for ${next}.`;
}
$("theme-btn").addEventListener("click", () => {
  themePref = themePref === "auto" ? "light" : themePref === "light" ? "dark" : "auto";
  try { localStorage.setItem("senses.theme", themePref); } catch (e) { /* not kept */ }
  applyTheme();
});

/* ---- state ------------------------------------------------------------------------------ */
async function refresh() {
  const seq = ++refreshSeq;
  try {
    const data = await api("/api/state");
    if (seq !== refreshSeq) return;
    S = data; CATALOG = data.catalog || []; INTENTS = data.intents || {};
    renderTop(); renderConnect(); renderLimits(); renderUsage(); renderJobs(); renderComposerChrome();
    tickClock();
    if (openJobId) refreshOpenJob();
  } catch (e) { /* keep the last view; the next tick retries */ }
}
function scheduleRefresh(delay = 150) {
  clearTimeout(scheduleRefresh._t);
  scheduleRefresh._t = setTimeout(refresh, delay);
}
function connectSSE() {
  try {
    const es = new EventSource("/api/events");
    es.onmessage = () => scheduleRefresh(120);
  } catch (e) { setInterval(refresh, 5000); }
}
function renderTop() {
  const c = S.config, conn = $("conn-state");
  conn.classList.toggle("ok", !!c.has_key && S.api.ok);
  conn.classList.toggle("bad", !!c.has_key && !S.api.ok);
  $("key-text").textContent = c.has_key
    ? (S.api.ok ? `Connected (key ends ${String(c.key_hint).slice(-4)})` : "Key rejected")
    : "No API key";
  conn.title = c.has_key ? (S.api.ok ? "The Gemini API key is saved on this machine" : S.api.message) : "No Gemini API key yet";
  $("demo-chip").hidden = !S.app.demo;
  document.body.classList.toggle("embed", new URLSearchParams(location.search).has("embed"));
}
function tickClock() {
  if (!S) return;
  const left = Math.max(0, S.pt_reset_in_s - (Date.now() / 1000 - S.app.now));
  $("reset-in").textContent = fmtDur(left);
}

/* ---- connect card ----------------------------------------------------------------------- */
function renderConnect() {
  $("connect-card").hidden = !!S.config.has_key;
}
$("connect-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const key = $("key-input").value.trim();
  const hint = $("connect-hint");
  if (!key) { hint.textContent = "Paste the key first."; hint.classList.add("err"); return; }
  try {
    await api("/api/config", { method: "POST", body: { api_key: key } });
    $("key-input").value = ""; hint.classList.remove("err");
    hint.innerHTML = 'Saved. <a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener">aistudio.google.com/apikey</a>';
    toast("API key saved"); refresh();
  } catch (e) { hint.textContent = e.message; hint.classList.add("err"); }
});

/* ---- limits table ----------------------------------------------------------------------- */
function limitRow(m) {
  const lim = m.limits, used = m.used, rem = m.remaining;
  const busy = m.in_flight > 0, out = rem.rpd <= 0;
  const waiting = !busy && !out && m.next_slot_s != null && m.next_slot_s > 1;
  let state;
  if (busy) state = `<span class="st-busy">${m.in_flight} running</span>`;
  else if (out) state = `<span class="st-out">out for today</span>`;
  else if (waiting) state = `<span class="st-wait">in ${esc(fmtDur(m.next_slot_s))}</span>`;
  else state = `<span class="st-ready">ready</span>`;
  const leftPct = lim.rpd ? Math.max(0, Math.min(100, 100 * rem.rpd / lim.rpd)) : 0;
  const usedPct = lim.tpm ? Math.max(0, Math.min(100, 100 * used.tpm / lim.tpm)) : 0;
  const pool = m.tier === "deep" ? "Deep" : m.tier === "scan" ? "Fast" : "Speech";
  return `<tr${out ? ' class="exhausted"' : ""}>
    <th scope="row">${esc(m.name)}<span class="id">${esc(m.id)}</span></th>
    <td class="pool">${pool}</td>
    <td><span class="num">${rem.rpd} of ${lim.rpd} left</span><span class="bar${out ? " hot" : ""}" aria-hidden="true"><i style="width:${leftPct.toFixed(0)}%"></i></span></td>
    <td><span class="num">${human(used.tpm)} of ${human(lim.tpm)}</span><span class="bar${usedPct >= 95 ? " hot" : ""}" aria-hidden="true"><i style="width:${usedPct.toFixed(0)}%"></i></span></td>
    <td>${state}</td>
  </tr>`;
}
function renderLimits() {
  $("limits-body").innerHTML = S.models.map(limitRow).join("");
}

/* ---- usage chart ------------------------------------------------------------------------ */
function renderUsage() {
  const t = S.totals;
  $("usage-note").textContent = `What Senses has spent today: ${t.requests_today} request${t.requests_today === 1 ? "" : "s"}, ` +
    `${human(t.tokens_today)} tokens, ${t.media_s_today >= 60 ? fmtDur(t.media_s_today) : Math.round(t.media_s_today) + "s"} of media analysed, ` +
    `${t.jobs_done_today} job${t.jobs_done_today === 1 ? "" : "s"} finished.`;
  const span = 60, W = 600, H = 100;
  const nowMin = Math.floor(S.app.now / 60) * 60, first = nowMin - (span - 1) * 60;
  const buckets = new Array(span).fill(0);
  for (const a of S.activity) {
    const i = Math.round((a.ts - first) / 60);
    if (i >= 0 && i < span) buckets[i] += a.tokens;
  }
  const max = Math.max(0, ...buckets);
  const bw = W / span;
  let bars = "";
  for (let i = 0; i < span; i++) {
    const v = buckets[i];
    if (!v) continue;
    const h = Math.max(1.5, (v / max) * (H - 3));
    bars += `<rect class="bar-rect" x="${(i * bw + 0.6).toFixed(2)}" y="${(H - h).toFixed(2)}" width="${(bw - 1.2).toFixed(2)}" height="${h.toFixed(2)}"><title>${esc(human(v))} tokens per minute</title></rect>`;
  }
  $("flow-chart").innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" ` +
    `aria-label="Bar chart of tokens per minute for the last 60 minutes; tallest minute ${max ? human(max) : 0} tokens">` +
    `<line class="axis-line" x1="0" y1="${H - 0.5}" x2="${W}" y2="${H - 0.5}"></line>${bars}</svg>`;
  $("flow-caption").innerHTML = max
    ? `<span>One bar per minute. The tallest bar is <b>${esc(human(max))}</b> tokens.</span><span>Left is 60 minutes ago, right is now.</span>`
    : `<span>Nothing was sent in the last hour.</span><span>Left is 60 minutes ago, right is now.</span>`;
}

/* ---- composer --------------------------------------------------------------------------- */
function renderDrop() {
  const m = composer.meta;
  $("drop-empty").hidden = !!m;
  $("drop-chosen").hidden = !m;
  if (!m) return;
  const preview = m.kind === "audio"
    ? (m.wave_url ? `<img class="wave" src="${esc(m.wave_url)}" alt="Waveform of ${esc(m.name)}" width="640" height="88">` : ICON_SOUND)
    : (m.poster_url ? `<img src="${esc(m.poster_url)}" alt="Poster frame of ${esc(m.name)}" width="640" height="360">` : ICON_FILM);
  const bits = [m.kind === "video" ? "Video" : m.kind === "audio" ? "Audio" : "Image", fmtTs(m.duration), human(m.size) + "B"];
  if (m.width) bits.push(`${m.width} by ${m.height}`);
  if (m.kind !== "audio" && m.has_audio === false) bits.push("no audio");
  $("drop-chosen").innerHTML = `<span class="preview">${preview}</span>
    <span class="file-line"><b title="${esc(m.path)}">${esc(m.name)}</b><button type="button" class="link-btn" id="clear-media">Choose another</button></span>
    <span class="file-meta">${esc(bits.join(" · "))}</span>`;
  $("clear-media").onclick = (ev) => { ev.stopPropagation(); clearMedia(); };
}
function clearMedia() {
  composer.path = null; composer.meta = null; composer.intent = null; plan = null;
  $("path-input").value = "";
  renderDrop(); renderIntents(); updateOptionStates(); renderPlanBox(); updateRunState();
}
function renderIntents() {
  const kind = composer.meta ? composer.meta.kind : null;
  const keys = Object.keys(INTENTS);
  if (kind && composer.intent && !((INTENTS[composer.intent] || {}).kinds || []).includes(kind)) composer.intent = null;
  $("intent-row").innerHTML = keys.map((k) => {
    const it = INTENTS[k]; const ok = !kind || (it.kinds || []).includes(kind);
    return `<button type="button" class="intent-btn" data-intent="${k}" aria-pressed="${composer.intent === k}" ${ok ? "" : "disabled"} title="${esc(it.blurb || "")}">${esc(it.label)}</button>`;
  }).join("");
  $("question").placeholder = composer.intent === "ask"
    ? "Your question about this media. The answer cites timestamps."
    : composer.intent === "transcribe" ? "Transcribe uses no prompt."
    : "Optional: what should the model pay attention to?";
}
function updateOptionStates() {
  if (!composer.tier) composer.tier = (S && S.config && S.config.default_tier) || "scan";
  const kind = composer.meta ? composer.meta.kind : "video";
  const model = composer.model;
  const auto = model === "auto";
  $("opt-model").value = model; $("opt-tier").value = composer.tier;
  $("opt-mode").value = composer.mode; $("opt-resolution").value = composer.resolution;
  $("opt-tier").disabled = !auto; $("opt-tier-wrap").classList.toggle("off", !auto);
  const md = auto ? null : modelOf(model);
  const canAgentic = kind === "video" && (auto || (md && md.agentic));
  const modeOff = !canAgentic || ["listen", "transcribe"].includes(composer.intent);
  $("opt-mode").disabled = modeOff; $("opt-mode-wrap").classList.toggle("off", modeOff);
  const resOff = kind !== "video" || modeOff || composer.mode === "agentic" || model === "gemini-transcribe-1";
  $("opt-resolution").disabled = resOff; $("opt-res-wrap").classList.toggle("off", resOff);
}
function renderComposerChrome() {
  const sel = $("opt-model");
  const html = [`<option value="auto">Auto (best ready)</option>`]
    .concat(CATALOG.map((m) => `<option value="${esc(m.id)}">${esc(m.short)} (${m.free.rpd}/day)</option>`)).join("");
  if (sel.dataset.html !== html) { sel.innerHTML = html; sel.dataset.html = html; }
  renderIntents(); updateOptionStates(); updateRunState();
  if (composer.meta) schedulePlan();
}
function renderPlanBox() {
  const box = $("plan-box");
  if (!composer.meta) { box.className = "plan idle"; box.textContent = "Choose a file to see the plan."; return; }
  if (!plan) { box.className = "plan idle"; box.textContent = "Checking the limits..."; return; }
  const s = plan;
  if (!s.feasible) {
    box.className = "plan bad";
    const reset = s.retry_at ? ` Limits reset in ${fmtDur(Math.max(0, s.retry_at - Date.now() / 1000))}.` : "";
    const cands = (s.candidates || []).map((c) => `${c.short}: ${c.reason}`).join(", ");
    box.innerHTML = `No pool has room for this right now.${esc(reset)}<span class="sub">${esc(cands)}</span>`;
    return;
  }
  const wait = s.starts_in_s > 1;
  box.className = "plan" + (wait ? " wait" : "");
  const shape = [s.send_kind];
  if (s.send_kind === "video") shape.push(s.mode === "agentic" ? "agentic" : "static", `${s.resolution} resolution`);
  if (s.chunk_count > 1) shape.push(`${s.chunk_count} excerpts`);
  const pool = (s.pool || []).map((p) => p.short).join(", ");
  box.innerHTML = `About <b>${esc(human(s.total_est))} tokens</b>, ${s.chunk_count} request${s.chunk_count > 1 ? "s" : ""}, ${esc(s.model_name)}, ` +
    `${wait ? `starts in ${esc(fmtDur(s.starts_in_s))}` : "starts now"}, about ${esc(fmtDur(s.eta_s))}.` +
    `<span class="sub">${esc(shape.join(", "))}${pool ? ". Pools: " + esc(pool) : ""}</span>`;
}
function readInputs() {
  composer.model = $("opt-model").value;
  composer.tier = $("opt-tier").value;
  composer.mode = $("opt-mode").value;
  composer.resolution = $("opt-resolution").value;
  composer.question = $("question").value;
}
function updateRunState() {
  readInputs();
  const askNeedsQ = composer.intent === "ask" && !composer.question.trim();
  let why = "", label = "";
  if (!composer.meta) why = "Choose a file first";
  else if (!composer.intent) why = "Choose what you want from it";
  else if (!S || !S.config.has_key) why = "Add a Gemini API key first";
  else if (askNeedsQ) why = "Type a question first";
  if (why) label = why;
  else {
    const video = composer.meta.kind === "video";
    const words = {
      watch: "Watch this video", ask: video ? "Ask about this video" : "Ask about this audio",
      listen: video ? "Listen to this video" : "Listen to this audio",
      transcribe: video ? "Transcribe this video's audio" : "Transcribe this audio",
    };
    label = words[composer.intent] || "Run";
  }
  const btn = $("run-btn");
  btn.disabled = !!why; btn.title = why;
  btn.textContent = label;
}

async function computePlan() {
  const seq = ++planSeq;
  readInputs();
  if (!composer.meta || !composer.intent) { plan = null; renderPlanBox(); updateRunState(); return; }
  try {
    const r = await api("/api/plan", { method: "POST", body: {
      media_path: composer.path, intent: composer.intent, question: composer.question, model: composer.model,
      tier: composer.tier, mode: composer.mode, resolution: composer.resolution } });
    if (seq !== planSeq) return;
    plan = r.summary; renderPlanBox(); updateRunState();
  } catch (e) {
    if (seq !== planSeq) return;
    plan = null; const box = $("plan-box"); box.className = "plan bad"; box.textContent = e.message;
  }
}
function schedulePlan() { clearTimeout(planTimer); planTimer = setTimeout(computePlan, 240); }

/* ---- composer interactions -------------------------------------------------------------- */
let picker = null;
function openPicker() {
  if (!picker) {
    picker = document.createElement("input");
    picker.type = "file"; picker.hidden = true;
    picker.accept = "video/*,audio/*,image/*,.mkv,.flac,.wav,.m4a,.opus,.aiff";
    document.body.appendChild(picker);
    picker.addEventListener("change", () => { if (picker.files && picker.files[0]) uploadFile(picker.files[0]); picker.value = ""; });
  }
  picker.click();
}
async function uploadFile(file) {
  toast(`Uploading ${file.name}...`);
  try {
    const r = await fetch("/api/upload?name=" + encodeURIComponent(file.name), { method: "PUT", body: file });
    const d = await r.json();
    if (!r.ok || d.ok === false) throw new Error(d.error || "upload failed");
    await loadPath(d.path);
  } catch (e) { toast(e.message, "err"); }
}
async function loadPath(rawPath) {
  const path = String(rawPath || "").trim().replace(/^"|"$/g, "");
  if (!path) return;
  try {
    const meta = await api("/api/media/meta?path=" + encodeURIComponent(path));
    composer.path = meta.path; composer.meta = meta; plan = null;
    composer.intent = meta.suggested_intent || "watch";
    $("path-input").value = meta.path;
    renderDrop(); renderIntents(); updateOptionStates(); renderPlanBox();
    computePlan();
  } catch (e) { toast(e.message, "err"); }
}
$("drop").addEventListener("click", () => { if (!composer.meta) openPicker(); });
$("drop").addEventListener("keydown", (ev) => {
  if ((ev.key === "Enter" || ev.key === " ") && ev.target === $("drop")) { ev.preventDefault(); if (!composer.meta) openPicker(); }
});
let dragDepth = 0;
window.addEventListener("dragenter", (ev) => { if (ev.dataTransfer && [...ev.dataTransfer.types].includes("Files")) { dragDepth++; $("drop").classList.add("over"); } });
window.addEventListener("dragover", (ev) => { if (ev.dataTransfer && [...ev.dataTransfer.types].includes("Files")) ev.preventDefault(); });
window.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) $("drop").classList.remove("over"); });
window.addEventListener("drop", (ev) => {
  if (!ev.dataTransfer || !ev.dataTransfer.files || !ev.dataTransfer.files.length) return;
  ev.preventDefault(); dragDepth = 0; $("drop").classList.remove("over");
  uploadFile(ev.dataTransfer.files[0]);
});
$("path-input").addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); loadPath($("path-input").value); } });
$("intent-row").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-intent]");
  if (!b || b.disabled) return;
  composer.intent = b.dataset.intent;
  renderIntents(); updateOptionStates(); readInputs(); updateRunState(); schedulePlan();
});
for (const id of ["opt-model", "opt-tier", "opt-mode", "opt-resolution"]) {
  $(id).addEventListener("change", () => { readInputs(); updateOptionStates(); updateRunState(); schedulePlan(); });
}
$("question").addEventListener("input", () => { readInputs(); updateRunState(); });
$("composer").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  readInputs();
  if ($("run-btn").disabled) return;
  $("run-btn").disabled = true;
  try {
    const r = await api("/api/jobs", { method: "POST", body: {
      media_path: composer.path, intent: composer.intent, question: composer.question, model: composer.model,
      tier: composer.tier, mode: composer.mode, resolution: composer.resolution } });
    toast(`Added to the queue (${r.job.id})`);
    composer.question = ""; $("question").value = "";
    updateRunState(); schedulePlan(); refresh();
  } catch (e) { toast(e.message, "err"); updateRunState(); }
});
window.addEventListener("keydown", (ev) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((ev.target && ev.target.tagName) || "");
  if (ev.key === "Escape") { closeDrawer(); const dlg = $("settings-dialog"); if (dlg.open) dlg.close(); return; }
  if (typing || ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const idx = ["1", "2", "3", "4"].indexOf(ev.key);
  if (idx >= 0) {
    const k = Object.keys(INTENTS)[idx], it = INTENTS[k];
    if (k && composer.meta && (it.kinds || []).includes(composer.meta.kind)) {
      composer.intent = k; renderIntents(); updateOptionStates(); readInputs(); updateRunState(); schedulePlan();
    }
  }
});

/* ---- jobs list -------------------------------------------------------------------------- */
function thumbImg(j) {
  const h = esc((j.hash || "").slice(0, 16));
  if (j.kind === "video") return `<img src="/api/thumb/${h}.jpg" alt="" width="96" height="54" loading="lazy" onerror="this.remove()">`;
  if (j.kind === "audio") return `<img class="wave" src="/api/thumb/${h}.wave.png" alt="" width="96" height="54" loading="lazy" onerror="this.remove()">`;
  return "";
}
function statusText(j) {
  if (j.status === "running") return "running" + (j.chunks_total > 1 ? `, ${j.chunks_done} of ${j.chunks_total} done` : "");
  if (j.status === "waiting") return j.wait_until ? `waiting, starts in ${fmtDur(Math.max(0, j.wait_until - Date.now() / 1000))}` : "waiting";
  if (j.status === "partial") return `partial, ${j.chunks_done} of ${j.chunks_total} done`;
  return j.status;
}
function jobRow(j) {
  const md = j.model ? modelOf(j.model) : null;
  const tokens = j.usage && (j.usage.tokens_in || j.usage.tokens_out)
    ? `${human(j.usage.tokens_in)} tokens in, ${human(j.usage.tokens_out)} out` : `about ${human(j.tokens_est)} tokens`;
  const bits = [intentOf(j.intent).label, md ? md.short : "auto pool", fmtTs(j.duration), tokens];
  if (["done", "partial"].includes(j.status)) bits.push(`took ${fmtDur(j.elapsed_s)}`);
  bits.push(ago(j.created));
  return `<button class="job" type="button" data-id="${esc(j.id)}">
    <span class="thumb">${j.kind === "audio" ? ICON_SOUND : ICON_FILM}${thumbImg(j)}</span>
    <span class="job-main">
      <span class="job-title">${esc(j.name)}</span>
      <span class="job-meta">${esc(bits.join(" · "))}</span>
    </span>
    <span class="job-status" data-s="${esc(j.status)}">${esc(statusText(j))}</span>
  </button>`;
}
function renderJobs() {
  const jobs = S.jobs || [], box = $("jobs");
  const active = jobs.filter((j) => ["queued", "waiting", "running"].includes(j.status)).length;
  $("jobs-sub").textContent = jobs.length
    ? `${jobs.length} total, ${active} active. Open a row to see what was sent to the model and what it returned.` : "";
  if (!jobs.length) {
    box.innerHTML = `<p class="jobs-empty">No jobs yet. Drop a file above, or run <code>senses watch clip.mp4</code> in a terminal.</p>`;
    return;
  }
  box.innerHTML = jobs.map(jobRow).join("");
  box.querySelectorAll(".job").forEach((el) => { el.onclick = () => openDetail(el.dataset.id); });
}

/* ---- detail drawer ---------------------------------------------------------------------- */
function renderMarkdown(text) {
  const lines = String(text || "").split(/\r?\n/);
  const inline = (s) => esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\[(\d{1,2}:\d{2}(?::\d{2})?)\]/g, '<span class="ts">$1</span>');
  let html = "", inList = false;
  for (const raw of lines) {
    const line = raw.replace(/\s+$/, "");
    let m;
    if ((m = line.match(/^#{1,6}\s+(.*)$/))) {
      if (inList) { html += "</ul>"; inList = false; }
      html += `<h4>${inline(m[1])}</h4>`; continue;
    }
    if ((m = line.match(/^\s*[-*]\s+(.*)$/))) {
      if (!inList) { html += "<ul>"; inList = true; }
      html += `<li>${inline(m[1])}</li>`; continue;
    }
    if (/^\s*---+\s*$/.test(line)) { if (inList) { html += "</ul>"; inList = false; } html += "<hr>"; continue; }
    if (!line.trim()) { if (inList) { html += "</ul>"; inList = false; } continue; }
    if (inList) { html += "</ul>"; inList = false; }
    html += `<p>${inline(line)}</p>`;
  }
  if (inList) html += "</ul>";
  return html || `<p>Nothing was returned.</p>`;
}
function askedBlock(req) {
  if (!req) return `<p class="pending-note">Nothing has been sent yet. The request is built when the limit window opens.</p>`;
  const items = (req.input || []).map((it) => {
    if (it.type === "text") return `<div class="asked-item"><div class="asked-label">Prompt</div><div class="asked-text">${esc(it.text)}</div></div>`;
    const tags = [it.type, it.mime_type, it.processing, it.resolution ? `${it.resolution} resolution` : ""].filter(Boolean);
    return `<div class="asked-item"><div class="asked-label">Media</div><div class="pill-list">${tags.map((x) => `<span class="tag">${esc(x)}</span>`).join("")}</div></div>`;
  }).join("");
  const sys = req.system_instruction
    ? `<div class="asked-item"><div class="asked-label">System instruction</div><div class="asked-text sys">${esc(req.system_instruction)}</div></div>` : "";
  return sys + items;
}
function unitBody(j, u, idx) {
  const md = modelOf(u.model || j.model);
  const dl = `<dl class="dl">
      <div><dt>Input tokens</dt><dd>${esc(u.tokens_in != null ? human(u.tokens_in) : "about " + human(u.tokens_est))}</dd></div>
      <div><dt>Output tokens</dt><dd>${esc(human(u.tokens_out || 0))}</dd></div>
      <div><dt>Thought tokens</dt><dd>${esc(human(u.thought || 0))}</dd></div>
      <div><dt>Tool tokens</dt><dd>${esc(human(u.tool || 0))}</dd></div>
      <div><dt>Route</dt><dd>${esc(u.execution || "not sent")}${u.poll_count ? `, ${u.poll_count} poll${u.poll_count > 1 ? "s" : ""}` : ""}</dd></div>
      <div><dt>Time</dt><dd>${u.duration_s ? esc(fmtDur(u.duration_s)) : "not finished"}</dd></div>
    </dl>`;
  let described = "";
  if (u.status === "done") described = `<div class="prose">${renderMarkdown(u.text)}</div>`;
  else if (u.status === "failed") described = `<p class="plan bad" style="display:inline-block">${esc(u.error || "The request failed.")}</p>`;
  else if (u.status === "cancelled") described = `<p class="pending-note">Cancelled.</p>`;
  else {
    const wait = j.wait_until ? ` The slot opens in ${fmtDur(Math.max(0, j.wait_until - Date.now() / 1000))}.` : "";
    described = `<p class="pending-note"><b>${esc(j.detail || "Working")}.</b>${esc(wait)}</p>`;
  }
  const raw = u.has_raw ? `<details class="d-block" data-raw="${idx}"><summary>Raw response JSON</summary><pre class="raw-pre" data-raw-pre="${idx}">Loading...</pre></details>` : "";
  return `<div class="d-block"><h3>Sent to the model</h3>
      <div class="pill-list" style="margin-bottom:8px"><span class="tag strong">${esc(md.name)}</span></div>
      ${askedBlock(u.request)}</div>
    <div class="d-block"><h3>Returned</h3>${described}</div>
    <div class="d-block"><h3>Tokens and timing</h3>${dl}</div>${raw}`;
}

function planLine(j) {
  const p = j.plan || {};
  const out = [];
  if (p.chunk_count) out.push(`<b>${esc(p.model_name || p.model)}</b>, ${p.chunk_count} request${p.chunk_count > 1 ? "s" : ""}, about ${esc(human(p.total_est))} tokens, ${esc(p.mode)}, ${esc(p.send_kind)}`);
  if (j.chunks_total > 1) out.push((j.units || []).map((u) => `Excerpt ${u.index + 1}: ${fmtTs(u.start)} to ${fmtTs(u.end)}, ${human(u.tokens_est)} tokens${u.status !== "pending" ? ", " + u.status : ""}`).join("<br>"));
  return out.join("<br>") || "No plan recorded.";
}
function renderDetail(j) {
  const d = $("drawer");
  const units = j.units || [];
  if (openUnit >= units.length) openUnit = 0;
  const u = units[openUnit] || {};
  const sub = [intentOf(j.intent).label, fmtTs(j.duration), human(j.size) + "B", j.id, ago(j.created)].join(" · ");
  const tabs = units.length > 1 ? `<div class="unit-tabs" role="tablist" aria-label="Excerpts">${units.map((x, i) =>
    `<button type="button" role="tab" class="tab${x.status === "failed" ? " failed" : ""}" aria-selected="${i === openUnit}" data-unit="${i}">Excerpt ${i + 1}, ${esc(x.status)}</button>`).join("")}</div>` : "";
  const busy = ["queued", "waiting", "running"].includes(j.status);
  const acts = [
    j.error ? `<p class="plan bad" style="flex-basis:100%">${esc(j.error)}</p>` : "",
    `<button class="btn" data-act="copy" type="button">Copy text</button>`,
    busy ? `<button class="btn" data-act="cancel" type="button">Cancel</button>` : "",
    !busy && j.status !== "done" ? `<button class="btn" data-act="retry" type="button">Retry failed excerpts</button>` : "",
    !busy ? `<button class="btn danger" data-act="delete" type="button">Delete</button>` : "",
  ].join("");
  d.innerHTML = `<div class="d-head"><span class="d-status" data-s="${esc(j.status)}">${esc(statusText(j))}</span><span class="grow"></span>
      <button class="btn" data-act="close" type="button">Close</button></div>
    <h2 class="d-title">${esc(j.name)}</h2>
    <p class="d-sub">${esc(sub)}</p>
    <div class="d-block"><h3>Plan</h3><p class="d-line">${planLine(j)}</p></div>
    ${tabs}${unitBody(j, u, openUnit)}
    <div class="d-actions">${acts}</div>`;
  d.querySelectorAll(".tab").forEach((b) => { b.onclick = () => { openUnit = Number(b.dataset.unit); renderDetail(j); }; });
  d.querySelectorAll("details[data-raw]").forEach((det) => det.addEventListener("toggle", async () => {
    if (!det.open) return;
    const pre = det.querySelector("[data-raw-pre]");
    if (pre.dataset.loaded) return;
    try { const r = await fetch(`/api/jobs/${j.id}/raw/${det.dataset.raw}`); pre.textContent = await r.text(); pre.dataset.loaded = "1"; }
    catch (e) { pre.textContent = "Could not load the raw response."; }
  }));
  d.querySelectorAll("[data-act]").forEach((b) => { b.onclick = () => detailAction(b.dataset.act, j); });
}
async function openDetail(id, unit = 0) {
  openJobId = id; openUnit = unit;
  const d = $("drawer");
  d.hidden = false; $("scrim").hidden = false;
  requestAnimationFrame(() => { d.classList.add("open"); $("scrim").classList.add("open"); });
  await refreshOpenJob();
}
async function refreshOpenJob() {
  if (!openJobId) return;
  try {
    const j = await api(`/api/jobs/${openJobId}`);
    if (openJobId !== j.id) return;
    openJob = j; renderDetail(j);
  } catch (e) { /* the job was deleted elsewhere */ }
}
function closeDrawer() {
  if (!openJobId) return;
  openJobId = null; openJob = null;
  $("drawer").classList.remove("open"); $("scrim").classList.remove("open");
  setTimeout(() => { if (!openJobId) { $("drawer").hidden = true; $("scrim").hidden = true; } }, 220);
}
$("scrim").addEventListener("click", closeDrawer);
async function detailAction(act, j) {
  try {
    if (act === "close") return closeDrawer();
    if (act === "copy") {
      const text = (j.units || []).map((u) => u.text || "").filter(Boolean).join("\n\n");
      try { await navigator.clipboard.writeText(text); toast("Text copied"); }
      catch (e) { toast("The browser blocked the clipboard", "err"); }
      return;
    }
    if (act === "retry") { await api(`/api/jobs/${j.id}/retry`, { method: "POST", body: {} }); toast("Retrying the failed excerpts"); }
    if (act === "cancel") { await api(`/api/jobs/${j.id}/cancel`, { method: "POST", body: {} }); toast("Cancelling"); }
    if (act === "delete") { await api(`/api/jobs/${j.id}`, { method: "DELETE" }); toast("Job deleted"); closeDrawer(); }
    await refresh(); refreshOpenJob();
  } catch (e) { toast(e.message, "err"); }
}

/* ---- settings dialog -------------------------------------------------------------------- */
function openSettings() {
  const dlg = $("settings-dialog");
  const rows = S.models.map((m) => `<div class="set-limit"><span class="lbl" title="${esc(m.id)}">${esc(m.short)}</span>
      <input type="number" min="1" aria-label="${esc(m.short)}: requests per minute" data-lim="${esc(m.id)}" data-k="rpm" value="${m.limits.rpm}">
      <input type="number" min="1" aria-label="${esc(m.short)}: tokens per minute" data-lim="${esc(m.id)}" data-k="tpm" value="${m.limits.tpm}">
      <input type="number" min="1" aria-label="${esc(m.short)}: requests per day" data-lim="${esc(m.id)}" data-k="rpd" value="${m.limits.rpd}"></div>`).join("");
  dlg.innerHTML = `<div class="set-head"><h2>Settings</h2><button class="btn" data-close type="button">Close</button></div>
    <div class="set-sec"><h3>Gemini API key</h3>
      <p>The key is stored in <code>senses/state/config.json</code> on this machine and sent only to the Gemini API. After saving, Senses shows the last four characters.</p>
      <form class="set-row" id="set-key-form" autocomplete="off"><input class="input" type="password" id="set-key" placeholder="${S.config.has_key ? "Replace key (current " + esc(S.config.key_hint) + ")" : "Paste your key"}" spellcheck="false" autocomplete="off" aria-label="New Gemini API key"><button class="primary" type="submit">Save key</button></form></div>
    <div class="set-sec"><h3>Free-tier limits per model</h3>
      <p>These are the defaults reported for the free tier. Replace them with the numbers your AI Studio rate-limit page shows for this project.</p>
      <div class="set-limits"><div class="set-limit"><span class="hdr">Model</span><span class="hdr">Requests / min</span><span class="hdr">Tokens / min</span><span class="hdr">Requests / day</span></div>${rows}</div></div>
    <div class="set-sec"><h3>Background polls</h3>
      <label class="check"><input type="checkbox" id="set-polls" ${S.config.count_polls ? "checked" : ""}> Count background polls as requests. Polling a background job appears to use quota, so counting them keeps these numbers on the safe side.</label></div>
    <div class="set-actions"><button class="primary" id="set-save" type="button">Save limits</button><button class="btn" data-close type="button">Cancel</button></div>`;
  dlg.querySelectorAll("[data-close]").forEach((b) => { b.onclick = () => dlg.close(); });
  $("set-key-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const key = $("set-key").value.trim();
    if (!key) return;
    try { await api("/api/config", { method: "POST", body: { api_key: key } }); toast("API key saved"); dlg.close(); refresh(); }
    catch (e) { toast(e.message, "err"); }
  });
  $("set-save").onclick = async () => {
    const limits = {};
    dlg.querySelectorAll("input[data-lim]").forEach((inp) => {
      const id = inp.dataset.lim;
      (limits[id] = limits[id] || {})[inp.dataset.k] = Number(inp.value) || undefined;
    });
    try {
      await api("/api/config", { method: "POST", body: { limits, count_polls: $("set-polls").checked } });
      toast("Limits saved"); dlg.close(); refresh();
    } catch (e) { toast(e.message, "err"); }
  };
  dlg.showModal();
}
$("settings-btn").addEventListener("click", openSettings);

/* ---- init ------------------------------------------------------------------------------- */
(async function init() {
  applyTheme();
  await refresh();
  const deep = new URLSearchParams(location.search).get("job");
  if (deep) openDetail(deep);
  connectSSE();
  setInterval(tickClock, 1000);
  setInterval(() => { if (!document.hidden) refresh(); }, 20000);
})();
})();
