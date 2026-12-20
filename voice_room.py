"""Transient room membership and private WebRTC signalling on the Tox worker."""

import base64
import json
import re
import zlib

from tox_social import HEX, check, tag

PAGE_BYTES = 240  # Six 32-byte keys with 8-byte tokens fit in one signed packet.
LEASE = 22
PART = 300  # ASCII after compression/base64, within a signed 1 KiB frame.
MAX_PARTS = 20
MAX_SDP = 32768
TOKEN = r"[0-9a-f]{16}"


def pages(sdp):
    check(isinstance(sdp, str) and sdp.startswith("v=0") and len(sdp) <= MAX_SDP)
    encoded = base64.b64encode(zlib.compress(sdp.encode())).decode()
    check(len(encoded) <= MAX_PARTS * PART, "Слишком много сетевых адресов для звонка.")
    return [encoded[i : i + PART] for i in range(0, len(encoded), PART)]


def unpack(parts):
    decoder = zlib.decompressobj()
    raw = decoder.decompress(
        base64.b64decode("".join(parts), validate=True), MAX_SDP + 1
    )
    check(decoder.eof and not decoder.unused_data and len(raw) <= MAX_SDP)
    check(raw.startswith(b"v=0"))
    return raw.decode()


class VoiceRoom:
    """A publisher coordinates membership even when the host isn't listening."""

    def __init__(self, directory):
        self.d = directory
        self.me = directory.frames.id
        self.hosted = {}  # key -> (call token, accepted join id, valid until)
        self.next_list = 0
        self.revision = ""
        self.roster_pages = []
        self.page_index = 0
        self.acknowledged = set()
        self.received = ""
        self.partial = {}
        self.pending_revision = ""
        self.token = ""
        self.members = {}
        self.incoming = {}
        self.outgoing = {}
        self.next_send = 0

    def emit(self, kind, value):
        self.d.voice_output(self.token, kind, value)

    def approved(self, key, ref, game, sent):
        row = self.d.inbox.event(key, ref, sent)
        return bool(
            row
            and row["kind"] == "join"
            and row["state"] == "accepted"
            and json.loads(row["data"])["game"] == game
        )

    def join(self, token, host, game, ref):
        check(not self.token and re.fullmatch(TOKEN, token))
        if host == self.me:
            valid = game and game == self.d.game
        else:
            valid = self.approved(host, ref, game, 1) and any(
                who == host and card["id"] == game
                for who, card, _ in self.d.cards.values()
            )
        if not valid:
            self.d.voice_output(token, "end", "Нет действующего допуска к этой игре.")
            return
        self.token, self.host, self.game, self.ref = token, host, game, ref
        self.until = self.d.clock() + LEASE
        self.next_join = 0

    def leave(self, reason=""):
        if not self.token:
            return
        if self.host == self.me:
            self.hosted.pop(self.me, None)
            self.next_list = 0
        else:
            self.d.direct(self.host, "voice", {"bye": self.token})
        if reason:
            self.emit("end", reason)
        self.token = ""
        self.members.clear()
        self.received = self.pending_revision = ""
        self.partial.clear()
        self.incoming.clear()
        self.outgoing.clear()

    def unpublish(self):
        for key, (token, _, _) in list(self.hosted.items()):
            if key != self.me:
                self.d.direct(key, "voice", {"end": token})
        self.hosted.clear()
        self.roster_pages.clear()
        self.acknowledged.clear()
        if self.token and self.host == self.me:
            self.leave("Хост скрыл сервер.")

    def admit(self, key, token, ref, now):
        if self.hosted.get(key, (None,))[0] != token:
            self.next_list = 0
        self.hosted[key] = (token, ref, now + LEASE)

    def receive(self, key, data, now):
        if "join" in data:
            token, ref = data["join"], data["ref"]
            check(self.d.game and re.fullmatch(TOKEN, token) and re.fullmatch(HEX, ref))
            check(self.d.allowed(key) and self.approved(key, ref, self.d.game, 0))
            self.admit(key, token, ref, now)
            if self.revision and data.get("v") == self.revision:
                self.acknowledged.add(key)
            else:
                self.acknowledged.discard(key)
        elif "bye" in data:
            if key in self.hosted and self.hosted[key][0] == data["bye"]:
                del self.hosted[key]
                self.next_list = 0
        elif self.token and key == self.host:
            if data.get("end") == self.token:
                self.leave("Хост закрыл комнату.")
            elif data.get("t") == self.token:
                self.receive_page(data, now)

    def receive_page(self, data, now):
        version = data["v"]
        check(re.fullmatch(TOKEN, version))
        if version == self.received:
            self.until = now + LEASE
            return
        index, total = data["i"], data["n"]
        check(type(index) is int and type(total) is int and 0 <= index < total)
        raw = base64.b64decode(data["p"], validate=True)
        check(0 < len(raw) <= PAGE_BYTES and len(raw) % 40 == 0)
        check(index == total - 1 or len(raw) == PAGE_BYTES)
        if self.pending_revision != version:
            self.partial.clear()
            self.pending_revision = version
            self.expected = total
        check(total == self.expected)
        self.partial[index] = raw
        self.until = now + LEASE
        if len(self.partial) != total:
            return
        # Keep the previous connections until all pages of one revision arrive.
        members = {}
        for i in range(total):
            page = self.partial[i]
            for offset in range(0, len(page), 40):
                key = page[offset : offset + 32].hex()
                check(key not in members)
                members[key] = page[offset + 32 : offset + 40].hex()
        self.partial.clear()
        self.roster(members, now)
        if self.token:
            self.received = version

    def publish_page(self, now):
        if not self.next_list:
            self.revision = tag()[:16]
            self.acknowledged.clear()
            members = {k: row[0] for k, row in self.hosted.items()}
            if self.me in members:
                self.roster(members, now)
            raw = b"".join(bytes.fromhex(k + t) for k, t in members.items())
            self.roster_pages = [
                base64.b64encode(raw[i : i + PAGE_BYTES]).decode()
                for i in range(0, len(raw), PAGE_BYTES)
            ]
            self.page_index = 0
        index, total = self.page_index, len(self.roster_pages)
        self.page_index = (index + 1) % total
        if all(k == self.me or k in self.acknowledged for k in self.hosted):
            self.page_index = 0
        self.next_list = now + (0.5 if self.page_index else 6)
        for key, (token, _, _) in list(self.hosted.items()):
            if key == self.me:
                self.until = now + LEASE
                continue
            message = {"t": token, "v": self.revision}
            if key not in self.acknowledged:
                message.update(i=index, n=total, p=self.roster_pages[index])
            self.d.direct(key, "voice", message)

    def roster(self, members, now):
        check(isinstance(members, dict))
        check(members.get(self.me) == self.token)
        check(
            all(
                re.fullmatch("[a-f0-9]{64}", k) and re.fullmatch(TOKEN, v)
                for k, v in members.items()
            )
        )
        if self.d.inbox.blocked.intersection(members):
            self.leave("В комнате есть заблокированный участник.")
            return
        self.until = now + LEASE
        if members != self.members:
            for k, token in self.members.items():
                if members.get(k) != token:
                    self.incoming.pop(k, None)
                    self.outgoing.pop(k, None)
            self.members = dict(members)
            self.emit("members", self.members.copy())

    def tick(self, now):
        if self.token:
            if now >= self.until:
                self.leave("Нет ответа от хоста. Проверьте Tox и версии F.K.A.E.")
            elif self.d.inbox.blocked.intersection(self.members):
                self.leave("Участник заблокирован.")
            elif self.host != self.me and not self.approved(
                self.host, self.ref, self.game, 1
            ):
                self.leave("Допуск к игре закончился.")
            elif now >= self.next_join:
                self.next_join = now + 6
                if self.host == self.me:
                    self.admit(self.me, self.token, "", now)
                else:
                    self.d.direct(
                        self.host,
                        "voice",
                        {"join": self.token, "ref": self.ref, "v": self.received},
                    )
        for key, (_, ref, until) in list(self.hosted.items()):
            if now >= until or (
                key != self.me
                and (
                    not self.d.allowed(key)
                    or not self.approved(key, ref, self.d.game, 0)
                )
            ):
                del self.hosted[key]
                self.next_list = 0
        if self.hosted and now >= self.next_list:
            self.publish_page(now)

    def signal(self, key, target, sdp):
        if key == self.me or self.members.get(key) != target or not target:
            return
        chunks = pages(sdp)
        mid = tag()[:16]
        self.outgoing[key] = [
            {
                "s": self.token,
                "t": target,
                "id": mid,
                "i": i,
                "n": len(chunks),
                "p": part,
            }
            for i, part in enumerate(chunks)
        ]

    def flush(self, now):
        if not self.outgoing or now < self.next_send:
            return
        self.next_send = now + 0.16
        for key, pending in list(self.outgoing.items()):
            if self.d.direct(key, "rtc", pending[0]):
                pending.pop(0)
                if not pending:
                    del self.outgoing[key]

    def fragment(self, key, data):
        check(self.token and data["t"] == self.token and key in self.members)
        check(self.members[key] == data["s"])
        mid, i, n, part = data["id"], data["i"], data["n"], data["p"]
        check(re.fullmatch(TOKEN, mid) and type(i) is int and type(n) is int)
        check(
            0 <= i < n <= MAX_PARTS and isinstance(part, str) and 0 < len(part) <= PART
        )
        if i == 0:
            self.incoming[key] = (mid, n, [])
        current, total, chunks = self.incoming[key]
        check(current == mid and n == total and len(chunks) == i)
        chunks.append(part)
        if len(chunks) == n:
            del self.incoming[key]
            try:
                sdp = unpack(chunks)
            except zlib.error as exc:
                raise ValueError("Повреждён пакет звонка.") from exc
            self.emit("signal", {"key": key, "token": data["s"], "sdp": sdp})
