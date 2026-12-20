"""Opt-in Windows integration probe. Uses temporary worlds and never opens a public tunnel."""

import argparse
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import files
import mc_client
import mc_install
import mc_runtime as mc
import mc_status

CASES = (
    mc.Runtime("1.20.1", "Vanilla", "1.20.1", 17),
    mc.Runtime("1.20.1", "Forge", "47.4.10", 17),
    mc.Runtime("1.20.1", "Fabric", "0.16.14", 17),
    mc.Runtime("1.20.1", "Quilt", "0.27.1", 17),
    mc.Runtime("1.21.1", "NeoForge", "21.1.172", 21),
    mc.Runtime("26.3", "Forge", "66.1.9", 25),
)


def client(rt, folder):
    folder.mkdir()
    args = mc_client.command(
        folder, files.offline_profile("Test"), "127.0.0.1:25565", rt
    )
    if args.count("--quickPlayMultiplayer") != 1 or args.count("127.0.0.1:25565") != 1:
        raise ValueError("Проверьте параметры автоматического входа.")
    process = subprocess.run(
        [args[0], "--dry-run", *args[1:]],
        cwd=folder,
        capture_output=True,
        timeout=60,
        creationflags=mc_install.HIDDEN,
    )
    if process.returncode:
        raise RuntimeError(process.stderr[-500:].decode("utf8", errors="replace"))
    print(rt.label, "· Java --dry-run OK", flush=True)


def server(rt, folder):
    eula = files.ROOT / "server/eula.txt"
    if "eula=true" not in eula.read_text("utf8").splitlines():
        raise ValueError("Для запуска требуется принятая EULA Minecraft.")
    folder.mkdir()
    mc_install.provision(rt, folder)
    (folder / "mods").mkdir()
    if rt.loader != "Vanilla":
        (folder / "config/e4mc").mkdir(parents=True)
        shutil.copyfile(files.ROOT / "e4mc-poc.toml", folder / "config/e4mc/e4mc.toml")
        try:
            mc_install.relay(rt, folder)
        except (ValueError, OSError) as exc:
            print("Локальная проверка без e4mc.", exc)
    shutil.copyfile(eula, folder / "eula.txt")
    (folder / "user_jvm_args.txt").write_text(
        "-Xmx2G\n-Xms256M\n-Dfile.encoding=UTF-8\n"
    )
    with socket.socket() as test:
        test.bind(("127.0.0.1", 0))
        port = test.getsockname()[1]
    (folder / "server.properties").write_text(
        f"server-ip=127.0.0.1\nserver-port={port}\nlevel-name=world\n"
        "view-distance=3\nsimulation-distance=3\nwhite-list=true\n"
    )
    proc = files.launch(False, folder, port)
    timer = threading.Timer(240, proc.kill)
    timer.start()
    status = ""
    try:
        log = mc_install.CACHE / (rt.key + "-probe.log")
        with log.open("w", encoding="utf8") as output:
            for line in proc.stdout:
                output.write(line)
                if "Done (" in line and not status:
                    for delay in (0, 0.5, 1):
                        time.sleep(delay)
                        try:
                            status = mc_status.ping(port=port, server=folder)
                            break
                        except (ConnectionError, EOFError):
                            if delay == 1:
                                raise
                    proc.stdin.write("stop\n")
                    proc.stdin.flush()
        if (
            proc.wait(timeout=60)
            or not status
            or not (folder / "world/level.dat").is_file()
        ):
            raise RuntimeError(
                f"Сервер не подтвердил запуск или сохранение. Журнал — {log}"
            )
        print(status, "· OK", flush=True)
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdin.close()
        proc.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-only", action="store_true")
    parser.add_argument("--version", choices=[rt.game for rt in CASES])
    options = parser.parse_args()
    mc_install.CACHE.mkdir(parents=True, exist_ok=True)
    for rt in CASES:
        if options.version and options.version != rt.game:
            continue
        with tempfile.TemporaryDirectory(dir=mc_install.CACHE) as tmp:
            client(rt, Path(tmp) / "client")
            if not options.client_only:
                server(rt, Path(tmp) / "server")


if __name__ == "__main__":
    main()
