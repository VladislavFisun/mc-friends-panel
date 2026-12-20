"""Match local profiles to a friend's game and prepare separate guest profiles."""

import base64
import hashlib
import json
import re
import shutil
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path

import desktop_packs
import files
import game_client
import mc_runtime as mc
import modsync
import publish_mods
import tl_profile
import tox_mod_files
from tox_social import check

PAGE_SIZE = 224
SEND_SIZE = 192  # Reserve room for the signed environment on page zero.
MAX_PAGES = 450
MOD_LIMIT = 500
MANIFEST_LIMIT = 550_000


def manifest(required, optional, sources=None, runtime=None):
    modsync.inspect_mods(required, "CLIENT", runtime=runtime)
    rows = []
    seen = set()
    for paths, mandatory in ((required, True), (optional, False)):
        for path in paths:
            path = modsync.plain(path)
            if sources is None:
                digest = modsync.sha(path)
            else:
                with path.open("rb") as stream:
                    stamp = tox_mod_files.file_stamp(stream)
                    digest = hashlib.file_digest(stream, "sha512").hexdigest()
                    check(
                        stamp == tox_mod_files.file_stamp(stream)
                        and 0 < stamp[0] <= modsync.MAX_JAR,
                        f"Проверьте размер и состояние {path.name}.",
                    )
            if digest not in seen:
                rows.append([modsync.filename(path.name), digest, mandatory])
                seen.add(digest)
                if sources is not None:
                    sources[digest] = path, stamp
    validate(rows)
    return rows


def validate(rows):
    check(
        isinstance(rows, list) and len(rows) <= MOD_LIMIT,
        "Слишком большой список модов.",
    )
    names, hashes = set(), set()
    for row in rows:
        check(isinstance(row, list) and len(row) == 3)
        name, digest, mandatory = row
        name = modsync.filename(name).casefold()
        check(
            isinstance(digest, str)
            and re.fullmatch(r"[a-f0-9]{128}", digest)
            and type(mandatory) is bool
            and name not in names
            and digest not in hashes,
            "В сборке повторяются файлы или указана неверная версия мода.",
        )
        names.add(name)
        hashes.add(digest)
    return rows


def encode_pages(rows):
    raw = json.dumps(validate(rows), ensure_ascii=False, separators=(",", ":")).encode()
    packed = zlib.compress(raw)
    check(len(raw) <= MANIFEST_LIMIT and len(packed) <= SEND_SIZE * MAX_PAGES)
    return [
        base64.b64encode(packed[i : i + SEND_SIZE]).decode("ascii")
        for i in range(0, len(packed), SEND_SIZE)
    ]


def decode_pages(pages):
    packed = b"".join(base64.b64decode(page, validate=True) for page in pages)
    decoder = zlib.decompressobj()
    raw = decoder.decompress(packed, MANIFEST_LIMIT + 1)
    check(decoder.eof and not decoder.unused_data and len(raw) <= MANIFEST_LIMIT)
    return validate(json.loads(raw))


def lookup(digest, runtime):
    if runtime is None or runtime == mc.DEFAULT:
        return publish_mods.modrinth_version(digest)
    return publish_mods.modrinth_version(digest, runtime)


def local_extras(profile, rows, runtime=None, *, cancelled=lambda: False):
    """Verify local files without sending hashes of unselected profiles to Modrinth."""
    paths = desktop_packs.jars(profile)
    actual = {}
    for path in paths:
        check(not cancelled(), "Поиск отменён.")
        actual[modsync.sha(path)] = path
    expected = {digest for _, digest, _ in rows}
    missing = [
        name for name, digest, required in rows if required and digest not in actual
    ]
    check(not missing, "Нужны версии из сборки хоста: " + ", ".join(missing))
    modsync.inspect_mods(paths, "CLIENT", runtime=runtime)
    return {digest: path for digest, path in actual.items() if digest not in expected}


@dataclass(frozen=True)
class ProfileMatch:
    path: Path
    extras: int = 0
    error: str = ""


def match_profiles(registered, active, versions, rows, runtime, cancelled):
    """Prefer verified matches, then the active pack, then library order."""
    profiles = dict.fromkeys(Path(path) for path in registered)
    profiles.update(dict.fromkeys(versions / name for name in desktop_packs.profiles(versions)))
    matches = []
    for path in profiles:
        if cancelled():
            return []
        try:
            runtime.match(mc.detect(path, legacy=False))
            extras = local_extras(path, rows, runtime, cancelled=cancelled)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            matches.append(ProfileMatch(path, error=str(exc) or "Не удалось проверить сборку."))
        else:
            matches.append(ProfileMatch(path, len(extras)))
    return sorted(matches, key=lambda m: (bool(m.error), bool(m.extras), m.path != active))


def check_profile(profile, rows, runtime=None):
    for digest, path in local_extras(profile, rows, runtime).items():
        try:
            _, project = lookup(digest, runtime)
        except ValueError as exc:
            raise ValueError(f"{path.name} отсутствует в сборке хоста. {exc}") from exc
        check(
            project.get("server_side") == "unsupported",
            f"{path.name} отсутствует в сборке хоста. Совместимость этого мода не подтверждена.",
        )


def install(
    root,
    rows,
    selected,
    *,
    fetch_peer,
    runtime=None,
    progress=lambda _: None,
    cancelled=lambda: False,
):
    root = tl_profile.game_root(root)
    check(not modsync.minecraft_open(), "Закройте Minecraft перед установкой сборки.")
    legacy = runtime is None or runtime == mc.DEFAULT
    if legacy:
        try:
            _, base_jar = tl_profile.base_version(root)
            natives = modsync.plain(base_jar.parent / "natives")
            check(natives.is_dir(), game_client.INSTALL_HINT)
        except (ValueError, OSError):
            if runtime is None:
                raise
            legacy = False
    with tempfile.TemporaryDirectory() as temporary:
        stage = Path(temporary)
        mods = stage / "mods"
        mods.mkdir()
        if legacy:
            (stage / "natives").mkdir()
            for path in files.safe_files(natives):
                target = stage / "natives" / path.relative_to(natives)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        for name, digest, mandatory in rows:
            if not mandatory and digest not in selected:
                continue
            check(not cancelled(), "Загрузка отменена.")
            target = mods / name
            progress(f"Запрашиваем {name} у хоста через Tox…")
            peer_error = fetch_peer(name, digest, target)
            check(not cancelled(), "Загрузка отменена.")
            if peer_error is None:
                check(modsync.sha(target) == digest, f"Не совпала контрольная сумма {name}.")
                continue
            progress(f"Скачиваем {name} с Modrinth…")
            try:
                version, project = lookup(digest, runtime)
                check(
                    project.get("client_side") != "unsupported",
                    "Файл поддерживает только сервер.",
                )
                remote = publish_mods.download_entry(version, digest)
                modsync.download(remote, target)
                check(
                    target.stat().st_size == remote["size"]
                    and modsync.sha(target) == digest,
                    "Загруженный файл не прошёл проверку.",
                )
            except (OSError, ValueError) as exc:
                detail = f"{peer_error} Modrinth: " if peer_error else ""
                raise ValueError(f"{name}: {detail}{exc}") from exc
        check(not cancelled(), "Загрузка отменена.")
        modsync.inspect_mods(mods.glob("*.jar"), "CLIENT", runtime=runtime)
        check(not cancelled(), "Загрузка отменена.")
        if not legacy:
            import mc_client
            return mc_client.install_profile(root, stage, runtime, cancelled=cancelled)
        return tl_profile.install(root, stage, cancelled=cancelled)
