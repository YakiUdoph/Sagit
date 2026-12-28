// Sagit's page. It only shows what the worker recorded: no made-up progress and no made-up results.
const $ = (s, at = document) => at.querySelector(s);
const main = $("#main");
let state = null, report = null, timer = null, spoken = "", worked = false, draft = { trail: [{ id: "0", name: "Box" }] };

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
  e.append(...kids.flat(9).filter(k => k !== null && k !== undefined && k !== false));
  return e;
}
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}.${Math.floor((s % 1) * 10 + 1e-6)}`;
const when = t => new Date(t).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const size = b => b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1e3))} KB`;
const file = p => p.split("/").pop();
const list = a => a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a.at(-1)}`;
const shotNames = a => a.length === 1 ? `Shot ${a[0]}` : `Shots ${list(a)}`;

async function api(path, body) {
  const r = await fetch(`/api/${path}`, body === undefined ? {} : { method: "POST", headers: { "X-Sagit": "1", "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({ error: "Sagit gave an answer this page could not read. Reload the page." }));
  if (!r.ok) throw new Error(data.error);
  return data;
}
function say(text) { if (text !== spoken) { spoken = text; $("#live").textContent = text; } }
function complain(e) {
  $("#problem")?.remove();
  const text = e instanceof TypeError ? "Sagit can't be reached. Check your connection and try again." : e.message;
  main.prepend(h("p", { id: "problem", class: "notice bad", role: "alert" }, text));
}
const act = f => async ev => {
  const b = ev.currentTarget;
  b.disabled = true;
  try { await f(); } catch (e) { complain(e); b.disabled = false; }
};

// --- loading. While a job runs the page asks every second. When idle it doesn't ask at all, so the Sprite can sleep.
async function load(fresh = false) {
  clearTimeout(timer);
  try {
    state = await api("state");
    const newest = state.checks[0]?.id;
    if (!newest && !state.busy && !report?.recorded) report = null;
    if (newest && !state.busy && (fresh || !report || report.id !== newest || report.old)) report = await api(`checks/${newest}`);
    if (state.busy && report) report.old = true;
    render();
  } catch (e) { complain(e); }
  if (state?.busy) timer = setTimeout(load, 1000);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && !state?.busy) load(true); });

function render() {
  if (state.demo) return demo();
  const s = state.settings, look = state.look;
  $("#where").replaceChildren(...(s ? [h("span", {}, s.folder.name), h("span", { class: "quiet" }, s.watching ? (look ? `Watching. Last look ${when(look.at)}` : "Watching") : "Not watching")] : []));
  if (state.busy && state.status) { worked = true; return working(state.status); }
  if (!s || !state.versions.length) return welcome();
  result();
  if (worked) { worked = false; main.focus({ preventScroll: true }); scrollTo(0, 0); }      // the buttons that were pressed are gone
}

// --- first use, and later "Change project"
function change() {
  draft = { trail: [{ id: "0", name: "Box" }] };
  main.replaceChildren(h("section", { class: "setup" }, h("h1", {}, "Change folder or project"), h("p", { class: "quiet" }, "Your approved versions and checks for this project are kept."), h("button", { onclick: () => render() }, "Go back")), h("section", { class: "setup", id: "setup" }));
  main.focus({ preventScroll: true }); scrollTo(0, 0); choose();
}
function welcome() {
  const failed = state.status?.problem;
  main.replaceChildren(h("section", { class: "intro" },
    h("h1", {}, "Sagit checks that every shot in your video project is still the one your client approved."),
    h("p", {}, "If a shot was swapped, Sagit finds the right clip in your footage and shows you both. It saves a repair only when you approve it, always as a separate copy."),
    failed && h("p", { class: "notice bad" }, failed)),
    h("section", { class: "setup", id: "setup" }));
  choose();
}
async function choose() {
  const box = $("#setup"), here = draft.trail.at(-1);
  box.replaceChildren(h("p", { class: "quiet" }, `Opening ${here.name}…`));
  let page;
  try { page = await api(`box?folder=${here.id}`); } catch (e) {
    return box.replaceChildren(h("p", { class: "notice bad" }, e.message), h("button", { onclick: choose }, "Try again"));
  }
  const projects = page.files.filter(f => f.name.endsWith(".kdenlive")), videos = page.files.filter(f => /\.(mp4|mov|mkv|webm)$/i.test(f.name));
  const ready = here.id !== "0" && projects.length && videos.length;
  const pick = (title, name, files) => h("fieldset", {}, h("legend", {}, title), files.map(f =>
    h("label", { class: "row" }, h("input", { type: "radio", name, value: f.name, required: true, checked: files.length === 1 }), h("span", {}, f.name), h("span", { class: "quiet num" }, size(f.size)))));
  box.replaceChildren(
    h("h2", {}, "Choose your footage folder"),
    h("nav", { class: "trail", "aria-label": "Folder" }, draft.trail.map((t, i) => i < draft.trail.length - 1
      ? h("button", { class: "link", onclick: () => { draft.trail.length = i + 1; choose(); } }, t.name) : h("span", { "aria-current": "true" }, t.name))),
    ready ? h("form", { onsubmit: e => e.preventDefault() }, pick("Which project should Sagit check?", "project", projects), pick("Which video did your client approve?", "approved", videos),
      h("button", { class: "main", onclick: act(async () => {
        const f = $("form", box);
        if (!f.reportValidity()) throw new Error("Choose one project and one approved video.");
        await api("setup", { folder: here.id, name: here.name, project: f.project.value, approved: f.approved.value });
        report = null; await load();
      }) }, "Use this folder"))
      : h("p", { class: "quiet" }, here.id === "0" ? "Open the folder that holds your project." : "Sagit needs a Kdenlive project and an approved video in the same folder. Open another folder, or add them in Box."),
    ...(page.folders.length ? [ready && h("h2", {}, "Or open another folder"), h("ul", { class: "folders" }, page.folders.map(f => h("li", {}, h("button", { class: "row", onclick: () => { draft.trail.push(f); choose(); } }, f.name))))].filter(Boolean) : []));
}

// --- the public demo: one fixed sample, the same check
const START = "Check the sample project";
function start(label = START) {
  return h("button", { class: "main", disabled: !state.left, onclick: act(async () => { await api("check", {}); report = null; await load(); }) }, label);
}
function demo() {
  $("#where").replaceChildren(h("span", {}, "Sample project"), h("span", { class: "quiet" }, "Public demo"));
  if (state.busy && state.status) { worked = true; return working(state.status); }
  const failed = state.status?.problem;
  if (report && (state.checks.length || report.recorded)) { result(); } else {
    const intro = h("section", { class: "head" }, h("h1", {}, "Sagit checks that every shot in your video project is still the one your client approved."),
      failed && h("p", { class: "notice bad" }, failed),
      h("p", {}, "In this sample, two clips have the same file name, and the project now uses the wrong one. Sagit fetches the files from Box, finds the swapped shot and looks for the right clip."),
      h("p", { class: "quiet" }, state.left ? "Every check is live and takes about a minute." : "The demo has reached its limit of live checks for today."),
      h("div", { class: "acts" }, start(), state.recorded && h("button", { onclick: act(recorded) }, "See the last completed run")));
    main.replaceChildren(h("div", { class: "verdict" }, intro), h("section", { class: "about" }, h("h2", {}, "What this demo does"), h("ul", {}, [
      "Each check downloads the sample again from a Box account that holds only these files, and compares their checksums first.",
      "Kdenlive renders the project, and measured frame comparison decides every match. An AI model may suggest which clips to look at first. In our tests it did no better than a simple rule.",
      "You decide about the repair. It is saved to a temporary copy that only you can open.",
      "Small changes inside a shot, such as titles or logos, can go unnoticed. Sagit checks the picture only, in projects with one video track.",
      "The sample is upscaled phone video, filmed by Sagit's maker."].map(x => h("li", {}, x)))));
    if (state.recorded) api(`checks/${state.recorded.id}`).then(r => {
      if (intro.isConnected) intro.after(h("figure", { class: "sample" }, strips({ ...r, result: "repair", still: true }), h("figcaption", {}, `From the last completed run, ${when(r.repaired.finished)}`)));
    }).catch(() => {});
  }
  if (worked) { worked = false; main.focus({ preventScroll: true }); scrollTo(0, 0); }
}
async function recorded() {
  report = { ...await api(`checks/${state.recorded.id}`), recorded: true };
  render(); main.focus({ preventScroll: true }); scrollTo(0, 0);
}

// --- while a job runs
const STEPS = {
  queued: f => f.ahead === 1 ? "Someone else's check is running. You are next" : `${f.ahead} checks are ahead of yours`,
  starting: () => "Starting", fetching: () => "Fetching your files from Box", "box-wait": () => "Waiting for Box to answer. This can take a few minutes", "box-back": () => "Box answered. Carrying on", rendering: () => "Rendering the project from its source files",
  comparing: f => `Comparing ${plural(f.shots, "shot")} with your approved video`, looking: f => `Looking at ${plural(f.clips, "clip")} for shot ${f.shot}`,
  testing: f => `Testing the best ${plural(f.clips.length, "clip")} for shot ${f.shot}`, previews: () => "Preparing the previews", done: () => "Finishing",
};
const TITLES = { check: "Checking your project", demo: "Checking the sample project", look: "Checking your project", repair: "Saving your repaired project", "add-version": "Adding your approved video" };
function working(s) {
  const step = (STEPS[s.step] ?? STEPS.starting)(s.facts ?? {});
  say(step);
  let box = $("#work");
  if (!box) {
    box = h("section", { id: "work", class: "work" }, h("h1", {}), h("p", { class: "step" }), h("ol", { class: "log" }));
    main.replaceChildren(box);
  }
  $("h1", box).textContent = TITLES[s.kind] ?? "Working";
  $(".step", box).textContent = step;
  const rows = [...s.files.map(f => [`Fetched ${f.name}`, `${size(f.size)} in ${f.seconds} s, checksum matches`]), ...s.tested.map(t => [`Tested ${t.name}`, `score ${t.ssim.toFixed(2)}`])];
  const log = $(".log", box);
  for (const [a, b] of rows.slice(log.children.length)) log.append(h("li", {}, h("span", {}, a), h("span", { class: "quiet num" }, b)));
}

// --- the result
function headline(r) {
  const of = x => r.shots.filter(s => s.state === x).map(s => s.n), fix = of("repair"), lost = of("unresolved");
  if (r.result === "problem") return ["Sagit couldn't finish this check", r.problem];
  if (r.result === "repaired") {
    const n = r.repaired.remaining;
    return ["Your repaired project is ready", `${shotNames(r.repaired.shots)} ${r.repaired.shots.length === 1 ? "matches" : "match"} your approved video again. Your original is unchanged.${n ? ` ${plural(n, "other difference")} ${n === 1 ? "remains" : "remain"}.` : ""}`];
  }
  if (fix.length) return [`${shotNames(fix)} ${fix.length === 1 ? "is" : "are"} different. We found the ${fix.length === 1 ? "original" : "originals"}.`, lost.length ? `${shotNames(lost)} ${lost.length === 1 ? "is" : "are"} different too, but we couldn't find a reliable match.` : "Look at the repair below, then decide."];
  if (lost.length) return [`${shotNames(lost)} ${lost.length === 1 ? "is" : "are"} different. We couldn't find a reliable match.`, "Sagit won't guess. The proof report shows every clip it tested."];
  const kept = of("kept");
  if (kept.length) return ["No other swapped shots found", `You kept the change in ${shotNames(kept).toLowerCase()}. Small changes inside a shot, such as titles or logos, are not checked.`];
  return ["No swapped shots found", "Small changes inside a shot, such as titles or logos, are not checked."];
}
const check = () => act(async () => { await api("check", {}); await load(); });

function result() {
  const failed = state.status?.problem, r = report;
  if (!r) {
    main.replaceChildren(failed && h("p", { class: "notice bad" }, failed) || "", h("section", { class: "head" }, h("h1", {}, "Ready to check your project"),
      h("p", {}, `Sagit will compare ${state.settings.project} with ${file(state.versions.at(-1).path)}.`), h("div", { class: "acts" }, h("button", { class: "main", onclick: check() }, "Check my project"))), side());
    return;
  }
  const [title, text] = headline(r), live = !r.recorded, again = state.demo ? () => start("Run the sample again") : cls => h("button", { class: cls, onclick: check() }, "Check again");
  say(title);
  const media = r.shots.length > 0 && r.result !== "problem", fix = r.shots.filter(s => s.state === "repair").map(s => s.n), open = r.shots.filter(s => ["repair", "unresolved"].includes(s.state)).map(s => s.n);
  main.replaceChildren(
    failed && live ? h("p", { class: "notice bad" }, failed) : "",
    live ? "" : h("p", { class: "notice" }, `This is a recording of the last completed run, from ${when(r.repaired.finished)}. It is not live.`),
    h("div", { class: "verdict" }, h("section", { class: `head ${r.result}` },
      h("h1", {}, title.split(/(?<=\.) /).map(x => h("span", {}, x))), h("p", {}, text),
      r.repair_problem && h("p", { class: "notice bad" }, r.repair_problem),
      r.stale?.length ? h("p", { class: "notice" }, `${list(r.stale.map(file))} changed since the project was last saved.${r.outdated_proxies.length ? " Its proxy is outdated, so Kdenlive's preview may show the old picture." : ""}`) : null,
      h("p", { class: "quiet" }, `${r.project}, checked ${when(r.started)} against approved version ${r.version.n}`),
      h("div", { class: "acts" },
        r.result === "repaired" && live && h("a", { class: "button main", href: `/download/${r.id}` }, state.demo ? "Download repaired project file" : "Download repaired project"),
        !fix.length || r.result !== "repair" ? again(r.result === "repaired" ? "" : "main") : null)),
    media && strips(r)), media ? player(r) : "",
    r.result === "repair" ? decision(r, fix) : r.result === "unresolved" ? decision(r, []) : "",
    r.shots.length ? proof(r) : "", state.demo ? "" : side());
  if (open.length) $("#player")?.dispatchEvent(new CustomEvent("goto", { detail: open[0] }));
}

// Approved shots above, the project's shots below. A swapped shot drops out of line.
function strips(r) {
  const words = { same: "Matches", repair: "Different", unresolved: "Different", kept: "Change kept" };
  const now = r.result === "repaired" ? n => r.repaired.shots.includes(n) ? "repaired" : "project" : () => "project";
  return h("section", { class: "strips", "aria-label": "Shots, approved video above and your project below" },
    h("div", { class: "names", "aria-hidden": "true" }, h("span", {}, "Approved"), h("span", {}, r.result === "repaired" ? "Repaired" : "Your project")),
    h("p", { class: "rows quiet", "aria-hidden": "true" }, `Top: approved. Bottom: ${r.result === "repaired" ? "repaired" : "your project"}.`),
    h("ol", {}, r.shots.map(s => {
      const fixed = r.result === "repaired" && r.repaired.shots.includes(s.n), look = fixed ? "same" : s.state;
      return h("li", { class: look }, h(r.still ? "div" : "button", r.still ? { class: "still" } : { onclick: () => $("#player").dispatchEvent(new CustomEvent("goto", { detail: s.n })), "aria-label": `Shot ${s.n}: ${fixed ? "Repaired" : words[s.state]}. Go to this shot.` },
        h("img", { src: `/media/${r.id}/approved-${s.n}.jpg`, alt: "", loading: "lazy" }), h("img", { src: `/media/${r.id}/${now(s.n)}-${s.n}.jpg`, alt: "", loading: "lazy" }),
        h("span", { class: "tag" }, h("b", {}, s.n), " ", fixed ? "Repaired" : words[s.state])));
    })));
}

function player(r) {
  const views = [["approved", "Approved"], ["project", r.result === "repaired" ? "Before repair" : "Your project"]];
  if (r.result === "repaired") views.push(["repaired", "Repaired"]);
  else if (r.shots.some(s => s.search?.match)) views.push(["repair", "Preview repair"]);
  const total = r.frames / r.fps, videos = views.map(([v, label]) => h("video", { src: `/media/${r.id}/${v}.mp4`, muted: true, playsInline: true, preload: "auto", "aria-label": label }));
  const [lead, ...rest] = videos;
  const range = h("input", { type: "range", min: 0, max: r.frames - 1, step: 1, value: 0, "aria-label": "Position in the video" });
  const time = h("output", { class: "num" }, clock(0)), play = h("button", { class: "play", "aria-label": "Play" }, "Play");
  const show = () => {
    const f = Math.min(r.frames - 1, Math.round(lead.currentTime * r.fps)), s = r.shots.find(x => f >= x.at && f < x.at + x.length);
    range.value = f; time.textContent = `${clock(f / r.fps)} / ${clock(total)}`;
    document.querySelectorAll(".strips li").forEach((e, i) => e.classList.toggle("now", i + 1 === s?.n));
    range.setAttribute("aria-valuetext", `${clock(f / r.fps)}, shot ${s?.n ?? ""}`);
  };
  const seek = f => { for (const v of videos) v.currentTime = (f + 0.5) / r.fps; };
  const paused = p => { play.textContent = p ? "Play" : "Pause"; play.setAttribute("aria-label", play.textContent); };
  const tick = () => {
    for (const v of rest) if (Math.abs(v.currentTime - lead.currentTime) > 1.5 / r.fps) v.currentTime = lead.currentTime;
    show(); if (!lead.paused && lead.isConnected) requestAnimationFrame(tick);
  };
  play.onclick = () => { if (lead.paused) { if (lead.ended || lead.currentTime > total - 0.1) seek(0); videos.forEach(v => v.play().catch(() => {})); } else videos.forEach(v => v.pause()); };
  lead.onplay = () => { paused(false); tick(); };
  lead.onpause = lead.onended = () => { paused(true); rest.forEach(v => v.pause()); show(); };
  lead.onseeked = show;
  range.oninput = () => { videos.forEach(v => v.pause()); seek(+range.value); };
  const box = h("section", { id: "player", class: "player", "aria-label": "Previews, played in step" },
    h("div", { class: "switch", role: "group", "aria-label": "Which preview to show" }, views.map(([v, label], i) => h("button", { "aria-pressed": String(i === views.length - 1), onclick: () => pick(i) }, label))),
    h("div", { class: `views ${r.width > r.height ? "wide" : ""}` }, videos.map((v, i) => h("figure", {}, v, h("figcaption", {}, views[i][1])))),
    h("div", { class: "bar" }, play, h("div", { class: "track" }, range, h("div", { class: "marks", "aria-hidden": "true" }, r.shots.map(s => { const m = h("i", { class: s.state }); m.style.flexGrow = s.length; return m; }))), time));
  const pick = i => { box.querySelectorAll(".switch button").forEach((b, j) => b.setAttribute("aria-pressed", String(i === j))); box.querySelectorAll("figure").forEach((f, j) => f.classList.toggle("on", i === j)); };
  box.addEventListener("goto", e => { const s = r.shots[e.detail - 1]; videos.forEach(v => v.pause()); seek(s.at + Math.floor(s.length / 2)); });
  pick(views.length - 1); show();
  return box;
}

function decision(r, fix) {
  const open = r.shots.filter(s => ["repair", "unresolved"].includes(s.state));
  return h("section", { class: "decide" }, open.map(s => {
    const can = fix.includes(s.n);
    return h("div", { class: "choice" },
      h("div", {}, h("h2", {}, `Shot ${s.n}, ${clock(s.at / r.fps)} to ${clock((s.at + s.length) / r.fps)}`),
        h("p", {}, can ? ["Your project uses ", h("b", {}, s.clip), ". The approved shot matches ", h("b", {}, s.search.match), "."] : ["Your project uses ", h("b", {}, s.clip), `. ${s.search.why}`]),
        can && h("p", { class: "quiet" }, "Sagit saves a separate copy of the project and checks it again. Your original stays as it is.")),
      h("div", { class: "acts" },
        can && h("button", { class: "main", onclick: act(async () => { await api(`checks/${r.id}/approve`, { shots: [s.n] }); await load(); }) }, "Save repaired project"),
        h("button", { onclick: act(async () => { await api(`checks/${r.id}/keep`, { shots: [s.n] }); report = null; await load(); }) }, "Keep this change")));
  }), fix.length > 1 && h("div", { class: "acts" }, h("button", { class: "main", onclick: act(async () => { await api(`checks/${r.id}/approve`, { shots: fix }); await load(); }) }, `Repair all ${fix.length} shots`)));
}

// --- the proof report: measurements only
function table(heads, rows, caption, open = false) {
  return h("details", { open }, h("summary", {}, caption), h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": caption }, h("table", {}, h("caption", { class: "sr" }, caption), h("thead", {}, h("tr", {}, heads.map(x => h("th", { scope: "col" }, x)))), h("tbody", {}, rows.map(row => h("tr", { class: row.pick ? "pick" : "" }, row.map(c => h("td", {}, c))))))));
}
addEventListener("beforeprint", () => document.querySelectorAll("details").forEach(d => { d.open = true; }));
function proof(r) {
  const score = x => x === undefined || x === null ? "" : x.toFixed(3), hash = x => h("code", { title: x }, x.slice(0, 16));
  return h("section", { class: "proof" },
    h("div", { class: "title" }, h("h2", {}, "Proof report"), h("button", { class: "link", onclick: () => print() }, "Print or save as PDF"), h("a", { class: "link", href: `/api/checks/${r.id}`, download: `sagit-${r.id}.json` }, "Download the data")),
    h("p", { class: "quiet" }, `Every number here was measured. A match needs a score of at least ${r.rules.ssim}, and ${r.rules.margin} more than the next-best clip. 1 means identical.`),
    r.shots.filter(s => s.search).map(s => {
      const q = s.search, after = r.repaired?.after?.[s.n - 1], done = r.repaired?.shots.includes(s.n);
      const rows = Object.entries(q.tested).map(([name, t]) => Object.assign([name, score(q.quick[name]), score(t.ssim), name === q.match ? "Chosen" : t.ssim >= r.rules.ssim ? "Matches too" : "Rejected"], { pick: name === q.match }));
      const others = Object.entries(q.quick).filter(([name]) => !(name in q.tested)).map(([name, v]) => [name, score(v), "", "Rejected at the quick look"]);
      const bad = Object.entries(q.unusable).map(([name, why]) => [name, "", "", why[0].toUpperCase() + why.slice(1)]);
      return h("article", {}, h("h3", {}, `Shot ${s.n}`),
        h("div", { class: "frames" }, [["approved", "Approved"], ["project", "Your project"], ...(done ? [["repaired", "Repaired"]] : q.match ? [["repair", "Preview repair"]] : [])].map(([v, label]) =>
          h("figure", {}, h("img", { src: `/media/${r.id}/${v}-${s.n}.jpg`, alt: `${label}, middle of shot ${s.n}` }), h("figcaption", {}, label)))),
        h("dl", {}, h("dt", {}, "Clip in your project"), h("dd", {}, `${s.clip}, score ${score(s.score.ssim)}`), h("dt", {}, "Result"), h("dd", {}, q.why),
          done && [h("dt", {}, "Checked again after the repair"), h("dd", {}, `Score ${score(after.ssim)}`)],
          h("dt", {}, "How it searched"), h("dd", {}, `Looked at ${plural(Object.keys(q.quick).length, "clip")}, fully tested ${Object.keys(q.tested).length}, in ${q.seconds} seconds. `, q.suggested.length ? `The AI model suggested looking at ${list(q.suggested)} first. Only the scores decide.` : q.note ?? "")),
        table(["Clip", "Quick look", "Full test", "Outcome"], [...rows, ...others, ...bad], `Clips checked for shot ${s.n}`, true));
    }),
    table(["Shot", "Starts at", "Clip", "Score", "Result"], r.shots.map(s => [s.n, clock(s.at / r.fps), s.clip, score(s.score.ssim), { same: "Matches", repair: "Different, match found", unresolved: "Different, no reliable match", kept: "Different, change kept" }[s.state]]), "Every shot in your project"),
    r.originals ? table(["File", "Size", "Checksum (SHA-256)"], r.originals.map(o => [o.name, size(o.size), hash(o.sha256)]), `Originals: ${(r.repaired ?? r).originals_unchanged ? "unchanged by this check" : "CHANGED during this check"}`) : null,
    r.approval && h("p", {}, `You approved this repair ${when(r.approval.at)}. The repaired copy is ${r.repaired?.file ?? "not saved yet"}${r.repaired ? ", checksum " : "."}`, r.repaired && hash(r.repaired.sha256)));
}

// --- versions, history, settings
function side() {
  const s = state.settings, words = { clean: "No swapped shots", repair: "Match found", unresolved: "No reliable match", problem: "Not finished", repaired: "Repaired" };
  return h("section", { class: "side" },
    h("div", {}, h("h2", {}, "Watching"),
      h("p", {}, s.watching ? `Sagit looks at ${s.folder.name} every hour and checks the project when it or its footage changes. It sleeps in between.` : "Sagit only checks when you ask."),
      state.look?.problem && h("p", { class: "notice bad" }, state.look.problem),
      h("button", { "aria-pressed": String(s.watching), onclick: act(async () => { state = await api("watch", { on: !s.watching }); render(); }) }, s.watching ? "Pause watching" : "Watch this folder"),
      h("button", { class: "link", onclick: change }, "Change folder or project")),
    h("div", {}, h("h2", {}, "Approved versions"),
      h("ol", { class: "plain" }, state.versions.toReversed().map(v => h("li", {}, h("b", {}, `Version ${v.n}`), ` ${file(v.path)} `, h("span", { class: "quiet" }, `added ${when(v.added)}`)))),
      h("button", { onclick: act(async () => {
        const page = await api(`box?folder=${s.folder.id}`), box = $("#newer");
        box.replaceChildren(h("p", {}, "Which video did your client approve now? Earlier versions are kept."), ...page.files.filter(f => /\.(mp4|mov|mkv|webm)$/i.test(f.name)).map(f =>
          h("button", { class: "row", onclick: act(async () => { await api("versions", { path: f.name }); await load(); }) }, f.name)));
      }) }, "Add a newer approved video"), h("div", { id: "newer" })),
    h("div", {}, h("h2", {}, "Earlier checks"),
      state.checks.length ? h("ol", { class: "plain" }, state.checks.slice(0, 6).map(c => h("li", {}, h("b", {}, words[c.result]), " ", h("span", { class: "quiet" }, `${when(c.started)}, version ${c.version}${c.trigger === "schedule" ? ", started by a change" : ""}`)))) : h("p", { class: "quiet" }, "None yet.")));
}
load();
