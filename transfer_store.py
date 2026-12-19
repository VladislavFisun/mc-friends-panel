"""A single, dedicated folder. No credential sharing or automatic permission changes."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

import cloud_sync
from world_delta import canonical, digest

MAX_JSON = 12 * 1024**2


def check_name(name):
    if not re.fullmatch(
        r"(?:world|hosts|feed)\.json|(?:world|patch)-[a-f0-9]{32}\.zip", name
    ):
        raise ValueError("Неизвестный тип файла передачи.")


class Folder:
    def read(self, name):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            self.get(name, path, MAX_JSON)
            return json.loads(path.read_bytes())

    def write(self, name, data, *, create=False):
        encoded = canonical(data)
        if len(encoded) > MAX_JSON:
            raise ValueError("Слишком большой журнал. Сохраните локальную копию.")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.write_bytes(encoded)
            self.put(name, path, create=create)
        if self.read(name) != data:
            raise RuntimeError(f"Не удалось подтвердить запись {name}.")


class Directory(Folder):
    """For local tests and shared filesystems. Not a cloud sync acknowledgement."""

    def __init__(self, path):
        self.path = Path(path).resolve(strict=True)
        if not self.path.is_dir():
            raise ValueError("Требуется папка обмена.")

    def file(self, name):
        check_name(name)
        path = self.path / name
        if path.is_symlink() or path.is_junction():
            raise ValueError("Ссылки в папке обмена не разрешены.")
        return path

    def get(self, name, dest, limit):
        path = self.file(name)
        if path.stat().st_size > limit:
            raise ValueError("Превышен размер файла передачи.")
        shutil.copyfile(path, dest)

    def put(self, name, source, *, create):
        target = self.file(name)
        if create and target.exists():
            if digest(target) == digest(source):
                return
            raise FileExistsError(name)
        if not create and not target.exists():
            raise FileNotFoundError(name)
        tmp = self.path / (uuid.uuid4().hex + ".tmp")
        try:
            shutil.copyfile(source, tmp)
            if create:
                os.link(tmp, target)
            else:
                tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)


class RcloneDrive(Folder):
    """Use the local 'friends' OAuth configuration, rooted by Drive folder ID."""

    def __init__(self, folder, *, config=None):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{10,150}", folder):
            raise ValueError("Укажите ID папки Google Drive.")
        self.folder = folder
        self.config = config or cloud_sync.CFG

    def _run(self, *args):
        if not self.config.is_file() or not cloud_sync.RCLONE.is_file():
            raise RuntimeError("Настройте rclone и личный аккаунт Google Drive.")
        p = subprocess.run(
            [
                cloud_sync.RCLONE,
                "--config",
                self.config,
                "--drive-root-folder-id",
                self.folder,
                "--retries",
                "1",
                "--low-level-retries",
                "2",
                "--log-level",
                "ERROR",
                *args,
            ],
            check=False,
            capture_output=True,
            timeout=900,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if p.returncode:
            # Unknown outcome, timeout or rate limit must not create another version.
            reason = p.stderr.lower()
            if any(
                code in reason
                for code in (
                    b"insufficientfilepermissions",
                    b"insufficient permissions for this file",
                    b"does not have sufficient permissions",
                    b"cannotmodify",
                    b"storagequotaexceeded",
                    b"teamdrivefilelimitexceeded",
                    b"insufficientpermissions",
                )
            ):
                raise PermissionError(
                    "Google Drive отказал в записи или закончилось место."
                )
            raise OSError(
                f"Google Drive не подтвердил операцию (код {p.returncode}). Проверьте соединение и права."
            )
        return p.stdout

    def _entry(self, name):
        check_name(name)
        listing = json.loads(
            self._run(
                "lsjson",
                "friends:",
                "--files-only",
                "--max-depth",
                "1",
                "--include",
                name,
            )
        )
        if not listing:
            return None
        if len(listing) != 1 or listing[0]["Name"] != name or not listing[0].get("ID"):
            raise ValueError(f"Неоднозначное имя на Диске: {name}.")
        return listing[0]

    def get(self, name, dest, limit):
        item = self._entry(name)
        if not item:
            raise FileNotFoundError(
                f"На Drive не виден {name}. Проверьте аккаунт и доступ."
            )
        if not 0 <= item["Size"] <= limit:
            raise ValueError("Превышен размер файла передачи.")
        self._run("copyto", "--ignore-times", "friends:" + name, dest)
        if dest.stat().st_size != item["Size"]:
            raise ValueError("Файл изменился при скачивании. Повторите проверку.")

    def put(self, name, source, *, create):
        before = self._entry(name)
        if create and before:
            with tempfile.TemporaryDirectory() as tmp:
                copy = Path(tmp) / name
                self.get(name, copy, source.stat().st_size)
                if digest(copy) == digest(source):
                    return
            raise FileExistsError(name)
        if not create and not before:
            raise FileNotFoundError(f"Пропал {name}. Создание новой копии отменено.")
        self._run(
            "copyto",
            "--immutable" if create else "--ignore-times",
            source,
            "friends:" + name,
        )
        after = self._entry(name)
        if not after or (before and before["ID"] != after["ID"]):
            raise RuntimeError("Проверьте ID и доступность файла на Диске.")


def open_folder(location):
    if location.startswith("drive:"):
        return RcloneDrive(location[6:])
    if not Path(location).is_absolute():
        raise ValueError("Нужен абсолютный путь или drive:ID.")
    return Directory(location)
