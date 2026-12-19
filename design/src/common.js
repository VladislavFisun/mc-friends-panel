"use strict";
const $ = (s) => document.querySelector(s),
  $$ = (s) => [...document.querySelectorAll(s)];
const esc = (s) =>
  String(s ?? "").replace(
    /[<>"'&]/g,
    (c) => ({ "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;", "&": "&amp;" })[c],
  );
const ic = (k, n = 18, cls = "") =>
  `<svg class="icon ${cls}" aria-hidden="true" width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">${icons[k] || icons.box}</svg>`;
const btn = (a, t, c = "", hint = "") =>
  `<button type="button" class="${c}" data-a="${a}" ${hint ? `title="${esc(hint)}" aria-label="${esc(hint)}"` : ""}>${t}</button>`;
const ib = (a, k, h, c = "ghost", n = 17) => btn(a, ic(k, n), `ico ${c}`, h);
const play = ic("play", 15, "fill"),
  dot = '<span class="dot">·</span>';
const logo = `<svg width="32" height="34" viewBox="0 0 32 34" aria-hidden="true">
<path fill="#845734" d="M1 9L16 2l15 7v16l-15 8L1 25z"/>
<path fill="#b78150" d="M1 9v16l15 8V17z"/><path fill="#915f38" d="M3 19l4 2v3l-4-2zm7 7 3 2v2l-3-2zm-9-3 3 1v2l-3-1z"/><path fill="#68412d" d="M18 29v-4l4-2v4zm8-5v-2l3-2v3z"/>
<path fill="#427a3b" d="M16 17l15-8v6l-3 2v3l-4 2v-3l-5 3v2l-3 2z"/>
<path fill="#6ba94c" d="M1 9l15 8v7l-4-2v2l-3-2v-3l-5-3v2l-3-2z"/>
<path fill="#9ad66d" d="M1 9l15-8 15 8-15 8z"/><path fill="#80c257" d="M5 9l6-3 3 2-6 3zm10 3 5-3 4 2-5 3zm0-8 3-2 4 2-4 2z"/>
<path fill="#bced8d" d="M10 12l4-2 4 2-4 2zM21 7l3-1 3 2-3 1z"/></svg>`;
const sun = `<svg class="sun" viewBox="0 0 24 24" width="31" height="31" aria-hidden="true" shape-rendering="crispEdges">
<path fill="#ffb126" d="M11 0h2v4h-2zm0 20h2v4h-2zM0 11h4v2H0zm20 0h4v2h-4zM3 3h2v2h2v2H5V5H3zm14 14h2v2h2v2h-2v-2h-2zM3 19h2v-2h2v2H5v2H3zm14-14h2V3h2v2h-2v2h-2z"/>
<path fill="#f3a41b" d="M9 5h6v2h2v2h2v6h-2v2h-2v2H9v-2H7v-2H5V9h2V7h2z"/><path fill="#ffcf48" d="M9 5h6v2h2v7h-2v2H8v-2H6V9h1V7h2z"/><path fill="#ffed87" d="M9 7h3v2H9v3H7V9h2z"/></svg>`;
const pixels = (rows, palette, n) =>
  `<svg viewBox="0 0 ${rows[0].length} ${rows.length}" width="${n}" height="${n}" aria-hidden="true" shape-rendering="crispEdges">${rows.map((r, y) => [...r].map((c, x) => (palette[c] ? `<path fill="${palette[c]}" d="M${x} ${y}h1v1h-1z"/>` : "")).join("")).join("")}</svg>`;
function face(id, size = 35, status = "") {
  const schemes = [
    ["#accde8", "#573727", "#7e5338", "#ffc08a", "#df9464", "#398360", "#3c6893"],
    ["#c5dcc4", "#b24c22", "#e77e36", "#ffcd99", "#e9a176", "#409058", "#5a8750"],
    ["#97b6c5", "#302f3c", "#50485d", "#efb27b", "#d38660", "#4da0c3", "#45677f"],
    ["#ead5ed", "#ae637e", "#ef9fbb", "#ffe1be", "#ffb696", "#7d61ab", "#84508e"],
    ["#cddbb7", "#32523b", "#568352", "#f7b981", "#cc7b55", "#854d39", "#447f5e"],
    ["#e7d8c6", "#705037", "#9e7246", "#c8855e", "#b16c45", "#65463c", "#536485"],
    ["#cad4e8", "#5f6b85", "#9eadc5", "#f5cca0", "#d99c67", "#575491", "#6349a1"],
    ["#edc3bf", "#803b46", "#bc585d", "#ffcd96", "#d39462", "#377a93", "#b85358"],
  ];
  let a = schemes[id % schemes.length],
    pal = {
      b: a[0],
      h: a[1],
      l: a[2],
      s: a[3],
      v: a[4],
      i: a[5],
      c: a[6],
      w: "#fffde6",
      d: "#372937",
      m: "#a04b35",
      y: "#ffcd50",
    };
  let hair = [
    ["bhhhhhhhhb", "bhllhlhlhb", "bhhhlhhhhl", "bhhshhsshh", "bhsssssssb"],
    ["bhllllllhb", "bllllhlhll", "blhlhlllhb", "bhllsslshb", "bhlssssshb"],
    ["bhhhhhhhhb", "bhlhhlllhb", "bhlhhhhhhb", "bhshhhsshh", "bhssshsshh"],
    ["blllhlllhb", "blhllllwyh", "blhlllhyyw", "blhlsshslh", "blsssssslh"],
    ["bhhllllhhb", "bhlhllhlhb", "bhlhhlhhhb", "bhhhhhhhhb", "bhsssssshb"],
  ][id % 5];
  let rows = [
    ...hair,
    "bvwidddiwv",
    "bvssssssvb",
    id % 3 ? "bhvssssvhb" : "bhvhmhhvhb",
    "bchvvvvhcb",
    "cccssssccc",
  ];
  rows[5] = "bvwissiwvb";
  if (id % 4 == 1 || id % 4 == 3) {
    rows[6] = "bhsssssshl";
    rows[7] = "blvssssvlh";
    rows[8] = "blhvvvvhlh";
  }
  if (id === 4) {
    rows[4] = "bhhllllhhb";
    rows[7] = "bhhsssshhb";
  }
  return `<span class="face ${status}" style="--sz:${size}px;background:${a[0]}">${pixels(rows, pal, size)}</span>`;
}
const groups = [
  ["home", "house", "Главная"],
  ["servers", "globe", "Серверы"],
  ["sessions", "radio", "Сессии"],
  ["worlds", "box", "Мои миры"],
  ["packs", "layers", "Сборки"],
  ["friends", "users-round", "Друзья"],
  ["messages", "message-square", "Сообщения"],
  ["alerts", "bell", "Уведомления"],
];
const art = (w, c = "") => `<span class="art a${w.art} ${c}" aria-hidden="true"></span>`;
const count = (n) => (n ? `<span class="count">${n}</span>` : "");
const plural = (n, a, b, c) =>
  n +
  " " +
  (n % 100 >= 11 && n % 100 <= 14 ? c : n % 10 === 1 ? a : n % 10 >= 2 && n % 10 <= 4 ? b : c);
const head = (t, action = "") =>
  `<header>${ib("nav", "panel-left", "Меню", "ghost hamburger")}<h1>${t}</h1><div class="grow"></div>${action}${ib("pals", "panel-right", "Показать друзей", "ghost pals")}</header>`;
const createBtn = () => btn("new", ic("plus", 17) + "Создать сервер", "primary");
const subtitle = (s, m = "", a = "", text = "") =>
  `<div class="sub"><h2>${s}</h2>${m}<span class="grow"></span>${a ? btn(a, text + ic("arrow-right", 15), "quiet more") : ""}</div>`;
const search = (text, val = "", type = "filter") =>
  `<label class="field search">${ic("search", 17)}<input autocomplete="off" type="search" aria-label="${text}" placeholder="${text}" id="${type}" value="${esc(val)}"></label>`;
const empty = (t) => `<div class="empty">${ic("search", 24)}<span>${t}</span></div>`;
function animatePage() {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  $$("#page header,#page .sub,#page .entry,#page .toolbar")
    .slice(0, 20)
    .forEach((el, i) =>
      el.animate(
        [
          { opacity: 0, transform: "translateY(7px)" },
          { opacity: 1, transform: "translateY(0px)" },
        ],
        { duration: 340, delay: i * 27, easing: "cubic-bezier(.18,.86,.27,1)", fill: "backwards" },
      ),
    );
}
function switcher(list, i, op = "tab") {
  return `<div class="switcher" style="--num:${list.length};--at:${i}">${list.map((s, j) => btn(op + ":" + j, s, i === j ? "chosen" : "")).join("")}</div>`;
}
function pair(label, value) {
  return `<div class="pair"><span>${label}</span><b>${value}</b></div>`;
}
function heading(t, small = "") {
  return `<div class="modalhead"><h2>${t}</h2><span class="grow"></span>${ib("close", "x", "Закрыть")}</div>${small ? `<p class="copy">${small}</p>` : ""}`;
}
function dialog(mode, html, wide = false) {
  const el = $("#overlay"),
    was = el.hidden;
  if (was) lastFocus = document.activeElement;
  modal = mode;
  document.body.classList.add("open");
  el.hidden = false;
  const panel = mode === "world" ? "sheet" : mode === "find" || mode === "people" ? "finder" : "dialog";
  const same = !was && el.firstChild?.classList.contains(panel);
  el.innerHTML = `<section class="${panel} ${wide ? "wide-dialog" : ""} ${same ? "replace" : ""}" role="dialog" aria-modal="true" aria-label="${mode}">${html}</section>`;
  const focus = el.querySelector("input") || el.querySelector("button");
  focus?.focus({ preventScroll: true });
  if (same && focus?.value) focus.setSelectionRange(focus.value.length, focus.value.length);
}
function closeModal() {
  const el = $("#overlay");
  if (el.hidden) return;
  const sheet = modal === "world";
  document.body.classList.remove("open");
  modal = "";
  const anim = el.firstChild.animate(
    [
      { opacity: 1, transform: "none" },
      { opacity: 0, transform: sheet ? "translateX(26px)" : "translateY(7px) scale(.98)" },
    ],
    { duration: reduce() ? 1 : 144, easing: "ease-in", fill: "forwards" },
  );
  el.style.pointerEvents = "none";
  anim.onfinish = () => {
    el.style.pointerEvents = "";
    if (!modal) {
      el.hidden = true;
      el.innerHTML = "";
      lastFocus?.focus?.({ preventScroll: true });
    }
  };
}
const reduce = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
function toast(t) {
  const el = $("#notice");
  clearTimeout(noticeTimer);
  el.innerHTML = ic("circle-check", 17) + esc(t);
  el.classList.add("visible");
  noticeTimer = setTimeout(() => el.classList.remove("visible"), 2700);
}
function transition(el) {
  if (!reduce())
    el.animate(
      [
        { opacity: 0.3, transform: "translateY(4px)" },
        { opacity: 1, transform: "none" },
      ],
      { duration: 225, easing: "ease-out" },
    );
}
