// The launcher profile and the running world are independent choices.
let sharingPack = false,
  editorData,
  editorRequest = 0,
  modQuery = "",
  modType = "";
const modTypes = {
  client: "Клиентские",
  other: "Общие и прочие",
  server: "Серверные",
  unknown: "Без данных Forge",
  disabled: "Отключённые",
};
function resetModFilters() {
  modQuery = "";
  modType = "";
}
const selectedPack = () => packById(state.prefs.activePack);
const packRule = (id, role, mod) =>
  !mod.locked &&
  (state.prefs.packChoices[id]?.[role]?.[mod.name] ?? (role === "friend" || mod.kind !== "client"));
const packPicker = () => {
  const selected = selectedPack();
  return `<section class="context-box">
    <div class="context-heading">${ic("layers", 18)}<h2 class="grow">Сборка Minecraft</h2>${btn("addPack", ic("plus", 15) + "Добавить сборку", selected ? "soft small" : "primary small")}</div>
    ${
      selected
        ? `<div class="pack-select"><select id="active-pack" class="text-field" aria-label="Выберите сборку">${selectLabel}${packs()
            .map(
              (p) =>
                `<option value="${p.id}" ${p.id === selected.id ? "selected" : ""}>${esc(p.title)}${packs().some((other) => other.id !== p.id && other.title === p.title) ? " · " + esc(p.path) : ""}</option>`,
            )
            .join(
              "",
            )}</select>${btn("packRemove:" + selected.id, ic("trash-2", 16) + "Удалить", "quiet remove-link", "Удалить сборку «" + selected.title + "» из панели")}</div><small class="context-path">${esc(selected.path)}</small>`
        : note(
            "Выберите профиль из папки versions, чтобы настроить моды, создать сервер или собрать ZIP для друга.",
          ) + pathButtons()
    }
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
  return `<section class="context-box">${worldPicker()}<div class="settings-grid">
      ${link("manage:1", "users-round", "Игроки", "Кто может войти в этот мир")}
      ${link("worldMods", "puzzle", "Моды мира", "Установленные на сервере файлы")}
      ${link("manage:3", "archive", "Копии мира", "Сохранить мир или найти архив")}
      ${link("manage:4", "monitor", "Консоль", "Журнал запуска и команды сервера")}</div></section>
    <div class="settings-grid">${link("manage:5", "cloud", "Облако", "Передача мира между хостами")}${link("manage:6", "book-open", "Справка", "Инструкции и поиск")}</div>`;
}
function openEditor(id, share = false) {
  closeModal();
  sharingPack = share;
  resetModFilters();
  if (page === "manage" && state.tools.index === 2 && !state.tools.worldMods && editorData?.id === id)
    return render(true);
  send("packManage", { id });
}
function editorRoute(routed, prev) {
  const m = state.tools;
  if (
    prev?.prefs.activePack &&
    prev.prefs.activePack !== state.prefs.activePack &&
    !packById(prev.prefs.activePack)
  ) {
    sharingPack = false;
    resetModFilters();
    editorData = null;
  }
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
  if (modType && !editorMods().some((mod) => mod.kind === modType)) modType = "";
  render();
}
function friendSteps(fromPack = false) {
  return `<div class="share-steps">
    <div><b>1. Выберите моды</b><p>${fromPack ? "По умолчанию в ZIP входят все доступные моды. Снимите галочки с ненужных. Фильтр меняет только видимый список." : "Отметьте файлы, которые нужны другу. Моды только для сервера и личные настройки оставьте у себя."}</p></div>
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
function editorMods() {
  const { mods = [], disabled = [] } = editorData;
  return sharingPack ? mods : [...mods, ...disabled.map((name) => ({ name, off: true, kind: "disabled" }))];
}
const modVisible = (mod) => (!modType || mod.kind === modType) && matches(mod.name, modQuery);
function friendSelection(visibleChecked) {
  const { id, revision, mods } = editorData;
  return {
    id,
    revision,
    mods: mods.flatMap((mod, i) => {
      const selected =
        visibleChecked !== undefined && modVisible(mod) ? visibleChecked : packRule(id, "friend", mod);
      return !mod.locked && selected ? [i] : [];
    }),
  };
}
function editorFilters() {
  const mods = editorMods();
  if (!mods.length) return "";
  const options = Object.entries(modTypes)
    .map(([kind, title]) => {
      const count = mods.filter((mod) => mod.kind === kind).length;
      return count
        ? `<option value="${kind}" ${kind === modType ? "selected" : ""}>${title} · ${count}</option>`
        : "";
    })
    .join("");
  return `<div class="mod-filters">
    ${search("Поиск по названию мода", modQuery, "mod-search")}
    <select id="mod-type" class="text-field" aria-label="Тип мода">${selectLabel}<option value="">Все типы · ${mods.length}</option>${options}</select>
  </div>`;
}
function editorRows() {
  const u = editorData;
  const rows = editorMods();
  const visible = rows.filter(modVisible);
  const available = visible.filter((mod) => !mod.locked);
  let header = "";
  if (sharingPack && available.length) {
    const all = available.every((mod) => packRule(u.id, "friend", mod));
    const filtered = visible.length < rows.length;
    const action = all
      ? filtered
        ? "Снять видимые"
        : "Снять все"
      : filtered
        ? "Выбрать видимые"
        : "Выбрать все";
    header = `<div class="mod-top"><span class="grow">Показано · ${visible.length} из ${rows.length}</span>${btn(all ? "clearVisibleMods" : "selectVisibleMods", action, "quiet small")}</div>`;
  }
  return (
    header +
      rows
        .map((mod, i) => {
          if (!modVisible(mod)) return "";
          const managed = u.managed.includes(mod.name.replace(/\.disabled$/i, ""));
          const control = sharingPack
            ? mod.locked
              ? ""
              : `<input type="checkbox" data-choice="${i}" aria-label="${esc(mod.name)}" ${packRule(u.id, "friend", mod) ? "checked" : ""}>`
            : managed
              ? "<small>Обновляет F.K.A.E-Sync</small>"
              : btn("gameToggle:" + i, mod.off ? "Включить" : "Выключить", "soft small");
          const tag = sharingPack ? "label" : "div";
          return `<${tag} class="setting-row">${ic("puzzle", 15)}<span class="grow">${esc(mod.name)}${mod.hint || mod.off ? `<small>${esc(mod.off ? "Выключен" : mod.hint)}</small>` : ""}</span>${control}</${tag}>`;
        })
        .join("") ||
    note(
      modQuery || modType
        ? "Совпадений нет"
        : sharingPack
          ? "В этой сборке нет включённых модов."
          : "В сборке пока нет модов. Нажмите «Добавить JAR».",
    )
  );
}
function packEditor() {
  const pack = selectedPack();
  if (!pack)
    return packPicker() + link("worldMods", "hard-drive", "Моды уже созданного мира", esc(local().title));
  const u = editorData;
  const top = packPicker();
  if (!u || u.id !== pack.id) return top + note("Читаем файлы сборки…");
  if (u.error && !u.revision)
    return top + note(u.error) + btn("page:packs", "Открыть список сборок", "soft small");
  const list = editorFilters() + `<div class="mod-table editor-rows" id="editor-rows">${editorRows()}</div>`;
  if (!sharingPack)
    return (
      top +
      `<div class="action-row"><b class="grow">Включено · ${u.mods.length}</b>
      ${btn("packFolder", ic("folder", 15) + "Папка mods", "soft small")}
      ${btn("sharePack:" + u.id, ic("send", 15) + "Отправить другу", "soft small")}
      ${btn("packJar", ic("plus", 15) + "Добавить JAR", "primary small")}</div>` +
      list +
      note("Перед изменением модов закройте Minecraft. Изменения касаются только выбранной сборки.")
    );
  const count = u.mods.filter((mod) => !mod.locked).length;
  const chosen = friendSelection().mods.length;
  const back = `<div class="section-title"><h2 class="grow">Отправить другу</h2>${btn("editPack:" + u.id, "Вернуться к модам", "soft small")}</div>`;
  if (u.error) return top + back + note(u.error, "busy-note");
  return (
    top +
    back +
    friendSteps(true) +
    (!chosen && count ? note("Чтобы собрать ZIP, отметьте хотя бы один мод в списке ниже.") : "") +
    `<div class="action-row"><b class="grow">В ZIP · ${chosen} из ${count}</b>
    ${btn("zipInstruction", "Скопировать инструкцию", "soft small")}
    ${chosen ? btn("packZip", ic("archive", 15) + "Собрать ZIP", "primary small") : '<button class="primary small" disabled>Собрать ZIP</button>'}</div>` +
    list
  );
}
