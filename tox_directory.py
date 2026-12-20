"""Network loop. Only the worker touches toxcore, signing keys and the inbox."""

import json
import queue
import random
import re
import sqlite3
import threading
import time
import zlib
from pathlib import Path

import invite_pack
import join_compat
import tox_groups
from friend_packs import FriendPacks
from tox_mod_files import ModFiles
from voice_room import VoiceRoom
from tox_native import Node, install, library
from tox_social import (
    ADDRESS,
    HEX,
    Frames,
    Inbox,
    Limit,
    check,
    clean,
    modsync,
    profile,
    tag,
)


def checked_card(body):
    check(set(body) == {"id", "title", "pack", "online", "limit", "version"})
    check(isinstance(body["version"], str) and re.fullmatch(join_compat.GAME_VERSION, body["version"]))
    check(re.fullmatch(HEX, body["id"]))
    clean(body["title"], 48)
    clean(body["pack"], 48)
    check(
        type(body["online"]) is int
        and type(body["limit"]) is int
        and 0 <= body["online"] <= body["limit"] <= 9999
    )
    return dict(body)


class Directory:
    def __init__(self, node, home, ids, clock=time.time):
        self.node = node
        self.home = home
        self.ids = ids
        self.clock = clock
        self.started = clock()
        self.frames = Frames(profile(home), node.name.decode())
        self.voice_output = lambda *args: None
        self.voice = VoiceRoom(self)
        self.inbox = Inbox(home / "social.db", node)
        self.groups = node.groups()
        check(
            set(self.groups.values()) <= set(ids),
            "В профиле есть другие группы. Проверьте groups.json.",
        )
        for g in self.groups:
            node.rename(g)
        self.routes = {}
        self.cards = {}
        self.last = {}
        self.versions = {}
        self.replies = {}
        self.queries = {}
        self.hello_due = {}
        self.limit = Limit()
        self.warn_until = 0
        self.card = None
        self.audience = "public"
        self.invited = set()
        self.host = ""
        self.visible = False
        self.next_scan = {}
        self.next_maintenance = 0
        self.next_save = 0
        self.next_hello = 0
        self.pending = None
        self.changed = 0
        self.pack_pages = None
        self.pack_runtime = join_compat.requirements()
        self.pack_download = None
        self.pack_result = None
        self.mod_files = ModFiles(self)
        self.bundles = FriendPacks(self)
        self.open_groups()
        self.save()

    def save(self):
        path = self.home / "profile.tox"
        temp = path.with_suffix(".tmp")
        temp.write_bytes(self.node.savedata())
        temp.replace(path)
        self.next_save = self.clock() + 60

    def open_groups(self):
        if self.clock() - self.started < 15 or any(
            g in self.groups and self.groups[g] == self.ids[0] for g, _ in self.routes
        ):
            targets = self.ids[:1]
        else:
            targets = self.ids
        for chat in targets:
            if chat not in self.groups.values():
                self.node.enter(bytes.fromhex(chat))
                self.groups[self.node.group] = chat
                self.next_save = 0

    def connected(self, g):
        return self.node.lib.tox_group_is_connected(self.node.instance, g, None)

    def send(self, g, kind, data, p=None, target=""):
        if not self.connected(g):
            return False
        sender = self.node.key(g)
        if not sender:
            return False
        if p is not None:
            current = self.routes.get((g, p))
            if not current or target != current[0] or self.node.key(g, p) != current[1]:
                return False
        raw = self.frames.sign(self.groups[g], sender, kind, data, target)
        return self.node.send_frame(g, raw, p)

    def broadcast(self, kind, data):
        for g in self.groups:
            self.send(g, kind, data)

    def direct(self, key, kind, data):
        for (g, p), (who, _, _) in list(self.routes.items()):
            if who == key and self.send(g, kind, data, p, key):
                return True
        return False

    def scan(self):
        now = self.clock()
        for g in self.groups:
            if now < self.next_scan.get(g, 0):
                continue
            mid = tag()
            if self.send(g, "scan", {"id": mid}):
                self.queries[g] = (mid, now + 10)
                self.next_scan[g] = now + random.randint(85, 95)

    def allowed(self, key):
        return self.audience == "public" or (
            self.inbox.is_friend(key)
            and (self.audience == "friends" or key in self.invited)
        )

    def announce(self, group=None, stop=False):
        data = {"id": self.game} if stop else self.card
        if self.audience == "public":
            kind = "stop" if stop else "card"
            if group is None:
                self.broadcast(kind, data)
            else:
                self.send(group, kind, data)
            return
        for (g, p), (key, _, _) in list(self.routes.items()):
            if (group is None or group == g) and self.allowed(key):
                self.send(g, "withdraw" if stop else "offer", data, p, key)

    def publish(self, card, address, audience=None, pages=None, runtime=None):
        if card is None:
            if self.card:
                self.voice.unpublish()
                game = self.card["id"]
                self.announce(stop=True)
                self.inbox.close_game(game)
            self.card = self.pending = None
            self.invited.clear()
            self.audience = "public"
            self.host = ""
            self.pack_pages = None
            self.mod_files.stop_uploads()
            return
        audience = self.audience if audience is None else audience
        check(audience in ("public", "friends", "invite"))
        check(re.fullmatch(ADDRESS, address), "Не подтверждён адрес e4mc.")
        data = checked_card(card)
        now = self.clock()
        if self.card and self.card["id"] == data["id"]:
            check(address == self.host and audience == self.audience)
            if data == self.card:
                self.pending = None
                return
            if now < self.changed + 15:
                self.pending = data
                return
        elif self.card:
            self.publish(None, "")
        if not self.limit.allow("own", now, 3, 60):
            check(self.card, "Изменять публикацию можно три раза в минуту.")
            self.pending = data
            return
        self.card = data
        self.audience = audience
        self.host = address
        if pages is not None:
            self.pack_pages = pages
            self.pack_runtime = runtime or join_compat.requirements()
        self.changed = now
        self.pending = None
        self.announce()

    def drop(self, g, p):
        self.routes.pop((g, p), None)
        self.replies.pop((g, p), None)
        self.cards.pop((g, p), None)
        for k in list(self.last):
            if k[:2] == (g, p):
                del self.last[k]

    def packet(self, g, p, private, raw):
        now = self.clock()
        peer = self.node.key(g, p)
        if not peer:
            return
        if not self.limit.allow(("peer", peer), now, 30, 10) or not self.limit.allow(
            "all", now, 240, 1
        ):
            self.warn_until = now + 15
            return
        key, name, seq, kind, data = self.frames.read(
            raw, self.groups[g], peer, private, now
        )
        if key in self.inbox.blocked:
            return
        slot = (g, p)
        old = self.routes.get(slot)
        if old and old[:2] != (key, peer):
            if old[1] == peer:
                return
            self.drop(g, p)
        if kind in ("offer", "withdraw"):
            check(self.inbox.is_friend(key))
            kind = "card" if kind == "offer" else "stop"
        channel = "publication" if kind in ("card", "info", "stop") else kind
        nonce = (g, p, channel)
        check(seq > self.last.get(nonce, 0))
        self.last[nonce] = seq
        if kind == "bye":
            self.drop(g, p)
            return
        if not old or old[2] + 30 < now or kind == "hello":
            self.inbox.seen(key, name, int(now))
        self.routes[slot] = (key, peer, now)
        if kind == "scan":
            check(re.fullmatch(HEX, data["id"]))
            if (
                self.card
                and self.allowed(key)
                and self.limit.allow(("scan", key, g), now, 1, 60)
            ):
                self.replies[slot] = (now + random.uniform(0, 2), data["id"], key)
        elif kind in ("card", "info", "stop"):
            game = data["id"]
            check(re.fullmatch(HEX, game))
            if kind == "stop":
                if self.versions.get(key, (0,))[0] <= seq:
                    self.versions[key] = (seq, game, True, now)
                    for route, (who, card, _) in list(self.cards.items()):
                        if who == key and card["id"] == game:
                            self.cards.pop(route)
                    self.inbox.close_game(game, key)
                return
            if kind == "info":
                mid, until = self.queries.get(g, ("", 0))
                check(data.pop("query") == mid and now < until)
            else:
                check(self.limit.allow(("card", key, g), now, 3, 60))
            card = checked_card(data)
            prev = self.versions.get(key)
            if prev:
                check(not (prev[1] == game and prev[2]))
                check(seq >= prev[0] or prev[1] == game)
                if prev[1] != game:
                    self.inbox.close_game(prev[1], key)
                    for route, (who, _, _) in list(self.cards.items()):
                        if who == key:
                            del self.cards[route]
            if not prev or seq >= prev[0]:
                self.versions[key] = (seq, game, False, now)
            self.cards[slot] = (key, card, seq / 1e9)
        elif kind == "event":
            game = self.game if self.allowed(key) else ""
            ack = self.inbox.receive(key, data, int(now), game)
            self.send(g, "ack", ack, p, key)
            self.next_save = 0
        elif kind == "ack":
            self.inbox.ack(key, data, int(now))
            self.next_save = 0
        elif kind == "packAsk":
            self.offer_pack(key, data, g, p)
        elif kind == "packPage":
            self.receive_pack(key, data, now)
        elif kind == "jarAsk":
            self.mod_files.offer(key, data, g, p)
        elif kind == "jarPeer":
            self.mod_files.receive_peer(key, data, now)
        elif kind == "jarReady":
            self.mod_files.ready(key, data)
        elif kind == "bundle":
            self.bundles.receive(key, data, now)
        elif kind == "voice":
            self.voice.receive(key, data, now)
        elif kind == "rtc":
            self.voice.fragment(key, data)

    def offer_pack(self, key, data, group, peer):
        check(set(data) == {"ref", "id", "index"})
        check(re.fullmatch(HEX, data["ref"]) and re.fullmatch(HEX, data["id"]))
        index = data["index"]
        check(self.approved_host(key, data["ref"]))
        pages = self.pack_pages or []
        check(type(index) is int and 0 <= index < max(1, len(pages)))
        reply = dict(data, total=len(pages), page=pages[index] if pages else "")
        if index == 0:
            reply["env"] = self.pack_runtime
        self.send(group, "packPage", reply, peer, key)

    def approved_host(self, key, ref):
        row = self.inbox.event(key, ref, 0)
        return bool(
            self.game and key not in self.inbox.blocked and self.allowed(key)
            and row and row["kind"] == "join" and row["state"] == "accepted"
            and json.loads(row["data"])["game"] == self.game
        )

    def approved_guest(self, key, ref):
        row = self.inbox.event(key, ref, 1)
        if not row or row["kind"] != "join" or row["state"] != "accepted":
            return False
        game = json.loads(row["data"])["game"]
        return any(
            who == key and card["id"] == game and seen + 180 > self.clock()
            for who, card, seen in self.cards.values()
        )

    def request_pack(self, key, ref, token):
        check(re.fullmatch(HEX, token))
        snapshot = self.snapshot()
        event = next(
            (row for row in snapshot["events"] if row["peer"] == key and row["id"] == ref),
            None,
        )
        if not event or not event.get("host"):
            self.pack_download = None
            self.pack_result = {"id": token, "error": "Хост завершил игру или отменил допуск."}
            return
        now = self.clock()
        self.pack_result = None
        self.pack_download = {
            "peer": key, "ref": ref, "id": token, "pages": [], "total": None,
            "version": snapshot["servers"][key]["version"],
            "due": now, "deadline": now + 9,
        }

    def finish_pack(self, **result):
        self.pack_result = dict(id=self.pack_download["id"], **result)
        self.pack_download = None

    def receive_pack(self, key, data, now):
        job = self.pack_download
        if not job or key != job["peer"] or data.get("id") != job["id"]:
            return
        index, total, page = data["index"], data["total"], data["page"]
        check(data["ref"] == job["ref"] and type(index) is int)
        if index != len(job["pages"]):
            return
        check(
            type(total) is int
            and 0 <= total <= invite_pack.MAX_PAGES
            and (job["total"] is None or total == job["total"])
            and isinstance(page, str) and len(page) <= ((invite_pack.PAGE_SIZE + 2) // 3) * 4
        )
        if not total:
            self.finish_pack(error="Хост не опубликовал список модов для этой игры.")
            return
        if index == 0:
            try:
                join_compat.check_host(data.get("env"), job["version"])
                job["env"] = data["env"]
            except ValueError as exc:
                self.finish_pack(error=str(exc))
                return
        job["total"] = total
        job["pages"].append(page)
        if len(job["pages"]) == total:
            try:
                rows = invite_pack.decode_pages(job["pages"])
            except (ValueError, TypeError, zlib.error):
                self.finish_pack(error="Не удалось проверить список модов хоста.")
            else:
                self.finish_pack(mods=rows, env=job["env"])
        else:
            job["deadline"] = now + 9

    def poll_pack(self, now):
        job = self.pack_download
        if not job:
            return
        if now >= job["deadline"]:
            self.finish_pack(error="Хост не ответил на запрос сборки. Обновите F.K.A.E на обоих ПК.")
        elif now >= job["due"]:
            job["due"] = now + 0.45
            self.direct(
                job["peer"], "packAsk",
                {"ref": job["ref"], "id": job["id"], "index": len(job["pages"])},
            )

    @property
    def game(self):
        return self.card["id"] if self.card else ""

    def process(self, event):
        kind, g, *args = event
        if g not in self.groups:
            return
        if kind == "exit":
            self.drop(g, args[0])
        elif kind == "packet":
            try:
                self.packet(g, *args)
            except (
                TypeError,
                KeyError,
                ValueError,
                OverflowError,
                RecursionError,
                AttributeError,
                modsync.InvalidSignature,
            ):
                # Malformed, expired, wrong channel or untrusted signature.
                pass
        elif kind in ("self", "join"):
            self.hello_due.setdefault(g, self.clock() + 0.25)
            self.next_save = 0

    def tick(self):
        self.node.tick()
        now = self.clock()
        while self.node.events:
            self.process(self.node.events.popleft())
        self.mod_files.tick(now)
        for g, due in list(self.hello_due.items()):
            if now >= due:
                self.send(g, "hello", {})
                if self.card:
                    self.announce(g)
                del self.hello_due[g]
        for (g, p), (due, request, key) in list(self.replies.items()):
            if now >= due:
                if self.card and self.allowed(key):
                    self.send(g, "info", dict(self.card, query=request), p, key)
                del self.replies[g, p]
        self.voice.flush(now)
        if now < self.next_maintenance:
            return
        self.next_maintenance = now + 0.5
        self.voice.tick(now)
        self.poll_pack(now)
        self.bundles.tick(now)
        self.open_groups()
        for (g, p), (_, peer, last) in list(self.routes.items()):
            if (
                last + 180 <= now
                or not self.connected(g)
                or self.node.key(g, p) != peer
            ):
                self.drop(g, p)
        self.cards = {
            slot: item for slot, item in self.cards.items() if item[2] + 180 > now
        }
        self.versions = {k: v for k, v in self.versions.items() if v[3] + 210 > now}
        if now >= self.next_hello:
            self.broadcast("hello", {})
            if self.card and self.audience != "public":
                self.announce()
            self.next_hello = now + random.randint(100, 125)
        if self.pending and now >= self.changed + 15:
            self.publish(self.pending, self.host)
        if self.visible:
            self.scan()
        self.inbox.expire(int(now))
        self.inbox.dispatch(int(now), self.direct)
        if now >= self.next_save:
            self.save()

    def snapshot(self):
        now = self.clock()
        people, events = self.inbox.view(int(now))
        active = {r[0] for r in self.routes.values()}
        for k, v in people.items():
            v["online"] = k in active
        cards = {}
        for key, card, last in sorted(self.cards.values(), key=lambda i: i[2]):
            if key in active and key in people and last + 180 > now:
                cards[key] = card
        for item in events:
            if (
                item.get("host")
                and cards.get(item["peer"], {}).get("id") != item["game"]
            ):
                item.pop("host")
        return {
            "people": people,
            "events": events,
            "packResult": self.pack_result,
            "bundles": [o.view() for o in reversed(self.bundles.items.values()) if o.peer in people],
            "servers": cards,
            "game": self.game,
            "key": self.frames.id,
            "network": bool(
                self.node.lib.tox_self_get_connection_status(self.node.instance)
            ),
            "coverage": [
                i + 1
                for i, c in enumerate(self.ids)
                if any(self.groups[g] == c for g, _ in self.routes)
            ],
            "limited": now < self.warn_until,
        }

    def command(self, op, *args):
        if op == "visible":
            self.visible = args[0]
        elif op == "rename":
            name = clean(args[0])
            self.node.name = name.encode()
            for group in self.groups:
                self.node.rename(group)
            self.frames.name = name
            modsync.atomic(self.home / "settings.json", {"name": name})
            self.next_hello = self.next_save = 0
        elif op == "publish":
            self.publish(*args)
        elif op == "publishPack":
            card, host, audience, required, optional, *extra = args
            env = extra[0] if extra else join_compat.requirements()
            runtime = join_compat.check_host(env, card["version"])
            sources = {}
            pages = invite_pack.encode_pages(invite_pack.manifest(required, optional, sources, runtime))
            self.publish(card, host, audience, pages, env)
            if self.game == card["id"]:
                self.mod_files.sources = sources
        elif op == "chat":
            key, text = args
            self.inbox.message(key, "chat", {"text": text})
        elif op == "invite":
            key, game = args
            check(self.card and self.game == game, "Игра уже закончилась.")
            self.inbox.message(
                key, "invite", {"game": game, "title": self.card["title"]}
            )
            self.invited.add(key)
            self.direct(key, "offer", self.card)
        elif op == "request":
            key, game, nick = args
            if game:
                card = self.snapshot()["servers"].get(key, {})
                check(card.get("id") == game, "Сеанс больше не виден.")
                join_compat.check_game(card["version"])
            self.inbox.request(key, game, nick)
        elif op == "decide":
            self.inbox.decide(*args, game=self.game, host=self.host)
        elif op == "packRequest":
            self.request_pack(*args)
        elif op == "modDownload":
            self.mod_files.begin(*args)
        elif op == "bundleOffer":
            self.bundles.offer(*args)
        elif op == "bundleAccept":
            self.bundles.accept(*args)
        elif op == "bundleStop":
            self.bundles.stop(*args)
        elif op == "bundleComplete":
            self.bundles.complete(*args)
        elif op == "voiceJoin":
            self.voice.join(*args)
        elif op == "voiceLeave":
            if self.voice.token == args[0]:
                self.voice.leave()
        elif op == "voiceSignal":
            if self.voice.token == args[0]:
                self.voice.signal(*args[1:])
        elif op == "block":
            self.invited.discard(args[0])
            self.inbox.block(*args)
            for route, info in list(self.routes.items()):
                if info[0] == args[0]:
                    self.drop(*route)
            self.save()
        else:
            raise ValueError("Неизвестная команда Tox.")
        self.next_maintenance = 0

    def close(self):
        try:
            for item in list(self.bundles.items.values()):
                self.bundles.finish(item, "cancelled")
            self.voice.leave()
            self.publish(None, "")
            self.broadcast("bye", {})
            self.node.tick()
            self.save()
        finally:
            self.mod_files.close()
            self.inbox.db.close()


class Worker(threading.Thread):
    def __init__(self, name, home=tox_groups.HOME):
        super().__init__(daemon=True, name="FKAE-Tox")
        self.nickname = clean(name)
        self.home = Path(home)
        self.actions = queue.Queue()
        self.output = queue.SimpleQueue()
        self.stopping = threading.Event()

    def submit(self, *action):
        self.actions.put(action)

    def run(self):
        node = directory = None
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            ids = tox_groups.groups(self.home)
            install()
            if self.stopping.is_set():
                return
            path = self.home / "profile.tox"
            node = Node(
                library(), self.nickname, path.read_bytes() if path.exists() else None
            )
            directory = Directory(node, self.home, ids)
            directory.voice_output = lambda *args: self.output.put(("voice", args))
            modsync.atomic(self.home / "settings.json", {"name": self.nickname})
            retry = refresh = 0
            prev = None
            while not self.stopping.is_set():
                now = time.monotonic()
                if now >= retry and not node.lib.tox_self_get_connection_status(
                    node.instance
                ):
                    node.connect()
                    retry = now + random.uniform(45, 70)
                while not self.actions.empty():
                    try:
                        directory.command(*self.actions.get_nowait())
                    except (ValueError, OSError) as exc:
                        self.output.put(("notice", str(exc)))
                    refresh = 0
                directory.tick()
                if now >= refresh:
                    snapshot = directory.snapshot()
                    if snapshot != prev:
                        self.output.put(("view", snapshot))
                        prev = snapshot
                    refresh = now + 0.5
                self.stopping.wait(0.025)
        except (
            ValueError,
            KeyError,
            TypeError,
            RuntimeError,
            OSError,
            sqlite3.Error,
        ) as e:
            self.output.put(("error", str(e)))
        finally:
            try:
                if directory:
                    directory.close()
            except (ValueError, RuntimeError, OSError, sqlite3.Error) as e:
                self.output.put(("error", str(e)))
            finally:
                if node:
                    node.close()
                self.output.put(("closed", None))
