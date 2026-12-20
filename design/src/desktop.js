// The desktop receives real data only. The standalone design demo has its own entry point.
let bridge,
  state,
  page,
  modal = "",
  lastFocus,
  noticeTimer,
  tab = 0,
  filter = "",
  chat = "",
  sheet = "",
  slot = 0,
  avatar = 0,
  cover = 0,
  source = "",
  grid = true;
const send = (op, data = {}) => bridge.command(JSON.stringify({ op, ...data }));
// Keep a long selected name separate from the arrow so only the text is truncated.
const selectLabel = '<button type="button"><selectedcontent></selectedcontent></button>';
const vis = { hidden: "Скрыт", invite: "По приглашению", friends: "Только друзья", public: "Открытый" };
const statuses = {
  pending: "Ожидает ответа",
  queue: "В очереди",
  delivered: "Доставлено",
  accepted: "Принято",
  denied: "Отклонено",
  expired: "Срок истёк",
  closed: "Игра закрыта",
  received: "Получено",
};
const when = (t) =>
  new Date(t * 1000).toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
const matches = (s, q = filter) =>
  s.normalize("NFKC").toLowerCase().includes(q.trim().normalize("NFKC").toLowerCase());
const user = (k) => state.people[k],
  person = (k) => esc(user(k)?.name || "Игрок"),
  ava = (k, n = 34, status = false) =>
    face(parseInt(k.slice(0, 4), 16) % 8, n, status ? (user(k)?.online ? "online" : "offline") : "");
const people = () =>
  Object.keys(state.people).sort(
    (a, b) =>
      Number(user(b).online) - Number(user(a).online) || user(a).name.localeCompare(user(b).name, "ru"),
  );
const friends = () => people().filter((k) => user(k).friend);
const net = () =>
  state.network || state.coverage.length
    ? "В сети"
    : state.retrying
      ? "Повторяем подключение…"
      : state.automatic
        ? "Подключение…"
        : "Отключено";
const live = () =>
  state.stopping
    ? "Сохранение…"
    : state.ready
      ? "Сервер работает"
      : state.running
        ? "Запуск сервера…"
        : state.failed
          ? "Ошибка запуска"
          : "На этом ПК";
const local = () => state.worlds.find((w) => w.id === state.active);
const remote = () =>
  Object.entries(state.servers).map(([id, c]) => ({
    id,
    remote: true,
    game: c.id,
    version: c.version,
    title: c.title,
    pack: c.pack,
    online: c.online,
    max: c.limit,
    art: 0,
  }));
const all = () => [...state.worlds, ...remote()];
const world = (id) => all().find((w) => w.id === id);
const active = (w) => w.remote || (w.id === state.active && state.running);
const sessions = () => all().filter((w) => active(w));
const summary = (w) =>
  w.remote
    ? esc(w.version) + " " + dot + " " + esc(w.pack)
    : esc(w.runtimeLabel) + " " + dot + " " + plural(w.mods.length, "мод", "мода", "модов");
const fav = (w) => state.prefs.favorites.includes(w.id);
const star = (w, cls = "ghost") =>
  w.id === "cloud"
    ? ""
    : ib(
        "fav:" + w.id,
        "star",
        fav(w) ? "Убрать из избранного" : "В избранное",
        cls + (fav(w) ? " marked" : ""),
      );
const unread = (k) => {
  const e = state.events.find((e) => e.peer === k && e.kind === "chat" && !e.sent);
  return e && state.prefs.read[k] !== e.id ? e : null;
};
const invites = () =>
  state.events.filter(
    (e) =>
      e.kind === "invite" &&
      !e.sent &&
      e.state === "received" &&
      state.prefs.read["invite" + e.id] !== e.id &&
      state.servers[e.peer]?.id === e.game,
  );
const requests = () => state.events.filter((e) => e.kind !== "chat" && e.kind !== "invite");
const pending = () => requests().filter((e) => e.state === "pending" && !e.sent);
const emptyBlock = (icon, title, sub, action = "") =>
  `<div class="blank entry">${ic(icon, 22)}<div class="grow"><b>${title}</b><small>${sub}</small></div>${action}</div>`;
const networkHint = () =>
  state.error
    ? esc(state.error)
    : !state.automatic && !state.service
      ? "Автоподключение выключено в настройках."
      : state.retrying
        ? "Пробуем восстановить соединение автоматически."
        : !state.coverage.length
          ? "Ищем игроков. Список обновится автоматически."
          : "Доступны участники общих групп и недавние встречи.";
const connectBlock = () =>
  emptyBlock("globe", state.coverage.length ? "Пока нет открытых игр" : net(), networkHint());
function rail() {
  const counters = {
    sessions: sessions().length,
    messages: friends().filter(unread).length,
    alerts: pending().length + invites().length + pendingBundles().length,
  };
  const nav = ([p, k, t]) =>
    btn(
      "page:" + p,
      ic(k) + `<span>${t}</span>` + count(counters[p]),
      "nav " + (p === page ? "active" : ""),
      t,
    );
  const f = all().filter(fav);
  const approved = state.events.filter(e => e.approved);
  const room = state.callOpen ? "voice" : state.game ? "voice:" + state.key :
    approved.length === 1 ? "voice:" + approved[0].peer + ":" + approved[0].id : "";
  const voiceLabel = state.sharing ? "Идёт показ экрана" : state.micOn ? "Микрофон включён" : "Голосовая комната";
  $("#rail").innerHTML =
    `<div class="brand">${btn("page:home", logo + "<b>F.K.A.E</b>", "wordmark", "На главную")}${ib("nav", "panel-left", "Свернуть меню")}</div>
${btn("find", ic("search", 17) + "<span>Поиск</span><kbd>Ctrl K</kbd>", "nav find", "Быстрый поиск")}
<nav><div class="nav-group">${groups.slice(0, 5).map(nav).join("")}</div><div class="rail-title">Общение</div>${groups.slice(5).map(nav).join("")}
${room ? btn(room, ic(state.sharing ? "monitor-play" : "audio-lines") + "<span>" + voiceLabel + "</span>", "nav " + (state.callOpen ? "active" : ""), voiceLabel) : ""}
${f.length ? '<div class="rail-title">Избранное</div>' + f.map((w) => btn("world:" + w.id, desktopArt(w, "mini") + `<span>${esc(w.title)}</span>`, "nav fav", w.title)).join("") : ""}</nav>
<div class="foot">${btn("manage:0", ic("sliders-horizontal") + "<span>Управление</span>", "nav " + (page === "manage" ? "active" : ""), "Управление сервером")}${btn("settings", ic("settings") + "<span>Настройки</span>", "nav", "Настройки")}${btn("profile", myFace(state.prefs.avatar, 33, state.network ? "online" : "offline") + `<span class="twoline"><b>${esc(state.prefs.nick || "Мой профиль")}</b><small>${net()}</small></span>` + ic("chevrons-up-down", 16), "me", "Мой профиль")}</div>`;
}
function personRow(k, big = false) {
  const u = user(k),
    sent = requests().some(
      (e) => e.kind === "friend" && e.peer === k && e.sent && ["queue", "delivered"].includes(e.state),
    ),
    incoming = pending().some((e) => e.kind === "friend" && e.peer === k);
  let action = u.friend
    ? big
      ? btn("chat:" + k, "Написать", "soft small")
      : ib("chat:" + k, "message-circle", "Написать", "ghost dm", 16)
    : btn(
        sent || incoming ? "page:alerts" : "friend:" + k,
        incoming ? "Ответить" : sent ? "Отправлено" : "Добавить",
        "soft small",
      );
  return `<div class="userline ${big ? "big" : ""}">${btn("user:" + k, ava(k, big ? 40 : 34, true) + `<span class="twoline"><b>${person(k)} ${big ? "<small>#" + esc(u.tag) + "</small>" : ""}</b><small>${esc(state.servers[k]?.title) || (u.online ? "В сети" : "Не в сети")}</small></span>`, "who")}${unread(k) ? count(1) : ""}${action}</div>`;
}
function invitation(e) {
  return `<section class="invite"><div class="inhead">${ic("mail", 15)}Приглашение<span class="grow"></span>${ib("dismiss:" + e.peer + ":" + e.id, "x", "Скрыть приглашение", "ghost", 15)}</div><p><strong>${person(e.peer)}</strong> зовёт в игру</p><b>${esc(e.title)}</b>${btn("acceptInvite:" + e.peer + ":" + e.id, play + "Принять", "small green")}<div class="isle"></div></section>`;
}
function sidebar() {
  const f = friends(),
    on = f.filter((k) => user(k).online),
    off = f.filter((k) => !user(k).online);
  const list = (title, keys) =>
    `<div class="rail-title">${title} · ${keys.length}</div>${keys.map((k) => personRow(k)).join("")}`;
  $("#friends").innerHTML =
    `<div class="friendTop"><h2>Друзья</h2>${count(f.length)}<span class="grow"></span>${ib("addfriends", "user-round-plus", "Поиск друзей")}${ib("pals", "panel-right-close", "Свернуть друзей")}</div><div class="f-scroll">${invites().slice(0, 2).map(invitation).join("")}
${f.length ? list("В сети", on) + list("Не в сети", off) : `<div class="buddy"><span class="stack">${face(1, 38)}${face(4, 38)}${face(2, 38)}</span><b>Играйте вместе</b><p>${state.coverage.length ? "Найдите друзей по нику и пригласите их в свой мир." : networkHint()}</p>${btn("addfriends", ic("user-round-plus", 15) + "Найти друзей", "soft small")}</div>`}</div>
<div class="connection"><i class="live ${state.network ? "" : "muted-dot"}"></i>${net()}<span class="grow"></span>${ic("signal", 16)}</div>`;
}
const hostLabel = (w) => w.remote
  ? `<small class="host-name" title="${person(w.id)} #${user(w.id).tag}">Хост · <bdi>${person(w.id)}</bdi></small>`
  : "";
const row = (w) =>
  `<div class="session entry">${btn("world:" + w.id, desktopArt(w, "thumb") + `<span class="twoline"><b>${esc(w.title)}</b>${hostLabel(w)}<small>${summary(w)}</small></span>`, "session-main")}<span class="ping">${active(w) ? '<i class="live"></i>' : ic("hard-drive", 16)}${w.remote ? w.online + " / " + w.max : active(w) ? live() : "На ПК"}</span>${btn("world:" + w.id, "Открыть", "soft small")}</div>`;
const card = (w) =>
  `<article class="card entry">${btn("world:" + w.id, desktopArt(w, "cover") + `<span class="people-count">${active(w) ? '<i class="live"></i>' : ""}${w.remote ? w.online + " / " + w.max : active(w) ? live() : "На ПК"}</span><span class="card-title">${esc(w.title)}</span>${hostLabel(w)}<small>${summary(w)}</small>`, "cardbody")}${star(w, "star")}</article>`;
const listing = (list, cards = false) =>
  `<div class="${cards ? "cards" : "entries"}">${list.map(cards ? card : row).join("")}</div>`;
function dashboard() {
  const w = local(),
    running = state.running;
  return (
    head(
      `Привет${state.prefs.display || state.prefs.nick ? ", " + esc(state.prefs.display || state.prefs.nick) : ""}! ${sun}`,
      createBtn(),
    ) +
    `<section class="hero entry">${desktopArt(w, "backdrop")}<div class="haze"></div>
<div class="motes" aria-hidden="true">${Array.from({ length: 13 }, (_, i) => `<i style="--i:${i};left:${38 + ((i * 19) % 61)}%;top:${96 - ((i * 11) % 38)}%"></i>`).join("")}</div>
<div class="hero-content"><span class="game-tip">${running ? '<i class="live"></i>' : ic("history", 16)}${live()}${state.ready ? " · " + vis[state.audience || "hidden"] : ""}</span>
<h2>${esc(w.title)}</h2><p>${summary(w)}</p><div class="act">${btn((running ? "world:" : "launch:") + w.id, (running ? ic("sliders-horizontal", 16) : play) + (running ? "Управлять" : w.saved ? "Продолжить" : "Запустить"), "white")}${ib("invite", "user-round-plus", "Пригласить друга", "glass", 18)}${ib("world:" + w.id, "ellipsis", "О мире", "glass", 18)}</div></div>${btn("background:" + w.id, ic("pencil", 14) + "Сменить фон", "glass change-cover")}${star(w, "glass hero-star")}</section>
<div class="home-library">${state.busy ? emptyBlock("loader-circle", esc(state.busy), "Дождитесь завершения операции.") : ""}
${sessions().length ? subtitle("Активные сессии", count(sessions().length), "page:sessions", "Все сессии") + listing(sessions().slice(0, 3)) : subtitle("Мои миры", count(state.worlds.length), "page:worlds", "Все миры") + listing(state.worlds.slice(0, 3))}
${subtitle("Открытые серверы", "", "page:servers", "Все серверы")}${remote().length ? listing(remote().slice(0, 3), true) : connectBlock()}</div>`
  );
}

function alerts() {
  const events = [...requests(), ...state.events.filter((e) => e.kind === "invite" && e.sent)];
  const html = events
    .sort((a, b) => Number(b.state === "pending") - Number(a.state === "pending"))
    .map((e) => {
      const suffix = ":" + e.peer + ":" + e.id;
      const action =
        e.state === "pending" && !e.sent
          ? btn("deny" + suffix, "Отклонить", "quiet") + btn("yes" + suffix, "Принять", "primary small")
          : e.approved
            ? btn("copy" + suffix, ic("copy", 15) + "Адрес", "soft small") +
              ib("voice" + suffix, "audio-lines", "Голос и показ экрана") +
              btn("joinPlay" + suffix, "Войти в игру", "primary small")
            : "";
      const what =
        e.kind === "friend"
          ? "Заявка в друзья"
          : e.kind === "join"
            ? "Вход · " + esc(e.nick)
            : "Приглашение · " + esc(e.title);
      return `<div class="entry alertrow">${ava(e.peer, 38)}<div class="grow"><b>${person(e.peer)}</b> · ${what}<small>${e.sent ? "Исходящее" : "Входящее"} · ${statuses[e.state] || ""} · ${when(e.created)}</small></div>${action}</div>`;
    })
    .join("");
  return (
    bundleRows() + invites().map(invitation).join("") + html ||
    emptyBlock("bell", "Уведомлений пока нет", "Здесь появятся приглашения, заявки и решения хостов.")
  );
}
function conversation() {
  const f = friends();
  if (!f.length)
    return emptyBlock(
      "messages-square",
      "Личные сообщения",
      "Добавьте друга, чтобы начать диалог.",
      btn("addfriends", "Найти друзей", "soft small"),
    );
  if (!f.includes(chat)) chat = f[0];
  const msgs = state.events.filter((e) => e.kind === "chat"),
    thread = msgs.filter((e) => e.peer === chat).reverse();
  return `<div class="messenger"><div class="threads">${f.map((k) => btn("chat:" + k, ava(k, 32, true) + `<span class="twoline"><b>${person(k)}</b><small>${esc(msgs.find((e) => e.peer === k)?.text || "Новый диалог")}</small></span>` + count(unread(k) ? 1 : 0), "who thread " + (chat === k ? "selected" : ""))).join("")}</div>
<div class="thread-main"><div class="line thread-head">${btn("user:" + chat, ava(chat, 33, true) + `<span class="twoline"><b>${person(chat)}</b><small>${user(chat).online ? "В сети" : "Не в сети"}</small></span>`, "who")}${ib("invite:" + chat, "gamepad-2", "Пригласить в игру", "soft")}</div>
<div class="messages">${thread.map((e) => `<div class="bubble ${e.sent ? "mine" : ""}">${esc(e.text)}<small>${when(e.created)}${e.sent ? " · " + statuses[e.state] : ""}</small></div>`).join("") || "<center>Напишите первое сообщение</center>"}</div>
<form id="say" class="field"><input aria-label="Сообщение" id="msg" placeholder="Написать сообщение…" maxlength="240" autocomplete="off"><button type="submit" class="primary ico" aria-label="Отправить">${ic("arrow-up")}</button></form></div></div>`;
}
function results() {
  if (page === "packs" && tab === 0) return packRows();
  if (page === "friends") {
    const list = people().filter(
      (k) => (tab === 1 || user(k).friend) && matches(user(k).name + " " + user(k).tag),
    );
    return (
      list.map((k) => personRow(k, true)).join("") ||
      emptyBlock("users-round", filter ? "Нет совпадений" : "Здесь появятся игроки", networkHint())
    );
  }
  let list = page === "servers" ? remote() : page === "sessions" ? sessions() : state.worlds;
  list = list.filter(
    (w) =>
      matches(
        w.title +
          " " +
          (w.remote
            ? user(w.id).name + " " + w.pack + " " + user(w.id).tag
            : (w.pack || "") + " " + w.mods.join(" ")),
      ) &&
      (page === "packs" || !tab || (w.remote && user(w.id).friend)),
  );
  return list.length
    ? listing(list, grid && ["servers", "worlds"].includes(page))
    : filter || tab
      ? empty("Совпадений нет")
      : page === "servers"
        ? connectBlock()
        : emptyBlock(
            "radio",
            "Активных сессий нет",
            "Запустите свой мир или найдите доступную игру.",
            btn("page:servers", "Серверы", "soft small"),
          );
}
function section() {
  if (page === "manage") return managePage();
  const title = groups.find((g) => g[0] === page)[2];
  const action = ["worlds", "sessions"].includes(page)
    ? createBtn()
    : page === "friends"
      ? btn("addfriends", ic("user-round-plus", 16) + "Найти друзей", "primary")
      : page === "packs"
        ? btn("addPack", ic("plus", 17) + "Добавить сборку", "primary")
        : "";
  const top = head(title, action);
  if (page === "alerts") return top + alerts();
  if (page === "messages") return top + conversation();
  const tabs =
    page === "packs"
      ? ["Мои сборки", "Моды миров"]
      : page === "friends"
        ? ["Друзья", "Все игроки"]
        : ["servers", "sessions"].includes(page)
          ? ["Все", "Друзья"]
          : [];
  return (
    top +
    (page === "packs"
      ? `<div class="pack-bar">${link("versions", "folder", "Папка versions", esc(state.versions.path))}</div>`
      : "") +
    `<div class="toolbar">${tabs.length ? switcher(tabs, tab) : ""}${search(page === "friends" ? "Найти по нику или метке" : "Поиск по названию или сборке", filter)}${["servers", "worlds"].includes(page) ? ib("layout", grid ? "layout-list" : "layout-grid", "Изменить вид") : ""}</div><div id="results">${results()}</div>`
  );
}
let dismissedStatus = "",
  statusTimer;
function sessionStatus() {
  let box = $("#session-status");
  if (!box) {
    box = document.createElement("section");
    box.id = "session-status";
    box.setAttribute("role", "status");
    $("#stage").prepend(box);
  }
  const c = state.client,
    running = state.running;
  const phase = state.stopping
    ? "stop"
    : !running
      ? state.failed
        ? "failed"
        : ""
      : !state.ready
        ? "loading"
        : c.phase || "ready";
  const key = c.serial + "-" + phase;
  if (!phase || dismissedStatus === key) {
    box.hidden = true;
    return;
  }
  const messages = {
    loading: c.loading,
    stop: "Сохраняем мир и останавливаем сервер",
    failed: "Не удалось запустить сервер",
    waiting: "Проверяем локальное подключение",
    preparing: "Сервер готов. Проверяем сборку",
    launching: "Запускаем Minecraft и подключаемся к серверу",
    joined: "Вы вошли на сервер",
    ready: "Сервер готов к игре",
    error: "Сервер работает. Вход в Minecraft не подтверждён",
  };
  const error = phase === "error" || phase === "failed";
  const done = phase === "ready" || phase === "joined";
  const sub = phase === "error" ? c.error : [local().title, c.detail].filter(Boolean).join(" · ");
  const actions =
    phase === "error"
      ? btn("address:0", ic("copy", 15) + "Адрес", "soft small") + btn("retryGame", "Повторить", "soft small")
      : done
        ? ""
        : btn("manage:4", ic("monitor", 15) + "Консоль", "soft small");
  if (box.dataset.key !== key || box.hidden) {
    clearTimeout(statusTimer);
    box.dataset.key = key;
    if (done)
      statusTimer = setTimeout(() => {
        if (box.dataset.key === key) {
          dismissedStatus = key;
          box.hidden = true;
        }
      }, 6500);
  }
  box.hidden = false;
  box.className = error ? "problem" : done ? "complete" : "pending";
  const content = `${ic(error ? "info" : done ? "check" : "loader-circle", 19)}<div class="grow"><b>${esc(messages[phase])}</b><small>${esc(sub)}</small></div>${actions}${error || done ? ib("dismissStatus", "x", "Скрыть") : ""}`;
  if (box.dataset.content !== content) {
    box.dataset.content = content;
    box.innerHTML = content;
  }
}
let lastPageHTML;
function render(animate = false) {
  const input = document.activeElement,
    focusId = input?.id,
    draft = input?.value,
    start = input?.selectionStart,
    end = input?.selectionEnd;
  const scroll = $("#stage").scrollTop,
    navScroll = $("#rail nav")?.scrollTop || 0,
    friendScroll = $(".f-scroll")?.scrollTop || 0;
  rail();
  sidebar();
  sessionStatus();
  $("#rail nav").scrollTop = navScroll;
  $(".f-scroll").scrollTop = friendScroll;
  const previousLog = $("#server-log"),
    logPos =
      previousLog && previousLog.scrollHeight - previousLog.clientHeight - previousLog.scrollTop > 20
        ? previousLog.scrollTop
        : null;
  const keep = page === "manage" && !animate;
  const html = page === "home" ? dashboard() : section();
  // Background network updates must not dismiss a picker or steal keyboard focus.
  if (keep && html === lastPageHTML && (input?.matches("#page select") || $("#page select:is(:open)")))
    return;
  lastPageHTML = page === "manage" ? html : null;
  const inputs = keep
    ? $$("#page input[id], #page select[id]").map((el) => [
        el.id,
        el.type === "checkbox" ? el.checked : el.value,
      ])
    : [];
  $("#page").innerHTML = html;
  if (keep)
    for (const [id, val] of inputs) {
      const field = $("#" + id);
      if (!field || field.disabled || ["active-world", "active-pack", "mod-search"].includes(id)) continue;
      if (field.type === "checkbox") field.checked = val;
      else if (field.tagName !== "SELECT" || [...field.options].some((o) => o.value === val))
        field.value = val;
    }
  if ($("#server-log")) $("#server-log").scrollTop = logPos ?? $("#server-log").scrollHeight;
  $("#stage").scrollTop = animate ? 0 : scroll;
  if (animate) animatePage();
  if (
    ["msg", "filter", "player-name", "host-name", "server-command", "help-search", "mod-search"].includes(
      focusId,
    ) &&
    $("#" + focusId)
  ) {
    const el = $("#" + focusId);
    el.value = draft;
    el.focus({ preventScroll: true });
    el.setSelectionRange(start, end);
  }
  if (page === "messages" && $(".messages")) {
    $(".messages").scrollTop = $(".messages").scrollHeight;
    const e = unread(chat);
    if (e && document.hasFocus()) send("read", { id: chat, mid: e.id });
  }
}
function go(next) {
  if (page === "manage" && next !== "manage") send("leave");
  const pos = $(".nav.active")?.getBoundingClientRect();
  closeModal();
  document.body.classList.remove("show-nav", "show-friends");
  page = next;
  tab = 0;
  filter = "";
  render(true);
  const target = $(".nav.active");
  if (pos && target && !reduce() && innerWidth > 930)
    target.animate(
      [
        { transform: "translateY(" + (pos.y - target.getBoundingClientRect().y) + "px)" },
        { transform: "translateY(0px)" },
      ],
      { duration: 320, easing: "cubic-bezier(.23,.82,.22,1)", pseudoElement: "::before" },
    );
}
const input = (label, id, value, max, extra = "") =>
  `<label class="caption">${label}<input autocomplete="off" id="${id}" value="${esc(value)}" maxlength="${max}" ${extra}></label>`;
const buttons = (html) => `<div class="buttons end">${html}</div>`;
const link = (op, k, title, sub) =>
  btn(
    op,
    ic(k, 20) + `<span class="twoline"><b>${title}</b><small>${sub}</small></span>` + ic("chevron-right", 16),
    "option",
  );
function network() {
  dialog(
    "network",
    heading(
      "Сеть Tox",
      "Участники общих групп увидят ваш ник. Прямое соединение может раскрыть IP. Сервер публикуется отдельно.",
    ) +
      pair("Ник", esc(state.prefs.nick)) +
      pair("Подключение", net()) +
      pair("Автоподключение при запуске", state.automatic ? "Включено" : "Выключено") +
      pair("Группы с участниками", state.coverage.join(", ") || "Пока нет") +
      (state.error ? `<p class="copy">${esc(state.error)}</p>` : "") +
      '<p class="copy">Панель запомнит ваш выбор при следующем запуске.</p>' +
      buttons(
        (state.key ? btn("key:" + state.key, "Копировать ключ", "quiet") : "") +
          btn("automatic", state.automatic ? "Отключить Tox" : "Подключить Tox", "soft small"),
      ),
  );
}
function settings() {
  dialog(
    "settings",
    heading("Настройки") +
      `<div class="pair"><span>Оформление</span>${switcher([ic("sun", 16) + "Светлое", ic("moon", 16) + "Тёмное"], +state.prefs.dark, "theme")}</div>` +
      link("profile", "user-round", "Мой профиль", esc(state.prefs.nick || "Настроить профиль")) +
      link("network", "signal", "Сеть Tox", net()) +
      link("versions", "folder", "Папка versions", esc(state.versions.path)) +
      link("background", "mountain", "Фон мира", "Выбрать обложку или свою картинку") +
      link("google", "cloud", "Google Drive", state.drive ? "Авторизация сохранена" : "Вход через Google") +
      link("manage:5", "history", "Общий мир", "Сохранения и история версий") +
      link("manage:0", "sliders-horizontal", "Управление сервером", "Игроки, моды, копии и консоль") +
      link("manage:6", "book-open", "Справка", "Как настроить игру"),
  );
}
function myFace(value, size, status = "") {
  if (typeof value === "number") return face(value, size, status);
  return `<span class="face ${status}" style="--sz:${size}px"><img src="${esc(value)}" alt=""></span>`;
}
function avatarPicker(value) {
  const preview = typeof value === "string"
    ? btn("skin:" + avatar, myFace(value, 64), "skin", "Выбрать свою картинку")
    : btn("avatarPick", ic("upload", 22), "avatar-placeholder", "Выбрать аватар из файла");
  return preview + `<div>${btn("avatarPick", typeof value === "string" ? "Сменить картинку" : "Своя картинка", "soft small")}
    <small>PNG, JPEG или WebP · до 24 МБ и 40 Мп</small></div>`;
}
function selectAvatar(value) {
  avatar = value;
  for (const el of $$("#overlay .skin")) {
    const active = el.dataset.a === "skin:" + value;
    el.classList.toggle("picked", active);
    el.setAttribute("aria-pressed", String(active));
  }
}
function profile() {
  avatar = typeof state.prefs.avatar === "string" ? "saved" : state.prefs.avatar;
  dialog(
    "profile",
    heading("Мой профиль", "Участники общих групп Tox видят ваш ник. Имя в приветствии и аватар видны только вам.") +
      `<div id="avatar-picker">${avatarPicker(state.prefs.avatar)}</div>` +
      `<div class="faces">${Array.from({ length: 8 }, (_, i) => btn("skin:" + i, face(i, 38), "skin", "Аватар " + (i + 1))).join("")}</div>` +
      input("Ник для других игроков", "nickname", state.prefs.nick, 32) +
      input("Имя в приветствии", "display", state.prefs.display, 22) +
      buttons(btn("saveprofile", "Сохранить", "primary")),
  );
  selectAvatar(avatar);
}
function find(peopleOnly) {
  dialog(
    peopleOnly ? "people" : "find",
    `<div class="line">${search(peopleOnly ? "Введите ник или метку" : "Найти мир, игрока или раздел…", "", "query")}${btn("close", "Esc", "quiet")}</div><div class="hits"></div>`,
  );
  hits("");
}
function hits(q) {
  let list = people()
    .filter((k) => matches(user(k).name + " " + user(k).tag, q))
    .map((k) => btn("user:" + k, ava(k, 31) + person(k) + " <small>#" + user(k).tag + "</small>", "hit"));
  if (modal === "find")
    list.push(
      ...all()
        .filter((w) => matches(w.title, q))
        .map((w) => btn("world:" + w.id, desktopArt(w, "mini") + esc(w.title), "hit")),
      ...groups.filter((g) => matches(g[2], q)).map((g) => btn("page:" + g[0], ic(g[1]) + g[2], "hit")),
    );
  $(".hits").innerHTML =
    list.slice(0, 40).join("") ||
    emptyBlock(
      "users-round",
      !state.coverage.length ? "Поиск игроков" : q.trim() ? "Ник не найден" : "Поиск по нику",
      networkHint(),
    );
  $(".hit")?.classList.add("selected");
}
function userView(k) {
  const u = user(k);
  if (!u) return closeModal();
  sheet = k;
  dialog(
    "user",
    heading(person(k), "Профиль #" + u.tag) +
      personRow(k, true) +
      pair("Последняя встреча", u.online ? "Сейчас" : when(u.seen)) +
      buttons(
        ib("block:" + k, "shield", "Заблокировать профиль") +
          btn("key:" + k, ic("copy", 15) + "Ключ", "quiet") +
          (u.friend ? btn("invite:" + k, "Пригласить", "soft") : "") +
          (state.servers[k] ? btn("world:" + k, "Сервер", "primary") : ""),
      ),
  );
}

function worldView(id, part = 0) {
  const w = world(id);
  if (!w) return closeModal();
  sheet = id;
  slot = part;
  const playing = active(w),
    remote = w.remote;
  const approval = remote && state.events.find((e) => e.peer === id && e.game === w.game && e.approved);
  const controls = remote
    ? approval
      ? btn("joinPlay:" + id + ":" + approval.id, "Войти в игру", "primary")
      : btn("join:" + id, "Запросить вход", "primary")
    : playing
      ? btn("stop", ic("square", 14) + "Завершить", "soft") +
        (state.ready ? btn("invite", ic("user-round-plus", 16) + "Пригласить", "primary") : "")
      : btn("launch:" + id, play + "Запустить", "primary") +
        (id !== state.active ? btn("select:" + id, "Выбрать", "soft") : "");
  let detail = pair("Версия", remote ? "Minecraft Java " + esc(w.version) : esc(w.runtimeLabel)) +
    (w.pack ? pair("Сборка", esc(w.pack)) : "");
  if (remote)
    detail +=
      pair("Хост", btn("user:" + id, person(id) + " #" + user(id).tag, "quiet")) +
      pair("Игроки", w.online + " / " + w.max);
  else if (playing)
    detail +=
      pair("Состояние", live()) +
      pair("Доступ", vis[state.audience || "hidden"]) +
      (state.ready
        ? link("address:0", "copy", "Адрес на ПК", "Скопировать локальный адрес") +
          (state.tunnel ? link("address:1", "link", "Адрес e4mc", "Скопировать адрес для друзей") : "") +
          (state.tunnel
            ? link("inviteCopy", "mail", "Скопировать приглашение", "Адрес и инструкция для друга")
            : "") +
          link("check", "signal", "Проверить связь", "Доступность сервера и время ответа") +
          (state.online
            ? link("privacy", "shield", "Видимость сервера", "Настроить приглашения и каталог")
            : "")
        : "") +
      link("manage:4", "monitor", "Консоль", "Состояние запуска и журнал сервера");
  else
    detail +=
      pair("Сохранение", w.saved ? "На этом ПК" : "При первом запуске") +
      link("rename:" + id, "pencil", "Оформление", "Изменить название и обложку");
  if (!remote && id !== "cloud" && (w.saved || playing))
    detail += link("clone:" + id, "folder-plus", "Создать из сессии", "Сделать независимую копию мира");
  if (approval || (!remote && playing && state.game))
    detail = link(approval ? "voice:" + id + ":" + approval.id : "voice:" + state.key,
      "audio-lines", "Голосовая комната", "Говорить, слушать и показывать экран") + detail;
  if (part === 1)
    detail = remote
      ? pair("Сборка", esc(w.pack)) +
        `<p class="copy">Описание передал хост. После одобрения входа панель проверит версию игры, загрузчик и моды.</p>`
      : pair("Версия", esc(w.runtimeLabel)) +
        w.mods.map((name) => `<div class="modfile">${ic("package", 16)}${esc(name)}</div>`).join("") +
        (id === state.active ? buttons(btn("worldMods", "Моды этого мира", "soft")) : "");
  if (part === 2)
    detail = remote
      ? pair("Игроки", w.online + " / " + w.max) + personRow(id, true)
      : pair("В игре", playing ? esc(state.players || "Ожидание запуска") : "Сервер выключен") +
        (id === state.active ? link("manage:1", "users", "Белый список", "Настроить допуск игроков") : "");
  dialog(
    "world",
    `<div class="sheet-art">${desktopArt(w, "banner")}${ib("close", "x", "Закрыть", "glass")}</div><div class="sheet-body"><div class="line"><span class="chip">${playing ? '<i class="live"></i>' + (remote ? "В сети" : live()) : ic("hard-drive", 14) + "На ПК"}</span><span class="grow"></span>${star(w)}</div><h2>${esc(w.title)}</h2><p class="copy">${summary(w)}</p><div class="buttons">${controls}</div>${switcher(["Обзор", "Сборка", "Игроки"], part, "detail")}${detail}</div>`,
  );
}
let pendingStart;
function confirmAccess(data) {
  pendingStart = JSON.parse(data);
  dialog(
    "allowNick",
    heading(
      "Добавить ник в белый список?",
      `Для входа в мир «${esc(world(pendingStart.id).title)}» нужно разрешить доступ игроку ${esc(pendingStart.nick)}. Запись останется в белом списке этого мира.`,
    ) +
      buttons(
        btn("launch:" + pendingStart.id, "Назад", "quiet") +
          btn("allowNick", "Добавить и запустить", "primary"),
      ),
  );
}
function launch(id) {
  if (state.busy || state.running) return toast(state.busy || "Сначала завершите текущую сессию.");
  const w = world(id);
  if (!w.runtime) return toast(w.runtimeLabel);
  const nick =
    state.prefs.gameNick || (/^[A-Za-z0-9_]{3,16}$/.test(state.prefs.nick) ? state.prefs.nick : "");
  dialog(
    "launch",
    heading(
      "Запуск · " + esc(world(id).title),
      esc(w.runtimeLabel) + ". При первом запуске панель может скачать компоненты игры.",
    ) +
      (packs().length
        ? `<label class="caption">После запуска сервера<select id="game-profile">${selectLabel}
        <option value="">Только сервер</option>
        ${packs()
          .map(
            (p) =>
              `<option value="${p.id}" ${w.client === p.id ? "selected" : ""}>Играть · ${esc(p.title)}</option>`,
          )
          .join("")}</select></label>
        <div id="game-login" ${w.client ? "" : "hidden"}>${input("Игровой ник", "game-nick", nick, 16, 'placeholder="Ник в Minecraft"')}
        <p class="copy">Панель дождётся готовности сервера и подключит вас по нику к локальному порту мира. Перед запуском закройте Minecraft. Версии игры и загрузчика должны совпадать с сервером.</p></div>`
        : note("Для автоматического входа сначала добавьте сборку в разделе «Управление».")) +
      link("start:" + id + ":0", "hard-drive", "Только на ПК", "Локальный мир без туннеля") +
      (w.relay
        ? link("start:" + id + ":1", "users-round", "Для друзей", "Создать адрес e4mc с белым списком")
        : w.canInstallRelay
        ? link("start:" + id + ":1", "users-round", "Для друзей", "Установить e4mc и создать адрес с белым списком")
        : note(w.relayError || "Для этой сборки нет установленного e4mc. Доступен запуск на этом ПК.")),
  );
}
function wizard(mode, id = state.active, packId = "") {
  if (state.busy || state.cloud) return toast(state.busy || "Сначала завершите облачную сессию.");
  if (state.running && mode !== "clone") return toast("Во время игры доступно создание из активной сессии.");
  source = id;
  const w = world(id);
  cover = mode === "edit" ? w.art : 0;
  dialog(
    mode,
    heading(
      mode === "edit" ? "Оформление мира" : "Создать сервер",
      mode === "edit"
        ? ""
        : mode === "clone"
          ? "Скопируем сохранение, настройки, белый список и моды. Активную сессию потребуется остановить."
          : "Выберите сборку или используйте моды существующего мира. Версию игры и загрузчик панель определит по выбранной сборке.",
    ) +
      (mode === "edit" ? "" : switcher(["С нуля", "Из сессии"], mode === "clone" ? 1 : 0, "creation")) +
      input(
        "Название сервера",
        "title",
        mode === "edit"
          ? w.title
          : mode === "clone"
            ? (w.title + " · копия").slice(0, 48)
            : (packById(packId)?.title || "").slice(0, 48),
        48,
        'placeholder="Например, Зелёный берег"',
      ) +
      (mode === "edit"
        ? ""
        : `<label class="caption">${mode === "clone" ? "Сессия на этом ПК" : "Сборка"}<select id="source">${selectLabel}${
            mode === "new" && packs().length
              ? '<optgroup label="Мои сборки">' +
                packs()
                  .map(
                    (p) =>
                      `<option value="pack:${p.id}" ${p.id === packId ? "selected" : ""}>${esc(p.title)}</option>`,
                  )
                  .join("") +
                "</optgroup>"
              : ""
          }<optgroup label="Мои миры">${state.worlds
            .filter((v) => !state.running || v.id === id)
            .map(
              (v) =>
                `<option value="${v.id}" ${!packId && v.id === id ? "selected" : ""}>${esc(v.title)} · ${esc(v.runtimeLabel)} · ${v.mods.length} мод.</option>`,
            )
            .join("")}</optgroup></select></label>`) +
      (mode === "new"
        ? '<div id="pack-preview"></div>' +
          btn("addPack", ic("plus", 15) + "Добавить сборку", "quiet")
        : "") +
      coverPicker() +
      buttons(
        btn("close", "Отмена", "quiet") +
          btn("saveworld", mode === "edit" ? "Сохранить" : "Создать сервер", "primary"),
      ),
    true,
  );
  if (mode === "new") readPack(packId);
}
function privacy() {
  if (!state.ready || !state.online)
    return dialog(
      "privacy",
      heading("Видимость сервера", "Для приглашений нужен работающий сервер в режиме «Для друзей».") +
        buttons(
          state.running
            ? btn("manage:4", "Открыть консоль", "soft")
            : btn("launch:" + state.active, play + "Запустить", "primary"),
        ),
    );
  if (!state.service || !state.key) return dialog("privacyWait", heading("Видимость сервера", networkHint()));
  const choices = [
    ["invite", "mail", "По приглашению", "Только выбранным друзьям"],
    ["friends", "users-round", "Только друзья", "Всем друзьям в Tox"],
    ["public", "globe", "Открытый", "Всем участникам каталога, включая незнакомых"],
  ];
  dialog(
    "privacy",
    heading(
      "Видимость сервера",
      "Текущий режим · " +
        vis[state.audience || "hidden"] +
        ". Смена режима отзывает предыдущую карточку. Уже выданный адрес действует до остановки сервера.",
    ) +
      (state.available
        ? input("Название", "title", local().title, 48) +
          input("Сборка", "pack", (local().pack || local().runtimeLabel).slice(0, 48), 48) +
          choices.map(([key, k, t, s]) => link("visibility:" + key, k, t, s)).join("")
        : `<p class="copy">${esc(state.reason)}</p>` + buttons(btn("check", "Проверить адрес", "soft"))) +
      (state.audience ? link("visibility:hidden", "lock", "Скрыть сервер", "Остановить показ карточки") : ""),
  );
}
function invite(k) {
  if (!state.game || !state.audience) return privacy();
  const f = k ? [k] : friends();
  dialog(
    "inviting",
    heading("Пригласить в игру", "Друг получит личное приглашение на две минуты. Вход подтверждает хост.") +
      (f
        .map(
          (key) =>
            `<div class="pair">${ava(key, 32, true)}<b class="grow">${person(key)}</b>${btn("send:" + key, ic("send", 15) + "Пригласить", "soft small")}</div>`,
        )
        .join("") || buttons(btn("addfriends", "Найти друзей", "primary"))),
  );
}
function act(action, el) {
  const [op, id, mid, invitationId] = action.split(":");
  const submit = (name, data = {}) => {
    closeModal();
    send(name, data);
  };
  switch (op) {
    case "chooseRecipient":
      return chooseRecipient(id);
    case "offerTo":
      if (modal === "recipient" && bundleDraft) {
        submit(bundleDraft.op, { ...bundleDraft.data, peer: id });
        bundleDraft = null;
      }
      return;
    case "bundleView":
      return reviewBundle(id);
    case "bundleInstall":
      if (modal !== "bundleReview" || $("#overlay .dialog").dataset.offer !== id) return;
      if (state.busy) return toast(state.busy);
      submit(op, { id });
      if (page !== "alerts") go("alerts");
      return;
    case "bundleStop":
      return submit(op, { id });
    case "voice":
      return submit("voice", { id, mid });
    case "page":
      return go(id);
    case "nav":
    case "pals": {
      const left = op === "nav",
        mobile = matchMedia(left ? "(max-width: 930px)" : "(max-width: 1170px)").matches;
      return document.body.classList.toggle(
        mobile ? (left ? "show-nav" : "show-friends") : left ? "compact" : "no-friends",
      );
    }
    case "close":
      if ($("#cover-removal")) return cancelCoverRemoval();
      return closeModal();
    case "layout":
      grid = !grid;
      return render();
    case "tab":
      tab = +id;
      return render();
    case "find":
    case "addfriends":
      return find(op === "addfriends");
    case "profile":
      return profile();
    case "avatarPick":
      return send("avatarPick");
    case "skin":
      return selectAvatar(id === "saved" || id === "picked" ? id : +id);
    case "cover":
      return chooseCover(id);
    case "saveprofile":
      if (!$("#nickname").value.trim()) return toast("Введите ник.");
      return send("profile", { nick: $("#nickname").value, display: $("#display").value, avatar });
    case "settings":
      return settings();
    case "theme":
      return send("theme", { dark: !!+id });
    case "network":
      return network();
    case "automatic":
      return submit("automatic", { enabled: !state.automatic });
    case "google":
      return dialog(
        "google",
        heading(
          "Google Drive",
          state.drive
            ? "Авторизация сохранена на ПК. Вход в другой аккаунт изменит подключение rclone."
            : "В браузере Google запросит доступ к файлам, созданным или открытым через приложение. Авторизация сохраняется на ПК.",
        ) +
          buttons(
            btn("manage:5", "Общий мир", "quiet") +
              btn("drive", state.drive ? "Войти заново" : "Войти через Google", "primary"),
          ),
      );
    case "drive":
      return submit("drive");
    case "manage":
      if (+id === 2) {
        sharingPack = false;
        resetModFilters();
      }
      return submit("manage", { id: +id });
    case "fav":
      return send("favorite", { id });
    case "world":
      return worldView(id, page === "packs" ? 1 : 0);
    case "detail":
      return worldView(sheet, +id);
    case "launch":
      return launch(id);
    case "start": {
      const client = $("#game-profile")?.value || "",
        nick = $("#game-nick")?.value.trim();
      if (client && !/^[A-Za-z0-9_]{3,16}$/.test(nick || ""))
        return toast("Ник Minecraft должен содержать 3–16 латинских букв, цифр или знаков _.");
      return submit("start", { id, public: mid === "1", client, nick });
    }
    case "allowNick":
      return submit("start", { ...pendingStart, allowNick: true });
    case "retryGame":
      return send("retryGame");
    case "dismissStatus":
      dismissedStatus = $("#session-status").dataset.key;
      return sessionStatus();
    case "stop":
      return dialog(
        "stop",
        heading("Завершить сессию?", "Сервер сохранит прогресс и отключит игроков.") +
          buttons(btn("close", "Отмена", "quiet") + btn("finish", "Завершить", "primary")),
      );
    case "finish":
      return submit("stop");
    case "select":
      return submit("select", { id });
    case "address":
      return send("address", { remote: id === "1" });
    case "new":
      return wizard(state.running ? "clone" : "new");
    case "clone":
      return wizard("clone", id);
    case "rename":
      return wizard("edit", id);
    case "creation":
      return wizard(+id ? "clone" : "new", source);
    case "saveworld": {
      const title = $("#title").value.trim();
      if (!title) return toast("Введите название сервера.");
      const selected = $("#source")?.value || source;
      const pack = selected.startsWith("pack:") ? selected.slice(5) : "";
      if (pack && packPreview?.id !== pack) return toast("Дождитесь загрузки модов.");
      if (pack && packPreview.error) return toast(packPreview.error);
      if (state.busy) return toast(state.busy);
      return (pack ? send : submit)(modal === "edit" ? "rename" : "create", {
        id: pack ? "main" : selected,
        selection: pack ? serverSelection() : null,
        title,
        clone: modal === "clone",
        art: cover,
      });
    }
    case "privacy":
      return privacy();
    case "visibility":
      return submit("visibility", { id, title: $("#title")?.value, pack: $("#pack")?.value });
    case "check":
      return submit("check");
    case "inviteCopy":
      return send("inviteCopy");
    case "user":
      return userView(id);
    case "key":
      return send("key", { id });
    case "block":
      return submit("block", { id });
    case "friend":
      submit("friend", { id });
      return go("alerts");
    case "chat":
      chat = id;
      go("messages");
      return $("#msg")?.focus();
    case "invite":
      return invite(id);
    case "send":
      submit("invite", { id, game: state.game });
      return go("alerts");
    case "dismiss":
      return send("read", { id, mid, invitation: true });
    case "acceptInvite":
    case "join": {
      const w = world(id);
      const invite = op === "acceptInvite" && invites().find((e) => e.peer === id && e.id === mid);
      if (!w || (op === "acceptInvite" && (!invite || invite.game !== w.game)))
        return toast("Приглашение истекло или сервер пока недоступен.");
      const approval = state.events.find((e) => e.peer === id && e.game === w.game && e.approved);
      if (approval) return submit("joinPlay", { id, mid: approval.id });
      sheet = id;
      dialog(
        "join",
        heading(
          invite ? "Принять приглашение" : "Запросить вход",
          "Minecraft " + esc(w.version) + " · " + esc(w.pack) + ". После одобрения найдём подходящую сборку на этом компьютере.",
        ) +
          input(
            "Ник Minecraft",
            "nickname",
            state.prefs.gameNick || (/^[A-Za-z0-9_]{3,16}$/.test(state.prefs.nick) ? state.prefs.nick : ""),
            16,
          ) +
          buttons(btn("request:" + id + ":" + w.game + (invite ? ":" + invite.id : ""), "Отправить запрос", "primary")),
      );
      return;
    }
    case "request": {
      const nick = $("#nickname").value.trim();
      if (!/^[A-Za-z0-9_]{3,16}$/.test(nick)) return toast("Укажите 3–16 латинских букв, цифр или знаков _.");
      submit("join", { id, nick, game: mid, mid: invitationId });
      return go("alerts");
    }
    case "joinPlay":
      return submit("joinPlay", { id, mid });
    case "yes":
    case "deny":
      return send("decide", { id, mid, yes: op === "yes" });
    case "copy":
      return send("copy", { id, mid });
    default:
      return adminAction(op, id);
  }
}
document.addEventListener("click", (ev) => {
  const el = ev.target.closest("[data-a]");
  if (el) act(el.dataset.a, el);
  else if (ev.target === $("#overlay") || ev.target === $("#shade")) {
    closeModal();
    document.body.classList.remove("show-nav", "show-friends");
  }
});
document.addEventListener("change", (e) => {
  if (e.target.id === "game-profile") $("#game-login").hidden = !e.target.value;
});
document.addEventListener("input", (e) => {
  if (e.target.id === "filter") {
    filter = e.target.value;
    $("#results").innerHTML = results();
  }
  if (e.target.id === "query") hits(e.target.value);
});
document.addEventListener("submit", (e) => {
  e.preventDefault();
  if (e.target.id !== "say") return;
  const text = $("#msg").value.trim();
  if (!text) return;
  if (new TextEncoder().encode(JSON.stringify(text)).length > 320)
    return toast("Сократите сообщение до 320 байт.");
  send("chat", { id: chat, text });
  $("#msg").value = "";
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if ($("select:is(:open)")) return;
    if ($("#cover-removal")) return cancelCoverRemoval();
    closeModal();
    document.body.classList.remove("show-nav", "show-friends");
  }
  if ((e.ctrlKey || e.metaKey) && e.code === "KeyK") {
    e.preventDefault();
    find(false);
  }
  if (["people", "find"].includes(modal)) {
    const list = $$(".hit"),
      i = list.indexOf($(".hit.selected"));
    if (i < 0) return;
    if (e.key === "Enter") {
      e.preventDefault();
      list[i].click();
    }
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      const next = list[(i + (e.key === "ArrowUp" ? -1 : 1) + list.length) % list.length];
      list[i].classList.remove("selected");
      next.classList.add("selected");
      next.scrollIntoView({ block: "nearest" });
    }
  }
});
function receive(data) {
  const first = !state,
    prev = state;
  state = JSON.parse(data);
  if (modal === "bundleReview" && !pendingBundles().some((o) => o.id === $("#overlay .dialog").dataset.offer))
    closeModal();
  if (!first && pendingBundles().some((o) => !prev.bundles.some((old) => old.id === o.id && old.state === "pending")))
    toast("Друг предлагает сборку. Откройте уведомления, чтобы проверить моды.");
  const routed = first || prev.route !== state.route;
  if (routed) {
    page = state.section;
    filter = "";
    tab = 0;
    if (!first) {
      closeModal();
      document.body.classList.remove("show-nav", "show-friends");
    }
  }
  const redraw = () => {
    document.documentElement.classList.toggle("dark", state.prefs.dark);
    editorRoute(routed, prev);
    render(routed);
    if (modal === "new" && $("#source")?.value.startsWith("pack:")) updatePackAction();
    if (modal === "network") network();
    if (modal === "privacyWait") privacy();
    if ($("#cover-removal") && !state.custom.includes(cover)) {
      cancelCoverRemoval();
      chooseCover(modal === "background" ? world(source)?.art || 0 : 0);
    }
    if (
      ["versions", "addPack"].includes(modal) &&
      (prev.versions.revision !== state.versions.revision ||
        prev.versions.launcher !== state.versions.launcher)
    )
      versionDialog(modal === "addPack");
    if (modal === "world") worldView(sheet, slot);
    if (modal === "user" && prev.people[sheet]?.name !== user(sheet)?.name) userView(sheet);
    if (modal === "settings") settings();
    if (modal === "find" || modal === "people") hits($("#query").value);
  };
  if (!first && prev.prefs.dark !== state.prefs.dark && !reduce() && document.startViewTransition)
    document.startViewTransition(redraw);
  else redraw();
}
new QWebChannel(qt.webChannelTransport, (channel) => {
  bridge = channel.objects.panel;
  bridge.changed.connect(receive);
  bridge.notice.connect(toast);
  bridge.coverChosen.connect(chooseCover);
  bridge.avatarChosen.connect((image) => {
    if (modal !== "profile") return;
    avatar = "picked";
    $("#avatar-picker").innerHTML = avatarPicker(image);
    selectAvatar(avatar);
    $("#avatar-picker .skin").focus();
  });
  bridge.profileSaved.connect(() => {
    if (modal === "profile") closeModal();
  });
  bridge.catalogReady.connect(catalogReceived);
  bridge.catalogProgress.connect((step) => {
    if (!downloadJob) return;
    downloadJob.step = step;
    if (modal === "catalogProgress") catalogProgress(step);
  });
  bridge.packChoices.connect(showChoices);
  bridge.packReady.connect(showPreview);
  bridge.zipReady.connect(zipDialog);
  bridge.allowNick.connect(confirmAccess);
  send("init");
});
