"""Transfer only the JARs offered by the approved host, using native Tox file channels."""

import hashlib
import os
import re
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, TimeoutError
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import BinaryIO

import modsync
from tox_native import FILE_CANCEL, FILE_DATA, FILE_RESUME, FilePeer
from tox_social import HEX, check, tag

MAX_UPLOADS = 8
HANDSHAKE_TIMEOUT = 10
CONNECT_TIMEOUT = 45
IDLE_TIMEOUT = 30
BUNDLE_REF = "p" + HEX


def file_id(token):
    return bytes.fromhex(token).ljust(32, b"\0")


def file_stamp(stream):
    stat = os.fstat(stream.fileno())
    return stat.st_size, stat.st_mtime_ns, stat.st_ino


def download(worker, peer, ref, digest, target, cancelled, progress):
    """Wait for the Tox worker to close the destination before allowing a fallback."""
    completed = Future()
    worker.submit(
        "modDownload", peer, ref, digest, target, completed, cancelled, progress
    )
    while True:
        try:
            return completed.result(timeout=0.25)
        except TimeoutError:
            if not worker.is_alive():
                return "Соединение с Tox закрыто."


@dataclass
class Download:
    peer: str
    ref: str
    digest: str
    target: Path
    result: Future
    cancelled: Event
    progress: Callable[[int, int], None]
    token: str = field(default_factory=tag)
    friend: int | None = None
    file: int | None = None
    stream: BinaryIO | None = None
    deadline: float = 0
    due: float = 0
    report: float = 0
    size: int = 0
    received: int = 0
    digestor: object = field(default_factory=hashlib.sha512)


@dataclass
class Upload:
    peer: str
    ref: str
    token: str
    friend: int
    size: int
    stream: BinaryIO
    deadline: float
    ready: bool = False
    file: int | None = None
    chunks: deque = field(default_factory=deque)


class ModFiles:
    def __init__(self, directory):
        self.directory = directory
        self.node = None
        self.contacts = {}
        self.idle = {}
        self.sources = {}
        self.uploads = {}
        self.download = None
        self.next_connect = 0

    def open(self):
        if self.node is None:
            self.node = FilePeer(self.directory.node.lib)
            self.next_connect = 0
        return self.node

    def contact(self, key):
        check(isinstance(key, str) and re.fullmatch(r"[a-f0-9]{64}", key))
        node = self.open()
        check(key != node.public)
        if key not in self.contacts:
            if len(self.contacts) >= MAX_UPLOADS + 1 and self.idle:
                oldest = min(self.idle, key=self.idle.get)
                self.node.delete(self.contacts.pop(oldest))
                del self.idle[oldest]
            check(
                len(self.contacts) < MAX_UPLOADS + 1,
                "Все каналы передачи модов заняты.",
            )
            self.contacts[key] = node.contact(key)
        self.idle.pop(key, None)
        return self.contacts[key]

    def upload_sources(self, peer, ref):
        if ref.startswith("p"):
            item = self.directory.bundles.transfer(peer, ref, True)
            return item.sources if item else None
        return self.sources if self.directory.approved_host(peer, ref) else None

    def can_download(self, peer, ref, digest):
        if ref.startswith("p"):
            item = self.directory.bundles.transfer(peer, ref, False)
            return item and any(row[1] == digest for row in item.rows)
        return self.directory.approved_guest(peer, ref)

    def begin(self, peer, ref, digest, target, result, cancelled, progress):
        if self.download or not self.can_download(peer, ref, digest):
            result.set_result("Хост недоступен или вход больше не подтверждён.")
            return
        if cancelled.is_set():
            result.set_result("Загрузка отменена.")
            return
        try:
            self.open()
        except (OSError, ValueError, RuntimeError) as exc:
            result.set_result(
                str(exc) or "Не удалось запустить Tox для передачи файлов."
            )
            return
        self.download = Download(peer, ref, digest, target, result, cancelled, progress)
        self.download.deadline = self.directory.clock() + HANDSHAKE_TIMEOUT

    def offer(self, peer, data, group, route):
        check(set(data) == {"ref", "id", "digest", "key"})
        ref, token, digest, public = (
            data[key] for key in ("ref", "id", "digest", "key")
        )
        check((re.fullmatch(HEX, ref) or re.fullmatch(BUNDLE_REF, ref)) and re.fullmatch(HEX, token))
        sources = self.upload_sources(peer, ref)
        check(sources is not None)
        check(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{128}", digest))
        reply = {"id": token, "ref": ref}
        upload = self.uploads.get((peer, token))
        if upload:
            check(upload.ref == ref and self.contacts.get(public) == upload.friend)
            reply["key"] = self.node.public
        else:
            offered = sources.get(digest)
            if not offered or len(self.uploads) >= MAX_UPLOADS:
                reply["key"] = ""
            else:
                path, stamp = offered
                stream = None
                try:
                    stream = modsync.plain(path).open("rb")
                    current = file_stamp(stream)
                    check(current == stamp and 0 < current[0] <= modsync.MAX_JAR)
                    friend = self.contact(public)
                    self.uploads[peer, token] = Upload(
                        peer,
                        ref,
                        token,
                        friend,
                        current[0],
                        stream,
                        self.directory.clock() + CONNECT_TIMEOUT,
                    )
                    reply["key"] = self.node.public
                except (OSError, ValueError, RuntimeError):
                    if stream:
                        stream.close()
                    reply["key"] = ""
        self.directory.send(group, "jarPeer", reply, route, peer)

    def receive_peer(self, peer, data, now):
        job = self.download
        if not job or peer != job.peer or data.get("id") != job.token:
            return
        check(set(data) == {"ref", "id", "key"} and data["ref"] == job.ref)
        if job.friend is not None:
            return
        if not data["key"]:
            self.finish_download("Хост не смог предоставить эту версию мода.")
        else:
            job.friend = self.contact(data["key"])
            job.deadline = now + CONNECT_TIMEOUT
            job.due = now

    def ready(self, peer, data):
        check(set(data) == {"ref", "id"})
        upload = self.uploads.get((peer, data["id"]))
        if (
            upload
            and upload.ref == data["ref"]
            and self.upload_sources(peer, upload.ref) is not None
        ):
            upload.ready = True

    def finish_download(self, error=None):
        job, self.download = self.download, None
        if not job:
            return
        if job.stream:
            try:
                job.stream.close()
            except OSError as exc:
                error = str(exc)
            if error:
                try:
                    job.target.unlink(missing_ok=True)
                except OSError as exc:
                    error = str(exc)
        if error and job.file is not None:
            self.node.control(job.friend, job.file, FILE_CANCEL)
        if not error and job.ref.startswith("p"):
            item = self.directory.bundles.transfer(job.peer, job.ref, False)
            if item:
                item.received += job.size
            else:
                error = "Передача отменена."
        job.result.set_result(error)

    def finish_upload(self, job, cancel=False):
        self.uploads.pop((job.peer, job.token), None)
        if cancel and job.file is not None:
            self.node.control(job.friend, job.file, FILE_CANCEL)
        job.stream.close()

    def event(self, kind, friend, file, *data):
        job = self.download
        if kind == "file":
            file_kind, size = data
            if (
                job
                and friend == job.friend
                and job.file is None
                and not job.cancelled.is_set()
                and file_kind == FILE_DATA
                and 0 < size <= modsync.MAX_JAR
                and self.node.identifier(friend, file) == file_id(job.token)
            ):
                job.file, job.size = file, size
                if job.ref.startswith("p"):
                    item = self.directory.bundles.transfer(job.peer, job.ref, False)
                    check(item and item.received + size <= item.size, "Превышен размер сборки.")
                job.stream = job.target.open("xb")
                if not self.node.control(friend, file, FILE_RESUME):
                    raise OSError("Не удалось принять файл от хоста.")
                job.deadline = self.directory.clock() + IDLE_TIMEOUT
            else:
                self.node.control(friend, file, FILE_CANCEL)
        elif job and (friend, file) == (job.friend, job.file) and kind == "chunk":
            position, block = data
            check(
                position == job.received and position + len(block) <= job.size,
                "Нарушена последовательность данных Tox.",
            )
            if block:
                job.stream.write(block)
                job.digestor.update(block)
                job.received += len(block)
                now = self.directory.clock()
                job.deadline = now + IDLE_TIMEOUT
                if now >= job.report:
                    job.report = now + 0.5
                    job.progress(job.received, job.size)
            else:
                check(
                    position == job.size and job.digestor.hexdigest() == job.digest,
                    "Файл, полученный по Tox, не прошёл проверку.",
                )
                self.finish_download()
        elif job and (friend, file) == (job.friend, job.file) and kind == "control":
            if data[0] == FILE_CANCEL:
                self.finish_download("Хост отменил передачу мода.")
        else:
            upload = next(
                (
                    item
                    for item in self.uploads.values()
                    if (item.friend, item.file) == (friend, file)
                ),
                None,
            )
            if upload and kind == "send":
                upload.chunks.append(data)
            elif upload and kind == "control" and data[0] == FILE_CANCEL:
                self.finish_upload(upload)

    def send_chunks(self, job, now):
        try:
            while job.chunks:
                position, length = job.chunks[0]
                if not length:
                    self.finish_upload(job)
                    return
                check(position + length <= job.size)
                job.stream.seek(position)
                data = job.stream.read(length)
                check(len(data) == length)
                if not self.node.send_chunk(job.friend, job.file, position, data):
                    return
                job.chunks.popleft()
                job.deadline = now + IDLE_TIMEOUT
        except (OSError, ValueError):
            self.finish_upload(job, cancel=True)

    def tick(self, now):
        if not self.node:
            return
        if (self.download or self.uploads) and now >= self.next_connect:
            self.next_connect = now + 20
            self.node.connect()
        self.node.tick()
        job = self.download
        if job and (
            job.cancelled.is_set()
            or not self.can_download(job.peer, job.ref, job.digest)
        ):
            self.finish_download("Загрузка отменена или сеанс закрыт.")
        elif job and now >= job.deadline:
            self.finish_download(
                "Хост не начал передачу или Tox перестал получать данные."
            )
        elif job and job.file is None and now >= job.due:
            job.due = now + 1
            data = {"id": job.token, "ref": job.ref}
            if job.friend is None:
                self.directory.direct(
                    job.peer,
                    "jarAsk",
                    dict(data, digest=job.digest, key=self.node.public),
                )
            else:
                self.directory.direct(job.peer, "jarReady", data)
        while self.node.events:
            event = self.node.events.popleft()
            try:
                self.event(*event)
            except (OSError, ValueError) as exc:
                self.finish_download(str(exc))
        for upload in list(self.uploads.values()):
            if now >= upload.deadline or self.upload_sources(
                upload.peer, upload.ref
            ) is None:
                self.finish_upload(upload, cancel=True)
            elif (
                upload.file is None
                and upload.ready
                and self.node.connected_to(upload.friend)
            ):
                try:
                    upload.file = self.node.offer(
                        upload.friend, file_id(upload.token), upload.size
                    )
                    upload.deadline = now + IDLE_TIMEOUT
                except OSError:
                    self.finish_upload(upload)
            else:
                self.send_chunks(upload, now)
        active = {item.friend for item in self.uploads.values()}
        if self.download and self.download.friend is not None:
            active.add(self.download.friend)
        for key, friend in list(self.contacts.items()):
            if friend in active:
                self.idle.pop(key, None)
            elif now >= self.idle.setdefault(key, now + IDLE_TIMEOUT):
                self.node.delete(friend)
                del self.contacts[key]
                del self.idle[key]

    def stop_uploads(self, *, all_transfers=False):
        self.sources = {}
        for upload in list(self.uploads.values()):
            if all_transfers or not upload.ref.startswith("p"):
                self.finish_upload(upload, cancel=True)

    def close(self):
        self.stop_uploads(all_transfers=True)
        self.finish_download("Соединение с Tox закрыто.")
        if self.node:
            self.node.close()
            self.node = None
