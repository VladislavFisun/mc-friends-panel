// The bridge keeps the full manifest. The web view can only request a listed ID.
let catalog = null, catalogFilter = 0, catalogQuery = "", downloadJob = null;
const catalogTabs = (i) => switcher(["Скачать версию", "Из папки"], i, "packSource");
const catalogKinds = ["Все", "Fabric", "Forge", "NeoForge", "Quilt", "Проверено локально"];

function catalogDialog(refresh = false) {
  if (downloadJob) return catalogProgress(downloadJob.step);
  dialog("catalog", heading("Добавить сборку") + catalogTabs(0) +
    '<div id="catalog-body" class="catalog-body"></div>', true);
  if (!refresh && catalog && !catalog.error) return renderCatalog();
  $("#catalog-body").innerHTML =
    '<div class="catalog-loading">' + ic("loader-circle", 19) +
    'Проверяем версии Minecraft и доступность e4mc…</div>';
  send("catalogLoad", { refresh });
}

function catalogReceived(raw) {
  const result = JSON.parse(raw);
  if (result.installed || result.installError) {
    const job = downloadJob;
    downloadJob = null;
    if (modal === "catalogProgress") {
      if (result.installed) closeModal();
      else if (job) catalogConfirm(job.index, job.name, result.installError);
    } else if (result.installError) toast(result.installError);
    return;
  }
  catalog = result;
  if (modal === "catalog") renderCatalog();
}

function renderCatalog() {
  const box = $("#catalog-body");
  if (!box) return;
  if (catalog.error) {
    box.innerHTML = note(catalog.error) + buttons(btn("catalogRefresh", "Повторить", "soft small"));
    return;
  }
  box.innerHTML =
    '<p class="copy">Выберите версию для игры с друзьями. Сборки с несовместимым e4mc помечены «Только на ПК».</p>' +
    '<div class="catalog-tools">' + search("Версия или загрузчик", catalogQuery, "catalog-query") +
    ib("catalogRefresh", "refresh-cw", "Обновить каталог", "soft") + '</div>' +
    '<div class="catalog-kinds">' + switcher(catalogKinds, catalogFilter, "catalogKind") + '</div>' +
    (catalogFilter === 5 ? note("Проверены установка, вход в мир и смешанная сборка с модами на одном ПК. e4mc и вход из другой сети не проверялись.") : "") +
    (catalog.warning ? note(catalog.warning) : "") +
    '<div id="catalog-list" class="pack-list"></div><small id="catalog-summary"></small>';
  $("#catalog-query").oninput = (e) => {
    catalogQuery = e.target.value;
    catalogRows();
  };
  catalogRows();
}

function catalogRows() {
  const parts = catalogQuery.trim().toLowerCase().split(/\s+/);
  const rows = catalog.rows.map((r, index) => ({...r, index})).filter(({runtime: [game, loader, version, java], localQA}) =>
    (catalogFilter === 5 ? localQA === true : !catalogFilter || loader === catalogKinds[catalogFilter]) &&
    parts.every(p => [game, loader, version, "Java " + java].join(" ").toLowerCase().includes(p)));
  $("#catalog-list").innerHTML = rows.map(({runtime: [game, loader, version, java], relay, index, localQA, localOnly}) =>
    `<button class="catalog-row" data-a="catalogPick:${index}">
      <span class="catalog-cube">${ic("box", 19)}</span>
      <span class="grow"><b>Minecraft ${esc(game)}</b><small>${esc(loader)} ${esc(version)} · Java ${java}${localQA === true ? " · Проверено локально" : ""}</small></span>
      <span class="catalog-relay">${localOnly ? "Только на ПК" : ic("check", 14) + " e4mc " + esc(relay.split("-")[0])}</span>
      ${ic("chevron-right", 16)}</button>`).join("") || empty("Нет подходящих версий");
  $("#catalog-summary").textContent = "Показано " + rows.length + " из " + catalog.rows.length +
    " · Проверено профилей TLauncher — " + catalog.checked;
}

function catalogConfirm(index, customName, error) {
  const row = catalog.rows[index];
  if (!row) return;
  const [game, loader, version, java] = row.runtime;
  dialog("catalogConfirm",
    heading("Новая сборка") +
    input("Название сборки", "catalog-name", customName ?? loader + " " + game, 60) +
    '<div class="catalog-details">' + pair("Minecraft Java", esc(game)) + pair("Загрузчик", esc(loader + " " + version)) +
    pair("Для запуска", "Java " + java) + pair("На сервере", row.localOnly ? "Только на ПК" : "e4mc " + esc(row.relay.split("-")[0])) + '</div>' +
    '<p class="copy">Панель скачает игру и подготовит сервер. Сборка появится в списке с пустой папкой mods. Затем можно добавить моды и нажать «Создать сервер». Файлы лаунчера останутся без изменений.</p>' +
    (row.localOnly ? note("e4mc вызывает сбой при входе на этой версии. Сервер будет создан без туннеля.") : "") +
    (error ? note(error, "remove-link") : "") +
    buttons(btn("catalogBack", "Назад", "quiet") +
      btn("catalogCreate:" + index, ic("download", 16) + "Скачать и создать", "primary")), true);
}

function catalogStart(index) {
  if (downloadJob) return;
  const name = $("#catalog-name").value.trim();
  if (!name) return toast("Введите название сборки.");
  if (state.busy || state.running || state.cloud) return toast(state.busy || "Сначала завершите сессию.");
  downloadJob = { index, name, step: "Готовим сборку" };
  catalogProgress(downloadJob.step);
  send("catalogCreate", { id: catalog.rows[index].id, name });
}

function catalogProgress(step) {
  if (!downloadJob) return;
  downloadJob.step = step;
  if (modal === "catalogProgress") {
    $("#catalog-step").textContent = step + "…";
    return;
  }
  dialog("catalogProgress", heading("Установка · " + esc(downloadJob.name)) +
    '<div class="catalog-loading">' + ic("loader-circle", 20) + '<span id="catalog-step">' + esc(step) +
    '…</span></div><p class="copy">Первая загрузка может занять несколько минут. Окно можно свернуть. Оставьте F.K.A.E открытым до завершения установки.</p>' +
    buttons(btn("close", "Свернуть", "soft small")));
}
