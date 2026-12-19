"""Network loop. Only the worker touches toxcore, signing keys and the inbox."""

import queue
import random
import re
import sqlite3
import threading
import time
from pathlib import Path

import tox_groups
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
    check(body["version"] == "1.20.1" and re.fullmatch(HEX, body["id"]))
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

    def publish(self, card, address, audience=None):
        if card is None:
            if self.card:
                game = self.card["id"]
                self.announce(stop=True)
                self.inbox.close_game(game)
            self.card = self.pending = None
            self.invited.clear()
            self.audience = "public"
            self.host = ""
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
        if now < self.next_maintenance:
            return
        self.next_maintenance = now + 0.5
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
                check(
                    self.snapshot()["servers"].get(key, {}).get("id") == game,
                    "Сеанс больше не виден.",
                )
            self.inbox.request(key, game, nick)
        elif op == "decide":
            self.inbox.decide(*args, game=self.game, host=self.host)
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
            self.publish(None, "")
            self.broadcast("bye", {})
            self.node.tick()
            self.save()
        finally:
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
