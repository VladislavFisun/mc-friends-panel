"""Windows bootstrap for another host. Run from a fresh clone."""

import shutil
import subprocess
import sys
import zipfile

import cloud_sync as sync
import files

TOOLS = files.ROOT / "tools"


def fetch(url, filename, sha):
    path = TOOLS / filename
    if not path.exists():
        subprocess.run(
            ["curl.exe", "--fail", "--location", "--retry", "2", "--output", path, url], check=True
        )
    if sync.digest(path) != sha:
        raise ValueError(f"Хеш не совпал. Проверьте {path}.")
    return path


def install_panel():
    qt = TOOLS / "qt-desktop"
    if not all((qt / "PySide6" / name).is_file() for name in (
        "Qt6Core.dll", "QtWebChannel.pyd", "QtWebEngineWidgets.pyd", "QtWebEngineProcess.exe",
    )):
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--only-binary=:all:", "--upgrade",
             "--target", qt, "PySide6-Addons==6.12.1", "PySide6-WebEngine==6.12.1.140"],
            check=True,
        )
    if not (TOOLS / "build-mods/cryptography").is_dir():
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--only-binary=:all:",
             "--target", TOOLS / "build-mods", "cryptography==51.0.1", "packaging==26.4"],
            check=True,
        )


def install():
    if sys.platform != "win32" or sys.version_info < (3, 13):
        raise SystemExit("Используйте Python 3.13 x64 в Windows.")
    for folder in (TOOLS, files.MODS, files.BACKUPS, files.OUT, files.SERVER / "logs", sync.CFG.parent):
        folder.mkdir(parents=True, exist_ok=True)
    eula = files.SERVER / "eula.txt"
    if not eula.exists() or "eula=true" not in eula.read_text("utf8").splitlines():
        print("Условия Minecraft: https://www.minecraft.net/ru-ru/eula")
        if input("Если вы принимаете EULA, введите YES: ").strip() != "YES":
            raise SystemExit("Установка отменена.")
        eula.write_text("eula=true\n", "ascii")
    install_panel()
    if not files.JAVA.exists():
        java = fetch(
            "https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/OpenJDK17U-jre_x64_windows_hotspot_17.0.21.1_2.zip",
            "java17.zip",
            "739d8f2fd286dc2736d55cc8c9260980baefd275ad48cda242335bb0f08e0795",
        )
        with zipfile.ZipFile(java) as z:
            z.extractall(TOOLS)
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
    if not (files.SERVER / "server.properties").exists():
        seed = sync.prepare(sync.DATA / ("local-setup" if "--local" in sys.argv else "setup"),
                            initial_nick="" if "--local" in sys.argv else "Vlad")
        for filename in (
            "config/e4mc/e4mc.toml",
            "whitelist.json",
            "user_jvm_args.txt",
            "server.properties",
        ):
            dest = files.SERVER / filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                dest.write_text(
                    (seed / filename).read_text("utf8").replace("server-port=25566", "server-port=25565"),
                    "utf8",
                )
    if not sync.RCLONE.exists():
        arc = fetch(
            "https://downloads.rclone.org/v1.76.1/rclone-v1.76.1-windows-amd64.zip",
            "rclone.zip",
            "dd427474e0cdb8bf1461c742340c893f153ec7bede92e5c1c80659248ec1dfa8",
        )
        with zipfile.ZipFile(arc) as z:
            with z.open("rclone-v1.76.1-windows-amd64/rclone.exe") as src, sync.RCLONE.open("wb") as dst:
                shutil.copyfileobj(src, dst)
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
