// Recorded click-through of the Senses panel in headless Chromium over CDP (no dependencies).
// Usage: node tests/ui_smoke.mjs [http://127.0.0.1:8766/] [path-to-a-real-clip]
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";

const CHROME = process.env.CHROME || "chromium";
const BASE = process.argv[2] || "http://127.0.0.1:8766/";
const CLIP = process.argv[3] || process.env.SENSES_CLIP || "senses_test.mp4";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const userDir = mkdtempSync(path.join(os.tmpdir(), "senses-cdp-"));
const chrome = spawn(CHROME, ["--remote-debugging-port=0", `--user-data-dir=${userDir}`, "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const wsUrl = await new Promise((resolve, reject) => {
  let buf = "";
  chrome.stderr.on("data", (d) => { buf += d.toString(); const m = buf.match(/DevTools listening on (ws:\/\/\S+)/); if (m) resolve(m[1]); });
  setTimeout(() => reject(new Error("no devtools websocket: " + buf)), 15000);
});
const ws = new WebSocket(wsUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
let idc = 0; const pending = new Map(); const events = [];
ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) { const p = pending.get(msg.id); pending.delete(msg.id); msg.error ? p.rej(new Error(JSON.stringify(msg.error))) : p.res(msg.result); }
  else if (msg.method) events.push(msg);
};
const send = (method, params = {}, sessionId) => new Promise((res, rej) => { const id = ++idc; pending.set(id, { res, rej }); ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) })); });
const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
await send("Runtime.enable", {}, sessionId); await send("Log.enable", {}, sessionId); await send("Page.enable", {}, sessionId);
const ev = async (expr) => {
  const r = await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true }, sessionId);
  if (r.exceptionDetails) throw new Error("evaluate failed: " + JSON.stringify(r.exceptionDetails).slice(0, 400));
  return r.result.value;
};
const results = [];
const check = (name, ok, detail = "") => { results.push([name, !!ok, detail]); console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? " :: " + detail : ""}`); };

await send("Page.navigate", { url: BASE }, sessionId); await sleep(1600);
check("page title", (await ev("document.title")).includes("Senses"), await ev("document.title"));
check("limits table has 6 model rows", (await ev("document.querySelectorAll('#limits-body tr').length")) === 6);
check("jobs list shows seeded rows", (await ev("document.querySelectorAll('#jobs .job').length")) === 5);
check("theme button cycles auto -> light -> dark -> auto",
  await (async () => { await ev("document.getElementById('theme-btn').click()"); const a = await ev("document.documentElement.dataset.theme");
    await ev("document.getElementById('theme-btn').click()"); const b = await ev("document.documentElement.dataset.theme");
    await ev("document.getElementById('theme-btn').click()"); const c = await ev("document.documentElement.dataset.theme || 'auto'");
    return a === "light" && b === "dark" && c === "auto" ? "light, dark, auto" : `${a}, ${b}, ${c}`; })());
await ev("document.querySelector('#jobs .job').click()"); await sleep(600);
check("job row opens the drawer with a title", (await ev("document.getElementById('drawer').classList.contains('open') && document.querySelector('.d-title').textContent")) === "product-demo_final.mov");
check("drawer shows Sent to the model / Returned text", (await ev("document.querySelector('#drawer').textContent")).includes("Sent to the model"));
await ev("document.querySelector('#drawer [data-act=close]').click()"); await sleep(500);
check("Close button closes the drawer", await ev("document.getElementById('drawer').hidden"));
await ev("document.getElementById('settings-btn').click()"); await sleep(300);
check("Settings opens a dialog with 18 limit inputs", (await ev("document.getElementById('settings-dialog').open && document.querySelectorAll('#settings-dialog input[data-lim]').length")) === 18);
await ev("document.querySelector('#settings-dialog [data-close]').click()"); await sleep(200);
check("Settings Close closes the dialog", (await ev("document.getElementById('settings-dialog').open")) === false);
await ev(`(() => { const i = document.getElementById('path-input'); i.value = ${JSON.stringify(CLIP)}; i.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); return true; })()`); await sleep(1200);
const planText = await ev("document.getElementById('plan-box').textContent");
check("path input loads a clip and computes the plan", /tokens/.test(planText) && !(await ev("document.getElementById('run-btn').disabled")), planText.slice(0, 90));
await ev("[...document.querySelectorAll('.intent-btn')].find(b => b.dataset.intent === 'listen').click()"); await sleep(800);
check("intent tab switches to Listen and updates the button label",
  (await ev("[...document.querySelectorAll('.intent-btn')].find(b => b.dataset.intent === 'listen').getAttribute('aria-pressed')")) === "true"
  && (await ev("document.getElementById('run-btn').textContent")) === "Listen to this video");
await ev("[...document.querySelectorAll('.intent-btn')].find(b => b.dataset.intent === 'transcribe').click()"); await sleep(700);
check("Transcribe disables the video mode select", await ev("document.getElementById('opt-mode').disabled === true"));
await ev("window.scrollTo(0, 0)");
await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 800, deviceScaleFactor: 1, mobile: true }, sessionId);
await sleep(500);
check("390px viewport has no horizontal page overflow", await ev("document.documentElement.scrollWidth <= window.innerWidth + 1"),
  "scrollWidth " + (await ev("document.documentElement.scrollWidth")) + " / " + (await ev("window.innerWidth")));
const errors = events.filter((e) => e.method === "Runtime.exceptionThrown" || (e.method === "Log.entryAdded" && e.params.entry.level === "error"));
check("no console errors or uncaught exceptions", errors.length === 0, errors.slice(0, 2).map((e) => JSON.stringify(e.params).slice(0, 160)).join(" | "));
ws.close(); chrome.kill();
try { rmSync(userDir, { recursive: true, force: true }); } catch (e) { /* locked on Windows, harmless */ }
const failed = results.filter((r) => !r[1]).length;
console.log(`\n${results.length - failed}/${results.length} checks passed`);
process.exit(failed ? 1 : 0);
