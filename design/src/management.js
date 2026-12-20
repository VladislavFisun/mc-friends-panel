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
function versionDialog(adding = false) {
  dialog(
    adding ? "addPack" : "versions",
    heading(
      adding ? "Добавить сборку" : "Папка с версиями",
      adding ? "" : "Укажите versions или папку Minecraft.",
    ) +
      (adding ? catalogTabs(1) + '<p class="copy">Выберите установленный профиль из папки versions.</p>' : "") +
      input("Путь к папке", "versionPath", state.versions.path, 1024) +
      buttons(
        toolBtn("versionsPick", "Обзор…", "folder") +
          toolBtn("versionsSave", "Сохранить", "check", "primary small"),
      ) +
      '<div id="pack-choices"></div>' +
      (adding
        ? ""
        : link(
            "tool:launcherPick",
            "monitor",
            "TLauncher.exe",
            esc(state.versions.launcher || "Выбрать файл лаунчера"),
          ) + buttons(btn("close", "Готово", "quiet") + toolBtn("launcherOpen", "Открыть лаунчер", "play"))),
    true,
  );
  send("packScan");
}
let choices,
  packRequest = 0,
  packPreview;
const packs = () =>
  Object.entries(state.prefs.packs).map(([id, path]) => ({
    id,
    path,
    title: path.split(/[\\/]/).pop(),
  }));
const packById = (id) => packs().find((pack) => pack.id === id);
function showChoices(data) {
  const box = $("#pack-choices");
  if (!box || !["versions", "addPack"].includes(modal)) return;
  choices = JSON.parse(data);
  if (choices.path !== state.versions.path) return;
  box.innerHTML =
    `<div class="section-title"><h2 class="grow">Сборки в versions</h2>${ib("packScan", "refresh-cw", "Обновить список")}</div>` +
    (choices.choices.length
      ? '<div class="pack-list">' +
        choices.choices
          .map(
            ({ name, added, managed }, i) =>
              `<div class="setting-row">${ic("layers", 17)}<span class="grow">${esc(name)}${managed ? " · F.K.A.E" : ""}</span>${
                added
                  ? btn("packInfo:" + added, "В сборках", "quiet")
                  : btn("packAdd:" + i, "Добавить сборку", "soft small")
              }</div>`,
          )
          .join("") +
        "</div>"
      : '<p class="copy">Профили не найдены. Проверьте путь к папке versions или скачайте новую сборку.</p>');
}
function packRows() {
  const list = packs().filter((p) => matches(p.title + " " + p.path));
  if (!list.length)
    return filter
      ? empty("Совпадений нет")
      : emptyBlock(
          "layers",
          "Добавьте первую сборку",
          "Скачайте версию с e4mc или добавьте профиль из папки versions.",
        );
  return list
    .map(
      (p) =>
        `<div class="session entry pack-row">${btn(
          "packInfo:" + p.id,
          `<span class="pack-icon">${ic("layers", 20)}</span><span class="twoline"><b>${esc(p.title)}</b><small>${esc(p.path)}</small></span>`,
          "session-main",
          "Состав · " + p.path,
        )}
      ${btn("editPack:" + p.id, ic("puzzle", 15) + "Управление модами", "soft small")}
      ${btn("packNew:" + p.id, "Создать сервер", "soft small")}
      ${btn("packRemove:" + p.id, ic("trash-2", 16) + "Удалить", "quiet remove-link", "Удалить сборку")}</div>`,
    )
    .join("");
}
function removePack(id) {
  const pack = packById(id);
  dialog(
    "removePack",
    heading(
      "Удалить сборку «" + esc(pack.title) + "»?",
      "Сборка исчезнет из списка. Папка в versions, моды и созданные серверы сохранятся.",
    ) +
      `<p class="copy">${esc(pack.path)}</p>` +
      buttons(btn("close", "Отмена", "quiet") + btn("packConfirm:" + id, "Удалить сборку", "danger")),
  );
}
function packInfo(id) {
  const pack = packById(id);
  dialog(
    "packInfo",
    heading(esc(pack.title), esc(pack.path)) +
      '<div id="pack-preview"></div>' +
      buttons(
        btn("packRemove:" + id, "Удалить сборку", "quiet remove-link") +
          btn("editPack:" + id, "Управление модами", "soft small") +
          btn("sharePack:" + id, "Отправить другу", "soft small") +
          btn("packNew:" + id, "Создать сервер", "primary small"),
      ),
    true,
  );
  readPack(id);
}
function readPack(id) {
  packPreview = null;
  $("#pack-preview").innerHTML = id ? '<p class="copy">Читаем список модов…</p>' : "";
  updatePackAction();
  if (id) send("packPreview", { id, request: ++packRequest });
}
function updatePackAction() {
  const action = $("#overlay [data-a=saveworld], #overlay [data-a^=packNew]");
  if (!action) return;
  const fromPack = modal === "packInfo" || $("#source")?.value.startsWith("pack:");
  action.disabled = !!(state.busy || (fromPack && (!packPreview || packPreview.error)));
  action.textContent = state.busy || "Создать сервер";
}
function showPreview(data) {
  const result = JSON.parse(data);
  if (typeof result.request === "string") return receiveEditor(result);
  const box = $("#pack-preview"),
    picking = modal === "new";
  if (!box || result.request !== packRequest || (!picking && modal !== "packInfo")) return;
  if (picking && $("#source").value !== "pack:" + result.id) return;
  packPreview = result;
  updatePackAction();
  const selectable = picking && !result.error;
  const rows = result.mods
    .map(
      (mod, i) =>
        `<label class="setting-row">${
          selectable
            ? `<input type="checkbox" data-pack-mod="${i}" ${mod.locked ? "disabled" : packRule(result.id, "server", mod) ? "checked" : ""}>`
            : ic("package", 15)
        }<span class="grow">${esc(mod.name)}</span>${mod.hint ? `<small>${esc(mod.hint)}</small>` : ""}</label>`,
    )
    .join("");
  box.innerHTML =
    (result.runtimeLabel ? '<p class="copy"><b>' + esc(result.runtimeLabel) + '</b> · ' +
      (result.localOnly ? 'только на этом ПК' : result.canInstallRelay ? 'e4mc установится при запуске для друзей' : result.relay ? 'e4mc ' + esc(result.relay) : 'при первом создании сервер загрузится из сети') + '</p>' : "") +
    (result.error ? `<p class="copy remove-link">${esc(result.error)}</p>` : "") +
    (selectable
      ? '<p class="copy">На сервер попадут отмеченные моды. Оставьте моды для общего мира и их зависимости. Графику и интерфейс можно оставить в игре. Выбор запоминается для этой сборки.</p>'
      : "") +
    (rows
      ? `<div class="section-title"><b class="grow" id="mod-count">${plural(result.mods.length, "мод", "мода", "модов")}</b>${selectable ? btn("allMods", "Все", "quiet") + btn("noMods", "Снять все", "quiet") : ""}</div><div class="pack-list">${rows}</div>`
      : result.error
        ? ""
        : '<p class="copy">В mods пока нет файлов JAR.</p>');
  if (selectable) updateModCount();
}
function serverSelection() {
  return {
    id: packPreview.id,
    revision: packPreview.revision,
    runtime: packPreview.runtime,
    mods: $$("[data-pack-mod]:checked").map((el) => +el.dataset.packMod),
  };
}
function updateModCount(save = false) {
  const count = $("#mod-count"),
    selection = serverSelection();
  if (count)
    count.textContent = selection.mods.length
      ? "На сервере · " + selection.mods.length + " из " + packPreview.mods.length
      : "Без модов сборки";
  if (save) send("serverMods", selection);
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
    buttons(
      '<span id="remove-cover">' +
        removeCoverButton() +
        "</span>" +
        btn("coverPick", ic("upload", 16) + "Своя картинка", "soft small"),
    )
  );
}
function removeCoverButton() {
  return state.custom.includes(cover)
    ? btn("coverRemove", ic("trash-2", 15) + "Удалить картинку", "quiet remove-link")
    : "";
}
function confirmCoverRemoval() {
  if (!state.custom.includes(cover)) return;
  const affected = state.worlds.filter((w) => w.art === cover).map((w) => esc(w.title));
  if (!state.cloud && state.prefs.cloudArt === cover) affected.push("Общий мир");
  const prompt = document.createElement("section");
  prompt.id = "cover-removal";
  prompt.innerHTML =
    heading("Удалить картинку?", "Исходный файл останется на компьютере.") +
    desktopArt({ art: cover }, "preview") +
    (affected.length
      ? `<p class="copy">Стандартный фон вернётся в следующие миры</p><div class="affected-worlds">${affected.map((title) => `<div>${title}</div>`).join("")}</div>`
      : "") +
    buttons(btn("coverCancel", "Отмена", "quiet") + btn("coverConfirm", "Удалить картинку", "danger"));
  $("#overlay .dialog").append(prompt);
  prompt.querySelector("[data-a=coverCancel]").focus();
}
function cancelCoverRemoval() {
  $("#cover-removal")?.remove();
  $("#remove-cover button")?.focus();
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
  $("#cover-options").innerHTML = coverGallery(modal === "background");
  $("#remove-cover").innerHTML = removeCoverButton();
  if ($("#cover-preview")) {
    $("#cover-preview").innerHTML = desktopArt({ art: cover }, "preview");
  }
}
function managePage() {
  const m = state.tools;
  if (!m) return head("Управление");
  const index = m.index;
  const tabs = `<div class="control-tabs">${adminTabs.map(([k, t], i) => btn("manage:" + i, ic(k, 16) + t, "control-tab" + (i === index ? " chosen" : ""), t)).join("")}</div>`;
  let body;
  switch (index) {
    case 0:
      body = managementHome();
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
      body = m.worldMods ? modsPage(m) : packEditor();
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
        <form class="command-form" id="command-form"><input id="server-command" class="text-field" maxlength="1024" placeholder="Команда сервера, например list" ${state.ready ? "" : "disabled"}><button class="primary" ${state.ready ? "" : "disabled"}>Отправить</button></form>` +
        note(m.hint);
      break;
    case 5:
      body = cloudPage(m);
      break;
    case 6:
      body = helpPage(m);
      break;
  }
  if ([1, 3, 4].includes(index)) body = worldPicker() + body;
  return (
    head(
      "Управление",
      index > 0 && index < 6
        ? ib(m.worldMods ? "worldMods" : "refreshAdmin:" + index, "refresh-cw", "Обновить", "soft")
        : "",
    ) +
    tabs +
    `<div class="admin-body entry">${state.busy ? note(state.busy, "busy-note") : ""}${body}</div>`
  );
}
const note = (value, c = "") => `<p class="copy admin-note ${c}">${esc(value)}</p>`;
const fieldToggle = (id, title, checked) =>
  `<label class="admin-check"><input id="${id}" type="checkbox" ${checked ? "checked" : ""}>${title}</label>`;
function modsPage(m) {
  const top =
    worldPicker() +
    `<div class="mod-nav">${switcher(["Моды мира", "Игра на ПК", "Отправить другу"], m.tab, "modTab")}</div>`;
  const report = m.report ? note(m.report, "busy-note") : "";
  if (m.tab === 0) {
    const num = m.server.filter((v) => v.shared).length;
    return (
      top +
      `<div class="section-title"><div class="grow"><h2>Моды сервера</h2><small>${esc(local().title)} · ${esc(local().runtimeLabel)}</small></div>${btn("folder:mods", ic("folder", 16) + "Папка", "soft small")}${toolBtn("import", "Добавить .jar", "plus", "primary small")}</div>` +
      report +
      note(
        "Здесь показаны файлы уже созданного мира. Галочка включает мод в архив для игроков. Если убрать её, мод продолжит работать на сервере. Для передачи откройте «Отправить другу».",
      ) +
      `<div class="mod-table"><div class="mod-top"><span class="grow">Файл</span>Для игроков · ${num} из ${m.server.length}</div>
${m.server.map((item, i) => `<label class="setting-row">${ic("package", 18)}<span class="grow">${esc(item.name)}</span><input aria-label="Включить в сборку" type="checkbox" data-jar="${i}" ${item.shared ? "checked" : ""}></label>`).join("")}
${m.locked ? `<div class="setting-row">${ic("network", 18)}<span class="grow">${esc(m.locked)}</span><small>${ic("lock", 13)} Только сервер</small></div>` : ""}
${m.server.length || m.locked ? "" : note("Здесь появятся добавленные моды.")}</div>
<div class="action-row">${toolBtn("inspect", "Проверить", "shield-check")}${toolBtn("modlist", "Копировать список", "copy")}${btn("modTab:2", ic("send", 15) + "Отправить другу", "primary small")}</div>` +
      (m.legacySync ? `<div class="setting-row publish-row"><div class="grow"><b>Обновления для друзей</b><small>${esc(m.release)}</small></div>${toolBtn("publish", "Опубликовать сборку", "cloud", "primary small")}</div>` : "") +
      pathButtons()
    );
  }
  if (m.tab === 1)
    return (
      top +
      report +
      note(
        "Выберите папку, из которой запускаете Minecraft. Здесь можно менять личные моды и шейдеры на своём ПК. Изменения не затрагивают мир. Для настройки сборки откройте раздел «Сборки».",
      ) +
      pathButtons() +
      `<div class="section-title"><div class="grow"><h2>Профиль Minecraft</h2><small>${esc(m.profile)}</small></div>${toolBtn("choose", "Выбрать папку", "folder")}</div>` +
      (m.profiles.length
        ? `<div class="command-form"><select id="forge-profile" class="text-field">${selectLabel}${m.profiles.map((v, i) => `<option value="${i}" ${m.profile.endsWith("\\" + v) || m.profile.endsWith("/" + v) ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>${toolBtn("profile", "Использовать")}${btn("addProfile", "Добавить сборку", "soft small")}</div>`
        : note("В выбранной папке versions не найдены профили с папкой mods.")) +
      `<div class="action-row">${toolBtn("personal", "Личный мод", "plus")}${toolBtn("openLocal", "Папка mods", "folder")}${toolBtn("sync", "Обновить общие моды", "refresh-cw")}</div>` +
      m.local
        .map(
          (item, i) =>
            `<div class="setting-row">${ic("package", 16)}<span class="grow">${esc(item.label)}</span>${item.personal ? btn("toggleLocal:" + i, item.label.endsWith(".disabled") ? "Включить" : "Выключить", "soft small") : ""}</div>`,
        )
        .join("") +
      `<div class="command-form"><b>Шейдеры</b><select class="text-field" id="shader">${selectLabel}${m.shaders.map((s, i) => `<option value="${i}" ${i === m.shader ? "selected" : ""}>${esc(s)}</option>`).join("")}</select>${toolBtn("shader", "Применить")}</div>` +
      note("Перед изменениями закройте Minecraft. Шейдеры и личные моды остаются на этом ПК.")
    );
  return (
    top +
    report +
    subtitle("Отправить моды этого мира", "") +
    friendSteps() +
    `<div class="action-row">${m.server.some((item) => item.shared) ? offerButton("world") + btn("worldZip", ic("archive", 15) + "Собрать ZIP", "soft small") : btn("modTab:0", "Выбрать моды мира", "soft small")}</div>` +
    (m.legacySync ? subtitle("Автообновление через Google Drive", "") +
    note(m.key) +
    note(
      "Для постоянных обновлений опубликуйте список в «Моды мира». Передайте другу F.K.A.E-Sync.zip и инструкцию. Друг распаковывает архив, запускает FKAE-Sync.exe и выбирает отдельный профиль Forge. Канал обновлений общий для этого ПК.",
    ) +
    `<div class="action-row">${toolBtn("bundle", "Показать ZIP", "folder")}${toolBtn("instruction", "Инструкция", "copy")}${toolBtn("link", "Ссылка на список", "link")}</div>` +
    subtitle("Разовая сборка", "") +
    note("Для Modrinth App можно подготовить профиль с шейдерами.") +
    `<div class="action-row">${toolBtn("mrpack", "Собрать .mrpack", "package")}${btn("folder:share", "Открыть папку", "soft small")}</div>` : "")
  );
}

function cloudPage(m) {
  const ready = !state.cloud && !m.mine;
  const take = state.cloud
    ? btn("stop", "Остановить и передать", "primary small")
    : m.mine
      ? (m.saved ? toolBtn("retry", "Повторить отправку") : "") + toolBtn("cancel", "Освободить без отправки")
      : toolBtn("take", esc(m.take), "play", "primary small");
  return (
    `<div class="section-title"><h2 class="grow">Общий мир</h2>${toolBtn("refresh", "Статус", "refresh-cw")}${toolBtn("copy", "Адрес", "copy")}</div>` +
    (m.runtimeLabel ? note(m.runtimeLabel) : "") +
    note(m.info) +
    note(m.detail) +
    (m.message ? note(m.message, "busy-note") : "") +
    (ready
      ? input("Имя хоста", "host-name", m.host, 24, m.shared ? "readonly" : "") +
        fieldToggle("public-option", "Открыть для друзей через e4mc", m.public) +
        (m.legacyInstall
          ? fieldToggle("client-option", "Установить сборку в TLauncher при запуске", m.install)
          : note("Для игры на этом сервере выберите соответствующую сборку в своём лаунчере."))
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
  return `<select class="text-field" id="help-section">${selectLabel}${options.map((a) => `<option value="${a.i}" ${a === active ? "selected" : ""}>${esc(a.title)}</option>`).join("")}</select><article class="guide-copy">${esc(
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
          install: $("#client-option")?.checked || false,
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
    case "addPack":
      catalogQuery = "";
      catalogFilter = 0;
      return catalogDialog();
    case "packSource":
      return +id ? versionDialog(true) : catalogDialog();
    case "catalogRefresh":
      return catalogDialog(true);
    case "catalogBack":
      return catalogDialog();
    case "catalogKind":
      catalogFilter = +id;
      return renderCatalog();
    case "catalogPick":
      return catalogConfirm(+id);
    case "catalogCreate":
      return catalogStart(+id);
    case "packScan":
      return send("packScan");
    case "packAdd":
      if ($("#versionPath").value !== choices.path) return toast("Сначала сохраните новый путь.");
      return send("packAdd", { path: choices.path, name: choices.choices[+id].name, managed: !!choices.choices[+id].managed });
    case "addProfile":
      return send("packAdd", { path: state.versions.path, name: m.profiles[+$("#forge-profile").value] });
    case "packNew":
      return wizard("new", state.active, id);
    case "packInfo":
      return packInfo(id);
    case "refreshAdmin":
      return send("manage", { id: +id });
    case "worldMods":
      closeModal();
      return send("manage", { id: 2, worldMods: true });
    case "worldZip":
      return send("worldZip", { id: state.active });
    case "zipInstruction":
      return send("zipInstruction", { name: $("#overlay .dialog").dataset.archive });
    case "zipFolder":
    case "zipCopy":
      return send(op, { name: $("#overlay .dialog").dataset.archive });
    case "editPack":
    case "sharePack":
      return openEditor(id, op === "sharePack");
    case "shareRole":
      shareRole = +id === 1 ? "zip" : "friend";
      return render();
    case "packZip":
      return send("packZip", friendSelection(undefined, "zip"));
    case "selectVisibleMods":
    case "clearVisibleMods":
      return send("friendMods", friendSelection(op === "selectVisibleMods", shareRole));
    case "packJar":
    case "packFolder":
      return send(op, { id: editorData.id });
    case "gameDelete":
    case "gameToggle": {
      const { id: key, mods, disabled } = editorData;
      return send(op === "gameDelete" ? "packDelete" : "packToggle", { id: key, name: mods[+id]?.name || disabled[+id - mods.length] });
    }
    case "packRemove":
      return removePack(id);
    case "packConfirm":
      closeModal();
      return send("packRemove", { id });
    case "allMods":
    case "noMods":
      for (const el of $$("[data-pack-mod]:enabled")) el.checked = op === "allMods";
      return updateModCount(true);
    case "background":
      return background(id || state.active);
    case "coverPick":
      return send("coverPick");
    case "coverRemove":
      return confirmCoverRemoval();
    case "coverCancel":
      return cancelCoverRemoval();
    case "coverConfirm":
      return send("coverRemove", { art: cover });
    case "coverSave":
      closeModal();
      return send("coverSave", { id: source, art: cover });
  }
}
document.addEventListener("change", (e) => {
  if (e.target.id === "active-pack") {
    resetModFilters();
    return send("packManage", { id: e.target.value });
  }
  if (e.target.id === "mod-type") {
    modType = e.target.value;
    $("#editor-rows").innerHTML = editorRows();
    return;
  }
  if (e.target.id === "active-world") return send("select", { id: e.target.value });
  if (e.target.matches("[data-choice]")) {
    const mod = editorData.mods[+e.target.dataset.choice];
    return send("packChoice", {
      id: editorData.id,
      name: mod.name,
      role: shareRole,
      checked: e.target.checked,
    });
  }
  if (e.target.id === "source" && modal === "new") {
    const value = e.target.value;
    readPack(value.startsWith("pack:") ? value.slice(5) : "");
  }
  if (e.target.matches("[data-pack-mod]")) updateModCount(true);
  if (e.target.matches("[data-jar]"))
    tool("choice", state.tools.server[+e.target.dataset.jar].name, { checked: e.target.checked });
  if (e.target.id === "help-section") {
    selectedArticle = +e.target.value;
    $("#help-results").innerHTML = helpHits(state.tools);
  }
});
document.addEventListener("input", (e) => {
  if (e.target.id === "mod-search") {
    modQuery = e.target.value;
    $("#editor-rows").innerHTML = editorRows();
  }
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
