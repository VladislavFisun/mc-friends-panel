"""Isolated Windows c-toxcore probe. No public nodes or connection to a game."""

import argparse
import time
from contextlib import ExitStack

from tox_native import Peer, install, library


def probe(timeout=60):
    lib = library()
    with ExitStack() as stack:

        def make(name, saved=None):
            p = Peer(lib, name, saved)
            stack.callback(p.close)
            return p

        a, b, observer = [make(name) for name in ("Anna", "Boris", "Vera")]
        peers = [a, b, observer]
        for p in peers:
            for other in peers:
                if p != other:
                    p.bootstrap(other)

        def until(predicate, seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                for p in peers:
                    p.tick()
                if predicate():
                    return True
                time.sleep(0.02)
            return False

        chat = a.enter()
        until(lambda: False, 3)
        for p in peers[1:]:
            p.enter(chat)
        if not until(lambda: all(len(p.peers) >= 2 for p in peers), timeout):
            raise RuntimeError(f"Тайм-аут обнаружения: {[len(p.peers) for p in peers]}")
        b.send(a, b"FKAE/1 join")
        if not until(lambda: a.received, 10):
            raise RuntimeError("Не доставлен запрос.")
        a.send(b, b"FKAE/1 accept")
        until(lambda: b.received, 10)
        until(lambda: False, 1)
        if (
            a.received != [b"FKAE/1 join"]
            or b.received != [b"FKAE/1 accept"]
            or observer.received
        ):
            raise RuntimeError("Неверный получатель.")
        key = a.bytes(lib.tox_self_get_public_key)
        saved = a.bytes(lib.tox_get_savedata, lib.tox_get_savedata_size(a.instance))
        a.close()
        restored = make("Anna", saved)
        restored.group = a.group
        if (
            key != restored.bytes(lib.tox_self_get_public_key)
            or restored.chat_id() != chat
        ):
            raise RuntimeError("Утрачена идентичность или группа.")
        print(
            "OK: 3 local peers, group discovery, private request/reply, profile and group restored."
        )


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--install", action="store_true")
    args.add_argument("--timeout", type=int, default=60)
    params = args.parse_args()
    if params.install:
        install()
    probe(params.timeout)
