/* Ctrl-Z web app. Everything from the API is inserted as text (never as HTML):
   flag notes and meeting titles are written by other people. */
"use strict";

/* ---------- tiny helpers ---------- */
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const ICONS = {
  home: "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z",
  look: "M12 3l9.5 16.5H2.5z M12 10v4 M12 17.2v.3",
  list: "M8 6h13 M8 12h13 M8 18h13 M3.5 6h.01 M3.5 12h.01 M3.5 18h.01",
  rewind: "M4 4v6h6 M4.6 15a8 8 0 1 0 1.9-8.3L4 10",
  mail: "M3 6h18v12H3z M3 7l9 6 9-6",
  cancel: "M4 6h16v14H4z M4 10h16 M9 3v4 M15 3v4 M9.5 13.5l5 5 M14.5 13.5l-5 5",
  move: "M4 6h16v14H4z M4 10h16 M9 3v4 M15 3v4 M9 16h6 M13 13.5l2.5 2.5-2.5 2.5",
  create: "M4 6h16v14H4z M4 10h16 M9 3v4 M15 3v4 M12 13v6 M9 16h6",
  email: "M3 6h18v12H3z M3 7l9 6 9-6",
  arrow: "M5 12h14 M13 6l6 6-6 6",
  back: "M19 12H5 M11 6l-6 6 6 6",
  check: "M20 6L9 17l-5-5",
  info: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 11v5 M12 7.5v.5",
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor"); svg.setAttribute("stroke-width", "1.9");
  svg.setAttribute("stroke-linecap", "round"); svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", ICONS[name] || ICONS.info); svg.append(p);
  return svg;
}
const COLORS = ["#5B4FCF", "#1F7A5C", "#B45309", "#1D5C9A", "#7A3E9D", "#9A3B52", "#3C6E2F"];
function avatar(p) {
  let hsh = 0; for (const c of p.email || p.name) hsh = (hsh * 31 + c.charCodeAt(0)) >>> 0;
  const initials = (p.name || "?").split(" ").map(w => w[0]).join("").slice(0, 2).toUpperCase();
  return h("span", { class: "av", style: `background:${COLORS[hsh % COLORS.length]}`, title: p.name }, initials);
}
function namesList(people) {
  const n = people.map(p => p.name);
  return n.length <= 2 ? n.join(" and ") : `${n.slice(0, 2).join(", ")} and ${n.length - 2} more`;
}
function chip(text, tone) { return h("span", { class: `chip t-${tone || "neutral"}` }, text); }
function ago(iso) {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}
function dayName(iso) {
  const d = new Date(iso), today = new Date();
  const y = new Date(); y.setDate(today.getDate() - 1);
  if (d.toDateString() === today.toDateString()) return "Today";
  if (d.toDateString() === y.toDateString()) return "Yesterday";
  return d.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
}
let toastTimer;
function toast(msg) {
  const t = document.getElementById("toast"); t.textContent = msg; t.classList.add("show");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("show"), 3200);
}
async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, credentials: "same-origin", ...opts });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && !path.startsWith("/api/login") && location.pathname !== "/signin" && !location.pathname.startsWith("/receipt_flag")) {
    go("/signin?next=" + encodeURIComponent(location.pathname)); throw new Error("Please sign in first.");
  }
  if (!res.ok) throw new Error(data.detail || "Something went wrong. Try again.");
  return data;
}

/* calendar tile: the signature element. "Fri Dec 4, 3:00 PM–4:00 PM UTC-5" */
function calTile(when, variant) {
  const m = /^(\w{3}) (\w{3}) (\d+), (.+)$/.exec(when || "");
  if (!m) return h("div", { class: `cal ${variant || ""}` }, h("div", { class: "mon" }, "—"), h("div", { class: "day" }, "?"), h("div", { class: "dow" }, ""));
  return h("div", { class: `cal ${variant || ""}`, "aria-hidden": "true" },
    h("div", { class: "mon" }, m[2]), h("div", { class: "day" }, m[3]), h("div", { class: "dow" }, m[1]));
}
function timesOf(when) { const m = /^\w{3} \w{3} \d+, (.+)$/.exec(when || ""); return m ? m[1] : ""; }
function mailTile() {
  return h("div", { class: "cal mail", "aria-hidden": "true" }, h("div", { class: "mon" }, "Email"), h("div", { class: "day" }, icon("email")));
}
function eventTile(ev, variant, label) {
  if (!ev) return h("div", { class: "tile" }, calTile("", "gone"),
    h("div", { class: "what" }, h("div", { class: "side-label" }, label), h("b", {}, "Removed from the calendar")));
  return h("div", { class: "tile" }, calTile(ev.when, variant),
    h("div", { class: "what" }, h("div", { class: "side-label" }, label), h("b", {}, ev.title),
      h("span", { class: "muted" }, timesOf(ev.when) || ev.when), ev.location ? h("span", { class: "faint" }, ev.location) : null));
}

/* ---------- state + router ---------- */
const state = { overview: null };
function go(path) { history.pushState({}, "", path); render(); window.scrollTo(0, 0); }
document.addEventListener("click", e => {
  const a = e.target.closest("a[data-link]");
  if (a && !e.metaKey && !e.ctrlKey) { e.preventDefault(); go(a.getAttribute("href")); }
});
window.addEventListener("popstate", render);

const NAV = [
  ["/overview", "home", "Overview"],
  ["/attention", "look", "Needs a look"],
  ["/activity", "list", "Activity"],
  ["/undo-all", "rewind", "Undo everything"],
  ["/emails", "mail", "Emails to approve"],
];

function shell(content) {
  const path = location.pathname;
  const o = state.overview;
  const counts = o ? o.counts : {};
  const nav = h("nav", { class: "nav", "aria-label": "Main" }, NAV.map(([href, ic, label]) => {
    const n = href === "/attention" ? counts.attention : href === "/emails" ? counts.emails_waiting : 0;
    const current = path.startsWith(href);
    return h("a", { href, "data-link": true, "aria-current": current ? "page" : false },
      icon(ic), h("span", { class: "label" }, label), n ? h("span", { class: "count" }, n) : null);
  }));
  const foot = o ? h("div", { class: "side-foot" },
    h("div", { class: "me" }, avatar(o.owner), h("div", {}, h("div", {}, o.owner.name), h("div", { class: "faint" }, o.owner.email))),
    h("div", { class: "mode" }, o.demo ? [h("b", {}, "Demo mode. "), "Pretend calendar and email, nothing real is sent. "] : [h("b", {}, "Live. "), "Connected to the real Google account. "],
      o.ai_reads_flags ? "An AI reads what people write." : "Notes are sorted by simple rules.",
      o.demo ? h("div", { style: "margin-top:8px" }, h("button", { class: "linkbtn", onclick: resetDemo }, "Start the demo over")) : null),
    h("div", { class: "btns" }, h("a", { class: "linkbtn", href: "/", "data-link": true }, "About Ctrl-Z"),
      h("button", { class: "linkbtn", onclick: signOut }, "Sign out"))) : null;
  return h("div", { class: "shell" },
    h("aside", { class: "side" },
      h("a", { class: "brand", href: "/overview", "data-link": true },
        h("span", { class: "keys" }, h("span", { class: "key" }, "Ctrl"), h("span", { class: "key z" }, "Z")),
        h("span", {}, h("div", { class: "brand-name" }, "Ctrl-Z"), h("div", { class: "brand-sub" }, "Undo for your AI assistant"))),
      nav, foot),
    h("main", { id: "main" }, content));
}
async function signOut() {
  await api("/api/logout", { method: "POST" }).catch(() => null);
  state.overview = null; state.session = null; go("/"); toast("Signed out");
}
async function resetDemo() {
  if (!confirm("Start the demo over? This brings back the example situations.")) return;
  await api("/api/demo/reset", { method: "POST" }); toast("Demo restarted"); refresh();
}
// After a button changes something, reload the page so lists, badges and counts match
// (a short pause first, so the person sees what happened).
function refreshSoon() { setTimeout(() => { state.overview = null; render(); }, 1600); }
async function refresh() { state.overview = await api("/api/overview").catch(() => state.overview); render(); }

async function render() {
  const app = document.getElementById("app");
  const path = location.pathname;
  if (path.startsWith("/receipt_flag")) { app.replaceChildren(await receiptPage()); return; }
  state.session = await api("/api/session").catch(() => ({ signed_in: false }));
  if (path === "/") { app.replaceChildren(landingPage()); document.title = "Ctrl-Z · Undo for your AI assistant"; return; }
  if (path === "/signin") { app.replaceChildren(signInPage()); document.title = "Sign in · Ctrl-Z"; return; }
  if (!state.session.signed_in) { history.replaceState({}, "", "/signin?next=" + encodeURIComponent(path)); return render(); }
  if (!state.overview) state.overview = await api("/api/overview").catch(() => null);
  app.replaceChildren(shell(h("div", { class: "loading" }, "Loading…")));
  let page;
  try {
    if (path === "/overview") page = await homePage();
    else if (path === "/attention") page = await attentionPage();
    else if (path.startsWith("/activity/")) page = await detailPage(decodeURIComponent(path.split("/")[2]));
    else if (path === "/activity") page = await activityPage();
    else if (path === "/undo-all") page = await undoAllPage();
    else if (path === "/emails") page = await emailsPage();
    else page = h("div", {}, h("h1", {}, "Page not found"), h("p", { class: "muted" }, "Use the menu on the left to find your way."));
  } catch (err) { page = h("div", { class: "card" }, h("h2", {}, "This page didn't load"), h("p", { class: "muted" }, err.message)); }
  document.getElementById("main").replaceChildren(page);
  const h1 = document.querySelector("main h1"); document.title = (h1 ? h1.textContent + " · " : "") + "Ctrl-Z";
}

/* ---------- Home ---------- */
function greeting() { const hr = new Date().getHours(); return hr < 12 ? "Good morning" : hr < 18 ? "Good afternoon" : "Good evening"; }
async function homePage() {
  const o = state.overview = await api("/api/overview");
  const items = await api("/api/attention");
  const c = o.counts;
  const status = c.attention
    ? [h("span", { class: "status-dot", style: "background:var(--amber)" }), `${c.attention} ${c.attention === 1 ? "change needs" : "changes need"} a look. People affected by your assistant said something seems wrong.`]
    : [h("span", { class: "status-dot", style: "background:var(--green)" }), "Nothing needs your attention. Your assistant's changes look fine to everyone involved."];
  const stat = (n, label, href) => h(href ? "a" : "div", { class: "stat", href, "data-link": href ? true : false }, h("b", {}, n), h("span", {}, label));
  const rail = h("aside", { class: "rail" },
    h("div", { class: "card" }, h("h2", {}, "At a glance"),
      h("div", { class: "glance" },
        stat(c.attention, "need a look", "/attention"), stat(c.emails_waiting, "emails waiting", "/emails"),
        stat(c.this_week, "changes this week", "/activity"), stat(c.undone, "undone"))),
    h("div", { class: "card" }, h("h2", {}, "Recent activity"),
      h("div", { class: "mini" }, o.recent.slice(0, 5).map(a => h("a", { href: `/activity/${encodeURIComponent(a.id)}`, "data-link": true },
        h("span", { class: `icon-badge ${a.icon === "email" ? "email" : ""}` }, icon(a.icon)),
        h("span", {}, a.sentence.replace(/^Your assistant /, "").replace(/^./, x => x.toUpperCase()), h("br"), h("span", { class: "faint" }, ago(a.time)))))),
      h("p", { style: "margin-top:12px" }, h("a", { href: "/activity", "data-link": true }, "See all activity"))),
    h("p", { class: "faint" }, "New here? ", h("a", { href: "/", "data-link": true }, "See how Ctrl-Z works")));
  const mainCol = h("div", {},
    items.length ? h("div", { class: "stack" }, items.slice(0, 3).map(it => attentionCard(it)),
      items.length > 3 ? h("p", {}, h("a", { href: "/attention", "data-link": true }, `See all ${items.length} that need a look`)) : null)
      : h("div", { class: "card empty" }, icon("check"), h("div", {}, h("h3", {}, "You're all caught up"), h("p", { class: "muted" }, "Nobody has raised a problem with anything your assistant did."))));
  return h("div", {},
    h("div", { class: "hero" },
      h("h1", {}, `${greeting()}, ${o.owner.name.split(" ")[0]}.`),
      h("p", { class: "status" }, status),
      c.emails_waiting ? h("p", { class: "muted" }, `${c.emails_waiting} email${c.emails_waiting > 1 ? "s are" : " is"} waiting for your OK before ${c.emails_waiting > 1 ? "they go" : "it goes"} out. `, h("a", { href: "/emails", "data-link": true }, "Review emails")) : null),
    h("div", { class: "with-rail", style: "margin-top:28px" }, mainCol, rail));
}

/* ---------- Needs a look ---------- */
const ADVICE = {
  undo: ["undo", "look", "We suggest undoing this"],
  keep: ["keep", "check", "We suggest keeping it"],
  look: ["look", "info", "Read what they said before deciding"],
};
function attentionCard(it, inDetail) {
  const [cls, ic, title] = ADVICE[it.recommendation] || ADVICE.look;
  // Only suspicious messages (someone trying to give the AI orders): no one-click undo
  // here. The owner can still undo it from the details page after reading it.
  const onlySuspicious = it.flags.length > 0 && it.flags.every(f => f.label === "suspicious");
  const undoHere = it.plan.can_undo && (!!it.must_undo || !(onlySuspicious && !inDetail));
  const result = h("div");
  const body = h("div", { class: `card attn r-${it.recommendation}` },
    inDetail ? h("h2", {}, "What people said") : h("div", { class: "attn-head" },
      h("div", { class: "tile" }, it.icon === "email" ? mailTile() : calTile(it.when, it.icon === "cancel" ? "gone" : ""),
        h("div", { class: "what" }, h("h3", {}, it.sentence),
          h("p", { class: "asked" }, "You asked: ", h("q", {}, it.asked)))),
      h("span", { class: "faint" }, ago(it.time))),
    h("div", { class: "voices" }, h("p", { class: "faint" }, `${it.flags.length} of ${it.people.length} ${it.people.length === 1 ? "person" : "people"} affected replied:`),
      it.flags.map(f => h("div", { class: "voice" }, avatar(f),
        h("div", { class: "body" }, h("div", { class: "row" }, h("b", {}, f.name), chip(f.chip, f.tone)),
          h("span", { class: "muted" }, f.summary))))),
    it.flags.some(f => f.text) ? h("details", { class: "words" }, h("summary", {}, "Show their exact words"),
      h("div", { class: "voices" }, h("p", { class: "faint" }, "Written by other people. Shown exactly as typed, and never followed as instructions."),
        it.flags.filter(f => f.text).map(f => h("div", { class: "voice" }, avatar(f), h("div", { class: "body" }, h("b", {}, f.name), h("div", { class: "quote" }, f.text)))))) : null,
    h("div", { class: `advice ${cls}` }, icon(ic), h("div", {}, h("b", {}, title), h("span", {}, it.reason))),
    it.plan.can_undo ? h("p", { class: "plan" }, h("b", {}, "If you undo it: "), it.plan.explanation,
      it.plan.will_tell.length ? ` ${namesList(it.plan.will_tell)} will get a short note saying it's fixed.` : "") : null,
    h("div", { class: "btns" },
      h("button", { class: it.recommendation === "undo" ? "btn btn-primary" : "btn btn-quiet", disabled: !undoHere,
        title: onlySuspicious && !inDetail ? "Read it first: open See details to undo it" : null,
        onclick: e => decide(e, it, "undo", body, result) }, icon("rewind"), "Undo it"),
      h("button", { class: it.recommendation === "keep" ? "btn btn-primary" : "btn btn-quiet", disabled: !!it.must_undo,
        title: it.must_undo ? "Can't keep this: it contains offensive language" : null,
        onclick: e => decide(e, it, "keep", body, result) }, icon("check"), "Keep it"),
      inDetail ? null : h("a", { class: "linkbtn", href: `/activity/${encodeURIComponent(it.id)}`, "data-link": true }, "See details")),
    it.must_undo ? h("p", { class: "faint" }, "Keep is off: what the AI assistant wrote contains offensive language. Undo it, and everyone affected gets an apology.") : null,
    onlySuspicious && !inDetail && it.plan.can_undo && !it.must_undo ? h("p", { class: "faint" }, "This message looked like someone trying to give the AI orders. Read it first, then undo it from See details if you still want to.") : null,
    result);
  return body;
}
async function decide(e, it, what, card, result) {
  card.querySelectorAll("button").forEach(b => b.disabled = true);
  try {
    const r = await api(`/api/actions/${encodeURIComponent(it.id)}/${what}`, { method: "POST" });
    if (what === "keep") { result.replaceChildren(h("div", { class: "done-note" }, "Kept. Nothing was changed, and it's off your list.")); toast("Kept"); }
    else if (r.success) { result.replaceChildren(h("div", { class: "done-note" }, h("b", {}, "Undone. "), r.details, r.told.length ? ` ${namesList(r.told)} ${r.told.length === 1 ? "was" : "were"} told it's fixed.` : "")); toast("Undone"); }
    else { result.replaceChildren(h("div", { class: "done-note bad" }, h("b", {}, "The undo didn't go through. "), r.details)); }
    state.overview = await api("/api/overview").catch(() => state.overview);
    document.querySelector(".nav") && document.querySelector(".side").replaceWith(shell(h("div")).querySelector(".side"));
    refreshSoon();
  } catch (err) { result.replaceChildren(h("div", { class: "done-note bad" }, err.message)); card.querySelectorAll("button").forEach(b => b.disabled = false); }
}
async function attentionPage() {
  const items = await api("/api/attention");
  return h("div", {},
    h("div", { class: "page-head" }, h("h1", {}, "Needs a look"),
      h("p", { class: "muted" }, "Changes your assistant made that someone affected thinks might be wrong. We've read what they said and suggest what to do. You decide.")),
    items.length ? h("div", { class: "cards-grid" }, items.map(it => attentionCard(it)))
      : h("div", { class: "card empty" }, icon("check"), h("div", {}, h("h3", {}, "You're all caught up"), h("p", { class: "muted" }, "Nobody has raised a problem with anything your assistant did."))));
}

/* ---------- Activity ---------- */
function rows(list) {
  if (!list.length) return h("div", { class: "card empty" }, icon("check"), h("p", { class: "muted" }, "Your assistant hasn't done anything yet."));
  return h("div", { class: "rows" }, list.map(a => h("a", { class: "row-link", href: `/activity/${encodeURIComponent(a.id)}`, "data-link": true },
    h("span", { class: `icon-badge ${a.icon === "email" ? "email" : ""}` }, icon(a.icon)),
    h("span", { class: "row-main" }, h("span", { class: "s" }, a.sentence),
      h("span", { class: "faint" }, a.people.length ? `Affects ${namesList(a.people)}` : "Only affects you"),
      a.undo ? h("span", { class: "faint" }, a.undo.nothing ? `Checked by you ${ago(a.undo.time)}: ${a.undo.fix.toLowerCase()}` : `Undone by you ${ago(a.undo.time)} · ${a.undo.fix}`) : null),
    h("span", { class: "row-end" }, chip(a.status_label, a.status_tone), h("span", { class: "faint" }, ago(a.time))))));
}
async function activityPage() {
  const list = await api("/api/activity");
  const groups = {};
  for (const a of list) (groups[dayName(a.time)] ||= []).push(a);
  return h("div", {},
    h("div", { class: "page-head" }, h("h1", {}, "Activity"), h("p", { class: "muted" }, "Everything your assistant did for you, newest first. Open any item to see what changed and to undo it.")),
    Object.keys(groups).length ? Object.entries(groups).map(([day, items]) => h("div", { class: "day-group" }, h("h3", {}, day), rows(items))) : rows([]));
}
async function detailPage(id) {
  const d = await api(`/api/actions/${encodeURIComponent(id)}`);
  const result = h("div");
  const canUndo = d.plan.can_undo && !["undone", "no_change"].includes(d.status);
  const change = d.icon === "email"
    ? h("div", { class: "stack" }, h("div", { class: "tile" }, mailTile(), h("div", { class: "what" }, h("b", {}, d.email.subject || "(no subject)"), h("span", { class: "muted" }, `To ${namesList(d.people)}`))),
        h("div", { class: "mail-preview" }, d.email.body || "(empty)"))
    : h("div", { class: "change" },
        eventTile(d.before, "", "Before"),
        h("span", { class: "arrow" }, icon("arrow")),
        eventTile(d.after, d.icon === "create" ? "new" : "", d.icon === "create" ? "Created" : "After"));
  let links = null;
  if (state.overview && state.overview.demo && d.people.length) {
    links = h("div", { class: "notice" }, "Demo: see what they see. ");
    api(`/api/actions/${encodeURIComponent(id)}/receipt-links`).then(ls => ls.forEach((l, i) =>
      links.append(i ? ", " : "", h("a", { href: l.link, target: "_blank", rel: "noopener" }, l.name)))).catch(() => links.remove());
  }
  return h("div", {},
    h("a", { class: "back", href: "/activity", "data-link": true }, icon("back"), "Activity"),
    h("div", { class: "page-head" }, h("div", { class: "btns" }, chip(d.status_label, d.status_tone), h("span", { class: "faint" }, ago(d.time))),
      h("h1", {}, d.sentence), h("p", { class: "asked" }, "You asked: ", h("q", {}, d.asked))),
    h("div", { class: "grid2" },
      h("div", { class: "stack" },
        h("div", { class: "card stack" }, h("h2", {}, "What changed"), change,
          d.added.length ? h("p", { class: "muted" }, `Added: ${namesList(d.added)}`) : null,
          d.removed.length ? h("p", { class: "muted" }, `Removed: ${namesList(d.removed)}`) : null),
        d.flags.length ? attentionCard(d, true) : null,
        !d.flags.length && !["undone", "no_change"].includes(d.status) ? h("div", { class: "card stack" }, h("h2", {}, "Undo this"),
          h("p", { class: "muted" }, d.plan.explanation),
          h("div", { class: "btns" }, h("button", { class: "btn btn-primary", disabled: !canUndo, onclick: async e => {
            e.target.disabled = true;
            try { const r = await api(`/api/actions/${encodeURIComponent(id)}/undo`, { method: "POST" });
              result.replaceChildren(h("div", { class: r.success ? "done-note" : "done-note bad" }, h("b", {}, r.success ? "Undone. " : "The undo didn't go through. "), r.details));
              if (r.success) { toast("Undone"); refreshSoon(); }
            } catch (err) { result.replaceChildren(h("div", { class: "done-note bad" }, err.message)); }
          } }, icon("rewind"), "Undo it")), result) : null,
        d.results.length ? h("div", { class: "card stack" }, h("h2", {}, "Undo history"),
          d.results.map(r => h("div", { class: r.success ? "done-note" : "done-note bad" }, h("b", {}, `${r.fix}. `), r.details,
            r.told.length ? ` Told: ${namesList(r.told)}.` : ""))) : null),
      h("div", { class: "card stack" }, h("h2", {}, "Who it affects"),
        d.people.length ? h("div", { class: "people" }, d.people.map(p => h("div", { class: "person" }, avatar(p), h("div", {}, p.name, h("small", {}, p.email))))) : h("p", { class: "muted" }, "Only you."),
        d.people.length ? h("p", { class: "faint" }, "Each of them got a short email saying what your assistant did, with a way to tell you if it's wrong.") : null,
        links)),
    h("details", { class: "tech" }, h("summary", {}, "Technical details"),
      h("dl", {}, Object.entries(d.technical).flatMap(([k, v]) => [h("dt", {}, k.replace("_", " ")), h("dd", {}, v)]))));
}

/* ---------- Undo everything ---------- */
const WINDOWS = [["Last 15 minutes", 15], ["Last hour", 60], ["Last 3 hours", 180], ["Today", 1440], ["This week", 10080]];
let windowChoice = 60;
async function undoAllPage() {
  const plan = await api(`/api/rollback?minutes=${windowChoice}`);
  const result = h("div");
  const seg = h("div", { class: "seg", role: "group", "aria-label": "How far back" }, WINDOWS.map(([label, m]) =>
    h("button", { "aria-pressed": String(m === windowChoice), onclick: () => { windowChoice = m; render(); } }, label)));
  const runBtn = h("button", { class: "btn btn-primary", disabled: !plan.can_run, onclick: async () => {
    runBtn.disabled = true;
    try { const r = await api("/api/rollback", { method: "POST", body: JSON.stringify({ since: plan.since, until: plan.until, fingerprint: plan.fingerprint }) });
      result.replaceChildren(h("div", { class: r.failed.length ? "done-note bad" : "done-note" }, h("b", {}, r.summary), r.failed.length ? ` ${r.failed.join(" ")}` : ""));
      toast("Undone"); refreshSoon();
    } catch (err) { result.replaceChildren(h("div", { class: "done-note bad" }, err.message)); runBtn.disabled = false; }
  } }, icon("rewind"), "Undo all of this");
  return h("div", {},
    h("div", { class: "page-head" }, h("h1", {}, "Undo everything"),
      h("p", { class: "muted" }, "Take back everything your assistant did in a stretch of time, in one go. You'll see exactly what will happen first. Anything a person changed since is left alone.")),
    seg,
    plan.steps.length ? h("div", { class: "with-rail", style: "margin-top:24px" },
      h("div", { class: "rows" }, plan.steps.map(s => h("div", { class: "step" },
        chip(s.runs ? (s.fix.startsWith("Nothing") ? "Nothing to do" : "Will be undone") : "Left alone", s.runs ? (s.fix.startsWith("Nothing") ? "neutral" : "success") : "warning"),
        h("div", { class: "info" }, h("b", {}, s.sentence), h("span", { class: "muted" }, s.runs ? s.explanation : s.skip_reason),
          s.will_tell.length ? h("span", { class: "faint" }, `Will tell ${namesList(s.will_tell)}`) : null)))),
      h("aside", { class: "rail" }, h("div", { class: "card stack" },
        h("h2", {}, "What will happen"), h("p", { class: "summary-line", style: "margin:0;font-size:1.25rem" }, plan.summary),
        runBtn, h("span", { class: "faint" }, "Nothing changes until you press this."), result)))
      : h("div", { class: "card empty", style: "margin-top:24px" }, icon("check"), h("p", { class: "muted" }, "Nothing left to undo in that time. Anything your assistant did then has already been undone, or needed nothing.")));
}

/* ---------- Emails to approve ---------- */
async function emailsPage() {
  const list = await api("/api/emails");
  return h("div", {},
    h("div", { class: "page-head" }, h("h1", {}, "Emails to approve"),
      h("p", { class: "muted" }, "When an email your assistant wrote looks risky, for example lots of people you don't know, or private details, it waits here for your OK instead of going out.")),
    list.length ? h("div", { class: "cards-grid" }, list.map(e => {
      const card = h("div", { class: "card stack" },
        h("div", { class: "tile" }, mailTile(), h("div", { class: "what" }, h("h3", {}, e.subject || "(no subject)"), h("span", { class: "muted" }, `To ${namesList(e.to)}`))),
        e.why ? h("div", { class: "advice look" }, icon("info"), h("div", {}, h("b", {}, "Why it's waiting"), e.why)) : null,
        h("div", { class: "mail-preview" }, e.body),
        h("div", { class: "btns" },
          h("button", { class: "btn btn-primary", onclick: () => choose(card, e.id, "approve") }, icon("check"), "Send it"),
          h("button", { class: "btn btn-quiet", onclick: () => choose(card, e.id, "deny") }, "Don't send")));
      return card;
    })) : h("div", { class: "card empty" }, icon("check"), h("div", {}, h("h3", {}, "Nothing waiting"), h("p", { class: "muted" }, "Risky emails will wait here for your OK before they go out."))));
}
async function choose(card, id, decision) {
  card.querySelectorAll("button").forEach(b => b.disabled = true);
  try { await api(`/api/emails/${encodeURIComponent(id)}/${decision}`, { method: "POST" });
    card.append(h("div", { class: "done-note" }, decision === "approve" ? "Sent. It goes out in a moment." : "Not sent. Nobody will receive it."));
    toast(decision === "approve" ? "Sent" : "Not sent");
    refreshSoon();
  } catch (err) { card.append(h("div", { class: "done-note bad" }, err.message)); }
}

/* ---------- Landing page (public) ---------- */
function brandEl(sub) {
  return h("span", { class: "brand" }, h("span", { class: "keys" }, h("span", { class: "key" }, "Ctrl"), h("span", { class: "key z" }, "Z")),
    h("span", {}, h("div", { class: "brand-name" }, "Ctrl-Z"), sub ? h("div", { class: "brand-sub" }, sub) : null));
}
function landingPage() {
  const inside = state.session && state.session.signed_in;
  const target = inside ? "/overview" : "/signin";
  const step = (n, title, text) => h("div", { class: "stepc" }, h("span", { class: "stepn" }, n), h("h3", {}, title), h("p", {}, text));
  const feature = (href, ic, title, text) => h("a", { class: "feature", href, "data-link": true },
    h("span", { class: `icon-badge ${ic === "mail" ? "email" : ""}` }, icon(ic)), h("div", {}, h("h3", {}, title), h("p", {}, text)));
  const safe = (title, text) => h("div", {}, icon("check"), h("div", {}, h("b", {}, title), h("p", {}, text)));
  return h("div", { class: "land" },
    h("header", { class: "topbar" }, h("div", { class: "topbar-in" }, h("a", { href: "/", "data-link": true, style: "text-decoration:none" }, brandEl()),
      h("nav", {}, h("a", { class: "hide-sm", href: "#how" }, "How it works"), h("a", { class: "hide-sm", href: "#safe" }, "Safety"),
        h("a", { class: "btn btn-primary", href: target, "data-link": true }, inside ? "Open my dashboard" : "Sign in")))),
    h("div", { class: "wrap" },
      h("section", { class: "l-hero" },
        h("div", {},
          h("h1", {}, "An undo button for your AI assistant."),
          h("p", { class: "lead" }, "AI assistants now move meetings and send email for you, and sometimes they get it wrong. Ctrl-Z keeps track of every change, tells the people it affects, and lets you take it back safely."),
          h("div", { class: "btns" }, h("a", { class: "btn btn-primary btn-lg", href: target, "data-link": true }, inside ? "Open my dashboard" : "Get started"),
            h("a", { class: "btn btn-quiet btn-lg", href: "#how" }, "See how it works"))),
        h("div", { class: "story", role: "img", "aria-label": "An example: the assistant cancels demo prep, Aryan says he still needs it, and you undo it." },
          h("div", { class: "card s1" }, h("div", { class: "tag" }, "You ask your assistant to clear your Friday"),
            h("div", { class: "tile" }, calTile("Fri Dec 4, 3:00 PM", "gone"), h("div", { class: "what" }, h("b", {}, "It cancels CS 598 demo prep too"), h("span", { class: "muted" }, "Aryan and Visista get a short email")))),
          h("div", { class: "card s2" }, h("div", { class: "tag" }, "Aryan replies"),
            h("div", { class: "voice" }, avatar({ name: "Aryan", email: "aryan" }), h("div", { class: "body" }, h("div", { class: "row" }, h("b", {}, "Aryan"), chip("Still needed", "danger")), h("span", { class: "muted" }, "We still need this before the demo!")))),
          h("div", { class: "card s3" }, h("div", { class: "tag" }, "You press Undo"),
            h("div", { class: "done-note" }, h("b", {}, "Back on the calendar. "), "Aryan and Visista are told it's fixed."))))),
    h("section", { class: "l-section white" }, h("div", { class: "wrap problem" },
      h("div", {}, h("h2", {}, "The person who notices the mistake usually isn't you."),
        h("p", { class: "intro" }, "When your assistant changes something shared, like a team meeting or an email to a group, the other people know things you don't: that they still need that meeting, or that the new time clashes with their class. Ctrl-Z gives them a simple way to tell you.")),
      h("div", { class: "quote-card" },
        h("p", {}, h("b", {}, "In our tests, "), "people checking their own assistant's work caught 7 out of 10 mistakes."),
        h("p", {}, "When the people affected could reply too, ", h("b", {}, "all 10 were caught"), ", with no false alarms.")))),
    h("section", { class: "l-section", id: "how" }, h("div", { class: "wrap" },
      h("h2", {}, "How it works"),
      h("p", { class: "intro" }, "You don't need to do anything differently. Keep asking your assistant for help as usual."),
      h("div", { class: "steps" },
        step(1, "Your assistant makes a change", "It moves a meeting, cancels one, or sends an email. Ctrl-Z quietly saves how things were before."),
        step(2, "Everyone affected is told", "Each person gets a short email: what changed, what you asked for, and a private link to reply."),
        step(3, "They tell you if it's wrong", "One tap, like “I still need this”. Ctrl-Z reads the replies and suggests what to do."),
        step(4, "You undo it safely", "One click puts it back, or finds a new time that works for everyone. They're told it's fixed.")))),
    h("section", { class: "l-section white" }, h("div", { class: "wrap" },
      h("h2", {}, "Everything in one place"),
      h("div", { class: "features" },
        feature("/attention", "look", "Needs a look", "Changes someone said might be wrong, with what they said and what we suggest."),
        feature("/activity", "list", "Activity", "Everything your assistant did, with a before-and-after for each change."),
        feature("/undo-all", "rewind", "Undo everything", "Had a bad morning? Take back everything from the last hour in one go."),
        feature("/emails", "mail", "Emails to approve", "Risky emails, like ones to lots of strangers, wait for your OK first.")))),
    h("section", { class: "l-section", id: "safe" }, h("div", { class: "wrap" },
      h("h2", {}, "Built to be careful"),
      h("div", { class: "safety" },
        safe("Nothing changes without you", "You see exactly what an undo will do before it happens."),
        safe("Other people's edits are left alone", "If someone changed a meeting after your assistant, Ctrl-Z won't overwrite it."),
        safe("Replies can't trick the AI", "Messages that look like instructions are set aside and never read by an AI."),
        safe("Links can't be faked", "Each reply link works for one person and one change only.")))),
    h("div", { class: "wrap" }, h("div", { class: "cta" },
      h("div", {}, h("h2", {}, "See what your assistant did today."), h("p", {}, "Review changes, read replies and undo anything that went wrong.")),
      h("a", { class: "btn btn-primary btn-lg", href: target, "data-link": true }, inside ? "Open my dashboard" : "Sign in")),
      h("footer", { class: "l-foot" }, "Got an email from Ctrl-Z about a change? Use the link in that email to reply. You don't need an account.", h("br"),
        "Built by Aryan, Varuni and Visista for CS 598 at Boston University.")));
}

/* ---------- Sign in ---------- */
function signInPage() {
  const s = state.session || {};
  const raw = new URLSearchParams(location.search).get("next") || "/overview";
  const next = raw.startsWith("/") && !raw.startsWith("//") && raw !== "/signin" ? raw : "/overview";
  if (s.signed_in) { setTimeout(() => go(next)); return h("div"); }
  const input = h("input", { type: "password", id: "pw", autocomplete: "current-password" });
  const err = h("p", { class: "err", role: "alert" });
  input.addEventListener("input", () => err.textContent = "");
  const form = h("form", { class: "card", novalidate: true, onsubmit: async e => {
      e.preventDefault();
      if (!input.value) { err.textContent = "Enter your password."; return; }
      try { await api("/api/login", { method: "POST", body: JSON.stringify({ password: input.value }) });
        state.overview = null; go(next);
      } catch (x) { err.textContent = x.message; input.select(); }
    } },
    h("h1", {}, "Sign in"),
    h("p", { class: "muted" }, "Review what your assistant did and undo changes."),
    s.can_sign_in === false ? h("div", { class: "done-note bad" }, "Sign-in isn't set up yet. Add APP_PASSWORD to the .env file and restart.") : null,
    s.demo_password ? h("div", { class: "hint" }, "Demo mode: the password is ", h("b", {}, s.demo_password), ".") : null,
    h("div", {}, h("label", { for: "pw" }, "Password"), input), err,
    h("button", { class: "btn btn-primary btn-lg", type: "submit" }, "Sign in"));
  setTimeout(() => input.focus());
  return h("div", { class: "receipt-wrap" }, h("div", { class: "receipt signin" },
    h("a", { href: "/", "data-link": true, style: "text-decoration:none" }, brandEl("Undo for your AI assistant")),
    form,
    h("p", { class: "faint" }, "Got an email about a change? Use the link in that email instead. You don't need to sign in.")));
}


/* ---------- Receipt page, for the people affected ---------- */
const REASONS = ["I still need this", "It clashes with something I have", "The time doesn't work for me", "I shouldn't be included", "Something else is wrong"];
async function receiptPage() {
  const q = new URLSearchParams(location.search);
  const params = { action: q.get("action") || "", who: q.get("who") || "", token: q.get("token") || "" };
  const brand = h("div", { class: "brand" }, h("span", { class: "keys" }, h("span", { class: "key" }, "Ctrl"), h("span", { class: "key z" }, "Z")),
    h("span", {}, h("div", { class: "brand-name" }, "Ctrl-Z"), h("div", { class: "brand-sub" }, "Undo for AI assistants")));
  const wrap = (...kids) => h("div", { class: "receipt-wrap" }, h("div", { class: "receipt" }, brand, ...kids));
  if (!params.action) return wrap(h("div", { class: "card" }, h("h1", {}, "Open this from your email"),
    h("p", { class: "muted" }, "This page shows you what someone's AI assistant changed for you. It opens from the link in the email you were sent.")));
  let r;
  try { r = await api(`/api/receipt?${new URLSearchParams(params)}`); }
  catch (err) { return wrap(h("div", { class: "card" }, h("h1", {}, "This link doesn't work"), h("p", { class: "muted" }, err.message))); }
  document.title = `${r.owner.name}'s AI assistant · Ctrl-Z`;
  const owner = r.owner.name.split(" ")[0];
  const head = [h("p", { class: "muted" }, `Hi ${r.you.name.split(" ")[0]},`),
    h("h1", {}, `${owner}'s AI assistant ${r.sentence}`),
    h("p", { class: "asked" }, `${owner} asked it: `, h("q", {}, r.asked))];
  if (r.state !== "open") {
    const msg = { fixed: ["It's been fixed", r.fixed_details || `${owner} undid this.`], flagged: ["Thanks, you've told " + owner, `${owner} will see what you said and decide what to do.`],
      handled: [`${owner} is already on it`, "There's nothing you need to do."] }[r.state];
    return wrap(h("div", { class: "card" }, ...head, h("div", { class: "done-note" }, h("b", {}, msg[0] + ". "), msg[1])));
  }
  const text = h("textarea", { id: "why", placeholder: "Anything else? (optional)", maxlength: "500" });
  const err = h("p", { class: "err", role: "alert" });
  const picks = new Set();
  const reasons = h("div", { class: "reasons", role: "group", "aria-label": "What's wrong" }, REASONS.map(t => {
    const b = h("button", { type: "button", "aria-pressed": "false", onclick: () => { picks.has(t) ? picks.delete(t) : picks.add(t); b.setAttribute("aria-pressed", String(picks.has(t))); err.textContent = ""; } }, t);
    return b;
  }));
  text.addEventListener("input", () => err.textContent = "");
  const card = h("div", { class: "card" }, ...head,
    h("h2", {}, `Does this cause a problem for you?`),
    h("p", { class: "muted" }, `If it does, tell ${owner}. They'll see it and can undo it. If it's fine, you don't need to do anything.`),
    reasons, text, err,
    h("div", { class: "btns" }, h("button", { class: "btn btn-primary", onclick: async e => {
      const reason = [...picks].join(". ") + (picks.size && text.value.trim() ? ". " : "") + text.value.trim();
      if (!reason) { err.textContent = "Pick a reason or write a few words first."; return; }
      e.target.disabled = true;
      try { await api("/api/flag", { method: "POST", body: JSON.stringify({ ...params, reason }) });
        card.replaceChildren(...head, h("div", { class: "done-note" }, h("b", {}, `Sent to ${owner}. `), "Thanks. You'll get an email if it's fixed."));
      } catch (e2) { err.textContent = e2.message; e.target.disabled = false; }
    } }, `Tell ${owner}`)),
    h("p", { class: "faint" }, "This link only works for you, so nobody can send this in your name."));
  return wrap(card);
}

render();