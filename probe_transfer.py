"""Opt-in real Forge smoke test. Never run the user's original server or open a tunnel."""

import socket
import tempfile
import threading
from collections import deque
from pathlib import Path
from unittest.mock import patch

import cloud_sync as sync
import files
import shared_world as cli
import world_transfer as wt


def play(server, commands, expected):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    properties = server / "server.properties"
    properties.write_text(
        properties.read_text("ascii").replace(
            "server-port=25566", f"server-port={port}"
        )
        + "\nlevel-type=minecraft\\:flat\nview-distance=3\nsimulation-distance=3\n",
        "ascii",
    )
    proc = files.launch(False, server=server, port=port)
    timer = threading.Timer(180, proc.kill)
    timer.start()
    log = deque(maxlen=12)
    matched = False
    try:
        for line in proc.stdout:
            log.append(line)
            if "Done (" in line and "For help" in line:
                proc.stdin.write("\n".join([*commands, "stop", ""]))
                proc.stdin.flush()
            if expected in line:
                matched = True
        code = proc.wait(timeout=10)
        if code != 0 or not matched:
            raise RuntimeError(f"Forge {code}, expected {expected}\n" + "".join(log))
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdin.close()
        proc.stdout.close()


def run():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for folder in ("author", "editor", "published", "source"):
            (root / folder).mkdir()
        with (
            patch.object(wt, "SHARED", root / "pc"),
            patch.object(cli, "secret_path", lambda label: root / (label + ".key")),
        ):
            source = sync.prepare(root / "source", initial_nick=None)
            play(
                source,
                [
                    "scoreboard objectives add proof dummy",
                    "scoreboard players set Stage proof 42",
                    "scoreboard players get Stage proof",
                ],
                "Stage has 42",
            )
            print("Forge: generated #42", flush=True)
            owner = cli.read(cli.identity("author", str(root / "author"), "Anna"))
            other = cli.identity(
                "editor", str(root / "editor"), "Boris", owner["world_id"]
            )
            invite = cli.create(
                "author", str(root / "published"), source / "world", [other], 42
            )
            cli.join("editor", invite, owner["issuer"])
            b = cli.session("editor")
            sync.prepare(b.node, initial_nick=None)
            b.take("Boris")
            play(
                b.server,
                [
                    "scoreboard players get Stage proof",
                    "scoreboard players add Stage proof 1",
                ],
                "Stage has 42",
            )
            with patch.object(b.main, "put", side_effect=PermissionError()):
                state = b.publish()
            wt.require(
                state["mode"] == "patch" and state["version"] == 43, "Expected patch"
            )
            print("Forge: patch 42->43", flush=True)
            a = cli.session("author")
            sync.prepare(a.node, initial_nick=None)
            a.take("Anna")
            play(
                a.server,
                [
                    "scoreboard players get Stage proof",
                    "scoreboard players add Stage proof 1",
                ],
                "Stage has 43",
            )
            state = a.publish()
            wt.require(state["full_version"] == 44, "Expected full snapshot")
            print("Forge: restored #43 and published #44", flush=True)


if __name__ == "__main__":
    run()
