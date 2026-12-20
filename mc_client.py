"""Use publisher profiles in a private cache, keep each player's game directory separate."""

from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

import files
import mc_install
import mc_runtime as mc
import modsync

CACHE = mc_install.CACHE / "client"


def launcher():
    location = str(files.ROOT / "tools/mc-launcher")
    if location not in sys.path:
        sys.path.append(location)
    try:
        import minecraft_launcher_lib as lib
    except ImportError as exc:
        raise ValueError(
            "Для автозапуска обновите компоненты панели через setup_poc.py --ui."
        ) from exc
    return lib


def install_profile(root, staged, runtime, *, cancelled=lambda: False):
    """Only copy reviewed client files. Never import launch commands or native binaries from peers."""
    versions = modsync.plain(Path(root) / "versions")
    name = "FKAE-" + runtime.key + "-" + uuid.uuid4().hex[:8]
    dest = versions / name
    with tempfile.TemporaryDirectory(dir=versions) as temp:
        target = Path(temp) / name
        target.mkdir()
        for folder in ("mods", "saves"):
            source = staged / folder
            if source.is_dir():
                for path in files.safe_files(source):
                    if cancelled():
                        raise ValueError("Установка отменена.")
                    out = target / path.relative_to(staged)
                    out.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, out)
        (target / "mods").mkdir(exist_ok=True)
        mc.record(target, runtime)
        if cancelled():
            raise ValueError("Установка отменена.")
        target.rename(dest)
    return dest


def install(rt, binary):
    lib = launcher()
    # The launcher library verifies and reuses completed downloads on retry.
    from requests.exceptions import ChunkedEncodingError, ConnectionError, Timeout
    from urllib3.exceptions import ProtocolError, ReadTimeoutError

    for attempt in range(3):
        try:
            return _install(rt, binary, lib)
        except (ConnectionError, Timeout, ChunkedEncodingError, ProtocolError, ReadTimeoutError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def _install(rt, binary, lib):
    CACHE.mkdir(parents=True, exist_ok=True)
    marker = CACHE / (rt.key + ".json")
    loader = (
        None
        if rt.loader == "Vanilla"
        else lib.mod_loader.get_mod_loader(rt.loader.lower())
    )
    version = loader.get_installed_version(rt.game, rt.version) if loader else rt.game
    profile = CACHE / "versions" / version / (version + ".json")
    with mc_install.LOCK:
        if (
            marker.is_file()
            and profile.is_file()
            and mc.read_json(marker).get("id") == version
        ):
            return version
        if rt.loader == "NeoForge" and mc.game_number(rt.game) >= (26,):
            # launcher-lib 8 maps all NeoForge releases to 1.x. Check the
            # publisher's install_profile.json and use its client installer.
            installer = mc_install.neo_installer(rt)
            lib.install.install_minecraft_version(rt.game, CACHE)
            if not lib.vanilla_launcher.do_vanilla_launcher_profiles_exists(CACHE):
                lib.vanilla_launcher.create_empty_vanilla_launcher_profiles_file(CACHE)
            log = mc_install.CACHE / (rt.key + "-client.log")
            with tempfile.TemporaryDirectory(dir=CACHE) as tmp, log.open("wb") as stream:
                jar = Path(tmp) / "installer.jar"
                shutil.copyfile(installer, jar)
                proc = subprocess.run(
                    [binary, "-Djava.net.preferIPv4Stack=true", "-jar", jar,
                     "--install-client", CACHE.absolute()],
                    cwd=tmp, stdout=stream, stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL, timeout=900, creationflags=mc_install.HIDDEN,
                )
            if proc.returncode or not profile.is_file():
                raise ValueError(f"Ошибка установки клиента {rt.label}. Журнал — {log}")
            data = mc.read_json(profile)
            if data.get("id") != version or data.get("inheritsFrom") != rt.game:
                raise ValueError("Установлен другой профиль NeoForge.")
            lib.install.install_minecraft_version(version, CACHE)
        elif rt.loader == "Quilt":
            # The installer splits absolute Windows paths containing spaces.
            lib.install.install_minecraft_version(rt.game, CACHE)
            with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
                jar = Path(tmp) / "quilt-installer.jar"
                shutil.copyfile(mc_install.quilt_installer(), jar)
                with (mc_install.CACHE / (rt.key + "-client.log")).open("wb") as log:
                    subprocess.run(
                        [
                            binary,
                            "-jar",
                            jar,
                            "install",
                            "client",
                            rt.game,
                            rt.version,
                            "--install-dir=.",
                            "--no-profile",
                        ],
                        cwd=CACHE,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=600,
                        check=True,
                        creationflags=mc_install.HIDDEN,
                    )
            lib.install.install_minecraft_version(version, CACHE)
        elif loader:
            actual = loader.install(
                rt.game, CACHE, loader_version=rt.version, java=str(binary)
            )
            if actual != version:
                raise ValueError("Установлен другой загрузчик.")
        else:
            lib.install.install_minecraft_version(rt.game, CACHE)
        if not profile.is_file():
            raise ValueError("Установщик не создал профиль Minecraft.")
        marker.write_text(json.dumps({"id": version}), "utf8")
        return version


def command(profile, player, address, rt):
    if ";" in str(profile):
        raise ValueError("Укажите папку без точки с запятой.")
    binary = mc_install.java(rt.java)
    try:
        version = install(rt, binary)
        options = {
            "username": player["name"],
            "uuid": player["uuid"].replace("-", ""),
            "token": "0",
            "executablePath": str(binary),
            "gameDirectory": str(profile),
            "jvmArguments": [
                "-Xmx4G",
                "-Dfile.encoding=UTF-8",
                "-Djava.net.preferIPv4Stack=true",
                *mc_install.client_agents(rt),
            ],
        }
        quick = mc.game_number(rt.game) >= (1, 20)
        if quick:
            options["quickPlayMultiplayer"] = address
        args = launcher().command.get_minecraft_command(version, CACHE, options)
        if quick and "--quickPlayMultiplayer" not in args:
            args.extend(["--quickPlayMultiplayer", address])
        if not quick:
            host, _, port = address.partition(":")
            args.extend(["--server", host, "--port", port or "25565"])
        if args[0] != str(binary) or str(profile) not in args:
            raise ValueError("Установщик указал другую Java или папку игры.")
        return args
    except Exception as exc:
        raise ValueError(f"Не удалось подготовить {rt.label}. {exc}") from exc
