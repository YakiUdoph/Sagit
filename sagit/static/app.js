// Sagit's page. It only shows what the worker recorded: no made-up progress and no made-up results.
const $ = (s, at = document) => at.querySelector(s);
let state = null, timer = null, misses = 0, spoken = "", worked = "", justKept = "", changing = false, draft = { trail: [{ id: "0", name: "Box" }] };
let report = null;          // the newest check
let opened = null;          // an earlier check or one of the demo's two recorded ones, when someone asked to see it
let sample = null;          // the demo's recorded run: the pictures shown before a visitor's own check
let fresh = false;          // "Start again" in the demo

// --- small helpers. Names from files are always added as text, never as HTML.
function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "class") e.className = v;
    else if (k in e && k !== "list" && typeof v !== "string") e[k] = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(9).filter(k => k !== null && k !== undefined && k !== false && k !== ""));
  return e;
}
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const word = n => ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"][n] ?? String(n);
const Big = s => s[0].toUpperCase() + s.slice(1);
const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}.${Math.floor((s % 1) * 10 + 1e-6)}`;
const hour = t => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const day = t => new Date(t).toLocaleDateString([], { day: "numeric", month: "short" });
const when = t => new Date(t).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const at = t => new Date(t).toDateString() === new Date().toDateString() ? hour(t) : when(t);
const size = b => b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`;
const two = x => (Math.floor(x * 100 + 1e-6) / 100).toFixed(2);      // rounded down, so a score just below a limit never looks as if it reached it
const file = p => p.split("/").pop();
const list = a => a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a.at(-1)}`;
const shotNames = a => a.length === 1 ? `Shot ${a[0]}` : `Shots ${list(a)}`;
// The demo's recorded look that started a check. Its times are shown where it was recorded, with the zone's name, so they are the same for everyone.
const noticed = () => state.demo ? state.watched?.looks.findLast(l => l.started_check) : null;
const zoned = (t, how) => new Date(t).toLocaleString("en", { ...how, timeZone: state.watched.zone });
const zonedHour = t => `${zoned(t, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" })} ${state.watched.zone_name}`;
const told = t => `${zoned(t, { month: "long", day: "numeric" })} at ${zonedHour(t)}`;
const EVENT = "#recorded-check";          // its own address on the page, so it can be linked to
const showEvent = async () => { const l = noticed(); opened = { ...await api(`checks/${l.check.id}`), recorded: true, watched: l }; };
const calm = matchMedia("(prefers-reduced-motion: reduce)");

async function api(path, body) {
  const r = await fetch(`/api/${path}`, body === undefined ? {} : { method: "POST", headers: { "X-Sagit": "1", "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({ error: "Sagit gave an answer this page could not read. Reload the page." }));
  if (!r.ok) throw Object.assign(new Error(r.status !== 404 ? data.error : state?.demo ? "This run is no longer here. The demo deletes each visitor's run after an hour. Reload the page to start again." : "This check is no longer here. Reload the page to see the newest one."), { status: r.status });
  return data;
}
function speak(text) { if (text !== spoken) { spoken = text; $("#live").textContent = text; } }
const hush = () => $("#problem")?.remove();          // a notice is about the last thing someone did, so it goes when they do something else
function complain(e) {
  hush();
  const text = e instanceof TypeError ? "Sagit can't be reached. Check your connection and try again." : e.message;
  $("#say").prepend(h("p", { id: "problem", class: "notice bad", role: "alert" }, text));
}
const act = f => async ev => {
  const b = ev.currentTarget;
  b.disabled = true; hush();
  try { await f(); } catch (e) { complain(e); b.disabled = false; $("#problem").scrollIntoView({ block: "center" }); }
};
function toTop() { $("#say").focus({ preventScroll: true }); scrollTo(0, 0); }          // the button that was pressed may be gone

// --- the demo's last completed run. Another visitor's run can replace it at any moment, and then its old record and pictures are gone.
async function lastRun(asked = false) {
  for (let again = false; ; again = true) {
    if (!asked || again) state = await api("state");
    const id = state.recorded?.id, found = id && (id === sample?.id ? sample : await api(`checks/${id}`).catch(e => { if (e.status !== 404) throw e; }));
    if (found) return sample = found;
    if (again) throw new Error("The last completed run is being replaced by a newer one. Wait a few seconds, then press \"See the last completed run\" again.");
    await new Promise(r => setTimeout(r, 500));
  }
}
const atStart = () => state.demo && !state.busy && !opened && (fresh || !report);
const pictures = () => board(sample, { source: sample && `Pictures from the last completed run, ${when(sample.started)}`, soon: Boolean(state.recorded) });
let renewing = false;
async function renew(id) {          // quietly exchange its pictures for the newest run's. id: the run whose picture could not be loaded
  if (!state.demo || renewing || (id && id !== sample?.id)) return;
  renewing = true;
  try {
    await lastRun();
    if (state.busy) load(); else if (atStart()) pictures(); else if (opened?.recorded && !opened.watched && opened.id !== sample.id) { opened = { ...sample, recorded: true }; render(); }
  } catch { /* the pictures on the page stay as they are */ } finally { renewing = false; }
}
const home = now => { play(false); opened = null; fresh = now; render(); toTop(); renew(); };          // back to the demo's first screen

// --- loading. While a job runs the page asks every second. When idle it doesn't ask at all, so a page left open lets the Sprite sleep.
async function load(again = false) {
  clearTimeout(timer);
  try {
    state = await api("state");
    const newest = state.checks[0]?.id;
    if (!newest) report = null;
    if (newest && (!report || (!state.busy && (again || report.id !== newest || report.old)))) report = await api(`checks/${newest}`);
    if (state.busy && report) report.old = true;
    if (!state.busy && !misses && location.hash === EVENT && !opened && noticed()?.check?.id) await showEvent().catch(() => {});
    misses = 0;
    render();
    if (state.demo && state.recorded && state.recorded.id !== sample?.id) { await lastRun(true).catch(() => {}); if (state.busy) render(); else if (atStart()) pictures(); }          // the words first, then the pictures
  } catch (e) { misses++; complain(e); }
  if (state?.busy && misses < 9) timer = setTimeout(load, 1000 * 2 ** misses);          // slower after each failure, and then not at all
  const next = new Date(state?.watch?.next ?? NaN) - Date.now();
  if (!state?.busy && !misses && next > 0) timer = setTimeout(() => { if (!document.hidden) load(true); }, next + 20000);      // once an hour, while the Sprite is awake for its look
}
addEventListener("hashchange", async () => {
  if (location.hash === EVENT && state && !state.busy && noticed()?.check?.id) { try { await showEvent(); } catch (e) { return complain(e); } }
  else if (!location.hash && opened?.watched) return home(!report);
  else return;
  play(false); render(); toTop();
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) play(false); else if (state?.watch?.on && !state.busy) load(true);
});

function render() {
  $("#decide").hidden = true; hush();
  const s = state.settings, busy = state.busy && state.status, r = opened ?? (fresh ? null : report);
  if (busy) { worked = state.status.kind; opened = null; changing = fresh = false; working(state.status); }
  else if (!state.demo && (!s || !state.versions.length || changing)) setup();
  else if (r) result(r);
  else idle();
  if (!opened?.watched && location.hash === EVENT) history.replaceState(null, "", "/");
  watching(); away(); side();
  const l = noticed(), strip = $("#event");          // on the demo's opening screen: what Sagit did without being asked
  strip.hidden = !l || Boolean(busy || r);
  if (l && !strip.children.length) strip.append(h("b", {}, "Recorded"), h("span", {}, `On ${told(l.at)}, Sagit noticed a changed clip and started a check by itself.`), l.check?.id ? h("a", { class: "link", href: EVENT }, "See that check") : "");
  $("#proof").hidden = $("#own").hidden = !state.demo;
  $("#about").textContent = state.demo ? "The sample is upscaled phone video, filmed by Sagit's maker" : s ? `${s.project} in ${s.folder.name}` : "";
  if (!busy && worked) {
    toTop();
    const now = opened ?? report;
    if (worked === "repair" && now?.result === "repaired" && !calm.matches) { seek(now.shots[now.repaired.shots[0] - 1].at); play(true); }
    worked = "";
  }
}

// --- the line at the top. Every time shown is a real event: when Sagit last read the folder, and the next run Fly.io has planned.
function watching() {
  const bar = $("#watch"), w = state.watch, s = state.settings;
  bar.hidden = !state.demo && (!s || !state.versions.length);
  bar.classList.toggle("off", !w.on);
  if (state.demo) return bar.lastElementChild.replaceChildren("Watching is paused on this public demo");
  const itself = state.busy && state.status?.kind === "look" && w.look?.started_check && w.look.at >= state.status.started;
  const last = !w.last ? "Sagit has not looked at it yet" : w.look?.at === w.last && w.look.problem ? `The look at ${at(w.last)} didn't work` : `Last look ${at(w.last)}`;
  bar.lastElementChild.replaceChildren(!w.on ? `Watching is off. ${last}` : itself ? `Watching ${s?.folder.name}. Sagit started this check at ${at(state.status.started)}` : `Watching ${s?.folder.name}. ${last}, ${w.next ? `next look ${at(w.next)}` : "no next look planned yet"}`);
}

// --- the left side of the first screen
function say(...kids) { $("#say").replaceChildren(...h("div", {}, kids).childNodes); }
const START = "Check the sample project";
const start = (label = START, cls = "main") => h("button", { class: cls, disabled: !state.left, onclick: act(async () => { await api("check", {}); report = opened = null; await load(); }) }, label);
const check = (label = "Check again", cls = "main") => h("button", { class: cls, onclick: act(async () => { await api("check", {}); opened = null; await load(); }) }, label);
const reset = () => h("button", { onclick: () => home(true) }, "Start again");
const LIMIT = "The demo has reached its limit of live checks for today.";
const failure = () => state.status?.problem && h("p", { class: "notice bad" }, state.status.problem);

function idle() {
  speak("");
  if (!state.demo) {
    say(h("h1", {}, "Ready to check your project"), failure(), h("p", {}, `Sagit will compare ${state.settings.project} with ${file(state.versions.at(-1).path)}.`), h("div", { class: "acts" }, check("Check my project")));
    return board(null);
  }
  say(h("h1", {}, "One shot in this project is wrong"), !fresh && failure(),
    h("p", {}, "Sagit checks that every shot in your video project is still the one your client approved."),
    h("p", {}, `Here, two clips had the same file name and one got swapped. ${sample || state.recorded ? "Tap the shot you think is wrong, or let Sagit find it." : "Let Sagit find it."}`),
    h("div", { class: "acts" }, start(), state.recorded && h("button", { onclick: act(async () => { opened = { ...await lastRun(), recorded: true }; render(); toTop(); if (state.busy) load(); }) }, "See the last completed run")),
    h("p", { class: "hint", role: "status" }),
    h("p", { class: "note" }, state.left ? "Every check is live. It gets the files from Box again and takes about 35 seconds." : `${LIMIT} You can still look at the last completed run.`));
  pictures();
}
function guess(r, s) {
  const hint = $("#say .hint");
  if (hint) hint.textContent = s.state === "same" ? `Shot ${s.n} matches. Try another, or let Sagit check.` : "That's the one. Run the check to see how Sagit finds the right clip.";
}

// --- while a job runs: the real step, and what was really fetched and tested so far
const CHECK = ["Getting your files from Box", "Playing your project from start to finish", "Comparing each shot with the approved video", "Looking for the right clip"];
const JOBS = {
  check: ["Checking every shot", CHECK], demo: ["Checking every shot", CHECK], look: ["Looking at your folder", ["Looking at your Box folder"]],
  repair: ["Saving your repaired project", ["Saving a separate copy", "Playing the copy from start to finish", "Comparing each shot with the approved video"]],
  "add-version": ["Adding your approved video", ["Getting the video from Box"]],
};
const PLACE = { starting: 0, fetching: 0, rendering: 1, comparing: 2, looking: 3, testing: 3, previews: 4, done: 4 };
const FACTS = {
  queued: f => f.ahead === 1 ? "Someone else's check is running. You are next" : `${f.ahead} checks are ahead of yours`,
  "box-wait": () => "Waiting for Box to answer. This can take a few minutes", "box-back": () => "Box answered. Carrying on",
  comparing: f => `Comparing ${plural(f.shots, "shot")}`, looking: f => `Looking at ${plural(f.clips, "clip")} for shot ${f.shot}`,
  testing: f => `Testing the best ${plural(f.clips.length, "clip")} for shot ${f.shot}`, previews: () => "Preparing the previews", done: () => "Finishing",
};
let job = { id: "", step: 0 };
function working(s) {
  const itself = s.kind === "look" && state.watch.look?.started_check && state.watch.look.at >= s.started, queued = s.step === "queued";
  const [title, steps] = itself ? ["Sagit noticed a change", CHECK] : queued ? ["You are in line", CHECK] : JOBS[s.kind] ?? JOBS.check, id = `${title}${s.started}`;
  if (job.id !== id) {
    job = { id, step: 0 };
    const because = state.watch.look?.because ?? [];
    say(h("h1", {}, title), h("p", {}, s.kind === "repair" ? "Sagit saves a separate copy and checks it again. Your original stays as it is."
      : itself ? `${because.length ? `${list(because.slice(0, 3))} ${because.length === 1 ? "has" : "have"} changed in Box` : "This is Sagit's first look at this project"}, so this check started by itself.` : "Nothing in your project or your folder is changed by a check."),
      h("ol", { class: "steps" }, steps.map(x => h("li", {}, x))), h("p", { class: "note", id: "fact" }));
    speak(title);
  }
  const place = PLACE[s.step] ?? job.step;
  job.step = Math.max(job.step, place === 0 && job.step === 2 ? 3 : place);          // files fetched after the comparison are clips for the search
  $("#say").querySelectorAll(".steps li").forEach((li, i) => { li.className = queued ? "" : i < job.step ? "done" : i === job.step ? "now" : ""; if (li.className === "now") li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current"); });
  const got = s.files.at(-1), fact = FACTS[s.step]?.(s.facts ?? {}), fetched = got && `${plural(s.files.length, "file")} fetched, ${s.files.length === 1 ? "checksum matches" : "every checksum matches"}. Latest: ${got.name}, ${size(got.size)} in ${got.seconds} s`;
  $("#fact").textContent = [fact, s.step === "fetching" || !fact ? fetched : null].filter(Boolean).join(". ");
  if (fact) speak(fact);
  const old = state.demo ? sample : report, own = s.kind === "repair";
  board(own ? report : old, own ? { results: true } : { scan: job.step === 2 && s.kind !== "add-version", tested: s.tested, source: old && `Pictures from the last completed ${state.demo ? "run" : "check"}, ${when(old.started)}` });
}

// --- the result, in words
function words(r) {
  const of = x => r.shots.filter(s => s.state === x), fix = of("repair"), lost = of("unresolved"), kept = of("kept"), ns = a => a.map(s => s.n);
  if (r.result === "problem") return ["Sagit couldn't finish this check", r.problem];
  const pairs = a => a.map(s => `${s.clip} instead of ${s.search.match}${a.length > 1 ? ` in shot ${s.n}` : ""}`), same = a => a.every(s => file(s.clip) === file(s.search.match));
  if (r.result === "repaired") {
    const n = r.repaired.remaining, a = r.repaired.shots;
    return ["Your repaired project is ready", `${shotNames(a)} ${a.length === 1 ? "matches" : "match"} the approved video again. Sagit checked ${r.shots.length === 1 ? "it" : r.shots.length === 2 ? "both shots" : `all ${word(r.shots.length)} shots`} a second time${r.repaired.originals_unchanged ? ", and your original is unchanged" : ""}.`,
      n ? `${plural(n, "other difference")} ${n === 1 ? "remains" : "remain"}.` : null];
  }
  if (justKept === r.id) return ["You kept this change", `${shotNames(ns(kept))} ${kept.length === 1 ? "stays as it is" : "stay as they are"} in your project. Sagit saved nothing.`, lost.length || fix.length ? `${shotNames(ns([...fix, ...lost]))} still ${fix.length + lost.length === 1 ? "needs" : "need"} your decision.` : null];
  const all = [...fix, ...lost].sort((a, b) => a.n - b.n), title = `${shotNames(ns(all))} ${all.length === 1 ? "is not the one" : "are not the ones"} your client approved`;
  if (fix.length) return [title, `Your project is using ${fix.length === 1 ? "a different clip" : "different clips"}${same(fix) ? ` with the same name${fix.length === 1 ? "" : "s"}` : ""}: ${list(pairs(fix).slice(0, 4))}${fix.length > 4 ? `, and ${fix.length - 4} more` : ""}. The bottom row shows the repair.`,
    lost.length ? `Sagit found no reliable match for ${shotNames(ns(lost)).toLowerCase()}, so it won't change ${lost.length === 1 ? "it" : "them"}.` : null];
  if (lost.length) return [title, `Your project now uses ${list([...new Set(lost.map(s => s.clip))].slice(0, 3))}. Sagit couldn't find a reliable match.`,
    lost.some(s => s.search?.ask?.length) ? "A clip that matches may be a finished export. Say what it is below." : "It won't guess, so nothing was changed."];
  return [kept.length ? "No other swapped shots found" : "No swapped shots found", kept.length ? `You kept the change in ${shotNames(ns(kept)).toLowerCase()}. Small changes inside a shot, such as titles or logos, are not checked.` : "Small changes inside a shot, such as titles or logos, are not checked."];
}
const save = (r, shots, label = "Save repaired project") => h("button", { class: "main", onclick: act(async () => { await api(`checks/${r.id}/approve`, { shots }); await load(); }) }, label);
const keep = (r, n) => h("button", { onclick: act(async () => { await api(`checks/${r.id}/keep`, { shots: [n] }); justKept = r.id; report = null; await load(); toTop(); }) }, "Keep this change");
// The link is tried first, so a file that is no longer there is explained on this page.
const download = (r, label) => h("a", { class: "btn main", href: `/download/${r.id}`, onclick: ev => { ev.preventDefault(); act(async () => {
  const url = `/download/${r.id}`;
  if ((await fetch(url, { method: "HEAD" })).ok) return location.assign(url);
  const a = await fetch(url), e = await a.json().catch(() => ({}));
  throw new Error(a.status !== 404 && e.error || `This download is no longer available. Reload the page and run ${state.demo ? "the sample" : "a new check"} again.`);
})(ev); } }, label);
const close = label => h("button", { class: "main", onclick: () => { play(false); opened = null; render(); toTop(); } }, label);

function result(r) {
  const [title, ...lines] = words(r), live = !r.recorded && !r.earlier, fix = r.shots.filter(s => s.state === "repair").map(s => s.n), open = r.shots.filter(s => ["repair", "unresolved"].includes(s.state));
  const wait = live && ["repair", "unresolved"].includes(r.result), again = state.demo ? start("Check again") : check();
  speak(title);
  say(live && failure(), live && state.watch.look?.problem && h("p", { class: "notice bad" }, state.watch.look.problem),
    r.watched ? h("p", { class: "notice" }, `Recorded, not live. Sagit started this check by itself on ${told(r.watched.at)}, after its maker changed a clip in Box to test it.`)
    : r.recorded && h("p", { class: "notice" }, `This is a recording of the last completed run, from ${when(r.repaired.finished)}. It is not live.`),
    r.earlier && h("p", { class: "notice" }, `This is an earlier check, from ${when(r.started)}.`),
    h("h1", {}, title), lines.filter(Boolean).map(x => h("p", {}, x)), r.repair_problem && h("p", { class: "notice bad" }, r.repair_problem),
    r.stale?.length ? h("p", { class: "notice" }, `${list(r.stale.map(file))} changed since the project was last saved.${r.outdated_proxies.length ? " Its proxy is outdated, so Kdenlive's preview may show the old picture." : ""}`) : null,
    h("div", { class: "acts" },
      r.recorded ? [start(), h("button", { onclick: () => home(!report) }, "Go back")]
      : r.earlier ? close("Back to the newest check")
      : r.result === "repaired" ? [download(r, state.demo ? "Download repaired project file" : "Download repaired project"), state.demo ? reset() : check("Check again", "")]
      : r.code === "box-access" && !state.demo ? [h("button", { class: "main", onclick: change }, "Choose another folder"), check("Check again", "")]
      : [wait && fix.length ? save(r, fix, fix.length > 1 ? `Repair all ${word(fix.length)} shots` : undefined) : again, wait && open.length === 1 && keep(r, open[0].n), !wait && state.demo && reset(), wait && fix.length > 0 && !state.demo && check("Check again", "")]),
    h("p", { class: "note" }, `${r.project}, checked ${r.watched ? `on ${told(r.started)}` : when(r.started)} against approved version ${r.version.n}. ${r.trigger === "schedule" ? `Sagit started this check itself${r.because?.length ? `, because ${list(r.because.slice(0, 2))}${r.because.length > 2 ? ` and ${r.because.length - 2} more` : ""} changed` : ""}.` : live ? "You started this check." : ""}`));
  board(r, { results: true });
  decisions(r, wait ? open : [], fix);
}

// --- the right side: one row per video, one column per shot, and the same videos side by side below. All of it from one real check.
let shown = null, drawn = "", lanes = [], videos = [], still = [], pos = 0;
function board(r, { results = false, scan = false, tested = null, source = null, soon = false } = {}) {
  const has = Boolean(r?.shots.length) && r.result !== "problem";
  $("#hero").classList.toggle("solo", !has && !soon); $("#bench").hidden = $("#find").hidden = !has;
  if (!has) { play(false); shown = null; drawn = ""; videos = []; $("#views").replaceChildren(); return; }
  const done = results && r.result === "repaired", fixed = s => results && (done ? r.repaired.shots.includes(s.n) : s.state === "repair");
  const third = done ? "repaired" : r.shots.some(fixed) ? "repair" : results ? null : "wait", label = third === "repair" ? "Preview repair" : "Repaired";
  const rows = [["approved", "Approved video"], ["project", "Your project"], third && [third, label]].filter(Boolean), wide = r.width > r.height, key = `${r.id} ${third}`, first = shown?.id !== r.id;
  if (key !== drawn) {
    play(false); drawn = key; shown = r;
    const wrong = r.shots.find(s => results ? s.state !== "same" : true), picture = (row, s) => `/media/${r.id}/${row === "repair" && !fixed(s) ? "project" : row}-${s.n}.jpg`;          // the suggested repair leaves every other shot as it is
    $("#bench").classList.toggle("wide", wide); $("#names").replaceChildren(...rows.map(x => h("span", {}, x[1])));
    lanes = rows.map(([row], i) => h("div", { class: "lane" }, r.shots.map(s => h("button", { type: "button", class: `shot${row === "wait" ? " wait" : ""}`, disabled: row === "wait", tabindex: i === 1 ? "0" : "-1",
      onclick: () => { hush(); play(false); seek(s.at + Math.floor(s.length / 2)); if (i === 1) guess(r, s); } },
      row !== "wait" && h("img", { src: picture(row, s), alt: "", onerror: () => renew(r.id) })))));
    $("#lanes").replaceChildren(...lanes);
    videos = rows.filter(x => x[0] !== "wait").map(([row, name]) => h("video", { src: `/media/${r.id}/${row}.mp4`, poster: picture(row, wrong ?? r.shots[0]), muted: true, playsInline: true, preload: "auto", "aria-label": name }));
    still = videos.map(() => h("canvas", { "aria-hidden": "true" }));
    videos.forEach((v, i) => { v.onseeked = v.onloadeddata = () => live(i); });
    const lead = videos[0];
    lead.onplay = () => { $("#play").textContent = "Pause"; tick(); };
    lead.onpause = lead.onended = () => { $("#play").textContent = "Play"; videos.slice(1).forEach(v => v.pause()); };
    $("#views").className = `views${wide ? " wide" : rows.length === 2 ? " two" : ""}`;
    $("#views").replaceChildren(...rows.map(([row, name], i) => h("figure", {}, videos[i] ?? h("div", { class: "empty" }, "The repair shows here after a check"), h("figcaption", {}, name))));
    $("#seek").max = r.frames - 1;
    seek(wrong ? wrong.at + Math.floor(wrong.length / 2) : 0);
    if (wrong) { const row = $("#lanes"), b = lanes[1].children[wrong.n - 1]; row.scrollLeft = b.offsetLeft - (row.clientWidth - b.offsetWidth) / 2; }          // a long edit opens at the first wrong shot
  }
  const mark = () => lanes.forEach((lane, i) => [...lane.children].forEach((b, j) => {
    const s = r.shots[j], bad = results && i === 1 && ["repair", "unresolved"].includes(s.state), kept = results && i === 1 && s.state === "kept", good = i === 2 && fixed(s);
    b.classList.toggle("bad", bad); b.classList.toggle("kept", kept); b.classList.toggle("good", good); b.classList.toggle("scan", scan && i < 2);
    b.dataset.tag = bad ? "Wrong" : kept ? "Kept" : good ? (done ? "Repaired" : "Preview") : "";
    b.setAttribute("aria-label", `Shot ${s.n}, ${rows[i][1].toLowerCase()}${bad ? ", wrong clip" : kept ? ", change kept" : good ? ", right clip" : ""}`);
  }));
  if (first && results) requestAnimationFrame(() => requestAnimationFrame(mark)); else mark();          // a wrong shot is seen dropping out of line
  [...$("#views").children].forEach((f, i) => { f.className = !results ? "" : i === 1 && r.shots.some(s => ["repair", "unresolved"].includes(s.state)) ? "off" : i === 2 ? "fix" : ""; });
  $("#source").hidden = !source; $("#source").textContent = source ?? "";
  scores(r, results, tested);
  $("#report").replaceChildren(...results ? [proof(r)] : []);
}
function paint() {
  if (!shown) return;
  const r = shown, i = Math.max(0, r.shots.findIndex(s => pos >= s.at && pos < s.at + s.length)), range = $("#seek");
  range.value = pos; range.style.setProperty("--p", `${pos / (r.frames - 1) * 100}%`);
  range.setAttribute("aria-valuetext", `${clock(pos / r.fps)} of ${clock(r.frames / r.fps)}, shot ${i + 1}`);
  lanes.forEach(lane => [...lane.children].forEach((b, j) => b.classList.toggle("on", i === j)));
  videos.forEach((_, n) => live(n));
}
// The shot being played moves in its row too: the picture is copied from the video below.
function live(n) {
  const v = videos[n], c = still[n], b = $(".shot.on", lanes[n]);
  if (!v || !b) return;
  if (v.readyState < 2 || v.seeking) { if (c.parentNode !== b) c.remove(); return; }
  const W = b.clientWidth, H = b.clientHeight, k = Math.min(2, devicePixelRatio), scale = Math.max(W / v.videoWidth, H / v.videoHeight), w = W / scale, x = H / scale;
  if (c.width !== Math.round(W * k) || c.height !== Math.round(H * k)) { c.width = Math.round(W * k); c.height = Math.round(H * k); }
  c.getContext("2d").drawImage(v, (v.videoWidth - w) / 2, (v.videoHeight - x) / 2, w, x, 0, 0, c.width, c.height);
  if (c.parentNode !== b) b.append(c);
}
function seek(f) {
  pos = Math.max(0, Math.min(shown.frames - 1, Math.round(f)));
  videos.forEach(v => { v.currentTime = (pos + 0.5) / shown.fps; });
  paint();
}
function play(on) {
  if (!on || !videos.length) return videos.forEach(v => v.pause());
  if (videos[0].ended || pos >= shown.frames - 2) seek(0);
  videos.forEach(v => v.play().catch(() => {}));          // plays once and stops, so a page left open asks for nothing more
}
function tick() {
  const [lead, ...rest] = videos;
  if (!lead?.isConnected) return;
  for (const v of rest) if (Math.abs(v.currentTime - lead.currentTime) > 0.08) v.currentTime = lead.currentTime;
  pos = Math.min(shown.frames - 1, Math.floor(lead.currentTime * shown.fps)); paint();
  if (!lead.paused) requestAnimationFrame(tick);
}
$("#play").onclick = () => play(videos[0]?.paused);
$("#seek").oninput = e => { play(false); seek(+e.target.value); };
addEventListener("resize", () => paint());

// --- the scores. Before a check there are only names; during one, each score appears when it was measured.
const outcome = (r, q, name) => {
  const e = q.exports?.[name], t = q.tested[name], passed = t && t.ssim >= r.rules.ssim;
  return name === q.match ? "Right clip" : e?.why && e.known !== "footage" ? (passed ? "Possible export, matches" : "Possible export, rejected") : passed ? "Matches too" : "Rejected";
};
function scores(r, results, tested) {
  const bar = (name, score, text, pick) => {
    const fill = h("i"), box = h("div", { class: `clip${pick ? " pick" : ""}` }, h("div", {}, h("span", {}, name), h("span", { class: "st" }, score === null ? text : `${two(score)} ${text}`.trim())), h("div", { class: "bar" }, fill, h("b")));
    $("b", box).style.left = `${r.rules.ssim * 100}%`; fill.dataset.w = score === null ? 0 : Math.max(0, score) * 100;
    return box;
  };
  const searched = r.shots.filter(s => s.search), line = `The line marks ${two(r.rules.ssim)}, the lowest score Sagit accepts. 1 means identical.`, box = $("#clips");
  const rows = s => {
    const q = s.search, all = Object.entries(q.tested).map(([name, t]) => [name, t.ssim, name === s.clip ? "In your project now" : outcome(r, q, name), name === q.match]);
    if (!q.tested[s.clip]) all.push([s.clip, s.score.ssim, "In your project now", false]);
    return all.sort((a, b) => b[3] - a[3] || b[1] - a[1]);
  };
  let title, note = `${line} If nothing passes, it says so and changes nothing.`, parts;
  if (!results) {
    const names = [...new Set(searched.flatMap(s => rows(s).map(x => x[0])))].sort(), now = new Map((tested ?? []).map(t => [t.name, t.ssim]));
    title = tested ? "Testing the clips in your folder" : "Sagit tests the clips in your folder against the approved shot";
    parts = [...new Set([...names, ...now.keys()])].map(n => bar(n, now.get(n) ?? null, now.has(n) ? "" : "Not tested yet"));
  } else if (searched.length) {
    const one = searched.length === 1 && searched[0], q = one?.search, n = one && rows(one).length, more = searched.reduce((sum, s) => sum + Object.keys(s.search.quick).filter(c => !(c in s.search.tested) && c !== s.clip).length, 0);
    title = r.result === "repaired" && one ? `The right clip is back in shot ${one.n}` : one ? `${Big(word(n))} ${n === 1 ? "clip" : "clips"} tested, ${q.match ? "one clear match" : "no reliable match"}` : "Every clip Sagit tested";
    parts = searched.map(s => [searched.length > 1 && h("h3", {}, `Shot ${s.n}`), rows(s).map(x => bar(...x))]);
    if (more) note = `${note} ${Big(word(more))} more ${more === 1 ? "clip was" : "clips were"} ruled out at a quick look.`;
  } else {
    title = "How each shot scored"; note = line;
    parts = r.shots.map(s => bar(`Shot ${s.n}, ${s.clip}`, s.score.ssim, s.state === "kept" ? "Change kept" : "Matches", s.state === "same"));
  }
  $("#tested").textContent = title; $("#rule").textContent = note;
  const key = JSON.stringify([r.id, r.result, title, results, tested]);
  if (box.dataset.key === key) return;
  const before = new Map([...box.querySelectorAll(".clip")].map(c => [$("span", c).textContent, $("i", c).dataset.w]));
  box.dataset.key = key; box.replaceChildren(...parts.flat(9).filter(Boolean));
  box.querySelectorAll(".clip").forEach(c => { $("i", c).style.width = `${before.get($("span", c).textContent) ?? 0}%`; });
  requestAnimationFrame(() => requestAnimationFrame(() => box.querySelectorAll(".bar i").forEach(e => { e.style.width = `${e.dataset.w}%`; })));
}

// --- one decision per shot, when the first screen's buttons are not enough
const short = text => text.replace(/\d+\.\d{3,}/g, x => two(+x));           // checks from before December 28 have longer numbers in their text
function decisions(r, open, fix) {
  const asked = open.filter(s => s.search?.ask?.length);
  if (open.length < 2 && !asked.length) return;
  $("#decide").hidden = false;
  $("#decide .in").replaceChildren(h("h2", {}, open.length > 1 ? "Decide shot by shot" : "Is this a finished export?"), ...open.map(s => {
    const can = fix.includes(s.n);
    return h("div", { class: "choice" },
      h("div", {}, h("h3", {}, `Shot ${s.n}, ${clock(s.at / r.fps)} to ${clock((s.at + s.length) / r.fps)}`),
        h("p", {}, can ? ["Your project uses ", h("b", {}, s.clip), ". The approved shot matches ", h("b", {}, s.search.match), "."] : ["Your project uses ", h("b", {}, s.clip), `. ${short(s.search.why)}`]),
        !can && s.search.ask?.map(clip => sorting(r, s, clip))),
      open.length > 1 && h("div", { class: "acts" }, can && save(r, [s.n]), keep(r, s.n)));
  }));
}
// A video that may be a finished export. Sagit never offers it as footage; the editor says what it is.
function sorting(r, s, clip) {
  const e = s.search.exports[clip], can = !state.demo && !r.recorded && !r.earlier, choice = can ? state.exports[e.sha256] ?? null : null, later = choice !== (e.known ?? null);
  if (e.known === "approved") return h("div", { class: "sorting" }, h("p", {}, h("b", {}, clip), ": finished export. It is one of your approved videos, so Sagit does not offer it as footage."));
  const pick = (to, label) => h("button", { "aria-pressed": String(choice === to), onclick: act(async () => { state = await api(`checks/${r.id}/export`, { clip, choice: to }); render(); }) }, label);
  return h("div", { class: "sorting" }, h("p", {}, h("b", {}, clip), choice ? `: you said this is ${choice === "export" ? "a finished export" : "footage"}.${can && later ? " Sagit uses that from the next check on." : ""}` : `: possible export, because ${e.why}. Sagit does not offer it as footage.`),
    can && h("div", { class: "acts" }, pick("export", "It's an export"), pick("footage", "It's footage"), later && s.search.ask.includes(clip) && check()));
}

// --- the proof report: measurements only
function table(heads, rows, caption) {
  return h("details", {}, h("summary", {}, caption), h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": caption }, h("table", {}, h("caption", { class: "sr" }, caption), h("thead", {}, h("tr", {}, heads.map(x => h("th", { scope: "col" }, x)))), h("tbody", {}, rows.map(row => h("tr", { class: row.pick ? "pick" : "" }, row.map(c => h("td", {}, c))))))));
}
addEventListener("beforeprint", () => document.querySelectorAll("details:not([open])").forEach(d => { d.open = true; d.dataset.printing = ""; }));
addEventListener("afterprint", () => document.querySelectorAll("details[data-printing]").forEach(d => { d.open = false; delete d.dataset.printing; }));
function proof(r) {
  const score = x => x === undefined || x === null ? "" : two(x), hash = x => h("code", { class: "hash" }, x), was = $("#report details")?.open && $("#report").dataset.id === r.id;
  $("#report").dataset.id = r.id;
  const sorts = new Map(r.shots.flatMap(s => Object.keys(s.search?.exports ?? {}).filter(c => !(s.state === "unresolved" && s.search.ask.includes(c))).map(c => [c, s])));
  return h("details", { class: "sheet", open: was || false }, h("summary", {}, "Proof report"), h("div", { class: "body" },
    h("p", { class: "quiet" }, `Every number here was measured. A match needs a score of at least ${two(r.rules.ssim)}, and ${two(r.rules.margin)} more than the next-best clip. 1 means identical. Scores are rounded down to two decimals; the downloaded data has the full values.`),
    h("div", { class: "acts" }, h("button", { onclick: () => print() }, "Print or save as PDF"), h("a", { class: "btn", href: `/api/checks/${r.id}`, download: `sagit-${r.id}.json` }, "Download the data")),
    r.shots.filter(s => s.search).map(s => {
      const q = s.search, after = r.repaired?.after?.[s.n - 1], done = r.repaired?.shots.includes(s.n), maybe = Object.keys(q.exports ?? {}).filter(n => q.exports[n].why && q.exports[n].known !== "footage");
      const rows = Object.entries(q.tested).map(([name, t]) => Object.assign([name, score(q.quick[name]), score(t.ssim), outcome(r, q, name)], { pick: name === q.match }));
      const others = Object.entries(q.quick).filter(([name]) => !(name in q.tested)).map(([name, v]) => [name, score(v), "", maybe.includes(name) ? "Possible export, not offered" : "Rejected at the quick look"]);
      const bad = Object.entries(q.unusable).map(([name, why]) => [name, "", "", why === "too short or unreadable" ? "Too short for this shot, or couldn't be read. Check again to see which" : Big(why)]);
      return h("article", {}, h("h3", {}, `Shot ${s.n}`),
        h("div", { class: "frames" }, [["approved", "Approved video"], ["project", "Your project"], ...(done ? [["repaired", "Repaired"]] : q.match ? [["repair", "Preview repair"]] : [])].map(([v, label]) =>
          h("figure", {}, h("img", { src: `/media/${r.id}/${v}-${s.n}.jpg`, alt: `${label}, middle of shot ${s.n}` }), h("figcaption", {}, label)))),
        h("dl", {}, h("dt", {}, "Clip in your project"), h("dd", {}, `${s.clip}, score ${score(s.score.ssim)}`), h("dt", {}, "Result"), h("dd", {}, short(q.why)),
          done && [h("dt", {}, "Checked again after the repair"), h("dd", {}, `Score ${score(after.ssim)}`)],
          h("dt", {}, "How it searched"), h("dd", {}, `Looked at ${plural(Object.keys(q.quick).length, "clip")}, fully tested ${Object.keys(q.tested).length}, in ${q.seconds} seconds. `, q.suggested.length ? `The AI model suggested looking at ${list(q.suggested)} first. Only the scores decide.` : q.note ?? "")),
        table(["Clip", "Quick look", "Full test", "Outcome"], [...rows, ...others, ...bad], `Clips checked for shot ${s.n}`));
    }),
    sorts.size > 0 && h("article", {}, h("h3", {}, "Finished exports in your folder"), [...sorts].map(([clip, s]) => sorting(r, s, clip))),
    table(["Shot", "Starts at", "Clip", "Score", "Result"], r.shots.map(s => [s.n, clock(s.at / r.fps), s.clip, score(s.score.ssim), { same: "Matches", repair: "Different, match found", unresolved: "Different, no reliable match", kept: "Different, change kept" }[s.state]]), "Every shot in your project"),
    r.originals ? table(["File", "Size", "Checksum (SHA-256)"], r.originals.map(o => [o.name, size(o.size), hash(o.sha256)]), `Originals: ${(r.repaired ?? r).originals_unchanged ? "unchanged by this check" : "CHANGED during this check"}`) : null,
    r.approval && h("p", {}, `You approved this repair ${when(r.approval.at)}. The repaired copy is ${r.repaired?.file ?? "not saved yet"}${r.repaired ? ", with this SHA-256 checksum: " : "."}`, r.repaired && hash(r.repaired.sha256))));
}

// --- watching: the looks Sagit really made, with their real dates. A copper dot is a look that started a check, and opens what happened then.
let chosen = "";
function away() {
  const box = $("#away"), w = state.watch, own = !state.demo, looks = (own ? w.looks : state.watched?.looks) ?? [];
  box.hidden = own ? !state.settings || !state.versions.length || changing : !looks.length;
  if (box.hidden) return;
  const hits = looks.filter(l => l.started_check && l.because?.length), hit = hits.find(l => l.at === chosen) ?? hits.at(-1), days = new Set(), row = $("#day");
  const near = l => state.checks.find(c => c.trigger === "schedule" && c.started >= l.at && new Date(c.started) - new Date(l.at) < 600000);
  const time = own ? hour : zonedHour, name = own ? day : t => zoned(t, { month: "short", day: "numeric" });
  const date = t => { const d = name(t), was = days.has(d); days.add(d); return was ? null : h("small", {}, d); };
  const dot = (t, kind, said, press) => h("li", { class: kind }, press ? h("button", { class: "dot", "aria-pressed": String(kind.includes("hit")), "aria-label": `${name(t)}, ${time(t)}${said}`, onclick: press }) : h("i", { "aria-hidden": "true" }), h("span", {}, time(t), h("span", { class: "sr" }, said), date(t)));
  row.replaceChildren(...looks.map(l => hits.includes(l) ? dot(l.at, l === hit ? "hit" : "was", ", started a check", () => { hush(); chosen = l.at; away(); $("#day .hit .dot").focus({ preventScroll: true }); })
    : dot(l.at, l.problem ? "" : "ok", l.problem ? ", the look didn't work" : ", no changes")), ...own && w.on && w.next ? [dot(w.next, "", ", next look")] : []);
  row.classList.toggle("many", row.children.length > 8);
  if (row.scrollWidth > row.clientWidth) { row.tabIndex = 0; const e = hit ? row.children[looks.indexOf(hit)] : row.lastElementChild; row.scrollLeft = e.offsetLeft - row.clientWidth / 2; } else row.removeAttribute("tabindex");
  const found = hit && (hit.check ?? near(hit)), wrong = found?.swapped ?? [];
  $("#log").textContent = hit ? `${name(hit.at)}, ${time(hit.at)}. ${list(hit.because.slice(0, 3))} ${hit.because.length === 1 ? "has" : "have"} changed since the last look. Sagit started a check without being asked${found ? wrong.length ? `, and found that ${shotNames(wrong).toLowerCase()} ${wrong.length === 1 ? "was" : "were"} not what the client approved` : ", and every shot still matched" : ""}.`
    : looks.length ? "Nothing your project uses has changed in these looks, so Sagit has left you alone." : "Sagit has not looked at this folder yet.";
  $("#looking").replaceChildren(...own ? [found && h("button", { class: "main", onclick: act(async () => { opened = found.id === report?.id ? null : { ...await api(`checks/${found.id}`), earlier: true }; render(); toTop(); }) }, "See the check it started"),
    h("button", { onclick: act(async () => { state = await api("watch", { on: !w.on }); render(); $("#looking").lastElementChild.focus(); }) }, w.on ? "Pause watching" : "Turn on watching")].filter(Boolean)
    : [found?.id && !state.busy && !opened?.watched && h("a", { class: "btn main", href: EVENT }, "See the recorded check"), h("p", { class: "note" }, state.watched.note)].filter(Boolean));
}

// --- the owner's side: folder, versions and history
function side() {
  const box = $("#side"), s = state.settings, names = { clean: "No swapped shots", repair: "Match found", unresolved: "No reliable match", problem: "Not finished", repaired: "Repaired" };
  box.hidden = state.demo || !s || !state.versions.length || changing;
  if (box.hidden || $("#newer")?.children.length) return;          // don't close a list someone is choosing from
  $(".in", box).replaceChildren(
    h("div", {}, h("h2", {}, "Folder and project"), h("p", {}, `${s.project} in ${s.folder.name}. The project and the approved video stay in Box.`), h("button", { onclick: change }, "Change folder or project")),
    h("div", {}, h("h2", {}, "Approved versions"),
      h("ol", { class: "plain" }, state.versions.toReversed().map(v => h("li", {}, h("b", {}, `Version ${v.n}`), ` ${file(v.path)} `, h("span", { class: "quiet" }, `added ${when(v.added)}`)))),
      h("button", { onclick: act(async () => {
        const page = await api(`box?folder=${s.folder.id}`), more = $("#newer");
        more.replaceChildren(h("p", {}, "Which video did your client approve now? Earlier versions are kept."), ...page.files.filter(f => /\.(mp4|mov|mkv|webm)$/i.test(f.name)).map(f =>
          h("button", { class: "row", onclick: act(async () => { await api("versions", { path: f.name }); more.replaceChildren(); await load(); }) }, f.name)));
      }) }, "Add a newer approved video"), h("div", { id: "newer" })),
    h("div", {}, h("h2", {}, "Earlier checks"),
      state.checks.length ? h("ol", { class: "plain" }, state.checks.slice(0, 8).map((c, i) => h("li", {}, h("button", { class: "link", "aria-label": `${names[c.result]}, ${when(c.started)}. Open this check`, onclick: act(async () => { opened = i ? { ...await api(`checks/${c.id}`), earlier: true } : null; render(); toTop(); }) }, names[c.result]),
        " ", h("span", { class: "quiet" }, `${when(c.started)}, version ${c.version}, started by ${c.trigger === "schedule" ? "Sagit" : "you"}`)))) : h("p", { class: "quiet" }, "None yet.")));
}

// --- first use, and later "Change folder or project"
function change() { draft = { trail: [{ id: "0", name: "Box" }] }; changing = true; opened = null; render(); toTop(); }
function setup() {
  board(null);
  say(changing ? [h("h1", {}, "Change folder or project"), h("p", {}, "Your approved versions and checks for this project are kept."), h("div", { class: "acts" }, h("button", { onclick: () => { changing = false; render(); toTop(); } }, "Go back"))]
    : [h("h1", {}, "Choose the project Sagit should watch"), h("p", {}, "Sagit checks that every shot in your video project is still the one your client approved."),
      h("p", {}, "If a shot was swapped, Sagit finds the right clip in your footage and shows you both. It saves a repair only when you approve it, always as a separate copy."), failure()],
    h("section", { class: "setup", id: "setup", "aria-label": "Folder and project" }));
  choose();
}
async function choose() {
  const box = $("#setup"), here = draft.trail.at(-1);
  box.replaceChildren(h("p", { class: "quiet" }, `Opening ${here.name}…`));
  let page;
  try { page = await api(`box?folder=${here.id}`); } catch (e) {
    return box.replaceChildren(h("p", { class: "notice bad" }, e.message), h("button", { onclick: choose }, "Try again"));
  }
  const projects = page.files.filter(f => f.name.endsWith(".kdenlive")), clips = page.files.filter(f => /\.(mp4|mov|mkv|webm)$/i.test(f.name));
  const ready = here.id !== "0" && projects.length && clips.length;
  const pick = (title, name, files) => h("fieldset", {}, h("legend", {}, title), files.map(f =>
    h("label", { class: "row" }, h("input", { type: "radio", name, value: f.name, required: true, checked: files.length === 1 }), h("span", {}, f.name), h("span", { class: "quiet num" }, size(f.size)))));
  box.replaceChildren(
    h("h2", {}, "Choose your footage folder"),
    h("nav", { class: "trail", "aria-label": "Folder" }, draft.trail.map((t, i) => i < draft.trail.length - 1
      ? h("button", { class: "link", onclick: () => { draft.trail.length = i + 1; choose(); } }, t.name) : h("span", { "aria-current": "true" }, t.name))),
    ready ? h("form", { onsubmit: e => e.preventDefault() }, pick("Which project should Sagit check?", "project", projects), pick("Which video did your client approve?", "approved", clips),
      h("button", { class: "main", onclick: act(async () => {
        const f = $("form", box);
        if (!f.reportValidity()) throw new Error("Choose one project and one approved video.");
        await api("setup", { folder: here.id, name: here.name, project: f.project.value, approved: f.approved.value });
        report = null; changing = false; await load();
      }) }, "Use this folder"))
      : h("p", { class: "quiet" }, here.id === "0" ? "Open the folder that holds your project." : "Sagit needs a Kdenlive project and an approved video in the same folder. Open another folder, or add them in Box."),
    ...(page.folders.length ? [ready && h("h2", {}, "Or open another folder"), h("ul", { class: "folders" }, page.folders.map(f => h("li", {}, h("button", { class: "row", onclick: () => { draft.trail.push(f); choose(); } }, f.name))))].filter(Boolean) : []));
}
load();
