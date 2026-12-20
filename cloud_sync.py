"""PoC: a Git fast-forward acts as compare-and-swap. Drive stores immutable ZIPs."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import files
import tl_profile
import world_pack

REPO = "https://github.com/VladislavFisun/mc-friends-panel.git"
REF = "refs/heads/codex/world-poc"
DATA = files.ROOT / "cloud-local"
CFG = Path(os.environ["LOCALAPPDATA"]) / "MCFriendsPOC/rclone.conf"
RCLONE = files.ROOT / "tools/rclone.exe"
LIMIT = 2 * 1024**3


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_json(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), "utf8")
    tmp.replace(path)


def run(args, cwd=None, stdin=None, timeout=90, desc="GitHub"):
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "never",
        "GIT_AUTHOR_NAME": "MC Friends",
        "GIT_COMMITTER_NAME": "MC Friends",
        "GIT_AUTHOR_EMAIL": "mc-friends@localhost",
        "GIT_COMMITTER_EMAIL": "mc-friends@localhost",
    }
    p = subprocess.run(
        args,
        check=False,
        cwd=cwd,
        env=env,
        input=stdin,
        capture_output=True,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if p.returncode:
        if b"quota exceeded" in p.stderr.lower() or b"ratelimit" in p.stderr.lower():
            raise BlockingIOError("Google Drive ограничил запросы rclone. Подождите минуту и повторите.")
        reason = "Проверьте вход, доступ и соединение."
        if b"rejected" in p.stderr or b"cannot lock ref" in p.stderr:
            reason = "Другой ПК уже изменил состояние. Обновите статус."
        if desc == "Google Drive" and p.returncode in (3, 4):
            raise FileNotFoundError("Google Drive пока не видит архив. Проверьте доступ к папке.")
        raise RuntimeError(f"{desc}. {reason} Код {p.returncode}.")
    return p.stdout.decode("utf8").strip()


class Register:
    def __init__(self, node, remote=REPO):
        self.remote = remote
        self.db = node / "state.git"
        self.db.mkdir(parents=True, exist_ok=True)
        if not (self.db / "HEAD").exists():
            self.git("init", "--bare", "--quiet")

    def git(self, *args, stdin=None):
        return run(["git", *args], cwd=self.db, stdin=stdin)

    def read(self):
        found = self.git("ls-remote", self.remote, REF)
        if not found:
            return None, {"version": 0, "owner": None, "snapshot": None}
        self.git("fetch", "--no-tags", "--quiet", self.remote, REF)
        rev = self.git("rev-parse", "FETCH_HEAD")
        return rev, json.loads(self.git("show", rev + ":world.json"))

    def commit(self, previous, state):
        state = {
            **state,
            "event": uuid.uuid4().hex,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        blob = self.git(
            "hash-object",
            "-w",
            "--stdin",
            stdin=json.dumps(state, ensure_ascii=False).encode(),
        )
        tree = self.git("mktree", stdin=f"100644 blob {blob}\tworld.json\n".encode())
        parents = ["-p", previous] if previous else []
        commit = self.git("commit-tree", tree, *parents, "-m", "Update PoC host and world revision")
        # Never force. Concurrent writers create siblings, and only the first push succeeds.
        self.git("push", "--quiet", self.remote, commit + ":" + REF)
        return state

    def snapshots(self, rev):
        """Read only world.json from each revision with one Git batch, newest first."""
        if not rev:
            return {}
        commits = self.git("rev-list", "--first-parent", rev).splitlines()
        requests = "".join(f"{sha}:world.json\n" for sha in commits).encode()
        records = self.git("cat-file", "--batch", stdin=requests).encode()
        start = 0
        history = {}
        for _ in commits:
            header_end = records.index(b"\n", start)
            length = int(records[start:header_end].split()[-1])
            start = header_end + 1
            data = json.loads(records[start : start + length])
            start += length + 1
            if data.get("snapshot") and data.get("by"):
                # Later host changes also reference this file. Keep its original publication.
                history[data["snapshot"]] = data
        return history

    def publications(self, rev):
        return {
            name: {"number": data["version"], "host": data["by"]}
            for name, data in self.snapshots(rev).items()
        }


class Drive:
    def __init__(self, folder=None):
        self.folder = folder or json.loads((files.ROOT / "poc.json").read_text("utf8"))["folder"]
        if not re.fullmatch("[a-zA-Z0-9_-]{10,150}", self.folder):
            raise ValueError("Не настроена папка Google Drive.")

    def rc(self, *args, listing=False):
        if not CFG.exists():
            raise RuntimeError("Подключите Google Drive на этом компьютере.")
        if not RCLONE.exists():
            raise RuntimeError("Установите rclone с помощью python setup_poc.py.")
        for delay in (None,) if listing else (6, 15, 30, 45, None):
            try:
                return run(
                    [
                        RCLONE,
                        "--config",
                        CFG,
                        "--drive-root-folder-id",
                        self.folder,
                        "--retries",
                        "1",
                        "--low-level-retries",
                        "3",
                        "--log-level",
                        "ERROR",
                        *args,
                    ],
                    timeout=20 if listing else 600,
                    desc="Google Drive",
                )
            except (BlockingIOError, FileNotFoundError):
                if delay is None:
                    raise
                time.sleep(delay)

    def check(self):
        self.rc("lsf", "friends:", "--max-depth", "1")

    def versions(self):
        # Metadata only. Never fetch the ZIPs when opening the history.
        return json.loads(
            self.rc(
                "lsjson",
                "friends:",
                "--files-only",
                "--max-depth",
                "1",
                "--include",
                "world-*.zip",
                listing=True,
            )
        )

    def upload(self, source, name):
        self.rc("copyto", "--immutable", source, "friends:" + name)

    def download(self, name, target):
        self.rc("copyto", "friends:" + name, target)


def version_rows(items, publications, current):
    archives = [
        item
        for item in items
        if not item.get("IsDir") and re.fullmatch(r"world-[0-9a-f]{32}\.zip", item.get("Name", ""))
    ]
    counts = Counter(item["Name"] for item in archives)
    rows = []
    for item in archives:
        name = item["Name"]
        record = publications.get(name, {})
        rows.append(
            {
                "name": name,
                "id": item.get("ID", ""),
                "size": item["Size"],
                "date": item["ModTime"],
                "number": record.get("number", 0),
                "host": record.get("host", "—"),
                "duplicate": counts[name] > 1,
                "current": name == current and counts[name] == 1,
            }
        )
    return sorted(rows, key=lambda r: (r["current"], r["number"], r["date"]), reverse=True)


def include(path):
    return (path.startswith("world/") and not path.endswith("session.lock")) or path in (
        "whitelist.json",
        "config/forge-common.toml",
        "config/fml.toml",
    )


def snapshot(server, archive):
    if not (server / "world/level.dat").is_file():
        raise ValueError("Тестовый мир ещё не сохранён.")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        for folder in ("world", "config"):
            source = server / folder
            if source.is_symlink() or source.is_junction():
                raise ValueError("Папка мира не может быть ссылкой.")
            for p in files.safe_files(source):
                name = p.relative_to(server).as_posix()
                if include(name):
                    z.write(p, name)
        z.write(server / "whitelist.json", "whitelist.json")


def unpack(archive, staging):
    with zipfile.ZipFile(archive) as z:
        if sum(f.file_size for f in z.infolist()) > LIMIT or len(z.infolist()) > 50000:
            raise ValueError("Превышен лимит PoC для распакованного мира.")
        for f in z.infolist():
            parts = f.filename.split("/")
            if (
                not include(f.filename)
                or "\\" in f.filename
                or ":" in f.filename
                or any(
                    s in ("", ".", "..") or s.endswith((" ", ".")) or os.path.isreserved(s)
                    for s in parts
                )
                or f.is_dir()
                or (f.external_attr >> 16) & 0o170000 == 0o120000
            ):
                raise ValueError("Недопустимый путь в архиве.")
            out = staging.joinpath(*parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(f) as src, out.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    if not (staging / "world/level.dat").is_file() or not (staging / "whitelist.json").is_file():
        raise ValueError("Неполная копия мира.")


def mods(server):
    return {f.name: digest(f) for f in sorted((server / "mods").glob("*.jar"))}


@dataclass(frozen=True)
class ArchiveChoice:
    name: str
    number: int
    latest: str


class Session:
    def __init__(self, node=DATA, remote=REPO, drive=None):
        self.node = node
        self.server = node / "server"
        self.git = Register(node, remote)
        self.drive = drive or Drive()
        self.ticket = node / "ticket.json"
        self.installed = None
        self.saves = node / "snapshots"
        self.saves.mkdir(exist_ok=True)

    def owned(self, state):
        return (
            bool(state.get("owner"))
            and self.ticket.exists()
            and json.loads(self.ticket.read_text("utf8"))["id"] == state["owner"]["id"]
        )

    def status(self):
        _, state = self.git.read()
        if self.ticket.exists() and not self.owned(state):
            self.ticket.rename(self.node / ("previous-" + uuid.uuid4().hex + ".json"))
        return state

    def take(self, name, archive: ArchiveChoice | None = None, game_root=None):
        if not re.fullmatch("[A-Za-z0-9_-]{2,24}", name):
            raise ValueError("Укажите имя хоста из 2–24 латинских букв, цифр, _ или -.")
        rev, s = self.git.read()
        if s["owner"]:
            raise RuntimeError("Мир занят. Хост — " + s["owner"]["name"])
        source = s
        if archive is not None:
            if archive.latest != s["snapshot"]:
                raise RuntimeError("В облаке новая версия. Обновите список и подтвердите выбор заново.")
            # Only trust the publication from the freshly fetched history, never cached metadata.
            source = self.git.snapshots(rev).get(archive.name)
            if (
                not source
                or source["version"] != archive.number
                or not 0 < archive.number < s["version"]
                or not source.get("sha256")
            ):
                raise RuntimeError("Выбранная версия не найдена в истории публикаций.")
            if source.get("mods") != s.get("mods"):
                raise RuntimeError("У архива другой набор серверных модов. Выберите совместимую версию.")
        if not s["snapshot"]:
            self.drive.check()
        self.installed = None
        if (
            not s.get("pack")
            and game_root is None
            and s.get("mods") is not None
            and s["mods"] != mods(self.server)
        ):
            raise RuntimeError("Отличаются серверные моды. Сверьте версии .jar перед запуском.")
        owner = {"name": name, "id": uuid.uuid4().hex}
        if archive is not None:
            # Keep the latest pointer intact until a new snapshot is successfully published.
            owner["from_version"] = archive.number
        write_json(self.ticket, {**owner, "stage": "loading"})
        s = self.git.commit(rev, {**s, "owner": owner, "address": None})
        try:
            if s["snapshot"]:
                self.restore(source, s, game_root)
            elif (self.server / "world").exists():
                raise RuntimeError("В папке PoC уже есть локальный мир. Сохраните его отдельно.")
            write_json(self.ticket, {**owner, "stage": "ready"})
        except Exception:
            self.release()
            raise
        return s

    def download_world(self, s, stage):
        file = s["snapshot"]
        if not file or not re.fullmatch(r"world-[0-9a-f]{32}\.zip", file):
            raise ValueError("Неизвестный формат имени архива.")
        src = stage / "download.zip"
        self.drive.download(file, src)
        if digest(src) != s["sha256"]:
            raise ValueError("Контрольная сумма не совпала. Локальный мир сохранён.")
        unpack(src, stage / "staged")
        return stage / "staged"

    def copy_latest(self, game_root):
        # A read-only import never takes a ticket or publishes the player's changes.
        _, state = self.git.read()
        if not state.get("snapshot"):
            raise ValueError("В облаке пока нет сохранений.")
        with tempfile.TemporaryDirectory(dir=self.node) as tmp:
            stage = Path(tmp)
            saved = self.download_world(state, stage)
            client = world_pack.prepare(self, state, game_root, stage)
            self.installed = tl_profile.install(game_root, client, saved / "world", state["version"])
        return state

    def restore(self, source, state, game_root):
        with tempfile.TemporaryDirectory(dir=self.node) as tmp:
            stage = Path(tmp)
            staged = self.download_world(source, stage)
            names = [
                "world",
                "whitelist.json",
                "config/forge-common.toml",
                "config/fml.toml",
            ]
            if state.get("pack") or game_root is not None:
                client = world_pack.prepare(self, state, game_root, stage)
                release = stage / "server"
                relay = self.server / "mods" / files.RELAY
                if digest(relay) != world_pack.RELAY_HASH:
                    raise ValueError("Проверьте установку e4mc.")
                shutil.copyfile(relay, release / "mods" / files.RELAY)
                (release / "mods").rename(staged / "mods")
                names.append("mods")
                if state.get("pack"):
                    for folder in ("config", "defaultconfigs"):
                        (staged / folder).mkdir(exist_ok=True)
                        if (release / folder).exists():
                            shutil.copytree(release / folder, staged / folder, dirs_exist_ok=True)
                    shutil.copytree(self.server / "config/e4mc", staged / "config/e4mc")
                    names = [
                        "world",
                        "whitelist.json",
                        "mods",
                        "config",
                        "defaultconfigs",
                    ]
                if game_root is not None:
                    self.installed = tl_profile.install(game_root, client)
            self.replace_server(staged, names, state.get("mods"))

    def replace_server(self, staged, names, expected):
        prev = self.node / "history" / uuid.uuid4().hex
        moved = []
        try:
            for name in names:
                new, old, backup = staged / name, self.server / name, prev / name
                if not new.exists():
                    continue
                if old.exists():
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    old.rename(backup)
                moved.append((new, old, backup))
                old.parent.mkdir(parents=True, exist_ok=True)
                new.rename(old)
            if expected is not None and mods(self.server) != expected:
                raise ValueError("Не совпадают серверные моды. Запуск отменён.")
        except Exception:
            for new, old, backup in reversed(moved):
                if old.exists() and not new.exists():
                    old.rename(new)
                if backup.exists():
                    backup.rename(old)
            raise

    def current(self):
        rev, s = self.git.read()
        if not self.owned(s):
            raise RuntimeError("У этого ПК нет права записи текущего сеанса. Локальная копия сохранена.")
        return rev, s

    def announce(self, address):
        if not re.fullmatch(r"[a-z0-9.-]+\.e4mc\.link", address):
            raise ValueError("Некорректный адрес e4mc.")
        rev, s = self.current()
        return self.git.commit(rev, {**s, "address": address})

    def release(self):
        rev, s = self.current()
        updated = self.git.commit(rev, {**s, "owner": None, "address": None})
        self.ticket.unlink(missing_ok=True)
        return updated

    def publish(self):
        rev, s = self.current()
        if json.loads(self.ticket.read_text("utf8"))["stage"] != "ready":
            raise RuntimeError("Загрузка прервалась. Освободите сеанс без публикации.")
        name = "world-" + uuid.uuid4().hex + ".zip"
        archive = self.saves / name
        snapshot(self.server, archive)
        with zipfile.ZipFile(archive) as z:
            if sum(f.file_size for f in z.infolist()) > LIMIT or len(z.infolist()) > 50000:
                raise ValueError("Мир превысил лимит PoC. Архив оставлен на ПК.")
        if s.get("mods") is not None and s["mods"] != mods(self.server):
            raise RuntimeError("Восстановите прежний набор .jar для передачи этого мира.")
        sha = digest(archive)
        self.drive.upload(archive, name)
        with tempfile.TemporaryDirectory(dir=self.node) as tmp:
            check = Path(tmp) / name
            self.drive.download(name, check)
            if digest(check) != sha:
                raise ValueError("Проверка загрузки не прошла. Повторите отправку.")
        updated = self.git.commit(
            rev,
            {
                "version": s["version"] + 1,
                "owner": None,
                "address": None,
                "snapshot": name,
                "sha256": sha,
                "mods": mods(self.server),
                **({"pack": s["pack"]} if s.get("pack") else {}),
                "by": s["owner"]["name"],
            },
        )
        self.ticket.unlink(missing_ok=True)
        return updated


PORT = 25566


def prepare_mods(server, runtime, required, hashes):
    """Reuse exact files or retrieve the author's pinned artifacts from Modrinth."""
    import modsync
    import publish_mods
    if not isinstance(required, dict) or len(required) > 1024:
        raise ValueError("Проверьте список модов общего мира.")
    current = mods(server)
    if current == required:
        return
    if any(required.get(k) != v for k, v in current.items()):
        raise ValueError("Состав серверных модов не совпадает. Существующие файлы сохранены.")
    with tempfile.TemporaryDirectory(dir=server) as tmp:
        stage = Path(tmp)
        for name, sha256 in required.items():
            name = modsync.filename(name)
            if name in current:
                continue
            target = stage / name
            for source in (files.SERVER / "mods" / name, files.ROOT / "server/mods" / name):
                if source.is_file() and not source.is_symlink() and digest(source) == sha256:
                    shutil.copyfile(source, target)
                    break
            else:
                try:
                    sha512 = hashes.get(name)
                    version, _ = publish_mods.modrinth_version(sha512, runtime)
                    remote = publish_mods.download_entry(version, sha512)
                    modsync.download(remote, target)
                    if modsync.sha(target) != sha512:
                        raise ValueError("Неверная контрольная сумма.")
                except (ValueError, OSError) as exc:
                    raise ValueError(f"Поместите оригинал {name} в {server / 'mods'}. {exc}") from exc
            if digest(target) != sha256:
                raise ValueError(f"Не совпала контрольная сумма {name}.")
        (server / "mods").mkdir(exist_ok=True)
        for path in stage.iterdir():
            path.rename(server / "mods" / path.name)
    if mods(server) != required:
        raise ValueError("Состав серверных модов не совпадает.")


def prepare(node, *, initial_nick="Vlad", runtime=None, required=None, hashes=None):
    """Prepare a separate installation without touching the live world."""
    import mc_install
    import mc_runtime as mc
    server = node / "server"
    if "eula=true" not in (files.SERVER / "eula.txt").read_text("utf8").splitlines():
        raise ValueError("Сначала подтвердите EULA Minecraft при установке Forge.")
    server.mkdir(parents=True, exist_ok=True)
    if runtime is not None:
        if (server / "server.properties").exists():
            runtime.match(mc.server(server))
        if not (server / mc_install.launcher(runtime)).is_file():
            with tempfile.TemporaryDirectory(dir=node) as temp:
                stage = Path(temp)
                mc_install.provision(runtime, stage)
                for name in (*mc_install.server_files(runtime), mc.MARKER):
                    src, dst = stage / name, server / name
                    if src.is_dir():
                        shutil.copytree(src, dst, dirs_exist_ok=True)
                    elif src.is_file():
                        shutil.copy2(src, dst)
        mc_install.java(runtime.java)
        if required is not None:
            prepare_mods(server, runtime, required, hashes or {})
    elif not (server / "libraries").exists():
        with tempfile.TemporaryDirectory(dir=node) as temp:
            libraries = Path(temp) / "libraries"
            shutil.copytree(files.SERVER / "libraries", libraries)
            libraries.rename(server / "libraries")
    (server / "mods").mkdir(exist_ok=True)
    (server / "config/e4mc").mkdir(parents=True, exist_ok=True)
    if runtime is None:
        shutil.copyfile(files.ROOT / "server/mods" / files.RELAY, server / "mods" / files.RELAY)
    elif required is None and not mc_install.relay_file(server):
        try:
            mc_install.relay(runtime, server)
        except (ValueError, OSError):
            pass
    shutil.copyfile(files.ROOT / "e4mc-poc.toml", server / "config/e4mc/e4mc.toml")
    (server / "eula.txt").write_text("eula=true\n", "ascii")
    (server / "user_jvm_args.txt").write_text(
        "-Xms1G\n-Xmx4G\n-Dfile.encoding=UTF-8\n-Djava.net.preferIPv4Stack=true\n",
        "ascii",
    )
    if not (server / "whitelist.json").exists():
        write_json(server / "whitelist.json", [files.offline_profile(initial_nick)] if initial_nick else [])
    (server / "server.properties").write_text(
        f"server-ip=127.0.0.1\nserver-port={PORT}\nlevel-name=world\nonline-mode=false\nenforce-secure-profile=false\n"
        "white-list=true\nenforce-whitelist=true\nenable-rcon=false\nenable-query=false\nmax-players=10\n"
        "view-distance=8\nsimulation-distance=5\nhide-online-players=true\nmotd=Friends - Cloud PoC\n",
        "ascii",
    )
    return server
