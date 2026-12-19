"""Build a friend-only distribution with no host credentials or world access."""

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import files
import publish_mods as owner


def build():
    build = files.ROOT / "tools" / "friend-build"
    env = dict(os.environ, PYTHONPATH=str(files.ROOT / "tools/build-mods"))
    if not owner.CHANNEL.is_file():
        raise ValueError("Сначала опубликуйте сборку.")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--onefile",
            "--windowed",
            "--name",
            "FKAE-Sync",
            "--icon",
            "assets/fkae.ico",
            "--add-data",
            "assets/fkae.ico:assets",
            "--add-data",
            str(owner.CHANNEL) + ":.",
            "--workpath",
            str(build / "work"),
            "--distpath",
            str(build / "dist"),
            "--specpath",
            str(files.ROOT),
            "--log-level",
            "WARN",
            "friend_sync.py",
        ],
        env=env,
        cwd=files.ROOT,
        check=True,
    )
    exe = build / "dist/FKAE-Sync.exe"
    subprocess.run([exe, "--check-window"], timeout=55, check=True)
    files.OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as temp:
        out = files.OUT
        try:
            files.OUT = Path(temp)
            starter = files.shader_pack([]).read_bytes()
        finally:
            files.OUT = out
    target = files.OUT / "F.K.A.E-Sync.zip"
    with zipfile.ZipFile(target.with_suffix(".tmp"), "w", zipfile.ZIP_DEFLATED) as z:
        z.write(exe, exe.name)
        z.writestr("F.K.A.E.mrpack", starter)
        z.write(files.ROOT / "FRIENDS.md", "ИНСТРУКЦИЯ.txt")
    target.with_suffix(".tmp").replace(target)
    return target


if __name__ == "__main__":
    print(build())
