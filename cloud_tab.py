import json
import os
import threading
import webbrowser
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QFileDialog, QLineEdit, QMessageBox, QWidget

import cloud_sync as sync
import files
import tl_profile
import world_pack
from scenery import Banner
from symbols_ui import icon
from ui import box, card, label, row
from world_history import History


class ConsoleCloudSteps:
    """Shortcuts to the same session and actions as the Cloud tab."""

    def __init__(self, p, area):
        self.p = p
        layout = card(area, pad=16)
        layout.setSpacing(7)
        header = row(layout)
        label(header, "Облачный мир", "title")
        self.status = label(header, "", "ok", 1, True)
        p.btn(header, "Настройки облака", lambda: p.navigate(5), "quiet")
        self.toggle = p.btn(header, "Свернуть", self.fold, "copy")
        self.body = QWidget()
        layout.addWidget(self.body)
        body = box(self.body, gap=9)
        label(
            body,
            "1   Откройте ОБЛАКО.cmd для быстрого входа. Если панель уже открыта, начните с шага 2.",
            "meta",
            wrap=True,
        )
        actions = row(body, 6)

        def step(title, width):
            column = box(gap=5)
            actions.addLayout(column, width)
            label(column, title, "sub")
            return column

        self.refresh = p.btn(
            step("2   Проверка", 20), "Обновить статус", lambda: p.cloud.refresh.click()
        )
        self.start = p.btn(
            step("3   Запуск", 30),
            "Получить мир и запустить",
            lambda: p.cloud.take.click(),
            "primary",
        )
        self.address = f"127.0.0.1:{sync.PORT}"
        self.copy = p.btn(
            step(f"4   {self.address}", 22),
            "Копировать адрес",
            lambda: p.copy(
                self.address,
                "Адрес скопирован. В Minecraft откройте «Сетевая игра» → «Прямое подключение».",
            ),
        )
        self.stop = p.btn(
            step("5   После игры", 28),
            "Остановить и передать",
            lambda: p.cloud.finish.click(),
            "danger",
        )
        self.hint = label(body, "", "muted", wrap=True)

    def fold(self):
        expand = self.body.isHidden()
        self.body.setVisible(expand)
        self.toggle.setText("Свернуть" if expand else "Развернуть")

    def update(self, cloud):
        p = self.p
        self.start.setText(cloud.take.text())
        self.refresh.limit(cloud.refresh.reason)
        self.start.limit(
            cloud.take.reason or ("Мир уже получен на этом ПК." if cloud.live or cloud.mine else "")
        )
        self.stop.limit(
            cloud.finish.reason
            if cloud.live and p.running
            else "Передать можно только облачный мир, запущенный на этом ПК."
        )
        if p.busy:
            status, hint = "Подождите", p.busy
        elif cloud.live:
            if p.stopping:
                status, hint = (
                    "Сохранение",
                    "Не закрывайте панель до подтверждения передачи.",
                )
            elif p.ready:
                status = "Игра идёт"
                hint = "В Minecraft выберите «Сетевая игра» → «Прямое подключение» и вставьте адрес из шага 4."
                if cloud.session and cloud.session.installed:
                    hint = f"Версия TLauncher — {cloud.session.installed.name}. " + hint
            else:
                status, hint = (
                    "Запуск сервера",
                    "Дождитесь загрузки мира, затем подключитесь по адресу из шага 4.",
                )
        elif p.running:
            status, hint = (
                "Обычный сервер",
                "Сначала остановите обычный сервер на вкладке «Главная».",
            )
        elif cloud.error:
            status, hint = "Проверьте статус", cloud.error
        elif cloud.mine:
            status, hint = (
                "Сеанс не завершён",
                "Откройте «Настройки облака», чтобы проверить сохранение и повторить передачу.",
            )
        elif cloud.state.get("owner"):
            status, hint = (
                "Мир занят",
                cloud.info.text() + ". После передачи обновите статус.",
            )
        elif cloud.state:
            status = cloud.info.text()
            hint = (
                cloud.message.text()
                if cloud.published
                else "Запустите мир и дождитесь сообщения «Игра идёт»."
            )
        else:
            status, hint = (
                "Статус неизвестен",
                "Обновите статус, чтобы узнать, свободен ли мир. Для игры с друзьями включите e4mc в настройках облака.",
            )
        self.status.setText(status)
        self.hint.setText(hint)


class CloudTab:
    def __init__(self, p, area):
        self.p = p
        self.live = False
        self.shared = p.shared is not None
        self.session = p.shared
        self.state = {}
        self.mine = False
        self.saved = False
        self.error = ""
        self.published = False
        self.lock = threading.Lock()
        self.original = (files.SERVER, files.MODS, files.CONFIG, files.BACKUPS)
        area.setSpacing(13)
        banner = Banner(cloud=True)
        area.addWidget(banner)
        cover = box(banner, pad=20, gap=5)
        label(cover, "Общий мир · " + self.session.world[:8] if self.shared else "Облачный мир", "hero")
        self.info = label(cover, "Общий мир для игры по очереди", "sub", wrap=True)
        cover.addStretch()
        buttons = row(cover, 8)
        self.take = p.btn(buttons, "Получить мир и запустить", self.start_selected, "primary")
        self.take.setIcon(icon("play", "#f6f5ff"))
        self.finish = p.btn(buttons, "Остановить и передать", p.stop, "danger")
        self.retry = p.btn(buttons, "Повторить отправку", lambda: self.submit("publish"), "primary")
        self.cancel = p.btn(buttons, "Освободить без отправки", self.cancel_session, "danger")
        self.refresh = p.btn(buttons, "Обновить статус", lambda: self.submit("status"))
        buttons.addStretch()
        options = card(area, pad=14)
        options.setSpacing(8)
        name = row(options, 10)
        label(name, "Имя хоста", "sub")
        self.name = QLineEdit(placeholderText="Например Vlad")
        self.name.setMaxLength(24)
        self.name.setMaximumWidth(185)
        self.name.setText(self.session.node.name if self.shared else "Vlad")
        self.name.setReadOnly(self.shared)
        name.addWidget(self.name, 1)
        self.public = QCheckBox("Открыть для друзей через e4mc")
        self.public.setStyleSheet(
            "QCheckBox::indicator {width:14px;height:14px;border:1px solid #838393;border-radius:4px;background:#141419} QCheckBox::indicator:checked {background:#9e92ff;border:2px solid #e4ddff;}"
        )
        self.public.toggled.connect(
            lambda checked: self.public.setText(
                "Доступ через e4mc включён" if checked else "Открыть для друзей через e4mc"
            )
        )
        name.addWidget(self.public)
        name.addStretch()
        self.address = p.btn(name, "Копировать адрес", self.copy_address, "copy")
        self.address.setIcon(icon("copy"))
        self.detail = label(options, "", "meta", wrap=True)
        self.message = label(options, "", "ok", wrap=True)
        self.message.hide()
        launcher = card(area, pad=14)
        launcher.setSpacing(7)
        line = row(launcher, 8)
        label(line, "TLauncher", "sub")
        self.root = QLineEdit(placeholderText="Папка игры с каталогом versions")
        root, self.exe = tl_profile.settings()
        self.root.setText(root)
        self.root.setToolTip("Папка игры из настроек TLauncher")
        line.addWidget(self.root, 1)
        self.browse = p.btn(line, "Папка игры", self.browse_game, "copy")
        self.pick = p.btn(line, "Путь к .exe", self.pick_launcher, "copy")
        self.open = p.btn(line, "Открыть", self.open_launcher, "quiet")
        self.install_client = QCheckBox("При запуске сервера установить сборку и в TLauncher")
        self.install_client.setChecked(not self.shared)
        self.install_client.setStyleSheet(self.public.styleSheet())
        launcher.addWidget(self.install_client)
        actions = row(launcher, 8)
        self.single = p.btn(
            actions,
            "Скачать для одиночной игры",
            lambda: self.submit("copy"),
            "primary",
        )
        self.share_pack = p.btn(actions, "Опубликовать для хостов", self.confirm_pack)
        self.export_world = p.btn(actions, "Собрать .exe другу", self.build_installer, "copy")
        actions.addStretch()
        self.profile_hint = label(
            launcher,
            "Одиночная копия последнего сохранения не меняет общий мир.",
            "meta",
            wrap=True,
        )
        self.history = History(self, area)
        bottom = row(area)
        self.selection_hint = label(bottom, "", "meta", 1, wrap=True)
        self.reset = p.btn(bottom, "Сбросить выбор", self.history.reset_selection, "copy")
        if self.shared:
            self.share_pack.hide()
            self.export_world.hide()
            self.single.setText("Установить отдельную копию")
            self.profile_hint.setText("Общий запуск подтягивает все патчи. Отдельная игра не отправляет изменения.")
            if self.session.profile["main"].startswith("drive:"):
                p.btn(bottom, "Папка мира", self.open_drive, "quiet").setIcon(icon("external"))
        else:
            p.btn(bottom, "Google Drive", self.open_drive, "quiet").setIcon(icon("external"))
            p.btn(bottom, "GitHub", lambda: webbrowser.open(sync.REPO[:-4]), "quiet").setIcon(
                icon("external")
            )
        self.public.toggled.connect(self.update)
        self.name.textChanged.connect(self.update)
        self.update()

    def browse_game(self):
        path = QFileDialog.getExistingDirectory(self.p, "Папка игры TLauncher", self.root.text())
        if path:
            self.root.setText(path)
            self.save_paths()

    def save_paths(self):
        try:
            root = tl_profile.save(self.root.text(), self.exe)
            self.root.setText(str(root))
        except (OSError, ValueError) as exc:
            self.p.feedback(str(exc))
            return False
        self.update()
        return True

    def pick_launcher(self):
        path, _ = QFileDialog.getOpenFileName(self.p, "TLauncher.exe", "", "TLauncher (*.exe)")
        if path:
            self.exe = path
            self.save_paths()

    def open_launcher(self):
        if not self.exe or not Path(self.exe).is_file():
            self.pick_launcher()
        if self.exe and self.save_paths():
            try:
                os.startfile(self.exe)
            except OSError as exc:
                self.p.feedback(str(exc))

    def build_installer(self):
        import build_world

        self.p.job(
            build_world.main,
            "Собираем установщик последнего опубликованного мира и сборки…",
        )

    def confirm_pack(self):
        try:
            root = tl_profile.save(self.root.text(), self.exe)
            paths = world_pack.collect(
                root / "versions/F.K.A.E", self.original[0], self.p.manager.private
            )
        except (OSError, ValueError) as exc:
            self.p.feedback(str(exc))
            return
        dialog = QMessageBox(self.p)
        dialog.setWindowTitle("Опубликовать сборку для хостов?")
        dialog.setText(
            f"В Google Drive будут загружены файлы из versions/F.K.A.E и server ({len(paths)} шт.). "
            "Хосты установят эту сборку при следующем запуске. Моды выполняют код. "
            "Проверьте список и убедитесь, что в настройках нет личных данных."
        )
        dialog.setDetailedText("\n".join(sorted(paths)))
        dialog.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        dialog.setDefaultButton(QMessageBox.Cancel)
        if dialog.exec() == QMessageBox.Yes:
            self.submit("pack", paths)

    def accept_catalog(self, state):
        if self.p.running or self.p.busy or self.mine:
            return
        if self.state and self.state.get("at", "") > state.get("at", ""):
            return
        self.state = state
        if self.session is None:
            self.session = sync.Session()
        self.mine = self.session.owned(state)
        if self.mine:
            self.saved = (
                json.loads(self.session.ticket.read_text("utf8"))["stage"] == "ready"
                and (self.session.server / "world/level.dat").exists()
            )
        self.update()

    def open_drive(self):
        folder = (self.session.profile["main"][6:] if self.shared else
                  json.loads((files.ROOT / "poc.json").read_text("utf8"))["folder"])
        webbrowser.open("https://drive.google.com/drive/folders/" + folder)

    def update(self):
        p = self.p
        owner = self.state.get("owner")
        selected = self.history.selected
        blocked = self.history.blocked()
        self.reset.setVisible(bool(selected))
        self.take.setText(
            "Продолжить общий мир" if self.shared else
            f"Запустить мир №{selected['number']}"
            if selected and selected["number"]
            else "Получить мир и запустить"
        )
        self.selection_hint.setText(
            blocked
            or (
                f"Выбрана №{selected['number']}. После игры появится новая версия."
                if selected
                else "Снимок — весь мир. Патч — изменения одной игры." if self.shared
                else "Чтобы запустить старую версию, выберите её строку."
            )
        )
        waiting = p.busy or (
            "Остановите обычный сервер на вкладке «Главная»." if p.running and not self.live else ""
        )
        for button in (self.browse, self.pick, self.open, self.single, self.share_pack):
            button.limit(p.busy)
        self.open.setToolTip(p.busy or self.exe or "Укажите путь к TLauncher.exe")
        self.single.limit(waiting or ("Остановите сервер перед установкой." if p.running else ""))
        self.export_world.limit(waiting or ("Сначала передайте мир." if self.live else ""))
        self.share_pack.limit(
            waiting or ("Дождитесь передачи мира." if self.live or self.mine or owner else "")
        )
        self.root.setEnabled(not p.busy)
        self.install_client.setEnabled(not p.busy and not p.running)
        self.take.setVisible(not self.live and not self.mine)
        self.finish.setVisible(self.live)
        self.finish.limit("Мир сохраняется." if p.stopping else "")
        self.retry.setVisible(self.mine and not self.live and self.saved)
        self.cancel.setVisible(self.mine and not self.live)
        self.retry.limit(waiting)
        self.cancel.limit(waiting)
        self.refresh.limit(
            waiting
            or ("Сеанс уже открыт на этом ПК." if self.live else "")
            or ("Идёт обновление списка версий." if self.history.loading else "")
        )
        self.take.limit(
            waiting
            or blocked
            or (
                "Мир занят. Дождитесь передачи и обновите статус."
                if owner
                else "Введите имя хоста."
                if not self.name.text().strip()
                else ""
            )
        )
        self.address.limit(
            "Адрес появится при запуске."
            if not (self.live and p.ready or self.state.get("address"))
            else ""
        )
        self.name.setEnabled(not self.live and not waiting)
        self.public.setEnabled(not self.live and not waiting)
        if self.state:
            text = f"Сохранение №{self.state['version']}    ·    "
            if self.shared:
                text = f"Снимок №{self.state['full_version']}  ·  С патчами №{self.state['version']}  ·  "
            if owner and owner.get("from_version"):
                text = f"Сеанс из №{owner['from_version']}    ·    "
            elif selected and not owner and selected["number"]:
                text = (
                    f"Выбрана №{selected['number']}    ·    Актуальная №{self.state['version']}    ·    "
                )
            text += "Хост — " + owner["name"] if owner else "Мир свободен"
            if self.state.get("address"):
                text += "    ·    " + self.state["address"]
            self.info.setText(text)
        self.message.setVisible(bool(self.message.text()) and not self.live)
        self.detail.setText(
            (
                "Мир запущен на этом ПК. Для входа используйте 127.0.0.1:25566."
                if p.ready
                else "Идёт сохранение мира…"
                if p.stopping
                else "Запускаем сервер…"
            )
            if self.live
            else "Проверьте локальную копию перед освобождением сеанса."
            if self.mine
            else "Остановите обычный сервер, чтобы запустить облачный."
            if p.running
            else "Проверка Microsoft выключена. Передавайте адрес только друзьям."
            if self.public.isChecked()
            else "При остановке обновим мир автора. Если запись запрещена, сохраним патч на вашем Диске."
            if self.shared
            else "Отдельный мир на 127.0.0.1:25566. При остановке сохранение автоматически передаётся в Google Drive."
        )
        p.cloud_steps.update(self)

    def copy_address(self):
        self.p.copy(
            self.state.get("address") or (self.p.host if self.live else "") or "127.0.0.1:25566",
            "Адрес тестового мира скопирован.",
        )

    def start_selected(self):
        item = self.history.selected
        if not item:
            self.submit("take")
            return
        if self.history.blocked() or not self.state.get("snapshot"):
            self.p.feedback("Обновите список версий перед запуском.")
            return
        archive = sync.ArchiveChoice(item["name"], item["number"], self.state["snapshot"])
        current = self.state["version"]
        answer = QMessageBox.question(
            self.p,
            f"Запустить мир №{archive.number}?",
            f"Загрузить сохранение №{archive.number} от {item['host']} вместе с его белым списком и настройками?\n\n"
            f"После остановки результат станет общей версией №{current + 1}. "
            f"Версия №{current} и все прежние архивы сохранятся.",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if answer != QMessageBox.Yes:
            return
        if (
            self.take.reason
            or self.history.selected != item
            or self.state.get("snapshot") != archive.latest
        ):
            self.p.feedback("Состояние мира изменилось. Проверьте выбор и повторите запуск.")
            return
        self.submit("take", archive)

    def cancel_session(self):
        if (
            QMessageBox.question(
                self.p,
                "Освободить мир?",
                "Другой хост продолжит с предыдущей версии. Несохранённые в облаке изменения останутся только на этом ПК. Продолжить?",
            )
            == QMessageBox.Yes
        ):
            self.submit("release")

    def switch(self, active):
        self.live = active
        if active:
            folder = self.session.server
            files.SERVER, files.MODS, files.CONFIG, files.BACKUPS = (
                folder,
                folder / "mods",
                folder / "config/e4mc/e4mc.toml",
                self.session.saves,
            )
        else:
            files.SERVER, files.MODS, files.CONFIG, files.BACKUPS = self.original
        self.p.roster()
        self.p.reload_mods()
        self.p.reload_archives()

    def submit(self, op, archive=None):
        p = self.p
        if p.demo or p.busy or p.running:
            return
        msg = {
            "status": "Сверяем снимок и журналы сохостов…" if self.shared else "Проверяем GitHub и Google Drive…",
            "take": "Получаем мир, моды и настройки. Проверяем версию сервера…",
            "copy": "Устанавливаем копию мира и сборку в TLauncher…",
            "pack": "Загружаем сборку на Google Drive и проверяем файлы…",
            "publish": "Загружаем мир и проверяем копию. Дождитесь завершения…",
            "release": "Освобождаем сеанс…",
        }[op]
        if op == "status":
            seq = self.history.begin()
        else:
            self.history.invalidate()
        p.busy = msg
        self.error = ""
        self.published = False
        self.message.setText(msg)
        self.message.setStyleSheet("color:#a1e6d3")
        name = self.name.text().strip()
        root, exe = self.root.text(), self.exe
        install = self.install_client.isChecked()
        p.controls()
        p.reset_feedback()

        def work():
            try:
                with self.lock:
                    if self.session is None:
                        self.session = sync.Session()
                    s = self.session
                    if op == "take":
                        game = tl_profile.save(root, exe) if install else None
                        if self.shared:
                            state = s.take(name, archive, game, prepare=True)
                        else:
                            sync.prepare(s.node)
                            state = s.take(name, archive, game)
                    elif op == "copy":
                        state = s.copy_latest(tl_profile.save(root, exe))
                    elif op == "pack":
                        state = world_pack.publish(s, archive)
                    elif op == "status":
                        state = s.status()
                        if self.shared:
                            rows = s.rows()
                        else:
                            publications = s.git.publications("FETCH_HEAD") if state.get("snapshot") else {}
                            rows = sync.version_rows(s.drive.versions(), publications, state.get("snapshot"))
                    elif op == "publish":
                        state = s.publish()
                    else:
                        state = s.release()
                result = (op, state)
            except Exception as exc:
                result = (op, exc)
            p.events.put(("cloud", result))
            if op == "status":
                catalog = result[1] if isinstance(result[1], Exception) else (state, rows)
                p.events.put(("history", (seq, catalog)))

        threading.Thread(target=work, daemon=True).start()

    def announced(self, host):
        def work():
            try:
                with self.lock:
                    if self.live and self.p.host == host:
                        self.session.announce(host)
            except Exception as exc:
                self.p.events.put(("cloud_info", "Публикация адреса не удалась. " + str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def done(self, op, result):
        p = self.p
        p.busy = ""
        p.reset_feedback()
        if isinstance(result, Exception):
            p.closing = False
            self.error = str(result) + " Обновите статус перед повтором."
            self.message.setText(self.error)
            self.message.setStyleSheet("color:#ffbd94")
            p.note(self.message.text())
            p.controls()
            return
        self.state = result
        self.published = op == "publish"
        self.mine = self.session.owned(result)
        self.saved = (
            self.mine
            and json.loads(self.session.ticket.read_text("utf8"))["stage"] == "ready"
            and (self.session.server / "world/level.dat").exists()
        )
        text = {
            "status": "Снимок и журналы проверены." if self.shared else "Подключены GitHub и Google Drive.",
            "take": "Мир получен. Запуск сервера…",
            "copy": "Копия установлена. Выберите новую версию в TLauncher и откройте «Одиночная игра».",
            "pack": "Сборка проверена и опубликована. Она доступна при следующем получении мира.",
            "publish": "Копия проверена. Теперь мир может получить другой хост.",
            "release": "Мир освобождён без изменения облачной версии.",
        }[op]
        if self.shared and op == "publish":
            text = {
                "world": "Обновлён полный мир автора.",
                "patch": "Патч сохранён в вашем журнале. Следующий хост получит изменения.",
                "unchanged": "Сеанс закрыт без изменений.",
            }[result["mode"]]
        if op in ("take", "copy") and self.session.installed:
            hint = f"Выберите в TLauncher версию {self.session.installed.name}. Если лаунчер открыт, перезапустите его."
            self.profile_hint.setText(hint)
            text += " " + hint
        self.message.setText(text)
        p.note(text)
        if op == "take":
            self.history.reset_selection()
            self.switch(True)
            import mc_install
            p.public = self.public.isChecked() and bool(mc_install.relay_file(self.session.server))
            p.modes.button(0 if p.public else 1).setChecked(True)
            if self.public.isChecked() and not p.public:
                p.note("У этой сборки нет e4mc. Общий мир запускается только на этом ПК.")
            p.start()
            if not p.running:
                self.switch(False)
                self.submit("release")
            elif p.stack.currentIndex() == 5:
                p.navigate(0)
        p.controls()
        if self.shared and op in ("publish", "release"):
            self.history.done(self.history.sequence, (result, self.session.rows()))
        elif not p.closing and op in ("publish", "release") and p.stack.currentIndex() == 5:
            self.history.load(force=True)
        if p.closing and op == "publish":
            p.close()
