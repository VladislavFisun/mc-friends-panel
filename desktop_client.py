"""Tie one optional local Minecraft launch to a specific Minecraft server process."""

import json
import re
import threading

from PySide6.QtCore import QObject, QTimer, Signal

import files
import game_client
import mc_runtime as mc
from tox_social import check


class ClientSession(QObject):
    prepared = Signal(int, object)

    def __init__(self, desktop):
        super().__init__(desktop)
        self.ui = desktop
        self.p = desktop.p
        self.process = None
        self.serial = 0
        self.reset()
        self.prepared.connect(self.start_client)

    def reset(self):
        self.serial += 1
        self.target = None
        self.server = None
        self.phase = ""
        self.detail = ""
        self.error = ""
        self.loading = "Запускаем сервер"

    def snapshot(self):
        if (
            self.phase == "launching"
            and self.process
            and self.process.poll() is not None
        ):
            self.fail(
                "Игра закрылась до входа. Проверьте cloud-local/desktop/client.log."
            )
        return dict(
            phase=self.phase,
            detail=self.detail,
            loading=self.loading,
            error=self.error,
            serial=self.serial,
        )

    def fail(self, reason):
        self.phase = "error"
        self.error = reason

    def plan(self, key, data):
        lib = self.ui.library
        client = data.get("client", "")
        server = lib.server(key)
        if not client:
            if "client" in data:
                lib.save(gameProfiles={**lib.prefs["gameProfiles"], key: ""})
            return True
        profile = lib.pack(client)
        runtime = mc.server(server)
        runtime.match(mc.detect(profile, legacy=False))
        player = files.offline_profile(data["nick"])
        props = files.settings(server)
        check(
            props.get("online-mode") == "false",
            "Для этого мира запустите только сервер и войдите через свой лаунчер.",
        )
        if props.get("white-list") == "true":
            allowed = json.loads((server / "whitelist.json").read_text("utf8"))
            if player["uuid"] not in [row.get("uuid") for row in allowed]:
                if data.get("allowNick") is not True:
                    self.ui.allowNick.emit(json.dumps(data))
                    return False
                files.offline_whitelist(player["name"], True, server)
        lib.save(
            gameProfiles={**lib.prefs["gameProfiles"], key: client},
            gameNick=player["name"],
        )
        self.target = profile, player["name"], f"127.0.0.1:{files.local_port(props)}", runtime
        self.detail = profile.name
        self.phase = "waiting"
        return True

    def line(self, line):
        if not self.p.ready:
            spawn = re.search(r"Preparing spawn area:\s*(\d{1,3})%", line)
            if spawn:
                self.loading = f"Готовим точку появления · {spawn[1]}%"
            elif "Preparing level" in line or "Preparing start region" in line:
                self.loading = "Загружаем мир"
            elif "Starting minecraft server version" in line:
                self.loading = "Запускаем сервер Minecraft"
            elif "ModLauncher" in line:
                self.loading = "Загружаем моды"
        if (
            self.phase == "launching"
            and self.target
            and re.search(r"\]: (?:System chat: )?" + re.escape(self.target[1]) + r" joined the game\s*$", line)
        ):
            self.phase = "joined"
            self.ui.notice.emit("Вы вошли на сервер.")

    def current(self):
        p = self.p
        return bool(
            self.server
            and self.server is p.proc
            and p.ready
            and p.running
            and not p.stopping
            and not p.in_cloud
            and self.server.poll() is None
        )

    def ping(self, ok):
        if self.phase != "waiting" or not self.current():
            return
        if not ok:
            self.fail(
                "Сервер пока не отвечает. Повторите проверку, чтобы запустить игру."
            )
            return
        self.phase = "preparing"
        serial, target = self.serial, self.target

        def prepare():
            try:
                result = game_client.prepare(*target)
            except Exception as exc:
                result = exc
            self.prepared.emit(serial, result)

        threading.Thread(target=prepare, daemon=True).start()

    def start_client(self, serial, result):
        if self.serial != serial or not self.current() or self.phase != "preparing":
            return
        try:
            if isinstance(result, Exception):
                raise result
            check(
                not self.process or self.process.poll() is not None,
                f"Minecraft уже запущен. Войдите по адресу {self.target[2]}.",
            )
            log = self.ui.library.home / "client.log"
            self.process = game_client.launch(self.target[0], result, log)
            self.phase = "launching"
            QTimer.singleShot(180000, lambda: self.timeout(serial))
        except Exception as exc:
            self.fail(str(exc) or game_client.INSTALL_HINT)
        self.ui.sync()

    def timeout(self, serial):
        if self.serial == serial and self.phase == "launching":
            self.fail(
                f"Вход пока не подтверждён. Проверьте окно Minecraft и адрес {self.target[2]}."
            )
