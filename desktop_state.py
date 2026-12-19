"""Local UI preferences and independent Forge installations for the desktop."""

import configparser
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

import cloud_sync as sync
import files
import modsync
from tox_access import GuestList
from tox_social import check, clean


def load(path, fallback):
    try:
        data = json.loads(path.read_text("utf8"))
        return data if isinstance(data, dict) else fallback
    except (ValueError, OSError):
        return fallback


def drive_configured():
    try:
        config = configparser.ConfigParser(interpolation=None)
        config.read(sync.CFG, encoding="utf8")
        return bool(config.get("friends", "token", fallback="").strip())
    except (OSError, ValueError, configparser.Error):
        return False


def connect_drive():
    """Only invoked after a click. Never expose the config or subprocess output to JS."""
    sync.CFG.parent.mkdir(parents=True, exist_ok=True)
    helper = files.ROOT / "tools/drive-connect.exe"
    if not helper.is_file():
        helper = sync.RCLONE
    check(helper.is_file(), "Сначала установите rclone через setup_poc.py.")
    if drive_configured():
        args = ["config", "reconnect", "friends:"]
    else:
        args = [
            "config",
            "create",
            "friends",
            "drive",
            "scope",
            "drive.file",
            "--no-output",
        ]
    result = subprocess.run(
        [helper, "--config", sync.CFG, *args],
        timeout=300,
        creationflags=subprocess.CREATE_NO_WINDOW,
        input=b"y\n",
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    check(
        result.returncode == 0 and drive_configured(),
        "Вход в Google Drive не подтверждён.",
    )


class Library:
    def __init__(self, base, home):
        self.base = Path(base)
        self.home = Path(home)
        self.home.mkdir(exist_ok=True, parents=True)
        self.path = self.home / "preferences.json"
        self.covers = self.home / "covers"
        self.custom = sorted(
            p.name for p in self.covers.glob("*") if self.valid_art(p.name)
        )
        self.prefs = {
            "avatar": 0,
            "display": "",
            "nick": "",
            "autoTox": True,
            "dark": False,
            "favorites": [],
            "active": "main",
            "read": {},
            "mainTitle": "Мой мир",
            "mainArt": 0,
        }
        self.prefs.update(load(self.path, {}))
        if not self.valid_art(self.prefs["mainArt"]):
            self.prefs["mainArt"] = 0
        self.worlds = {}
        self.refresh()

    def valid_art(self, art):
        if type(art) is int:
            return art == 0
        if not isinstance(art, str) or not re.fullmatch(
            r"[a-f0-9]{64}\.(png|jpeg|webp)", art
        ):
            return False
        path = self.covers / art
        return path.is_file() and not path.is_symlink()

    def add_cover(self, path):
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImageReader

        with Path(path).open("rb") as file:
            content = file.read(24 * 1024**2 + 1)
        check(len(content) <= 24 * 1024**2, "Выберите файл до 24 МБ.")
        buffer = QBuffer()
        buffer.setData(QByteArray(content))
        buffer.open(QIODevice.ReadOnly)
        reader = QImageReader(buffer)
        fmt = bytes(reader.format()).decode("ascii", "ignore")
        check(
            fmt in ("png", "jpeg", "webp"),
            "Нужна картинка в формате PNG, JPEG или WebP.",
        )
        size = reader.size()
        check(
            not size.isEmpty() and size.width() * size.height() <= 40_000_000,
            "Нужна картинка до 40 Мп.",
        )
        check(not reader.read().isNull(), "Не удалось прочитать изображение.")
        name = hashlib.sha256(content).hexdigest() + "." + fmt
        self.covers.mkdir(exist_ok=True)
        temp = self.covers / (uuid.uuid4().hex + ".tmp")
        try:
            temp.write_bytes(content)
            temp.replace(self.covers / name)
        finally:
            temp.unlink(missing_ok=True)
        if name not in self.custom:
            self.custom.append(name)
        return name

    def save(self, **values):
        merged = {**self.prefs, **values}
        modsync.atomic(self.path, merged)
        self.prefs = merged

    def refresh(self):
        self.worlds = {
            "main": {"title": self.prefs["mainTitle"], "art": self.prefs["mainArt"]}
        }
        for folder in sorted(self.home.iterdir()):
            if (
                not re.fullmatch("[0-9a-f]{32}", folder.name)
                or folder.is_symlink()
                or folder.is_junction()
            ):
                continue
            item = load(folder / "world.json", {})
            if "title" in item and (folder / "server/server.properties").is_file():
                self.worlds[folder.name] = {
                    "title": item["title"],
                    "art": item["art"] if self.valid_art(item.get("art")) else 0,
                }
        if self.prefs["active"] not in self.worlds:
            self.prefs["active"] = "main"

    def server(self, key):
        check(key in self.worlds, "Мир отсутствует.")
        return self.base if key == "main" else self.home / key / "server"

    def describe(self, key):
        server = self.server(key)
        mods = sorted(f.name for f in (server / "mods").glob("*.jar") if f.is_file())
        return dict(
            self.worlds[key],
            id=key,
            mods=mods,
            saved=(server / "world/level.dat").is_file(),
        )

    def rename(self, key, title, art):
        self.server(key)
        item = {"title": clean(title, 48), "art": art}
        check(self.valid_art(art), "Выберите обложку из галереи.")
        if key == "main":
            self.save(mainTitle=title, mainArt=art)
        else:
            modsync.atomic(self.home / key / "world.json", item)
        self.worlds[key] = item

    def create(self, source, title, art, clone):
        server = self.server(source)
        item = {"title": clean(title, 48), "art": art}
        check(self.valid_art(art), "Выберите обложку из галереи.")
        check((server / "server.properties").is_file(), "Сначала установите Forge.")
        if clone:
            check(
                (server / "world/level.dat").is_file(),
                "Пока нет сохранения для копирования.",
            )
        key = uuid.uuid4().hex
        roots = {
            "libraries",
            "config",
            "defaultconfigs",
            "mods",
            "kubejs",
            "scripts",
            "server.properties",
            "eula.txt",
            "user_jvm_args.txt",
            "whitelist.json",
            ".fkae-guests.json",
            "banned-ips.json",
            "banned-players.json",
        }
        if clone:
            roots.add("world")
        with tempfile.TemporaryDirectory(dir=self.home) as tmp:
            stage = Path(tmp) / key
            target = stage / "server"
            for name in ("logs", "mods", "config"):
                (target / name).mkdir(parents=True)
            for root in server.iterdir():
                if root.name not in roots or root.is_symlink() or root.is_junction():
                    continue
                for path in files.safe_files(root) if root.is_dir() else [root]:
                    if path.name == "session.lock":
                        continue
                    dest = target / path.relative_to(server)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, dest)
            check(
                (target / "server.properties").is_file(), "Проверьте настройки сервера."
            )
            if clone:
                check(
                    (target / "world/level.dat").is_file(),
                    "Не удалось скопировать мир.",
                )
            if not (target / "whitelist.json").exists():
                (target / "whitelist.json").write_text("[]", "utf8")
            GuestList(target).clear()
            (target / "ops.json").write_text("[]", "utf8")
            (stage / "backups").mkdir()
            modsync.atomic(stage / "world.json", item)
            stage.rename(self.home / key)
        return key
