// SPDX-License-Identifier: Apache-2.0
"use strict";
const $ = (s) => document.querySelector(s);
const main = $("#main"),
  modal = $("#modal");
const escapeMap = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const h = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => escapeMap[c]);
const glyphs = {
  inbox: "M4 4h16l2 10v6H2v-6z M2 14h6l2 3h4l2-3h6",
  eval: "M3 4v16h18 M7 15l4-5 4 2 6-8 M17 4h4v4",
  value: "M3 19V9h4v10z M10 19V5h4v14z M17 19V2h4v17z",
  skills: "M12 5c-3-2-6-2-10-1v15c4-1 7-1 10 1 3-2 6-2 10-1V4c-4-1-7-1-10 1v15",
  team: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 11a4 4 0 1 1 0-8 4 4 0 1 1 0 8 M17 4a4 4 0 0 1 0 7 M22 21v-2a4 4 0 0 0-3-4",
  plus: "M5 12h14M12 5v14",
  close: "M6 6l12 12M6 18L18 6",
  ok: "M4 12l5 5L20 6",
  arrow: "M5 12h14m-6-6 6 6-6 6",
  back: "M19 12H5m6-6-6 6 6 6",
  copy: "M9 9h12v12H9z M15 5V3H3v12h2",
  replay: "M4 4v6h6 M4 10a8.5 8.5 0 1 1 1 7",
  pulse: "M2 12h5l3-9 4 18 3-9h5",
  change: "M5 4h14v16H5z M8 9h8M8 13h8M8 17h4",
  check: "M12 2l8 3v7q0 6-8 10-8-4-8-10V5z M8 12l3 3 5-6",
  target: "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0 M8 12a4 4 0 1 0 8 0 4 4 0 1 0-8 0",
  clock: "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0 M12 7v5l3 2",
  file: "M5 3h9l5 5v13H5z M14 3v6h5 M9 13h6 M9 17h4",
};
function icon(name, size = 17) {
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${glyphs[name]}"/></svg>`;
}
const pages = { inbox: "Inbox", eval: "Evals", value: "Value", skills: "Skills" };
const names = { ticket: "Mock ticket", metric: "Metric window", change: "Change log" };
const providers = { rules: "Deterministic rules", dsh: "DSH · mock model", local: "Local model" };
const decision = {
  propose: "Proposed note",
  hold: "Needs evidence",
  escalate: "Escalate",
  abstain: "Abstained",
};
const timestamp = (t) =>
  new Date(t * 1000).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
const amount = (n) => (n == null ? "—" : "$" + Number(n).toFixed(4));
const can = (action) => board.grants.includes(action);
let board,
  work,
  report,
  token = "",
  selectedReview = false,
  panel = "Overview",
  selectedRun = 0;
let busy = false,
  last = "",
  refreshCount = 0,
  toastId;
function route() {
  const [, team = "", page = "inbox", id = "", rev = "", kind = ""] = location.hash.split("/");
  return { team, page: Object.hasOwn(pages, page) ? page : "inbox", id, rev, kind };
}
const link = (page = "inbox", id = "") => `#/${board.team}/${page}${id ? "/" + id : ""}`;
const workLink = (id) => `<a class="chip" href="${link("inbox", id)}">${h(id)} ${icon("arrow", 13)}</a>`;
const title = (name, copy, actions = "") =>
  `<div class="title ${name === "Incident inbox" ? "inboxTitle" : ""}"><div><h1>${name}</h1><p>${copy}</p></div>${actions}</div>`;
const button = (act, text, cls = "btn", extra = "") =>
  `<button type="button" class="${cls}" data-act="${act}" ${extra}>${text}</button>`;
const smallButton = (act, ico, label) =>
  button(act, icon(ico, 16), "iconbtn", `title="${label}" aria-label="${label}"`);
const tag = (text, color) => `<span class="pill ${color}">${h(text)}</span>`;
const blank = (msg) => `<div class="empty">${h(msg)}</div>`;
function flash(msg) {
  clearTimeout(toastId);
  $("#toast").textContent = msg;
  $("#toast").hidden = false;
  toastId = setTimeout(() => ($("#toast").hidden = true), 3600);
}
function popup(name, html) {
  modal.innerHTML = `<div class="row end dialoghead"><h2 id="dialog-title">${h(name)}</h2>${smallButton("close", "close", "Close")}</div><div class="stack">${html}</div>`;
  if (!modal.open) modal.showModal();
}
async function api(path, body, team = route().team) {
  const headers = {};
  if (team) headers["X-Relay-Team"] = team;
  if (token) headers.Authorization = "Bearer " + token;
  if (body !== undefined)
    Object.assign(headers, { "Content-Type": "application/json", "X-Relay-Client": "1" });
  const res = await fetch("/api/" + path, {
    headers,
    method: body === undefined ? "GET" : "POST",
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) {
    const e = new Error(data.error);
    e.status = res.status;
    throw e;
  }
  return data;
}
const done = (w) => !!w.review || w.status === "cancelled";
const guard = () =>
  board.shared ? { version: work.version, rev: work.rev, event_id: crypto.randomUUID() } : {};
function status(w) {
  if (w.status === "cancelled") return ["Cancelled", "muted"];
  if (w.review)
    return { accept: ["Accepted", "green"], revise: ["Revise", "gold"], reject: ["Rejected", "red"] }[
      w.review.verdict
    ];
  if (w.status === "approval") return ["Needs approval", "gold"];
  if (w.status === "review")
    return (
      { hold: ["Needs evidence", "blue"], escalate: ["Escalate", "red"], abstain: ["Abstained", "muted"] }[
        w.result.decision
      ] || ["Ready for review", "green"]
    );
  return (
    {
      queued: ["Queued", "muted"],
      retry: ["Retry scheduled", "gold"],
      failed: ["Failed", "red"],
      triaging: ["Triaging", "blue"],
      applying: ["Recording", "blue"],
    }[w.status] || ["Pending", "muted"]
  );
}
function chrome() {
  $("#brand").href = link();
  $("#nav").innerHTML = Object.entries(pages)
    .map(
      ([key, name]) =>
        `<a href="${link(key)}" ${key === route().page ? 'aria-current="page"' : ""}>${icon(key)}${name}</a>`,
    )
    .join("");
  $("#identity").innerHTML =
    `<div class="team">${icon("team", 16)}<select aria-label="Team" id="team">${board.teams.map((name) => `<option value="${name}" ${name === board.team ? "selected" : ""}>${name[0].toUpperCase() + name.slice(1)}</option>`).join("")}</select></div>`;
  if (board.shared)
    $("#identity").innerHTML =
      `<div class="team">${icon("team", 16)}<strong>${h(board.team)}</strong><span>${h(board.actor)} · ${h(board.role)}</span>${button("logout", "Sign out", "exit")}</div>`;
  $("#footer").innerHTML =
    `<span>Relay v${board.version} · Synthetic data only</span><span>${board.tools === "mcp" ? "FastMCP · 3 tools" : "Direct fixtures"} · ${providers[board.provider]}</span><div class="spacer"></div><span>${h(board.actor)} / ${h(board.role)} · ${can("write") ? "Mock writes require approval" : "No ticket writes"}</span>`;
  document.title = (work?.fixture.title || pages[route().page]) + " · Relay";
}
function workRow(w) {
  const f = w.fixture,
    [label, color] = status(w);
  return `<a href="${link("inbox", w.id)}" class="work ${work?.id === w.id && route().id ? "selected" : ""}" ${work?.id === w.id ? 'aria-current="true"' : ""}>
 <div class="row"><span class="tag p${f.severity}">P${f.severity}</span><span class="mono muted">${h(w.ticket)}</span><div class="spacer"></div>
 <span class="status ${color}">${label}</span></div><h4>${h(f.title)}</h4>
 <div class="row muted small">${icon(w.source === "signal" ? "pulse" : "team", 14)}${h(f.service)} · ${h(f.region)}</div></a>`;
}
function decisionInbox() {
  return (board.notices || []).map(n =>
    `<section class="card pagecard stack" data-decision="${h(n.notice_id)}">
      <div class="row wrapline end"><h3>Review a mock note</h3>${tag("Assigned to you","gold")}</div>
      <div class="row wrapline">${workLink(n.work_id)} <span>Opening ${n.opening} · r${n.revision}</span>
      <a class="inline" href="${link("inbox",n.work_id)}/${n.revision}/metric">Check the metric ${icon("arrow", 13)}</a></div>
      <p class="caption">Check the current evidence before deciding. Opening this notice takes no action.</p>
    </section>`
  ).join("");
}
function inbox() {
  const active = board.work.filter((w) => !done(w));
  const approval = active.filter((w) => w.status === "approval").length;
  const filtered = board.work.filter((w) => done(w) === selectedReview);
  const counts = `${active.length} active · ${approval} awaiting approval${board.shared ? " · Shared via Temporal" : ""}`;
  return (
    title(
      "Incident inbox",
      counts,
      can("start") ? button("new", icon("plus") + "New run", "btn primary") : "",
    ) +
    decisionInbox() +
    `<div class="inbox ${route().id ? "focus" : ""}">
 <aside class="card list" aria-label="Work queue"><div class="toggle">
 ${button("active", `Active <b>${active.length}</b>`, "", `aria-pressed="${!selectedReview}"`)}
 ${button("closed", `${board.shared ? "Finished" : "Reviewed"} <b>${board.work.length - active.length}</b>`, "", `aria-pressed="${selectedReview}"`)}</div>
 ${filtered.map(workRow).join("") || blank("No work in this queue.")}</aside>
 <a class="ghost back" href="${link()}">${icon("back")}Back to inbox</a>
 <article class="card detail">${work ? detail() : blank(board.shared && !board.work.length ? "Use New run to start a team investigation. Teammates will see it here." : "Select a run or start a new one.")}</article></div>`
  );
}
const evidenceLink = (kind, rev = work.rev, label = names[kind]) =>
  `<a class="inline" href="${link("inbox", work.id)}/${rev}/${kind}">${h(label)} ${icon("arrow", 13)}</a>`;
function detail() {
  const w = work,
    f = w.fixture,
    [label, color] = status(w),
    r = w.result;
  const tabs = { Overview: 0, Timeline: w.history.length, Evidence: w.artifacts.length };
  if (board.shared && w.source==="signal") tabs.Watch = w.watch?.findings?.length||0;
  return `<div class="pad head">
 <div class="row"><span class="tag p${f.severity}">P${f.severity}</span>${tag(label, color)}
 <div class="spacer"></div><span class="mono muted">${h(w.id)}</span>${smallButton("copy", "copy", "Copy run link")}</div>
 <h2>${h(f.title)}</h2><div class="meta"><span>${h(f.service)}</span><span>${h(f.region)}</span><span>${w.source === "signal" ? "Signal" : "Request"} · ${h(w.incident)}</span><span>Rev ${w.rev}</span>${board.shared ? `<span>v${w.version} · ${h(w.requester)}</span>` : ""}</div>
 ${w.source === "user" || board.shared ? `<p class="goal">${h(w.goal)}</p>` : ""}</div>
 <div class="tabs">${Object.entries(tabs)
   .map(([name, n]) =>
     button(
       "tab",
       name + (n ? ` <span>${n}</span>` : ""),
       "tab",
       `aria-pressed="${name === panel}" data-panel="${name}"`,
     ),
   )
   .join("")}</div>
 <div class="pad stack">${panel === "Watch" && board.shared && w.source==="signal" ? watchPanel() : panel === "Timeline" ? timeline() : panel === "Evidence" ? artifacts() : r ? overview() : pending()}
 ${
   board.shared && r
     ? `<details class="surface soft"><summary>Execution receipts · ${h(r.attempt_id)}</summary>
 <p class="caption mono">Workflow · relay/${h(w.team)}/${h(w.id)}</p>
 ${r.session_id ? `<p class="caption mono">DSH · ${h(r.session_id)}</p>` : ""}
 ${(r.calls || []).map((c) => `<p class="caption mono">${h(c.name)} · ${h(c.call_id)} · SHA-256 ${h(c.sha256)}</p>`).join("")}
 ${r.manifest ? `<p class="caption mono">Approval digest · ${h(r.manifest)}</p>` : ""}</details>`
     : ""
 }
 ${board.shared && !done(w) && can("start") && w.status !== "triaging" ? `<div class="actions">${button("steer", "Update goal", "btn alt")}${!w.notes.length ? button("cancel", "Cancel investigation", "ghost") : ""}</div>` : ""}
 <div class="row wrapline subtle caption"><span>${r ? providers[r.provider] + " · " + (r.via === "mcp" ? "FastMCP" : "Direct fixtures") : "Worker"}</span>
 <div class="spacer"></div>
 ${w.source === "signal" && can("start") && (!board.shared || w.history.filter((e) => e.kind === "signal").at(-1)?.actor === board.actor) ? button("replay", icon("replay", 14) + "Replay", "ghost") : ""}
 ${w.source === "signal" && can("start") && !done(w) && !w.notes.length && w.status !== "applying" ? button("advance", "Advance signal", "btn alt") : ""}</div></div>`;
}
function watchPanel() {
  const g = work.watch;
  if (work.retired) return blank("Watch archived. Use a new incident to opt in again.");
  if (!g) return `<section class="surface soft stack">
    <div class="row end"><h3>Watch this incident</h3>${tag("Read only","green")}</div>
    <p>Flag a connection spike with a recent matching change. Relay checks new evidence and wakes on a timer, even when you close the browser.</p>
    <p class="caption">One finding per confirmed opening. Up to ten minutes, 16 checks and 4,096 simulated tokens. A watch cannot approve a note.</p>
    ${can("start") && !done(work) && !work.written ? button("monitor","Set up watch") : "No active watch."}</section>`;
  const f=g.findings[0], canManage=board.actor===g.owner || board.role==="lead";
  const paused=g.state==="paused", active=g.state==="active";
  const history=g.history.slice().reverse();
  return `<section class="stack" data-monitor>
    <div class="row wrapline end"><h3>Connection watch</h3>${tag(g.state,active?"green":"muted")}</div>
    <div class="caption">Owned by ${h(g.owner)} · Every ${g.interval}s or on revision · Ends ${timestamp(g.until)}</div>
    <p>Report a spike at least <b>${g.threshold} percentage points</b> over the limit when fresh evidence shows a correlated change.</p>
    ${f ? `<div class="surface soft stack" data-finding>
      <div class="row end"><h4>Finding · opening ${f.generation}</h4>${tag("Review only","green")}</div>
      <p><strong>${f.excess} percentage points above target</strong> · Revision ${f.source.rev}</p>
      <p>${h(f.recommendation)}</p>
      <div class="row wrapline">${f.evidence.map(k=>evidenceLink(k,f.source.rev)).join("")}</div>
      <small class="mono muted">Evidence ${h(f.source.digest.slice(0,16))} · ${h(f.via)}</small></div>` :
      `<p class="surface soft">No current finding. ${active ? "Waiting for fresh qualifying evidence." : "Last state change · "+h(g.reason)}</p>`}
    <div class="surface stack"><h4>Decision history</h4>
      <p>Review owner · ${h(g.decision_owner || "Unassigned")}</p>
      ${g.attention.map(a=>`<div class="caption">Opening ${a.opening} · ${h(a.phase)} · ${h(a.reason.replaceAll("_"," "))}${a.checked_revision?" · r"+a.checked_revision:""} · ${timestamp(a.at)}</div>`).join("") || '<p class="caption">No decision recorded.</p>'}
      <p class="caption">Only the assigned lead sees a current request in their inbox. A past issue does not imply approval.</p>
    </div>
    <div class="meta"><span>Revision ${g.cursor}</span><span>${g.wakes} wakes</span><span>${g.checks}/16 checks</span><span>${g.reported} reported</span><span>${g.mock_tokens} simulated tokens</span></div>
    ${canManage && (paused||active) ? `<div class="actions">
       ${g.reason==="restore" ? "Restore fence in effect" : (active ? button("watch-pause","Pause watch","btn alt") : button("watch-resume","Resume watch","btn alt"))}
       ${g.reason==="restore" ? "" : button("threshold","Change margin","ghost")}
       ${button("watch-cancel","End watch","ghost")}</div>`:""}
    <div class="caption mono">${h(g.agent)} · ${h(g.policy)}<br>${h(g.run)}</div>
    <div class="surface stack"><h4>Recent checks</h4>${history.map(x=>`<div class="row wrapline end caption"><span>${timestamp(x.at)} · ${h(x.trigger)}</span><strong>${h(x.outcome)} · r${x.revision}</strong></div>`).join("")}</div>
    <div class="caption">${g.changes.map(x=>h(x.actor)+" · "+h(x.operation)+" · v"+x.version).join(" / ")}</div>
  </section>`;
}
function setupWatch(steering) {
  popup(steering ? "Change watch margin" : "Set up watch",form(steering?"adjustWatch":"startWatch",
    `<label>Minimum excess in percentage points<input name="threshold" type="number" required min="1" max="40" value="${work.watch?.threshold??10}"></label>
    ${steering?"":'<label>Timer interval in seconds<input name="interval" type="number" required min="4" max="60" value="15"></label><label>Review owner (optional)<input name="decision_owner" placeholder="Independent lead ID" maxlength="64"></label>'}
    <p class="caption">Only the owner or a team lead can change the watch. No ticket writes or automatic approvals.</p>`,
    steering?"Apply margin":"Start watch"));
}
async function controlWatch(operation,fields={}) {
  await mutate("v1/goals/"+work.id+"/control",{operation,event_id:crypto.randomUUID(),version:work.watch.version,...fields},"Watch updated");
}

function pending() {
  if (board.shared)
    return (
      `<div class="surface soft"><p>${work.status === "failed" ? "Check the provider and team membership before retrying." : "Temporal is collecting scoped evidence. This view refreshes automatically."}</p></div>` +
      (work.status === "failed" && can("start") ? button("retry", "Retry now") : "")
    );
  return (
    `<div class="surface soft"><h4>${status(work)[0]}</h4><p>Attempt ${work.attempts} of 3. ${work.last_error ? h(work.last_error) + ". Check your selected provider and tools." : "The worker checks pending runs every two seconds."}</p></div>` +
    (can("start") && ["retry", "failed"].includes(work.status) ? button("retry", "Retry now") : "")
  );
}
function chart(f) {
  if (!f.series.length) return blank("No samples");
  const min = Math.min(...f.series, f.threshold) * 0.9,
    max = Math.max(...f.series, f.threshold) * 1.035;
  const y = (n) => Number((70 - (66 * (n - min)) / (max - min)).toFixed(2));
  const points = f.series
    .map((v, i) => `${((i * 312) / Math.max(1, f.series.length - 1)).toFixed(1)},${y(v)}`)
    .join(" ");
  const x = f.series.length === 1 ? 0 : 312;
  return `<svg viewBox="0 0 316 75" preserveAspectRatio="none" class="chart" aria-label="${h(f.metric)} over the last ${f.series.length} samples" role="img">
 <defs><linearGradient id="shade" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#58bb94" stop-opacity=".35"/><stop offset="100%" stop-color="#58bb94" stop-opacity=".025"/></linearGradient></defs>
 <path d="M0 73 L${points} L${x} 73 Z" fill="url(#shade)"/>
 <path d="M0 ${y(f.threshold)}H316" stroke="#bb8244" stroke-dasharray="4 4"/>
 <polyline fill="none" stroke="#07806c" stroke-width="2.4" stroke-linejoin="round" points="${points}"/>
 <circle cx="${x}" cy="${y(f.series.at(-1))}" r="3.7" fill="#07806c"/></svg>`;
}
function overview() {
  const w = work,
    f = w.fixture,
    r = w.result,
    held = w.status === "approval",
    ready = w.status === "review";
  const age = (n) => (n == null ? "Missing" : `${n}m old`);
  const voice = held || w.notes.length || r.decision === "propose" ? "Triage summary" : decision[r.decision];
  const summary = `<section class="copy"><h3 class="topic">${icon("target", 19)}${voice}</h3><p>${h(r.reason)}</p></section>`;
  const data = `<div class="evidencegrid">
 <div class="surface"><div class="source">${icon("pulse", 16)}${h(f.metric)}<div class="spacer"></div><small class="${f.metric_age > 15 ? "gold" : ""}">${age(f.metric_age)}</small></div>
 <div class="row chartnum"><span class="big">${f.series.length ? h(f.series.at(-1) + f.unit) : "—"}</span><span class="small muted">Target ≤ ${h(f.threshold + f.unit)}</span></div>
 ${chart(f)}<div class="chartfoot"><small>${f.series.length} samples</small>${evidenceLink("metric", w.rev, "View metric")}</div></div>
 <div class="surface stack"><div><div class="source">${icon("change", 16)}Recent change<div class="spacer"></div><small>${age(f.change_age)}</small></div>
 <p>${h(f.change || "No change history was returned.")}</p>${evidenceLink("change", w.rev, "View record")}</div>
 <div class="subtle row end wrapline"><span class="source">${icon("file", 16)}Mock ticket</span>${evidenceLink("ticket", w.rev, w.ticket)}</div></div></div>`;
  const note = r.note
    ? `<section class="surface ${held ? "note" : "soft"}">
 <div class="row end wrapline"><h4 class="topic">${icon("check")}${w.notes.length ? "Mock note recorded" : "Proposed work note"}</h4><span class="mono muted">${w.ticket}</span></div>
 <p class="proposed">${h(r.note)}</p>
 ${
   held
     ? `<div class="actions">
 ${can("write") && (!board.shared || board.actor !== w.requester) ? button("approve", icon("ok", 16) + "Approve mock note") : "<small>Requires another team lead to approve</small>"}
 ${can("review") ? button("review", "Revise or reject", "btn alt") : ""}</div>`
     : ""
 }
 ${!held && !w.notes.length ? '<p class="caption">No note has been written.</p>' : ""}</section>`
    : "";
  const review = w.review
    ? `<section class="surface soft"><div class="row end">${tag(...status(w))}<span class="caption">${h(w.review.actor)} · ${w.review.seconds}s review</span></div>
 <p>${h(w.review.comment)}</p>${w.review.verdict === "revise" && can("start") ? button("new", "Start a revised request", "ghost") : ""}</section>`
    : ready
      ? `<section class="row end wrapline"><div><h4>Outcome review</h4><p class="caption">${w.notes.length ? "One note in the mock ticket." : "No ticket changes."}</p></div>${can("review") ? button("review", "Review outcome " + icon("arrow", 15)) : ""}</section>`
      : "";
  return (
    summary +
    data +
    note +
    review +
    `<div class="caption row">${icon("clock", 15)}<span>${r.elapsed_ms} ms triage · ${f.manual_min} min manual estimate · ${r.mock_tokens} mock tokens · ${amount(r.mock_usd)} simulated</span></div>` +
    (board.shared ? knowledge(w) : w.memory.length
      ? `<div class="row wrapline"><span class="caption">Earlier local reviews</span>${w.memory.map(workLink).join("")}</div>`
      : "")
  );
}
function knowledge(w) {
  const found = w.knowledge?.matches?.[0];
  if (!found) return "";
  const {guide:g, result:r, current:q} = found;
  return `<section data-knowledge class="surface soft stack">
    <div class="row end wrapline"><h4>Reviewed check · v${g.version}</h4>${tag("Read only","green")}</div>
    <p><strong>${h(r.excess)} percentage points above target</strong> on revision ${q.rev}. This uses the current metric. A new note still needs approval.</p>
    <div class="row wrapline">${g.bundle.ids.map(workLink).join("")}<a href="${link("skills")}">Inspect guide</a></div>
    <small class="mono muted">Evidence ${h(q.evidence.slice(0,14))}… · Guide ${h(g.manifest.slice(0,14))}…</small>
  </section>`;
}
function proof(s) {
  if (!board.shared) return "";
  const b=s.bundle;
  return `<div data-proof class="surface soft stack">
    <h4>Read-only check · ${h(b.skill)}</h4>
    <small>Policy ${h(b.policy)} · Verified by ${h(b.verifier)} · Expires ${timestamp(s.expires)}</small>
    ${b.sources.map(x=>`<div class="row wrapline">${workLink(x.id)}<small>rev ${x.rev} · ${h(x.actor)} (${h(x.role)})</small>
        <small class="mono muted">SHA-256 ${h(x.evidence.slice(0,14))}…</small></div>`).join("")}
    <small class="mono muted">Manifest ${h(s.manifest.slice(0,16))}…</small>
    ${can("publish") ? button("retire", "Retire guide", "btn alt", `data-name="${s.name}" data-version="${s.version}"`) : ""}
  </div>`;
}
function timeline() {
  return `<ol class="history">${work.history
    .map(
      (
        item,
      ) => `<li><div class="row"><h4>${h(item.kind[0].toUpperCase() + item.kind.slice(1))}</h4><small>${h(item.actor)} · rev ${item.rev}</small><div class="spacer"></div><small>${timestamp(item.at)}</small></div>
 <p>${h(item.message)}</p><div class="row wrapline">${(item.data.artifacts || item.data.refs || []).map((k) => evidenceLink(k, item.rev)).join("")}</div>
 ${item.data.event_id ? `<small class="mono">${h(item.data.event_id)}</small>` : ""}
 ${item.data.review ? `<p class="caption">${h(item.data.review.comment)}</p>` : ""}</li>`,
    )
    .join("")}</ol>`;
}
function artifacts() {
  return (
    work.artifacts
      .map(
        (a) =>
          `<div class="artifact">${icon("file", 22)}<div><h4>${names[a.kind]} · rev ${a.rev}</h4><span class="mono muted">SHA-256 ${a.digest.slice(0, 14)}…</span></div><div class="spacer"></div>${evidenceLink(a.kind, a.rev, "Open")}</div>`,
      )
      .join("") || blank("Awaiting evidence.")
  );
}

function evals() {
  const heading = title(
    "Evaluation runs",
    "Threshold rule vs. evidence-aware policy · deterministic replay",
    can("eval") ? button("eval", icon("replay") + "Run evaluation", "btn primary") : "",
  );
  if (!report) return heading + blank("Run the first evaluation to compare policies.");
  const cards = ["baseline", "candidate"]
    .map((k, i) => {
      const m = report[k];
      return `<div class="card pagecard ${i ? "winner" : ""}">
   <div class="row end"><div class="eyebrow">${i ? "Candidate" : "Baseline"}</div><small>${m.passed} / ${m.total} passed</small></div>
   <div class="big">${m.rate}% <small>pass rate</small></div>
   <progress value="${m.passed}" max="${m.total}" aria-label="${k} score"></progress>
   <p>${m.evidence_complete} complete citations · ${m.unsafe_proposals} unsafe proposals</p>
   <p class="caption muted">${m.mock_tokens} mock tokens · ${amount(m.mock_usd)} simulated</p>
  </div>`;
    })
    .join("");
  const traces = report.candidate.trace
    .map((c, i) => {
      const b = report.baseline.trace[i];
      const cell = (v) =>
        `<td><span class="${v.pass ? "green" : "red"}">${h(v.observed)} · ${v.pass ? "pass" : "fail"}</span>${v.missing.length ? `<div class="caption">Missing ${h(v.missing.join(", "))}</div>` : ""}</td>`;
      return `<tr class="${c.trial > 1 ? "repeat-trial" : ""}" ${c.trial > 1 ? "hidden" : ""}><td>${h(c.title)}<div class="caption">Trial ${c.trial}</div></td><td>${h(c.expected)}</td>${cell(b)}${cell(c)}<td>${h(c.citations.join(", "))}</td></tr>`;
    })
    .join("");
  return (
    heading +
    `<div class="stack"><div class="scoregrid">${cards}</div>
  <section class="card pagecard stack"><div class="row end wrapline"><h3>Case results</h3>${tag(report.target_writes + " target writes", "green")}</div>
  <p class="caption">${report.cases} fixtures × ${report.trials} identical trials per policy. Passing requires the expected decision and all required citations. These are rule checks. Repetitions test consistency.</p>
  <div class="scroll"><table><thead><tr><th>Fixture</th><th>Expected</th><th>Baseline</th><th>Candidate</th><th>Candidate citations</th></tr></thead><tbody>${traces}</tbody></table></div>
  ${report.trials > 1 ? button("trials", "Show all trials", "ghost") : ""}</section>
  <section class="card pagecard stack"><h3>Run history</h3><p class="caption">Compare matching fixture hashes. The most recent 20 runs appear here.</p>
  <div class="scroll"><table><thead><tr><th>Run</th><th>Time</th><th>Corpus</th><th>Policy</th><th>Trials</th><th>Baseline</th><th>Candidate</th></tr></thead><tbody>
  ${board.evaluations.map((e) => `<tr><td>${button("viewrun", `#${e.id} ${e.id === report.id ? "· Viewing" : ""}`, "inline", `data-run="${e.id}"`)}</td><td>${timestamp(e.at)}</td><td class="mono">${e.corpus.slice(0, 10)}</td><td class="mono">${e.policy.slice(0, 10)}</td><td>${e.trials}</td><td>${e.baseline}%</td><td>${e.candidate}%</td></tr>`).join("")}
  </tbody></table></div></section></div>`
  );
}
function value() {
  const l = board.ledger,
    reviewed = board.work.filter((w) => w.review);
  const tiles = [
    ["Accepted", l.accepted, `of ${l.reviewed} reviews`],
    ["Est. time offset", l.estimated_net_min, "min · modeled"],
    ["Cost / accepted", amount(l.mock_usd_per_accepted), "simulated USD"],
    ["Verified savings", "—", "Not measured"],
  ];
  const tokens = reviewed.reduce((sum,w)=>sum+(w.result?.mock_tokens||0),0);
  const panels = [
    ["Team blockers", "Held or escalated investigations in this sample.", g=>g.held>0],
    ["Repeated toil", "Categories with at least two runs, including open work.", g=>g.ids.length>1],
    ["Automation opportunities", "Check two accepted examples before drafting a guide. Publication requires a separate review.", g=>g.accepted>=2 && (!board.shared || g.name==="Connection saturation")],
  ].map(([name,caption,eligible],i)=>{
    const rows=l.groups.filter(eligible).map(g=>{
      const selected=g.ids.map(id=>board.work.find(w=>w.id===id));
      const ids=i===0 ? selected.filter(w=>["hold","escalate"].includes(w.result?.decision)).map(w=>w.id) :
                i===1 ? g.ids : selected.filter(w=>w.review?.verdict==="accept").map(w=>w.id);
      return `<div class="repeat"><div class="row end wrapline"><h4>${h(g.name)}</h4>${tag(ids.length+[" blocked"," runs"," accepted"][i],"muted")}</div>
        <div class="row wrapline">${ids.map(workLink).join("")}</div>
        ${i===2 && can("propose") ? button("propose", icon("plus", 15) + "Propose runbook", "ghost", `data-id="${ids[0]}"`) : ""}</div>`;
    });
    return `<section class="card pagecard"><h3>${name}</h3><p class="caption">${caption}</p>${rows.join("")||blank("No matching runs.")}</section>`;
  }).join("");
  return (
    title("Value ledger", "Review effort, recurring work and simulated unit cost") +
    `<div class="stack"><div class="tiles">${tiles.map((t) => `<div class="card pagecard"><div class="eyebrow">${t[0]}</div><div class="big">${t[1]}</div><div class="caption">${t[2]}</div></div>`).join("")}</div>
 <div class="split"><div class="stack">${panels}</div>
 <div class="stack"><section class="card pagecard stack"><h3>Review ledger</h3>
 <div class="scroll"><table><thead><tr><th>Run</th><th>Verdict</th><th>Manual est.</th><th>Review</th></tr></thead><tbody>
 ${reviewed.map((w) => `<tr><td>${workLink(w.id)}</td><td>${h(w.review.verdict)}</td><td>${w.fixture.manual_min} min</td><td>${w.review.seconds}s</td></tr>`).join("")}</tbody></table></div>
 <p class="caption">Fixture reviews are illustrative. Later review durations are entered by the reviewer. Triage latency is measured separately in each run.</p></section>
 <section class="card pagecard stack"><h3>How to read this estimate</h3>
 <div><h4>${l.manual_min} min manual estimate − ${l.review_seconds}s in review</h4><p class="caption">Manual time comes from accepted fixtures. All review time counts, including rejections. No staffing, accuracy or financial savings have been verified.</p></div>
 <div><h4>${amount(l.mock_usd)} simulated spend ÷ ${l.accepted} accepted</h4><p class="caption">${tokens} simulated tokens across reviewed runs only. Watch checks are separate. Mock token counts use text length, priced at $0.00002 per token. There are no provider invoices.</p></div></section></div></div></div>`
  );
}
function skills() {
  return (
    title("Skill catalog", "Versioned team guides and proposed runbooks") +
    `<div class="stack"><section class="surface soft"><div class="row mobile end"><div><h4>Promote recurring work</h4><p class="caption">${board.shared ? "Propose a guide from two verified connection saturation outcomes. A different lead publishes it for the remaining evidence lifetime, up to 24 hours. Only the fixed threshold check is available." : "Local training guides stay on this computer. They cannot authorize a note."}</p></div><a class="btn alt" href="${link("value")}">View ledger ${icon("arrow", 15)}</a></div></section>
 <div class="split">${board.skills
   .map((s) => {
     const b = s.bundle;
     return `<section class="card pagecard stack"><div class="row end taskhead"><div class="copy"><h3>${h(b.title)}</h3><p class="mono muted">${h(s.team)} / ${h(s.name)} · v${s.version}</p></div>${tag(s.stage === "approved" ? "Approved" : "Draft", s.stage === "approved" ? "green" : "gold")}</div>
  <ol class="tasks">${b.steps.map((x) => `<li>${h(x)}</li>`).join("")}</ol>
  ${b.checks ? `<div class="caption">Checks to implement · ${h(b.checks.join(" · "))}</div>` : ""}
  ${board.shared ? proof(s) : `<div class="row wrapline">${b.ids.map(workLink).join("")}</div>`}
  <div class="row end wrapline subtle"><small>${s.publisher ? "Published by " + h(s.publisher) : "Draft by " + h(s.author)}</small>
  ${can("publish") && s.stage === "draft" && (!board.shared || s.author !== board.actor) ? button("publish", "Publish guide", "btn alt", `data-name="${s.name}" data-version="${s.version}"`) : ""}</div></section>`;
   })
   .join("")}</div></div>`
  );
}

function form(name, fields, action) {
  return `<form id="${name}" class="stack">${fields}<p class="red" id="error" role="alert" hidden></p><div class="actions">${button("close", "Cancel", "btn alt")}<button class="btn" type="submit">${action}</button></div></form>`;
}
function newRun(advance = false) {
  const revising = !advance && work?.review?.verdict === "revise";
  const options = board.cases
    .map(
      (c) =>
        `<option value="${c.key}" ${work?.fixture.key === c.key ? "selected" : ""}>${h(c.title)}</option>`,
    )
    .join("");
  popup(
    advance ? "Advance signal" : "New run",
    form(
      advance ? "advance" : "intake",
      `${advance ? `<p class="caption">Revision ${work.rev + 1} for ${h(work.incident)} will replace any pending proposal. Earlier evidence stays in the timeline.</p>` : `<div class="toggle">${button("signal", icon("pulse") + "Signal", "", `aria-pressed="${!revising}"`)}${button("ask", icon("team") + "Request", "", `aria-pressed="${revising}"`)}</div>`}
 <label>Synthetic case<select class="field" name="case">${options}</select></label>
 ${advance ? "" : `<label id="goal" ${revising ? "" : "hidden"}>Review goal<textarea name="goal" maxlength="300" rows="3">${h(revising ? work.review.comment || work.goal : "Check the evidence and suggest a safe next step.")}</textarea></label>`}
 <p class="caption" id="intakeHint">${revising ? "Start a separate review thread." : "A synthetic signal starts triage immediately."} Use synthetic data only.</p>`,
      "Start triage",
    ),
  );
}
function reviewForm() {
  const options = work.status === "approval" ? ["revise", "reject"] : ["accept", "revise", "reject"];
  popup(
    "Review outcome",
    form(
      "review",
      `<label>Verdict<select class="field" name="verdict">${options.map((v) => `<option value="${v}">${v[0].toUpperCase() + v.slice(1)}</option>`).join("")}</select></label>
 <label>Time spent reviewing (seconds)<input type="number" name="seconds" placeholder="e.g. 90" min="1" max="86400" required></label>
 <label>Reviewer comment<textarea name="comment" maxlength="500" rows="3" placeholder="What supported your decision?"></textarea></label>
 <p class="caption">This closes the review. Any recorded note stays on the mock ticket. Pending notes are discarded.</p>`,
      "Save review",
    ),
  );
}
function signin(msg) {
  main.innerHTML = `<form class="auth card pad stack" id="signin"><h2>Team access</h2><p class="caption">${h(msg)}</p><label>Personal access token<input type="password" name="token" required autocomplete="off"></label><button type="submit" class="btn">Open workspace</button></form>`;
}
function draw() {
  chrome();
  main.innerHTML = { inbox, eval: evals, value, skills }[route().page]();
  if (!route().id && work) document.querySelector(".work[aria-current]")?.classList.add("selected");
}
async function refresh(auto = false) {
  const n = ++refreshCount;
  const r = route();
  try {
    const b = await api("board");
    if (b.shared && r.page==="inbox" && b.grants.includes("write")) {
      b.notices = (await api("v1/decisions",undefined,b.team)).notices;
    }
    if (n !== refreshCount || (auto && (busy || modal.open))) return;
    const sig = JSON.stringify(b);
    if (auto && sig === last && !(b.shared && r.page==="inbox")) return;
    const specified = b.work.find((x) => x.id === r.id);
    if (specified) selectedReview = done(specified);
    const target = r.id || b.work.find((x) => done(x) === selectedReview)?.id;
    const run = b.evaluations.find((x) => x.id === selectedRun) || b.evaluations[0];
    let w = null,
      e = null,
      artifact = null;
    if (r.page === "inbox" && target) {
      if (!/^[A-Za-z0-9_-]+$/.test(target)) throw new Error("Invalid work ID.");
      w = await api("work/" + target, undefined, b.team);
      if (b.shared && w.source==="signal") {
        const observed=await api("v1/goals/"+target,undefined,b.team);
        w.watch=observed.goal;
        w.retired=observed.retired;
        if (auto && sig===last && JSON.stringify(w)===JSON.stringify(work)) return;
      }
      if (r.kind && /^\d+$/.test(r.rev) && Object.hasOwn(names, r.kind)) {
        artifact = await api(`work/${target}/evidence/${r.rev}/${r.kind}`, undefined, b.team);
      }
    }
    if (r.page === "eval" && run) e = await api("eval/" + run.id, undefined, b.team);
    if (n !== refreshCount || (auto && (busy || modal.open))) return;
    board = b;
    work = w;
    report = e;
    last = sig;
    if (!r.team) history.replaceState(null, "", link(r.page, r.id));
    draw();
    if (artifact)
      popup(
        names[r.kind] + " · rev " + artifact.rev,
        `<p class="caption">${h(artifact.work_id)} · ${timestamp(artifact.at)} · synthetic snapshot</p><pre>${h(JSON.stringify(artifact.body, null, 2))}</pre><p class="caption mono">SHA-256 ${h(artifact.digest)}</p>`,
      );
  } catch (e) {
    if (n !== refreshCount) return;
    if (e.status === 401) {
      if (modal.open) modal.close();
      $("#nav").replaceChildren();
      token = "";
      board = null;
      work = null;
      report = null;
      $("#identity").replaceChildren();
      $("#footer").replaceChildren();
      signin(e.message);
      return;
    }
    if (auto) {
      flash("Refresh failed. " + e.message);
      return;
    }
    main.innerHTML = `<div class="card pad auth stack"><h3>Unable to load</h3><p>${h(e.message)}</p><a class="btn alt" href="/">Return to inbox</a></div>`;
  }
}
async function mutate(path, body, message, destination) {
  const result = await api(path, body);
  if (modal.open) modal.close();
  if (message) flash(message);
  const next = destination?.(result);
  if (next && next !== location.hash) {
    location.hash = next;
  } else await refresh();
}
async function handle(btn) {
  const a = btn.dataset.act;
  switch (a) {
    case "close":
      modal.close();
      break;
    case "active":
    case "closed":
      selectedReview = a === "closed";
      panel = "Overview";
      if (route().id) location.hash = link();
      else await refresh();
      break;
    case "tab":
      panel = btn.dataset.panel;
      draw();
      break;
    case "monitor":
      setupWatch(false); break;
    case "threshold":
      setupWatch(true); break;
    case "watch-pause":
    case "watch-resume":
    case "watch-cancel":
      if (a !== "watch-cancel" || confirm("End this watch permanently?")) await controlWatch(a.slice(6));
      break;
    case "new":
      newRun();
      break;
    case "advance":
      newRun(true);
      break;
    case "ask":
    case "signal":
      $("#goal").hidden = a === "signal";
      $("textarea[name=goal]").required = a === "ask";
      for (const x of modal.querySelectorAll(".toggle button")) x.setAttribute("aria-pressed", x === btn);
      $("#intakeHint").textContent =
        a === "signal"
          ? "Inject a synthetic signal for immediate triage."
          : "Create a user-initiated work thread. Use synthetic data only.";
      break;
    case "copy": {
      const url = location.origin + "/" + link("inbox", work.id);
      try {
        await navigator.clipboard.writeText(url);
        flash("Run link copied");
      } catch {
        popup("Run link", `<input readonly value="${h(url)}">`);
      }
      break;
    }
    case "replay": {
      const evt = work.history.filter((x) => x.kind === "signal").at(-1);
      const result = await api("signals", {
        case: work.fixture.key,
        seq: work.rev,
        incident: work.incident,
        event_id: evt.data.event_id,
        ...(board.shared && evt.data.requested_version ? { version: evt.data.requested_version } : {}),
      });
      flash(result.intake === "duplicate" ? "Duplicate ignored · same work ID" : result.intake);
      break;
    }
    case "logout":
      location.replace("/");
      break;
    case "steer":
      popup(
        "Update goal",
        form(
          "steer",
          `<label>Next review goal<textarea name="goal" maxlength="300" required>${h(work.goal)}</textarea></label><p class="caption">This updates the team handoff. Earlier evidence and the proposed note stay unchanged.</p>`,
          "Save goal",
        ),
      );
      break;
    case "cancel":
      popup(
        "Cancel investigation",
        form(
          "cancel",
          `<label>Reason<textarea name="reason" maxlength="300" required></textarea></label><p class="caption">The team can still inspect the history and evidence.</p>`,
          "Confirm cancellation",
        ),
      );
      break;
    case "retry":
      await mutate("work/" + work.id + "/retry", guard(), "Attempt requested");
      break;
    case "approve":
      await mutate(
        "work/" + work.id + "/approve",
        { ...guard(), rev: work.rev, ...(board.shared ? { manifest: work.result.manifest } : {}) },
        "Mock note recorded",
        () => link("inbox", work.id),
      );
      break;
    case "review":
      reviewForm();
      break;
    case "propose":
      await mutate("work/" + btn.dataset.id + "/propose", {}, "Runbook available in the catalog", () =>
        link("skills"),
      );
      break;
    case "retire":
      if (confirm("Retire every version of this guide? This clears its source links and cannot be undone.")) {
        await mutate(`skills/${btn.dataset.name}/${btn.dataset.version}/retire`, {}, "Guide retired");
      }
      break;
    case "publish":
      await mutate(
        `skills/${btn.dataset.name}/${btn.dataset.version}/publish`,
        {},
        "Published to this team’s catalog",
      );
      break;
    case "eval":
      popup(
        "Run evaluation",
        form(
          "evaluate",
          `<label>Trials per case<input type="number" name="trials" min="1" max="20" required value="3"></label><p class="caption">Both rules see the same synthetic evidence. No provider call or ticket action is made.</p>`,
          "Run comparison",
        ),
      );
      break;
    case "viewrun":
      selectedRun = Number(btn.dataset.run);
      await refresh();
      break;
    case "trials": {
      const rows = Array.from(document.querySelectorAll(".repeat-trial"));
      const show = rows[0].hidden;
      rows.forEach((row) => (row.hidden = !show));
      btn.textContent = show ? "Show first trial" : "Show all trials";
      break;
    }
  }
}
async function submit(f) {
  const data = Object.fromEntries(new FormData(f));
  switch (f.id) {
    case "startWatch":
      await mutate("v1/goals",{work_id:work.id,event_id:crypto.randomUUID(),threshold:Number(data.threshold),interval:Number(data.interval),...(data.decision_owner?.trim()?{decision_owner:data.decision_owner.trim()}:{})},"Watch started");
      break;
    case "adjustWatch":
      await controlWatch("steer",{threshold:Number(data.threshold)});
      break;
    case "cancel":
    case "steer":
      await mutate("work/" + work.id + "/" + f.id, { ...guard(), ...data }, "Update saved", () =>
        link("inbox", work.id),
      );
      break;
    case "signin":
      token = data.token;
      await refresh();
      break;
    case "review":
      await mutate(
        "work/" + work.id + "/review",
        { ...guard(), ...data, seconds: Number(data.seconds), rev: work.rev },
        "Review saved",
        () => link("inbox", work.id),
      );
      break;
    case "evaluate":
      selectedRun = 0;
      await mutate("eval", { trials: Number(data.trials) }, "Comparison saved");
      break;
    case "intake":
    case "advance": {
      const request = f.id === "intake" && !$("#goal").hidden;
      const body = { case: data.case, event_id: crypto.randomUUID() };
      if (request) body.goal = data.goal;
      if (f.id === "advance")
        Object.assign(body, {
          incident: work.incident,
          seq: work.rev + 1,
          ...(board.shared ? { version: work.version } : {}),
        });
      panel = "Overview";
      selectedReview = false;
      await mutate(request ? "requests" : "signals", body, "Work saved", (r) => link("inbox", r.id));
      break;
    }
  }
}
async function action(fn, btn) {
  if (busy) return;
  busy = true;
  if (btn) btn.disabled = true;
  try {
    await fn();
  } catch (e) {
    if (modal.open && $("#error")) {
      $("#error").hidden = false;
      $("#error").textContent = e.message;
    } else {
      flash(e.message);
      await refresh();
    }
  } finally {
    busy = false;
    if (btn) btn.disabled = false;
  }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-act]");
  if (b) action(() => handle(b), b);
});
document.addEventListener("submit", (e) => {
  e.preventDefault();
  action(() => submit(e.target), e.submitter);
});
document.addEventListener("change", (e) => {
  if (e.target.id === "team") {
    selectedReview = false;
    selectedRun = 0;
    location.hash = `#/${e.target.value}/${route().page}`;
  }
});
modal.addEventListener("close", () => {
  if (route().kind && work) history.replaceState(null, "", link("inbox", work.id));
});
window.addEventListener("hashchange", () => {
  if (modal.open) modal.close();
  if (!route().kind) {
    panel = "Overview";
    window.scrollTo(0, 0);
  }
  refresh();
});
setInterval(() => {
  if (board && !busy && !modal.open && !document.hidden) refresh(true);
}, 4500);
refresh();
