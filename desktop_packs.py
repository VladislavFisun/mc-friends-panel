"""Local Minecraft profiles. Only explicitly selected JARs enter a new server."""

import hashlib
import json
import re
import shutil
import uuid
from pathlib import Path

import files
import mc_install
import modsync
import mc_runtime as mc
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
    "tlskincape",
}


def profiles(folder):
    return sorted(
        (
            p.name
            for p in Path(folder).glob("*")
            if p.is_dir()
            and not p.is_symlink()
            and not p.is_junction()
            and ((p / "mods").is_dir() or (p / (p.name + ".json")).is_file())
            and not (p / "mods").is_symlink()
            and not (p / "mods").is_junction()
        ),
        key=str.casefold,
    )


def jars(profile, *, disabled=False):
    folder = modsync.plain(modsync.plain(profile) / "mods")
    if not folder.exists() and (profile / (profile.name + ".json")).is_file():
        return []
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
    try:
        mc.detect(profile, legacy=False)
    except (ValueError, OSError) as exc:
        return str(exc)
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
            name=path.name, kind="unknown", locked=True, hint="Неизвестный формат мода"
        )
    client = bool(CLIENT.intersection(ids))
    return dict(
        name=path.name,
        kind="client" if client else "other",
        hint="Обычно только для клиента" if client else "",
    )


def preview(profile):
    paths = jars(profile)
    error = compatibility(profile)
    rt = None if error else mc.detect(profile)
    pin = profile / ".fkae-catalog.json"
    catalogue = mc.read_json(pin) if pin.is_file() else {}
    return dict(
        relay=catalogue.get("relay", ""),
        localOnly=catalogue.get("localOnly") is True and not mc_install.relay_263(rt),
        canInstallRelay=catalogue.get("localOnly") is True and bool(mc_install.relay_263(rt)),
        runtime=rt.wire() if rt else None,
        runtimeLabel=rt.label if rt else "",
        error=error,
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


def remove_jar(profile, name):
    if modsync.minecraft_open():
        raise ValueError("Закройте Minecraft.")
    source = editable_file(profile, name)
    folder = modsync.plain(profile / "removed-mods")
    folder.mkdir(exist_ok=True)
    target = folder / source.name
    if target.exists() or target.is_symlink():
        folder = folder / uuid.uuid4().hex
        folder.mkdir()
        target = folder / source.name
    modsync.plain(source).rename(target)
    return f"Мод перемещён в {target.relative_to(profile)}."


def selected_files(profile, selection):
    error = compatibility(profile)
    check(not error, error)
    if selection.get("runtime") is not None:
        mc.Runtime.parse(selection["runtime"]).match(mc.detect(profile))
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
    modsync.inspect_mods(list(target.glob("*.jar")), "SERVER", runtime=mc.detect(profile))


def export_zip(title, paths, runtime=None):
    check(paths, "Отметьте хотя бы один мод для друга.")
    modsync.inspect_mods(paths, "CLIENT", runtime=runtime)
    title = re.sub(r"[^\w .+-]", "_", title)[:52].strip(" .")
    target = files.OUT / f"FKAE-{title}-{uuid.uuid4().hex[:8]}.zip"
    return files.write_mod_zip(paths, target, runtime)


def export_profile(profile, selection):
    return export_zip(profile.name, selected_files(profile, selection), mc.detect(profile))
