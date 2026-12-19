"""Network integration with real toxcore, three unrelated accounts, loopback only."""

import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from tox_directory import Directory
from tox_native import Node, library
from tox_social import check, tag


def run():
    with ExitStack() as stack:
        lib = library()
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        nodes = []
        for name in ("Анна", "Boris", "Boris"):
            node = Node(lib, name)
            stack.callback(node.close)
            nodes.append(node)
        for node in nodes:
            for other in nodes:
                if node != other:
                    node.bootstrap(other)
        chat = nodes[0].enter().hex()
        for _ in range(150):
            for node in nodes:
                node.tick()
            time.sleep(0.02)
        dirs = []
        for i, node in enumerate(nodes):
            home = root / str(i)
            home.mkdir()
            d = Directory(node, home, [chat])
            dirs.append(d)
            stack.callback(d.close)
        a, b, v = dirs
        ak, bk, vk = [d.frames.id for d in dirs]

        def until(predicate, seconds=12):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                for d in dirs:
                    d.tick()
                if predicate():
                    return
                time.sleep(0.02)
            raise TimeoutError(
                [
                    (len(d.routes), len(d.cards), len(d.snapshot()["events"]))
                    for d in dirs
                ]
            )

        until(lambda: all(len(d.routes) == 2 for d in dirs), 75)
        check(
            len({k for k, p in a.snapshot()["people"].items() if p["name"] == "Boris"})
            == 2
        )
        print("PASS signed profiles, duplicate names", flush=True)
        session = tag()
        card = {
            "id": session,
            "title": "Island",
            "pack": "Forge 47.4.32",
            "online": 1,
            "limit": 10,
            "version": "1.20.1",
        }
        a.command("publish", card, "probe.e4mc.link")
        until(lambda: all(ak in d.snapshot()["servers"] for d in (b, v)))
        b.cards.clear()
        b.command("visible", True)
        until(lambda: ak in b.snapshot()["servers"])
        print(
            "PASS discovery without friendship and direct catalog response", flush=True
        )
        b.command("request", ak, session, "Boris")

        def pending(k):
            return next(
                (
                    e
                    for e in a.snapshot()["events"]
                    if not e["sent"] and e["state"] == "pending" and e["peer"] == k
                ),
                None,
            )

        until(lambda: pending(bk))
        a.command("decide", bk, pending(bk)["id"], True)
        until(
            lambda: any(
                e.get("host") == "probe.e4mc.link" for e in b.snapshot()["events"]
            )
        )
        check(not v.snapshot()["events"] and not b.snapshot()["people"][ak]["friend"])
        print("PASS private join, no address for observer", flush=True)
        b.command("request", ak, "", "")
        until(lambda: pending(bk))
        a.command("decide", bk, pending(bk)["id"], True)
        until(
            lambda: (
                a.snapshot()["people"][bk]["friend"]
                and b.snapshot()["people"][ak]["friend"]
            )
        )
        check(not a.snapshot()["people"][vk]["friend"] and not v.snapshot()["events"])
        print("PASS reciprocal friendship after approval", flush=True)
        a.command("publish", None, "")
        until(lambda: not b.cards and not v.cards)
        check(not any("host" in e for e in b.snapshot()["events"]))
        print("PASS withdrawal", flush=True)
        a.command("chat", bk, "Привет из F.K.A.E")
        until(
            lambda: any(
                e.get("text") == "Привет из F.K.A.E" and not e["sent"]
                for e in b.snapshot()["events"]
            )
        )
        until(
            lambda: any(
                e["kind"] == "chat" and e["state"] == "delivered"
                for e in a.snapshot()["events"]
            )
        )
        check(not v.snapshot()["events"])
        print("PASS private chat, receipt and uninvolved observer", flush=True)
        private_game = tag()
        a.command("publish", dict(card, id=private_game), "probe.e4mc.link", "invite")
        check(not a.allowed(vk) and not a.allowed(bk))
        a.command("invite", bk, private_game)
        until(
            lambda: (
                ak in b.snapshot()["servers"]
                and any(
                    e["kind"] == "invite" and e["game"] == private_game
                    for e in b.snapshot()["events"]
                )
            )
        )
        check(not v.cards and not v.snapshot()["events"])
        a.command("publish", None, "")
        until(lambda: not b.cards)
        print("PASS invite-only server and private withdrawal", flush=True)


if __name__ == "__main__":
    run()
