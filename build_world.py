"""Build a self-contained, read-only snapshot for a friend. No host files or credentials."""

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import cloud_sync as sync
import files
import tl_profile as tl
import world_pack


def bundle(session, stage, root):
    _, state = session.git.read()
    if not state.get("snapshot"):
        raise ValueError("Нет опубликованного мира.")
    cached = sync.DATA / "snapshots" / state["snapshot"]
    if (
        cached.parent == sync.DATA / "snapshots"
        and cached.is_file()
        and tl.hash_file(cached) == state["sha256"]
    ):
        saved = stage / "staged"
        sync.unpack(cached, saved)
    else:
        saved = session.download_world(state, stage)
    client = world_pack.prepare(session, state, root, stage)
    # Only the selected world's game data and client files belong in the portable copy.
    with zipfile.ZipFile(stage / "world.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("whitelist.json", "[]")
        for path in files.safe_files(saved / "world"):
            z.write(path, path.relative_to(saved).as_posix())
    paths = {p.relative_to(stage).as_posix(): p for p in files.safe_files(client)}
    world_pack.write_pack(paths, stage / "client.zip")
    snapshot = {
        "version": state["version"],
        "world": tl.hash_file(stage / "world.zip"),
        "client": tl.hash_file(stage / "client.zip"),
    }
    sync.write_json(stage / "snapshot.json", snapshot)
    return state["version"]


def main():
    deps = files.ROOT / "tools/build-mods"
    if not (deps / "PyInstaller").is_dir():
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--only-binary=:all:",
                "--target",
                deps,
                "pyinstaller==6.22.3",
            ],
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    files.OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=files.ROOT / "tools") as d:
        stage = Path(d)
        version = bundle(sync.Session(sync.DATA / "export"), stage, Path(tl.settings()[0]))
        name = f"FKAE-World-{version}"
        args = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--onefile",
            "--windowed",
            "--noconfirm",
            "--exclude-module",
            "publish_mods",
            "--exclude-module",
            "modsync",
            "--name",
            name,
            "--icon",
            files.ROOT / "assets/fkae.ico",
            "--workpath",
            stage / "build",
            "--specpath",
            stage,
            "--distpath",
            stage / "dist",
            "--add-data",
            str(files.ROOT / "assets/fkae.ico") + ";assets",
        ]
        for path in [
            files.ROOT / "forge_tl.json",
            stage / "snapshot.json",
            stage / "world.zip",
            stage / "client.zip",
        ]:
            args.extend(["--add-data", str(path) + ";."])
        subprocess.run(
            [*args, files.ROOT / "get_world.py"],
            cwd=files.ROOT,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            env={**os.environ, "PYTHONPATH": str(deps)},
        )
        exe = stage / "dist" / (name + ".exe")
        dest = files.OUT / exe.name
        exe.replace(dest)
        return dest


if __name__ == "__main__":
    print(main())
