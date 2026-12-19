"""Versioned private cloud releases. Git authenticates the bundle, Drive only stores bytes."""

import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

import files
import tl_profile as tl

RELAY_HASH = "3313a4087661a2678dcf0c26f45bb5a44aed45ad7a36b86878f60bbe1defa6b3"
MAX_SIZE = 2 * 1024**3
PRIVATE = re.compile(
    r"token|secret|password|credential|api[-_. ]?key|private[-_. ]?key|webhook|fingerprint|authlib|account|usercache|usernamecache",
    re.IGNORECASE,
)
CONFIG = {
    ".toml",
    ".json",
    ".json5",
    ".properties",
    ".cfg",
    ".yaml",
    ".yml",
    ".ini",
    ".conf",
    ".txt",
    ".snbt",
}
SKIP_OPTIONS = {
    "lastServer",
    "soundDevice",
    "fullscreenResolution",
    "overrideWidth",
    "overrideHeight",
    "telemetryOptInExtra",
    "allowServerListing",
    "quickPlayPath",
}


def allowed(name):
    parts = name.split("/")
    if len(parts) < 3 or any(
        not p
        or p.startswith(".")
        or p.endswith((" ", "."))
        or os.path.isreserved(p)
        or "\\" in p
        or ":" in p
        for p in parts
    ):
        return False
    side, folder = parts[:2]
    if side not in ("client", "server"):
        return False
    ext = Path(name).suffix.lower()
    if folder == "mods":
        return len(parts) == 3 and ext == ".jar" and not parts[2].lower().startswith("e4mc")
    if folder in ("config", "defaultconfigs"):
        return parts[2].lower() != "e4mc" and ext in CONFIG and not PRIVATE.search(name)
    return (
        side == "client"
        and len(parts) == 3
        and (
            (folder == "shaderpacks" and ext in (".zip", ".txt"))
            or (folder == "resourcepacks" and ext == ".zip")
        )
    )


def collect(profile, server, private=()):
    if not (profile / "mods").is_dir():
        raise ValueError("Не найден исходный профиль TLauncher versions/F.K.A.E с модами.")
    paths = {}
    for side, source in (("client", profile), ("server", server)):
        folders = ["mods", "config", "defaultconfigs"]
        if side == "client":
            folders += ["shaderpacks", "resourcepacks"]
        for folder in folders:
            directory = source / folder
            if directory.is_symlink() or directory.is_junction():
                raise ValueError("Папка сборки не должна быть ссылкой. " + str(directory))
            if directory.is_dir():
                for path in files.safe_files(directory):
                    name = side + "/" + path.relative_to(source).as_posix()
                    if allowed(name):
                        paths[name] = path
    # Checkboxes in the server mod manager distinguish shared from server-only mods.
    for name, path in list(paths.items()):
        if name.startswith("server/mods/"):
            client_name = "client/mods/" + path.name
            if path.name in private:
                paths.pop(client_name, None)
            else:
                paths[client_name] = path
    options = profile / "options.txt"
    if options.is_file() and not options.is_symlink():
        paths["client/options.txt"] = options
    return paths


def content(name, path):
    if path.stat().st_size > 8 * 1024**2:
        raise ValueError("Слишком большой файл настроек. " + name)
    data = path.read_bytes()
    if name == "client/options.txt":
        data = (
            "\n".join(
                line
                for line in data.decode("utf-8-sig").splitlines()
                if line.partition(":")[0] not in SKIP_OPTIONS and ":" in line
            )
            + "\n"
        ).encode()
    if re.search(
        rb'(?i)(?:token|secret|password|api[-_ ]?key|webhook)["\x27 ]*\s*[:=]\s*["\x27]?[a-z0-9_./:+-]{6,}',
        data,
    ):
        raise ValueError("Проверьте настройки на наличие личных ключей. " + name)
    return data


def write_pack(paths, archive):
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        z.writestr("forge.txt", files.VERSION)
        for name, path in sorted(paths.items()):
            if path.is_symlink() or path.is_junction():
                raise ValueError("Ссылка в составе сборки. " + name)
            if path.suffix.lower() in (".zip", ".jar"):
                if not zipfile.is_zipfile(path):
                    raise ValueError("Повреждён файл " + name)
                z.write(path, name, compress_type=zipfile.ZIP_STORED)
            else:
                z.writestr(name, content(name, path))


def unpack_pack(archive, stage):
    with zipfile.ZipFile(archive) as z:
        if len(z.infolist()) > 20000 or sum(i.file_size for i in z.infolist()) > MAX_SIZE:
            raise ValueError("Слишком большая сборка.")
        if z.getinfo("forge.txt").file_size > 64 or z.read("forge.txt").decode() != files.VERSION:
            raise ValueError("Сборка требует другую версию Forge.")
        for item in z.infolist():
            name = item.filename
            if name == "forge.txt":
                continue
            if (name != "client/options.txt" and not allowed(name)) or (
                item.external_attr >> 16
            ) & 0o170000 == 0o120000:
                raise ValueError("Недопустимый путь сборки. " + name)
            out = stage / name
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(item) as src, out.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            if out.suffix.lower() in (".jar", ".zip") and not zipfile.is_zipfile(out):
                raise ValueError("Повреждён файл " + name)
    for side in ("client", "server"):
        (stage / side / "mods").mkdir(parents=True, exist_ok=True)


def defaults(root, client):
    # The first five saves predate pack references. Use the checked-in release.
    settings = json.loads((files.ROOT / "client_settings.json").read_text("utf8"))
    for name, value in settings.items():
        dest = client / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(value.encode())
    for item in json.loads((files.ROOT / "shaders.json").read_text("utf8"))["files"]:
        dest = client / item["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        expected = item["hashes"]["sha512"]
        for src in (
            root / "versions/F.K.A.E" / item["path"],
            files.ROOT / "tools/shader-cache" / dest.name,
        ):
            if src.is_file() and tl.hash_file(src, "sha512") == expected:
                shutil.copyfile(src, dest)
                break
        else:
            tl.fetch(item["downloads"][0], dest, expected, item["fileSize"], "sha512")


def jar_map(server):
    return {p.name: tl.hash_file(p) for p in (server / "mods").glob("*.jar")}


def publish(session, paths):
    rev, state = session.git.read()
    if state.get("owner") or not state.get("snapshot"):
        raise ValueError("Сначала завершите сеанс и передайте мир.")
    with tempfile.TemporaryDirectory(dir=session.node) as tmp:
        stage = Path(tmp)
        archive = stage / "release.zip"
        write_pack(paths, archive)
        unpack_pack(archive, stage)
        digest = tl.hash_file(archive)
        name = "pack-" + digest + ".zip"
        mods = {files.RELAY: RELAY_HASH, **jar_map(stage / "server")}
        session.drive.upload(archive, name)
        check = stage / "check.zip"
        session.drive.download(name, check)
        if tl.hash_file(check) != digest:
            raise ValueError("Проверка сборки на Google Drive не прошла.")
        return session.git.commit(rev, {**state, "pack": digest, "mods": mods})


def prepare(session, state, root, stage):
    digest = state.get("pack")
    if digest:
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Некорректная версия сборки.")
        archive = stage / "release.zip"
        session.drive.download("pack-" + digest + ".zip", archive)
        if tl.hash_file(archive) != digest:
            raise ValueError("Контрольная сумма сборки не совпала.")
        unpack_pack(archive, stage)
    else:
        defaults(root, stage / "client")
        (stage / "server/mods").mkdir(parents=True)
    expected = {files.RELAY: RELAY_HASH, **jar_map(stage / "server")}
    if state.get("mods") is not None and state["mods"] != expected:
        raise ValueError("Для этой версии мира нет подходящей сборки. Владельцу нужно опубликовать её.")
    return stage / "client"
