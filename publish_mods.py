"""Owner-side release builder. Only signed metadata and official Modrinth URLs go to Drive."""

import json
import os
import subprocess
import urllib.error
from pathlib import Path

import cloud_sync as sync
import files
import modsync as ms

HOME = files.ROOT / "cloud-local" / "packs"
SECRET = Path(os.environ["LOCALAPPDATA"]) / "MCFriendsPOC" / "fkae-owner.key"
FOLDER = "F.K.A.E Packs"
NAME = "fkae.json"
PROFILE = HOME / "preferences.json"
CHANNEL = HOME / "channel.json"
CURRENT = HOME / NAME


def load(path):
    return json.loads(path.read_text("utf8")) if path.is_file() else {}


def preferences(**changes):
    ms.atomic(PROFILE, {**load(PROFILE), **changes})


def profile():
    return Path(load(PROFILE).get("profile") or ms.detect_profile())


def signer():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if not SECRET.exists():
        if CHANNEL.exists() or CURRENT.exists():
            raise ValueError(
                "Нет ключа издателя на этом ПК. Выполните публикацию с компьютера владельца."
            )
        key = Ed25519PrivateKey.generate()
        SECRET.parent.mkdir(parents=True, exist_ok=True)
        with SECRET.open("xb") as f:
            f.write(key.private_bytes_raw())
    return Ed25519PrivateKey.from_private_bytes(SECRET.read_bytes())


def public_key(key):
    return key.public_key().public_bytes_raw().hex()


def modrinth_version(digest, runtime=None):
    if not isinstance(digest, str) or len(digest) != 128 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("Неверная контрольная сумма мода.")
    try:
        with ms.request("https://api.modrinth.com/v2/version_file/" + digest + "?algorithm=sha512") as r:
            version = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError("Этот файл не опубликован на Modrinth.") from e
        raise
    with ms.request("https://api.modrinth.com/v2/project/" + version["project_id"]) as response:
        project = json.load(response)
    game, loader = (runtime.game, runtime.loader) if runtime else (ms.GAME, "Forge")
    if game not in version["game_versions"] or loader.lower() not in version["loaders"]:
        raise ValueError(f"Файл не отмечен для {loader} {game} на Modrinth.")
    return version, project


def download_entry(version, digest):
    found = next((x for x in version["files"] if x["hashes"]["sha512"] == digest), None)
    if not found or type(found["size"]) is not int or not 0 < found["size"] <= ms.MAX_JAR:
        raise ValueError("Не удалось подтвердить размер и контрольную сумму файла Modrinth.")
    ms.valid_url(found["url"])
    return {
        "name": ms.filename(found["filename"]),
        "url": found["url"],
        "sha512": digest,
        "size": found["size"],
        "version": version["version_number"],
        "project": version["project_id"],
    }


def entry(path):
    digest = ms.sha(path)
    try:
        version, project = modrinth_version(digest)
        details = download_entry(version, digest)
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}") from exc
    if project.get("server_side") == "unsupported":
        raise ValueError(f"{path.name} — клиентский мод. Установите его через «Мой профиль».")
    if project.get("client_side") == "unsupported":
        raise ValueError(f"{path.name} нужен только серверу. Снимите отметку с этого файла.")
    if details["size"] != path.stat().st_size:
        raise ValueError(f"Файл {path.name} не совпадает с версией на Modrinth.")
    return details


def build(paths, server, number, key, lookup=entry):
    if any(p not in server or p.name.lower().startswith("e4mc") for p in paths):
        raise ValueError("Проверьте выбор общих модов.")
    for p in server:
        if not ms.plain(p).is_file():
            raise ValueError("Мод недоступен. Обновите список.")
    ms.inspect_mods(server, "SERVER")
    ms.inspect_mods(paths, "CLIENT")
    mods = [lookup(p) for p in sorted(paths)]
    required = {e["project"] for e in mods}
    if len(required) != len(mods):
        raise ValueError("В сборке повторяются проекты Modrinth.")
    pack = {"format": 1, "game": ms.GAME, "forge": ms.FORGE, "version": number, "mods": mods}
    envelope = {"pack": pack, "signature": key.sign(ms.canonical(pack)).hex()}
    ms.verify(envelope, public_key(key))
    return envelope


def remote(*args):
    if not sync.CFG.is_file() or not sync.RCLONE.is_file():
        raise ValueError("На компьютере издателя нужно подключить Google Drive через setup_poc.py.")
    try:
        return sync.run(
            [
                sync.RCLONE,
                "--config",
                sync.CFG,
                "--retries",
                "2",
                "--low-level-retries",
                "3",
                "--log-level",
                "ERROR",
                *args,
            ],
            timeout=55,
            desc="Google Drive",
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("Google Drive не ответил вовремя. Повторите публикацию.") from e


def remote_file():
    result = json.loads(
        remote("lsjson", "friends:" + FOLDER, "--max-depth", "1", "--files-only", "--include", NAME)
    )
    if len(result) > 1:
        raise RuntimeError("На Диске несколько fkae.json. Устраните дубликаты.")
    return result[0]["ID"] if result else None


def publish(paths):
    if (sync.DATA / "ticket.json").exists():
        raise RuntimeError("Сначала завершите передачу облачного мира.")
    server = sorted((files.ROOT / "server/mods").glob("*.jar"))
    key = signer()
    channel = load(CHANNEL)
    public = public_key(key)
    if channel and public != channel["key"]:
        raise ValueError("Список подписан другим издателем.")
    remote("mkdir", "friends:" + FOLDER)
    ident = remote_file()
    if channel and channel["file_id"] != ident:
        raise ValueError("Файл обновлений перемещён или заменён. Проверьте Google Drive.")
    dest = "friends:" + FOLDER + "/" + NAME
    previous = {}
    if ident:
        prev = json.loads(remote("cat", dest))
        previous = ms.verify(prev, public)
    if load(CURRENT).get("pack", {}).get("version", 0) > previous.get("version", 0):
        raise ValueError("На Диске нет последней публикации. Проверьте общий файл.")
    result = build(paths, server, previous.get("version", 0) + 1, key, lookup=entry)
    if previous.get("mods") == result["pack"]["mods"]:
        result = prev
    else:
        ms.atomic(HOME / "candidate.json", result)
        remote("copyto", HOME / "candidate.json", dest, "--checksum")
        if json.loads(remote("cat", dest)) != result:
            raise ValueError("Не удалось подтвердить загрузку списка. Повторите публикацию.")
        after = remote_file()
        if not after or (ident and after != ident):
            raise ValueError("Идентификатор файла изменился. Проверьте папку обновлений.")
        ident = after
    ms.atomic(CHANNEL, {"key": public, "file_id": ident, "web": channel.get("web", False)})
    ms.atomic(HOME / "history" / f"{result['pack']['version']}.json", result)
    ms.atomic(CURRENT, result)
    return result["pack"]


def sync_self(folder):
    channel = load(CHANNEL)
    pack = ms.read_channel(channel, CURRENT)
    return pack, ms.sync_profile(folder, pack, channel["key"])


def matching_release():
    """Include a release in local world backups only when every required mod matches."""
    if not CURRENT.exists() or not CHANNEL.exists():
        return None
    try:
        envelope = load(CURRENT)
        obj = ms.verify(envelope, load(CHANNEL)["key"])
        private = set(load(PROFILE).get("private", []))
        hashes = sorted(ms.sha(path) for path in files.common_jars() if path.name not in private)
        if hashes == sorted(item["sha512"] for item in obj["mods"]):
            return envelope
    except (OSError, ValueError, KeyError, TypeError):
        # A missing or unreadable local manifest must not prevent a world backup.
        return None
    return None
