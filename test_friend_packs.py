"""Private offers use temporary profiles. Native loopback is opt-in and never bootstraps externally."""

import hashlib
import os
import queue
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import friend_packs
import tox_native
from test_modsync import jar
from test_tox import Base, sample
from tox_social import tag


class Offers(Base):
    def setUp(self):
        super().setUp()
        self.host, self.guest = self.connected_pair()
        self.host.broadcast("hello", {})
        self.guest.broadcast("hello", {})
        self.peer = self.guest.frames.id
        self.sender = self.host.frames.id
        self.paths = []
        for name in ("mapmod", "wind", "caves"):
            path = self.root / (name + ".jar")
            path.write_bytes(jar(name, "1"))
            self.paths.append(path)

    def offer(self):
        for local, remote in ((self.host, self.guest), (self.guest, self.host)):
            with local.inbox.db:
                local.inbox.contact(remote.frames.id, remote.inbox.address)
        prepared = friend_packs.prepare("Риф", self.paths)
        self.host.command("bundleOffer", self.peer, prepared)
        for _ in prepared[2]:
            self.guest.bundles.tick(self.guest.clock())
        result = self.guest.snapshot()["bundles"][0]
        self.assertEqual(result["state"], "pending")
        self.assertEqual([r[0] for r in result["mods"]], [p.name for p in self.paths])
        self.assertFalse(self.guest.snapshot()["servers"])
        self.assertIsNone(self.host.mod_files.node)
        self.assertIsNone(self.guest.mod_files.node)
        return result

    def test_requires_friend_approval_and_exact_sources(self):
        with self.assertRaises(ValueError):
            self.host.command("bundleOffer", self.peer, friend_packs.prepare("Риф", self.paths))
        offer = self.offer()
        ref = offer["id"]
        files = self.host.mod_files
        self.assertIsNone(files.upload_sources(self.peer, ref))
        cancelled = threading.Event()
        self.guest.command("bundleAccept", self.sender, ref, cancelled)
        self.assertEqual(self.host.snapshot()["bundles"][0]["state"], "accepted")
        self.assertFalse(self.host.approved_host(self.peer, ref))
        self.assertIsNone(files.upload_sources("a" * 64, ref))
        self.assertEqual(set(files.upload_sources(self.peer, ref)), {r[1] for r in offer["mods"]})
        self.host.publish(sample(), "demo.e4mc.link")
        files.sources["a" * 128] = self.root / "private.jar", None
        ask = dict(id=tag(), ref=ref, digest="a" * 128, key="a" * 64)
        self.guest.direct(self.sender, "jarAsk", ask)
        self.assertFalse(files.uploads)
        self.host.publish(None, "")
        self.assertTrue(files.upload_sources(self.peer, ref))
        self.paths[0].write_bytes(b"changed")
        self.guest.direct(self.sender, "jarAsk", dict(ask, id=tag(), digest=offer["mods"][0][1]))
        self.assertFalse(files.uploads)
        self.host.command("bundleStop", ref)
        self.assertTrue(cancelled.is_set())
        self.assertIsNone(files.upload_sources(self.peer, ref))

    def test_decline_and_expiry(self):
        ref = self.offer()["id"]
        self.guest.command("bundleStop", ref)
        self.assertEqual(self.host.snapshot()["bundles"][0]["state"], "denied")
        self.host.command("bundleOffer", self.peer, friend_packs.prepare("Риф", self.paths))
        self.guest.bundles.tick(self.guest.clock() + 40)
        self.assertEqual(self.host.snapshot()["bundles"][0]["state"], "expired")
        with self.assertRaises(ValueError):
            self.guest.command("bundleAccept", self.sender, ref, threading.Event())

    def test_no_external_fallback_or_profile_after_failure(self):
        offer = self.offer()
        base = self.root / "versions/base"
        (base / "natives").mkdir(parents=True)
        with (
            patch("modsync.minecraft_open", return_value=False),
            patch("tl_profile.base_version", return_value=({}, base / "game.jar")),
            patch("tox_mod_files.download", return_value="Обрыв связи"),
            patch("publish_mods.modrinth_version") as external,
            patch("tl_profile.install") as install,
        ):
            with self.assertRaisesRegex(ValueError, "Обрыв связи"):
                friend_packs.install(Mock(), self.root, offer, threading.Event(), Mock())
            external.assert_not_called()
            install.assert_not_called()

    def test_corrupted_download_cannot_reach_profile(self):
        offer = self.offer()
        (self.root / "versions").mkdir()

        def altered(worker, peer, ref, digest, path, cancelled, progress):
            payload = (self.root / path.name).read_bytes()
            path.write_bytes(b"!" + payload[1:])

        with (
            patch("modsync.minecraft_open", return_value=False),
            patch("tox_mod_files.download", side_effect=altered),
            self.assertRaisesRegex(ValueError, "контрольная сумма"),
        ):
            friend_packs.install(Mock(), self.root, offer, threading.Event(), Mock())
        self.assertFalse(list((self.root / "versions").iterdir()))

    def test_cancellation_before_final_rename_removes_staging(self):
        import mc_client
        import mc_runtime

        versions = self.root / "versions"
        versions.mkdir()
        stage = self.root / "stage"
        (stage / "mods").mkdir(parents=True)
        (stage / "mods/reef.jar").write_bytes(jar("reef", "1"))
        cancelled = Mock(side_effect=[False, True])
        with self.assertRaisesRegex(ValueError, "отменена"):
            mc_client.install_profile(self.root, stage, mc_runtime.DEFAULT, cancelled=cancelled)
        self.assertFalse(list(versions.iterdir()))

    @unittest.skipUnless(os.getenv("FKAE_TEST_LOOPBACK") == "1", "requires local c-toxcore")
    def test_native_transfer_and_isolated_install(self):
        # Signalling uses the two in-memory directories. Files travel over real Tox UDP.
        with self.paths[0].open("ab") as stream:
            stream.write(b"x" * 32000)
        offer = self.offer()
        ref = offer["id"]
        cancelled = threading.Event()
        self.guest.command("bundleAccept", self.sender, ref, cancelled)
        lib = tox_native.library()
        a = self.host.mod_files.node = tox_native.FilePeer(lib)
        b = self.guest.mod_files.node = tox_native.FilePeer(lib)
        a.connect = lambda: a.bootstrap(b)
        b.connect = lambda: b.bootstrap(a)
        a.connect()
        b.connect()
        base = self.root / "versions/base"
        (base / "natives").mkdir(parents=True)
        (base / "natives/local.dll").write_bytes(b"native")
        game = base / "base.jar"
        game.write_bytes(b"local game")
        old = base / "mods/personal.jar"
        old.parent.mkdir()
        old.write_bytes(b"personal")
        profile = {
            "libraries": [{"name": "net.minecraftforge:fmlearlydisplay:1"}],
            "arguments": {
                "game": [{"values": [s]} for s in ["--gameDir", "old", "--launchTarget"]],
                "jvm": [{"values": ["-Djava.net.preferIPv6Addresses=system"]}],
            },
        }
        forge = {"libraries": [], "arguments": {"game": [], "jvm": []}}
        actions = queue.SimpleQueue()
        worker = Mock()
        worker.submit.side_effect = lambda *args: actions.put(args)
        with (
            patch("modsync.minecraft_open", return_value=False),
            patch("tl_profile.base_version", return_value=(profile, game)),
            patch("tl_profile.forge_libraries", return_value=forge),
            patch("publish_mods.modrinth_version", side_effect=AssertionError),
            ThreadPoolExecutor(1) as pool,
        ):
            result = pool.submit(friend_packs.install, worker, self.root, offer, cancelled, Mock())
            deadline = time.monotonic() + 60
            try:
                while not result.done() and time.monotonic() < deadline:
                    while not actions.empty():
                        self.guest.command(*actions.get_nowait())
                    self.host.tick()
                    self.guest.tick()
                    time.sleep(0.01)
                folder = result.result(timeout=1)
            finally:
                cancelled.set()
                worker.is_alive.return_value = False
        self.assertNotEqual(base, folder)
        self.assertEqual(old.read_bytes(), b"personal")
        self.assertEqual((folder / "natives/local.dll").read_bytes(), b"native")
        self.assertEqual(sorted((folder / "mods").iterdir()), sorted(folder / "mods" / p.name for p in self.paths))
        for name, digest, _ in offer["mods"]:
            self.assertEqual(hashlib.sha512((folder / "mods" / name).read_bytes()).hexdigest(), digest)
        self.guest.command("bundleComplete", ref, True, folder.name)
        self.assertEqual(self.host.snapshot()["bundles"][0]["state"], "done")
        self.assertIsNone(self.host.mod_files.upload_sources(self.peer, ref))
