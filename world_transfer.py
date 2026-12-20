"""Signed handoff between independent Drive accounts. No Git or shared signing key."""

import json
import re
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

import cloud_sync as sync
import modsync
import mc_runtime as mc
import tl_profile
import world_delta as delta
import world_pack
from transfer_store import open_folder

# modsync adds the project's private Windows dependencies to sys.path.
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # isort: skip

SCHEMA = 1
SHARED = sync.DATA / "shared"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def public(key):
    return key.public_key().public_bytes_raw().hex()


def identifier(text, length=32):
    require(
        isinstance(text, str)
        and len(text) == length
        and re.fullmatch("[0-9a-f]+", text),
        "Неверный ID или хеш передачи.",
    )
    return text


def sign(key, kind, world, **data):
    body = dict(data, schema=SCHEMA, kind=kind, world_id=world, issuer=public(key))
    return dict(body, signature=key.sign(delta.canonical(body)).hex())


def verified(doc, kind, world, allowed):
    try:
        body = doc.copy()
        sig = bytes.fromhex(body.pop("signature"))
        actor = identifier(body["issuer"], 64)
        require(actor in allowed, "Неизвестный издатель.")
        modsync.Ed25519PublicKey.from_public_bytes(bytes.fromhex(actor)).verify(
            sig, delta.canonical(body)
        )
        require(
            body["schema"] == SCHEMA
            and body["kind"] == kind
            and body["world_id"] == world,
            "Другой мир или формат.",
        )
    except (
        KeyError,
        AttributeError,
        TypeError,
        modsync.InvalidSignature,
        ValueError,
    ) as exc:
        raise ValueError(f"Не подтверждена подпись или структура {kind}.") from exc
    return doc


def load_key(path, *, create=False):
    if create and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            out.write(Ed25519PrivateKey.generate().private_bytes_raw())
    return Ed25519PrivateKey.from_private_bytes(path.read_bytes())


def check_member(name):
    require(
        isinstance(name, str) and re.fullmatch("[A-Za-z0-9_-]{2,24}", name),
        "Имя хоста должно содержать 2–24 латинские буквы, цифры, дефис или подчёркивание.",
    )


def file_name(entry):
    return entry["storage"] + "-" + identifier(entry["id"]) + ".zip"


def checked_upload(folder, path):
    folder.put(path.name, path, create=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        check = Path(tmp) / path.name
        folder.get(path.name, check, path.stat().st_size)
        require(
            delta.digest(check) == delta.digest(path),
            "Не прошла контрольная загрузка архива.",
        )


def version(key, world, parent, sid, archive, result, storage):
    return sign(
        key,
        "version",
        world,
        id=sid,
        parent=parent["id"] if parent else None,
        number=parent["number"] + 1 if parent else 1,
        storage=storage,
        at=datetime.now(UTC).isoformat(),
        tree=result,
        sha256=delta.digest(archive),
        size=archive.stat().st_size,
    )


def register_feed(folder, world, key):
    folder.write(
        "feed.json",
        sign(key, "feed", world, revision=0, active=None, versions=[]),
        create=True,
    )


def initialize(profile, key, src, members, *, mods=None, number=1, storage=open_folder):
    """Create only in fresh folders. The input is a stopped server's world directory."""
    world = identifier(profile["world_id"])
    author = public(key)
    require(
        profile["author"] == author and members[author]["feed"] == profile["registry"],
        "Только автор может создать мир.",
    )
    require(type(number) is int and number >= 1, "Некорректный номер мира.")
    require(
        len({m["feed"] for m in members.values()} | {profile["main"]})
        == len(members) + 1,
        "Нужны разные папки для снимков и каждого журнала.",
    )
    for actor, member in members.items():
        check_member(member["name"])
        feed = verified(
            storage(member["feed"]).read("feed.json"), "feed", world, {actor}
        )
        require(
            not feed["versions"] and feed["active"] is None, "Журнал уже используется."
        )
    main = storage(profile["main"])
    registry = storage(profile["registry"])
    roster = sign(
        key,
        "hosts",
        world,
        members=members,
        main=profile["main"],
        revision=1,
        mods=mods,
        runtime=mc.server(src.parent).wire(),
        artifacts={name: modsync.sha(modsync.plain(src.parent / "mods" / modsync.filename(name)))
                   for name in mods or {}},
    )
    registry.write("hosts.json", roster, create=True)
    index = delta.index_world(src)
    sid = world  # stable for retries of the initial publication
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / f"world-{sid}.zip"
        delta.pack(src, archive, index)
        entry = version(
            key,
            world,
            {"number": number - 1, "id": None},
            sid,
            archive,
            delta.tree_hash(index),
            "world",
        )
        checked_upload(main, archive)
    grant = sign(key, "publishers", world, keys=sorted(members))
    try:
        main.write(
            "world.json",
            sign(key, "full", world, versions=[entry], revision=1, grant=grant),
            create=True,
        )
    except FileExistsError:
        # A retry after an interrupted setup can have a different timestamp.
        existing = verified(main.read("world.json"), "full", world, {author})
        require(
            existing["grant"] == grant and len(existing["versions"]) == 1,
            "Эта папка уже используется.",
        )
        initial = verified(existing["versions"][0], "version", world, {author})
        require(
            all(
                initial[k] == entry[k]
                for k in ("id", "number", "tree", "sha256", "size")
            ),
            "В папке уже есть другое сохранение.",
        )


class Transfer:
    """One local host and one world. The UI serializes operations with its worker lock."""

    def __init__(self, node, key, profile, storage=open_folder):
        self.node = Path(node)
        self.server = self.node / "server"
        self.ticket = self.node / "ticket.json"
        self.base = self.node / "baseline.json"
        self.saves = self.node / "snapshots"
        self.saves.mkdir(parents=True, exist_ok=True)
        self.installed = None
        self.key = key
        self.actor = public(key)
        self.world = identifier(profile["world_id"])
        self.author = identifier(profile["author"], 64)
        self.main = storage(profile["main"])
        self.registry = storage(profile["registry"])
        self.profile = profile
        self.storage = storage
        self.marks = self.node / "confirmed.json"

    def _read(self):
        roster = verified(
            self.registry.read("hosts.json"), "hosts", self.world, {self.author}
        )
        self.members = roster["members"]
        require(
            self.actor in self.members and self.author in self.members,
            "Нет роли сохоста.",
        )
        require(
            roster["main"] == self.profile["main"]
            and self.members[self.actor]["feed"] == self.profile["feed"]
            and self.members[self.author]["feed"] == self.profile["registry"],
            "Изменилась привязка папки передачи.",
        )
        self.mods = roster["mods"]
        self.runtime = mc.Runtime.parse(roster.get("runtime", mc.DEFAULT))
        self.artifacts = roster.get("artifacts", {})
        self.full = verified(
            self.main.read("world.json"), "full", self.world, self.members
        )
        grant = verified(self.full["grant"], "publishers", self.world, {self.author})
        require(grant["keys"] == sorted(self.members), "Список издателей изменился.")
        self.feeds, self.folders = {}, {}
        marks = json.loads(self.marks.read_bytes()) if self.marks.exists() else {}
        observed = {}

        def check_revision(name, doc):
            old = marks.get(name)
            mark = [doc["revision"], doc["signature"]]
            require(
                not old or mark == old or mark[0] > old[0],
                "Откат или конфликт журнала: " + name,
            )
            observed[name] = mark

        check_revision("hosts", roster)
        check_revision("world", self.full)
        for actor, member in self.members.items():
            check_member(member["name"])
            require(
                member["feed"].startswith("drive:")
                == self.profile["main"].startswith("drive:"),
                "Нельзя читать локальные пути из профиля Drive.",
            )
            folder = self.storage(member["feed"])
            try:
                feed = verified(folder.read("feed.json"), "feed", self.world, {actor})
                check_revision(actor, feed)
            except (OSError, ValueError, RuntimeError) as exc:
                raise RuntimeError(
                    f"Не удалось подтвердить журнал {member['name']}: {exc}"
                ) from exc
            self.feeds[actor] = feed
            self.folders[actor] = folder
        self.entries = {}

        def add(entry, allowed):
            verified(entry, "version", self.world, allowed)
            sid = identifier(entry["id"])
            identifier(entry["sha256"], 64)
            identifier(entry["tree"], 64)
            require(
                entry["storage"] in {"world", "patch"}
                and 0 < entry["size"] <= delta.MAX_BYTES + 64 * 1024**2
                and entry["number"] >= 1,
                "Неверное описание сохранения.",
            )
            require(
                self.entries.setdefault(sid, entry) == entry,
                "Два разных результата одного сеанса.",
            )

        for entry in self.full["versions"]:
            require(
                entry["storage"] == "world",
                "В основном списке должен быть полный снимок.",
            )
            add(entry, self.members)
        for actor, feed in self.feeds.items():
            for entry in feed["versions"]:
                add(entry, {actor})
        # The pointer alone cannot decide between concurrent descendants.
        tips = set(self.entries)
        for entry in self.entries.values():
            parent = entry["parent"]
            if parent is None:
                require(
                    entry == self.full["versions"][0]
                    and entry["issuer"] == self.author,
                    "Неподтверждённое начало истории.",
                )
            else:
                require(
                    parent in self.entries
                    and self.entries[parent]["number"] + 1 == entry["number"],
                    "В истории пропущена версия.",
                )
                tips.discard(parent)
        require(
            len(tips) == 1,
            "Конфликт версий. Сохраните обе ветки и согласуйте выбор с автором.",
        )
        self.head = self.entries[tips.pop()]
        self.chain = [self.head]
        while self.chain[-1]["storage"] == "patch":
            self.chain.append(self.entries[self.chain[-1]["parent"]])
        self.chain.reverse()
        require(
            self.chain[0] == self.full["versions"][-1],
            "Проверьте указатель полного снимка.",
        )
        self.active = {a: f["active"] for a, f in self.feeds.items() if f["active"]}
        modsync.atomic(self.marks, observed)

    def _local(self):
        return json.loads(self.ticket.read_bytes()) if self.ticket.exists() else None

    def _state(self):
        owner = None
        if self.active:
            actor = self.actor if self.actor in self.active else next(iter(self.active))
            owner = {
                "id": self.active[actor]["id"],
                "name": self.members[actor]["name"],
            }
        return {
            "version": self.head["number"],
            "full_version": self.chain[0]["number"],
            "snapshot": file_name(self.head),
            "owner": owner,
            "address": None,
            "sha256": self.head["sha256"],
            "mods": self.mods,
            "runtime": self.runtime.wire(),
            "by": self.members[self.head["issuer"]]["name"],
            "mode": self.head["storage"],
            "at": self.head["at"],
        }

    def status(self):
        self._read()
        ticket = self._local()
        if ticket:
            sid = ticket["id"]
            if self.feeds[self.actor]["active"] is None:
                if any(
                    v["id"] == sid for v in self.feeds[self.actor]["versions"]
                ) or ticket["stage"] in ("loading", "releasing"):
                    self.ticket.unlink()
                else:
                    raise RuntimeError(
                        "Журнал сеанса изменился. Локальный мир сохранён."
                    )
            else:
                require(
                    self.active[self.actor]["id"] == sid,
                    "Чужой сеанс в личном журнале.",
                )
        return self._state()

    def owned(self, state):
        ticket = self._local()
        return bool(ticket and ticket["id"] == (state["owner"] or {}).get("id"))

    def rows(self):
        return [
            {
                "name": file_name(e),
                "id": "",
                "number": e["number"],
                "size": e["size"],
                "date": e["at"],
                "host": self.members[e["issuer"]]["name"],
                "storage": e["storage"],
                "duplicate": False,
                "current": e == self.head,
            }
            for e in sorted(self.entries.values(), key=lambda e: -e["number"])
        ]

    def _update_feed(self, active, entry=None):
        folder = self.folders[self.actor]
        old = self.feeds[self.actor]
        require(folder.read("feed.json") == old, "Личный журнал успел измениться.")
        updated = sign(
            self.key,
            "feed",
            self.world,
            revision=old["revision"] + 1,
            active=active,
            versions=old["versions"] + ([entry] if entry else []),
        )
        folder.write("feed.json", updated)
        self.feeds[self.actor] = updated

    def _materialize(self, staging):
        for entry in self.chain:
            folder = (
                self.main
                if entry["storage"] == "world"
                else self.folders[entry["issuer"]]
            )
            archive = staging.parent / file_name(entry)
            folder.get(archive.name, archive, entry["size"])
            require(
                archive.stat().st_size == entry["size"]
                and delta.digest(archive) == entry["sha256"],
                f"Контрольная сумма версии №{entry['number']} не совпала.",
            )
            result = delta.unpack_into(
                archive, staging, entry["tree"], patch=entry["storage"] == "patch"
            )
            archive.unlink()
        return result

    def _client(self, stage, game_root):
        client = stage / "client"
        require(self.runtime == mc.DEFAULT,
                f"Для {self.runtime.label} выберите установленную сборку в лаунчере. "
                "Снимите флажок установки в TLauncher для запуска сервера.")
        if self.mods and set(self.mods) - {sync.files.RELAY}:
            raise ValueError(
                "Для изменённой сборки установите клиент отдельно и снимите флажок TLauncher."
            )
        world_pack.defaults(game_root, client)
        return client

    def copy_latest(self, game_root):
        self._read()
        with tempfile.TemporaryDirectory(dir=self.node) as tmp:
            stage = Path(tmp)
            self._materialize(stage / "world")
            self.installed = tl_profile.install(
                game_root,
                self._client(stage, game_root),
                stage / "world",
                self.head["number"],
            )
        return self._state()

    def take(self, name, archive=None, game_root=None, *, prepare=False):
        require(not archive, "Для общего мира доступно только последнее состояние.")
        state = self.status()
        require(
            not self.ticket.exists() and not state["owner"],
            "Мир занят или осталась локальная передача.",
        )
        if game_root is not None and self.runtime != mc.DEFAULT:
            raise ValueError(f"Для {self.runtime.label} подготовьте клиент отдельно и отключите установку в TLauncher.")
        if prepare:
            sync.prepare(self.node, initial_nick=None, runtime=self.runtime,
                         required=self.mods, hashes=self.artifacts)
        self.runtime.match(mc.server(self.server))
        require(
            self.mods is None or sync.mods(self.server) == self.mods,
            "Состав серверных модов не совпадает. Установите согласованную сборку.",
        )
        sid = uuid.uuid4().hex
        session = {"id": sid, "parent": self.head["id"], "stage": "loading"}
        with tempfile.TemporaryDirectory(dir=self.node) as tmp:
            stage = Path(tmp)
            before = self._materialize(stage / "world")
            session["runtime"] = self.runtime.wire()
            modsync.atomic(self.base, before)
            modsync.atomic(self.ticket, session)
            self._update_feed({"id": sid, "parent": session["parent"]})
            try:
                self._read()
                self._check_active(session)
                require(session["runtime"] == self.runtime.wire(), "Автор изменил сборку. Повторите вход.")
                if game_root is not None:
                    self.installed = tl_profile.install(
                        game_root, self._client(stage, game_root)
                    )
                sync.Session.replace_server(self, stage, ["world"], self.mods)
                modsync.atomic(self.ticket, {**session, "stage": "ready"})
            except Exception:
                self.release()
                raise
        return self._state()

    def _check_active(self, ticket):
        require(
            self.active.get(self.actor)
            == {"id": ticket["id"], "parent": ticket["parent"]},
            "Личный сеанс не подтверждён.",
        )
        require(
            len(self.active) == 1 and self.head["id"] == ticket["parent"],
            "Конфликт сеансов. Локальная копия сохранена.",
        )

    def announce(self, address):
        # Game addresses must not leak into public Drive metadata.
        return None

    def release(self):
        ticket = self._local()
        require(ticket, "Нет локального сеанса.")
        self._read()
        require(
            self.active.get(self.actor, {}).get("id") == ticket["id"],
            "Это не ваш сеанс.",
        )
        require(
            ticket["id"] not in self.entries,
            "Версия уже загружена. Повторите отправку для подтверждения.",
        )
        modsync.atomic(self.ticket, {**ticket, "stage": "releasing"})
        self._update_feed(None)
        self.ticket.unlink()
        return self.status()

    def _archive(self, ticket, result, baseline, storage):
        archive = self.saves / (storage + "-" + ticket["id"] + ".zip")
        if not archive.exists():
            with tempfile.TemporaryDirectory(dir=self.node) as tmp:
                temp = Path(tmp) / archive.name
                delta.pack(
                    self.server / "world",
                    temp,
                    result,
                    baseline if storage == "patch" else None,
                )
                temp.rename(archive)
        archive_hash = delta.digest(archive)
        if storage in ticket:
            require(
                ticket[storage] == archive_hash,
                "Архив повреждён после попытки отправки.",
            )
        else:
            ticket[storage] = archive_hash
            modsync.atomic(self.ticket, ticket)
        return archive

    def _commit(self, ticket, archive, storage):
        folder = self.main if storage == "world" else self.folders[self.actor]
        entry = version(
            self.key,
            self.world,
            self.head,
            ticket["id"],
            archive,
            ticket["tree"],
            storage,
        )
        checked_upload(folder, archive)
        self._read()
        self._check_active(ticket)
        if storage == "world":
            require(
                self.main.read("world.json") == self.full,
                "Список версий уже изменился.",
            )
            manifest = sign(
                self.key,
                "full",
                self.world,
                revision=self.full["revision"] + 1,
                grant=self.full["grant"],
                versions=[*self.full["versions"], entry],
            )
            self.main.write("world.json", manifest)
        return entry

    def publish(self):
        ticket = self._local()
        require(
            ticket and ticket["stage"] == "ready",
            "Нет подготовленного мира для передачи.",
        )
        mc.Runtime.parse(ticket.get("runtime", mc.DEFAULT)).match(mc.server(self.server))
        # Preserve a stopped game even if the first remote read is offline.
        baseline = json.loads(self.base.read_bytes())
        result = delta.index_world(self.server / "world")
        tree = delta.tree_hash(result)
        require(
            ticket.get("tree", tree) == tree,
            "Мир изменился после попытки отправки. Локальные файлы сохранены.",
        )
        full = None
        if result != baseline:
            ticket["tree"] = tree
            modsync.atomic(self.ticket, ticket)
            full = self._archive(ticket, result, baseline, "world")
        self._read()
        sid = ticket["id"]
        # A previous attempt may have completed one or both remote writes.
        if sid in self.entries:
            entry = self.entries[sid]
            require(
                entry["issuer"] == self.actor
                and entry["tree"] == ticket.get("tree")
                and entry["parent"] == ticket["parent"],
                "Несовпадение результата сеанса.",
            )
            if not self.feeds[self.actor]["active"]:
                return self.status()
        else:
            self._check_active(ticket)
            require(self.runtime.wire() == ticket.get("runtime", mc.DEFAULT.wire()),
                    "Автор изменил сборку во время сеанса. Локальные файлы сохранены.")
            require(
                self.mods is None or sync.mods(self.server) == self.mods,
                "Состав серверных модов изменился.",
            )
            require(
                delta.tree_hash(baseline) == self.head["tree"],
                "Повреждён исходный список файлов.",
            )
            if full is None:
                return dict(self.release(), mode="unchanged")
            try:
                entry = self._commit(ticket, full, "world")
            except PermissionError:
                # A denial is different from an ambiguous network error.
                self._read()
                if sid in self.entries:
                    return self.publish()
                self._check_active(ticket)
                patch = self._archive(ticket, result, baseline, "patch")
                entry = self._commit(ticket, patch, "patch")
        require(
            self.active.get(self.actor, {}).get("id") == sid, "Личный журнал изменился."
        )
        self._update_feed(None, entry)
        self._read()
        require(
            self.head["id"] == sid and not self.feeds[self.actor]["active"],
            "Журнал не подтвердил передачу. Обновите статус.",
        )
        self.ticket.unlink()
        return self._state()
