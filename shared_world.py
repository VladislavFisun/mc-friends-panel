"""Setup and inspect a signed, Git-free shared world. See SHARED_WORLD.md."""

import argparse
import json
import os
import tempfile
import uuid
from pathlib import Path

import cloud_sync as sync
import world_transfer as wt
from transfer_store import open_folder
from world_transfer import identifier, public, require


def profile_dir(label):
    wt.check_member(label)
    require(not os.path.isreserved(label), "Зарезервированное имя Windows.")
    return wt.SHARED / label


def secret_path(label):
    return (
        Path(os.environ["LOCALAPPDATA"]) / "MCFriendsPOC" / "shared" / (label + ".key")
    )


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def location(value):
    if value.startswith("drive:"):
        open_folder(value)
        return value
    path = Path(value).resolve(strict=True)
    require(path.is_dir(), "Нужна папка.")
    return str(path)


def new_folder(label):
    """Create a unique private folder as the same app that will read it."""
    wt.check_member(label)
    if not sync.CFG.is_file() or not sync.RCLONE.is_file():
        raise RuntimeError("Выполните python setup_poc.py --shared")
    remote = "friends:FKAE-" + label + "-" + uuid.uuid4().hex[:12]
    args = [sync.RCLONE, "--config", sync.CFG]
    sync.run([*args, "mkdir", remote], desc="Google Drive")
    folder = json.loads(
        sync.run([*args, "lsjson", "--stat", remote], desc="Google Drive")
    )
    require(folder.get("IsDir") and folder.get("ID"), "Drive не вернул ID папки.")
    return location("drive:" + folder["ID"])


def identity(label, feed, name, world=None):
    """Only share contact.json, never the key or the application directory."""
    wt.check_member(name)
    home = profile_dir(label)
    home.mkdir(parents=True, exist_ok=True)
    contact = home / "contact.json"
    if contact.exists():
        require(
            world is None or world == read(contact)["world_id"], "Профиль другого мира."
        )
        world = read(contact)["world_id"]
    world = identifier(world or uuid.uuid4().hex)
    key = wt.load_key(secret_path(label), create=not contact.exists())
    record = wt.sign(key, "contact", world, name=name, feed=location(feed))
    require(not contact.exists() or record == read(contact), "Профиль уже настроен.")
    wt.modsync.atomic(contact, record)
    wt.register_feed(open_folder(record["feed"]), world, key)
    return contact


def create(label, main, world_dir, contacts, number):
    home = profile_dir(label)
    owner = read(home / "contact.json")
    world = owner["world_id"]
    key = wt.load_key(secret_path(label))
    members = {}
    main = location(main)
    for record in [owner, *(read(path) for path in contacts)]:
        actor = record["issuer"]
        wt.verified(record, "contact", world, {actor})
        require(actor not in members, "Повтор ключа участника.")
        require(
            record["feed"].startswith("drive:") == main.startswith("drive:"),
            "Не смешивайте папки Drive и локальные тестовые каталоги.",
        )
        members[actor] = {"name": record["name"], "feed": record["feed"]}
    profile = {
        "world_id": world,
        "author": public(key),
        "main": main,
        "registry": owner["feed"],
    }
    require(not (home / "profile.json").exists(), "Этот профиль уже подключён.")
    require(owner["issuer"] == public(key), "Профиль не принадлежит этому ключу.")
    world_dir = world_dir.resolve(strict=True)
    if not main.startswith("drive:"):
        for path in [main, *(m["feed"] for m in members.values())]:
            require(
                not Path(path).is_relative_to(world_dir),
                "Папки обмена не должны быть внутри мира.",
            )
    mods_dir = world_dir.parent / "mods"
    server_mods = sync.mods(world_dir.parent) if mods_dir.is_dir() else None
    wt.initialize(profile, key, world_dir, members, number=number, mods=server_mods)
    invite = wt.sign(key, "invite", world, main=main, registry=owner["feed"])
    wt.modsync.atomic(home / "invite.json", invite)
    wt.modsync.atomic(home / "profile.json", {**profile, "feed": owner["feed"]})
    return home / "invite.json"


def join(label, invitation, owner):
    home = profile_dir(label)
    contact = read(home / "contact.json")
    world = contact["world_id"]
    invite = wt.verified(read(invitation), "invite", world, {identifier(owner, 64)})
    require(not (home / "profile.json").exists(), "Профиль уже подключён.")
    profile = {
        "world_id": world,
        "author": owner,
        "main": invite["main"],
        "registry": invite["registry"],
        "feed": contact["feed"],
    }
    require(
        all(
            profile[k].startswith("drive:") == profile["feed"].startswith("drive:")
            for k in ("main", "registry")
        ),
        "Неверный тип хранилища.",
    )
    wt.Transfer(home, wt.load_key(secret_path(label)), profile).status()
    wt.modsync.atomic(home / "profile.json", profile)


def session(label):
    home = profile_dir(label)
    return wt.Transfer(
        home, wt.load_key(secret_path(label)), read(home / "profile.json")
    )


def import_snapshot(manifest, archive, author, destination):
    """Offline reader for the author's world.json and selected complete ZIP."""
    doc = read(manifest)
    world = identifier(doc["world_id"])
    author = identifier(author, 64)
    # A guest only needs to trust the original author's signed delegation.
    grant = wt.verified(doc["grant"], "publishers", world, {author})
    wt.verified(doc, "full", world, grant["keys"])
    entry = wt.verified(doc["versions"][-1], "version", world, grant["keys"])
    require(
        entry["storage"] == "world"
        and archive.stat().st_size == entry["size"]
        and wt.delta.digest(archive) == entry["sha256"],
        "Выберите ZIP указанной версии.",
    )
    require(
        not destination.exists(),
        "Укажите новую папку. Замена локальной игры запрещена.",
    )
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        path = Path(tmp) / "world"
        wt.delta.unpack_into(archive, path, entry["tree"])
        path.rename(destination)
    return entry["number"]


def main():
    parser = argparse.ArgumentParser(description="F.K.A.E · Передача общего мира")
    cmd = parser.add_subparsers(dest="action", required=True)

    def sub(name):
        p = cmd.add_parser(name)
        p.add_argument("profile", help="Локальное имя профиля (латиница)")
        return p

    setup = sub("identity")
    setup.add_argument("--feed", required=True)
    setup.add_argument("--name", required=True)
    setup.add_argument("--world-id")
    init = sub("create")
    init.add_argument("--main", required=True)
    init.add_argument("--world", type=Path, required=True)
    init.add_argument("--contact", type=Path, action="append", default=[])
    init.add_argument("--number", type=int, default=1)
    accept = sub("join")
    accept.add_argument("--invite", type=Path, required=True)
    accept.add_argument("--author", required=True)
    sub("status")
    sub("new-folder")
    guest = cmd.add_parser("import")
    guest.add_argument("--manifest", type=Path, required=True)
    guest.add_argument("--zip", type=Path, required=True)
    guest.add_argument("--author", required=True)
    guest.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "import":
        print(
            "Установлен мир №",
            import_snapshot(args.manifest, args.zip, args.author, args.out),
        )
        return
    label = args.profile
    if args.action == "new-folder":
        print(new_folder(label))
    elif args.action == "identity":
        path = identity(label, args.feed, args.name, args.world_id)
        print("Файл контакта", path)
        print("ID мира", read(path)["world_id"])
        print("Открытый ключ", read(path)["issuer"])
    elif args.action == "create":
        print(
            "Приглашение",
            create(label, args.main, args.world, args.contact, args.number),
        )
    elif args.action == "join":
        join(label, args.invite, args.author)
        print("Мир подключён.")
    else:
        s = session(label)
        print(json.dumps(s.status(), ensure_ascii=False, indent=2))
        for row in s.rows():
            print(row["number"], row["storage"], row["host"])


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(f"Операция отменена. {exc}") from exc
