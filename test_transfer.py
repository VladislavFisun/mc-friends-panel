import json
import tempfile
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest.mock import patch

import world_delta as d
import world_transfer as w
from transfer_store import Directory


class ChainTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.world = uuid.uuid4().hex
        self.keys = {
            name: w.Ed25519PrivateKey.generate()
            for name in ("Anna", "Boris", "Vera", "Gleb")
        }
        self.members = {}
        self.main = self.folder("public")
        for name, key in self.keys.items():
            feed = self.folder(name)
            w.register_feed(Directory(feed), self.world, key)
            self.members[w.public(key)] = {"name": name, "feed": feed}
        self.profile = {
            "world_id": self.world,
            "author": w.public(self.keys["Anna"]),
            "main": self.main,
            "registry": str(self.root / "Anna"),
        }
        original = self.root / "source"
        original.mkdir()
        (original / "level.dat").write_bytes(b"42")
        (original / "session.lock").write_text("exclude")
        (original / "remove.txt").write_text("delete")
        (original / "region").mkdir()
        (original / "region/base.mca").write_bytes(b"constant")
        w.initialize(self.profile, self.keys["Anna"], original, self.members, number=42)

    def folder(self, name):
        path = self.root / name
        path.mkdir()
        return str(path)

    def host(self, name, *, writer=True):
        key = self.keys[name]
        profile = dict(self.profile, feed=self.members[w.public(key)]["feed"])
        host = w.Transfer(self.root / ("pc-" + name), key, profile)
        if not writer:
            host.main.put = lambda *a, **kw: self.denied()
        return host

    def denied(self):
        raise PermissionError("readonly")

    def test_signed_runtime_follows_patch_to_next_cohost(self):
        rt = w.mc.Runtime("1.21.1", "Vanilla", "1.21.1", 21)
        registry = Directory(self.profile["registry"])
        registry.write("hosts.json", w.sign(self.keys["Anna"], "hosts", self.world,
                       members=self.members, main=self.main, revision=2, mods={}, artifacts={},
                       runtime=rt.wire()))
        source = self.root / "base"
        source.mkdir()
        (source / "eula.txt").write_text("eula=true")
        (source / "server.jar").write_bytes(b"engine")
        first = self.host("Boris", writer=False)
        second = self.host("Vera", writer=False)
        with (patch.object(w.sync.files, "SERVER", source),
              patch("mc_install.java"), patch("mc_install.template", return_value=source)):
            self.assertEqual(first.take("Boris", prepare=True)["runtime"], rt.wire())
            (first.server / "world/house").write_bytes(b"new")
            self.assertEqual(first.publish()["mode"], "patch")
            self.assertEqual(second.take("Vera", prepare=True)["version"], 43)
            self.assertEqual(w.mc.server(second.server), rt)
            self.assertEqual((second.server / "world/house").read_bytes(), b"new")
            self.assertEqual((second.server / "server.jar").read_bytes(), b"engine")
            second.release()

    def first(self):
        b = self.host("Boris", writer=False)
        self.assertEqual(b.take("Boris")["version"], 42)
        world = b.server / "world"
        self.assertFalse((world / "session.lock").exists())
        (world / "house").write_text("house")
        (world / "level.dat").write_bytes(b"43")
        (world / "remove.txt").unlink()
        (b.server / "whitelist.json").write_text("secret")
        state = b.publish()
        self.assertEqual(state["mode"], "patch")
        with zipfile.ZipFile(self.root / "Boris" / state["snapshot"]) as z:
            self.assertEqual(
                set(z.namelist()), {"delta.json", "world/house", "world/level.dat"}
            )
        return state

    def second(self):
        self.first()
        v = self.host("Vera", writer=False)
        self.assertEqual(v.take("Vera")["version"], 43)
        world = v.server / "world"
        self.assertTrue((world / "house").is_file())
        self.assertFalse((world / "remove.txt").exists())
        (world / "bridge").write_text("bridge")
        state = v.publish()
        self.assertEqual(state["full_version"], 42)
        self.assertEqual(state["version"], 44)
        with zipfile.ZipFile(self.root / "Vera" / state["snapshot"]) as z:
            self.assertEqual(set(z.namelist()), {"delta.json", "world/bridge"})
        return d.index_world(world)

    def test_owner_returns_after_two_patches(self):
        expected = self.second()
        owner = self.host("Anna")
        owner.take("Anna")
        self.assertEqual(d.index_world(owner.server / "world"), expected)
        self.assertEqual(owner.publish()["mode"], "unchanged")

    def test_editor_publishes_all_and_next_launch_skips_patches(self):
        expected = self.second()
        editor = self.host("Gleb")
        self.assertEqual(editor.take("Gleb")["version"], 44)
        self.assertEqual(d.index_world(editor.server / "world"), expected)
        (editor.server / "world/tower").write_text("tower")
        state = editor.publish()
        self.assertEqual(state["full_version"], 45)
        self.assertFalse(list((self.root / "Gleb").glob("patch*")))
        for file in self.root.glob("*/patch-*.zip"):
            file.unlink()
        owner = self.host("Anna")
        owner.take("Anna")
        self.assertEqual(
            d.index_world(owner.server / "world"),
            d.index_world(editor.server / "world"),
        )
        self.assertEqual(len(owner.chain), 1)

    def test_successful_write_not_retried_as_patch_after_network_loss(self):
        g = self.host("Gleb")
        g.take("Gleb")
        (g.server / "world/level.dat").write_bytes(b"changed")
        real = g.main.write

        def lose(*args, **kwargs):
            real(*args, **kwargs)
            raise TimeoutError()

        with patch.object(g.main, "write", lose), self.assertRaises(TimeoutError):
            g.publish()
        self.assertTrue(g.ticket.exists())
        state = self.host("Gleb").publish()
        self.assertEqual(state["version"], 43)
        self.assertFalse(g.ticket.exists())
        self.assertEqual(len(list(Path(self.main).glob("*.zip"))), 2)
        self.assertFalse(list((self.root / "Gleb").glob("patch*")))

    def test_can_upload_archive_but_cannot_update_pointer(self):
        b = self.host("Boris")
        b.take("Boris")
        (b.server / "world/test").write_bytes(b"hello")
        with patch.object(b.main, "write", side_effect=PermissionError()):
            state = b.publish()
        self.assertEqual(state["mode"], "patch")
        owner = self.host("Anna")
        owner.take("Anna")
        self.assertEqual((owner.server / "world/test").read_bytes(), b"hello")

    def test_offline_stop_saves_before_first_remote_read_and_retries(self):
        b = self.host("Boris")
        b.take("Boris")
        (b.server / "world/new").write_bytes(b"offline")
        with (
            patch.object(b.registry, "read", side_effect=TimeoutError()),
            self.assertRaises(TimeoutError),
        ):
            b.publish()
        ticket = json.loads(b.ticket.read_bytes())
        archive = b.saves / f"world-{ticket['id']}.zip"
        self.assertEqual(d.digest(archive), ticket["world"])
        with zipfile.ZipFile(archive) as z:
            self.assertEqual(z.read("world/new"), b"offline")
        self.assertEqual(self.host("Boris").publish()["full_version"], 43)
        self.assertEqual(len(list(Path(self.main).glob("world-*.zip"))), 2)

    def test_signed_patch_with_missing_parent(self):
        self.second()
        b = self.keys["Boris"]
        Directory(self.root / "Boris").write(
            "feed.json",
            w.sign(b, "feed", self.world, revision=3, active=None, versions=[]),
        )
        with self.assertRaisesRegex(ValueError, "пропущена"):
            self.host("Anna").take("Anna")

    def test_signed_feed_belongs_to_another_world(self):
        b = self.keys["Boris"]
        Directory(self.root / "Boris").write(
            "feed.json",
            w.sign(b, "feed", uuid.uuid4().hex, revision=1, active=None, versions=[]),
        )
        with self.assertRaisesRegex(RuntimeError, "Boris"):
            self.host("Anna").take("Anna")

    def test_not_enough_space_does_not_replace_server_or_reserve_host(self):
        b = self.host("Boris")
        old = b.server / "world/level.dat"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"original")
        with (
            patch.object(d.shutil, "disk_usage") as capacity,
            self.assertRaisesRegex(OSError, "места"),
        ):
            capacity.return_value.free = 0
            b.take("Boris")
        self.assertEqual(old.read_bytes(), b"original")
        self.assertFalse(b.ticket.exists())
        self.assertIsNone(self.host("Anna").status()["owner"])

    def test_unavailable_private_drive_keeps_ticket_and_blocks_next_host(self):
        b = self.host("Boris", writer=False)
        b.take("Boris")
        (b.server / "world/add").write_text("a")
        original = Directory.put

        def fail(store, name, *args, **kwargs):
            if name.startswith("patch-"):
                raise OSError("offline")
            return original(store, name, *args, **kwargs)

        with patch.object(Directory, "put", fail), self.assertRaises(OSError):
            b.publish()
        self.assertTrue(b.ticket.exists())
        with self.assertRaisesRegex(ValueError, "занят"):
            self.host("Vera").take("Vera")
        self.assertEqual(self.host("Boris", writer=False).publish()["version"], 43)

    def test_missing_or_damaged_patch_preserves_installed_world(self):
        state = self.first()
        v = self.host("Vera")
        original = v.server / "world/level.dat"
        original.parent.mkdir(parents=True)
        original.write_bytes(b"keep")
        file = self.root / "Boris" / state["snapshot"]
        file.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            v.take("Vera")
        file.unlink()
        with self.assertRaises(FileNotFoundError):
            v.take("Vera")
        self.assertEqual(original.read_bytes(), b"keep")
        self.assertFalse(v.ticket.exists())

    def test_feed_unavailable_or_forged(self):
        v = self.host("Vera")
        feed = self.root / "Boris/feed.json"
        data = json.loads(feed.read_bytes())
        data["active"] = {"id": "fake"}
        feed.write_text(json.dumps(data))
        with self.assertRaisesRegex(RuntimeError, "Boris"):
            v.take("Vera")
        feed.unlink()
        with self.assertRaisesRegex(RuntimeError, "Boris"):
            v.take("Vera")

    def test_branch_conflict_and_replayed_feed(self):
        v = self.host("Vera")
        v.status()
        prev = (self.root / "Boris/feed.json").read_bytes()
        self.first()
        v.status()
        bf = self.root / "Boris/feed.json"
        good = bf.read_bytes()
        bf.write_bytes(prev)
        with self.assertRaisesRegex(RuntimeError, "Откат"):
            v.status()
        bf.write_bytes(good)
        key = self.keys["Gleb"]
        conflict = w.version(
            key, self.world, v.chain[0], uuid.uuid4().hex, bf, "0" * 64, "patch"
        )
        Directory(self.root / "Gleb").write(
            "feed.json",
            w.sign(
                key, "feed", self.world, revision=1, active=None, versions=[conflict]
            ),
        )
        with self.assertRaisesRegex(ValueError, "Конфликт"):
            v.status()

    def test_no_concurrent_session_or_active_release_by_stranger(self):
        a, b = self.host("Anna"), self.host("Boris")
        a.take("Anna")
        with self.assertRaises(ValueError):
            b.take("Boris")
        with self.assertRaises(ValueError):
            b.release()
        self.assertEqual(a.release()["version"], 42)
        self.assertIsNone(b.status()["owner"])


class DeltaTests(unittest.TestCase):
    def test_invalid_archive_names_duplicates_and_external_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in (
                "../escape",
                "world/../escape",
                "config/foo",
                "world/aux",
                "world/mod.jar",
                "world/session.lock",
                "world/a\\b",
                "world/a:b",
                "world/LEVEL.dat",
            ):
                with self.subTest(name=name):
                    with zipfile.ZipFile(root / "foo.zip", "w") as archive:
                        archive.writestr("world/level.dat", "world")
                        archive.writestr(name, "data")
                    with self.assertRaises(ValueError):
                        d.unpack_into(root / "foo.zip", root / "test", "bad")
            self.assertFalse((root / "escape").exists())

    def test_wrong_parent_and_repeated_patch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / "original"
            original.mkdir()
            (original / "level.dat").write_text("old")
            before = d.index_world(original)
            d.pack(original, root / "world.zip", before)
            (original / "level.dat").write_text("new")
            after = d.index_world(original)
            d.pack(original, root / "delta.zip", after, before)
            stage = root / "stage"
            d.unpack_into(root / "world.zip", stage, d.tree_hash(before))
            with self.assertRaises(ValueError):
                d.unpack_into(
                    root / "delta.zip", stage, d.tree_hash(before), patch=True
                )
            self.assertEqual(d.index_world(stage), before)
            d.unpack_into(root / "delta.zip", stage, d.tree_hash(after), patch=True)
            with self.assertRaisesRegex(ValueError, "исходной"):
                d.unpack_into(root / "delta.zip", stage, d.tree_hash(after), patch=True)
            self.assertEqual(d.index_world(stage), after)
