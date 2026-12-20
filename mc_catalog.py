"""Match published desktop profiles with dedicated server and client artifacts."""

import concurrent.futures
import json
import os
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, urlparse
from xml.etree import ElementTree

import mc_client
import mc_install as install
import mc_runtime as mc
import modsync

TL_PATH = "/update/downloads/versions/new5/"
TL_HOSTS = ("repo.tl.vg", "repo.fastrepo.org", "repo.tlauncher.org")
MOJANG = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
E4MC = "https://api.modrinth.com/v2/project/qANg5Jrr/version"
NEO = "https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml"
CACHE = install.CACHE / "catalog-v1.json"
MAX_AGE = 12 * 3600
LOADERS = ("Fabric", "Forge", "NeoForge", "Quilt")


def tl_json(resource):
    # Derive the path ourselves. Never follow manifest URLs for installers.
    for host in TL_HOSTS:
        try:
            return json.loads(install.read("https://" + host + TL_PATH + resource))
        except (OSError, ValueError) as exc:
            last = exc
    raise ValueError(f"Каталог TLauncher недоступен. {last}")


def profile_version(game, loader):
    prefix = {"Forge": "", "Fabric": "fabric/", "Quilt": "quilt/"}[loader]
    name = f"{loader} {game}"
    data = tl_json(prefix + quote(name) + ".json")
    rt = mc.descriptor(data, name)
    if rt.game != game or rt.loader != loader:
        raise ValueError("Описание профиля расходится с каталогом.")
    if loader == "Quilt":
        # The original TL preset predates the minimum required by bundled QSL modules.
        options = json.loads(
            install.read(f"https://meta.quiltmc.org/v3/versions/loader/{game}")
        )
        stable = [
            item["loader"]["version"]
            for item in options
            if re.fullmatch(r"\d+\.\d+\.\d+", item["loader"]["version"])
        ]
        version = max(stable, key=lambda version: tuple(map(int, version.split("."))))
        rt = mc.Runtime(game, loader, version, rt.java)
    return rt


def neoforge_versions(raw):
    versions = {}
    for entry in ElementTree.fromstring(raw).findall("./versioning/versions/version"):
        value = entry.text or ""
        if not re.fullmatch(r"\d+(?:\.\d+){2,3}", value):
            continue
        parts = tuple(map(int, value.split(".")))
        if parts[0] in (20, 21) and len(parts) == 3:
            game = (1, *parts[:2])
        elif parts[0] >= 26 and len(parts) == 4:
            game = parts[:3]
        else:
            continue
        game = ".".join(map(str, game[:-1] if game[-1] == 0 else game))
        versions[game] = max(versions.get(game, ()), parts)
    return {game: ".".join(map(str, ver)) for game, ver in versions.items()}


def release_index(versions):
    pairs = {}
    for release in sorted(versions, key=lambda v: v["date_published"], reverse=True):
        if (
            release["version_type"] != "release"
            or release.get("status", "listed") != "listed"
        ):
            continue
        file = next((f for f in release["files"] if f["primary"]), None)
        if (
            not file
            or not re.fullmatch(r"e4mc[\w.+-]*\.jar", file["filename"])
            or not re.fullmatch("[0-9a-f]{128}", file["hashes"]["sha512"])
            or urlparse(file["url"]).hostname != "cdn.modrinth.com"
        ):
            continue
        for game in release["game_versions"]:
            for loader in LOADERS:
                if loader.lower() in release["loaders"]:
                    pairs.setdefault((game, loader), (release["version_number"], file))
    return pairs


def match_catalog(mojang, tl, releases, neo, resolve=profile_version):
    games = {v["id"] for v in mojang["versions"] if v["type"] == "release"}
    pairs = release_index(releases)
    profiles = {}
    audit = []
    for item in tl["versions"]:
        title = item["id"]
        variant, _, game = title.partition(" ")
        loader = {"FabricSodium": "Fabric", "QuiltSodium": "Quilt"}.get(
            variant, variant
        )
        audit.append((title, game, loader))
        if loader in LOADERS and game in games and (game, loader) in pairs:
            profiles.setdefault((game, loader), []).append(title)
    for game in neo:
        if game in games and (game, "NeoForge") in pairs:
            profiles[game, "NeoForge"] = []
    rows = []
    errors = {}

    def inspect(pair):
        game, loader = pair
        version, file = pairs[pair]
        try:
            mc.game_number(game)
        except ValueError as exc:
            return None, str(exc)
        try:
            if loader == "NeoForge":
                rt = mc.Runtime(game, loader, neo[game], mc.java_major(game))
            else:
                rt = resolve(game, loader)
            if install.forge18(rt):
                version, file = "6.0.0-forge", install.FORGE18_RELAY
            return dict(
                id=rt.key,
                runtime=rt.wire(),
                relay=version,
                file=file,
                source="TLauncher" if profiles[pair] else "NeoForge",
            ), ""
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            return None, str(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        for pair, (row, reason) in zip(profiles, pool.map(inspect, profiles)):
            if row:
                rows.append(row)
            else:
                errors[pair] = reason
    rows.sort(key=lambda r: LOADERS.index(r["runtime"][1]))
    rows.sort(key=lambda r: mc.game_number(r["runtime"][0]), reverse=True)
    by_pair = {(r["runtime"][0], r["runtime"][1]): r["id"] for r in rows}
    checks = []
    for title, game, loader in audit:
        pair = game, loader
        reason = errors.get(pair, "")
        if game not in games:
            reason = "Нет релиза Mojang"
        elif loader not in LOADERS:
            reason = "Нет подходящего серверного загрузчика"
        elif pair not in pairs:
            reason = "Нет релиза e4mc для этой пары"
        checks.append(
            dict(
                profile=title,
                relay=pairs.get(pair, ("",))[0],
                id=by_pair.get(pair, ""),
                reason=reason,
            )
        )
    if not rows:
        raise ValueError(
            "Не удалось подтвердить совместимые версии. Обновите каталог позже."
        )
    return dict(
        timestamp=int(time.time()),
        rows=rows,
        checked=checks,
        neo=bool(neo),
        releases=len(games),
        gameCount=len({row["runtime"][0] for row in rows}),
        failures=sum(1 for g, l in errors if not g.startswith("1.17")),
    )


def scan():
    mojang = json.loads(install.read(MOJANG))
    tl = tl_json("version_manifest.json")
    releases = json.loads(install.read(E4MC))
    try:
        neo = neoforge_versions(install.read(NEO))
    except (OSError, ValueError, ElementTree.ParseError):
        neo = {}
    return match_catalog(mojang, tl, releases, neo)


def catalog(refresh=False):
    old = None
    if CACHE.is_file():
        try:
            old = mc.read_json(CACHE)
            if not old["rows"] or not isinstance(old["timestamp"], int):
                old = None
            else:
                view(old)
                for row in old["rows"]:
                    rt = mc.Runtime.parse(row["runtime"])
                    if install.forge18(rt):
                        row.update(relay="6.0.0-forge", file=install.FORGE18_RELAY)
                    if row["id"] != rt.key:
                        raise ValueError("Повреждён кэш версий.")
        except (ValueError, OSError, KeyError, TypeError):
            old = None
    if old and not refresh and 0 <= time.time() - old["timestamp"] < MAX_AGE:
        return old
    try:
        result = scan()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        if old:
            return dict(old, warning="Сеть недоступна. Показываем сохранённый каталог.")
        raise ValueError(f"Не удалось обновить версии. {exc}") from exc
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    modsync.atomic(CACHE, result)
    return result


# Verified by installation, join and mixed mods on one PC; see MULTIVERSION.md.
LOCAL_QA = {
    "1.20.1-fabric-0.17.2-j17": (
        ("1.20.1", "Fabric", "0.17.2", 17), "6.2.3-fabric",
        "de52773df77c5653500b139781173386e4e779bcfae79a91c93e4c3cd31ba412c3b1110360701efa6433733a6f6cf7738c11cbdafc88fccad786ef7412eabf1a",
    ),
    "1.21.1-neoforge-21.1.268-j21": (
        ("1.21.1", "NeoForge", "21.1.268", 21), "6.2.3-neoforge",
        "6d029c61c71503dbf03710a0a944b462fc0351a862db773d4ffe39ffe8d8a205d12a4f031361d82867d365a2335abbdc91859a2777108ca4c9c14fe243b92197",
    ),
}


def locally_verified(row):
    try:
        actual = (tuple(row["runtime"]), row["relay"], row["file"]["hashes"]["sha512"])
    except (KeyError, TypeError):
        return False
    return LOCAL_QA.get(row["id"]) == actual


def local_only(row):
    file = row.get("file") or {}
    return install.local_only(mc.Runtime.parse(row["runtime"]), file.get("filename", ""),
                              file.get("hashes", {}).get("sha512"))


def view(data):
    warning = data.get("warning", "")
    if not warning and (data["failures"] or not data["neo"]):
        warning = "Часть профилей не удалось проверить. Можно обновить список."
    return dict(
        rows=[
            {**{k: row[k] for k in ("id", "runtime", "relay", "source")},
             "localQA": locally_verified(row), "localOnly": local_only(row)}
            for row in data["rows"]
        ],
        games=data["gameCount"],
        checked=len(data["checked"]),
        warning=warning,
    )


def downloads(home):
    base = modsync.plain(home / "downloads")
    return modsync.plain(base / "versions")


def destination(home, name):
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[\w .()+-]{1,60}", name)
        or name.startswith((".", " "))
        or name.endswith((".", " "))
        or os.path.isreserved(name)
    ):
        raise ValueError("Дайте сборке имя до 60 символов без специальных знаков.")
    folder = downloads(home)
    if (folder / name).exists():
        raise ValueError("Сборка с таким именем уже есть. Выберите другое имя или верните её через «Из папки».")
    return folder / name


def create(home, row, name, progress):
    target = destination(home, name)
    rt = mc.Runtime.parse(row["runtime"])
    if rt.key != row["id"] or rt.loader not in LOADERS:
        raise ValueError("Обновите список версий.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "profile"
        stage.mkdir()
        (stage / "mods").mkdir()
        progress(f"Проверяем Java {rt.java}")
        binary = install.java(rt.java)
        if not local_only(row):
            progress(f"Скачиваем e4mc и зависимости для {rt.loader}")
            with tempfile.TemporaryDirectory(dir=tmp) as mods:
                folder = Path(mods)
                (folder / "mods").mkdir()
                relay = install.relay(rt, folder, release=row["file"])
                if not relay or modsync.sha(relay) != row["file"]["hashes"]["sha512"]:
                    raise ValueError("Не удалось подтвердить файл e4mc.")
        progress(f"Готовим сервер {rt.loader} {rt.version}")
        install.template(rt)
        progress(f"Устанавливаем Minecraft {rt.game} и загрузчик")
        mc_client.install(rt, binary)
        mc.record(stage, rt)
        modsync.atomic(
            stage / ".fkae-catalog.json",
            {"localOnly": True} if local_only(row) else
            dict(relay=row["relay"], sha512=row["file"]["hashes"]["sha512"]),
        )
        stage.rename(target)
    return target
