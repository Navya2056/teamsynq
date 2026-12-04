// TEAMSYNQ dashboard: read-only view of the owner API. All team data is inserted as text, never as HTML.
"use strict";

const KEY = "teamsynq.dashboard";
const $ = (id) => document.getElementById(id);
const VIEWS = ["reports", "board", "messages", "approvals", "activity", "members", "projects"];
const state = { members: [], projects: [], sessions: [], intros: [], tasks: [], messages: [], requests: [],
                overview: {}, report: null, selected: null, view: "reports" };

function el(tag, props = {}, ...children) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") n.className = v;
    else if (k === "on") for (const [ev, fn] of Object.entries(v)) n.addEventListener(ev, fn);
    else n[k] = v;
  }
  for (const c of children.flat()) if (c != null) n.append(c instanceof Node ? c : String(c));
  return n;
}

// ------------------------------------------------------------------ sign-in
async function signIn() {
  const code = new URLSearchParams(location.hash.slice(1)).get("code");
  if (code) {
    history.replaceState(null, "", location.pathname);  // drop the one-time code from the address bar
    const r = await fetch("/api/v1/dashboard/login", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) });
    if (r.ok) sessionStorage.setItem(KEY, (await r.json()).token);
    else { showSignIn((await r.json().catch(() => ({}))).detail); return false; }
  }
  if (!sessionStorage.getItem(KEY)) { showSignIn(); return false; }
  return true;
}

function showSignIn(message) {
  for (const id of ["tabs", "refresh", "signout", ...VIEWS.map((v) => "view-" + v)]) $(id).hidden = true;
  $("signin").hidden = false;
  if (message) $("signin-msg").textContent = message + " Open it again with:";
}

async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: { Authorization: "Bearer " + sessionStorage.getItem(KEY) } });
  if (r.status === 401) {
    sessionStorage.removeItem(KEY);
    showSignIn("You've been signed out (sign-ins last 12 hours and end when TEAMSYNQ restarts).");
    throw new Error("signed out");
  }
  if (!r.ok) throw new Error(`${r.status} ${path}`);
  return r.json();
}

// ------------------------------------------------------------------ helpers
const when = (s) => s.ended_at || s.started_at || "";
function fmt(iso) {
  if (!iso) return "–";
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
function ago(iso) {
  if (!iso) return "never";
  const mins = Math.round((Date.now() - new Date(iso)) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  if (mins < 1440) return `${Math.round(mins / 60)} h ago`;
  return `${Math.round(mins / 1440)} days ago`;
}
const memberName = (id) => (state.members.find((m) => m.id === id) || {}).display_name || id;
const projectName = (id) => (state.projects.find((p) => p.id === id) || {}).name || id;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const short = (path) => String(path).split(/[\\/]/).slice(-2).join("/");

// ------------------------------------------------------------------ load + render
async function load() {
  [state.members, state.projects, state.sessions, state.intros, state.tasks, state.messages, state.requests,
   state.overview] = await Promise.all([
    api("/api/v1/members"), api("/api/v1/projects"), api("/api/v1/activity"), api("/api/v1/team/intros"),
    api("/api/v1/team/tasks"), api("/api/v1/team/messages?limit=300"), api("/api/v1/team/requests"),
    api("/api/v1/team/overview")]);
  await loadReport();
  $("updated").textContent = "Updated " + new Date().toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  fillFilters();
  render();
}

function fillFilters() {
  const keep = (sel, items) => {
    const v = sel.value;
    sel.replaceChildren(sel.options[0]);
    for (const [val, label] of items) sel.append(el("option", { value: val, textContent: label }));
    sel.value = items.some(([val]) => val === v) ? v : "";
  };
  keep($("f-member"), state.members.map((m) => [m.id, m.display_name]));
  keep($("m-member"), state.members.map((m) => [m.id, m.display_name]));
  const ids = new Set([...state.projects.map((p) => p.id), ...state.sessions.map((s) => s.project_id)]);
  keep($("f-project"), [...ids].sort().map((id) => [id, projectName(id)]));
}

function filtered() {
  const m = $("f-member").value, p = $("f-project").value, since = $("f-since").value;
  const text = $("f-text").value.trim().toLowerCase();
  return state.sessions.filter((s) =>
    (!m || s.member_id === m) && (!p || s.project_id === p) && (!since || when(s).slice(0, 10) >= since) &&
    (!text || (s.title || "").toLowerCase().includes(text) || s.files_edited.some((f) => f.toLowerCase().includes(text))));
}

function render() {
  for (const v of VIEWS) $("view-" + v).hidden = state.view !== v;
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.view === state.view));
  if (state.view === "reports") renderReport();
  if (state.view === "board") renderBoard();
  if (state.view === "messages") renderMessages();
  if (state.view === "approvals") renderRequests();
  if (state.view === "activity") renderActivity();
  if (state.view === "members") renderMembers();
  if (state.view === "projects") renderProjects();
}

function renderActivity() {
  const all = state.sessions;
  const week = Date.now() - 7 * 86400000;
  $("t-sessions").textContent = all.length;
  $("t-week").textContent = all.filter((s) => new Date(when(s)) >= week).length;
  $("t-members").textContent = new Set(all.filter((s) => new Date(when(s)) >= week).map((s) => s.member_id)).size;
  $("t-last").textContent = all.length ? ago(when(all[0])) : "–";

  const rows = filtered();
  $("rows").replaceChildren(...rows.map((s) => {
    const key = s.member_id + "/" + s.session_id;
    return el("tr", { class: state.selected === key ? "sel" : "", on: { click: () => openSession(s) } },
      el("td", {}, fmt(when(s))),
      el("td", {}, memberName(s.member_id)),
      el("td", {}, el("span", { class: "pill" }, projectName(s.project_id))),
      el("td", {}, el("div", { class: "title" }, s.title || "(untitled)")),
      el("td", { class: "n" }, s.request_count ?? 0),
      el("td", { class: "n" }, s.files_edited.length));
  }));
  $("empty").hidden = rows.length > 0;
  if (!all.length) $("empty").textContent = "No sessions yet. They appear here once teammates' Claude Code sessions upload.";
  else if (!rows.length) $("empty").textContent = "No sessions match these filters.";
}

function renderMembers() {
  const intro = (id) => state.intros.find((i) => i.member_id === id);
  $("member-rows").replaceChildren(...state.members.map((m) => el("tr", {},
    el("td", {}, el("div", {}, m.display_name), el("code", { class: "small muted" }, m.id)),
    el("td", {}, intro(m.id) ? el("div", {}, el("b", {}, intro(m.id).role), el("div", {}, intro(m.id).work))
                             : el("span", { class: "muted" }, "Not introduced yet")),
    el("td", {}, intro(m.id) ? intro(m.id).can_help : ""),
    el("td", {}, intro(m.id) ? intro(m.id).access : ""),
    el("td", {}, el("span", { class: "pill" + (m.revoked ? " bad" : "") }, m.revoked ? "Revoked" : "Active")),
    el("td", { title: m.last_seen_at || "" }, ago(m.last_seen_at)),
    el("td", { class: "n" }, state.sessions.filter((s) => s.member_id === m.id).length))));
  $("members-empty").hidden = state.members.length > 0;
}

function renderProjects() {
  const ids = new Set(state.projects.map((p) => p.id));
  const rows = state.projects.map((p) => [p.name, p.id, p.folder || "–", p.remote || "–"]);
  if (state.sessions.some((s) => s.project_id === "inbox") && !ids.has("inbox"))
    rows.push(["Inbox (not matched to a project)", "inbox", "–", "–"]);
  $("project-rows").replaceChildren(...rows.map(([name, id, folder, remote]) => el("tr", {},
    el("td", {}, name), el("td", {}, el("code", {}, id)), el("td", {}, folder), el("td", {}, remote),
    el("td", { class: "n" }, state.sessions.filter((s) => s.project_id === id).length))));
  $("projects-empty").hidden = rows.length > 0;
}

// ------------------------------------------------------------------ reports, board, messages, approvals
const STATUS = { open: "To do", in_progress: "In progress", blocked: "Blocked", done: "Done" };
const REQ = { pending: "wait", changes_requested: "change", approved: "ok", denied: "bad" };
const REQ_LABEL = { pending: "Waiting", changes_requested: "Changes requested", approved: "Approved", denied: "Denied" };
const STEP = { asked: "asked", changes_requested: "asked for changes", revised: "sent a revised version",
               approved: "approved", denied: "denied" };

async function loadReport() {
  const q = new URLSearchParams({ period: $("r-period").value });
  if ($("r-date").value) q.set("date", $("r-date").value);
  state.report = await api("/api/v1/reports?" + q);
}

function tile(num, label) {
  return el("div", { class: "tile" }, el("div", { class: "num" }, num), el("div", { class: "lbl" }, label));
}

function renderReport() {
  const r = state.report;
  if (!r) return;
  const t = r.totals;
  const zone = r.timezone || "UTC";
  const fmtZone = (value) => new Intl.DateTimeFormat(undefined, { timeZone: zone, dateStyle: "medium" }).format(new Date(value));
  const end = new Date(new Date(r.end) - 1);
  $("r-range").textContent = (r.period === "week" ? `${fmtZone(r.start)} – ${fmtZone(end)}` : fmtZone(r.start))
    + (r.team_project ? ` · ${r.team_project.name}` : "") + ` · ${zone}`;
  $("r-tiles").replaceChildren(tile(t.tasks_done, "Tasks done"), tile(t.tasks_open, `Open tasks (${t.tasks_blocked} blocked)`),
    tile(t.sessions, "Claude sessions"), tile(t.approvals_pending, "Approvals waiting"));
  const people = r.people.filter((p) => p.sessions || p.tasks_done.length || p.tasks_in_progress.length || p.messages_sent);
  $("r-people").replaceChildren(...(people.length ? people.map((p) => el("div", { class: "card person" },
    el("h3", {}, p.name),
    el("div", { class: "muted small" }, `${plural(p.sessions, "session")} · ${plural(p.requests, "request")} · `
      + `${plural(p.files_edited, "file")} edited · ${plural(p.messages_sent, "message")} sent`),
    p.tasks_done.length ? el("div", {}, el("h4", {}, "Finished"),
      el("ul", {}, p.tasks_done.map((x) => el("li", {}, el("b", {}, x.title), x.report ? " — " + x.report : "")))) : null,
    p.tasks_in_progress.length ? el("div", {}, el("h4", {}, "Working on"),
      el("ul", {}, p.tasks_in_progress.map((x) => el("li", {}, el("b", {}, x.title), ` (${STATUS[x.status]})`,
        x.report ? " — " + x.report : "")))) : null,
    p.session_titles.length ? el("div", {}, el("h4", {}, "Claude sessions"),
      el("ul", {}, p.session_titles.map((x) => el("li", {}, x)))) : null))
    : [el("div", { class: "card empty" }, "Nothing recorded for this " + r.period + " yet.")]));
  const att = [];
  if (r.blocked.length) att.push(el("div", { class: "card person" }, el("h3", {}, "Blocked"),
    el("ul", {}, r.blocked.map((x) => el("li", {}, el("b", {}, x.title), ` — ${memberName(x.assignee || "")}`,
      x.report ? ": " + x.report : "")))));
  if ((r.waiting_on_changes || []).length) att.push(el("div", { class: "card person" }, el("h3", {}, "Waiting on changes"),
    el("ul", {}, r.waiting_on_changes.map((x) => el("li", {},
      `${memberName(x.to)} asked ${memberName(x.from)} to change: ${x.what}`, x.note ? ` — "${x.note}"` : "")))));
  if (r.pending_approvals.length) att.push(el("div", { class: "card person" }, el("h3", {}, "Waiting for approval"),
    el("ul", {}, r.pending_approvals.map((x) => el("li", {},
      `${memberName(x.from)} asks ${memberName(x.to)}: ${x.what}`)))));
  $("r-attention").replaceChildren(...att);
}

function fmtDay(iso) {
  return new Date(iso).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
}

function renderBoard() {
  const p = state.overview.team_project;
  $("board-project").textContent = p ? `Team project: ${p.name}` : "Team project not chosen yet (teamsynq.py project focus <id>).";
  $("board").replaceChildren(...Object.entries(STATUS).map(([key, label]) => {
    const items = state.tasks.filter((t) => t.status === key);
    return el("div", { class: "col" }, el("h3", {}, `${label} (${items.length})`),
      items.length ? items.map((t) => el("div", { class: "task" },
        el("div", { class: "t" }, t.title),
        el("div", { class: "s" }, (t.assignee ? memberName(t.assignee) : "Unassigned") + ` · by ${memberName(t.created_by)}`
          + ` · ${fmt(t.updated_at)}`),
        t.detail ? el("div", { class: "r muted" }, t.detail) : null,
        t.report ? el("div", { class: "r" }, t.report) : null))
        : el("p", { class: "muted small" }, "None"));
  }));
}

function renderMessages() {
  const who = $("m-member").value;
  const rows = state.messages.filter((m) => !who || m.from === who || m.to === who);
  $("msgs").replaceChildren(...rows.map((m) => el("div", { class: "m" },
    el("div", { class: "h" }, `${memberName(m.from)} → ${m.to === "all" ? "Everyone" : memberName(m.to)} · ${fmt(m.created_at)}`
      + (m.reply_to ? ` · reply to #${m.reply_to}` : "") + (m.task_id ? ` · task #${m.task_id}` : "")),
    el("div", { class: "b" }, m.body))));
  $("msgs-empty").hidden = rows.length > 0;
}

function renderRequests() {
  $("req-rows").replaceChildren(...state.requests.map((r) => el("tr", {},
    el("td", {}, fmt(r.created_at)), el("td", {}, memberName(r.from)), el("td", {}, memberName(r.to)),
    el("td", {}, r.kind === "data" ? "Use their data" : "Act for them"),
    el("td", {}, el("div", {}, r.what), r.why ? el("div", { class: "muted small" }, "Why: " + r.why) : null,
      r.note ? el("div", { class: "muted small" }, (r.status === "changes_requested" ? "Changes asked: " : "Note: ") + r.note) : null,
      (r.history || []).length > 1 ? el("details", { class: "thread" },
        el("summary", {}, `History (${r.history.length} steps${r.round > 1 ? ", version " + r.round : ""})`),
        el("ol", {}, r.history.map((h) => el("li", {},
          el("span", { class: "muted small" }, fmt(h.at) + " · "), el("b", {}, memberName(h.by)), ` ${STEP[h.action] || h.action}`,
          h.text ? ": " + h.text : "", h.task_id ? ` (task #${h.task_id})` : "")))) : null),
    el("td", {}, el("span", { class: "pill " + REQ[r.status] }, REQ_LABEL[r.status] || r.status),
      r.round > 1 ? el("div", { class: "muted small" }, "Version " + r.round) : null,
      r.decided_at ? el("div", { class: "muted small" }, fmt(r.decided_at)) : null))));
  $("req-empty").hidden = state.requests.length > 0;
}

// ------------------------------------------------------------------ session detail
function textOf(content) {
  if (typeof content === "string") return [{ kind: "text", text: content }];
  if (!Array.isArray(content)) return [];
  return content.map((c) => {
    if (c.type === "text") return { kind: "text", text: c.text };
    if (c.type === "tool_use") {
      const i = c.input || {};
      const target = i.file_path || i.path || i.command || i.pattern || i.url || i.description || "";
      return { kind: "tool", text: `${c.name}${target ? ": " + String(target).slice(0, 300) : ""}` };
    }
    if (c.type === "tool_result") {
      const body = typeof c.content === "string" ? c.content
        : (c.content || []).map((x) => x.text || "").join("\n");
      return { kind: "result", text: body };
    }
    return null;
  }).filter((x) => x && x.text);
}

function conversation(transcript) {
  const out = [];
  for (const line of transcript.split(/\r?\n/)) {
    if (!line.trim()) continue;
    let ev;
    try { ev = JSON.parse(line); } catch { continue; }
    const role = ev.message && ev.message.role;
    if (!role || ev.isMeta) continue;
    for (const part of textOf(ev.message.content)) {
      if (part.kind === "result") {
        out.push(el("details", { class: "tool" }, el("summary", {}, "Tool output"),
          el("div", { class: "msg tool" }, part.text.slice(0, 4000) + (part.text.length > 4000 ? "\n…" : ""))));
      } else if (part.kind === "tool") {
        out.push(el("div", { class: "msg tool" }, "▸ " + part.text));
      } else {
        out.push(el("div", { class: "msg " + (role === "user" ? "user" : "assistant") },
          el("div", { class: "who" }, role === "user" ? memberName(state.detailMember) : "Claude"), part.text));
      }
    }
  }
  return out;
}

async function openSession(s) {
  state.selected = s.member_id + "/" + s.session_id;
  state.detailMember = s.member_id;
  renderActivity();
  const pane = $("detail");
  pane.hidden = false;
  pane.parentElement.classList.add("open");
  pane.replaceChildren(el("p", { class: "muted" }, "Loading…"));
  const d = await api(`/api/v1/sessions/${encodeURIComponent(s.member_id)}/${encodeURIComponent(s.session_id)}`);
  const sm = d.summary || {};
  let showAll = false;
  const convo = el("div");
  const draw = () => {
    const items = conversation(d.transcript || "");
    convo.replaceChildren(...(showAll ? items : items.slice(0, 60)));
    if (!showAll && items.length > 60)
      convo.append(el("button", { class: "ghost", on: { click: () => { showAll = true; draw(); } } },
        `Show all ${items.length} messages`));
  };
  pane.replaceChildren(
    el("button", { class: "ghost close", on: { click: closeSession } }, "Close"),
    el("h2", {}, sm.title || s.title || "(untitled)"),
    el("div", { class: "meta" },
      el("span", {}, memberName(s.member_id)), el("span", {}, projectName(d.project_id)),
      el("span", {}, `${fmt(sm.first_timestamp)} → ${fmt(sm.last_timestamp)}`),
      el("span", {}, plural(sm.request_count ?? 0, "request"))),
    el("h3", {}, `Files edited (${(sm.files || []).length})`),
    (sm.files || []).length ? el("ul", {}, (sm.files || []).map((f) => el("li", { title: f }, short(f))))
      : el("p", { class: "muted" }, "None"),
    el("h3", {}, "Conversation"),
    el("p", { class: "muted" }, "Secrets were replaced with [REDACTED] before storage."),
    convo);
  draw();
}

function closeSession() {
  state.selected = null;
  $("detail").hidden = true;
  $("detail").parentElement.classList.remove("open");
  renderActivity();
}

// ------------------------------------------------------------------ start
// A new one-time link opened in an already-open tab only changes the part after "#": reload to use it.
window.addEventListener("hashchange", () => { if (location.hash.includes("code=")) location.reload(); });

document.addEventListener("DOMContentLoaded", async () => {
  if (!(await signIn())) return;
  for (const id of ["tabs", "refresh", "signout"]) $(id).hidden = false;
  $("signin").hidden = true;
  document.querySelectorAll("#tabs button").forEach((b) =>
    b.addEventListener("click", () => { state.view = b.dataset.view; render(); }));
  for (const id of ["f-member", "f-project", "f-since", "f-text"]) $(id).addEventListener("input", renderActivity);
  $("m-member").addEventListener("input", renderMessages);
  for (const id of ["r-period", "r-date"]) $(id).addEventListener("input", () => loadReport().then(renderReport).catch(() => {}));
  $("refresh").addEventListener("click", () => load().catch(() => {}));
  $("signout").addEventListener("click", async () => {
    await api("/api/v1/dashboard/logout", { method: "POST" }).catch(() => {});
    sessionStorage.removeItem(KEY);
    showSignIn("Signed out.");
  });
  await load().catch(() => {});
  setInterval(() => { if (!document.hidden && sessionStorage.getItem(KEY)) load().catch(() => {}); }, 60000);
});
