// Senses in the FreeHand page: a header button with a live count and a drawer panel that embeds the local
// service (127.0.0.1:8765). The panel is a plain iframe; nothing here talks to a model.
(() => {
  "use strict";
  if (window.freehandSensesAddon) return;
  window.freehandSensesAddon = true;
  const API = "http://127.0.0.1:8765";
  const zh = () => document.documentElement.lang === "zh-CN";
  const tr = (en, cn) => (zh() && cn ? cn : en);
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  // The old harness kept URL keys with JSON.stringify, so a stored value can still read as "http://…".
  const savedBase = () => {
    let raw = null;
    try { raw = localStorage.getItem("freehand.sensesURL"); } catch (e) { return API + "/"; }
    let value = raw ? String(raw).trim() : "";
    if (value.startsWith('"')) {
      try { const parsed = JSON.parse(value); if (typeof parsed === "string") value = parsed.trim(); } catch (e) { /* keep raw */ }
    }
    return value || (API + "/");
  };
  const base = () => {
    try {
      const u = new URL(savedBase());
      if (u.protocol !== "http:" && u.protocol !== "https:") throw new Error("bad");
      return u;
    } catch (e) { return new URL(API + "/"); }
  };
  const embed = (u) => {
    const next = new URL(u);
    next.searchParams.set("embed", "1");
    const theme = document.documentElement.dataset.theme;   // match the panel to FreeHand's chosen theme
    if (theme === "light" || theme === "dark") next.searchParams.set("theme", theme);
    return next.href;
  };

  async function render(body) {
    const frame = el("iframe", "dev-preview senses-frame");
    frame.title = "Senses";
    frame.setAttribute("sandbox", "allow-scripts allow-forms allow-same-origin allow-modals allow-downloads allow-popups allow-popups-to-escape-sandbox");
    frame.referrerPolicy = "no-referrer";
    const stage = el("div", "preview-stage senses-stage");
    const note = el("div", "senses-offline");
    note.append(
      el("p", "senses-offline-title", tr("Senses is not running", "Senses 尚未运行")),
      el("p", "", tr("The Senses panel is a local service on this machine: the Gemini free-tier perception layer — the quota deck, the composer, and every perception with what was asked and what the model described.",
        "Senses 面板是本机的本地服务（Gemini 免费额度感知层）。")),
      el("p", "", tr("Start it in a terminal, then press Try again:", "请在终端启动后点击重试：")),
      el("pre", "senses-cmd", "senses up   ·   freehand addons up senses"));
    const hint = el("p", "senses-offline-hint", tr("It answers on 127.0.0.1:8765. Every perception the agent runs with the senses CLI appears here too."));
    note.append(hint);
    const actions = el("div", "senses-actions");
    const start = el("button", "btn ink", tr("Start Senses", "启动 Senses"));
    start.type = "button";
    const retry = el("button", "btn", tr("Try again", "重试"));
    retry.type = "button";
    const open = el("button", "btn", tr("Open in your browser", "在浏览器中打开"));
    open.type = "button";
    open.addEventListener("click", () => window.open(embed(base()), "_blank", "noopener,noreferrer"));
    start.addEventListener("click", async () => {
      start.disabled = true;
      const label = start.textContent;
      start.textContent = tr("Starting…", "正在启动…");
      hint.textContent = "";
      try {
        const headers = { ...(window.freehandAuthHeaders ? window.freehandAuthHeaders() : {}), "Content-Type": "application/json" };
        const response = await fetch("/api/addons/senses/start", { method: "POST", headers, body: "{}" });
        if (response.status === 404) {
          hint.textContent = tr("Restart FreeHand once to load this Start button, or run `senses up`.");
          throw new Error("no start route");
        }
        if (!response.ok) hint.textContent = tr("Could not start Senses (HTTP " + response.status + "). Run `senses up` in a terminal.");
        if (!response.ok) throw new Error(String(response.status));
        for (let i = 0; i < 12; i += 1) {
          await new Promise((done) => setTimeout(done, 400));
          await load();
          if (!actions.isConnected) return;          // the frame replaced the offline card
        }
      } catch (e) { /* the note stays; Try again can be pressed */ }
      start.disabled = false;
      start.textContent = label;
    });
    actions.append(start, retry, open);
    async function load() {
      let up = false;
      try {
        const r = await fetch(new URL("api/pulse", base()), { cache: "no-store" });
        up = r.ok && Boolean((await r.json()).ok);
      } catch (e) { up = false; }
      if (!body.isConnected) return;
      if (up) {
        frame.src = embed(base());
        stage.replaceChildren(frame);
      } else {
        stage.replaceChildren(note, actions);
      }
    }
    retry.addEventListener("click", load);
    body.replaceChildren(stage);
    load();
  }

  // ---- header button: live count of running + waiting perceptions, down state when the service is not up ----
  const btn = document.createElement("button");
  btn.id = "senses";
  btn.className = "icon senses-trigger";
  btn.type = "button";
  btn.title = "Senses — watch video and hear audio through the Gemini free tier";
  btn.setAttribute("aria-label", "Senses");
  btn.innerHTML = `<span class="senses-glyph" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none">
      <path d="M2.4 12c2.3-3.9 5.3-5.9 8.5-5.9 3.1 0 6.1 2 8.4 5.9-2.3 3.9-5.3 5.9-8.4 5.9-3.2 0-6.2-2-8.5-5.9Z" stroke="currentColor" stroke-width="1.5"/>
      <circle cx="10.9" cy="12" r="2.4" fill="currentColor"/>
      <path d="M17.6 7.4c1.2 1.3 2 2.8 2.5 4.6M17.6 16.6c1.2-1.3 2-2.8 2.5-4.6" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" opacity=".75"/>
    </svg></span><span class="senses-n" hidden></span>`;
  const anchor = document.getElementById("memory");
  const more = document.getElementById("more");
  if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(btn, anchor);
  else if (more && more.parentNode) more.parentNode.insertBefore(btn, more);
  else (document.querySelector(".head-tools") || document.body).appendChild(btn);
  btn.addEventListener("click", () => {
    if (window.freehandPanels && window.freehandPanels.openPanel) window.freehandPanels.openPanel("senses");
    else window.open(API + "/?embed=1", "senses", "width=1280,height=900");
  });
  const num = btn.querySelector(".senses-n");
  let last = "";
  const tip = (text) => { if (text === last) return; last = text; btn.title = text; };
  async function pulse() {
    try {
      const r = await fetch(API + "/api/pulse", { cache: "no-store" });
      if (!r.ok) throw new Error("down");
      const p = await r.json();
      const active = (p.running || 0) + (p.waiting || 0);
      btn.classList.toggle("busy", active > 0);
      btn.classList.toggle("armed", Boolean(p.has_key));
      btn.classList.remove("down");
      num.hidden = !active;
      if (active) num.textContent = String(active);
      tip(active ? `Senses: ${p.running || 0} running, ${p.waiting || 0} waiting`
        : (p.has_key ? "Senses: limits, analyse and jobs" : "Senses: add a Gemini API key in the panel"));
    } catch (e) {
      btn.classList.remove("busy", "armed");
      btn.classList.add("down");
      num.hidden = true;
      tip("Senses: local service not running (open the Senses tab in the side panel)");
    }
  }
  pulse();
  setInterval(pulse, 4000);

  if (window.FreehandAddons) {
    window.FreehandAddons.registerPanel({ id: "senses", en: "Senses", cn: "感知", render });
  }
})();
