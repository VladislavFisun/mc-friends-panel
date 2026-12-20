// The launcher profile and the running world are independent choices.
let sharingPack = false,
  shareRole = "friend",
  editorData,
  editorRequest = 0,
  modQuery = "",
  modType = "";
const modTypes = {
  client: "Клиентские",
  other: "Общие и прочие",
  server: "Серверные",
  unknown: "Неизвестный формат",
  disabled: "Отключённые",
};
function resetModFilters() {
  modQuery = "";
  modType = "";
}
const selectedPack = () => packById(state.prefs.activePack);
const packRule = (id, role, mod) =>
  !mod.locked &&
  (state.prefs.packChoices[id]?.[role]?.[mod.name] ?? (role !== "server" || mod.kind !== "client"));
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
  shareRole = "friend";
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
const offerButton = (kind) =>
  btn("chooseRecipient:" + kind, ic("send", 15) + "Отправить сборку другу", "primary small");
let bundleDraft;
function chooseRecipient(kind) {
  const online = friends().filter((k) => user(k).online);
  const archive = $("#overlay .dialog")?.dataset.archive;
  const title = kind === "archive" ? archive : kind === "pack" ? selectedPack().title : local().title;
  bundleDraft = {
    op: kind + "Offer",
    data: kind === "archive" ? { name: archive } : kind === "pack" ? friendSelection() : { id: state.active },
  };
  dialog(
    "recipient",
    heading("Отправить сборку другу", esc(title) + " · Только выбранные моды. Предложение действует до 10 минут.") +
      (online.map((k) =>
        `<div class="pair">${ava(k, 36, true)}<div class="twoline grow"><b>${person(k)}</b><small>#${esc(user(k).tag)}</small></div>${btn("offerTo:" + k, "Предложить", "primary small")}</div>`,
      ).join("") || note("Нет друзей в сети. Для передачи откройте F.K.A.E на обоих ПК и подключитесь к Tox.") +
        buttons(btn("addfriends", "Найти друзей", "soft small"))),
  );
}
const pendingBundles = () => state.bundles.filter((o) => !o.sent && o.state === "pending");
const bundleSize = (o) => plural(o.count, "мод", "мода", "модов") + " · " +
  (o.size < 1048576 ? Math.ceil(o.size / 1024) + " КиБ" : (o.size / 1048576).toFixed(1) + " МиБ");
function bundleRows() {
  return state.bundles.map((o) => {
    const status = {
      sending: "Ожидаем доставки", reading: "Получаем список модов", pending: o.sent ? "Ожидаем ответа" : "Предлагает установить",
      accepted: o.sent ? "Друг устанавливает сборку" : "Установка", done: "Установлено", failed: "Ошибка установки",
      expired: "Срок истёк", cancelled: "Передача отменена", denied: "Отклонено",
    }[o.state];
    const review = !o.sent && o.state === "pending";
    const active = ["sending", "reading", "pending", "accepted"].includes(o.state);
    const info = state.installing === o.id ? state.busy : o.detail;
    return `<div class="entry alertrow">${ava(o.peer, 38)}<div class="grow">
      <b>${person(o.peer)}</b> · ${esc(o.title)}<small>${o.sent ? "Для друга" : "От друга"} · ${bundleSize(o)} · ${status}</small>
      ${info ? "<small>" + esc(info) + "</small>" : ""}</div>
      ${active ? btn("bundleStop:" + o.id, review ? "Отклонить" : "Отменить", "quiet small") : ""}
      ${review ? btn("bundleView:" + o.id, "Состав и установка", "primary small") : ""}
      ${!o.sent && o.state === "done" ? btn("page:packs", "Мои сборки", "soft small") : ""}</div>`;
  }).join("");
}
function reviewBundle(id) {
  const o = pendingBundles().find((item) => item.id === id);
  if (!o) return toast("Предложение уже недоступно.");
  dialog("bundleReview",
    heading("Установить сборку?", person(o.peer) + " · #" + esc(user(o.peer).tag) + " предлагает «" + esc(o.title) + "»") +
      `<div class="zip-file">${ic("package")}<b>${bundleSize(o)} · ${esc(o.runtimeLabel)}</b></div>
       <div class="mod-table bundle-list">${o.mods.map(([name, hash]) =>
          `<div class="setting-row" title="SHA-512 · ${hash}">${ic("puzzle", 15)}<span class="grow">${esc(name)}</span></div>`).join("")}</div>` +
      note("Закройте Minecraft. F.K.A.E создаст отдельный профиль в папке " + state.versions.path + ". Игра не запустится.") +
      note("Моды выполняют код при запуске игры. Устанавливайте их только от друга, которому доверяете.", "busy-note") +
      buttons(btn("bundleStop:" + id, "Отклонить", "quiet") +
        btn("bundleInstall:" + id, ic("download", 15) + "Установить через Tox", "primary")),
    true);
  $("#overlay .dialog").dataset.offer = id;
}
function friendSteps(fromPack = false) {
  return `<div class="share-steps">
    <div><b>1. Выберите моды</b><p>${fromPack ? "Снимите галочки с ненужных модов. Поиск только меняет видимый список." : "Отметьте общие файлы на вкладке «Моды мира»."} Мир и личные настройки останутся у вас.</p></div>
    <div><b>2. Выберите друга</b><p>Друг в сети получит предложение в уведомлениях. Оставьте F.K.A.E открытым до завершения передачи.</p></div>
    <div><b>3. Установка через Tox</b><p>Друг проверит список и подтвердит установку. Моды загрузятся с вашего ПК в отдельный профиль Minecraft.</p></div>
  </div>`;
}
function zipDialog(name) {
  dialog(
    "zipReady",
    heading("Архив готов", "Отправьте выбранные моды через Tox или скопируйте ZIP для мессенджера.") +
      `<div class="zip-file">${ic("archive")}<b>${esc(name)}</b></div>` +
      buttons(
        offerButton("archive") +
          btn("zipCopy", ic("copy", 15) + "Скопировать ZIP", "soft small") +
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
function friendSelection(visibleChecked, role = "friend") {
  const { id, revision, mods } = editorData;
  return {
    id,
    revision,
    runtime: editorData.runtime,
    role,
    mods: mods.flatMap((mod, i) => {
      const selected =
        visibleChecked !== undefined && modVisible(mod) ? visibleChecked : packRule(id, role, mod);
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
    const all = available.every((mod) => packRule(u.id, shareRole, mod));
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
              : `<input type="checkbox" data-choice="${i}" aria-label="${esc(mod.name)}" ${packRule(u.id, shareRole, mod) ? "checked" : ""}>`
            : managed
              ? "<small>Обновляет F.K.A.E-Sync</small>"
              : btn("gameToggle:" + i, mod.off ? "Включить" : "Выключить", "soft small") +
                btn("gameDelete:" + i, ic("trash-2", 15), "quiet small remove-link", "Удалить " + mod.name);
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
  const top = packPicker() + (u?.id === pack.id && u.runtimeLabel ? note(u.runtimeLabel) : "");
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
  const zip = shareRole === "zip";
  const chosen = friendSelection(undefined, shareRole).mods.length;
  const back = `<div class="section-title"><h2 class="grow">Отправить другу</h2>${btn("editPack:" + u.id, "Вернуться к модам", "soft small")}</div>`;
  if (u.error) return top + back + note(u.error, "busy-note");
  return (
    top +
    back +
    switcher(["Отправить через Tox", "Собрать ZIP"], zip ? 1 : 0, "shareRole") +
    (zip ? note("Для ZIP сохраняется отдельный выбор модов. Мир и личные настройки в архив не попадут.") : friendSteps(true)) +
    (!chosen && count ? note("Отметьте хотя бы один мод в списке ниже.") : "") +
    `<div class="action-row"><b class="grow">Выбрано · ${chosen} из ${count}</b>
    ${!chosen ? "" : zip ? btn("packZip", ic("archive", 15) + "Собрать ZIP", "primary small") : offerButton("pack")}</div>` +
    list
  );
}
