"""Host and guest dialogs for opening a friend's Minecraft world."""

import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

import desktop_packs
import game_client
import invite_pack
import join_compat
import mc_install
import mc_runtime as mc
import tl_profile
import tox_mod_files
from tox_social import check, tag


def label(text):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setWordWrap(True)
    return widget


def choose_offer(panel, server, client):
    active = desktop_packs.jars(server)
    server_mods = [
        path for path in active if not path.name.casefold().startswith("e4mc-")
    ]
    installed = {path.name.casefold() for path in server_mods}
    client_mods = [
        path
        for path in (desktop_packs.jars(client) if client else [])
        if path.name.casefold() not in installed
        and not path.name.casefold().startswith("e4mc-")
    ]
    if not server_mods and not client_mods:
        return [], []
    dialog = QDialog(panel)
    dialog.setWindowTitle("Сборка для приглашённых")
    dialog.resize(640, 430)
    layout = QVBoxLayout(dialog)
    layout.addWidget(
        label(
            "Укажите обязательные моды. Необязательные игроки смогут выбрать перед входом."
        )
    )
    table = QTableWidget(len(server_mods) + len(client_mods), 2)
    table.setHorizontalHeaderLabels(["Мод", "Для игроков"])
    table.horizontalHeader().setStretchLastSection(True)
    table.setColumnWidth(0, 360)
    layout.addWidget(table)
    choices = []
    for i, path in enumerate(server_mods + client_mods):
        item = QTableWidgetItem(path.name)
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        table.setItem(i, 0, item)
        role = QComboBox()
        if path in server_mods:
            role.addItem("Обязательный", "required")
            role.addItem("Необязательный", "optional")
            role.addItem("Только сервер", "")
        else:
            role.addItem("Личный", "")
            role.addItem("Необязательный", "optional")
        role.setAccessibleName(path.name)
        table.setCellWidget(i, 1, role)
        choices.append((path, role))
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText("Опубликовать")
    buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if not dialog.exec():
        return None
    return (
        [path for path, role in choices if role.currentData() == "required"],
        [path for path, role in choices if role.currentData() == "optional"],
    )


class RemoteJoin(QObject):
    prepared = Signal(str, object)
    progress = Signal(str, str)
    profiles_ready = Signal(object, object)

    def __init__(self, desktop):
        super().__init__(desktop)
        self.ui = desktop
        self.pending = None
        self.dialog = None
        self.job = None
        self.cancel_download = None
        self.target = None
        self.token = None
        self.rows = None
        self.scan = None
        self.matches = {}
        self.deadline = QTimer(self, singleShot=True)
        self.deadline.timeout.connect(self.request_timeout)
        self.prepared.connect(self.start)
        self.progress.connect(self.download_status)
        self.profiles_ready.connect(self.show_profiles)

    def download_status(self, token, message):
        if self.job == token and self.dialog and self.rows is not None:
            self.status.setText(message)

    def approved(self, peer, mid):
        card = self.ui.net.state["servers"].get(peer, {})
        return next(
            (
                row
                for row in self.ui.net.state["events"]
                if row["peer"] == peer
                and row["id"] == mid
                and row["kind"] == "join"
                and row["sent"]
                and row["state"] == "accepted"
                and row["game"] == card.get("id")
                and row.get("host")
            ),
            None,
        )

    def begin_request(self, peer, game, nick):
        # The worker may deliver a snapshot from before the second request.
        previous = {row["id"] for row in self.ui.net.state["events"]
                    if row["peer"] == peer and row["sent"] and row["kind"] == "join"}
        self.pending = peer, game, nick, previous

    def observe(self):
        if self.pending and not self.dialog and not self.job:
            peer, game, nick, previous = self.pending
            event = next(
                (
                    row
                    for row in self.ui.net.state["events"]
                    if row["peer"] == peer
                    and row["kind"] == "join"
                    and row["sent"]
                    and row["game"] == game
                    and row["nick"] == nick
                    and row["id"] not in previous
                ),
                None,
            )
            if event and event.get("host"):
                self.pending = None
                try:
                    self.show(peer, event["id"])
                except ValueError as exc:
                    self.ui.notice.emit(str(exc))
            elif event and event["state"] in ("expired", "closed", "denied"):
                self.pending = None
        if self.dialog and not self.approved(*self.target):
            self.stop_scan()
            self.status.setText(
                "Сеанс завершён или хост отменил доступ. Запросите вход заново."
            )
            self.rows = self.token = None
            self.deadline.stop()
            if self.cancel_download:
                self.cancel_download.set()
            self.enable_actions(False)
            self.retry.setEnabled(False)
            return
        result = self.ui.net.state.get("packResult")
        if (
            not self.dialog
            or self.token is None
            or not result
            or self.token != result["id"]
        ):
            return
        self.token = None
        self.deadline.stop()
        self.rows = result.get("mods")
        if self.rows is None:
            self.status.setText(result["error"])
            self.retry.setEnabled(True)
            return
        try:
            self.runtime = join_compat.check_host(
                result.get("env"),
                self.ui.net.state["servers"][self.target[0]]["version"],
            )
        except (ValueError, OSError) as exc:
            self.rows = None
            self.status.setText(str(exc))
            self.retry.setEnabled(True)
            return
        self.details.setText(join_compat.describe(result["env"]))
        self.mods.clear()
        self.mods.setVisible(bool(self.rows))
        self.dialog.resize(self.dialog.width(), 480 if self.rows else 310)
        for name, digest, mandatory in self.rows:
            item = QListWidgetItem(name + (" · обязательный" if mandatory else ""))
            item.setData(Qt.UserRole, digest)
            if not mandatory:
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Unchecked)
            self.mods.addItem(item)
        self.mod_note = "Обязательные моды" if self.rows else "Хост не требует дополнительных модов."
        if any(not mandatory for _, _, mandatory in self.rows):
            self.mod_note = "Выбранные дополнения установятся только в отдельную сборку."
        self.status.setText(self.mod_note)
        self.find_profiles()
        self.enable_actions(True)

    def stop_scan(self):
        if self.scan is not None:
            self.scan.set()
            self.scan = None

    def find_profiles(self):
        self.profile_hint.setText("Ищем подходящую сборку на этом компьютере…")
        prefs = self.ui.library.prefs
        packs = prefs["packs"]
        registered = list(packs.values())
        active = packs.get(prefs["activePack"])
        rows, runtime = self.rows, self.runtime
        scan = self.scan = threading.Event()

        def run():
            try:
                result = invite_pack.match_profiles(
                    registered, Path(active) if active else None,
                    Path(tl_profile.settings()[0]) / "versions", rows, runtime, scan.is_set,
                )
            except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
                result = exc
            if not scan.is_set():
                self.profiles_ready.emit(scan, result)

        threading.Thread(target=run, daemon=True).start()

    def show_profiles(self, scan, result):
        if scan is not self.scan or not self.dialog or self.rows is None:
            return
        self.scan = None
        if not self.approved(*self.target):
            self.observe()
            return
        if isinstance(result, Exception):
            self.profile_hint.setText(f"Не удалось найти сборки. {result}")
            self.retry.setEnabled(not self.job)
            return
        self.matches = {m.path: m for m in result}
        with QSignalBlocker(self.profiles):
            for match in result:
                suffix = "есть личные моды" if match.extras else "подходит"
                if match.error:
                    suffix = "не подходит"
                self.profiles.addItem(f"{match.path.name} · {suffix}", match.path)
                self.profiles.setItemData(
                    self.profiles.count() - 1, str(match.path), Qt.ToolTipRole
                )
            if result and not result[0].error:
                self.profiles.setCurrentIndex(1)
        if not self.job:
            self.enable_actions(True)

    def show(self, peer, mid):
        event = self.approved(peer, mid)
        check(event, "Хост ещё не подтвердил вход или завершил игру.")
        card = self.ui.net.state["servers"][peer]
        join_compat.check_game(card["version"])
        if self.dialog:
            check(
                self.target == (peer, mid), "Закройте окно входа на предыдущий сервер."
            )
            self.dialog.raise_()
            self.dialog.activateWindow()
            return
        check(not self.job, "Дождитесь окончания подготовки предыдущей сборки.")
        self.target = (peer, mid)
        self.rows = None
        self.dialog = dialog = QDialog(self.ui.p)
        dialog.setWindowTitle("Вход в игру")
        dialog.setObjectName("guestJoin")
        dialog.setStyleSheet("""
            QDialog#guestJoin {background:#19191d}
            QComboBox {background:#26262d; border:1px solid #494951; border-radius:6px; padding-left:10px}
            QComboBox QAbstractItemView {background:#26262d; selection-background-color:#494473}
            QPushButton#primary:disabled {background:#292932; color:#aaaab5; border-color:#393942}
            QListWidget::indicator:unchecked {border:1px solid #898994; border-radius:3px}
            QListWidget::indicator:checked {background:#7065de; border:1px solid #c4beff; border-radius:3px}
        """)
        dialog.resize(660, 310)
        dialog.finished.connect(self.closed)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        title = label(f"{card['title']} · Игрок {event['nick']}")
        title.setObjectName("title")
        layout.addWidget(title)
        self.details = label("")
        self.details.setObjectName("muted")
        layout.addWidget(self.details)
        play = QHBoxLayout()
        self.profiles = QComboBox()
        self.profiles.setMinimumHeight(36)
        self.profiles.setAccessibleName("Своя сборка")
        self.profiles.currentIndexChanged.connect(self.profile_changed)
        play.addWidget(self.profiles, 1)
        self.local = QPushButton("Играть")
        self.local.setObjectName("primary")
        self.local.setMinimumSize(120, 36)
        self.local.setDefault(True)
        self.local.clicked.connect(lambda: self.prepare(self.profiles.currentData()))
        play.addWidget(self.local)
        layout.addLayout(play)
        self.profile_hint = label("")
        layout.addWidget(self.profile_hint)
        self.status = label("")
        layout.addWidget(self.status)
        self.mods = QListWidget()
        self.mods.setAccessibleName("Моды предлагаемой сборки")
        layout.addWidget(self.mods, 1)
        self.download = QPushButton("Подготовить отдельную сборку и войти")
        self.download.clicked.connect(lambda: self.prepare(None))
        self.download.setAutoDefault(False)
        layout.addWidget(self.download)
        actions = QHBoxLayout()
        self.retry = QPushButton("Проверить заново")
        self.retry.setAutoDefault(False)
        self.retry.clicked.connect(self.request)
        actions.addWidget(self.retry)
        address = QPushButton("Скопировать адрес")
        address.setAutoDefault(False)
        address.clicked.connect(self.copy)
        actions.addWidget(address)
        layout.addLayout(actions)
        dialog.show()
        self.request()

    def request(self):
        self.stop_scan()
        self.matches.clear()
        with QSignalBlocker(self.profiles):
            self.profiles.clear()
            self.profiles.addItem("Выберите свою сборку", None)
        self.rows = None
        self.mods.clear()
        self.mods.hide()
        self.details.clear()
        self.profile_hint.clear()
        self.enable_actions(False)
        event = self.approved(*self.target)
        if not event or not self.ui.net.worker:
            self.status.setText("Сеанс уже недоступен.")
            return
        self.status.setText(
            "Проверяем версии игры, загрузчика и Java. Получаем список модов…"
        )
        self.token = tag()
        self.deadline.start(240_000)
        self.ui.net.worker.submit("packRequest", *self.target, self.token)

    def request_timeout(self):
        if self.dialog and self.token:
            self.token = None
            self.status.setText(
                "Список модов пока недоступен. Проверьте подключение Tox."
            )
            self.retry.setEnabled(True)

    def copy(self):
        event = self.approved(*self.target)
        if event:
            self.ui.p.copy(event["host"], "Адрес скопирован.")

    def profile_changed(self):
        if self.rows is not None and not self.job:
            self.status.setText(self.mod_note)
            self.enable_actions(True)

    def enable_actions(self, ready):
        match = self.matches.get(self.profiles.currentData())
        if ready and self.scan is None:
            if not match:
                hint = (
                    "Выберите сборку из списка."
                    if any(not m.error for m in self.matches.values())
                    else "Подходящей сборки нет. Подготовьте отдельную сборку для этой игры."
                )
            elif match.error:
                hint = match.error
            elif match.extras:
                hint = "Обязательные моды на месте. После нажатия «Играть» проверим личные моды через Modrinth."
            else:
                hint = "Сборка подходит. Нажмите «Играть», чтобы подключиться к серверу."
            self.profile_hint.setText(hint)
        elif not ready:
            self.profile_hint.clear()
        self.local.setEnabled(ready and match is not None and not match.error)
        self.download.setEnabled(ready)
        self.profiles.setEnabled(ready and bool(self.matches))
        self.mods.setEnabled(ready)
        self.retry.setEnabled(ready and self.scan is None)

    def closed(self):
        self.stop_scan()
        dialog, self.dialog = self.dialog, None
        self.token = None
        self.deadline.stop()
        if self.cancel_download:
            self.cancel_download.set()
        self.target = None
        self.rows = None
        dialog.deleteLater()

    def prepare(self, profile):
        if self.job or self.rows is None:
            return
        event = self.approved(*self.target)
        if not event:
            self.status.setText("Хост завершил сеанс.")
            return
        try:
            join_compat.check_host(
                self.runtime.wire(), self.ui.net.state["servers"][self.target[0]]["version"]
            )
        except ValueError as exc:
            self.status.setText(str(exc))
            self.enable_actions(False)
            return
        selected = {
            self.mods.item(i).data(Qt.UserRole)
            for i in range(self.mods.count())
            if self.mods.item(i).checkState() == Qt.Checked
        }
        self.enable_actions(False)
        self.status.setText(
            "Проверяем сборку…"
            if profile
            else "Скачиваем моды и готовим отдельный профиль…"
        )
        token = self.job = tag()
        cancelled = self.cancel_download = threading.Event()
        rows, address, nick = self.rows, event["host"], event["nick"]
        peer, ref = self.target
        worker = self.ui.net.worker

        def update(message):
            self.progress.emit(token, message)

        def fetch_peer(name, digest, path):
            if not worker:
                return "Tox отключён."
            return tox_mod_files.download(
                worker, peer, ref, digest, path, cancelled,
                lambda received, total: update(
                    f"Получаем {name} по Tox · {received / total:.0%}"
                ),
            )

        runtime = self.runtime

        def run():
            try:
                update(f"Проверяем Java {runtime.java}…")
                mc_install.java(runtime.java)
                if profile:
                    runtime.match(mc.detect(profile, legacy=False))
                    invite_pack.check_profile(profile, rows, runtime)
                    folder = profile
                else:
                    folder = invite_pack.install(
                        tl_profile.settings()[0], rows, selected,
                        fetch_peer=fetch_peer, runtime=runtime, progress=update, cancelled=cancelled.is_set,
                    )
                update("Готовим " + runtime.label + "…")
                result = folder, game_client.prepare(folder, nick, address, runtime), address
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                RuntimeError,
                subprocess.SubprocessError,
            ) as exc:
                result = exc
            self.prepared.emit(token, result)

        threading.Thread(target=run, daemon=True).start()

    def start(self, token, result):
        if token != self.job:
            return
        self.job = None
        self.cancel_download = None
        if not self.dialog or not self.target or self.rows is None:
            return
        if not self.approved(*self.target):
            self.observe()
            return
        try:
            if isinstance(result, Exception):
                self.status.setText(str(result) or game_client.INSTALL_HINT)
                self.enable_actions(True)
                self.profile_hint.clear()
                return
            folder, args, address = result
            event = self.approved(*self.target)
            check(
                event and event["host"] == address,
                "Хост завершил сеанс или сменил адрес.",
            )
            join_compat.check_host(
                self.runtime.wire(), self.ui.net.state["servers"][self.target[0]]["version"]
            )
            join_compat.check_java(self.runtime)
            process = self.ui.client.process
            check(not process or process.poll() is not None, "Minecraft уже запущен.")
            self.ui.client.process = game_client.launch(
                folder,
                args,
                self.ui.library.home / "guest-client.log",
            )
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.setText(str(exc) or game_client.INSTALL_HINT)
            self.enable_actions(True)
        else:
            self.dialog.accept()
            self.ui.notice.emit("Minecraft запущен с адресом друга.")
