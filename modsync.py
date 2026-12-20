"""Signed F.K.A.E mod lists and transactional updates for a single Forge game directory."""

import hashlib
import io
import json
import msvcrt
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse
import urllib.request
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).parent / "tools/build-mods"))

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from packaging.version import InvalidVersion, Version

GAME = "1.20.1"
FORGE = "47.4.32"
MAX_LIST = 2_000_000
MAX_JAR = 600 * 1024**2
AGENT = "FKAE-ModSync/1.0 (github.com/VladislavFisun/mc-friends-panel)"


def detect_profile():
    app = Path(os.environ["APPDATA"])
    root = app / ".minecraft"
    settings = app / ".tlauncher/tlauncher-2.0.properties"
    if settings.is_file():
        for line in settings.read_text("utf8", errors="replace").splitlines():
            if line.startswith("minecraft.gamedir="):
                raw = line.partition("=")[2].replace(r"\:", ":").replace("\\\\", "\\")
                raw = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), raw)
                if Path(raw).is_absolute():
                    root = Path(raw)
                break
    return root / "versions/F.K.A.E"


def atomic(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), "utf8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha512").hexdigest()


def filename(name):
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[\w .+%()[\]@-]{1,180}\.jar", name, re.I)
        or name.startswith((".", " "))
        or os.path.isreserved(name)
    ):
        raise ValueError(f"Недопустимое имя мода {name!r}")
    return name


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def valid_url(url):
    if not re.fullmatch(r"https://cdn\.modrinth\.com/data/[\w-]+/versions/[\w.-]+/[^/?#\\]+", url):
        raise ValueError("Разрешены только файлы Modrinth.")
    filename(urllib.parse.unquote(url.rsplit("/", 1)[1]))


def verify(envelope, key):
    try:
        obj = envelope["pack"]
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
            bytes.fromhex(envelope["signature"]), canonical(obj)
        )
    except (InvalidSignature, ValueError, TypeError, KeyError) as exc:
        raise ValueError("Подпись сборки не совпала. Обновление отменено.") from exc
    if (
        obj.get("format") != 1
        or obj.get("game") != GAME
        or obj.get("forge") != FORGE
        or type(obj.get("version")) is not int
        or obj["version"] < 1
        or len(obj["mods"]) > 500
    ):
        raise ValueError("Неподдерживаемая версия сборки или Forge.")
    names = set()
    for entry in obj["mods"]:
        name = filename(entry["name"]).casefold()
        if (
            name in names
            or not re.fullmatch("[0-9a-f]{128}", entry["sha512"])
            or not 0 < entry["size"] <= MAX_JAR
        ):
            raise ValueError(f"Ошибка записи {name} в списке модов.")
        names.add(name)
        valid_url(entry["url"])
    return obj


def request(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=25)


def read_channel(channel, local=None):
    if local:
        with Path(local).open("rb") as f:
            raw = f.read(MAX_LIST + 1)
    else:
        file_id = channel.get("file_id", "")
        if not re.fullmatch(r"[\w-]{10,150}", file_id):
            raise ValueError("Укажите общий файл fkae.json в синхронизируемой папке.")
        with request(
            "https://drive.usercontent.google.com/download?export=download&confirm=t&id=" + file_id
        ) as f:
            raw = f.read(MAX_LIST + 1)
    if len(raw) > MAX_LIST:
        raise ValueError("Слишком большой список модов.")
    try:
        envelope = json.loads(raw)
    except ValueError as exc:
        raise ValueError("Не удалось прочитать список. Проверьте доступ к файлу Google Drive.") from exc
    return verify(envelope, channel["key"])


def download(entry, path):
    valid_url(entry["url"])
    with request(entry["url"]) as response, path.open("xb") as f:
        while chunk := response.read(1024 * 256):
            if f.tell() + len(chunk) > entry["size"]:
                raise ValueError("Размер загружаемого мода превышен.")
            f.write(chunk)


def json_mod(z, name, side):
    info = z.getinfo(name)
    if info.file_size > 1024**2:
        raise ValueError("Слишком большое описание мода.")
    data = json.loads(z.read(info))
    loader = data.get("quilt_loader", data)
    env = data.get("environment", data.get("minecraft", {}).get("environment", "*"))
    if side and env in ("client", "server") and env.upper() != side:
        raise ValueError(f"Мод только для {env}.")
    ids = {loader["id"]: loader["version"]}
    for alias in loader.get("provides", []):
        if isinstance(alias, dict):
            ids[alias["id"]] = alias.get("version", loader["version"])
        else:
            ids[alias] = loader["version"]
    needs = loader.get("depends", {})
    if isinstance(needs, list):
        needs = {d if isinstance(d, str) else d["id"]: "*" if isinstance(d, str) else d.get("versions", "*")
                 for d in needs if isinstance(d, str) or isinstance(d, dict) and "id" in d and "unless" not in d}
    return ids, [{"modId": key, "predicate": version} for key, version in needs.items()]


def metadata(path, runtime=None, side=None):
    try:
        with zipfile.ZipFile(path) as z:
            formats = {
                "Forge": ["META-INF/mods.toml"],
                "NeoForge": ["META-INF/neoforge.mods.toml"] + (
                    ["META-INF/mods.toml"] if runtime and runtime.game.startswith("1.20.") else []),
                "Fabric": ["fabric.mod.json"],
                "Quilt": ["quilt.mod.json", "fabric.mod.json"],
                "Vanilla": [],
            }
            names = formats[runtime.loader] if runtime else sum(formats.values(), [])
            name = next((name for name in names if name in z.namelist()), None)
            if not name:
                raise ValueError("Нет описания мода для выбранного загрузчика.")
            if name.endswith(".json"):
                return json_mod(z, name, side)
            info = z.getinfo(name)
            if info.file_size > 1024 * 1024:
                raise ValueError("Слишком большой mods.toml.")
            meta = tomllib.loads(z.read(info).decode("utf-8-sig"))
            mods = meta["mods"]
            if not isinstance(mods, list) or not mods:
                raise ValueError("Нет описания мода.")
            ids = {m["modId"]: str(m.get("version", "")) for m in mods}
            if any("$" in v for v in ids.values()) and "META-INF/MANIFEST.MF" in z.namelist():
                with z.open("META-INF/MANIFEST.MF") as f:
                    match = re.search(rb"(?im)^Implementation-Version: ([^\r\n]+)", f.read(65536))
                if match:
                    ids = {k: match[1].decode() if "$" in v else v for k, v in ids.items()}
            for m in mods:
                for alias in m.get("provides", []):
                    ids.setdefault(alias, ids[m["modId"]])
            return ids, [
                d for group in meta.get("dependencies", {}).values() for d in group if d.get("mandatory") or d.get("type") == "required"
            ]
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, zipfile.BadZipFile) as exc:
        kind = runtime.loader if runtime else "Minecraft"
        raise ValueError(f"{path.name} — не удалось прочитать данные мода {kind}. {exc}") from exc


def bundled_mods(path, runtime=None, constraints=None, *, budget=None, depth=0):
    """Read declared jar-in-jar modules without unpacking them onto disk."""
    if budget is None:
        budget = [32 * 1024**2, 256]
    if depth >= 4:
        return {}
    identifiers = {}
    try:
        with zipfile.ZipFile(path) as z:
            entries = []
            for key in ("META-INF/jarjar/metadata.json", "fabric.mod.json", "quilt.mod.json"):
                if key not in z.namelist() or z.getinfo(key).file_size > 1024**2:
                    continue
                meta = json.loads(z.read(key))
                for member in meta.get("quilt_loader", meta).get("jars", []):
                    entries.append(member if isinstance(member, str) else member.get("file", member.get("path", "")))
            for entry in dict.fromkeys(entries[:256]):
                name = entry
                if not name.endswith(".jar"):
                    continue
                info = z.getinfo(name)
                if info.file_size > budget[0] or budget[1] == 0:
                    continue
                budget[0] -= info.file_size
                budget[1] -= 1
                nested = io.BytesIO(z.read(info))
                nested.name = name
                try:
                    ids, needs = metadata(nested, runtime)
                    identifiers.update(ids)
                    if constraints is not None:
                        # Loader requirements apply even if the outer API has no dependencies.
                        constraints.extend((path.name + " → " + name, d) for d in needs
                                           if d["modId"] in ("quilt_loader", "fabricloader", "minecraft", "java"))
                        identifiers.update(bundled_mods(nested, runtime, constraints,
                                                       budget=budget, depth=depth + 1))
                except ValueError:
                    continue  # Some bundled libraries are ordinary Java archives.
    except (OSError, KeyError, TypeError, AttributeError, ValueError, RuntimeError, zipfile.BadZipFile):
        pass
    return identifiers


def satisfies(version, spec):
    if not version or "$" in version or not spec or spec[0] not in "([":
        return True
    try:
        value = Version(version)
        if "," not in spec:
            return value == Version(spec[1:-1])
        low, high = spec[1:-1].split(",")
        if low and (value < Version(low) or value == Version(low) and spec.startswith("(")):
            return False
        return not high or value < Version(high) or value == Version(high) and spec.endswith("]")
    except (InvalidVersion, ValueError):
        return True  # Nonstandard Maven qualifiers are ultimately checked by Forge.


def predicate_matches(version, spec):
    if isinstance(spec, list):
        return any(predicate_matches(version, item) for item in spec)
    if isinstance(spec, dict):
        if "any" in spec:
            return any(predicate_matches(version, item) for item in spec["any"])
        if "all" in spec:
            return all(predicate_matches(version, item) for item in spec["all"])
    if not version or not isinstance(spec, str) or spec in ("", "*"):
        return True
    from packaging.specifiers import InvalidSpecifier, SpecifierSet
    try:
        parts = []
        for term in spec.split():
            if term.startswith(("^", "~")):
                lower = Version(term[1:])
                major, minor = (lower.release + (0,))[:2]
                upper = f"{major + 1}.0" if term[0] == "^" else f"{major}.{minor + 1}"
                parts.extend([f">={lower}", f"<{upper}"])
                continue
            term = re.sub(r"\.[xX]$", ".*", term)
            prefix = "=" if term.startswith("=") and not term.startswith("==") else "==" if term[0].isdigit() else ""
            parts.append(prefix + term)
        return SpecifierSet(",".join(parts)).contains(Version(version), prereleases=True)
    except (InvalidSpecifier, InvalidVersion, TypeError):
        return True  # Leave loader-specific predicates to the actual loader.


def inspect_mods(required, side, local=(), *, runtime=None):
    required = list(required)
    versions = {"forge": FORGE, "minecraft": GAME, "java": "17"}
    if runtime:
        key = {"Fabric": "fabricloader", "Quilt": "quilt_loader"}.get(runtime.loader, runtime.loader.lower())
        versions = {key: runtime.version, "minecraft": runtime.game, "java": str(runtime.java)}
        if runtime.loader == "Quilt":
            versions["fabricloader"] = ""
    deps = []
    for path in required:
        ids, needs = metadata(path, runtime, side)
        dup = set(ids) & versions.keys()
        if dup:
            raise ValueError(f"Повтор мода {', '.join(dup)} в {path.name}.")
        versions.update(ids)
        deps.extend((path.name, d) for d in needs)
    for path in local:
        try:
            ids, _ = metadata(path)
        except ValueError:
            continue
        overlap = set(ids) & versions.keys()
        if overlap:
            raise ValueError(
                f"Личный мод {path.name} конфликтует со сборкой ({', '.join(overlap)}). Файл сохранён."
            )
    if (runtime and runtime.loader == "Forge" and runtime.game == "1.20.1"
            and versions.get("waystones") == "14.1.1" and versions.get("balm") == "7.3.44"):
        raise ValueError("Waystones 14.1.1 несовместим с Balm 7.3.44. С этой версией Balm проверен Waystones 14.1.21.")
    bundled = None
    if runtime and runtime.loader in ("Fabric", "Quilt"):
        bundled = {}
        for path in required:
            bundled.update(bundled_mods(path, runtime, deps))
    for name, d in deps:
        if d.get("side", "BOTH").upper() not in ("BOTH", side):
            continue
        key = d["modId"]
        spec = d.get("versionRange", "")
        if key not in versions and bundled is None:
            bundled = {}
            for path in required:
                bundled.update(bundled_mods(path, runtime))
        value = versions[key] if key in versions else bundled.get(key)
        if value is None or not satisfies(value, spec) or not predicate_matches(value, d.get("predicate")):
            spec = d.get("predicate", spec)
            raise ValueError(f"{name} требует {key} {spec}. Проверьте версию и зависимости.")
    return versions


def minecraft_open():
    # Report only a boolean. Never print game command lines or player credentials.
    script = r"""$ErrorActionPreference='Stop'
    $p=Get-CimInstance Win32_Process -Filter "Name='java.exe' OR Name='javaw.exe'"
    [bool]($p | Where-Object { $_.CommandLine -match 'forgeclient|net\.minecraft\.client\.main\.Main|--gameDir\b|KnotClient' })"""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=15,
        check=True,
    )
    return result.stdout.strip() != b"False"


def plain(path):
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"Ссылки в профиле не поддерживаются — {path.name}")
    return path


@contextmanager
def locked(data):
    data.mkdir(exist_ok=True)
    with plain(data / "sync.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("Уже идёт синхронизация этого профиля.") from exc
        yield


def rollback(data, folder):
    pending = data / "pending.json"
    if not pending.exists():
        return
    tx = json.loads(plain(pending).read_text("utf8"))
    if not re.fullmatch("[a-f0-9]{32}", tx["id"]):
        raise ValueError("Проверьте журнал восстановления сборки.")
    backup = plain(plain(data / "history") / tx["id"])
    installed = data / "installed.json"
    if installed.exists() and json.loads(installed.read_text("utf8")).get("tx") == tx["id"]:
        pending.unlink()
        return
    for name, digest in tx["new"].items():
        target = plain(folder / filename(name))
        if (
            target.exists()
            and sha(target) == digest
            and (name not in tx["old"] or (backup / name).exists())
        ):
            target.rename(backup / (name + ".incomplete"))
    for name in tx["old"]:
        saved = plain(backup / filename(name))
        if saved.exists():
            saved.rename(folder / name)
    pending.unlink()


def sync_profile(profile, pack, key, fetch=download, running=minecraft_open):
    profile = plain(Path(profile))
    if (profile / "server.properties").exists() or (profile / "eula.txt").exists():
        raise ValueError("Это папка сервера. Выберите отдельный клиентский профиль Forge 1.20.1.")
    folder = plain(profile / "mods")
    data = plain(profile / ".fkae")
    if not folder.is_dir():
        raise ValueError("Выберите папку профиля Forge 1.20.1 с подпапкой mods.")
    if running():
        raise RuntimeError("Закройте Minecraft. Обновление отложено.")
    with locked(data):
        rollback(data, folder)
        ledger = plain(data / "installed.json")
        old = json.loads(ledger.read_text("utf8")) if ledger.exists() else {}
        identity = hashlib.sha256(canonical(pack)).hexdigest()
        if old.get("key", key) != key:
            raise ValueError("Этот профиль уже связан с другой сборкой. Выберите отдельный профиль.")
        if pack["version"] < old.get("version", 0) or (
            pack["version"] == old.get("version") and old.get("hash") != identity
        ):
            raise ValueError("Получена старая или изменённая версия. Проверьте источник.")
        managed = old.get("files", {})
        target = {filename(m["name"]): m for m in pack["mods"]}
        remove = {}
        add = {}
        owned = {}
        for name, digest in managed.items():
            path = plain(folder / filename(name))
            if path.exists():
                if sha(path) != digest:
                    raise ValueError(
                        f"Файл {name} изменён вручную. Он сохранён. Разберите конфликт перед обновлением."
                    )
                if name not in target or target[name]["sha512"] != digest:
                    remove[name] = digest
        for name, entry in target.items():
            path = plain(folder / name)
            if path.exists() and name not in managed:
                if sha(path) != entry["sha512"]:
                    raise ValueError(
                        f"Личный файл {name} отличается от общего. Он сохранён. Переместите его из mods и повторите."
                    )
                continue  # Never adopt a pre-existing personal file, even if identical.
            owned[name] = entry["sha512"]
            if not path.exists() or name in remove:
                add[name] = entry
        with tempfile.TemporaryDirectory(dir=data) as tmp:
            stage = Path(tmp)
            for name, entry in add.items():
                dest = stage / name
                fetch(entry, dest)
                if dest.stat().st_size != entry["size"] or sha(dest) != entry["sha512"]:
                    raise ValueError(f"Не совпала контрольная сумма {name}.")
            inspect_mods(
                [(stage if name in add else folder) / name for name in target],
                "CLIENT",
                [
                    plain(p)
                    for p in folder.glob("*.jar")
                    if p.name not in target and p.name not in remove
                ],
            )
            if not add and not remove and old.get("hash") == identity and managed == owned:
                return 0, 0
            if running():
                raise RuntimeError("Обновление отложено до выхода из Minecraft.")
            tx = uuid.uuid4().hex
            backup = plain(data / "history") / tx
            backup.mkdir(parents=True)
            if ledger.exists():
                shutil.copyfile(ledger, backup / "installed.json")
            atomic(
                data / "pending.json",
                {"id": tx, "new": {n: m["sha512"] for n, m in add.items()}, "old": remove},
            )
            try:
                for name, digest in remove.items():
                    path = plain(folder / name)
                    if sha(path) != digest:
                        raise ValueError(f"{name} изменён во время синхронизации.")
                    path.rename(backup / name)
                for name in add:
                    (stage / name).rename(folder / name)
                atomic(
                    ledger,
                    {"version": pack["version"], "hash": identity, "key": key, "files": owned, "tx": tx},
                )
            except Exception:
                rollback(data, folder)
                raise
            (data / "pending.json").unlink()
            return len(add), len(remove)
