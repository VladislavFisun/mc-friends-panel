"""Windows bootstrap for another host. Run from a fresh clone."""

import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import cloud_sync as sync
import files
import mc_install

TOOLS = files.ROOT / "tools"


def fetch(url, filename, sha):
    path = TOOLS / filename
    if path.is_file() and sync.digest(path) == sha:
        return path
    with tempfile.TemporaryDirectory(dir=TOOLS) as temp:
        partial = Path(temp) / filename
        subprocess.run(
            ["curl.exe", "--fail", "--location", "--retry", "2", "--retry-all-errors",
             "--connect-timeout", "25", "--silent", "--show-error", "--output", partial, url],
            check=True,
        )
        if sync.digest(partial) != sha:
            raise ValueError(f"Хеш не совпал. Проверьте {filename}.")
        partial.replace(path)
    return path


def check_components():
    mc_install.agent("e4mc-263.jar", mc_install.ADAPTER_SHA256)
    mc_install.agent("forge-read.jar", mc_install.FORGE_READ_SHA256)
    for name in ("mc_client.py", "mc_catalog.py", "desktop.py", "design/src/catalog.js",
                 "design/src/desktop.js", "design/src/voice.html", "assets/fkae.ico"):
        if not (files.ROOT / name).is_file():
            raise ValueError(f"Не найден файл панели {name}. Распакуйте архив полностью.")


def install_panel():
    check_components()
    TOOLS.mkdir(exist_ok=True)
    launcher = TOOLS / "mc-launcher"
    if not ((launcher / "minecraft_launcher_lib-8.0.dist-info").is_dir()
            and (launcher / "minecraft_launcher_lib/command.py").is_file()
            and (launcher / "requests/sessions.py").is_file()):
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--only-binary=:all:", "--upgrade",
                               "--target", launcher, "minecraft-launcher-lib==8.0"])
    qt = TOOLS / "qt-desktop"
    if not all((qt / "PySide6" / name).is_file() for name in (
        "Qt6Core.dll", "QtWebChannel.pyd", "QtWebEngineWidgets.pyd", "QtWebEngineProcess.exe",
    )):
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--only-binary=:all:", "--upgrade",
             "--target", qt, "PySide6-Addons==6.12.1", "PySide6-WebEngine==6.12.1.140"],
            check=True,
        )
    if not all((TOOLS / "build-mods" / name).is_file() for name in
               ("cryptography/hazmat/bindings/_rust.pyd", "packaging/version.py")):
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--only-binary=:all:", "--upgrade",
             "--target", TOOLS / "build-mods", "cryptography==51.0.1", "packaging==26.4"],
            check=True,
        )


def install_rclone():
    if sync.RCLONE.is_file():
        return
    name = "rclone-v1.76.1-windows-amd64"
    sha = "dd427474e0cdb8bf1461c742340c893f153ec7bede92e5c1c80659248ec1dfa8"
    try:
        arc = fetch(f"https://downloads.rclone.org/v1.76.1/{name}.zip", "rclone.zip", sha)
    except subprocess.CalledProcessError:
        arc = fetch(f"https://github.com/rclone/rclone/releases/download/v1.76.1/{name}.zip",
                    "rclone.zip", sha)
    with tempfile.TemporaryDirectory(dir=TOOLS) as temp, zipfile.ZipFile(arc) as z:
        exe = Path(temp) / "rclone.exe"
        with z.open(f"{name}/rclone.exe") as src, exe.open("wb") as dst:
            shutil.copyfileobj(src, dst)
        exe.replace(sync.RCLONE)


def install():
    if sys.platform != "win32" or sys.version_info < (3, 13):
        raise SystemExit("Используйте Python 3.13 x64 в Windows.")
    check_components()
    for folder in (TOOLS, files.MODS, files.BACKUPS, files.OUT, files.SERVER / "logs"):
        folder.mkdir(parents=True, exist_ok=True)
    if "--local" not in sys.argv:
        sync.CFG.parent.mkdir(parents=True, exist_ok=True)
    eula = files.SERVER / "eula.txt"
    if not eula.exists() or "eula=true" not in eula.read_text("utf8").splitlines():
        print("Условия Minecraft: https://www.minecraft.net/ru-ru/eula")
        if input("Если вы принимаете EULA, введите YES: ").strip() != "YES":
            raise SystemExit("Установка отменена.")
        eula.write_text("eula=true\n", "ascii")
    install_panel()
    if not files.JAVA.exists():
        url, sha = mc_install.java_release(17)
        java = fetch(url, "java17.zip", sha)
        with zipfile.ZipFile(java) as z:
            z.extractall(TOOLS)
    jvm_args = files.SERVER / "user_jvm_args.txt"
    new_args = not jvm_args.exists()
    if not (files.SERVER / f"libraries/net/minecraftforge/forge/{files.VERSION}/win_args.txt").exists():
        forge = fetch(
            "https://maven.minecraftforge.net/net/minecraftforge/forge/1.20.1-47.4.32/forge-1.20.1-47.4.32-installer.jar",
            "forge-installer.jar",
            "bb9c8b89d6ec14ada5b9c7bd46c9465f6cda655e6dac5a9dd4ebf0d53d0c88c3",
        )
        subprocess.run(
            [files.JAVA, "-Djava.net.preferIPv4Stack=true", "-jar", forge, "--installServer"],
            cwd=files.SERVER,
            check=True,
        )
    if not (files.MODS / files.RELAY).exists():
        relay = fetch(
            "https://cdn.modrinth.com/data/qANg5Jrr/versions/VYizGDdc/e4mc-forge-6.2.3.jar",
            files.RELAY,
            "3313a4087661a2678dcf0c26f45bb5a44aed45ad7a36b86878f60bbe1defa6b3",
        )
        shutil.copyfile(relay, files.MODS / files.RELAY)
    defaults = ("config/e4mc/e4mc.toml", "whitelist.json", "user_jvm_args.txt", "server.properties")
    if new_args or any(not (files.SERVER / name).exists() for name in defaults):
        seed = sync.prepare(sync.DATA / ("local-setup" if "--local" in sys.argv else "setup"),
                            initial_nick="" if "--local" in sys.argv else "Vlad")
        for filename in defaults:
            dest = files.SERVER / filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists() or (dest == jvm_args and new_args):
                dest.write_text(
                    (seed / filename).read_text("utf8").replace("server-port=25566", "server-port=25565"),
                    "utf8",
                )
    try:
        install_rclone()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        if "--local" not in sys.argv:
            raise
        print(f"Облако недоступно. Повторите установку rclone позже. {exc}")
    if "--local" in sys.argv:
        print("Панель готова. Запустите СЕРВЕР.cmd и добавьте свой ник в Управление → Игроки.")
        return
    if "--shared" not in sys.argv:
        subprocess.run(["git", "ls-remote", sync.REPO, "HEAD"], check=True)
    if not sync.CFG.exists() or "token =" not in sync.CFG.read_text("utf8"):
        print("В браузере подтвердите доступ Google Drive для rclone.")
        connect = TOOLS / "drive-connect.exe"
        subprocess.run(
            [
                connect if connect.exists() else sync.RCLONE,
                "--config",
                sync.CFG,
                "config",
                "create",
                "friends",
                "drive",
                "scope",
                "drive.file",
                "--no-output",
            ],
            check=True,
        )
    if "--shared" in sys.argv:
        print("Настройте профиль через shared_world.py. Инструкция в SHARED_WORLD.md.")
        return
    sync.Drive().check()
    print("Проверка завершена. Откройте ОБЛАКО.cmd.")


if __name__ == "__main__":
    if "--ui" in sys.argv:
        install_panel()
    else:
        install()
