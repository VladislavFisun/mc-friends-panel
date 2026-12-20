"""Build isolated server templates from publisher artifacts and cache verified downloads."""

import hashlib
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree

import files
import mc_runtime as mc

CACHE = files.ROOT / "tools/minecraft"
LOCK = threading.RLock()
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Temurin HotSpot JRE, Windows x64. Keep bootstrap and in-app installs on
# the same verified release without requiring the GitHub releases API.
JRE = {
    17: ("17.0.21.1", 2, "739d8f2fd286dc2736d55cc8c9260980baefd275ad48cda242335bb0f08e0795"),
    21: ("21.0.13.1", 2, "e15ee1e54a5a3b38027a09cedfa87bc3348d7dd3ce50866dd3d9671d7fffc6c1"),
    25: ("25.0.5.1", 2, "3260a1b9899f30ac80d737daafc053042c525249f52d066101fbf81d78d73f25"),
}
# Forge 38 predates automatic loading of nested libraries. Later e4mc
# builds also need MixinExtras, which this Forge cannot discover.
FORGE18_RELAY = {
    "filename": "e4mc-forge-6.0.0.jar",
    "url": "https://cdn.modrinth.com/data/qANg5Jrr/versions/wLyen3Df/e4mc-forge-6.0.0.jar",
    "hashes": {"sha512": "b13f9b84311407da7817c949e45dd3eba1c8119be788860bfbe4ad9e410083a1ed4b08895cb8e15024b36f31e6f09a9476d7b7a307c3eaa1a7c73ede6bbbf5d0"},
}
LOCAL_ONLY = "Только на этом ПК. Эта версия e4mc несовместима с Minecraft 26.3. Обновите сборку через каталог."
ADAPTER_SHA256 = "9a09ce20c8068babda30c459a11b85100be5b8aca526916286c8545cdfd91c47"
FORGE_READ_SHA256 = "be5992b351b4ba08217cf62cae48668df8189d61a71aba38b131448e7ca3c999"
# The adapter is specific to these two publisher artifacts. Never apply
# it to arbitrary mods selected by the user or offered by a peer.
RELAYS_263 = {
    "Fabric": (
        "RNDvrMAd", "e4mc-fabric-6.2.3-modern.jar",
        "4e5dac0458cd533346d7a9572582a19f2f775371027ff0bfe445e025c2fa16ce22d9da924e73f64806373f82257e32b0e264cb0c29feaaa40fb03b6ff2cae8c9",
    ),
    "NeoForge": (
        "HXD8kS5O", "e4mc-neoforge-6.2.3.jar",
        "6d029c61c71503dbf03710a0a944b462fc0351a862db773d4ffe39ffe8d8a205d12a4f031361d82867d365a2335abbdc91859a2777108ca4c9c14fe243b92197",
    ),
}
SERVER_FILES = (
    "libraries",
    "server.jar",
    "fabric-server-launch.jar",
    "quilt-server-launch.jar",
    "fabric-server-launcher.properties",
    "quilt-server-launcher.properties",
)


def request(url):
    if urlparse(url).scheme != "https":
        raise ValueError("Для установки требуется HTTPS.")
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "FKAE/mc-friends-panel"}),
        timeout=45,
    )


def retry_transfer(fn):
    """Retry transient transport failures without accepting unverified data."""
    @wraps(fn)
    def wrapped(*args, **kwargs):
        for attempt in range(3):
            try:
                return fn(*args, **kwargs)
            except (urllib.error.URLError, ConnectionError, TimeoutError,
                    ssl.SSLEOFError, http.client.IncompleteRead) as exc:
                if attempt == 2 or isinstance(getattr(exc, "reason", None), ssl.SSLCertVerificationError):
                    raise
                if isinstance(exc, urllib.error.HTTPError) and exc.code not in (408, 500, 502, 503, 504):
                    raise
                time.sleep(2 ** attempt)
    return wrapped


@retry_transfer
def read(url, limit=8_000_000):
    with request(url) as stream:
        result = stream.read(limit + 1)
    if len(result) > limit:
        raise ValueError("Превышен размер описания версии.")
    return result


def digest(path, algorithm):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


@retry_transfer
def download(url, expected, limit=256 * 1024**2):
    algo = {40: "sha1", 64: "sha256", 128: "sha512"}.get(len(expected))
    if not algo or not re.fullmatch("[0-9a-f]+", expected):
        raise ValueError("Не удалось получить контрольную сумму файла.")
    cache = CACHE / "downloads"
    cache.mkdir(parents=True, exist_ok=True)
    file = files.io_path(cache / expected) if len(str(cache / expected)) >= 248 else cache / expected
    if file.is_file() and digest(file, algo) == expected:
        return file
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        stage = Path(tmp) / "artifact"
        with request(url) as response, stage.open("wb") as target:
            while chunk := response.read(512 * 1024):
                if target.tell() + len(chunk) > limit:
                    raise ValueError("Слишком большой файл установки.")
                target.write(chunk)
        if digest(stage, algo) != expected:
            raise ValueError(f"Контрольная сумма {urlparse(url).netloc} не совпала.")
        os.replace(stage, file)
    return file


def java_version(exe):
    exe = Path(exe)
    release = exe.parent.parent / "release"
    if exe.is_file() and release.is_file():
        match = re.search(
            r'^JAVA_VERSION="([0-9]+)(?:[."]|$)',
            release.read_text("utf8"),
            re.MULTILINE,
        )
        if match:
            return int(match[1])


def java_release(major):
    version, build, sha = JRE[major]
    return (
        f"https://github.com/adoptium/temurin{major}-binaries/releases/download/"
        f"jdk-{version}%2B{build}/OpenJDK{major}U-jre_x64_windows_hotspot_{version}_{build}.zip",
        sha,
    )


def java(major, *, install=True):
    if type(major) is not int or major not in (17, 21, 25):
        raise ValueError("Неподдерживаемая версия Java.")
    target = CACHE / f"java-{major}"
    exe = target / "bin/java.exe"
    if java_version(files.JAVA) == major:
        return files.JAVA
    if java_version(exe) == major:
        return exe
    import tl_profile

    root = Path(tl_profile.settings()[0])
    for candidate in (root / "runtime").glob("*/*/*/bin/java.exe"):
        if java_version(candidate) == major:
            return candidate
    if not install:
        raise ValueError(
            f"Нужна Java {major}. Откройте подготовку окружения для этого мира."
        )
    with LOCK:
        if java_version(exe) == major:
            return exe
        CACHE.mkdir(parents=True, exist_ok=True)
        archive = download(*java_release(major))
        with (
            tempfile.TemporaryDirectory(dir=CACHE) as tmp,
            zipfile.ZipFile(archive) as z,
        ):
            z.extractall(tmp)
            home = next(Path(tmp).glob("*/bin/java.exe"), None)
            if not home or java_version(home) != major:
                raise ValueError(f"Не удалось проверить Java {major}.")
            home.parent.parent.rename(target)
    return exe


def maven(url):
    for algorithm in ("sha256", "sha1"):
        try:
            checksum = read(url + "." + algorithm, 1024).decode().split()[0].lower()
        except urllib.error.HTTPError as exc:
            if exc.code != 404 or algorithm == "sha1":
                raise
            continue
        return download(url, checksum)


def vanilla(game):
    cache = CACHE / "versions"
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / (game + ".json")
    if not path.exists():
        manifest = json.loads(
            read("https://launchermeta.mojang.com/mc/game/version_manifest_v2.json")
        )
        entry = next(
            (
                d
                for d in manifest["versions"]
                if d["id"] == game and d["type"] == "release"
            ),
            None,
        )
        if not entry:
            raise ValueError(f"Не найден официальный релиз Minecraft {game}.")
        try:
            info = download(entry["url"], entry["sha1"])
        except OSError:
            info = download(
                entry["url"].replace("piston-meta.", "launchermeta."), entry["sha1"]
            )
        shutil.copyfile(info, path)
    meta = mc.read_json(path)
    if meta.get("id") != game:
        raise ValueError("Описание версии Minecraft повреждено.")
    data = meta["downloads"]["server"]
    base = (
        files.ROOT / f"server/libraries/net/minecraft/server/{game}/server-{game}.jar"
    )
    if base.is_file() and digest(base, "sha1") == data["sha1"]:
        return base
    try:
        return download(data["url"], data["sha1"])
    except OSError:
        return download(data["url"].replace("piston-data.", "launcher."), data["sha1"])


def launcher(runtime):
    mcid, loader, version, _ = runtime.wire()
    if loader == "Forge":
        return f"libraries/net/minecraftforge/forge/{mcid}-{version}/win_args.txt"
    if loader == "NeoForge":
        return f"libraries/net/neoforged/neoforge/{version}/win_args.txt"
    return (
        "server.jar" if loader == "Vanilla" else f"{loader.lower()}-server-launch.jar"
    )


def server_files(rt):
    if rt.loader == "Forge":
        return (*SERVER_FILES, f"forge-{rt.game}-{rt.version}-shim.jar")
    return SERVER_FILES


def quilt_installer():
    repo = "https://maven.quiltmc.org/repository/release/org/quiltmc/quilt-installer"
    latest = ElementTree.fromstring(read(repo + "/maven-metadata.xml")).findtext(
        "versioning/release"
    )
    return maven(f"{repo}/{latest}/quilt-installer-{latest}.jar")


def neo_installer(rt):
    version = rt.version
    jar = maven(f"https://maven.neoforged.net/releases/net/neoforged/neoforge/{version}/neoforge-{version}-installer.jar")
    with zipfile.ZipFile(jar) as archive:
        if json.loads(archive.read("install_profile.json")).get("minecraft") != rt.game:
            raise ValueError(f"Установщик NeoForge {version} рассчитан на другую версию игры.")
    return jar


def install_loader(rt, dest, binary):
    game, loader, version, _ = rt.wire()
    if loader == "Vanilla":
        return
    if loader in ("Forge", "NeoForge"):
        if loader == "Forge":
            base = f"{game}-{version}"
            url = f"https://maven.minecraftforge.net/net/minecraftforge/forge/{base}/forge-{base}-installer.jar"
        else:
            url = None
        args = ["--installServer"]
    elif loader == "Fabric":
        latest = next(
            a["version"]
            for a in json.loads(read("https://meta.fabricmc.net/v2/versions/installer"))
            if a["stable"]
        )
        url = f"https://maven.fabricmc.net/net/fabricmc/fabric-installer/{latest}/fabric-installer-{latest}.jar"
        args = ["server", "-mcversion", game, "-loader", version, "-dir", str(dest)]
    else:
        url = None
        args = ["install", "server", game, version, "--install-dir=."]
    jar = dest / "installer.jar"
    installer = neo_installer(rt) if loader == "NeoForge" else (maven(url) if url else quilt_installer())
    shutil.copyfile(installer, jar)
    if loader == "Forge":
        with zipfile.ZipFile(jar) as archive:
            spec = json.loads(archive.read("install_profile.json"))
            if spec.get("minecraft") != game:
                raise ValueError(
                    f"Установщик {loader} {version} рассчитан на другую версию игры."
                )
    log = CACHE / (rt.key + ".log")
    with log.open("wb") as f:
        proc = subprocess.run(
            [binary, "-Djava.net.preferIPv4Stack=true", "-jar", jar, *args],
            cwd=dest,
            stdout=f,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            timeout=900,
            creationflags=HIDDEN,
        )
    if proc.returncode or not (dest / launcher(rt)).is_file():
        raise ValueError(f"Не удалось установить {rt.label}. Журнал — {log}")


def template(rt):
    target = CACHE / "servers" / rt.key
    with LOCK:
        binary = java(rt.java)
        if (target / launcher(rt)).is_file():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            work = Path(tmp) / "server"
            work.mkdir()
            where = work / "server.jar"
            if rt.loader in ("Forge", "NeoForge"):
                where = (
                    work
                    / f"libraries/net/minecraft/server/{rt.game}/server-{rt.game}.jar"
                )
            where.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(vanilla(rt.game), where)
            install_loader(rt, work, binary)
            for path in work.iterdir():
                if path.name not in server_files(rt) and path.is_file():
                    path.unlink()
            work.rename(target)
        return target


def provision(rt, dest):
    """Populate only a new staging folder, never replace an existing world in place."""
    if rt == mc.DEFAULT and (files.ROOT / "server" / launcher(rt)).exists():
        origin = files.ROOT / "server"
        java(rt.java)
    else:
        origin = template(rt)
    origin, dest = files.io_path(origin), files.io_path(dest)
    for name in server_files(rt):
        p = origin / name
        if p.is_file():
            shutil.copy2(p, dest / name)
        elif p.is_dir():
            shutil.copytree(p, dest / name)
    if rt.loader == "Forge":
        # Newer Forge releases reference the shim relative to the working directory.
        shim = (dest / launcher(rt)).parent / server_files(rt)[-1]
        if shim.exists() and not (dest / shim.name).exists():
            shutil.copyfile(shim, dest / shim.name)
    mc.record(dest, rt)


def relay_file(folder):
    return next((p for p in (folder / "mods").glob("e4mc*.jar") if p.is_file()), None)


def relay_263(rt):
    if rt and rt.game == "26.3" and rt.loader in RELAYS_263:
        version, filename, sha = RELAYS_263[rt.loader]
        return dict(filename=filename, hashes={"sha512": sha},
                    url=f"https://cdn.modrinth.com/data/qANg5Jrr/versions/{version}/{filename}")


def local_only(rt, filename, sha=None):
    supported = relay_263(rt)
    if not supported or sha == supported["hashes"]["sha512"]:
        return False
    return bool(re.fullmatch(r"e4mc-(?:fabric-6\.2\.[23]-modern|neoforge-6\.2\.[23])\.jar",
                             filename, re.I))


def relay_arguments(rt, path):
    supported = relay_263(rt)
    if not supported or not path:
        return []
    sha = digest(path, "sha512")
    if local_only(rt, path.name, sha):
        raise ValueError(LOCAL_ONLY + " Проверьте " + path.name + " в папке mods сервера.")
    if sha != supported["hashes"]["sha512"]:
        return []
    return [agent("e4mc-263.jar", ADAPTER_SHA256)]


def agent(filename, expected):
    adapter = Path(__file__).resolve().parent / "assets" / filename
    if not adapter.is_file() or digest(adapter, "sha256") != expected:
        raise ValueError(f"Проверьте компонент панели assets/{filename}.")
    return f"-javaagent:{adapter}"


def client_agents(rt):
    if (rt.game, rt.loader) == ("1.20.1", "Forge") and rt.version in (
        "47.4.10", "47.4.20", "47.4.32"
    ):
        return [agent("forge-read.jar", FORGE_READ_SHA256)]
    return []


def forge18(rt):
    return (rt.game, rt.loader, rt.version) == ("1.18", "Forge", "38.0.17")


def forge18_args(server, entry, relay):
    """Keep the original installer arguments and the relay JAR unchanged."""
    if digest(relay, "sha512") != FORGE18_RELAY["hashes"]["sha512"]:
        raise ValueError("Для Forge 38.0.17 создайте сборку с e4mc 6.0.0 через обновлённый каталог.")
    folder = server / "libraries"
    lib = folder / "fkae-kaleido.jar"
    with zipfile.ZipFile(relay) as archive:
        content = archive.read("META-INF/jars/kaleido-config-0.3.3+1.3.2.jar")
    args = (server / entry).read_text("utf8")
    args, count = re.subn(r"(?m)^-DlegacyClassPath=.+$", lambda m: m[0] + ";libraries/" + lib.name, args)
    if count != 1:
        raise ValueError("Не найден список библиотек Forge 1.18.")
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        tmp = Path(temp) / "lib.jar"
        tmp.write_bytes(content)
        tmp.replace(lib)
        tmp.write_text(args, "utf8")
        tmp.replace(folder / "fkae-forge18.txt")
    return "libraries/fkae-forge18.txt"


def relay_pin(rt, digest, *, legacy=False):
    key = rt.key + "-" + digest
    folder = CACHE / "relays"
    pin = folder / (hashlib.sha256(key.encode("ascii")).hexdigest() + ".json")
    if legacy and not pin.is_file():
        return files.io_path(folder / (key + ".json"))
    return pin


def modrinth_file(rt, project, prefix, release=None):
    marker = CACHE / "relays" / (rt.key + "-" + project + ".json")
    if release is not None:
        item = release
    elif marker.is_file():
        item = mc.read_json(marker)
    else:
        query = urllib.parse.urlencode({"game_versions": json.dumps([rt.game])})
        versions = json.loads(
            read(f"https://api.modrinth.com/v2/project/{project}/version?{query}")
        )
        item = next(
            (
                f
                for v in versions
                if rt.game in v["game_versions"]
                and rt.loader.lower() in v["loaders"]
                and v["version_type"] == "release"
                for f in v["files"]
                if f["primary"] or len(v["files"]) == 1
            ),
            None,
        )
        if not item:
            title = {
                "qANg5Jrr": "e4mc",
                "fabric-api": "Fabric API",
                "qsl": "Quilted Fabric API",
            }[project]
            raise ValueError(f"Нет совместимой версии {title} для {rt.label}.")
    name = item["filename"]
    if (
        not name.startswith(prefix)
        or not re.fullmatch(r"[\w.+-]+\.jar", name)
        or urlparse(item["url"]).hostname != "cdn.modrinth.com"
    ):
        raise ValueError("Некорректный файл Modrinth.")
    src = download(item["url"], item["hashes"]["sha512"])
    marker.parent.mkdir(exist_ok=True, parents=True)
    import modsync
    modsync.atomic(marker,item)
    if release is not None:
        modsync.atomic(relay_pin(rt, item["hashes"]["sha512"]), item)
    return src, name


def add_relay_263(rt, server):
    """Upgrade an existing local world only on an explicit launch for friends."""
    import modsync

    release = relay_263(rt)
    if not release or relay_file(server):
        raise ValueError("Проверьте версию сервера и папку mods перед установкой e4mc.")
    agent("e4mc-263.jar", ADAPTER_SHA256)
    modsync.plain(server / "mods").mkdir(exist_ok=True)
    config = modsync.plain(modsync.plain(server / "config") / "e4mc")
    config.mkdir(parents=True, exist_ok=True)
    path = modsync.plain(config / "e4mc.toml")
    if not path.exists():
        template = (files.ROOT / "e4mc-poc.toml").read_text("utf8")
        with path.open("x", encoding="utf8") as out:
            out.write(template.replace("hostEnabled = true", "hostEnabled = false"))
    if not relay(rt, server, release=release):
        raise ValueError(LOCAL_ONLY)


def relay(rt, dest, *, release=None):
    if rt.loader == "Vanilla":
        return None
    if forge18(rt) and release is None:
        release = FORGE18_RELAY
    if release is None:
        release = relay_263(rt)
    local = files.ROOT / "server/mods" / files.RELAY
    if release is None and rt.game == "1.20.1" and rt.loader == "Forge" and local.is_file():
        file = local
    else:
        import modsync

        src, name = modrinth_file(rt, "qANg5Jrr", "e4mc", release)
        if local_only(rt, name, digest(src, "sha512")):
            return None
        mods = dest / "mods"
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            stage = Path(tmp)
            shutil.copyfile(src, stage / name)
            existing = list(mods.glob("*.jar"))
            if rt.loader in ("Fabric", "Quilt"):
                installed = modsync.inspect_mods(existing, "SERVER", runtime=rt)
                if "fabric" not in installed and "fabric-api" not in installed:
                    api, filename = (
                        modrinth_file(rt, "fabric-api", "fabric-api")
                        if rt.loader == "Fabric"
                        else modrinth_file(rt, "qsl", "qfapi")
                    )
                    shutil.copyfile(api, stage / filename)
            modsync.inspect_mods(
                [*existing, *stage.glob("*.jar")], "SERVER", runtime=rt
            )
            for path in stage.glob("*.jar"):
                path.rename(mods / path.name)
        return mods / name
    target = dest / "mods" / file.name
    shutil.copy2(file, target)
    return target
