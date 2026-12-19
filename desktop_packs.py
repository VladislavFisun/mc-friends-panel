"""Local Minecraft profiles. Only explicitly selected JARs enter a new server."""

import hashlib
import json
import re
import shutil
import uuid
from pathlib import Path

import files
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


def jars(profile, *, disabled=False):
    folder = modsync.plain(modsync.plain(profile) / "mods")
    check(folder.is_dir(), "Папка mods не найдена. Проверьте путь к сборке.")
    return sorted(
        (
            f
            for f in folder.iterdir()
            if f.name.lower().endswith(".jar.disabled" if disabled else ".jar")
            and f.is_file()
            and not f.is_symlink()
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
        return dict(
            name=path.name, kind="server", locked=True, hint="Только сервер · e4mc"
        )
    try:
        ids, _ = modsync.metadata(path)
    except (ValueError, AttributeError, TypeError, RuntimeError):
        return dict(
            name=path.name, kind="unknown", locked=True, hint="Нет данных Forge"
        )
    client = bool(CLIENT.intersection(ids))
    return dict(
        name=path.name,
        kind="client" if client else "other",
        hint="Обычно только для клиента" if client else "",
    )


def preview(profile):
    paths = jars(profile)
    return dict(
        error=compatibility(profile),
        revision=revision(paths),
        mods=[describe_mod(f) for f in paths],
        disabled=[path.name for path in jars(profile, disabled=True)],
        managed=list(managed_files(profile)),
    )


def managed_files(profile):
    manifest = profile / ".fkae/installed.json"
    if not manifest.is_file():
        return {}
    data = json.loads(manifest.read_text("utf8"))
    check(
        isinstance(data, dict) and isinstance(data.get("files"), dict),
        "Не удалось прочитать список общих модов.",
    )
    return data["files"]


def editable_file(profile, name):
    allowed = jars(profile) + jars(profile, disabled=True)
    path = next((f for f in allowed if f.name == name), None)
    check(path is not None, "Мод не найден. Обновите список.")
    original = name[:-9] if name.lower().endswith(".disabled") else name
    check(original not in managed_files(profile), "Общим модом управляет F.K.A.E-Sync.")
    return path


def selected_files(profile, selection):
    error = compatibility(profile)
    check(not error, error)
    return selected_paths(jars(profile), selection)


def selected_paths(paths, selection):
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
    chosen_paths = [paths[i] for i in chosen]
    for path in chosen_paths:
        check(not path.name.lower().startswith("e4mc"), "Мод e4mc уже есть на сервере.")
    return chosen_paths


def install(profile, selection, target):
    for path in selected_files(profile, selection):
        shutil.copy2(modsync.plain(path), target / path.name)
    modsync.inspect_mods(list(target.glob("*.jar")), "SERVER")


def export_zip(title, paths):
    check(paths, "Отметьте хотя бы один мод для друга.")
    modsync.inspect_mods(paths, "CLIENT")
    title = re.sub(r"[^\w .+-]", "_", title)[:52].strip(" .")
    target = files.OUT / f"FKAE-{title}-{uuid.uuid4().hex[:8]}.zip"
    return files.write_mod_zip(paths, target)


def export_profile(profile, selection):
    return export_zip(profile.name, selected_files(profile, selection))
