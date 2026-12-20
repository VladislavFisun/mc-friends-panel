"""Start an installed Windows Forge 1.20.1 profile using Quick Play."""

import json
import os
import re
import subprocess
from pathlib import Path

import files
import join_compat
import mc_install
import mc_runtime as mc
import modsync
import tl_profile
from tox_social import ADDRESS, check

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
LOCAL_SERVER = "127.0.0.1:25565"


def local_server(address):
    match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{0,4})", address)
    return bool(match and int(match[1]) <= 65535)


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


def profile_version(profile, *, remote=True):
    """Check launcher metadata without launching Java or reading mod files."""
    check(
        profile.parent.name.casefold() == "versions" and ";" not in str(profile),
        INSTALL_HINT,
    )
    modsync.plain(profile)
    description = modsync.plain(profile / (profile.name + ".json"))
    check(
        description.is_file() and description.stat().st_size <= 4_000_000,
        "Не найдено описание версии. " + INSTALL_HINT,
    )
    try:
        data = json.loads(description.read_text("utf-8-sig"))
        args = [
            v
            for a in data.get("arguments", {}).get("game", [])
            for v in (a.get("values", []) if isinstance(a, dict) else [a])
        ]
        libs = [item["name"] for item in data.get("libraries", [])]
        major = data.get("javaVersion", {}).get("majorVersion")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise ValueError(
            "Не удалось прочитать описание сборки. " + INSTALL_HINT
        ) from exc

    def option(flag):
        if flag not in args:
            return ""
        pos = args.index(flag) + 1
        check(
            pos < len(args) and isinstance(args[pos], str) and args.count(flag) == 1,
            INSTALL_HINT,
        )
        return args[pos]

    game = option("--fml.mcVersion")
    inherited = data.get("inheritsFrom", "")
    for version in (game, inherited):
        if isinstance(version, str) and re.fullmatch(join_compat.GAME_VERSION, version):
            check(
                version == modsync.GAME,
                f"В сборке Minecraft {version}, нужен Minecraft {modsync.GAME}.",
            )
    for prefix, loader in (
        ("net.fabricmc:fabric-loader:", "Fabric"),
        ("net.neoforged:neoforge:", "NeoForge"),
        ("org.quiltmc:quilt-loader:", "Quilt"),
    ):
        check(
            not any(isinstance(lib, str) and lib.startswith(prefix) for lib in libs),
            f"В сборке {loader}, нужен Forge {modsync.FORGE}.",
        )
    check(
        data.get("mainClass") == MAIN and "forgeclient" in args,
        f"Выберите профиль Minecraft {modsync.GAME} с Forge {modsync.FORGE}.",
    )
    check(game == modsync.GAME and option("--fml.mcpVersion") == MCP, INSTALL_HINT)
    forge = option("--fml.forgeVersion")
    check(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", forge), INSTALL_HINT)
    if remote:
        check(
            forge == modsync.FORGE,
            f"В сборке Forge {forge}, у хоста Forge {modsync.FORGE}.",
        )
        if major is not None:
            check(type(major) in (int, float), INSTALL_HINT)
            check(
                major <= join_compat.JAVA_MAJOR,
                f"Сборка требует Java {major}, для входа используется Java {join_compat.JAVA_MAJOR}.",
            )
    else:
        check(forge.startswith("47."), INSTALL_HINT)
    return data, forge


def arguments(profile, nick, address=LOCAL_SERVER):
    """Use a fixed Java entry point and options, never execute a launch command from JSON."""
    player = files.offline_profile(nick)
    check(
        local_server(address)
        or (len(address) <= 253 and re.fullmatch(ADDRESS, address)),
        "Адрес сервера не подтверждён.",
    )
    root = profile.parent.parent
    data, forge = profile_version(profile, remote=not local_server(address))
    libs = root / "libraries"
    client = modsync.plain(profile / (profile.name + ".jar"))
    check(
        client.is_file()
        and modsync.plain(profile / "mods").is_dir()
        and tl_profile.hash_file(client, "sha1") == tl_profile.CLIENT,
        INSTALL_HINT,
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
        *mc_install.client_agents(mc.Runtime("1.20.1", "Forge", forge, 17)),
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
        address,
    ]


def prepare(profile, nick, address=LOCAL_SERVER, runtime=None):
    check(
        not modsync.minecraft_open(),
        f"Minecraft уже открыт. Закройте игру или введите {address} в «Прямом подключении».",
    )
    try:
        if runtime is None:
            return arguments(profile, nick, address)
        runtime.match(mc.detect(profile, legacy=False))
        if runtime == mc.DEFAULT and not (profile / mc.MARKER).exists():
            try:
                return arguments(profile, nick, address)
            except (FileNotFoundError, ValueError):
                # Standard Forge profiles do not necessarily use TLauncher layout.
                pass
        import mc_client
        check(local_server(address) or (len(address) <= 253 and re.fullmatch(ADDRESS, address)),
              "Адрес сервера не подтверждён.")
        return mc_client.command(profile, files.offline_profile(nick), address, runtime)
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
