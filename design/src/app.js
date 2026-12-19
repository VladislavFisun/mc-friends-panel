const names = [
  "Vlad",
  "LunaFox",
  "Niko",
  "Mira",
  "Cedar",
  "Maxwell",
  "Sova",
  "Ember",
  "Rin",
  "Nova",
  "Mira",
  "Artem",
];
const users = names.map((name, i) => ({
  id: i,
  name,
  status: [0, 1, 1, 2, 1, 0, 0, 1, 1, 1, 0, 1][i],
  game: [-1, 0, 0, -1, 1, -1, -1, 3, 2, 2, -1, 5][i],
  friend: i >= 1 && i <= 6,
}));
const sts = ["offline", "online", "away"],
  access = ["Публичный", "Для друзей", "По приглашению"],
  accessI = ["globe", "users", "lock-keyhole"];
const make = (id, name, art, kind, mods, host, ids, max, ms, desc, priv = 0) => ({
  id,
  name,
  art,
  kind,
  mods,
  host,
  ids,
  max,
  ms,
  desc,
  priv,
  fav: [0, 2, 4].includes(id),
  active: true,
  pack: "Forge 1.20.1",
  saved: id === 0 || id === 4,
});
let worlds = [
  make(
    0,
    "Тихая долина",
    0,
    "Выживание",
    42,
    1,
    [1, 2],
    10,
    22,
    "Наш общий мир на берегу озера. Строим деревню у подножия гор, исследуем пещеры и прокладываем дорогу к маяку.",
    1,
  ),
  make(
    1,
    "Небесные острова",
    1,
    "Скайблок",
    18,
    4,
    [4, 7, 8, 11],
    8,
    34,
    "Начинаем с одного острова. Объединяем ресурсы, строим мосты и открываем новые биомы.",
    1,
  ),
  make(
    2,
    "Сады сакуры",
    2,
    "Творчество",
    26,
    8,
    [8, 9, 10],
    12,
    46,
    "Строим город у подножия вулкана. У каждого есть собственный участок и общий сад.",
  ),
  make(
    3,
    "Северный предел",
    3,
    "Выживание",
    65,
    7,
    [7, 9, 11, 8, 1, 10],
    16,
    53,
    "Исследуем заснеженные горы, собираем снаряжение и отстраиваем замок у ледяного озера.",
  ),
  make(
    4,
    "Красное ущелье",
    4,
    "Индустрия",
    87,
    0,
    [],
    8,
    15,
    "Железная дорога между каньонами. Мир для тех, кому нравятся механизмы, поезда и автоматизация.",
    2,
  ),
  make(
    5,
    "Аметист",
    5,
    "Приключения",
    54,
    11,
    [11, 8, 9, 10, 7],
    20,
    62,
    "Экспедиция в кристальные пещеры. Собирайте команду для похода к порталу.",
  ),
  make(
    6,
    "Белая гавань",
    6,
    "Выживание",
    12,
    9,
    [9, 8, 10, 7],
    10,
    48,
    "Летний остров, старый маяк и целый архипелаг для путешествий на лодке.",
  ),
];
worlds[4].active = false;
let sessions = [1, 2, 3, 0, 5, 6],
  owned = [0, 4],
  invite = true,
  page = "home",
  tab = 0,
  home = 0,
  playing = -1,
  filter = "",
  avatar = 0,
  display = "Влад",
  modal = "",
  viewed = -1,
  slot = 0,
  chat = 1,
  creation = null,
  requests = new Set(),
  sent = new Set(),
  joined = new Set([0, 1]),
  pending = true,
  newmsg = new Set([1, 4]),
  synced = false,
  noticeTimer,
  lastFocus;
const chats = {
  1: [
    [1, "Достроили мост к водопаду!"],
    [0, "А как там домик у озера?"],
    [1, "Уже со светом. Заходи, покажем :)"],
  ],
  2: [[2, "Я в долине, буду у пристани."]],
  3: [[3, "Давай в выходные достроим башню?"]],
  4: [
    [4, "Привет! Мы открыли новый остров."],
    [4, "Присоединяйся!"],
  ],
  5: [[0, "Увидимся завтра!"]],
  6: [[6, "Спасибо за сборку!"]],
};
const title = (id) => esc(worlds[id]?.name || ""),
  person = (id) => esc(users[id].name),
  prof = (id) => `#${(3712 + id * 751) % 9999}`;
const ava = (id, n = 34, status = false) =>
  face(id === 0 ? avatar : id, n, status ? (id === 0 ? "online" : sts[users[id].status]) : "");
const stack = (ids, s = 24, max = 3) =>
  `<span class="stack">${ids
    .slice(0, max)
    .map((i) => ava(i, s))
    .join(
      "",
    )}${ids.length > max ? `<span class="extra" style="--sz:${s}px">+${ids.length - max}</span>` : ""}</span>`;
const mods = (w) => plural(w.mods, "мод", "мода", "модов");
const meta = (w) => `${esc(w.kind)} ${dot} ${w.pack} ${dot} ${mods(w)}`;
const alertN = () => Number(invite) + Number(pending);
const translit = (s) =>
  s.replace(
    /[а-яё]/g,
    (c) =>
      "a b v g d e zh z i y k l m n o p r s t u f h ts ch sh sch _ y _ e yu ya yo".split(" ")[
        "абвгдежзийклмнопрстуфхцчшщъыьэюяё".indexOf(c)
      ],
  );
const filterBy = (title, q = filter) =>
  translit(title.toLowerCase()).includes(translit(q.trim().toLowerCase()));
function rail() {
  const nav = ([p, k, t]) =>
    btn(
      "page:" + p,
      ic(k, 18) +
        `<span>${t}</span>` +
        count({ messages: newmsg.size, sessions: sessions.length, alerts: alertN() }[p]),
      "nav " + (p === page ? "active" : ""),
      t,
    );
  $("#rail").innerHTML =
    `<div class="brand">${btn("page:home", logo + "<b>F.K.A.E</b>", "wordmark", "На главную")}${ib("nav", "panel-left", "Свернуть меню")}</div>
 ${btn("find", ic("search", 17) + "<span>Поиск</span><kbd>Ctrl K</kbd>", "nav find", "Быстрый поиск")}
 <nav><div class="nav-group">${groups.slice(0, 5).map(nav).join("")}</div>
 <div class="rail-title">Общение</div>${groups.slice(5).map(nav).join("")}
 ${
   worlds.some((w) => w.fav)
     ? `<div class="rail-title">Избранное</div>${worlds
         .filter((w) => w.fav)
         .map((w) =>
           btn("world:" + w.id, art(w, "mini") + `<span>${title(w.id)}</span>`, "nav fav", w.name),
         )
         .join("")}`
     : ""
 }</nav>
 <div class="foot">${btn("settings", ic("settings") + "<span>Настройки</span>", "nav", "Настройки")}${btn("profile", ava(0, 33, true) + `<span class="twoline"><b>${person(0)}</b><small>В сети</small></span>` + ic("chevrons-up-down", 16), "me", "Мой профиль")}</div>`;
}
const statusText = (u) =>
  u.status === 0
    ? "Не в сети"
    : u.status === 2
      ? "Отошёл"
      : u.game >= 0 && worlds[u.game].active
        ? title(u.game)
        : "В сети";
function userLine(u, big = false) {
  const action =
    big && !u.friend
      ? btn(
          "add:" + u.id,
          requests.has(u.id) ? "Заявка отправлена" : ic("user-round-plus", 16) + "Добавить",
          "soft small",
        )
      : big
        ? btn("chat:" + u.id, ic("message-circle", 16) + "Написать", "soft small")
        : ib("chat:" + u.id, "message-circle", "Написать " + u.name, "ghost dm", 16);
  return `<div class="userline ${big ? "big" : ""}">${btn("user:" + u.id, ava(u.id, big ? 40 : 34, true) + `<span class="twoline"><b>${person(u.id)} ${big ? `<small>${prof(u.id)}</small>` : ""}</b><small class="${u.game >= 0 && u.status && worlds[u.game]?.active ? "gamer" : ""}">${u.game >= 0 && u.status && worlds[u.game]?.active ? ic("gamepad-2", 13) : ""}${statusText(u)}</small></span>`, "who")}${action}</div>`;
}
function friends() {
  let all = users.filter((u) => u.friend),
    on = all.filter((u) => u.status),
    off = all.filter((u) => !u.status);
  $("#friends").innerHTML =
    `<div class="friendTop"><h2>Друзья</h2>${count(all.length)}<span class="grow"></span>${ib("addfriends", "user-round-plus", "Поиск друзей")}${ib("pals", "panel-right-close", "Свернуть друзей")}</div>
 <div class="f-scroll">${invite ? inviteBox() : ""}<div class="rail-title">В сети · ${on.length}</div>${on.map((u) => userLine(u)).join("")}<div class="rail-title">Не в сети · ${off.length}</div>${off.map((u) => userLine(u)).join("")}</div>
 <div class="connection"><i class="live"></i>Сеть Tox <span class="grow"></span>${ic("signal", 16)}</div>`;
}
function inviteBox() {
  return `<section class="invite"><div class="inhead">${ic("mail", 15)}Приглашение<span class="grow"></span>${ib("dismiss", "x", "Отклонить приглашение", "ghost", 15)}</div><p><strong>Cedar</strong> зовёт в игру</p><b>Небесные острова</b>${btn("accept", play + "Войти", "small green")}<div class="isle"></div></section>`;
}
const rowWorld = (w, mode = "live") =>
  `<div class="session entry">${btn("world:" + w.id, art(w, "thumb") + `<span class="twoline"><b>${title(w.id)}${w.priv ? ic(w.priv === 1 ? "users-round" : "lock-keyhole", 14, "priv") : ""}</b><small>${w.pack} ${dot} ${mods(w)}</small></span>`, "session-main")}${
    mode === "live"
      ? `<span class="session-people">${stack(w.ids, 23)} <small>${w.ids.length} / ${w.max}</small></span>
 <span class="ping">${ic("signal", 16)} ${w.ms} мс</span>
 ${btn((playing !== w.id && joined.has(w.id) ? "join:" : "world:") + w.id, playing === w.id ? "В игре" : joined.has(w.id) ? "Войти" : "Открыть", "soft small")}`
      : `<span class="ping">${ic(w.priv === 2 ? "hard-drive" : "cloud", 16)}${w.priv === 2 ? "На ПК" : "Drive"}</span>${btn("world:" + w.id, mode === "pack" ? "Состав" : "Подробнее", "small soft")}`
  }</div>`;
const worldCard = (w) =>
  `<article class="card entry">${btn("world:" + w.id, art(w, "cover") + `<span class="people-count"><i class="live"></i>${w.ids.length} / ${w.max}</span><span class="card-title">${title(w.id)}</span><small>${esc(w.kind)} ${dot} ${w.pack}</small>`, "cardbody")}${ib("fav:" + w.id, "star", w.fav ? "Убрать из избранного" : "В избранное", "star " + (w.fav ? "marked" : ""), 16)}</article>`;
function hero(w) {
  return `<section class="hero entry">${art(w, "backdrop")}<div class="haze"></div>
 <div class="motes" aria-hidden="true">${Array.from(
   { length: 13 },
   (_, i) => `<i style="--i:${i};left:${38 + ((i * 19) % 61)}%;top:${96 - ((i * 11) % 38)}%"></i>`,
 ).join("")}</div>
 <div class="hero-content">${
   w.active && w.ids.some((id) => users[id].friend)
     ? `<span class="game-tip">${stack(
         w.ids.filter((id) => users[id].friend),
         23,
         2,
       )} ${plural(w.ids.filter((id) => users[id].friend).length, "друг", "друга", "друзей")} в игре</span>`
     : `<span class="game-tip">${ic("history", 16)} Последняя игра</span>`
 }
 <h2>${title(w.id)}</h2><p>${meta(w)}</p><div class="act">${btn(playing === w.id ? "world:" + w.id : "join:" + w.id, play + (playing === w.id ? "В игре" : "Продолжить"), "white")}${ib("invite:" + w.id, "user-round-plus", "Пригласить друга", "glass", 18)}${ib("world:" + w.id, "ellipsis", "О мире", "glass", 18)}</div></div>
 ${ib("fav:" + w.id, "star", w.fav ? "Убрать из избранного" : "В избранное", "glass hero-star " + (w.fav ? "marked" : ""))}</section>`;
}
function dashboard() {
  return (
    head(`Привет, ${esc(display)}! ${sun}`, createBtn()) +
    hero(worlds[home]) +
    '<div class="home-library">' +
    subtitle("Активные сессии", count(sessions.length), "page:sessions", "Все сессии") +
    `<div class="entries">${sessions
      .slice(0, 3)
      .map((i) => rowWorld(worlds[i]))
      .join("")}</div>` +
    subtitle("Открытые серверы", "", "page:servers", "Все серверы") +
    `<div class="cards">${[2, 5, 6].map((i) => worldCard(worlds[i])).join("")}</div></div>`
  );
}

function render(reset = true) {
  rail();
  friends();
  $("#page").innerHTML = page === "home" ? dashboard() : section();
  if (reset) $("#stage").scrollTop = 0;
  animatePage();
}

let layout = "grid",
  inbox = [],
  requestsGame = new Set();
function section() {
  const full = groups.find((g) => g[0] === page);
  let body = head(
    full[2],
    page === "friends"
      ? btn("addfriends", ic("user-round-plus", 17) + "Найти друзей", "primary")
      : ["messages", "alerts"].includes(page)
        ? ""
        : createBtn(),
  );
  if (page === "alerts") return body + alerts();
  if (page === "messages") return body + conversation();
  const tabs = {
    servers: ["Все", "Избранное", "Друзья"],
    sessions: ["Все", "Мои", "Друзья"],
    worlds: ["Все", "Создал я", "Я сохост"],
    friends: ["Все", "В сети", "Заявки"],
    packs: ["Все", "Мои"],
  }[page];
  return (
    body +
    `<div class="toolbar">${switcher(tabs, tab)}${search(page === "friends" ? "Найти по нику" : "Поиск по названию")}${page === "servers" ? ib("layout", layout === "grid" ? "list" : "layout-grid", "Вид каталога", "soft") : ""}</div><div id="results">${results()}</div>`
  );
}
function results() {
  if (page === "friends") {
    const candidates = users
      .slice(1)
      .filter(
        (u) =>
          filterBy(u.name + " " + prof(u.id)) &&
          (tab === 2
            ? requests.has(u.id) || (pending && u.id === 8)
            : u.friend && (tab !== 1 || u.status)),
      );
    return (
      (tab === 2 && pending ? friendRequest() : "") +
      (candidates
        .filter((u) => tab !== 2 || u.id !== 8 || !pending)
        .map((u) => userLine(u, true))
        .join("") ||
        (!(tab === 2 && pending) ? empty(tab === 2 ? "Нет новых заявок" : "Ник не найден") : ""))
    );
  }
  const items = worlds.filter(
    (w) =>
      filterBy(w.name + " " + w.kind + " " + names[w.host]) &&
      (page === "sessions"
        ? w.active &&
          (tab === 0 ||
            (tab === 1 && (w.host === 0 || w.id === playing || owned.includes(w.id))) ||
            (tab === 2 && users[w.host].friend))
        : page === "servers"
          ? w.active &&
            (w.priv === 0 ||
              joined.has(w.id) ||
              owned.includes(w.id) ||
              (w.priv === 1 && users[w.host].friend)) &&
            (tab === 0 || (tab === 1 && w.fav) || (tab === 2 && users[w.host].friend))
          : page === "worlds"
            ? owned.includes(w.id) &&
              (tab === 0 || (tab === 1 && w.host === 0) || (tab === 2 && w.host !== 0))
            : tab === 0 || owned.includes(w.id) || w.packSaved),
  );
  if (!items.length) return empty("Здесь пока пусто");
  if (page === "servers" && layout === "grid")
    return `<div class="cards catalogue">${items.map(worldCard).join("")}</div>`;
  return items
    .map((w) => rowWorld(w, page === "worlds" ? "world" : page === "packs" ? "pack" : "live"))
    .join("");
}
function friendRequest() {
  return `<div class="entry alertrow">${ava(8, 38)}<div class="grow"><b>Rin</b> хочет добавить вас в друзья<small>12 минут назад</small></div>${btn("decline", "Отклонить", "quiet")}${btn("confirm", "Принять", "small primary")}</div>`;
}
function alerts() {
  return (
    (invite
      ? `<div class="alertrow entry">${ava(4, 38)}<div class="grow"><b>Cedar</b> приглашает в «Небесные острова»<small>Скайблок · 18 модов · Только что</small></div>${btn("dismiss", "Отклонить", "quiet")}${btn("accept", play + "Войти", "primary small")}</div>`
      : "") +
    (pending ? friendRequest() : "") +
    inbox
      .map(
        (t) =>
          `<div class="alertrow entry">${ic("send")}<div>${esc(t)}<small>Только что</small></div></div>`,
      )
      .join("") +
    `<div class="alertrow entry">${ava(1, 38)}<div class="grow"><b>LunaFox</b> запустила «Тихую долину»<small>Сегодня в 18:47</small></div>${btn("world:0", "Открыть", "soft small")}</div><div class="alertrow entry">${ic("history", 24)}<div class="grow">Мир «Красное ущелье» сохранён<small>Вчера в 21:28 · Версия 12</small></div>${btn("world:4", "Версии", "quiet")}</div>`
  );
}
function conversation() {
  let u = users[chat];
  return `<div class="messenger entry"><div class="threads">${users
    .filter((u) => u.friend)
    .map((u) =>
      btn(
        "chat:" + u.id,
        ava(u.id, 32, true) +
          `<span class="twoline"><b>${person(u.id)}</b><small>${esc(chats[u.id]?.at(-1)?.[1] || "Новый диалог")}</small></span>` +
          count(newmsg.has(u.id) ? 1 : 0),
        "who thread " + (chat === u.id ? "selected" : ""),
      ),
    )
    .join("")}</div>
 <div class="thread-main"><div class="line thread-head">${btn("user:" + chat, ava(chat, 33, true) + `<span class="twoline"><b>${person(chat)}</b><small>${statusText(u)}</small></span>`, "who")}${ib("sendinvite:" + chat, "gamepad-2", "Пригласить в игру", "soft")}</div>
 <div class="messages">${chatBubbles()}</div><form id="say" class="field"> <input aria-label="Сообщение" id="msg" placeholder="Написать сообщение…" maxlength="400" autocomplete="off"><button type="submit" class="primary ico" aria-label="Отправить">${ic("arrow-up")}</button></form></div></div>`;
}
function chatBubbles() {
  return (
    `<center><small>Сегодня</small></center>` +
    (chats[chat] || [])
      .map(
        ([id, line]) =>
          `<div class="bubble ${id ? "" : "mine"}">${esc(line)}${!id ? ic("check", 13) : ""}</div>`,
      )
      .join("")
  );
}
function favIcon(w) {
  return ib(
    "fav:" + w.id,
    "star",
    w.fav ? "Убрать из избранного" : "В избранное",
    w.fav ? "soft gold" : "soft",
  );
}
const isMine = (w) => owned.includes(w.id);
function worldView(id) {
  const w = worlds[id],
    mine = isMine(w),
    active = w.active,
    inside = playing === id;
  let join = inside
    ? btn("leave:" + id, ic("log-out", 15) + "Выйти", "soft")
    : !active
      ? btn("join:" + id, play + "Запустить", "primary")
      : mine || joined.has(id)
        ? btn("join:" + id, play + "Войти", "primary")
        : btn(
            "request:" + id,
            ic(requestsGame.has(id) ? "check" : "send", 15) +
              (requestsGame.has(id) ? "Заявка отправлена" : "Запросить вход"),
            "primary",
          );
  if (active && w.host === 0) join = btn("stop:" + id, ic("square", 14) + "Завершить", "soft");
  return `<div class="sheet-art">${art(w, "banner")}${ib("close", "x", "Закрыть", "glass")}</div>
 <div class="sheet-body">
 <div class="line"><span class="chip">${active ? '<i class="live"></i>В сети' : ic("hard-drive", 14) + "Сохранён"}</span><span class="grow"></span>${favIcon(w)}</div>
 <h2>${title(id)}</h2><p class="copy">${esc(w.desc)}</p>
 <div class="buttons">${join}${active && (mine || joined.has(id)) ? btn("invite:" + id, ic("user-round-plus", 16) + "Пригласить", "soft") : ""}</div>
 ${switcher(["Обзор", "Сборка", "Игроки"], slot, "detail")}
 <div class="detail-body">${detail(w)}</div>
 ${active ? btn("clone:" + id, ic("plus", 17) + "Создать сервер из сессии", "soft wide") : ""}</div>`;
}
function detail(w) {
  if (slot === 1)
    return (
      pair("Версия игры", "Minecraft Java 1.20.1") +
      pair("Загрузчик", "Forge 47.4.32") +
      pair("Модов", w.mods) +
      subtitle("Основные моды") +
      ["Create", "Waystones", "Jade", "JourneyMap", "Farmer’s Delight"]
        .map(
          (m, i) =>
            `<div class="module">${ic(["settings", "map-pin", "gem", "map", "sprout"][i])}${m}</div>`,
        )
        .join("") +
      btn("savepack:" + w.id, ic("bookmark", 16) + "В мои сборки", "soft wide")
    );
  if (slot === 2)
    return (
      pair("В игре", w.ids.length + " / " + w.max) +
      w.ids
        .map(
          (i) =>
            `<div class="pair">${btn(i ? "user:" + i : "profile", ava(i, 30, true) + person(i), "")}<small>${i === w.host ? "Хост" : users[i].friend ? "Друг" : i === 0 ? "Это вы" : "Участник"}</small></div>`,
        )
        .join("")
    );
  return (
    pair("Хост", person(w.host)) +
    pair("Режим", esc(w.kind)) +
    pair("Сборка", w.pack + " · " + mods(w)) +
    pair(
      "Видимость",
      isMine(w)
        ? btn(
            "privacy:" + w.id,
            ic(accessI[w.priv], 15) + access[w.priv] + ic("chevron-down", 14),
            "soft small",
          )
        : access[w.priv],
    ) +
    (w.active
      ? pair("Игроки", stack(w.ids, 23) + " " + w.ids.length + " / " + w.max) +
        pair("Задержка", ic("signal", 16) + " " + w.ms + " мс")
      : "") +
    (isMine(w)
      ? pair(
          "Сохранения",
          btn("history:" + w.id, ic("history", 15) + "Версии мира" + ic("chevron-right", 14), "quiet"),
        )
      : "")
  );
}
function privacyChoices(val, op) {
  const hints = [
    "Виден всем. Вход после вашего одобрения.",
    "Сервер видят и открывают друзья.",
    "Только для приглашённых игроков.",
  ];
  return access
    .map((s, i) =>
      btn(
        op + ":" + i,
        ic(accessI[i], 19) +
          `<span class="twoline grow"><b>${s}</b><small>${hints[i]}</small></span>` +
          ic(i === val ? "circle-check" : "circle-dashed", 19),
        "choice " + (val === i ? "picked" : ""),
      ),
    )
    .join("");
}
function showWorld(id, part = 0) {
  viewed = id;
  slot = part;
  dialog("world", worldView(id));
}
function inviteDialog(id) {
  viewed = id;
  dialog(
    "invite",
    heading("Пригласить друзей", title(id) + " · " + access[worlds[id].priv]) +
      users
        .filter((u) => u.friend)
        .map(
          (u) =>
            `<div class="pair">${btn("user:" + u.id, ava(u.id, 32, true) + person(u.id), "")}${btn("send:" + u.id, sent.has(id + "-" + u.id) ? ic("check", 15) + "Отправлено" : ic("send", 15) + "Пригласить", sent.has(id + "-" + u.id) ? "quiet" : "soft small")}</div>`,
        )
        .join(""),
  );
}
function peopleDialog(i) {
  const u = users[i];
  if (i === 0) return profileDialog();
  dialog(
    "user",
    heading("Профиль") +
      `<div class="person-detail">${ava(i, 72, true)}<h2>${person(i)}</h2><small>${prof(i)} · ${statusText(u)}</small></div><div class="buttons">${u.friend ? btn("chat:" + i, ic("message-circle", 17) + "Написать", "primary") + btn("sendinvite:" + i, ic("gamepad-2", 17) + "Позвать в игру", "soft") : btn("add:" + i, requests.has(i) ? "Заявка отправлена" : "Добавить в друзья", "primary")}</div>` +
      (u.game >= 0 && worlds[u.game].active ? rowWorld(worlds[u.game]) : ""),
  );
}
function profileDialog() {
  dialog(
    "profile",
    heading("Мой профиль") +
      `<div class="faces">${[0, 1, 2, 3, 4, 5, 6, 7].map((i) => btn("skin:" + i, face(i, 38), "skin " + (i === avatar ? "picked" : ""), "Аватар " + (i + 1))).join("")}</div>
 <label class="caption">Ник<input id="nickname" value="${person(0)}" maxlength="24"></label><label class="caption">Имя в приветствии<input id="display" value="${esc(display)}" maxlength="16"></label><label class="caption">О себе<input id="bio" value="${esc(users[0].bio || "Строю дом у озера")}" maxlength="80"></label><div class="buttons end">${btn("settings", "Настройки", "quiet")}${btn("saveprofile", "Сохранить", "primary")}</div>`,
  );
}
function preferences() {
  const dark = document.documentElement.classList.contains("dark");
  dialog(
    "settings",
    heading("Настройки") +
      `<div class="pair">${ava(0, 40, true)}<b class="grow">${person(0)}</b>${btn("profile", "Мой профиль", "soft small")}</div>
 <div class="pair"><span>Оформление</span>${switcher([ic("sun", 16) + "Светлое", ic("moon", 16) + "Тёмное"], +dark, "theme")}</div>
 <div class="pair"><span>Google Drive</span>${btn("drive", synced ? "Демо подключено" : "Войти через Google", "soft small")}</div><div class="pair"><span>Сеть Tox</span><b><i class="live"></i> В сети</b></div>
 <p class="copy">Демонстрационный режим. Данные вымышлены. Выбранный фон сохраняется в этом браузере.</p>`,
  );
}
function find(people = false) {
  dialog(
    people ? "people" : "find",
    `<div class="line">${search(people ? "Найти игрока по нику" : "Найти мир, игрока или раздел…", "", "query")}${btn("close", "Esc", "quiet")}</div><div class="hits"></div><footer>↑ ↓ &nbsp; Выбрать <span>↵ &nbsp; Открыть</span><span>Esc &nbsp; Закрыть</span></footer>`,
  );
  fillHits("");
}
function fillHits(q) {
  let items = "",
    p = modal === "people";
  const result = (op, i, t, kind) =>
    btn(
      op,
      i + `<span class="grow">${t}</span><small>${kind}</small>` + ic("corner-down-left", 14),
      "hit",
    );
  if (!p && !q) items += result("new", ic("plus", 20), "Создать сервер", "Действие");
  if (!p)
    items += worlds
      .filter((w) => filterBy(w.name, q))
      .slice(0, q ? 8 : 3)
      .map((w) => result("world:" + w.id, art(w, "mini"), title(w.id), "Мир"))
      .join("");
  items += users
    .slice(1)
    .filter((u) => filterBy(u.name + prof(u.id), q))
    .slice(0, q || p ? 12 : 2)
    .map((u) =>
      result(
        "user:" + u.id,
        ava(u.id, 25),
        person(u.id) + " <small>" + prof(u.id) + "</small>",
        u.friend ? "Друг" : statusText(u),
      ),
    )
    .join("");
  if (!p)
    items += groups
      .filter((g) => filterBy(g[2], q))
      .map((g) => result("page:" + g[0], ic(g[1], 19), g[2], "Раздел"))
      .join("");
  $(".hits").innerHTML = items || empty("Ничего не найдено");
  $(".hit")?.classList.add("selected");
}
function wizard(step = 0) {
  const d = creation;
  d.step = step;
  let content = "";
  if (step === 0) {
    content = `<div class="options">${["Новый мир", "Из сессии", "Мои миры"].map((s, i) => btn("source:" + i, ic(["sprout", "radio", "box"][i], 21) + s, "choice " + (d.mode === i ? "picked" : ""))).join("")}</div>`;
    if (d.mode !== 0)
      content += `<div class="source-list">${worlds
        .filter((w) => (d.mode === 1 ? w.active : owned.includes(w.id)))
        .map((w) =>
          btn(
            "pick:" + w.id,
            art(w, "mini") +
              title(w.id) +
              '<span class="grow"></span>' +
              ic(d.source === w.id ? "circle-check" : "circle-dashed", 17),
            "hit " + (d.source === w.id ? "selected" : ""),
          ),
        )
        .join(
          "",
        )}</div><small>${d.source != null && !owned.includes(d.source) ? "Можно повторить настройки сборки. Для копии мира нужно разрешение автора." : "Создаётся отдельная копия. Исходный мир сохранится."}</small>`;
    content += `<label class="caption">Название сервера<input id="newname" placeholder="Например, Зелёный берег" maxlength="26" value="${esc(d.name)}"></label><label class="caption">Описание<input id="newdesc" maxlength="110" placeholder="Чем займёмся в этом мире?" value="${esc(d.desc)}"></label>`;
  } else if (step === 1) {
    content = `<div class="covers">${worlds
      .slice(0, 7)
      .map((w) =>
        btn(
          "art:" + w.id,
          art(w, "sample") + (d.art === w.id ? ic("circle-check", 20) : ""),
          "swatch " + (d.art === w.id ? "picked" : ""),
          w.name,
        ),
      )
      .join("")}</div><label class="caption">Сборка<select id="pack">${worlds
      .slice(0, 7)
      .map(
        (w) =>
          `<option value="${w.id}" ${d.pack === w.id ? "selected" : ""}>${esc(w.kind)} · Forge 1.20.1 · ${mods(w)}</option>`,
      )
      .join("")}</select></label>
 <div class="pair"><span>Количество мест</span>${ib("less", "minus", "Меньше", "soft")}<b>${d.max}</b>${ib("more", "plus", "Больше", "soft")}</div>`;
  } else
    content = `<div class="line recap">${art(d, "thumb")}<span class="twoline"><b>${esc(d.name)}</b><small>${worlds[d.pack].pack} · ${mods(worlds[d.pack])} · ${d.max} мест</small></span></div>${privacyChoices(d.priv, "choice")}<div class="pair"><span>Сохранение</span><b>${synced ? "Google Drive · демо" : "На этом компьютере"}</b></div>`;
  dialog(
    "create",
    heading(["Создать сервер", "Обложка и сборка", "Настройки доступа"][step]) +
      `<div class="steps">${[0, 1, 2].map((n) => `<i class="${n <= step ? "done" : ""}"></i>`).join("")}</div><div class="step">${content}</div><div class="buttons end"><small>Шаг ${step + 1} из 3</small><span class="grow"></span>${step ? btn("back", "Назад", "quiet") : ""}${btn("next", step === 2 ? play + "Создать и запустить" : "Далее" + ic("arrow-right", 16), "primary")}</div>`,
    true,
  );
}

function go(next, keep = false) {
  const current = $(".nav.active")?.getBoundingClientRect();
  closeModal();
  page = next;
  tab = 0;
  filter = "";
  if (!keep) document.body.classList.remove("show-nav", "show-friends");
  if (next === "messages") newmsg.delete(chat);
  render();
  scrollThread();
  const target = $(".nav.active");
  if (current && target && !reduce() && innerWidth > 930) {
    const delta = current.y - target.getBoundingClientRect().y;
    if (delta)
      target.animate([{ transform: "translateY(" + delta + "px)" }, { transform: "translateY(0px)" }], {
        duration: 320,
        easing: "cubic-bezier(.23,.82,.22,1)",
        pseudoElement: "::before",
      });
  }
}
function scrollThread() {
  const m = $(".messages");
  if (m) m.scrollTop = m.scrollHeight;
}
function update() {
  rail();
  friends();
  if (page === "home") $("#page").innerHTML = dashboard();
  else if ($("#results")) $("#results").innerHTML = results();
  else $("#page").innerHTML = section();
}
function addSession(id) {
  const w = worlds[id];
  if (playing >= 0 && playing !== id) worlds[playing].ids = worlds[playing].ids.filter((x) => x !== 0);
  playing = id;
  home = id;
  w.active = true;
  joined.add(id);
  if (!w.ids.includes(0)) w.ids.push(0);
  sessions = [id, ...sessions.filter((i) => i !== id)];
  users[0].game = id;
}
function startSession(id) {
  addSession(id);
  go("home");
  toast("Демо · вы в игре «" + worlds[id].name + "»");
}
function act(action, el) {
  const [op, n] = action.split(":"),
    i = Number(n),
    w = worlds[i],
    u = users[i],
    d = creation;
  if (op === "page") go(n);
  if (op === "nav" || op === "pals") {
    const left = op === "nav",
      mobile = matchMedia(left ? "(max-width: 930px)" : "(max-width: 1170px)").matches;
    const cl = mobile ? (left ? "show-nav" : "show-friends") : left ? "compact" : "no-friends";
    document.body.classList.toggle(cl);
  }
  if (op === "close") closeModal();
  if (op === "find" || op === "addfriends") find(op === "addfriends");
  if (op === "profile") profileDialog();
  if (op === "user") peopleDialog(i);
  if (op === "settings") preferences();
  if (op === "skin") {
    $("#overlay .picked")?.classList.remove("picked");
    el.classList.add("picked");
  }
  if (op === "saveprofile") {
    if (!$("#nickname").value.trim() || !$("#display").value.trim())
      return toast("Заполните ник и имя");
    avatar = +$(".skin.picked").dataset.a.split(":")[1];
    users[0].name = $("#nickname").value.trim();
    display = $("#display").value.trim();
    users[0].bio = $("#bio").value;
    closeModal();
    update();
    toast("Профиль обновлён");
  }
  if (op === "theme") {
    const change = () => {
      document.documentElement.classList.toggle("dark", !!i);
      let sw = el.parentElement;
      sw.style.setProperty("--at", i);
      [...sw.children].forEach((b, j) => b.classList.toggle("chosen", j === i));
    };
    if (
      document.startViewTransition &&
      !reduce() &&
      !!i !== document.documentElement.classList.contains("dark")
    ) {
      let r = el.getBoundingClientRect(),
        at = r.x + r.width / 2 + "px " + (r.y + r.height / 2) + "px";
      const vt = document.startViewTransition(change);
      vt.ready
        .then(() =>
          document.documentElement.animate(
            [{ clipPath: "circle(0% at " + at + ")" }, { clipPath: "circle(150% at " + at + ")" }],
            {
              pseudoElement: "::view-transition-new(root)",
              duration: 580,
              easing: "cubic-bezier(.35,.03,.13,1)",
            },
          ),
        )
        .catch(() => {});
    } else change();
  }
  if (op === "drive")
    dialog(
      "drive",
      heading(
        "Google Drive",
        "Демонстрация подключения. Прототип не запрашивает пароль, не открывает Google и не отправляет файлы.",
      ) +
        `<div class="buttons end">${btn("settings", "Назад", "quiet")}${btn("simulate", synced ? "Отключить демо" : "Показать подключение", "primary")}</div>`,
    );
  if (op === "simulate") {
    synced = !synced;
    preferences();
  }
  if (op === "world") showWorld(i, page === "packs" ? 1 : 0);
  if (op === "detail") {
    slot = i;
    el.parentElement.style.setProperty("--at", i);
    [...el.parentElement.children].forEach((b, j) => b.classList.toggle("chosen", j === i));
    $(".detail-body").innerHTML = detail(worlds[viewed]);
    transition($(".detail-body"));
  }
  if (op === "history")
    dialog(
      "history",
      heading("Версии мира", title(i)) +
        [
          ["Сегодня, 18:47", "42 · Полный снимок"],
          ["Вчера, 21:28", "41 · Патч"],
          ["Пятница, 19:18", "40 · Полный снимок"],
        ]
          .map(([time, v]) => pair(time, v))
          .join("") +
        btn("world:" + i, "Вернуться к миру", "soft wide"),
    );
  if (op === "savepack") {
    if (!owned.includes(i) && !worlds[i].packSaved) {
      worlds[i].packSaved = true;
    }
    closeModal();
    toast("Сборка добавлена в «Мои»");
  }
  if (op === "fav") {
    w.fav = !w.fav;
    update();
    if (modal === "world") el.classList.toggle("gold", w.fav);
    toast(w.fav ? "Мир в избранном" : "Мир убран из избранного");
  }
  if (op === "tab") {
    tab = i;
    el.parentElement.style.setProperty("--at", i);
    [...el.parentElement.children].forEach((b, j) => b.classList.toggle("chosen", j === i));
    $("#results").innerHTML = results();
    transition($("#results"));
  }
  if (op === "layout") {
    layout = layout === "grid" ? "list" : "grid";
    render(false);
  }
  if (op === "join") startSession(i);
  if (op === "leave" || op === "stop") {
    if (op === "stop") {
      w.active = false;
      w.ids = [];
      sessions = sessions.filter((j) => j !== i);
    } else w.ids = w.ids.filter((j) => j !== 0);
    if (playing === i) playing = users[0].game = -1;
    closeModal();
    update();
    toast(op === "stop" ? "Сессия завершена · мир сохранён" : "Вы вышли из игры");
  }
  if (op === "request") {
    if (!requestsGame.has(i)) {
      requestsGame.add(i);
      inbox.unshift("Запрос на вход в «" + w.name + "» отправлен");
      update();
      toast("Запрос отправлен хосту");
    }
    showWorld(i);
  }
  if (op === "invite") inviteDialog(i);
  if (op === "sendinvite") {
    dialog(
      "select",
      heading("Пригласить в игру", person(i)) +
        worlds
          .filter((v) => v.active && (joined.has(v.id) || isMine(v)))
          .map((v) =>
            btn(
              "sendspecific:" + v.id + ":" + i,
              art(v, "thumb") + title(v.id) + '<span class="grow"></span>' + ic("send", 16),
              "hit",
            ),
          )
          .join("") || empty("Нет активных сессий"),
    );
  }
  if (op === "send" || op === "sendspecific") {
    const friend = op === "send" ? i : +action.split(":")[2],
      id = op === "send" ? viewed : i;
    if (sent.has(id + "-" + friend)) return toast("Приглашение уже отправлено");
    sent.add(id + "-" + friend);
    (chats[friend] ??= []).push([0, "Приглашаю в «" + worlds[id].name + "»"]);
    if (op === "send") inviteDialog(id);
    else closeModal();
    update();
    scrollThread();
    toast("Приглашение для " + users[friend].name + " отправлено");
  }
  if (op === "privacy") {
    viewed = i;
    dialog("privacy", heading("Видимость сервера", title(i)) + privacyChoices(w.priv, "priv"));
  }
  if (op === "priv") {
    worlds[viewed].priv = i;
    update();
    showWorld(viewed);
    toast("Видимость изменена");
  }
  if (op === "accept") {
    invite = false;
    startSession(1);
  }
  if (op === "dismiss") {
    invite = false;
    update();
    toast("Приглашение отклонено");
  }
  if (op === "chat") {
    chat = i;
    go("messages");
    $("#msg")?.focus();
  }
  if (op === "add") {
    if (i === 8 && pending) return act("confirm");
    if (requests.has(i)) return toast("Заявка уже отправлена");
    requests.add(i);
    closeModal();
    update();
    toast("Заявка в друзья отправлена");
  }
  if (op === "confirm" || op === "decline") {
    pending = false;
    users[8].friend = op === "confirm";
    closeModal();
    update();
    toast(op === "confirm" ? "Rin теперь в друзьях" : "Заявка отклонена");
  }
  if (op === "new" || op === "clone") {
    creation = {
      name: w ? w.name + " 2" : "",
      desc: w?.desc || "",
      art: w?.art ?? 0,
      max: w?.max ?? 10,
      mode: w ? 1 : 0,
      source: w?.id ?? null,
      pack: w?.id ?? 0,
      priv: 1,
    };
    wizard();
  }
  if (op === "source") {
    d.mode = i;
    d.source = null;
    wizard();
  }
  if (op === "pick") {
    Object.assign(d, { name: w.name + " 2", desc: w.desc, source: i, pack: i, art: w.art, max: w.max });
    wizard();
  }
  if (op === "art") {
    d.art = i;
    wizard(1);
  }
  if (op === "choice") {
    d.priv = i;
    wizard(2);
  }
  if (op === "more" || op === "less") {
    d.max = Math.min(32, Math.max(2, d.max + (op === "more" ? 1 : -1)));
    wizard(1);
  }
  if (op === "back") wizard(d.step - 1);
  if (op === "next") {
    if (d.mode !== 0 && d.source == null) return toast("Выберите источник мира");
    if (!d.name.trim()) {
      toast("Введите название сервера");
      $("#newname").focus();
      return;
    }
    if (d.step < 2) return wizard(d.step + 1);
    const id = worlds.length,
      pack = worlds[d.pack],
      server = make(
        id,
        d.name.trim(),
        d.art,
        pack.kind,
        pack.mods,
        0,
        [0],
        d.max,
        14,
        d.desc || "Новый мир для совместной игры.",
        d.priv,
      );
    worlds.push(server);
    owned.push(id);
    startSession(id);
    showWorld(id);
  }
}
document.addEventListener("click", (ev) => {
  const el = ev.target.closest("[data-a]");
  if (el) {
    act(el.dataset.a, el);
    return;
  }
  if (ev.target === $("#shade")) {
    closeModal();
    document.body.classList.remove("show-nav", "show-friends");
  }
});
document.addEventListener("input", (e) => {
  const t = e.target,
    v = t.value;
  if (t.id === "filter") {
    filter = v;
    $("#results").innerHTML = results();
  }
  if (t.id === "query") fillHits(v);
  if (t.id === "newname") creation.name = v;
  if (t.id === "newdesc") creation.desc = v;
  if (t.id === "pack") creation.pack = +v;
});
document.addEventListener("submit", (e) => {
  e.preventDefault();
  if (e.target.id !== "say") return;
  const t = $("#msg").value.trim();
  if (!t) return;
  (chats[chat] ??= []).push([0, t]);
  $(".messages").innerHTML = chatBubbles();
  scrollThread();
  transition($(".messages").lastChild);
  $("#msg").value = "";
  const preview = $(".thread.selected small");
  if (preview) preview.textContent = t;
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    closeModal();
    document.body.classList.remove("show-nav", "show-friends");
    return;
  }
  if ((e.ctrlKey || e.metaKey) && e.code === "KeyK") {
    e.preventDefault();
    find();
    return;
  }
  if (modal && e.key === "Tab") {
    const options = $$("#overlay button:not(:disabled),#overlay input,#overlay select");
    if (e.shiftKey && document.activeElement === options[0]) {
      e.preventDefault();
      options.at(-1)?.focus();
    } else if (!e.shiftKey && document.activeElement === options.at(-1)) {
      e.preventDefault();
      options[0]?.focus();
    }
  }
  if (e.target.id === "query") {
    let hits = $$(".hits .hit"),
      at = hits.indexOf($(".hit.selected"));
    if (!hits.length) return;
    if (e.key === "Enter") {
      e.preventDefault();
      hits[at]?.click();
    }
    if (["ArrowUp", "ArrowDown"].includes(e.key)) {
      e.preventDefault();
      hits[at]?.classList.remove("selected");
      at = (at + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length;
      hits[at].classList.add("selected");
      hits[at].scrollIntoView({ block: "nearest" });
    }
  }
});

render();
