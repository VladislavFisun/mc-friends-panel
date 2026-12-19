"""World-only snapshots and file deltas. Only install a completed, verified tree."""

import hashlib
import json
import os
import re
import shutil
import stat
import zipfile
from pathlib import Path

MAX_BYTES = 2 * 1024**3
MAX_FILES = 50_000
MAX_DESCRIPTION = 24 * 1024**2
FORBIDDEN = {
    ".jar",
    ".exe",
    ".dll",
    ".cmd",
    ".bat",
    ".ps1",
    ".com",
    ".msi",
    ".scr",
    ".lnk",
}
META = "delta.json"


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tree_hash(index):
    return hashlib.sha256(canonical(index)).hexdigest()


def check_path(name):
    parts = name.split("/")
    if (
        len(name) > 1024
        or "\\" in name
        or ":" in name
        or any(
            p in {"", ".", ".."}
            or p.endswith((" ", "."))
            or os.path.isreserved(p)
            or p.casefold() == "session.lock"
            for p in parts
        )
        or Path(name).suffix.casefold() in FORBIDDEN
    ):
        raise ValueError(f"Недопустимый путь мира: {name!r}")


def validate_index(index):
    if (
        not isinstance(index, dict)
        or len(index) > MAX_FILES
        or "level.dat" not in index
    ):
        raise ValueError("Неполный мир или превышен лимит файлов.")
    total = 0
    names = set()
    for name, info in index.items():
        check_path(name)
        if name.casefold() in names:
            raise ValueError("Совпадающие имена файлов мира.")
        names.add(name.casefold())
        if not (
            isinstance(info, list)
            and len(info) == 2
            and type(info[0]) is int
            and info[0] >= 0
            and isinstance(info[1], str)
            and re.fullmatch("[0-9a-f]{64}", info[1])
        ):
            raise ValueError("Некорректный размер или хеш.")
        total += info[0]
    if total > MAX_BYTES:
        raise ValueError("Мир превышает 2 ГиБ.")
    return total


def index_world(world):
    if not world.is_dir() or world.is_symlink() or world.is_junction():
        raise ValueError("Требуется обычная папка мира.")
    result = {}

    def scan(directory):
        for path in directory.iterdir():
            if path.is_symlink() or path.is_junction():
                raise ValueError("В мире обнаружена ссылка.")
            if path.is_dir():
                scan(path)
            elif path.name.casefold() != "session.lock":
                name = path.relative_to(world).as_posix()
                check_path(name)
                if not path.is_file():
                    raise ValueError("В мире обнаружен необычный файл.")
                result[name] = [path.stat().st_size, digest(path)]

    scan(world)
    validate_index(result)
    return result


def describe(base, current):
    validate_index(base)
    validate_index(current)
    return {
        "base_hash": tree_hash(base),
        "result_hash": tree_hash(current),
        "added": {k: current[k] for k in current.keys() - base.keys()},
        "modified": {
            k: [base[k], current[k]]
            for k in current.keys() & base.keys()
            if base[k] != current[k]
        },
        "deleted": {k: base[k] for k in base.keys() - current.keys()},
    }


def pack(world, archive, current, base=None):
    """base=None produces a complete ZIP, otherwise only added/changed payloads."""
    validate_index(current)
    names = current.keys()
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        if base is not None:
            delta = describe(base, current)
            data = canonical(delta)
            if len(data) > MAX_DESCRIPTION:
                raise ValueError("Слишком большое описание патча.")
            z.writestr(META, data)
            names = delta["added"].keys() | delta["modified"].keys()
        for name in sorted(names):
            z.write(world / name, "world/" + name)
    # Detect a server still writing during capture, before any upload.
    if index_world(world) != current:
        raise ValueError("Мир изменился во время упаковки. Остановите сервер.")


def _plan(base, delta):
    try:
        if delta["base_hash"] != tree_hash(base):
            raise ValueError("Патч предназначен для другой исходной версии.")
        expected = base.copy()
        for name in delta["deleted"]:
            del expected[name]
        expected.update(delta["added"])
        for name, (_, after) in delta["modified"].items():
            expected[name] = after
        validate_index(expected)
        # Reconstruct the canonical operation sets, including every previous hash.
        if describe(base, expected) != delta:
            raise ValueError("Противоречивое описание патча.")
        return expected
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Некорректный патч.") from exc


def unpack_into(archive, staging, expected_hash, *, patch=False):
    """Only for a disposable staging directory. Never mutate the live server."""
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        if len(entries) > MAX_FILES + int(patch):
            raise ValueError("Слишком много файлов.")
        if len(set(z.namelist())) != len(entries):
            raise ValueError("Повтор записи в ZIP.")
        payload = {}
        total = 0
        for item in entries:
            if (
                item.is_dir()
                or item.orig_filename != item.filename
                or stat.S_ISLNK(item.external_attr >> 16)
            ):
                raise ValueError("Недопустимая запись в ZIP.")
            if patch and item.filename == META and item.file_size <= MAX_DESCRIPTION:
                continue
            if not item.filename.startswith("world/"):
                raise ValueError("Лишний файл вне мира.")
            name = item.filename[6:]
            check_path(name)
            total += item.file_size
            payload[name] = item
        if total > MAX_BYTES or len({n.casefold() for n in payload}) != len(payload):
            raise ValueError("Лимит размера или совпадение имён в ZIP.")
        if shutil.disk_usage(staging.parent).free < total:
            raise OSError("Недостаточно места для распаковки.")
        if patch:
            if META not in z.namelist():
                raise ValueError("Нет описания патча.")
            delta = json.loads(z.read(META))
            base = index_world(staging)
            target = _plan(base, delta)
            if (
                tree_hash(target) != expected_hash
                or payload.keys() != delta["added"].keys() | delta["modified"].keys()
                or any(target[k][0] != v.file_size for k, v in payload.items())
            ):
                raise ValueError("Содержимое патча не соответствует описанию.")
            for name in delta["deleted"].keys() | delta["modified"].keys():
                (staging / name).unlink()
        else:
            staging.mkdir()
        for name, item in payload.items():
            dest = staging / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(item) as src, dest.open("xb") as dst:
                shutil.copyfileobj(src, dst, 1024**2)
    result = index_world(staging)
    if tree_hash(result) != expected_hash:
        raise ValueError("Итоговый хеш дерева мира не совпал.")
    return result
