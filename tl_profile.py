"""Create isolated TLauncher versions using the local Forge 1.20.1 client."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from pathlib import Path

import files

PREFS = Path(os.environ["LOCALAPPDATA"]) / "MCFriendsPOC/tlauncher.json"
INSTALLER = "bb9c8b89d6ec14ada5b9c7bd46c9465f6cda655e6dac5a9dd4ebf0d53d0c88c3"
CLIENT = "0c3ec587af28e5a785c0b4a7b8a30f9a8f78f838"


def detect():
    app = Path(os.environ["APPDATA"])
    prefs = app / ".tlauncher/tlauncher-2.0.properties"
    if prefs.is_file():
        for line in prefs.read_text("utf8", errors="replace").splitlines():
            if line.startswith("minecraft.gamedir="):
                raw = line.partition("=")[2].replace(r"\:", ":").replace("\\\\", "\\")
                path = Path(re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), raw))
                if path.is_absolute():
                    return path
    return app / ".minecraft"


def settings():
    try:
        data = json.loads(PREFS.read_text("utf8"))
        return data["root"], data.get("exe", "")
    except (OSError, ValueError, KeyError, TypeError):
        exe = Path(os.environ["APPDATA"]) / ".minecraft/TLauncher.exe"
        return str(detect()), str(exe) if exe.is_file() else ""


def game_root(root):
    root = Path(os.path.expandvars(str(root).strip().strip('"')))
    if root.name.casefold() == "versions":
        root = root.parent
    if not root.is_absolute() or not (root / "versions").is_dir():
        raise ValueError("Укажите папку versions или папку Minecraft, содержащую versions.")
    return root


def save(root, exe):
    root = game_root(root)
    if exe and (
        not Path(exe).is_absolute() or Path(exe).suffix.lower() != ".exe" or not Path(exe).is_file()
    ):
        raise ValueError("Выберите TLauncher.exe или оставьте поле пустым.")
    PREFS.parent.mkdir(exist_ok=True, parents=True)
    tmp = PREFS.with_name(uuid.uuid4().hex + ".tmp")
    tmp.write_text(json.dumps({"root": str(root), "exe": exe}, ensure_ascii=False), "utf8")
    tmp.replace(PREFS)
    return root


def hash_file(path, algo="sha256"):
    with path.open("rb") as f:
        return hashlib.file_digest(f, algo).hexdigest()


def fetch(url, target, expected, limit, algo="sha256"):
    target.parent.mkdir(parents=True, exist_ok=True)
    curl = Path(os.environ["SystemRoot"]) / "System32/curl.exe"
    result = subprocess.run(
        [
            curl,
            "-q",
            "--fail",
            "--location",
            "--proto",
            "=https",
            "--retry",
            "2",
            "--retry-all-errors",
            "--max-time",
            "90",
            "--max-filesize",
            str(limit),
            "--output",
            target,
            url,
        ],
        check=False,
        capture_output=True,
        timeout=290,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise ValueError("Не удалось скачать " + target.name + ". Проверьте подключение к интернету.")
    if target.stat().st_size > limit or hash_file(target, algo) != expected:
        raise ValueError("Ошибка проверки " + target.name)


def base_version(root):
    for name in ("F.K.A.E", "Forge 1.20.1"):
        directory = root / "versions" / name
        jar = directory / (name + ".jar")
        try:
            data = json.loads((directory / (name + ".json")).read_text("utf-8-sig"))
            args = [v for arg in data["arguments"]["game"] for v in arg["values"]]
            if (
                data["mainClass"] == "cpw.mods.bootstraplauncher.BootstrapLauncher"
                and args[args.index("--fml.mcVersion") + 1] == "1.20.1"
                and "forgeclient" in args
                and hash_file(jar, "sha1") == CLIENT
            ):
                return data, jar
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            continue
    raise ValueError(
        "Сначала запустите «Forge 1.20.1» в TLauncher один раз и закройте игру. Проверьте папку игры."
    )


def forge_libraries(root, jar):
    """Run the verified installer outside the launcher's folder. Never replace a library."""
    info = json.loads((files.ROOT / "forge_tl.json").read_text("utf8"))
    lib = root / "libraries"
    needed = {item["artifact"]["path"]: item["artifact"]["sha1"] for item in info["libraries"]}
    needed.update(dict.fromkeys(info["generated"]))
    missing = []
    for rel, expected in needed.items():
        local = lib / rel
        if not local.is_file():
            missing.append(rel)
        elif expected and hash_file(local, "sha1") != expected:
            raise ValueError("Библиотека отличается от Forge 47.4.32. Проверьте " + str(local))
    if not missing:
        return info
    java = files.JAVA
    if not java.is_file():
        java = next(
            (root / "runtime/java-runtime-gamma").glob("*/java-runtime-gamma/bin/java.exe"),
            None,
        )
        java = java or shutil.which("java")
    if not java:
        raise ValueError(
            "Для установки Forge 47.4.32 нужна Java 17. Запустите Forge 1.20.1 в TLauncher."
        )
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        installer = files.ROOT / "tools/forge-installer.jar"
        if not installer.exists():
            installer = stage / "forge-installer.jar"
            fetch(
                f"https://maven.minecraftforge.net/net/minecraftforge/forge/{files.VERSION}/forge-{files.VERSION}-installer.jar",
                installer,
                INSTALLER,
                32 * 1024**2,
            )
        if hash_file(installer) != INSTALLER:
            raise ValueError("Проверка установщика Forge не прошла.")
        (stage / "launcher_profiles.json").write_text('{"profiles":{}}', "ascii")
        client = stage / "versions/1.20.1/1.20.1.jar"
        client.parent.mkdir(parents=True)
        shutil.copyfile(jar, client)
        for rel, expected in needed.items():
            if expected and rel not in missing:
                dest = stage / "libraries" / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(lib / rel, dest)
        result = subprocess.run(
            [
                java,
                "-Djava.net.preferIPv4Stack=true",
                "-jar",
                installer,
                "--installClient",
                stage,
            ],
            check=False,
            cwd=stage,
            timeout=600,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        for rel in missing:
            src = stage / "libraries" / rel
            if (
                result.returncode
                or not zipfile.is_zipfile(src)
                or (needed[rel] and hash_file(src, "sha1") != needed[rel])
            ):
                raise ValueError(
                    "Forge 47.4.32 не установился. Проверьте интернет и Java 17. " + src.name
                )
        for rel in missing:
            dest = lib / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=dest.parent) as part:
                ready = Path(part) / dest.name
                shutil.copyfile(stage / "libraries" / rel, ready)
                ready.rename(dest)
    return info


def configure(data, forge, target):
    # TLauncher uses lists of {values, rules} rather than the Mojang string format.
    libs = data["libraries"]
    end = next(
        (i for i, x in enumerate(libs) if x["name"].startswith("net.minecraftforge:fmlearlydisplay:")),
        None,
    )
    if end is None:
        raise ValueError("Установите стандартный профиль Forge 1.20.1 в TLauncher.")
    data["libraries"] = forge["libraries"] + libs[end + 1 :]
    data["id"] = target.name
    for side, flag in (
        ("game", "--launchTarget"),
        ("jvm", "-Djava.net.preferIPv6Addresses=system"),
    ):
        args = data["arguments"][side]
        pos = next((i for i, x in enumerate(args) if x["values"] == [flag]), None)
        if pos is None:
            raise ValueError("Неизвестный формат аргументов Forge в TLauncher.")
        data["arguments"][side] = args[:pos] + [
            {"values": [v], "rules": []} for v in forge["arguments"][side]
        ]
    game = data["arguments"]["game"]
    idx = next(i for i, x in enumerate(game) if x["values"] == ["--gameDir"])
    game[idx + 1]["values"] = [str(target)]
    return data


def install(root, client, world=None, number=None, *, cancelled=lambda: False):
    """Stage next to versions. Never change an existing profile, even a previous import."""
    base, jar = base_version(root)
    forge = forge_libraries(root, jar)
    if cancelled():
        raise ValueError("Установка отменена.")
    ident = hashlib.sha256()
    for path in sorted(files.safe_files(client)):
        ident.update(path.relative_to(client).as_posix().encode() + b"\0" + hash_file(path).encode())
    name = "FKAE-" + ident.hexdigest()[:10]
    if world:
        name += f"-World-{int(number)}"
    versions = root / "versions"
    target = versions / name
    if world is None and target.is_dir():
        # A host may reuse an intact version. Keep any changed copy for the player.
        expected = configure(json.loads(json.dumps(base)), forge, target)
        try:
            if (
                json.loads((target / (name + ".json")).read_text("utf8")) == expected
                and hash_file(target / (name + ".jar"), "sha1") == CLIENT
                and {p.name for p in (target / "mods").glob("*.jar")}
                == {p.name for p in (client / "mods").glob("*.jar")}
                and all(
                    hash_file(target / p.relative_to(client)) == hash_file(p)
                    for p in files.safe_files(client)
                )
            ):
                return target
        except (OSError, ValueError):
            pass
    if target.exists():
        target = versions / (name + "-" + uuid.uuid4().hex[:6])
    with tempfile.TemporaryDirectory(dir=versions) as tmp:
        stage = Path(tmp) / target.name
        shutil.copytree(client, stage)
        if world:
            shutil.copytree(world, stage / "saves" / f"FKAE-{int(number)}")
        shutil.copyfile(jar, stage / (target.name + ".jar"))
        data = configure(base, forge, target)
        (stage / (target.name + ".json")).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), "utf8"
        )
        if cancelled():
            raise ValueError("Установка отменена.")
        stage.rename(target)
    return target
