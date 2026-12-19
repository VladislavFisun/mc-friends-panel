"""Create three independent offline founders for the FIRST release of a network."""

import json
import os
import time
from contextlib import ExitStack
from pathlib import Path

import modsync
from tox_native import Node, library

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # isort: skip

HOME = Path(os.environ["LOCALAPPDATA"]) / "MCFriendsPOC" / "tox"
BUNDLE = Path(__file__).with_name("groups.json")
PUBLISHER = "4dfeb3b6a290febb050d74d70cf4f48d2da1324cbc6242593fd4c46ed0474339"


def encode(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def verify(payload, minimum=1, key=PUBLISHER):
    body = payload["directory"]
    try:
        modsync.Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
            bytes.fromhex(payload["signature"]), encode(body)
        )
    except (ValueError, modsync.InvalidSignature) as exc:
        raise ValueError("Подпись каталога групп недействительна.") from exc
    groups = body["groups"]
    if body["version"] < minimum or body["expires"] < time.time():
        raise ValueError("Список групп устарел. Обновите groups.json.")
    if (
        len(set(groups)) != 3
        or len(groups) != 3
        or any(len(bytes.fromhex(g)) != 32 for g in groups)
    ):
        raise ValueError("Недопустимый список групп.")
    return groups


def groups(home):
    # A previously authenticated revision remains usable after a downgrade.
    cache = home / "groups.json"
    payload = json.loads(BUNDLE.read_bytes())
    if cache.exists():
        previous = json.loads(cache.read_bytes())
        if previous["directory"]["version"] >= payload["directory"]["version"]:
            return verify(previous)
    ids = verify(payload)
    modsync.atomic(cache, payload)
    return ids


def provision(home, public_file):
    """Only loopback. Founder secrets are never included in the distribution."""
    if home.exists() or public_file.exists():
        raise FileExistsError("Профиль или список уже есть. Перезапись запрещена.")
    lib = library()
    with ExitStack() as stack:
        nodes = []
        for i in range(3):
            node = Node(lib, f"Keeper{i + 1}")
            stack.callback(node.close)
            nodes.append(node)
        for node in nodes:
            for other in nodes:
                if node != other:
                    node.bootstrap(other)
        ids = [node.enter() for node in nodes]
        for _ in range(150):
            for node in nodes:
                node.tick()
            time.sleep(0.02)
        for node, own in zip(nodes, ids, strict=True):
            for chat in ids:
                if chat != own:
                    node.enter(chat)
        end = time.monotonic() + 90
        while not all(
            len({e[1:] for e in p.events if e[0] == "join"}) >= 6 for p in nodes
        ):
            if time.monotonic() > end:
                raise TimeoutError("Не все хранители вошли в группы.")
            for node in nodes:
                node.tick()
            time.sleep(0.02)
        states = [p.savedata() for p in nodes]
        for data in states:
            check = Node(lib, "Check", data)
            try:
                if set(check.groups().values()) != {i.hex() for i in ids}:
                    raise RuntimeError("Не восстановлены группы.")
            finally:
                check.close()
    key = Ed25519PrivateKey.generate()
    body = {
        "version": 1,
        "expires": int(time.time()) + 2 * 365 * 86400,
        "groups": [i.hex() for i in ids],
    }
    payload = {"directory": body, "signature": key.sign(encode(body)).hex()}
    pub = key.public_key().public_bytes_raw().hex()
    verify(payload, key=pub)
    home.mkdir(parents=True)
    for name, data in zip(
        ("profile.tox", "keeper2.tox", "keeper3.tox"), states, strict=True
    ):
        (home / name).write_bytes(data)
    (home / "groups-publisher.key").write_bytes(key.private_bytes_raw())
    modsync.atomic(public_file, payload)
    print("Public signing key", pub)


if __name__ == "__main__":
    provision(HOME, BUNDLE)
