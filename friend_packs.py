"""Private, temporary mod offers, independent of server access and world state."""

import re
import zlib
from dataclasses import dataclass, field
from threading import Event

import invite_pack
import mc_runtime as mc
import tox_mod_files
from tox_social import check, clean, tag

# Distinct from the 32-hex join references used by the game and voice chat.
REF = tox_mod_files.BUNDLE_REF
WAIT = 600
TRANSFER = 7200
MAX_BYTES = 8 * 1024**3
ACTIVE = {"sending", "reading", "pending", "accepted"}


@dataclass
class Offer:
    peer: str
    ref: str
    title: str
    size: int
    count: int
    sent: bool
    state: str
    deadline: float
    pages: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    sources: dict = field(default_factory=dict)
    due: float = 0
    received: int = 0
    cancelled: Event | None = None
    detail: str = ""
    runtime: mc.Runtime = mc.DEFAULT

    def view(self):
        return dict(
            id=self.ref, peer=self.peer, title=self.title, size=self.size, count=self.count,
            runtime=self.runtime.wire(), runtimeLabel=self.runtime.label,
            sent=self.sent, state=self.state, detail=self.detail,
            mods=self.rows if not self.sent and self.state == "pending" else [],
        )


def prepare(title, paths, runtime=mc.DEFAULT):
    check(paths, "Отметьте хотя бы один мод для друга.")
    check(len(paths) <= invite_pack.MOD_LIMIT, "Слишком много модов для передачи.")
    check(all(not p.name.lower().startswith("e4mc") for p in paths), "Исключите e4mc.")
    sources = {}
    rows = invite_pack.manifest(paths, [], sources, runtime)
    pages = invite_pack.encode_pages(rows)
    size = sum(stamp[0] for _, stamp in sources.values())
    check(size <= MAX_BYTES, "Для передачи выберите не более 8 ГиБ модов.")
    return clean(title[:40].strip(), 40), size, pages, sources, runtime


def install(worker, root, offer, cancelled, progress):
    """Only direct downloads. Never substitute external files or launch a game."""
    runtime = mc.Runtime.parse(offer.get("runtime", mc.DEFAULT))
    rows = offer["mods"]
    received = 0

    def fetch(name, digest, path):
        nonlocal received
        error = tox_mod_files.download(
            worker, offer["peer"], offer["id"], digest, path, cancelled,
            lambda n, total: progress(f"{name} · {(received + n) / offer['size']:.0%}"),
        )
        check(not error, f"{name} · {error}")
        received += path.stat().st_size
        if digest == rows[-1][1]:
            check(received == offer["size"], "Размер сборки не совпадает с предложением.")
            progress("Проверяем моды и создаём профиль Minecraft…")

    return invite_pack.install(
        root, rows, set(), runtime=runtime, fetch_peer=fetch, progress=progress, cancelled=cancelled.is_set,
    )


class FriendPacks:
    def __init__(self, directory):
        self.directory = directory
        self.items = {}

    def send(self, item, action, **data):
        return self.directory.direct(
            item.peer, "bundle", dict(ref=item.ref, action=action, **data)
        )

    def available(self, peer, sent):
        check(self.directory.inbox.is_friend(peer), "Выберите друга из списка.")
        active = [o for o in self.items.values() if o.sent == sent and o.state in ACTIVE]
        check(len(active) < 8, "Слишком много активных предложений.")
        check(not any(o.peer == peer for o in active), "Уже есть предложение для этого друга.")

    def offer(self, peer, prepared):
        self.available(peer, True)
        title, size, pages, sources, runtime = prepared
        now = self.directory.clock()
        item = Offer(peer, "p" + tag(), title, size, len(sources), True, "sending",
                     now + 30, pages=pages, sources=sources, runtime=runtime)
        self.items[item.ref] = item
        self.announce(item, now)

    def announce(self, item, now):
        item.due = now + 4
        self.send(item, "offer", title=item.title, size=item.size, count=item.count,
                  env=item.runtime.wire())

    def lookup(self, peer, ref, sent):
        item = self.items.get(ref)
        if (item and item.peer == peer and item.sent == sent
                and item.deadline > self.directory.clock()
                and self.directory.inbox.is_friend(peer)):
            return item
        return None

    def transfer(self, peer, ref, sent):
        item = self.lookup(peer, ref, sent)
        return item if item and item.state == "accepted" else None

    def finish(self, item, state, detail="", notify=True):
        if item.state not in ACTIVE:
            return
        if item.cancelled and state != "done":
            item.cancelled.set()
        item.state = state
        item.detail = detail
        item.deadline = self.directory.clock() + WAIT
        item.sources = {}
        item.pages = []
        item.rows = []
        if notify:
            self.send(item, state)

    def accept(self, peer, ref, cancelled):
        item = self.lookup(peer, ref, False)
        if not item or item.state != "pending" or not self.send(item, "accept"):
            cancelled.set()
            raise ValueError("Предложение истекло или друг не в сети.")
        item.cancelled = cancelled
        item.state = "accepted"
        item.deadline = self.directory.clock() + TRANSFER

    def stop(self, ref):
        item = self.items.get(ref)
        if item:
            decline = not item.sent and item.state in ("pending", "reading")
            self.finish(item, "denied" if decline else "cancelled")

    def complete(self, ref, success, detail):
        item = self.items.get(ref)
        if item and not item.sent and item.state == "accepted":
            self.finish(item, "done" if success else "failed", detail)

    def receive(self, peer, data, now):
        ref, action = data["ref"], data["action"]
        check(re.fullmatch(REF, ref) and self.directory.inbox.is_friend(peer))
        item = self.items.get(ref)
        if action == "offer" and not item:
            self.available(peer, False)
            check(self.directory.limit.allow(("bundle", peer), now, 4, 60))
            title, size, count = clean(data["title"], 40), data["size"], data["count"]
            check(type(size) is int and 0 < size <= MAX_BYTES)
            check(type(count) is int and 0 < count <= invite_pack.MOD_LIMIT)
            runtime = mc.Runtime.parse(data["env"])
            self.items[ref] = Offer(peer, ref, title, size, count, False, "reading", now + 30, runtime=runtime)
            return
        check(item and item.peer == peer and item.deadline > now and item.state in ACTIVE)
        if action == "get" and item.sent and item.state in ("sending", "pending"):
            index = data["index"]
            check(type(index) is int and 0 <= index < len(item.pages))
            if item.state == "sending":
                item.state, item.deadline = "pending", now + WAIT
            self.send(item, "page", index=index, page=item.pages[index], last=index == len(item.pages)-1)
        elif action == "page" and not item.sent and item.state == "reading":
            page = data["page"]
            check(type(data["index"]) is int and data["index"] == len(item.pages))
            check(len(item.pages) < invite_pack.MAX_PAGES and type(data["last"]) is bool)
            check(isinstance(page, str) and 0 < len(page) <= ((invite_pack.PAGE_SIZE + 2)//3)*4)
            item.pages.append(page)
            item.deadline, item.due = now + 20, 0
            if data["last"]:
                try:
                    rows = invite_pack.decode_pages(item.pages)
                    check(len(rows) == item.count and all(
                        required and not name.lower().startswith("e4mc")
                        for name, _, required in rows
                    ))
                except (ValueError, TypeError, RecursionError, zlib.error):
                    self.finish(item, "failed", "Не удалось проверить список модов.")
                    return
                item.rows = rows
                item.state, item.deadline = "pending", now + WAIT
        elif action == "accept" and item.sent and item.state == "pending":
            item.state, item.deadline = "accepted", now + TRANSFER
        elif action in ("cancelled", "expired") or (
            item.sent and (action in ("denied", "failed") or
                           (action == "done" and item.state == "accepted"))
        ):
            self.finish(item, action, notify=False)

    def tick(self, now):
        # Bound retained history even if many friends send offers in quick succession.
        history = [ref for ref, item in self.items.items() if item.state not in ACTIVE]
        for ref in history[:-32]:
            del self.items[ref]
        for ref, item in list(self.items.items()):
            if not self.directory.inbox.is_friend(item.peer):
                self.finish(item, "cancelled", notify=False)
                del self.items[ref]
            elif now >= item.deadline:
                if item.state in ACTIVE:
                    reason = "Нет ответа. Проверьте подключение и версии F.K.A.E." if item.state in ("sending", "reading") else ""
                    self.finish(item, "expired", reason)
                else:
                    del self.items[ref]
            elif now >= item.due:
                if item.state == "sending":
                    self.announce(item, now)
                elif item.state == "reading":
                    item.due = now + 2
                    self.send(item, "get", index=len(item.pages))
