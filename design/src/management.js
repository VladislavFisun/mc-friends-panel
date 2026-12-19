let selectedArticle = 0,
  helpQuery = "";
const adminTabs = [
  ["sliders-horizontal", "Обзор"],
  ["users-round", "Игроки"],
  ["puzzle", "Моды"],
  ["archive", "Копии"],
  ["monitor", "Консоль"],
  ["cloud", "Облако"],
  ["book-open", "Справка"],
];
function tool(action, value, extra = {}) {
  send("tool", { action, value, index: state.tools?.index, ...extra });
}
const toolBtn = (action, name, icon = "", cls = "soft small") =>
  btn("tool:" + action, (icon ? ic(icon, 15) : "") + name, cls);
const pathButtons = () =>
  `<div class="path-block">${link("versions", "folder", "Папка versions", esc(state.versions.path))}</div>`;
function versionDialog() {
  dialog(
    "versions",
    heading(
      "Папка с версиями",
      "Выберите папку versions или её родительскую папку Minecraft. Панель сохранит путь к установленным версиям игры на этом ПК.",
    ) +
      input("Путь к папке", "versionPath", state.versions.path, 1024) +
      buttons(
        toolBtn("versionsPick", "Обзор…", "folder") +
          toolBtn("versionsSave", "Сохранить", "check", "primary small"),
      ) +
      link(
        "tool:launcherPick",
        "monitor",
        "TLauncher.exe",
        esc(state.versions.launcher || "Выбрать файл лаунчера"),
      ) +
      buttons(btn("close", "Готово", "quiet") + toolBtn("launcherOpen", "Открыть лаунчер", "play")),
    true,
  );
}
function coverGallery(preview = false) {
  if (!state.custom.length)
    return preview
      ? ""
      : `<div class="single-cover">${desktopArt({ art: 0 }, "sample")}<span>Стандартная обложка</span></div>`;
  return `<div class="caption">Обложка</div><div class="covers">${[0, ...state.custom].map((id, i) => btn("cover:" + id, desktopArt({ art: id }, "sample"), "swatch " + (cover === id ? "picked" : ""), i ? "Своя картинка" : "Стандартная обложка")).join("")}</div>`;
}
function desktopArt(w, c) {
  if (
    typeof w.art === "string" &&
    state.custom.includes(w.art) &&
    /^[a-f0-9]{64}\.(png|jpeg|webp)$/.test(w.art)
  ) {
    return `<span class="art a0 photo ${c}" style="background-image:url(&quot;${esc(state.coverBase + w.art)}&quot;),url(sunset.png)" aria-hidden="true"></span>`;
  }
  return `<span class="art a0 sunset ${c}" aria-hidden="true"></span>`;
}
function coverPicker(preview = false) {
  return (
    `<div id="cover-options">${coverGallery(preview)}</div>` +
    buttons(btn("coverPick", ic("upload", 16) + "Своя картинка", "soft small"))
  );
}
function background(id) {
  source = id;
  cover = world(id).art;
  dialog(
    "background",
    heading("Сменить фон", "На этом ПК можно выбрать PNG, JPEG или WebP до 24 МБ.") +
      `<div id="cover-preview">${desktopArt({ art: cover }, "preview")}</div>` +
      coverPicker(true) +
      buttons(btn("close", "Отмена", "quiet") + btn("coverSave", "Сохранить", "primary")),
    true,
  );
}
function chooseCover(id) {
  if (!["edit", "clone", "new", "background"].includes(modal)) return;
  cover = typeof id === "string" && id.length > 1 ? id : +id;
  $("#cover-options").innerHTML = coverGallery();
  if ($("#cover-preview")) $("#cover-preview").innerHTML = desktopArt({ art: cover }, "preview");
}
function managePage() {
  const m = state.tools;
  if (!m) return head("Управление");
  const index = m.index;
  const tabs = `<div class="control-tabs">${adminTabs.map(([k, t], i) => btn("manage:" + i, ic(k, 16) + t, "control-tab" + (i === index ? " chosen" : ""), t)).join("")}</div>`;
  let body;
  switch (index) {
    case 0:
      body =
        `<section class="summary-row">${desktopArt(local(), "thumb")}<div class="grow"><h2>${esc(local().title)}</h2><small>${summary(local())} · ${live()}</small></div>${btn((state.running ? "world:" : "launch:") + state.active, state.running ? "Управлять" : play + "Запустить", "primary small")}</section>` +
        `<div class="settings-grid">${["Допуск игроков и белый список", "Сервер, профиль Forge и сборки", "Сохранить мир и найти архив", "Журнал и команды Forge", "Общий мир и версии", "Инструкции и поиск"].map((sub, i) => link("manage:" + (i + 1), adminTabs[i + 1][0], adminTabs[i + 1][1], sub)).join("")}</div>` +
        pathButtons();
      break;
    case 1:
      body =
        subtitle("Белый список", count(m.names.length)) +
        `<form id="whitelist-form" class="command-form"><input class="text-field" id="player-name" placeholder="Ник в Minecraft" maxlength="16" required><button class="primary">${ic("plus", 16)}Добавить</button></form>` +
        (m.error ? note(m.error) : "") +
        m.names
          .map(
            (n, i) =>
              `<div class="setting-row">${face(i % 8, 32)}<b class="grow">${esc(n)}</b>${ib("playerCopy:" + i, "copy", "Скопировать ник")}${btn("playerRemove:" + i, "Убрать", "soft small")}</div>`,
          )
          .join("") +
        (!m.names.length ? note("Добавьте игровой ник, чтобы разрешить вход на сервер.") : "");
      break;
    case 2:
      body = modsPage(m);
      break;
    case 3:
      body =
        `<div class="action-row">${toolBtn("backup", "Создать копию", "archive", "primary small")}${btn("folder:backups", ic("folder", 16) + "Папка копий", "soft small")}</div>` +
        note("В архив входят мир, настройки, моды и белый список. Перед копированием остановите сервер.") +
        (m.archives
          .map(
            (a, i) =>
              `<div class="setting-row">${ic("archive", 18)}<span class="grow">${esc(a)}</span>${ib("archiveCopy:" + i, "copy", "Скопировать путь")}</div>`,
          )
          .join("") || empty("Копий пока нет"));
      break;
    case 4:
      body =
        `<div class="action-row"><span class="grow">${live()}</span>${toolBtn("copy", "Копировать", "copy")}${btn("folder:logs", ic("folder", 15) + "Папка журналов", "soft small")}</div>
        <pre id="server-log" tabindex="0">${esc(m.log || "Ожидание запуска…")}</pre>
        <form class="command-form" id="command-form"><input id="server-command" class="text-field" maxlength="1024" placeholder="Команда Forge, например list" ${state.ready ? "" : "disabled"}><button class="primary" ${state.ready ? "" : "disabled"}>Отправить</button></form>` +
        note(m.hint);
      break;
    case 5:
      body = cloudPage(m);
      break;
    case 6:
      body = helpPage(m);
      break;
  }
  return (
    head(
      "Управление",
      index > 0 && index < 6 ? ib("manage:" + index, "refresh-cw", "Обновить", "soft") : "",
    ) +
    tabs +
    `<div class="admin-body entry">${state.busy ? note(state.busy, "busy-note") : ""}${body}</div>`
  );
}
const note = (value, c = "") => `<p class="copy admin-note ${c}">${esc(value)}</p>`;
const fieldToggle = (id, title, checked) =>
  `<label class="admin-check"><input id="${id}" type="checkbox" ${checked ? "checked" : ""}>${title}</label>`;
function modsPage(m) {
  const top = `<div class="mod-nav">${switcher(["Сервер", "Мой профиль", "Для друзей"], m.tab, "modTab")}</div>`;
  const report = m.report ? note(m.report, "busy-note") : "";
  if (m.tab === 0) {
    const num = m.server.filter((v) => v.shared).length;
    return (
      top +
      `<div class="section-title"><div class="grow"><h2>Моды сервера</h2><small>${esc(local().title)} · Forge 1.20.1</small></div>${btn("folder:mods", ic("folder", 16) + "Папка", "soft small")}${toolBtn("import", "Добавить .jar", "plus", "primary small")}</div>` +
      report +
      note("Выберите моды для игроков. Серверные моды, включая e4mc, остаются на этом ПК.") +
      `<div class="mod-table"><div class="mod-top"><span class="grow">Файл</span>Для игроков · ${num} из ${m.server.length}</div>
${m.server.map((item, i) => `<label class="setting-row">${ic("package", 18)}<span class="grow">${esc(item.name)}</span><input aria-label="Включить в сборку" type="checkbox" data-jar="${i}" ${item.shared ? "checked" : ""}></label>`).join("")}
${m.locked ? `<div class="setting-row">${ic("network", 18)}<span class="grow">${esc(m.locked)}</span><small>${ic("lock", 13)} Только сервер</small></div>` : ""}
${m.server.length || m.locked ? "" : note("Здесь появятся добавленные моды.")}</div>
<div class="action-row">${toolBtn("inspect", "Проверить", "shield-check")}${toolBtn("modlist", "Копировать список", "copy")}${toolBtn("zip", "Собрать ZIP", "archive")}</div>` +
      `<div class="setting-row publish-row"><div class="grow"><b>Обновления для друзей</b><small>${esc(m.release)}</small></div>${toolBtn("publish", "Опубликовать сборку", "cloud", "primary small")}</div>` +
      pathButtons()
    );
  }
  if (m.tab === 1)
    return (
      top +
      report +
      pathButtons() +
      `<div class="section-title"><div class="grow"><h2>Профиль Forge</h2><small>${esc(m.profile)}</small></div>${toolBtn("choose", "Выбрать папку", "folder")}</div>` +
      (m.profiles.length
        ? `<div class="command-form"><select id="forge-profile" class="text-field">${m.profiles.map((v, i) => `<option value="${i}" ${m.profile.endsWith("\\" + v) || m.profile.endsWith("/" + v) ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>${toolBtn("profile", "Использовать")}</div>`
        : note("В выбранной папке versions не найдены профили с папкой mods.")) +
      `<div class="action-row">${toolBtn("personal", "Личный мод", "plus")}${toolBtn("openLocal", "Папка mods", "folder")}${toolBtn("sync", "Обновить общие моды", "refresh-cw")}</div>` +
      m.local
        .map(
          (item, i) =>
            `<div class="setting-row">${ic("package", 16)}<span class="grow">${esc(item.label)}</span>${item.personal ? btn("toggleLocal:" + i, item.label.endsWith(".disabled") ? "Включить" : "Выключить", "soft small") : ""}</div>`,
        )
        .join("") +
      `<div class="command-form"><b>Шейдеры</b><select class="text-field" id="shader">${m.shaders.map((s, i) => `<option value="${i}" ${i === m.shader ? "selected" : ""}>${esc(s)}</option>`).join("")}</select>${toolBtn("shader", "Применить")}</div>` +
      note("Перед изменениями закройте Minecraft. Шейдеры и личные моды остаются на этом ПК.")
    );
  return (
    top +
    report +
    subtitle("Автообновление", "") +
    note(m.key) +
    note("Передайте друзьям F.K.A.E-Sync.zip с клиентом для Windows и инструкцией.") +
    `<div class="action-row">${toolBtn("bundle", "Показать ZIP", "folder")}${toolBtn("instruction", "Инструкция", "copy")}${toolBtn("link", "Ссылка на список", "link")}</div>` +
    subtitle("Разовая сборка", "") +
    note("Соберите выбранные моды в ZIP или подготовьте профиль Modrinth с шейдерами.") +
    `<div class="action-row">${toolBtn("zip", "Собрать ZIP", "archive")}${toolBtn("mrpack", "Собрать .mrpack", "package")}${btn("folder:share", "Открыть папку", "soft small")}</div>`
  );
}

function cloudPage(m) {
  const ready = !state.cloud && !m.mine;
  const take = state.cloud
    ? btn("stop", "Остановить и передать", "primary small")
    : m.mine
      ? (m.saved ? toolBtn("retry", "Повторить отправку") : "") +
        toolBtn("cancel", "Освободить без отправки")
      : toolBtn("take", esc(m.take), "play", "primary small");
  return (
    `<div class="section-title"><h2 class="grow">Общий мир</h2>${toolBtn("refresh", "Статус", "refresh-cw")}${toolBtn("copy", "Адрес", "copy")}</div>` +
    note(m.info) +
    note(m.detail) +
    (m.message ? note(m.message, "busy-note") : "") +
    (ready
      ? input("Имя хоста", "host-name", m.host, 24, m.shared ? "readonly" : "") +
        fieldToggle("public-option", "Открыть для друзей через e4mc", m.public) +
        fieldToggle("client-option", "Установить сборку в TLauncher при запуске", m.install)
      : "") +
    `<div class="action-row">${take}</div>` +
    pathButtons() +
    `<div class="action-row">${toolBtn("single", "Для одиночной игры", "hard-drive")}${m.shared ? "" : toolBtn("publish", "Опубликовать для хостов") + toolBtn("installer", "Собрать .exe другу")}</div>` +
    (m.drive ? toolBtn("drive", "Папка мира на Диске", "folder") : "") +
    `<div class="section-title"><h2 class="grow">История версий</h2>${m.version ? toolBtn("reset", "Сбросить выбор") : ""}${toolBtn("reload", "Обновить", "refresh-cw")}</div>` +
    note(m.history || m.hint) +
    m.rows
      .map((r, i) => {
        const status = r.duplicate
          ? "Дубликат"
          : r.storage === "patch"
            ? "Патч"
            : r.storage === "world"
              ? "Снимок"
              : r.current
                ? m.verified
                  ? "Актуальная"
                  : "Из кеша"
                : "Архив";
        return `<div class="setting-row"><div class="grow"><b>${r.number ? "Мир №" + esc(r.number) : "Без номера"} · ${status}</b><small>${esc(r.host)} · ${esc(r.date)} · ${r.size} МБ</small></div>${!m.shared && !r.current ? btn("history:" + i, r.name === m.version ? "Выбрана" : "Выбрать", "soft small") : ""}${r.link ? ib("archive:" + i, "external-link", "Открыть в Google Drive") : ""}</div>`;
      })
      .join("")
  );
}
function helpHits(m) {
  const options = m.articles
    .map(([title, text], i) => ({ title, text, i }))
    .filter((a) => matches(a.title + " " + a.text, helpQuery));
  if (!options.length) return empty("Нет совпадений");
  const active = options.find((a) => a.i === selectedArticle) || options[0];
  return `<select class="text-field" id="help-section">${options.map((a) => `<option value="${a.i}" ${a === active ? "selected" : ""}>${esc(a.title)}</option>`).join("")}</select><article class="guide-copy">${esc(
    active.text.trim(),
  )
    .replace(/^### (.+)$/gm, "<h3>$1</h3>")
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")}</article>`;
}
function helpPage(m) {
  return `<div class="toolbar">${search("Поиск по справке", helpQuery, "help-search")}${toolBtn("open", "Открыть GUIDE.md", "external-link")}</div><div id="help-results">${helpHits(m)}</div>`;
}
function adminAction(op, id) {
  const m = state.tools;
  switch (op) {
    case "tool":
      if (id === "versionsSave") return tool(id, $("#versionPath").value);
      if (id === "shader") return tool(id, +$("#shader").value);
      if (id === "profile") return tool(id, m.profiles[+$("#forge-profile").value]);
      if (id === "copy" && m.index === 4) {
        const s = window.getSelection();
        return tool(id, s && $("#server-log").contains(s.anchorNode) ? String(s).slice(0, 2000) : "");
      }
      if (id === "take")
        return tool(id, null, {
          host: $("#host-name").value,
          install: $("#client-option").checked,
          public: $("#public-option").checked,
        });
      return tool(id);
    case "folder":
      return tool("folder", id);
    case "playerCopy":
      return tool("copy", m.names[+id]);
    case "playerRemove":
      return tool("remove", m.names[+id]);
    case "archiveCopy":
      return tool("copy", m.archives[+id]);
    case "modTab":
      return tool("tab", +id);
    case "toggleLocal":
      return tool("toggle", m.local[+id].label);
    case "history":
    case "archive":
      return tool(op, m.rows[+id].name);
    case "versions":
      return versionDialog();
    case "background":
      return background(id || state.active);
    case "coverPick":
      return send("coverPick");
    case "coverSave":
      closeModal();
      return send("coverSave", { id: source, art: cover });
  }
}
document.addEventListener("change", (e) => {
  if (e.target.matches("[data-jar]"))
    tool("choice", state.tools.server[+e.target.dataset.jar].name, { checked: e.target.checked });
  if (e.target.id === "help-section") {
    selectedArticle = +e.target.value;
    $("#help-results").innerHTML = helpHits(state.tools);
  }
});
document.addEventListener("input", (e) => {
  if (e.target.id === "help-search") {
    helpQuery = e.target.value;
    $("#help-results").innerHTML = helpHits(state.tools);
  }
});
document.addEventListener("submit", (e) => {
  if (e.target.id === "command-form") {
    tool("console", $("#server-command").value.trim());
    $("#server-command").value = "";
  }
  if (e.target.id === "whitelist-form") {
    tool("add", $("#player-name").value.trim());
    $("#player-name").value = "";
  }
});
