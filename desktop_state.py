"""Local UI preferences and independent Minecraft installations for the desktop."""

import base64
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
import desktop_packs
import files
import modsync
import mc_runtime as mc
import mc_install
from tox_access import GuestList
from tox_social import check, clean


AVATAR_SIZE = 128
PNG_PREFIX = "data:image/png;base64,"


def read_picture(path, *, orient=False):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImageReader

    with Path(path).open("rb") as file:
        content = file.read(24 * 1024**2 + 1)
    check(len(content) <= 24 * 1024**2, "Выберите файл до 24 МБ.")
    buffer = QBuffer()
    buffer.setData(content)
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
    reader.setAutoTransform(orient)
    image = reader.read()
    check(not image.isNull(), "Не удалось прочитать изображение.")
    return content, fmt, image


def make_avatar(path):
    from PySide6.QtCore import QBuffer, QIODevice, Qt
    from PySide6.QtGui import QImage, QPainter

    _, _, image = read_picture(path, orient=True)
    w, h = image.width(), image.height()
    side = min(w, h)
    if w != h:
        image = image.copy((w - side) // 2, (h - side) // 2, side, side)
    # Render into a fresh bitmap so the profile never contains source metadata.
    avatar = QImage(AVATAR_SIZE, AVATAR_SIZE, QImage.Format_ARGB32)
    image = image.scaled(avatar.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    check(not image.isNull(), "Не удалось уменьшить изображение.")
    avatar.fill(Qt.transparent)
    with QPainter(avatar) as painter:
        painter.drawImage(0, 0, image)
    out = QBuffer()
    out.open(QIODevice.WriteOnly)
    check(avatar.save(out, "PNG"), "Не удалось подготовить аватар.")
    return PNG_PREFIX + bytes(out.data().toBase64()).decode("ascii")


def valid_avatar(value):
    if type(value) is int:
        return value in range(8)
    if (
        not isinstance(value, str)
        or len(value) > 100_000
        or not value.startswith(PNG_PREFIX)
    ):
        return False
    from PySide6.QtCore import QBuffer, QIODevice, QSize
    from PySide6.QtGui import QImageReader

    try:
        raw = base64.b64decode(value[len(PNG_PREFIX) :], validate=True)
    except ValueError:
        return False
    buffer = QBuffer()
    buffer.setData(raw)
    buffer.open(QIODevice.ReadOnly)
    reader = QImageReader(buffer, b"png")
    reader.setAutoDetectImageFormat(False)
    return reader.size() == QSize(AVATAR_SIZE, AVATAR_SIZE) and not reader.read().isNull()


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
            "packs": {},
            "activePack": "",
            "packChoices": {},
            "gameProfiles": {},
            "gameNick": "",
        }
        self.prefs.update(load(self.path, {}))
        if not valid_avatar(self.prefs["avatar"]):
            self.prefs["avatar"] = 0
        if self.prefs["activePack"] not in self.prefs["packs"]:
            self.prefs["activePack"] = next(iter(self.prefs["packs"]), "")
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
        return (
            not self.covers.is_symlink()
            and not self.covers.is_junction()
            and path.is_file()
            and not path.is_symlink()
        )

    def add_cover(self, path):
        content, fmt, _ = read_picture(path)
        name = hashlib.sha256(content).hexdigest() + "." + fmt
        self.covers.mkdir(exist_ok=True)
        modsync.plain(self.covers)
        temp = self.covers / (uuid.uuid4().hex + ".tmp")
        try:
            temp.write_bytes(content)
            temp.replace(self.covers / name)
        finally:
            temp.unlink(missing_ok=True)
        if name not in self.custom:
            self.custom.append(name)
        return name

    def remove_cover(self, name):
        check(name in self.custom and self.valid_art(name), "Обложка не найдена.")
        for key, world in self.worlds.items():
            if world["art"] == name:
                self.rename(key, world["title"], 0)
        if self.prefs.get("cloudArt") == name:
            self.save(cloudArt=0)
        (self.covers / name).unlink()
        self.custom.remove(name)

    def save(self, **values):
        merged = {**self.prefs, **values}
        modsync.atomic(self.path, merged)
        self.prefs = merged

    def pack_id(self, profile):
        return next(
            (k for k, v in self.prefs["packs"].items() if Path(v) == profile), None
        )

    def add_pack(self, folder, name):
        folder = Path(folder)
        check(
            folder.is_absolute()
            and folder.name.casefold() == "versions"
            and name in desktop_packs.profiles(folder),
            "Сборка не найдена в папке versions.",
        )
        profile = folder / name
        check(not self.pack_id(profile), "Сборка уже добавлена.")
        key = uuid.uuid4().hex
        self.save(packs={**self.prefs["packs"], key: str(profile)}, activePack=key)
        return key

    def pack(self, key):
        check(key in self.prefs["packs"], "Сборка не найдена.")
        return Path(self.prefs["packs"][key])

    def remove_pack(self, key):
        self.pack(key)
        packs = {k: v for k, v in self.prefs["packs"].items() if k != key}
        choices = {k: v for k, v in self.prefs["packChoices"].items() if k != key}
        active = self.prefs["activePack"]
        self.save(
            packs=packs,
            packChoices=choices,
            activePack=active if active in packs else next(iter(packs), ""),
        )

    def choose_mod(self, key, role, name, checked):
        check(
            role in ("server", "friend", "zip") and type(checked) is bool,
            "Выберите назначение мода.",
        )
        paths = desktop_packs.jars(self.pack(key))
        check(
            any(
                f.name == name and not f.name.lower().startswith("e4mc") for f in paths
            ),
            "Список модов изменился. Обновите сборку.",
        )
        self._save_choices(key, role, {name: checked})

    def choose_mods(self, key, role, selection):
        check(role in ("server", "friend", "zip"), "Выберите назначение модов.")
        paths = desktop_packs.jars(self.pack(key))
        chosen = set(desktop_packs.selected_paths(paths, selection))
        self._save_choices(
            key,
            role,
            {
                path.name: path in chosen
                for path in paths
                if not path.name.lower().startswith("e4mc")
            },
        )

    def _save_choices(self, key, role, changes):
        choices = self.prefs["packChoices"]
        rules = choices.get(key, {})
        values = {**rules.get(role, {}), **changes}
        self.save(packChoices={**choices, key: {**rules, role: values}})

    def refresh(self):
        # Creation runs in a worker. Keep the previous complete snapshot visible during the scan.
        worlds = {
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
                worlds[folder.name] = {
                    "title": item["title"],
                    "art": item["art"] if self.valid_art(item.get("art")) else 0,
                }
                if item.get("relayError"):
                    worlds[folder.name]["relayError"] = item["relayError"]
                if item.get("pack"):
                    worlds[folder.name]["pack"] = item["pack"]
                if item.get("packId"):
                    worlds[folder.name]["packId"] = item["packId"]
        self.worlds = worlds
        if self.prefs["active"] not in self.worlds:
            self.prefs["active"] = "main"

    def server(self, key):
        check(key in self.worlds, "Мир отсутствует.")
        return self.base if key == "main" else self.home / key / "server"

    def describe(self, key):
        server = self.server(key)
        rt = None
        mods = sorted(f.name for f in (server / "mods").glob("*.jar") if f.is_file())
        try:
            rt = mc.server(server)
            version = {"runtime": rt.wire(), "runtimeLabel": rt.label}
        except (OSError, ValueError) as exc:
            version = {"runtime": None, "runtimeLabel": str(exc)}
        return dict(
            self.worlds[key],
            id=key,
            **version,
            relay=bool(mc_install.relay_file(server)),
            canInstallRelay=bool(mc_install.relay_263(rt)),
            client=self.client_for(key),
            mods=mods,
            saved=(server / "world/level.dat").is_file(),
        )

    def client_for(self, key):
        chosen = self.prefs["gameProfiles"].get(key, self.worlds[key].get("packId"))
        if chosen is not None:
            return chosen if chosen in self.prefs["packs"] else ""
        # Older installations only recorded the profile name. Never guess between duplicates.
        title = self.worlds[key].get("pack")
        matches = [
            k for k, path in self.prefs["packs"].items() if Path(path).name == title
        ]
        return matches[0] if len(matches) == 1 else ""

    def rename(self, key, title, art):
        self.server(key)
        item = {**self.worlds[key], "title": clean(title, 48), "art": art}
        check(self.valid_art(art), "Выберите обложку из галереи.")
        if key == "main":
            self.save(mainTitle=title, mainArt=art)
        else:
            modsync.atomic(self.home / key / "world.json", item)
        self.worlds[key] = item

    def create(self, source, title, art, clone, selection=None):
        profile = None
        if selection is not None:
            check(
                not clone and isinstance(selection, dict), "Проверьте выбранную сборку."
            )
            profile = self.pack(selection.get("id"))
            source = "main"
        server = self.server(source)
        item = {"title": clean(title, 48), "art": art}
        runtime = mc.detect(profile, legacy=False) if profile else mc.server(server)
        if profile:
            item["pack"] = profile.name
            item["packId"] = selection["id"]
        elif self.worlds[source].get("pack"):
            item["pack"] = self.worlds[source]["pack"]
            item["packId"] = self.client_for(source)
        check(self.valid_art(art), "Выберите обложку из галереи.")
        check((server / "server.properties").is_file(), "Сначала установите базовый сервер.")
        if clone:
            check(
                (server / "world/level.dat").is_file(),
                "Пока нет сохранения для копирования.",
            )
        key = uuid.uuid4().hex
        roots = {
            *mc_install.server_files(mc.server(server)),
            mc.MARKER,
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
        if profile:
            roots.discard(mc.MARKER)
            if runtime != mc.server(server):
                roots.difference_update(mc_install.server_files(mc.server(server)))
            roots.difference_update(
                {"mods", "config", "defaultconfigs", "kubejs", "scripts"}
            )
        with tempfile.TemporaryDirectory(dir=files.io_path(self.home)) as tmp:
            stage = Path(tmp) / "new"
            target = stage / "server"
            for name in ("logs", "mods", "config"):
                (target / name).mkdir(parents=True)
            source_tree = files.io_path(server)
            for root in source_tree.iterdir():
                if root.name not in roots or root.is_symlink() or root.is_junction():
                    continue
                for path in files.safe_files(root) if root.is_dir() else [root]:
                    if path.name == "session.lock":
                        continue
                    dest = files.io_path(target) / path.relative_to(source_tree)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, dest)
            if profile:
                desktop_packs.install(profile, selection, target / "mods")
                if runtime != mc.server(server):
                    mc_install.provision(runtime, target)
                mc.record(target, runtime)
                config = Path("config/e4mc/e4mc.toml")
                pinned = profile / ".fkae-catalog.json"
                pin = mc.read_json(pinned) if pinned.is_file() else None
                if pin is not None and pin.get("localOnly") is True:
                    item["relayError"] = mc_install.LOCAL_ONLY
                elif pin is not None:
                    digest = pin.get("sha512")
                    check(isinstance(digest,str) and re.fullmatch("[0-9a-f]{128}",digest),
                          "Повреждено описание e4mc в сборке.")
                    marker = mc_install.relay_pin(runtime, digest, legacy=True)
                    release = mc.read_json(marker)
                    check(release["hashes"]["sha512"] == digest, "Не совпала версия e4mc.")
                    (target / config).parent.mkdir(parents=True,exist_ok=True)
                    shutil.copy2(files.ROOT / "e4mc-poc.toml",target / config)
                    if not mc_install.relay(runtime,target,release=release):
                        item["relayError"] = mc_install.LOCAL_ONLY
                elif (server / config).is_file():
                    (target / config).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(server / config, target / config)
                    if runtime == mc.DEFAULT and (server / "mods" / files.RELAY).exists():
                        shutil.copy2(server / "mods" / files.RELAY, target / "mods")
                    else:
                        try:
                            mc_install.relay(runtime, target)
                        except (OSError, ValueError, KeyError) as exc:
                            item["relayError"] = f"Доступен локальный запуск. Не удалось установить e4mc. {exc}"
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
