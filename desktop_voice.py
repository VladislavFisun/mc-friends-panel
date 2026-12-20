"""Dedicated local WebEngine window. No capture permissions in the main UI."""

import hashlib
import json
import secrets

from PySide6.QtCore import QFile, QIODevice, QObject, Qt, QUrl, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePermission, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListView,
    QMessageBox,
    QTabWidget,
    QVBoxLayout,
)

import files
from tox_social import check

STUN = "stun:stun.cloudflare.com:3478"


def ice_servers():
    path = files.ROOT / "cloud-local/voice.json"
    if not path.exists():
        return [{"urls": STUN}]
    try:
        servers = json.loads(path.read_text("utf-8-sig"))
        check(isinstance(servers, list) and len(servers) <= 8)
        for item in servers:
            check(
                isinstance(item, dict)
                and set(item) <= {"urls", "username", "credential"}
            )
            check(all(isinstance(v, str) and len(v) <= 1024 for v in item.values()))
            check(item["urls"].startswith(("stun:", "turn:", "turns:")))
        return servers
    except (ValueError, KeyError) as exc:
        raise ValueError(
            "Проверьте настройки STUN и TURN в cloud-local/voice.json."
        ) from exc


def document():
    src = files.ROOT / "design/src"
    channel = QFile(":/qtwebchannel/qwebchannel.js")
    check(channel.open(QIODevice.ReadOnly), "Qt WebChannel недоступен.")
    return (
        (src / "voice.html")
        .read_text("utf8")
        .replace("__CHANNEL__", bytes(channel.readAll()).decode())
        .replace("__RELAY__", (src / "voice_relay.js").read_text("utf8"))
        .replace("__JS__", (src / "voice.js").read_text("utf8"))
        .replace("__CSS__", (src / "voice.css").read_text("utf8"))
    )


class CallBridge(QObject):
    event = Signal(str, str)

    @Slot(result=str)
    def config(self):
        w = self.parent()
        return json.dumps(
            {
                "me": w.me,
                "host": w.host,
                "name": w.net.name.text(),
                "title": w.title,
                "ice": w.ice,
            }
        )

    @Slot(bool)
    def join(self, contribute):
        w = self.parent()
        if contribute and not w.closed and not w.joined:
            w.joined = True
            w.worker.submit("voiceJoin", w.token, w.host, w.game, w.ref)

    @Slot(str, str, str)
    def signal(self, key, target, sdp):
        w = self.parent()
        if not w.closed and w.joined and len(sdp) <= 32768:
            w.worker.submit("voiceSignal", w.token, key, target, sdp)

    @Slot()
    def leave(self):
        self.parent().reject()

    @Slot(bool, bool)
    def status(self, mic, sharing):
        w = self.parent()
        if w.closed:
            return
        w.mic, w.sharing = mic, sharing
        label = "Показ экрана" if sharing else "Голосовая комната"
        w.setWindowTitle(
            label + (" · Микрофон включён" if mic else "") + " · " + w.title
        )


class CallWindow(QDialog):
    def __init__(self, desktop, host, ref, card, page_type):
        ice = ice_servers()
        html = document()
        super().__init__(desktop.p, Qt.Window)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.ui = desktop
        self.net = desktop.net
        self.worker = self.net.worker
        self.me = self.net.state["key"]
        self.token = secrets.token_hex(8)
        self.host, self.ref = host, ref
        self.title, self.game = card["title"], card["id"]
        self.ice = ice
        self.joined = self.closed = False
        self.names = {}
        self.mic = self.sharing = False
        self.picker = None
        self.resize(930, 620)
        self.setMinimumSize(660, 460)
        self.setWindowTitle("Голосовая комната · " + self.title)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.view = QWebEngineView(self)
        layout.addWidget(self.view)
        self.page = page_type(self.view)
        self.view.setPage(self.page)
        self.view.setAcceptDrops(False)
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        for attr in (
            "PlaybackRequiresUserGesture",
            "LocalContentCanAccessRemoteUrls",
            "JavascriptCanOpenWindows",
            "JavascriptCanAccessClipboard",
            "LocalStorageEnabled",
            "NavigateOnDropEnabled",
        ):
            self.page.settings().setAttribute(
                getattr(QWebEngineSettings.WebAttribute, attr), False
            )
        self.page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.ScreenCaptureEnabled, True
        )
        self.channel = QWebChannel(self.page)
        self.bridge = CallBridge(self)
        self.channel.registerObject("call", self.bridge)
        self.page.setWebChannel(self.channel)
        self.page.permissionRequested.connect(self.permission)
        self.page.desktopMediaRequested.connect(self.choose_source)
        self.view.renderProcessTerminated.connect(lambda *_: self.reject())
        self.finished.connect(self.dispose)
        self.view.setHtml(
            html, QUrl.fromLocalFile(str(files.ROOT / "design/src") + "/")
        )

    def dispose(self, *_):
        if self.closed:
            return
        self.closed = True
        if self.picker:
            self.picker.reject()
        if self.joined:
            self.worker.submit("voiceLeave", self.token)
        self.ui.call = None

    def member_names(self, keys):
        people = self.net.state["people"]
        return {
            k: self.net.name.text() if k == self.me else people.get(k, {}).get("name", "Игрок")
            for k in keys
        }

    def refresh_names(self):
        if self.closed or not self.names:
            return
        names = self.member_names(self.names)
        if names != self.names:
            self.names = names
            self.bridge.event.emit("names", json.dumps(names))

    def receive(self, token, kind, value):
        if token != self.token or self.closed:
            return
        if kind == "end":
            self.reject()
            self.ui.notice.emit(value)
            return
        if kind == "members":
            self.names = self.member_names(value)
            # A relay must never distribute frames across different rosters.
            revision = hashlib.sha256(
                json.dumps(value, sort_keys=True).encode()
            ).hexdigest()
            members = {
                k: {"token": t, "name": self.names[k]}
                for k, t in value.items()
            }
            value = {"members": members, "revision": revision}
        self.bridge.event.emit(kind, json.dumps(value))

    def permission(self, request):
        kind = QWebEnginePermission.PermissionType
        if self.joined and not self.closed and request.origin().scheme() == "file":
            if request.permissionType() == kind.DesktopVideoCapture:
                # The actual source must also be chosen explicitly in choose_source.
                request.grant()
                return
            if (
                request.permissionType() == kind.MediaAudioCapture
                and QMessageBox.question(
                    self,
                    "Микрофон",
                    "Разрешить передачу голоса всем участникам комнаты?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                == QMessageBox.Yes
                and not self.closed
            ):
                request.grant()
                return
        request.deny()

    def choose_source(self, request):
        if not self.joined or self.closed or self.picker:
            request.cancel()
            return
        picker = self.picker = QDialog(self)
        picker.setWindowTitle("Что показать участникам?")
        picker.resize(520, 380)
        layout = QVBoxLayout(picker)
        layout.addWidget(QLabel("Видно всем в комнате, включая тех, кто войдёт позже."))
        tabs = QTabWidget(picker)
        layout.addWidget(tabs)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        layout.addWidget(buttons)
        start = buttons.button(QDialogButtonBox.Ok)
        start.setText("Показать")
        start.setEnabled(False)
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")

        def update(*_):
            start.setEnabled(bool(tabs.currentWidget().selectedIndexes()))

        for label, model in (
            ("Окно", request.windowsModel()),
            ("Весь экран", request.screensModel()),
        ):
            view = QListView()
            view.setModel(model)
            tabs.addTab(view, label)
            view.selectionModel().selectionChanged.connect(update)
        tabs.currentChanged.connect(update)

        def finish(result):
            indexes = tabs.currentWidget().selectedIndexes()
            self.picker = None
            if result and indexes and indexes[0].isValid() and not self.closed:
                select = (
                    request.selectScreen
                    if tabs.currentIndex()
                    else request.selectWindow
                )
                select(indexes[0])
            else:
                request.cancel()
            picker.deleteLater()

        buttons.accepted.connect(picker.accept)
        buttons.rejected.connect(picker.reject)
        picker.finished.connect(finish)
        picker.open()
