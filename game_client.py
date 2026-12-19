"""Start an already installed Windows Forge 1.20.1 profile on our local server."""

import json
import os
import re
import subprocess
from pathlib import Path

import files
import modsync
import tl_profile
from tox_social import check

MAIN = "cpw.mods.bootstraplauncher.BootstrapLauncher"
MCP = "20230612.114412"
MODULES = (
    "bootstraplauncher",
    "securejarhandler",
    "asm-commons",
    "asm-util",
    "asm-analysis",
    "asm-tree",
    "asm",
    "JarJarFileSystems",
)
INSTALL_HINT = (
    "Один раз запустите эту сборку Forge 1.20.1 в TLauncher, затем закройте игру."
)


def windows_library(entry):
    rules = entry.get("rules", [])
    allowed = not rules
    for rule in rules:
        system = rule.get("os", {})
        if system.get("name", "windows") == "windows" and system.get(
            "arch", "x86_64"
        ) in ("x86_64", "amd64"):
            allowed = rule["action"] == "allow"
    classifier = entry["name"].split(":")[3:]
    return allowed and not any(
        x.startswith(("linux-", "osx-", "natives-")) and x != "natives-windows"
        for x in classifier
    )


def library_paths(entries, libs):
    paths, modules = [], {}
    for entry in entries:
        if not windows_library(entry):
            continue
        rel = entry.get("artifact") or entry.get("downloads", {}).get("artifact", {})
        path = Path(rel["path"].replace("\\", "/").removeprefix("libraries/"))
        check(
            not path.anchor
            and ".." not in path.parts
            and path.suffix == ".jar"
            and ";" not in str(path)
            and ":" not in str(path),
            "Проверьте путь к библиотеке Forge.",
        )
        file = modsync.plain(libs / path)
        check(
            file.is_file() and file.resolve().is_relative_to(libs.resolve()),
            INSTALL_HINT,
        )
        artifact = entry["name"].split(":")[1]
        if artifact in MODULES:
            modules[artifact] = file
        if file not in paths:
            paths.append(file)
    check(all(name in modules for name in MODULES), INSTALL_HINT)
    return paths, [modules[name] for name in MODULES]


def arguments(profile, nick):
    """Use a fixed Java entry point and options, never execute a launch command from JSON."""
    player = files.offline_profile(nick)
    root = profile.parent.parent
    check(
        profile.parent.name.casefold() == "versions" and ";" not in str(profile),
        INSTALL_HINT,
    )
    libs = root / "libraries"
    modsync.plain(profile)
    modsync.plain(profile / "mods")
    client = modsync.plain(profile / (profile.name + ".jar"))
    description = modsync.plain(profile / (profile.name + ".json"))
    check(
        description.is_file()
        and description.stat().st_size <= 4_000_000
        and client.is_file()
        and (profile / "mods").is_dir(),
        INSTALL_HINT,
    )
    data = json.loads(description.read_text("utf-8-sig"))
    args = [
        v
        for a in data["arguments"]["game"]
        for v in (a["values"] if isinstance(a, dict) else [a])
    ]
    check(
        data["mainClass"] == MAIN
        and "forgeclient" in args
        and args[args.index("--fml.mcVersion") + 1] == "1.20.1"
        and args[args.index("--fml.mcpVersion") + 1] == MCP,
        INSTALL_HINT,
    )
    forge = args[args.index("--fml.forgeVersion") + 1]
    check(
        re.fullmatch(r"47\.\d+\.\d+", forge)
        and tl_profile.hash_file(client, "sha1") == tl_profile.CLIENT,
        "Для быстрого входа нужен установленный клиент Minecraft Java 1.20.1 с Forge 47.",
    )
    assets = root / "assets"
    index = data["assetIndex"]["id"]
    check(
        re.fullmatch(r"\d+", index)
        and (assets / "indexes" / (index + ".json")).is_file(),
        INSTALL_HINT,
    )
    natives = modsync.plain(profile / "natives")
    check(natives.is_dir() and files.JAVA.is_file(), INSTALL_HINT)
    paths, modules = library_paths(data["libraries"], libs)
    for side in ("client", "universal"):
        base = f"1.20.1-{forge}"
        check(
            (
                libs / "net/minecraftforge/forge" / base / f"forge-{base}-{side}.jar"
            ).is_file(),
            INSTALL_HINT,
        )
    ignore = ",".join(
        (
            *MODULES,
            "client-extra",
            "fmlcore",
            "javafmllanguage",
            "lowcodelanguage",
            "mclanguage",
            "forge-",
            client.name,
        )
    )
    return [
        str(files.JAVA),
        "-Xmx4G",
        "-Xss1M",
        f"-Djava.library.path={natives}",
        f"-Djna.tmpdir={natives}",
        f"-Dorg.lwjgl.system.SharedLibraryExtractPath={natives}",
        f"-Dio.netty.native.workdir={natives}",
        "-Dminecraft.launcher.brand=FKAE",
        "-Dminecraft.launcher.version=1",
        "-Djava.net.preferIPv6Addresses=system",
        f"-DignoreList={ignore}",
        "-DmergeModules=jna-5.10.0.jar,jna-platform-5.10.0.jar",
        f"-DlibraryDirectory={libs}",
        "-p",
        os.pathsep.join(map(str, modules)),
        "--add-modules",
        "ALL-MODULE-PATH",
        "--add-opens",
        "java.base/java.util.jar=cpw.mods.securejarhandler",
        "--add-opens",
        "java.base/java.lang.invoke=cpw.mods.securejarhandler",
        "--add-exports",
        "java.base/sun.security.util=cpw.mods.securejarhandler",
        "--add-exports",
        "jdk.naming.dns/com.sun.jndi.dns=java.naming",
        "-cp",
        os.pathsep.join(map(str, [*paths, client])),
        MAIN,
        "--username",
        nick,
        "--version",
        profile.name,
        "--gameDir",
        str(profile),
        "--assetsDir",
        str(assets),
        "--assetIndex",
        index,
        "--uuid",
        player["uuid"].replace("-", ""),
        "--accessToken",
        "0",
        "--userType",
        "legacy",
        "--versionType",
        "release",
        "--launchTarget",
        "forgeclient",
        "--fml.forgeVersion",
        forge,
        "--fml.mcVersion",
        "1.20.1",
        "--fml.forgeGroup",
        "net.minecraftforge",
        "--fml.mcpVersion",
        MCP,
        "--quickPlayMultiplayer",
        "127.0.0.1:25565",
    ]


def prepare(profile, nick):
    check(
        not modsync.minecraft_open(),
        "Minecraft уже открыт. Введите 127.0.0.1:25565 в «Прямом подключении».",
    )
    try:
        return arguments(profile, nick)
    except (KeyError, AttributeError, IndexError, TypeError) as exc:
        raise ValueError(INSTALL_HINT) from exc


def launch(profile, args, log):
    with log.open("wb") as stream:
        return subprocess.Popen(
            args,
            cwd=profile,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
