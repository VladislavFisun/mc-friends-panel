import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from cloud_sync import ArchiveChoice, Session, run, unpack, version_rows, write_json


class Storage:
    def __init__(self, path):
        self.path = path

    def check(self):
        pass

    def upload(self, source, name):
        shutil.copyfile(source, self.path / name)

    def download(self, name, target):
        shutil.copyfile(self.path / name, target)


class TransferTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        repo = self.root / "remote.git"
        run(["git", "init", "--bare", repo])
        self.store = Storage(self.root)
        self.a, self.b = [Session(self.root / x, str(repo), self.store) for x in ("a", "b")]
        for pc in (self.a, self.b):
            (pc.server / "mods").mkdir(parents=True)
            (pc.server / "config").mkdir()
            write_json(pc.server / "whitelist.json", [])

    def transfer(self):
        self.a.take("Vlad")
        world = self.a.server / "world"
        world.mkdir()
        (world / "level.dat").write_bytes(b"test 728")
        (world / "session.lock").write_bytes(b"lock")
        with self.assertRaisesRegex(RuntimeError, "занят"):
            self.b.take("Alex")
        return self.a.publish()

    def test_roundtrip(self):
        self.transfer()
        self.b.take("Alex")
        self.assertFalse((self.b.server / "world/session.lock").exists())
        level = self.b.server / "world/level.dat"
        self.assertEqual(level.read_bytes(), b"test 728")
        level.write_bytes(b"729")
        self.b.publish()
        state = self.a.take("Vlad")
        self.assertEqual(state["version"], 2)
        self.assertEqual((self.a.server / "world/level.dat").read_bytes(), b"729")
        self.assertEqual(
            next((self.a.node / "history").glob("*/world/level.dat")).read_bytes(), b"test 728"
        )

    def test_history_matches_publications_not_upload_time(self):
        first = self.transfer()["snapshot"]
        self.b.take("Alex")
        second = self.b.publish()["snapshot"]
        self.a.take("Vlad")
        rev, state = self.b.git.read()
        publications = self.b.git.publications(rev)
        self.assertEqual(publications[first], {"number": 1, "host": "Vlad"})
        self.assertEqual(publications[second], {"number": 2, "host": "Alex"})
        extra = "world-" + "0" * 32 + ".zip"
        items = [
            {"Name": name, "Size": 10, "ModTime": f"2026-01-0{i + 1}"}
            for i, name in enumerate((first, second, extra, "other.zip"))
        ]
        items.append({**items[1], "IsDir": True})
        rows = version_rows(items, publications, state["snapshot"])
        self.assertEqual([r["number"] for r in rows], [2, 1, 0])
        self.assertEqual([r["current"] for r in rows], [True, False, False])
        missing = version_rows(items[:1], publications, second)
        self.assertFalse(missing[0]["current"])
        duplicate = version_rows(items + [items[1]], publications, second)
        self.assertFalse(any(r["current"] for r in duplicate))
        self.assertEqual(sum(r["duplicate"] for r in duplicate), 2)

    def test_play_older_archive_as_new_revision(self):
        first = self.transfer()["snapshot"]
        self.b.take("Alex")
        level = self.b.server / "world/level.dat"
        level.write_bytes(b"new build")
        second = self.b.publish()["snapshot"]
        choice = ArchiveChoice(first, 1, second)
        with self.assertRaisesRegex(RuntimeError, "новая версия"):
            self.b.take("Alex", ArchiveChoice(first, 1, first))
        with self.assertRaisesRegex(RuntimeError, "не найдена"):
            self.b.take("Alex", ArchiveChoice(first, 2, second))
        self.assertFalse(self.b.ticket.exists())
        self.assertEqual(level.read_bytes(), b"new build")
        session = self.b.take("Alex", choice)
        self.assertEqual(session["owner"]["from_version"], 1)
        self.assertEqual(session["snapshot"], second)
        self.assertEqual(level.read_bytes(), b"test 728")
        with self.assertRaisesRegex(RuntimeError, "занят"):
            self.a.take("Vlad", choice)
        self.assertEqual(self.b.release()["snapshot"], second)
        self.b.take("Alex", choice)
        level.write_bytes(b"continued from 1")
        published = self.b.publish()
        self.assertEqual(published["version"], 3)
        self.assertNotIn(published["snapshot"], [first, second])
        self.a.take("Vlad")
        self.assertEqual((self.a.server / "world/level.dat").read_bytes(), b"continued from 1")
        self.a.release()
        self.a.take("Vlad", ArchiveChoice(second, 2, published["snapshot"]))
        self.assertEqual((self.a.server / "world/level.dat").read_bytes(), b"new build")

    def test_corrupt_old_archive_leaves_current_intact(self):
        first = self.transfer()["snapshot"]
        self.b.take("Alex")
        second = self.b.publish()["snapshot"]
        (self.root / first).write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "сумма"):
            self.b.take("Alex", ArchiveChoice(first, 1, second))
        self.assertEqual((self.b.server / "world/level.dat").read_bytes(), b"test 728")
        state = self.a.status()
        self.assertEqual(state["snapshot"], second)
        self.assertIsNone(state["owner"])

    def test_stale_commits(self):
        a, b = self.a.git, self.b.git
        a.commit(None, {"version": 0, "owner": None})
        rev, _ = a.read()
        rev2, _ = b.read()
        a.commit(rev, {"owner": "first"})
        with self.assertRaises(RuntimeError):
            b.commit(rev2, {"owner": "second"})
        self.assertEqual(b.read()[1]["owner"], "first")

    def test_corrupt_download(self):
        state = self.transfer()
        (self.root / state["snapshot"]).write_bytes(b"damaged")
        (self.b.server / "world").mkdir()
        level = self.b.server / "world/level.dat"
        level.write_bytes(b"keep me")
        with self.assertRaisesRegex(ValueError, "сумма"):
            self.b.take("Alex")
        self.assertEqual(level.read_bytes(), b"keep me")
        self.assertIsNone(self.a.status()["owner"])

    def test_mismatched_mods(self):
        self.transfer()
        (self.b.server / "mods/extra.jar").write_bytes(b"example")
        with self.assertRaisesRegex(RuntimeError, "моды"):
            self.b.take("Alex")
        self.assertIsNone(self.a.status()["owner"])

    def test_invalid_archive(self):
        for name in ["world/../../other.txt", "mods/new.jar", "world/dir\\file", "world/stream:txt"]:
            with zipfile.ZipFile(self.root / "copy.zip", "w") as z:
                z.writestr(name, b"x")
            with self.assertRaises(ValueError):
                unpack(self.root / "copy.zip", self.root / "stage")
        self.assertFalse((self.root / "other.txt").exists())
