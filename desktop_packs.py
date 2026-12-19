"""Local Minecraft profiles. Only explicitly selected JARs enter a new server."""

import hashlib
import json
import re
import shutil
from pathlib import Path

import modsync
from tox_social import check


# Suggestions only. Forge metadata does not reliably distinguish client-only mods.
CLIENT = {
    "ambientsounds",
    "autohud",
    "betteranimationscollection",
    "betterthirdperson",
    "cameraoverhaul",
    "continuity",
    "coolrain",
    "dynamiclights",
    "embeddium",
    "enhancedvisuals",
    "entityculling",
    "entity_model_features",
    "entity_texture_features",
    "firstperson",
    "gpumemleakfix",
    "immersivearmorhud",
    "mousetweaks",
    "notenoughanimations",
    "oculus",
    "optifine",
    "particlerain",
    "skinlayers3d",
    "sodiumoptionsapi",
    "sound_physics_remastered",
    "waveycapes",
}


def profiles(folder):
    return sorted(
        (
            p.name
            for p in Path(folder).glob("*")
            if p.is_dir()
            and not p.is_symlink()
            and not p.is_junction()
            and (p / "mods").is_dir()
            and not (p / "mods").is_symlink()
            and not (p / "mods").is_junction()
        ),
        key=str.casefold,
    )


def jars(profile):
    folder = modsync.plain(modsync.plain(profile) / "mods")
    check(folder.is_dir(), "Папка mods не найдена. Проверьте путь к сборке.")
    return sorted(
        (
            f
            for f in folder.iterdir()
            if f.suffix.lower() == ".jar" and f.is_file() and not f.is_symlink()
        ),
        key=lambda f: f.name.casefold(),
    )


def compatibility(profile):
    path = profile / (profile.name + ".json")
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 4_000_000:
        return ""
    try:
        data = json.loads(path.read_text("utf-8-sig"))
        version = data.get("inheritsFrom", "")
        for item in data.get("libraries", []):
            name = item.get("name", "")
            if name.startswith(
                (
                    "net.fabricmc:fabric-loader:",
                    "net.neoforged:neoforge:",
                    "org.quiltmc:quilt-loader:",
                )
            ):
                return "Для сервера нужен профиль Forge 1.20.1."
            match = re.match(r"net\.minecraftforge:(?:forge|fmlloader):([\d.]+)-", name)
            if match:
                version = match[1]
                break
        if (
            isinstance(version, str)
            and re.fullmatch(r"\d+(?:\.\d+)+", version)
            and version != modsync.GAME
        ):
            return f"В профиле Minecraft {version}. Сервер поддерживает Forge 1.20.1."
    except (ValueError, AttributeError, TypeError):
        pass
    return ""


def revision(paths):
    stamps = []
    for path in paths:
        info = path.stat()
        stamps.append([path.name, info.st_size, info.st_mtime_ns])
    return hashlib.sha256(json.dumps(stamps).encode()).hexdigest()


def describe_mod(path):
    if path.name.lower().startswith("e4mc"):
        return dict(name=path.name, locked=True, hint="Уже на сервере")
    try:
        ids, _ = modsync.metadata(path)
    except (ValueError, AttributeError, TypeError, RuntimeError):
        return dict(name=path.name, locked=True, hint="Нет данных Forge")
    return dict(name=path.name, hint="Для клиента" if CLIENT.intersection(ids) else "")


def preview(profile):
    paths = jars(profile)
    return dict(
        error=compatibility(profile),
        revision=revision(paths),
        mods=[describe_mod(f) for f in paths],
    )


def install(profile, selection, target):
    error = compatibility(profile)
    check(not error, error)
    paths = jars(profile)
    check(
        selection.get("revision") == revision(paths),
        "Состав сборки изменился. Откройте её заново.",
    )
    chosen = selection.get("mods")
    check(
        isinstance(chosen, list)
        and all(type(i) is int and 0 <= i < len(paths) for i in chosen)
        and len(chosen) == len(set(chosen)),
        "Проверьте выбор модов.",
    )
    for i in chosen:
        path = paths[i]
        check(not path.name.lower().startswith("e4mc"), "Мод e4mc уже есть на сервере.")
        shutil.copy2(modsync.plain(path), target / path.name)
    modsync.inspect_mods(list(target.glob("*.jar")), "SERVER")
