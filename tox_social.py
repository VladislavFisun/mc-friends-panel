"""Signed FKAE messages, private contact exchange and durable delivery."""

import json
import re
import secrets
import sqlite3
import time
import unicodedata
from collections import defaultdict, deque

from tox_groups import Ed25519PrivateKey, encode, modsync

WEEK = 7 * 86400
HEX = r"[0-9a-f]{32}"
NICK = r"[A-Za-z0-9_]{3,16}"
ADDRESS = r"[a-z0-9][a-z0-9-]{0,62}(?:\.[a-z0-9][a-z0-9-]{0,62})*\.e4mc\.link"


def check(ok, message="Некорректный пакет Tox."):
    if not ok:
        raise ValueError(message)


def clean(text, n=32):
    check(
        isinstance(text, str)
        and 1 <= len(text) <= n
        and text == text.strip()
        and text.isprintable(),
        "Проверьте длину и символы в имени.",
    )
    return text


def normalized(text):
    return unicodedata.normalize("NFKC", text).casefold()


def labels(keys):
    keys = set(keys)
    return {
        k: next(
            k[:n]
            for n in range(8, 65, 4)
            if sum(a.startswith(k[:n]) for a in keys) == 1
        )
        for k in keys
    }


def tag():
    return secrets.token_hex(16)


def profile(home):
    path = home / "identity.key"
    if not path.exists():
        with path.open("xb") as f:
            f.write(Ed25519PrivateKey.generate().private_bytes_raw())
    return Ed25519PrivateKey.from_private_bytes(path.read_bytes())


class Frames:
    def __init__(self, key, name):
        self.key = key
        self.id = key.public_key().public_bytes_raw().hex()
        self.name = clean(name)
        self.counter = 0

    def sign(self, chat, peer, kind, data, target=""):
        self.counter = max(self.counter + 1, time.time_ns())
        fields = [1, chat, peer, self.id, self.name, self.counter, kind, target, data]
        packet = encode([fields, self.key.sign(encode(fields)).hex()])
        check(len(packet) <= 1024, "Сообщение превышает 1 КиБ.")
        return packet

    def read(self, packet, chat, peer, private, now):
        check(0 < len(packet) <= 1024)
        fields, sig = json.loads(packet)
        v, group, sender, key, name, seq, kind, target, body = fields
        check(v == 1 and group == chat and sender == peer and peer and key != self.id)
        check(
            type(seq) is int
            and now - 180 < seq / 1e9 < now + 30
            and re.fullmatch("[0-9a-f]{64}", key)
        )
        check(
            (
                kind in ("hello", "scan", "card", "stop", "bye")
                and not private
                and target == ""
            )
            or (
                kind in ("info", "event", "ack", "offer", "withdraw", "packAsk", "packPage",
                         "jarAsk", "jarPeer", "jarReady", "voice", "rtc", "bundle")
                and private
                and target == self.id
            )
        )
        clean(name)
        check(isinstance(body, dict))
        modsync.Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
            bytes.fromhex(sig), encode(fields)
        )
        return key, name, seq, kind, body


class Limit:
    def __init__(self):
        self.buckets = defaultdict(deque)

    def allow(self, key, now, count, period):
        if len(self.buckets) > 4096:
            self.buckets = defaultdict(
                deque,
                {k: v for k, v in self.buckets.items() if v and v[-1] > now - 600},
            )
            if len(self.buckets) > 4096:
                return False
        times = self.buckets[key]
        while times and times[0] <= now - period:
            times.popleft()
        if len(times) >= count:
            return False
        times.append(now)
        return True


def tox_address(address):
    check(re.fullmatch(r"[a-f0-9]{76}", address))
    raw = bytes.fromhex(address)
    checksum = bytearray(2)
    for i, b in enumerate(raw[:36]):
        checksum[i % 2] ^= b
    check(checksum == raw[36:] and any(raw[:32]))
    return address


class Inbox:
    """All SQL and network calls run on the Tox worker, never on the Qt thread."""

    def __init__(self, path, node):
        self.node = node
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS person(
          key TEXT PRIMARY KEY, name TEXT, seen INTEGER, address TEXT, blocked INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS event(
          peer TEXT, id TEXT, sent INTEGER, kind TEXT, data TEXT, expiry INTEGER,
          state TEXT, tries INTEGER DEFAULT 0, retry INTEGER DEFAULT 0, created INTEGER,
          PRIMARY KEY(peer,id,sent));
        """)
        self.blocked = {
            r[0] for r in self.db.execute("SELECT key FROM person WHERE blocked")
        }
        self.limit = Limit()
        self.address = node.bytes(node.lib.tox_self_get_address, 38).hex()
        with self.db:
            # A local game is never silently republished after a restart.
            self.db.execute(
                "UPDATE event SET state='closed' WHERE kind='join' AND sent=0 AND state='pending'"
            )
            self.db.execute(
                "UPDATE event SET state='closed' WHERE kind='reply' AND sent=1 AND json_extract(data,'$.game') IS NOT NULL"
            )
            self.db.execute("UPDATE event SET retry=0 WHERE sent=1 AND state='queue'")
            self.db.execute(
                "UPDATE event SET state='closed' WHERE sent=1 AND kind='invite' AND state='queue'"
            )
        self.expire(int(time.time()))

    def expire(self, now):
        with self.db:
            self.db.execute("DELETE FROM event WHERE expiry<?", (now - 86400,))
            self.db.execute(
                "UPDATE event SET state='expired' WHERE expiry<=? AND state IN ('queue','pending','delivered')",
                (now,),
            )
            self.db.execute(
                "DELETE FROM person WHERE seen<? AND address IS NULL AND blocked=0 AND key NOT IN (SELECT peer FROM event)",
                (now - WEEK,),
            )

    def seen(self, key, name, now):
        with self.db:
            self.db.execute(
                """INSERT INTO person(key,name,seen) VALUES(?,?,?)
                ON CONFLICT(key) DO UPDATE SET name=excluded.name,seen=excluded.seen""",
                (key, name, now),
            )

    def person(self, key):
        row = self.db.execute("SELECT * FROM person WHERE key=?", (key,)).fetchone()
        check(row and not row["blocked"], "Профиль недоступен.")
        return row

    def block(self, key):
        row = self.person(key)
        if row["address"]:
            self.node.friend(row["address"], False)
        with self.db:
            self.db.execute(
                "UPDATE person SET blocked=1,address=NULL WHERE key=?", (key,)
            )
            self.db.execute("DELETE FROM event WHERE peer=?", (key,))
        self.blocked.add(key)

    def contact(self, key, address):
        address = tox_address(address)
        old = self.person(key)["address"]
        check(not old or old == address, "Личный Tox ID изменился.")
        check(address[:64] != self.address[:64])
        self.node.friend(address)
        self.db.execute("UPDATE person SET address=? WHERE key=?", (address, key))

    def event(self, key, mid, sent):
        return self.db.execute(
            "SELECT * FROM event WHERE peer=? AND id=? AND sent=?", (key, mid, sent)
        ).fetchone()

    def state(self, key, mid, sent, state):
        self.db.execute(
            "UPDATE event SET state=? WHERE peer=? AND id=? AND sent=?",
            (state, key, mid, sent),
        )

    def store(self, key, mid, sent, kind, data, expiry, state, now):
        count = self.db.execute(
            "SELECT count(*) FROM event WHERE sent=? AND state IN ('pending','queue','delivered') AND NOT (kind IN ('chat','invite') AND state='delivered')",
            (sent,),
        ).fetchone()[0]
        check(count < 500, "Очередь заявок заполнена.")
        self.db.execute(
            "INSERT INTO event(peer,id,sent,kind,data,expiry,state,created) VALUES(?,?,?,?,?,?,?,?)",
            (key, mid, sent, kind, json.dumps(data), expiry, state, now),
        )

    def is_friend(self, key):
        return bool(
            self.db.execute(
                "SELECT 1 FROM person WHERE key=? AND address IS NOT NULL AND blocked=0",
                (key,),
            ).fetchone()
        )

    def validate_private(self, key, kind, data, now, expiry):
        check(self.is_friend(key), "Личные сообщения доступны только друзьям.")
        if kind == "chat":
            check(set(data) == {"text"})
            text = clean(data["text"], 240)
            check(len(encode(text)) <= 320, "Сократите сообщение до 320 байт.")
        else:
            check(kind == "invite" and set(data) == {"game", "title"})
            check(re.fullmatch(HEX, data["game"]) and expiry <= now + 150)
            clean(data["title"], 48)

    def message(self, key, kind, data):
        now = int(time.time())
        expiry = now + (120 if kind == "invite" else WEEK)
        self.validate_private(key, kind, data, now, expiry)
        check(self.limit.allow(("send", key), now, 12, 10), "Слишком много сообщений.")
        with self.db:
            self.store(key, tag(), 1, kind, data, expiry, "queue", now)

    def request(self, key, game="", nick=""):
        person = self.person(key)
        now = int(time.time())
        kind = "join" if game else "friend"
        if game:
            check(
                re.fullmatch(HEX, game) and re.fullmatch(NICK, nick),
                "Игровой ник содержит 3–16 латинских букв, цифр или знаков _.",
            )
        else:
            check(not person["address"], "Вы уже друзья.")
        check(
            not self.db.execute(
                "SELECT id FROM event WHERE peer=? AND kind=? AND sent AND state IN ('queue','delivered')",
                (key, kind),
            ).fetchone(),
            "Заявка уже отправлена.",
        )
        check(
            self.limit.allow(("out", key), now, 3, 600),
            "Подождите перед новой заявкой.",
        )
        with self.db:
            self.store(
                key,
                tag(),
                1,
                kind,
                {"game": game, "nick": nick} if game else {},
                now + (120 if game else WEEK),
                "queue",
                now,
            )

    def decide(self, key, mid, yes, game="", host=""):
        now = int(time.time())
        row = self.event(key, mid, 0)
        check(
            row and row["state"] == "pending" and row["expiry"] > now,
            "Заявка уже закрыта.",
        )
        data = {"ref": mid, "yes": yes}
        if row["kind"] == "join":
            check(
                game and game == json.loads(row["data"])["game"],
                "Игра уже закончилась.",
            )
            data["game"] = game
            if yes:
                check(re.fullmatch(ADDRESS, host))
                data["host"] = host
        elif yes:
            data["address"] = self.address
        with self.db:
            self.store(key, tag(), 1, "reply", data, row["expiry"], "queue", now)
            self.state(key, mid, 0, "accepted" if yes else "denied")

    def receive(self, key, body, now, game):
        mid, kind, data, expiry = body["id"], body["kind"], body["data"], body["until"]
        check(
            re.fullmatch(HEX, mid)
            and isinstance(data, dict)
            and type(expiry) is int
            and now < expiry <= now + WEEK + 30
        )
        ack = {"id": mid}
        old = self.event(key, mid, 0)
        if old:
            check(old["kind"] == kind and json.loads(old["data"]) == data)
            if kind == "reply" and "address" in data:
                ack["address"] = self.address
            return ack
        with self.db:
            if kind in ("chat", "invite"):
                self.validate_private(key, kind, data, now, expiry)
                check(self.limit.allow(("message", key), now, 20, 10))
                state = "received"
            elif kind in ("friend", "join"):
                if kind == "join":
                    check(
                        game
                        and data["game"] == game
                        and re.fullmatch(NICK, data["nick"])
                        and expiry <= now + 150
                    )
                    check(set(data) == {"game", "nick"})
                else:
                    check(not data)
                check(self.limit.allow(("in", key), now, 3, 600))
                state = "pending"
            else:
                check(kind == "reply" and type(data["yes"]) is bool)
                ref = data["ref"]
                check(re.fullmatch(HEX, ref))
                sent = self.event(key, ref, 1)
                check(
                    sent
                    and sent["state"] in ("queue", "delivered")
                    and sent["kind"] in ("friend", "join")
                    and expiry == sent["expiry"]
                )
                yes = data["yes"]
                allowed = {"ref", "yes"}
                if sent["kind"] == "join":
                    check(data["game"] == json.loads(sent["data"])["game"])
                    allowed.add("game")
                    if yes:
                        check(
                            re.fullmatch(ADDRESS, data["host"])
                            and len(data["host"]) <= 253
                        )
                        allowed.add("host")
                elif yes:
                    allowed.add("address")
                check(set(data) == allowed)
                if "address" in data:
                    self.contact(key, data["address"])
                    ack["address"] = self.address
                self.state(key, ref, 1, "accepted" if yes else "denied")
                state = "received"
            self.store(key, mid, 0, kind, data, expiry, state, now)
        return ack

    def ack(self, key, body, now):
        mid = body["id"]
        check(re.fullmatch(HEX, mid))
        item = self.event(key, mid, 1)
        if item and item["state"] == "queue" and item["expiry"] > now:
            with self.db:
                if item["kind"] == "reply" and "address" in json.loads(item["data"]):
                    self.contact(key, body["address"])
                self.state(
                    key, mid, 1, "done" if item["kind"] == "reply" else "delivered"
                )

    def dispatch(self, now, send):
        for row in self.db.execute(
            "SELECT * FROM event WHERE sent AND state='queue' AND retry<=? AND expiry>?",
            (now, now),
        ).fetchall():
            body = {
                "id": row["id"],
                "kind": row["kind"],
                "data": json.loads(row["data"]),
                "until": row["expiry"],
            }
            if send(row["peer"], "event", body):
                delay = (10, 30, 120, 300)[min(3, row["tries"])]
                with self.db:
                    self.db.execute(
                        "UPDATE event SET tries=tries+1,retry=? WHERE peer=? AND id=? AND sent",
                        (now + delay, row["peer"], row["id"]),
                    )

    def close_game(self, game, peer=None):
        with self.db:
            self.db.execute(
                """UPDATE event SET state='closed' WHERE json_extract(data,'$.game')=?
                AND (? IS NULL OR peer=?) AND state IN ('pending','queue','delivered','accepted','received')""",
                (game, peer, peer),
            )

    def view(self, now):
        people = {
            r["key"]: {
                "name": r["name"],
                "seen": r["seen"],
                "friend": bool(r["address"]),
            }
            for r in self.db.execute(
                "SELECT * FROM person WHERE NOT blocked AND (address IS NOT NULL OR seen>=?)",
                (now - WEEK,),
            )
        }
        events = []
        for r in self.db.execute(
            """SELECT * FROM event WHERE kind IN ('friend','join')
               OR (kind='invite' AND expiry>?)
               OR rowid IN (SELECT rowid FROM event WHERE kind='chat' ORDER BY rowid DESC LIMIT 500)
               ORDER BY created DESC, rowid DESC""",
            (now,),
        ):
            if r["peer"] not in people:
                continue
            data = json.loads(r["data"])
            row = {k: r[k] for k in ("peer", "id", "kind", "sent", "state", "created")}
            if (
                r["sent"]
                and r["kind"] == "join"
                and r["state"] == "accepted"
            ):
                reply = self.db.execute(
                    "SELECT data FROM event WHERE peer=? AND NOT sent AND kind='reply' AND json_extract(data,'$.ref')=?",
                    (r["peer"], r["id"]),
                ).fetchone()
                if reply:
                    row["host"] = json.loads(reply[0]).get("host")
            events.append(dict(row, **data))
        return people, events
