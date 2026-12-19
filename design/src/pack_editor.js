// The launcher profile and the running world are independent choices.
let packPane = 0,
  editorData,
  editorRequest = 0,
  modQuery = "";
const selectedPack = () => packById(state.prefs.activePack);
const packRule = (id, role, mod) =>
  !mod.locked && (state.prefs.packChoices[id]?.[role]?.[mod.name] ?? !mod.hint);
const packPicker = () => {
  const selected = selectedPack();
  return `<section class="context-box">
    <div class="context-heading">${ic("layers", 18)}<h2 class="grow">Сборка Minecraft</h2>${btn("addPack", ic("plus", 15) + "Добавить сборку", selected ? "soft small" : "primary small")}</div>
    ${
      selected
        ? `<select id="active-pack" class="text-field" aria-label="Выберите сборку">${selectLabel}${packs()
            .map(
              (p) =>
                `<option value="${p.id}" ${p.id === selected.id ? "selected" : ""}>${esc(p.title)}${packs().some((other) => other.id !== p.id && other.title === p.title) ? " · " + esc(p.path) : ""}</option>`,
            )
            .join("")}</select><small class="context-path">${esc(selected.path)}</small>`
        : note(
            "Выберите профиль из папки versions, чтобы настроить моды, создать сервер или собрать ZIP для друга.",
          ) + pathButtons()
    }
    ${selected && state.tools.index === 0 ? `<div class="action-row">${btn("editPack:" + selected.id, ic("puzzle", 16) + "Управление модами", "primary small")}${btn("sharePack:" + selected.id, ic("send", 15) + "Отправить другу", "soft small")}${btn("packNew:" + selected.id, "Создать сервер", "soft small")}</div>` : ""}
  </section>`;
};
function worldPicker() {
  const w = local();
  return `<div class="world-picker">${desktopArt(w, "thumb")}
  <div class="grow"><label for="active-world">${state.cloud ? "Общий мир" : "Выбранный мир"}</label>
  <select id="active-world" class="text-field" aria-label="Выберите мир" ${state.running || state.cloud || state.busy ? "disabled" : ""}>
  ${selectLabel}
  ${state.worlds.map((v) => `<option value="${v.id}" ${v.id === w.id ? "selected" : ""}>${esc(v.title)}</option>`).join("")}</select>
  <small>${summary(w)} · ${live()}</small></div>
  ${btn((state.running ? "world:" : "launch:") + w.id, state.running ? "Управлять" : play + "Запустить", "soft small")}</div>`;
}
function managementHome() {
  return (
    packPicker() +
    `<section class="context-box">${worldPicker()}<div class="settings-grid">
      ${link("manage:1", "users-round", "Игроки", "Кто может войти в этот мир")}
      ${link("worldMods", "puzzle", "Моды мира", "Установленные на сервере файлы")}
      ${link("manage:3", "archive", "Копии мира", "Сохранить мир или найти архив")}
      ${link("manage:4", "monitor", "Консоль", "Журнал запуска и команды сервера")}</div></section>
    <div class="settings-grid">${link("manage:5", "cloud", "Облако", "Передача мира между хостами")}${link("manage:6", "book-open", "Справка", "Инструкции и поиск")}</div>`
  );
}
function openEditor(id, pane = 0) {
  closeModal();
  packPane = pane;
  modQuery = "";
  send("packManage", { id });
}
function editorRoute(routed, prev) {
  const m = state.tools;
  if (m?.index !== 2 || m.worldMods || !selectedPack()) return;
  if (
    !routed &&
    prev?.tools?.packRevision === m.packRevision &&
    prev.prefs.activePack === state.prefs.activePack
  )
    return;
  editorData = null;
  send("packPreview", { id: selectedPack().id, request: "editor-" + ++editorRequest });
}
function receiveEditor(info) {
  if (
    page !== "manage" ||
    state.tools?.index !== 2 ||
    state.tools.worldMods ||
    info.id !== state.prefs.activePack ||
    info.request !== "editor-" + editorRequest
  )
    return;
  editorData = info;
  render();
}
function friendSteps() {
  return `<div class="share-steps">
    <div><b>1. Выберите моды</b><p>Отметьте файлы, которые нужны другу. Моды только для сервера и личные настройки оставьте у себя.</p></div>
    <div><b>2. Передайте ZIP</b><p>Нажмите «Собрать ZIP», затем «Скопировать ZIP». Вставьте файл в мессенджер и отправьте другу вместе с инструкцией.</p></div>
    <div><b>3. Друг устанавливает моды</b><p>Друг создаёт отдельный профиль Forge 1.20.1 (47.4.32), закрывает игру и копирует JAR из архива в пустую папку mods. Затем сообщает вам ник и получает адрес сервера.</p></div>
  </div>`;
}
function zipDialog(name) {
  dialog(
    "zipReady",
    heading("Архив готов", "Отправьте этот файл другу в мессенджере. Внутри есть инструкция README.txt.") +
      `<div class="zip-file">${ic("archive")}<b>${esc(name)}</b></div>` +
      buttons(
        btn("zipCopy", ic("copy", 15) + "Скопировать ZIP", "primary small") +
          btn("zipFolder", ic("folder", 15) + "Открыть папку", "soft small"),
      ) +
      note(
        "Вставьте файл в переписку через Ctrl+V. Затем скопируйте и отправьте инструкцию отдельным сообщением.",
      ) +
      buttons(
        btn("close", "Готово", "quiet") + btn("zipInstruction", "Скопировать инструкцию", "soft small"),
      ),
    true,
  );
  $("#overlay .dialog").dataset.archive = name;
}
function editorRows() {
  const u = editorData,
    role = packPane === 1 ? "server" : "friend";
  const rows = [...u.mods, ...(packPane ? [] : u.disabled.map((name) => ({ name, off: true })))];
  return (
    rows
      .map((mod, i) => {
        if (!matches(mod.name, modQuery)) return "";
        const managed = u.managed.includes(mod.name.replace(/\.disabled$/i, ""));
        let control = packPane
          ? mod.locked
            ? ""
            : `<input type="checkbox" data-choice="${i}" aria-label="${esc(mod.name)}" ${packRule(u.id, role, mod) ? "checked" : ""}>`
          : managed
            ? "<small>Обновляет F.K.A.E-Sync</small>"
            : btn("gameToggle:" + i, mod.off ? "Включить" : "Выключить", "soft small");
        const tag = packPane ? "label" : "div";
        return `<${tag} class="setting-row">${ic("puzzle", 15)}<span class="grow">${esc(mod.name)}${mod.hint || mod.off ? `<small>${esc(mod.off ? "Выключен" : mod.hint)}</small>` : ""}</span>${control}</${tag}>`;
      })
      .join("") ||
    note(modQuery ? "Совпадений нет" : "Здесь пока нет модов. Добавьте JAR во вкладке «Моя игра».")
  );
}
function packEditor() {
  const pack = selectedPack();
  if (!pack)
    return packPicker() + link("worldMods", "hard-drive", "Моды уже созданного мира", esc(local().title));
  const u = editorData;
  const top =
    packPicker() +
    `<div class="mod-nav">${switcher(["Моя игра", "Новый сервер", "Отправить другу"], packPane, "packTab")}</div>`;
  if (!u || u.id !== pack.id) return top + note("Читаем файлы сборки…");
  if (u.error && !u.revision)
    return top + note(u.error) + btn("page:packs", "Открыть список сборок", "soft small");
  const chosen = u.mods.filter((mod) => packRule(u.id, packPane === 1 ? "server" : "friend", mod)).length;
  const description = [
    "Эти моды загружаются на вашем ПК при запуске выбранного профиля. Перед добавлением или отключением файлов закройте Minecraft.",
    "Отметьте моды для новых серверов из этой сборки. Выбор сохраняется автоматически. Уже созданные миры останутся без изменений.",
    "Эти файлы попадут в архив для друга. Выбор сохраняется отдельно для каждой сборки. Отправка происходит вручную.",
  ][packPane];
  const actions = [
    btn("packFolder", ic("folder", 15) + "Папка mods", "soft small") +
      btn("packJar", ic("plus", 15) + "Добавить JAR", "primary small"),
    u.error ? "" : btn("packNew:" + u.id, "Создать сервер", "primary small"),
    btn("zipInstruction", "Скопировать инструкцию", "soft small") +
      (u.error || !chosen
        ? '<button class="primary small" disabled>Собрать ZIP</button>'
        : btn("packZip", ic("archive", 15) + "Собрать ZIP", "primary small")),
  ][packPane];
  return (
    top +
    note(description) +
    (u.error ? note(u.error, "busy-note") : "") +
    (packPane === 2 ? friendSteps() : "") +
    (packPane === 2 && !chosen && !u.error
      ? note("Чтобы собрать ZIP, отметьте хотя бы один мод в списке ниже.")
      : "") +
    `<div class="action-row"><b class="grow">${packPane ? "Выбрано · " + chosen + " из " + u.mods.length : "Включено · " + u.mods.length}</b>${actions}</div>` +
    search("Поиск по названию мода", modQuery, "mod-search") +
    `<div class="mod-table editor-rows" id="editor-rows">${editorRows()}</div>`
  );
}
