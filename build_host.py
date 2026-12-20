"""Reproducible Windows host ZIP. Only include reviewed application files."""

import hashlib
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILES = """
INSTALL.cmd СЕРВЕР.cmd ОБЛАКО.cmd
СТАРТ.txt README.md GUIDE.md FRIENDS.md MULTIVERSION.md SHARED_WORLD.md
TOX_DRIVE.md TOX_PANEL.md VOICE.md ARCHITECTURE.md ROADMAP.md
client_settings.json forge_tl.json groups.json poc.json shaders.json e4mc-poc.toml
assets/fkae.ico assets/e4mc-263.jar assets/forge-read.jar
compat/README.md compat/E4mc263.java compat/ForgeRead.java compat/build.py
design/Desktop.png design/assets/icons.json design/assets/inter.LICENSE
design/assets/lucide.LICENSE design/assets/latin.woff2 design/assets/cyrillic.woff2
design/assets/sunset.png design/assets/valley.png design/assets/worlds.png
design/src/template.html design/src/common.js design/src/desktop.js design/src/desktop.css
design/src/catalog.js design/src/management.js design/src/management.css
design/src/pack_editor.js design/src/style.css design/src/voice.css design/src/voice.html
design/src/voice.js design/src/voice_relay.js
build_host.py build_friend.py build_world.py setup_poc.py cloud_sync.py cloud_tab.py
desktop.py desktop_admin.py desktop_client.py desktop_invite.py desktop_packs.py
desktop_state.py desktop_voice.py files.py friend_packs.py friend_sync.py game_client.py
get_world.py guide.py invite_pack.py join_compat.py lesson.py mc_catalog.py mc_client.py
mc_install.py mc_runtime.py mc_status.py mod_manager.py modsync.py panel.py publish_mods.py
scenery.py shared_world.py symbols_ui.py tl_profile.py tox_access.py tox_directory.py
tox_groups.py tox_mod_files.py tox_native.py tox_probe.py tox_social.py tox_tab.py
transfer_store.py ui.py voice_room.py world_delta.py world_history.py world_pack.py
world_transfer.py probe_multiversion.py probe_tox_panel.py
""".split() + ["ПОЛУЧИТЬ МИР.cmd", "СЕТЬ TOX.cmd"]


def build(target):
    import setup_poc

    setup_poc.check_components()
    if len(set(map(str.casefold, FILES))) != len(FILES):
        raise ValueError("Повтор имени в списке файлов.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / target.name
        with zipfile.ZipFile(staged, "w") as archive:
            for name in sorted(FILES):
                path = ROOT / name
                if path.resolve(strict=True) != path:
                    raise ValueError(f"Недопустимая ссылка в сборке — {name}")
                data = path.read_bytes()
                if path.suffix not in {".jar", ".png", ".woff2", ".ico"}:
                    data = data.replace(b"\r\n", b"\n")
                    if path.suffix == ".cmd":
                        data = data.replace(b"\n", b"\r\n")
                archive.writestr(zipfile.ZipInfo("FKAE/" + name), data, zipfile.ZIP_DEFLATED)
        with zipfile.ZipFile(staged) as archive:
            bad = archive.testzip()
            if bad:
                raise ValueError(f"Не удалось проверить файл {bad}.")
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()
        staged.replace(target)
    return digest


if __name__ == "__main__":
    destination = ROOT / "share/FKAE-Host.zip"
    print(destination, build(destination))
