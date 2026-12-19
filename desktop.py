"""Embedded local desktop UI. Only typed panel operations cross the Qt channel."""

import json
import os
import re
import secrets
import subprocess
import sys
import threading
from functools import partial
from pathlib import Path

from PySide6.QtCore import (
    QFile,
    QIODevice,
    QMimeData,
    QObject,
    Qt,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QGuiApplication
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QFileDialog, QMessageBox

import desktop_packs
import files
import mod_manager
from desktop_admin import Management
from desktop_client import ClientSession
from desktop_state import Library, connect_drive, drive_configured
from tox_social import NICK, check, clean, labels


def document():
    root = files.ROOT / "design"
    src = root / "src"
    assets = root / "assets"
    channel = QFile(":/qtwebchannel/qwebchannel.js")
    if not channel.open(QIODevice.ReadOnly):
        raise RuntimeError("Qt WebChannel недоступен.")
    html = (src / "template.html").read_text("utf8")
    html = html.replace("Прототип", "Панель").replace("data:;", "data: 'self';")
    for marker, value in {
        "STYLE": (src / "style.css").read_text("utf8")
        + (src / "desktop.css").read_text("utf8")
        + (src / "management.css").read_text("utf8"),
        "ICONS": (assets / "icons.json").read_text("utf8"),
        "COMMON": bytes(channel.readAll()).decode()
        + "\n"
        + (src / "common.js").read_text("utf8"),
        "APP": (src / "management.js").read_text("utf8")
        + "\n"
        + (src / "pack_editor.js").read_text("utf8")
        + "\n"
        + (src / "desktop.js").read_text("utf8"),
        "INTER": (assets / "inter.LICENSE").read_text("utf8"),
        "LUCIDE": (assets / "lucide.LICENSE").read_text("utf8"),
    }.items():
        html = html.replace("__" + marker + "__", value)
    for name in ("latin.woff2", "cyrillic.woff2", "worlds.png", "valley.png"):
        html = html.replace(
            "__" + name + "__", "sunset.png" if name.endswith(".png") else name
        )
    return html, QUrl.fromLocalFile(str(assets) + "/")


class LocalPage(QWebEnginePage):
    initial = True

    def acceptNavigationRequest(self, url, kind, main):
        if (
            self.initial
            and main
            and url.scheme() == "data"
            and kind == self.NavigationType.NavigationTypeTyped
        ):
            self.initial = False
            return True
        return False

    def createWindow(self, kind):
        return None


class Desktop(QObject):
    changed = Signal(str)
    notice = Signal(str)
    finished = Signal(str, object)
    coverChosen = Signal(str)
    packChoices = Signal(str)
    packReady = Signal(str)
    zipReady = Signal(str)
    allowNick = Signal(str)

    def __init__(self, panel, library=None, *, auto_network=True):
        super().__init__(panel)
        self.p = panel
        self.net = panel.network
        self.library = library or Library(
            files.ROOT / "server", files.ROOT / "cloud-local/desktop"
        )
        self.base = panel.cloud.original
        self.tools = Management(panel)
        self.client = ClientSession(self)
        self.archives = {}
        self.route = 0
        self.after_stop = None
        self.last = None
        self.section = "servers" if "--tox" in sys.argv else "home"
        self.view = QWebEngineView(panel)
        self.page = LocalPage(self.view)
        self.view.setPage(self.page)
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        self.view.setAcceptDrops(False)
        for option in (
            "LocalContentCanAccessRemoteUrls",
            "JavascriptCanOpenWindows",
            "JavascriptCanAccessClipboard",
            "LocalStorageEnabled",
            "AllowRunningInsecureContent",
        ):
            self.page.settings().setAttribute(
                getattr(QWebEngineSettings, option), False
            )
        self.channel = QWebChannel(self.page)
        self.channel.registerObject("panel", self)
        self.page.setWebChannel(self.channel)
        panel.screens.addWidget(self.view)
        screen = panel.screen().availableGeometry()
        panel.resize(min(1440, screen.width() - 48), min(967, screen.height() - 64))
        self.finished.connect(self.done)
        self.poller = QTimer(self, interval=600)
        self.poller.timeout.connect(self.sync)
        self.poller.start()
        self.drive = drive_configured()
        nickname = self.library.prefs["nick"] or self.net.name.text()
        try:
            nickname = clean(nickname.strip())
        except (ValueError, AttributeError):
            nickname = "Player_" + secrets.token_hex(3)
        if self.library.prefs["nick"] != nickname:
            self.library.save(nick=nickname)
        self.net.name.setText(nickname)
        if self.active != "main":
            self.select(self.active)
        self.home()
        if auto_network:
            self.net.set_automatic(self.library.prefs["autoTox"])
        self.view.loadFinished.connect(self.loaded)
        self.view.renderProcessTerminated.connect(lambda *_: self.loaded(False))
        self.view.setHtml(*document())

    def loaded(self, ok):
        if not ok:
            QMessageBox.warning(
                self.p,
                "F.K.A.E",
                "Не удалось загрузить интерфейс. Перезапустите панель.",
            )

    @property
    def active(self):
        return self.library.prefs["active"]

    def manage(self, index, refresh=True, world_mods=False):
        check(type(index) is int and 0 <= index < 8)
        self.section = "servers" if index == 7 else "manage"
        self.route += 1
        self.tools.index = None if index == 7 else index
        self.tools.world_mods = index == 2 and world_mods
        self.p.navigate(index, refresh=refresh)
        self.sync()

    def home(self):
        self.p.screens.setCurrentWidget(self.view)
        self.net.browsing = True
        self.net.navigation(-1)
        self.last = None
        self.view.setFocus()

    def idle(self):
        check(
            not self.p.running and not self.p.busy and not self.p.in_cloud,
            "Сначала завершите сессию и дождитесь сохранения.",
        )

    def select(self, key):
        self.idle()
        folder = self.library.server(key)
        paths = (
            self.base
            if key == "main"
            else (
                folder,
                folder / "mods",
                folder / "config/e4mc/e4mc.toml",
                folder.parent / "backups",
            )
        )
        self.library.save(active=key)
        self.p.cloud.original = paths
        self.p.cloud.switch(False)
        self.p.failed = False
        self.p.controls()

    def snapshot(self):
        p, n = self.p, self.net
        state = n.state
        people = state["people"]
        tags = labels(people)
        prefs = self.library.prefs
        worlds = [self.library.describe(key) for key in self.library.worlds]
        active = self.active
        if p.in_cloud:
            active = "cloud"
            worlds.append(
                dict(
                    id=active,
                    title="Общий мир",
                    art=prefs["cloudArt"]
                    if self.library.valid_art(prefs.get("cloudArt"))
                    else 0,
                    saved=True,
                    mods=sorted(f.name for f in files.MODS.glob("*.jar")),
                )
            )
        return dict(
            section=self.section,
            route=self.route,
            tools=self.tools.snapshot(),
            versions=self.tools.versions(),
            custom=self.library.custom,
            coverBase=QUrl.fromLocalFile(str(self.library.covers) + "/").toString(
                QUrl.FullyEncoded
            ),
            prefs={**prefs, "nick": n.name.text()},
            client=self.client.snapshot(),
            worlds=worlds,
            active=active,
            busy=p.busy,
            running=p.running,
            ready=p.ready,
            stopping=p.stopping,
            failed=p.failed,
            online=p.public,
            tunnel=bool(p.host and p.ready),
            players=getattr(p, "players_text", "") if p.ready else "",
            cloud=p.in_cloud,
            drive=self.drive,
            service=bool(n.worker),
            automatic=n.automatic,
            retrying=n.retry.isActive(),
            network=state["network"],
            coverage=state["coverage"],
            error=n.alert,
            key=state["key"],
            people={k: dict(v, tag=tags[k]) for k, v in people.items()},
            servers=state["servers"],
            events=[
                {
                    **{k: v for k, v in e.items() if k != "host"},
                    "approved": bool(e.get("host")),
                }
                for e in state["events"]
            ],
            game=state["game"],
            audience=n.audience,
            available=bool(n.available() and state["key"]),
            reason=n.server_hint.text(),
        )

    def sync(self):
        if self.p.screens.currentWidget() != self.view:
            return
        data = json.dumps(self.snapshot(), ensure_ascii=False)
        if self.last != data:
            self.last = data
            self.changed.emit(data)

    def work(self, op, fn, description):
        if op in ("packEdit", "zip"):
            check(
                not self.p.busy and not self.p.stopping,
                "Дождитесь завершения операции.",
            )
        else:
            self.idle()
        self.p.busy = description
        self.p.controls()

        def run():
            try:
                result = fn()
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                AttributeError,
                RuntimeError,
                subprocess.SubprocessError,
            ) as exc:
                result = exc
            self.finished.emit(op, result)

        threading.Thread(target=run, daemon=True).start()

    def preview_pack(self, key, request):
        profile = self.library.pack(key)

        def read():
            try:
                details = desktop_packs.preview(profile)
            except (
                OSError,
                ValueError,
                RuntimeError,
                TypeError,
                AttributeError,
            ) as exc:
                details = {"error": str(exc), "mods": []}
            self.packReady.emit(json.dumps(dict(id=key, request=request, **details)))

        threading.Thread(target=read, daemon=True).start()

    def done(self, op, result):
        self.p.busy = ""
        self.p.controls()
        if isinstance(result, Exception):
            self.notice.emit(str(result))
        elif op == "packEdit":
            self.tools.pack_revision += 1
            self.notice.emit(result)
        elif op == "zip":
            self.archives[result.name] = result
            self.zipReady.emit(result.name)
        elif op == "create":
            self.library.refresh()
            self.select(result)
            if self.library.worlds[result].get("pack"):
                self.tools.index = None
                self.p.stack.setCurrentIndex(0)
                self.section = "home"
                self.route += 1
            self.notice.emit("Сервер создан. Для запуска выберите режим игры.")
        else:
            self.drive = drive_configured()
            self.notice.emit("Вход в Google Drive выполнен.")
        self.sync()

    def stopped(self):
        self.client.reset()
        if self.after_stop:
            task, self.after_stop = self.after_stop, None
            if self.p.world_saved and not self.p.failed and not self.p.closing:
                self.work("create", task, "Копируем сохранённый мир…")
            else:
                self.notice.emit("Сохранение не подтверждено. Копия не создана.")

    @Slot(str)
    def command(self, raw):
        try:
            check(len(raw) < 4096)
            data = json.loads(raw)
            self.perform(data.pop("op"), data)
            self.sync()
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            OSError,
            RuntimeError,
        ) as exc:
            self.notice.emit(str(exc))

    def perform(self, op, data):
        p, n, lib = self.p, self.net, self.library
        key = data.get("id")
        prefs = lib.prefs
        if op == "init":
            self.last = None
        elif op == "manage":
            self.manage(key, world_mods=data.get("worldMods") is True)
        elif op == "leave":
            self.tools.index = None
            self.section = "home"
            self.p.stack.setCurrentIndex(0)
        elif op == "tool":
            self.tools.perform(data)
        elif op == "packScan":
            folder = Path(self.tools.versions()["path"])
            choices = [
                dict(name=name, added=lib.pack_id(folder / name))
                for name in self.tools.profiles()
            ]
            self.packChoices.emit(json.dumps(dict(path=str(folder), choices=choices)))
        elif op == "packAdd":
            folder = self.tools.versions()["path"]
            check(
                data["path"] == folder,
                "Папка versions изменилась. Выберите сборку заново.",
            )
            lib.add_pack(folder, data["name"])
            if self.tools.index == 2:
                self.manage(2)
                p.feedback("Сборка добавлена.")
                return
            self.tools.index = None
            self.p.stack.setCurrentIndex(0)
            self.section = "packs"
            self.route += 1
            p.feedback("Сборка добавлена.")
        elif op == "packRemove":
            check(not p.busy, "Дождитесь завершения операции.")
            lib.remove_pack(key)
            p.feedback("Сборка удалена из панели. Файлы игры сохранены.")
        elif op == "packPreview":
            self.preview_pack(key, data["request"])
        elif op == "packManage":
            lib.pack(key)
            lib.save(activePack=key)
            self.manage(2)
        elif op == "serverMods":
            lib.choose_mods(key, "server", data)
        elif op in (
            "packChoice",
            "friendMods",
            "packToggle",
            "packJar",
            "packFolder",
            "packZip",
        ):
            self.pack_action(op, key, data)
        elif op == "worldZip":
            check(
                self.tools.world_mods
                and key == ("cloud" if p.in_cloud else self.active),
                "Откройте моды нужного мира.",
            )
            chosen = set(p.selected())
            jars = [f for f in files.common_jars() if f.name in chosen]
            check(
                len(jars) == len(chosen), "Список модов изменился. Обновите страницу."
            )
            title = "Общий мир" if p.in_cloud else lib.worlds[key]["title"]
            self.work(
                "zip",
                partial(desktop_packs.export_zip, title, jars),
                "Готовим ZIP для друга…",
            )
        elif op == "zipInstruction":
            p.copy(files.FRIEND_STEPS, "Инструкция для друга скопирована.")
        elif op in ("zipCopy", "zipFolder"):
            path = self.archives.get(data["name"])
            check(
                path and path.is_file() and not path.is_symlink(),
                "Соберите ZIP заново.",
            )
            if op == "zipFolder":
                os.startfile(path.parent)
            else:
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(str(path))])
                QGuiApplication.clipboard().setMimeData(mime)
                p.feedback("ZIP скопирован. Вставьте его в переписку с другом.")
        elif op == "theme":
            lib.save(dark=bool(data["dark"]))
        elif op == "profile":
            nick = clean(data["nick"].strip())
            avatar = data["avatar"]
            check(type(avatar) is int and avatar in range(8))
            display = data["display"].strip()
            lib.save(
                nick=nick, avatar=avatar, display=clean(display, 22) if display else ""
            )
            if nick != n.name.text():
                n.name.setText(nick)
                if n.worker:
                    n.worker.submit("rename", nick)
        elif op == "automatic":
            check(type(data["enabled"]) is bool)
            lib.save(autoTox=data["enabled"])
            n.set_automatic(data["enabled"])
        elif op == "drive":
            self.work(
                "drive", connect_drive, "Завершите вход в Google Drive в браузере…"
            )
        elif op == "favorite":
            check(key in lib.worlds or key in n.state["servers"])
            fav = prefs["favorites"]
            lib.save(
                favorites=[i for i in fav if i != key] if key in fav else [*fav, key]
            )
        elif op == "coverPick":
            path, _ = QFileDialog.getOpenFileName(
                p, "Выбрать обложку", "", "Изображения (*.png *.jpg *.jpeg *.webp)"
            )
            if path:
                name = lib.add_cover(path)
                self.sync()
                self.coverChosen.emit(name)
        elif op == "coverRemove":
            check(not p.busy, "Дождитесь завершения операции.")
            lib.remove_cover(data["art"])
            p.feedback("Картинка удалена из панели.")
        elif op == "coverSave":
            if key == "cloud":
                check(p.in_cloud and lib.valid_art(data["art"]))
                lib.save(cloudArt=data["art"])
            else:
                check(key in lib.worlds)
                lib.rename(key, lib.worlds[key]["title"], data["art"])
            p.feedback("Обложка сохранена.")
        elif op == "rename":
            self.idle()
            lib.rename(key, data["title"], data["art"])
        elif op == "create":
            check(
                not p.busy and not p.in_cloud and not p.stopping,
                "Завершите текущую операцию.",
            )
            check(key in lib.worlds)
            title, art, clone = (
                clean(data["title"], 48),
                data["art"],
                bool(data["clone"]),
            )
            check(lib.valid_art(art), "Выберите обложку из галереи.")
            selection = data.get("selection")
            check(not clone or selection is None, "Изменить сборку копии нельзя.")
            task = partial(lib.create, key, title, art, clone, selection)
            if p.running:
                check(
                    clone and key == self.active and p.ready,
                    "Остановите сервер перед созданием мира.",
                )
                if (
                    QMessageBox.question(
                        p,
                        "Создать копию?",
                        "Остановить сервер, сохранить прогресс и создать независимую копию?",
                        QMessageBox.Yes | QMessageBox.Cancel,
                        QMessageBox.Cancel,
                    )
                    == QMessageBox.Yes
                ):
                    self.after_stop = task
                    p.stop()
            else:
                self.work("create", task, "Готовим отдельную папку сервера…")
        elif op == "select":
            self.select(key)
            if self.tools.index in (1, 2, 3, 4):
                p.navigate(self.tools.index)
        elif op == "start":
            self.idle()
            self.client.reset()
            if not self.client.plan(key, data):
                return
            self.select(key)
            mode = 0 if data["public"] else 1
            p.modes.button(mode).setChecked(True)
            p.select_mode(mode)
            p.start()
            if p.running:
                self.client.server = p.proc
            else:
                self.client.reset()
        elif op == "stop":
            check(p.running and not p.stopping)
            p.stop()
        elif op == "address":
            check(p.ready and (not data["remote"] or (p.public and p.host)))
            p.copy_address(int(bool(data["remote"])))
        elif op in ("check", "retryGame"):
            check(
                p.ready and not p.pending,
                "Проверка уже выполняется или сервер ещё запускается.",
            )
            if op == "retryGame":
                check(
                    self.client.phase == "error" and self.client.current(),
                    "Сессия уже завершена.",
                )
                self.client.phase = "waiting"
                self.client.error = ""
            p.check()
        elif op == "inviteCopy":
            check(p.ready and p.public and p.host, "Дождитесь адреса e4mc.")
            p.copy_invite()
        elif op == "visibility":
            if key == "hidden":
                n.hide_server()
            else:
                check(
                    key in ("public", "friends", "invite")
                    and n.worker
                    and n.state["key"]
                    and n.available(),
                    "Проверьте подключение Tox и доступность сервера через e4mc.",
                )
                n.game_name.setText(clean(data["title"], 48))
                n.pack.setText(clean(data["pack"], 48))
                n.toggle_server(key, replace=True)
                if n.published:
                    n.game_name.setText(n.published["title"])
                    n.pack.setText(n.published["pack"])
        elif op == "key":
            check(key and (key in n.state["people"] or key == n.state["key"]))
            p.copy(key, "Ключ профиля скопирован.")
        else:
            self.social(op, key, data)

    def pack_action(self, op, key, data):
        lib = self.library
        check(
            self.tools.index == 2
            and not self.tools.world_mods
            and lib.prefs["activePack"] == key,
            "Откройте нужную сборку заново.",
        )
        profile = lib.pack(key)
        if op == "packChoice":
            lib.choose_mod(key, "friend", data["name"], data["checked"])
        elif op == "friendMods":
            lib.choose_mods(key, "friend", data)
        elif op == "packZip":
            self.work(
                "zip",
                partial(desktop_packs.export_profile, profile, data),
                "Проверяем зависимости и готовим ZIP для друга…",
            )
        elif op == "packFolder":
            desktop_packs.jars(profile)
            os.startfile(profile / "mods")
        elif op == "packJar":
            desktop_packs.jars(profile)
            name, _ = QFileDialog.getOpenFileName(
                self.p, f"Добавить мод в {profile.name}", "", "Forge (*.jar)"
            )
            if name:
                self.work(
                    "packEdit",
                    partial(mod_manager.add_jar, profile / "mods", Path(name)),
                    "Проверяем мод…",
                )
        else:
            path = desktop_packs.editable_file(profile, data["name"])
            self.work(
                "packEdit", partial(mod_manager.toggle_jar, path), "Переключаем мод…"
            )

    def social(self, op, key, data):
        n = self.net
        check(
            n.worker and key in n.state["people"],
            "Профиль недоступен. Проверьте подключение Tox.",
        )
        if op == "block":
            n.block_key(key)
        elif op == "friend":
            n.worker.submit("request", key, "", "")
        elif op == "join":
            nick = data["nick"].strip()
            check(
                re.fullmatch(NICK, nick),
                "Ник Minecraft содержит от 3 до 16 латинских букв, цифр или _.",
            )
            check(
                n.state["servers"].get(key, {}).get("id") == data["game"],
                "Сеанс больше не виден.",
            )
            n.worker.submit("request", key, data["game"], nick)
        elif op == "chat":
            n.worker.submit("chat", key, data["text"].strip())
        elif op == "read":
            mid = data["mid"]
            kind = "invite" if data.get("invitation") else "chat"
            check(
                any(
                    e["id"] == mid
                    and e["peer"] == key
                    and e["kind"] == kind
                    and not e["sent"]
                    for e in n.state["events"]
                )
            )
            token = "invite" + mid if kind == "invite" else key
            read = {**self.library.prefs["read"], token: mid}
            self.library.save(read=dict(list(read.items())[-1000:]))
        elif op == "invite":
            check(
                n.published and n.state["game"] == data["game"] == n.published["id"],
                "Сначала разрешите приглашения.",
            )
            n.worker.submit("invite", key, data["game"])
        elif op in ("decide", "copy"):
            event = next(
                (
                    e
                    for e in n.state["events"]
                    if e["peer"] == key
                    and e["id"] == data["mid"]
                    and e["kind"] in ("friend", "join")
                    and bool(e["sent"]) == (op == "copy")
                ),
                None,
            )
            check(event, "Запрос уже закрыт.")
            if op == "copy":
                check(event.get("host"), "Адрес недоступен.")
                self.p.copy(event["host"], "Адрес сервера скопирован.")
            else:
                n.resolve_request(key, event, bool(data["yes"]))
        else:
            raise ValueError("Недоступная операция.")
