"""Use local Git and a directory instead of writing to the shared world."""

import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import cloud_sync as sync
import files
import tl_profile as tl
import world_pack as pack
from test_cloud import Storage


class PackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        repo = self.root / "git"
        sync.run(["git", "init", "--bare", repo])
        self.a, self.b = (sync.Session(self.root / n, str(repo), Storage(self.root)) for n in ("a", "b"))
        self.profile = self.root / "profile"
        self.game = self.root / "game"
        for folder in (self.a.server, self.b.server, self.profile):
            (folder / "mods").mkdir(parents=True)
            (folder / "config/e4mc").mkdir(parents=True)
            (folder / "config/e4mc/e4mc.toml").write_text("private")
            (folder / "config/token.json").write_text("private")
        for host in (self.a, self.b):
            sync.write_json(host.server / "whitelist.json", [])
            (host.server / "mods" / files.RELAY).write_bytes(b"relay")
        relay = patch.object(pack, "RELAY_HASH", tl.hash_file(self.a.server / "mods" / files.RELAY))
        relay.start()
        self.addCleanup(relay.stop)
        self.a.take("Host")
        (self.a.server / "world").mkdir()
        (self.a.server / "world/level.dat").write_bytes(b"my world")
        self.a.publish()
        for src, filename in [
            (self.a.server, "common.jar"),
            (self.a.server, "backend.jar"),
            (self.profile, "graphic.jar"),
        ]:
            with zipfile.ZipFile(src / "mods" / filename, "w") as z:
                z.writestr("test", filename)
        (self.profile / "options.txt").write_text("lang:ru_ru\nlastServer:private\n")
        (self.profile / "config/graphic.toml").write_text("x=true")
        (self.a.server / "config/backend.toml").write_text("setting=42")
        self.paths = pack.collect(self.profile, self.a.server, {"backend.jar"})
        self.state = pack.publish(self.a, self.paths)

    def test_published_server_and_copy_while_busy(self):
        self.assertNotIn("client/mods/backend.jar", self.paths)
        self.assertNotIn("client/config/token.json", self.paths)
        self.assertNotIn("server/config/e4mc/e4mc.toml", self.paths)
        extra = self.b.server / "mods/extra.jar"
        extra.write_bytes(b"keep")

        def install(root, client, world=None, number=None):
            self.assertEqual(root, self.game)
            self.assertEqual(
                {p.name for p in (client / "mods").iterdir()},
                {"common.jar", "graphic.jar"},
            )
            self.assertEqual((client / "options.txt").read_text(), "lang:ru_ru\n")
            self.assertEqual((client / "config/graphic.toml").read_text(), "x=true")
            if world:
                self.assertEqual((world / "level.dat").read_bytes(), b"my world")
                self.assertEqual(number, 1)
            return root / "version"

        with patch.object(tl, "install", side_effect=install) as installed:
            before = self.b.take("Friend", game_root=self.game)
            copy = self.a.copy_latest(self.game)
            self.assertEqual(copy["owner"], before["owner"])
            self.assertFalse(self.a.ticket.exists())
            self.assertEqual(installed.call_count, 2)
        self.assertEqual(sync.mods(self.b.server), self.state["mods"])
        self.assertEqual((self.b.server / "config/backend.toml").read_text(), "setting=42")
        self.assertEqual((self.b.server / "config/e4mc/e4mc.toml").read_text(), "private")
        self.assertEqual(
            next((self.b.node / "history").glob("*/mods/extra.jar")).read_bytes(),
            b"keep",
        )
        newer = self.b.publish()
        self.assertEqual(newer["pack"], self.state["pack"])
        self.assertEqual(newer["version"], 2)

    def test_tamper_does_not_replace_server_or_hold_ticket(self):
        (self.root / ("pack-" + self.state["pack"] + ".zip")).write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "сумма"):
            self.b.take("Friend", game_root=self.game)
        self.assertIsNone(self.a.status()["owner"])
        self.assertFalse(self.b.ticket.exists())
        self.assertFalse(self.game.exists())
        self.assertFalse((self.b.server / "world").exists())

    def test_failed_install_keeps_original(self):
        (self.b.server / "world").mkdir()
        old = self.b.server / "world/level.dat"
        old.write_bytes(b"old")
        with (
            patch.object(tl, "install", side_effect=ValueError("incomplete")),
            self.assertRaisesRegex(ValueError, "incomplete"),
        ):
            self.b.take("Friend", game_root=self.game)
        self.assertEqual(old.read_bytes(), b"old")
        self.assertIsNone(self.a.status()["owner"])

    def test_no_traversal_or_extra_executables(self):
        for name in (
            "client/mods/../file.jar",
            "server/config/e4mc/e4mc.toml",
            "client/mods/a.exe",
            "server/mods/e4mc.jar",
            "client/config/CON.toml",
            "client/mods/Foo.jar:stream.jar",
            "client/config/link\\file.toml",
            "client/versions/hack.json",
            "client/config/fingerprint.json",
        ):
            self.assertFalse(pack.allowed(name), name)


class ProfileTest(unittest.TestCase):
    def test_separate_profiles(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "versions").mkdir()
            (root / "client/mods").mkdir(parents=True)
            (root / "world").mkdir()
            (root / "world/level.dat").write_bytes(b"level")
            jar = root / "base.jar"
            jar.write_bytes(b"client")

            def base(_):
                return {
                    "libraries": [{"name": "net.minecraftforge:fmlearlydisplay:old"}],
                    "arguments": {
                        "game": [{"values": [v]} for v in ("--gameDir", "old", "--launchTarget")],
                        "jvm": [{"values": ["-Djava.net.preferIPv6Addresses=system"]}],
                    },
                }, jar

            info = json.loads((files.ROOT / "forge_tl.json").read_text("utf8"))
            with (
                patch.object(tl, "base_version", side_effect=base),
                patch.object(tl, "forge_libraries", return_value=info),
            ):
                a = tl.install(root, root / "client", root / "world", 5)
                (a / "saves/FKAE-5/level.dat").write_bytes(b"edited")
                b = tl.install(root, root / "client", root / "world", 5)
                self.assertNotEqual(a, b)
                self.assertEqual((a / "saves/FKAE-5/level.dat").read_bytes(), b"edited")
                data = json.loads((b / (b.name + ".json")).read_text("utf8"))
                self.assertEqual(data["id"], b.name)
                self.assertEqual(data["arguments"]["game"][1]["values"], [str(b)])
                self.assertIn(
                    "47.4.32",
                    [v for arg in data["arguments"]["game"] for v in arg["values"]],
                )
