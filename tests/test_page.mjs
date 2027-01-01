// What the public demo's page does when a recorded run has been replaced, and when a notice is out of date.
// Runs the real page in a headless Chrome or Edge, with a stand-in for the server. Needs Node 22 or newer.
// Usage: node tests/test_page.mjs          (BROWSER: the path of Chrome or Edge, if it isn't found)
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { after, before, beforeEach, test } from "node:test";
import assert from "node:assert/strict";

const STATIC = fileURLToPath(new URL("../sagit/static/", import.meta.url));
const TYPES = { html: "text/html", js: "text/javascript", css: "text/css", svg: "image/svg+xml", woff2: "font/woff2" };
const PICTURE = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
const OLD = "20270101-100000", NEW = "20270101-110000", NEWER = "20270101-113000", LOOK = "20261230-231710", OWN = "20270101-120000";

// --- the stand-in server. "runs" are the checks that exist at this moment.
let runs, recorded, asked, limit, gone, own, working, lost, expired, late;
const shot = (n, clip, state, search = null) => ({ n, at: (n - 1) * 30, start: 0, length: 30, clip, state, search, score: { ssim: search ? 0.18 : 0.99 } });
const search = { match: "day1/b.mp4", tested: { "day1/b.mp4": { ssim: 0.99 }, "day2/b.mp4": { ssim: 0.18 } }, quick: { "day1/b.mp4": 0.99, "day2/b.mp4": 0.18 }, exports: {}, unusable: {}, suggested: [], seconds: 9, why: "" };
const report = (id, result) => ({ id, result, project: "sample.kdenlive", started: "2027-01-01T10:00:00Z", trigger: id === LOOK ? "schedule" : "demo", because: id === LOOK ? ["day2/b.mp4"] : null, version: { n: 1 },
  rules: { ssim: 0.75, margin: 0.15 }, width: 1080, height: 1920, frames: 90, fps: 30, stale: [], outdated_proxies: [], originals: null, shots: [shot(1, "day1/a.mp4", "same"), shot(2, "day2/b.mp4", "repair", search), shot(3, "day2/c.mp4", "same")],
  ...(result === "repaired" ? { repaired: { shots: [2], remaining: 0, finished: "2027-01-01T10:01:00Z", originals_unchanged: true, file: "sample-repaired.kdenlive", sha256: "0", after: [{ ssim: 0.99 }, { ssim: 0.99 }, { ssim: 0.99 }] }, approval: { at: "2027-01-01T10:00:50Z" } } : {}) });
const server = createServer((q, a) => {
  const path = new URL(q.url, "http://x").pathname, parts = path.slice(1).split("/"), json = (x, s = 200) => { a.writeHead(s, { "Content-Type": "application/json", "Cache-Control": "no-store" }); a.end(JSON.stringify(x)); };
  asked.push(`${q.method} ${path}`);
  if (path === "/api/state" && lost) return q.socket.destroy();
  if (path === "/api/state") return json({ demo: true, busy: working, left: 40, settings: null, versions: [], exports: {}, status: working ? { kind: "demo", running: true, started: "2027-01-01T12:00:00Z", step: "fetching", files: [], tested: [], facts: {} } : null, watch: { on: false }, checks: own ? [{ id: OWN, started: "2027-01-01T12:00:00Z", trigger: "demo", result: "repaired", swapped: [2] }] : [],
    recorded: recorded && { id: recorded, at: "2027-01-01T10:01:00Z" }, watched: { note: "Recorded.", zone: "Africa/Lagos", zone_name: "WAT", looks: [{ at: "2026-12-30T23:17:09Z", because: ["day2/b.mp4"], changed: [], started_check: true, check: { id: LOOK, swapped: [2] } }] } });
  if (path === "/api/check") return limit ? json({ error: "You have used your 3 live checks for this hour. You can still look at the last completed run." }, 429) : json({ started: true }, 202);
  if (parts[0] === "api" && parts[1] === "checks") {
    if (gone > 0 && parts[2] !== LOOK) { gone--; return json({ error: "Not found." }, 404); }
    if (late && parts[2] === recorded) { late = false; json(report(OLD, "repaired")); return replaced(NEW); }          // replaced just after its record was read, before its pictures were
    if (q.method === "POST" && !runs.has(parts[2])) return json({ error: "Not found." }, 404);
    return runs.has(parts[2]) ? json(report(parts[2], parts[2] === LOOK || expired ? "repair" : "repaired")) : json({ error: "Not found." }, 404);
  }
  if (parts[0] === "media" && parts[2].endsWith(".jpg") && runs.has(parts[1])) { a.writeHead(200, { "Content-Type": "image/png", "Cache-Control": "no-store" }); return a.end(PICTURE); }
  const file = join(STATIC, path === "/" ? "index.html" : path);
  if (["media", "api", "download"].includes(parts[0]) || !existsSync(file)) return json({ error: "Not found." }, 404);
  a.writeHead(200, { "Content-Type": TYPES[file.split(".").pop()] }); a.end(readFileSync(file));
});

// --- the browser
const PLACES = [process.env.BROWSER, "C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"];
let program, folder, socket, session, count = 0, home;
const waiting = new Map(), errors = [];
const send = (method, params = {}) => new Promise((ok, bad) => { waiting.set(++count, [ok, bad]); socket.send(JSON.stringify({ id: count, method, params, sessionId: session })); });
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function run(code) {
  const r = await send("Runtime.evaluate", { expression: code, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text);
  return r.result.value;
}
async function until(code, what) { for (let i = 0; i < 60; i++) { if (await run(code).catch(() => false)) return; await sleep(100); } throw new Error(`${what ?? code}\nThe page says: ${await words()}`); }
const words = () => run("document.querySelector('#say').innerText.replace(/\\s+/g,' ')");
const press = label => run(`(()=>{const b=[...document.querySelectorAll('button,a')].find(b=>b.textContent.trim()===${JSON.stringify(label)}&&b.offsetWidth);if(!b)throw new Error('There is no button '+${JSON.stringify(label)});b.click()})()`);
const says = text => until(`document.querySelector('#say').innerText.includes(${JSON.stringify(text)})`, `The page never said: ${text}`);
const pictures = id => until(`(()=>{const i=[...document.querySelectorAll('#lanes img')];return i.length>5&&i.every(x=>x.src.includes(${JSON.stringify(id)})&&x.complete&&x.naturalWidth)})()`, `The pictures of run ${id} never showed`);
const notice = () => run("document.querySelector('#problem')?.innerText ?? ''");

before(async () => {
  const path = PLACES.find(p => p && existsSync(p));
  assert.ok(path, "Chrome or Edge was not found. Set BROWSER to its path.");
  await new Promise(r => server.listen(0, "127.0.0.1", r)); home = `http://127.0.0.1:${server.address().port}/`;
  folder = mkdtempSync(join(tmpdir(), "sagit-page-"));
  program = spawn(path, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${folder}`, "--no-first-run", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
  const url = await new Promise(ok => { let s = ""; program.stderr.on("data", d => { s += d; const m = s.match(/DevTools listening on (ws:\S+)/); if (m) ok(m[1]); }); });
  socket = new WebSocket(url); await new Promise(r => { socket.onopen = r; });
  socket.onmessage = m => { const d = JSON.parse(m.data); if (d.id) { const [ok, bad] = waiting.get(d.id); d.error ? bad(new Error(d.error.message)) : ok(d.result); } else if (d.method === "Runtime.exceptionThrown") errors.push(d.params.exceptionDetails.exception?.description); };
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  session = (await send("Target.attachToTarget", { targetId, flatten: true })).sessionId;
  await send("Page.enable"); await send("Runtime.enable");
});
after(async () => { session = undefined; await send("Browser.close").catch(() => {}); socket.close(); server.close(); server.closeAllConnections(); await sleep(500); try { rmSync(folder, { recursive: true, force: true, maxRetries: 5 }); } catch { /* the browser may still hold a file */ } });
beforeEach(async () => { runs = new Set([OLD, LOOK]); recorded = OLD; asked = []; limit = own = working = expired = late = lost = false; gone = 0; errors.length = 0; await send("Page.navigate", { url: "about:blank" }); });
const open = async () => { await send("Page.navigate", { url: home }); await until("document.querySelector('#say h1')"); };
const replaced = id => { runs.delete(recorded); recorded = id; runs.add(id); };          // what happens when another visitor finishes a run

test("the last completed run opens after another visitor's run has replaced it", async () => {
  await open(); await pictures(OLD); replaced(NEW);
  await press("See the last completed run"); await says("This is a recording of the last completed run"); await pictures(NEW);
  assert.equal(await notice(), ""); assert.ok(!asked.includes(`GET /api/checks/${OLD}`) || asked.lastIndexOf(`GET /api/checks/${OLD}`) < asked.indexOf(`GET /api/checks/${NEW}`));
  replaced(NEWER); await press("Go back"); await says("One shot in this project is wrong"); await pictures(NEWER);          // the first screen's pictures are of the newest run too
  assert.deepEqual(errors, []);
});
test("a run that is replaced while it opens is tried once more", async () => {
  await open(); await pictures(OLD); replaced(NEW); gone = 1;
  await press("See the last completed run"); await says("This is a recording of the last completed run"); await pictures(NEW); assert.equal(await notice(), "");
});
test("if it still can't be opened, the page says what to do next", async () => {
  await open(); await pictures(OLD); replaced(NEW); gone = 99; asked = [];
  await press("See the last completed run"); await says("Wait a few seconds, then press"); assert.ok(!(await words()).includes("Not found"));
  assert.equal(asked.filter(x => x.startsWith("GET /api/checks/")).length, 2);          // once, and once again
  gone = 0; await press("See the last completed run"); await says("This is a recording of the last completed run"); assert.equal(await notice(), "");
});
test("pictures of a replaced run are exchanged for the newest ones", async () => {
  late = true; await open(); await pictures(NEW); assert.equal(await notice(), ""); assert.ok(asked.includes(`GET /media/${OLD}/approved-1.jpg`)); assert.deepEqual(errors, []);
});
test("Start again shows the pictures of the run that has just replaced the recorded one", async () => {
  own = true; runs.add(OWN); await open(); await says("Your repaired project is ready"); replaced(NEW);
  await press("Start again"); await says("One shot in this project is wrong"); await pictures(NEW);
});
test("a download that has expired says so on the page", async () => {
  own = true; runs.add(OWN); await open(); await press("Download repaired project file"); await says("no longer available"); assert.ok(!(await words()).includes("Not found")); assert.equal(await run("location.pathname"), "/");
});
test("a run that the demo has deleted is explained in plain words", async () => {
  own = expired = true; runs.add(OWN); await open(); runs.delete(OWN); await press("Save repaired project"); await says("The demo deletes each visitor's run after an hour"); assert.ok(!(await words()).includes("Not found"));
});
test("a notice about a lost connection goes away when Sagit answers again", async () => {
  working = true; await open(); await says("Checking every shot"); lost = true;
  await says("Sagit can't be reached"); lost = false; await until("!document.querySelector('#problem')", "The notice stayed"); await says("Checking every shot");
});
test("the setup steps come after the test results and link to the guide", async () => {
  await open(); const shown = await run("[...document.querySelectorAll('main > section')].filter(s => !s.hidden).map(s => s.id)");
  assert.equal(shown[shown.indexOf("proof") + 1], "own"); assert.equal(await run("document.querySelectorAll('#own li').length"), 4); assert.ok(existsSync(join(STATIC, "../..", (await run("document.querySelector('#own a').href")).split("/").pop())));
});
test("a notice goes away when the visitor moves to another view", async () => {
  limit = true; const used = "You have used your 3 live checks for this hour";
  for (const [name, move, sign] of [["the last completed run", () => press("See the last completed run"), "This is a recording"], ["the recorded check", () => press("See that check"), "Recorded, not live"], ["another shot", () => run("document.querySelectorAll('.lane')[1].children[0].click()"), "Shot 1 matches"]]) {
    await open(); await pictures(OLD); await press("Check the sample project"); await says(used);
    await move(); await says(sign); assert.ok(!(await words()).includes(used), `the notice is still there in ${name}`); assert.equal(await notice(), "");
    if (sign !== "Shot 1 matches") { await press("Check the sample project"); await says(used); await press("Go back"); await says("One shot in this project is wrong"); assert.ok(!(await words()).includes(used), `the notice came back from ${name}`); }
  }
});
