"""Opt-in integration test. Grant access only between two connected accounts,
only on newly-created, synthetic test folders, with notification emails off.
No credential, folder ID or account address is printed.
"""

import argparse
import configparser
import json
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import cloud_sync as sync
import world_transfer as wt
from transfer_store import RcloneDrive


class Account:
    def __init__(self, config):
        self.config = config
        if not config.is_file():
            raise ValueError("Нет отдельной конфигурации rclone.")
        # Let rclone itself refresh an expired token in its own local config.
        proc = subprocess.run(
            [sync.RCLONE, "--config", config, "about", "friends:", "--json"],
            check=False,
            capture_output=True,
            timeout=60,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if proc.returncode:
            raise RuntimeError(
                "rclone не подтвердил вход. Проверьте авторизацию Google."
            )
        self.user = self.api("about?fields=user(emailAddress,permissionId)")["user"]
        self.created = set()

    def api(self, path, method="GET", body=None):
        config = configparser.ConfigParser(interpolation=None)
        config.read(self.config, encoding="utf-8-sig")
        token = json.loads(config["friends"]["token"])["access_token"]
        req = urllib.request.Request(
            "https://www.googleapis.com/drive/v3/" + path,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            },
            data=json.dumps(body).encode() if body else None,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise RuntimeError(
                f"Drive отклонил запрос {method}, HTTP {error.code}."
            ) from None

    def folder(self, label):
        data = self.api(
            "files?fields=id",
            "POST",
            {
                "name": "FKAE-Test-" + label + "-" + uuid.uuid4().hex[:8],
                "mimeType": "application/vnd.google-apps.folder",
            },
        )
        self.created.add(data["id"])
        return data["id"]

    def grant(self, folder, other, write=False):
        wt.require(
            folder in self.created and self.user != other.user,
            "Проверьте тестовые папки.",
        )
        path = f"files/{folder}/permissions"
        if write:
            self.api(
                path + "/" + other.user["permissionId"], "PATCH", {"role": "writer"}
            )
        else:
            self.api(
                path + "?sendNotificationEmail=false",
                "POST",
                {
                    "type": "user",
                    "role": "reader",
                    "emailAddress": other.user["emailAddress"],
                },
            )

    def storage(self, folder):
        return RcloneDrive(folder, config=self.config)


def accounts():
    owner = Account(sync.CFG)
    other = Account(sync.CFG.with_name("rclone-cohost.conf"))
    wt.require(
        owner.user["permissionId"] != other.user["permissionId"],
        "Вход выполнен дважды в один и тот же аккаунт.",
    )
    print("Two distinct Drive accounts authenticated.", flush=True)
    return owner, other


def probe(a, b):
    main = a.folder("World")
    af = a.folder("Owner")
    bf = b.folder("Cohost")
    for actor, folder, guest in ((a, main, b), (a, af, b), (b, bf, a)):
        actor.grant(folder, guest)
    print("Three new restricted folders. Reciprocal readers.", flush=True)
    keys = [wt.Ed25519PrivateKey.generate() for _ in range(2)]
    world = uuid.uuid4().hex
    members = {}
    for name, key, account, folder in zip(
        ("Anna", "Boris"), keys, (a, b), (af, bf), strict=True
    ):
        members[wt.public(key)] = {"name": name, "feed": folder}
        wt.register_feed(account.storage(folder), world, key)
    print("Own feeds published.", flush=True)
    for account, folder in ((a, bf), (b, af)):
        wt.require(
            account.storage(folder).read("feed.json")["world_id"] == world,
            "Журнал недоступен.",
        )
    print("Both readers see newly created files.", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / "seed"
        src.mkdir()
        (src / "level.dat").write_bytes(b"synthetic 42")
        profile = {
            "world_id": world,
            "author": wt.public(keys[0]),
            "registry": af,
            "main": main,
        }
        wt.initialize(profile, keys[0], src, members, number=42, storage=a.storage)
        before = a.storage(main)._entry("world.json")["ID"]
        print("Owner published #42.", flush=True)

        def host(i):
            return wt.Transfer(
                root / str(i),
                keys[i],
                dict(profile, feed=(af, bf)[i]),
                (a, b)[i].storage,
            )

        b1 = host(1)
        b1.take("Boris")
        (b1.server / "world/cohost").write_bytes(b"43")
        wt.require(b1.publish()["mode"] == "patch", "Ожидался резервный патч.")
        print("Reader published private patch #43.", flush=True)
        a1 = host(0)
        wt.require(
            a1.take("Anna")["version"] == 43
            and (a1.server / "world/cohost").read_bytes() == b"43",
            "Патч не восстановлен.",
        )
        a1.publish()
        print("Owner restored private patch #43.", flush=True)
        a.grant(main, b, write=True)
        b2 = host(1)
        b2.take("Boris")
        (b2.server / "world/editor").write_bytes(b"44")
        wt.require(b2.publish()["full_version"] == 44, "Редактор не обновил снимок.")
        wt.require(
            a.storage(main)._entry("world.json")["ID"] == before, "ID списка изменился."
        )
        print("Editor published full #44 with the original manifest ID.", flush=True)
        a2 = host(0)
        wt.require(
            a2.take("Anna")["version"] == 44
            and len(a2.chain) == 1
            and (a2.server / "world/editor").read_bytes() == b"44"
            and (a2.server / "world/cohost").read_bytes() == b"43",
            "Не совпало состояние.",
        )
        a2.publish()
        print("PASS #42 -> patch #43 -> full #44.", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--test-folders", action="store_true")
    args = cli.parse_args()
    pair = accounts()
    if args.test_folders:
        probe(*pair)
