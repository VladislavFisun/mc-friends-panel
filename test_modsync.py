"""Isolated Windows tests. No network, user documents, Java, or Drive writes."""

import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import modsync as ms
import publish_mods as pub


def jar(mod, version, requires=""):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(
            "META-INF/mods.toml", f'[[mods]]\nmodId="{mod}"\nversion="{version}"\n' + requires
        )
    return data.getvalue()


class SyncTests(unittest.TestCase):
    def setUp(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.game = self.root / "профиль"
        self.folder = self.game / "mods"
        self.folder.mkdir(parents=True)
        self.key = Ed25519PrivateKey.generate()
        self.public = pub.public_key(self.key)
        self.cache = {}
        self.personal = {
            "mods/local.jar": jar("local", "1"),
            "config/abc.toml": b"custom=true",
            "options.txt": b"test",
            "shaderpacks/own.zip": b"own",
            "saves/map/level.dat": b"saved",
        }
        for path, content in self.personal.items():
            f = self.game / path
            f.parent.mkdir(exist_ok=True, parents=True)
            f.write_bytes(content)

    def tearDown(self):
        for path, contents in self.personal.items():
            self.assertEqual((self.game / path).read_bytes(), contents)

    def release(self, number, *versions):
        paths = []
        staging = self.root / str(number)
        staging.mkdir(exist_ok=True)
        for name, mod, version in versions:
            f = staging / name
            f.write_bytes(jar(mod, version))
            paths.append(f)

        def lookup(path):
            h = ms.sha(path)
            self.cache[h] = path.read_bytes()
            return dict(
                project=path.name,
                name=path.name,
                sha512=h,
                size=path.stat().st_size,
                url=f"https://cdn.modrinth.com/data/id/versions/version/{path.name}",
            )

        return pub.build(paths, paths, number, self.key, lookup=lookup)

    def get(self, item, dest):
        dest.write_bytes(self.cache[item["sha512"]])

    def apply(self, release, **kwargs):
        return ms.sync_profile(
            self.game,
            ms.verify(release, self.public),
            self.public,
            kwargs.get("fetch", self.get),
            kwargs.get("running", lambda: False),
        )

    def test_install_upgrade_remove_and_replay(self):
        first = self.release(1, ("a.jar", "foo", "1"))
        second = self.release(2, ("b.jar", "foo", "2"))
        self.assertEqual(self.apply(first), (1, 0))
        self.assertEqual(self.apply(first), (0, 0))
        self.assertEqual(self.apply(second), (1, 1))
        self.assertFalse((self.folder / "a.jar").exists())
        self.assertEqual(ms.metadata(self.folder / "b.jar")[0]["foo"], "2")
        self.assertTrue(list((self.game / ".fkae/history").glob("*/a.jar")))
        self.assertEqual(self.apply(self.release(3)), (0, 1))
        with self.assertRaisesRegex(ValueError, "старая"):
            self.apply(first)

    def test_unmanaged_same_name_different_contents_or_mod_id(self):
        with self.assertRaisesRegex(ValueError, "Личный файл"):
            self.apply(self.release(1, ("local.jar", "newmod", "2")))
        with self.assertRaisesRegex(ValueError, "конфликтует"):
            self.apply(self.release(1, ("different.jar", "local", "3")))

    def test_identical_local_never_taken_over(self):
        f = self.release(1, ("local.jar", "local", "1"))
        f["pack"]["mods"][0]["sha512"] = ms.sha(self.folder / "local.jar")
        f["signature"] = self.key.sign(ms.canonical(f["pack"])).hex()
        self.assertEqual(self.apply(f), (0, 0))
        self.assertEqual(self.apply(self.release(2)), (0, 0))

    def test_manually_changed_mod_or_bad_download(self):
        first = self.release(1, ("a.jar", "a", "1"))
        self.apply(first)
        installed = self.folder / "a.jar"
        content = installed.read_bytes()
        with self.assertRaisesRegex(ValueError, "сумма"):
            self.apply(self.release(2, ("a.jar", "a", "2")), fetch=lambda _, f: f.write_bytes(b"bad"))
        self.assertEqual(installed.read_bytes(), content)
        installed.write_bytes(b"user version")
        with self.assertRaisesRegex(ValueError, "вручную"):
            self.apply(self.release(3))
        self.assertEqual(installed.read_bytes(), b"user version")

    def test_locked_game_and_concurrent_update(self):
        first = self.release(1, ("a.jar", "a", "1"))
        for running in (lambda: True, iter([False, True]).__next__):
            with self.assertRaisesRegex(RuntimeError, "Minecraft"):
                self.apply(first, running=running)
        with ms.locked(self.game / ".fkae"), self.assertRaises(RuntimeError):
            self.apply(first)
        self.assertFalse((self.folder / "a.jar").exists())

    def test_interrupted_commit_rolls_back(self):
        self.apply(self.release(1, ("a.jar", "a", "1")))
        new = self.release(2, ("a.jar", "a", "2"), ("b.jar", "b", "1"))
        orig = ms.atomic

        def fail(dest, value):
            if dest.name == "installed.json":
                raise OSError("no space")
            orig(dest, value)

        with patch.object(ms, "atomic", side_effect=fail), self.assertRaises(OSError):
            self.apply(new)
        self.assertEqual(ms.metadata(self.folder / "a.jar")[0]["a"], "1")
        self.assertFalse((self.folder / "b.jar").exists())
        self.assertEqual(self.apply(new), (2, 1))

    def test_signature_path_and_host(self):
        release = self.release(1, ("a.jar", "a", "1"))
        release["pack"]["version"] = 2
        with self.assertRaisesRegex(ValueError, "Подпись"):
            self.apply(release)
        for path in ["../bad.jar", "name.jar:other.jar", "CON.jar", r"C:\bad.jar", "bad.exe"]:
            with self.assertRaises(ValueError):
                ms.filename(path)
        with self.assertRaises(ValueError):
            ms.valid_url("https://cdn.modrinth.com.example.com/data/a/versions/b/c.jar")

    def test_mandatory_dependencies(self):
        path = self.root / "example.jar"
        path.write_bytes(
            jar(
                "example",
                "1",
                '[[dependencies.example]]\nmodId="lib"\nmandatory=true\nside="CLIENT"\nversionRange="[2,3)"',
            )
        )
        ms.inspect_mods([path], "SERVER")
        with self.assertRaisesRegex(ValueError, "lib"):
            ms.inspect_mods([path], "CLIENT")
        dep = self.root / "lib.jar"
        dep.write_bytes(jar("lib", "1.2"))
        with self.assertRaises(ValueError):
            ms.inspect_mods([path, dep], "CLIENT")
        dep.write_bytes(jar("lib", "2.1"))
        ms.inspect_mods([path, dep], "CLIENT")

    def test_embedded_forge_dependency_must_be_declared_and_compatible(self):
        path = self.root / "example.jar"
        nested = "META-INF/jarjar/lib.jar"
        for declared, version, ok in [(False, "2", False), (True, "1", False), (True, "2", True)]:
            path.write_bytes(jar(
                "example", "1",
                '[[dependencies.example]]\nmodId="lib"\nmandatory=true\nversionRange="[2,3)"',
            ))
            with zipfile.ZipFile(path, "a") as archive:
                archive.writestr(nested, jar("lib", version))
                if declared:
                    archive.writestr(
                        "META-INF/jarjar/metadata.json", json.dumps({"jars": [{"path": nested}]})
                    )
            if ok:
                ms.inspect_mods([path], "SERVER")
            else:
                with self.assertRaisesRegex(ValueError, "lib"):
                    ms.inspect_mods([path], "SERVER")

    def test_profile_and_private_source(self):
        props = self.root / ".tlauncher/tlauncher-2.0.properties"
        props.parent.mkdir()
        props.write_text(r"minecraft.gamedir=D\:\\minecraft", "utf8")
        with patch.dict(os.environ, APPDATA=str(self.root)):
            self.assertEqual(ms.detect_profile(), Path("D:/minecraft/versions/F.K.A.E"))
        path = self.root / "fkae.json"
        path.write_text(json.dumps(self.release(1)), "utf8")
        self.assertEqual(ms.read_channel({"key": self.public}, path)["version"], 1)

    def test_private_key_excluded_and_repeat_publish_is_idempotent(self):
        base = self.root / "base"
        mods = base / "server/mods"
        mods.mkdir(parents=True)
        f = mods / "a.jar"
        f.write_bytes(jar("foo", "1"))
        manifest = self.release(1, ("a.jar", "foo", "1"))["pack"]["mods"][0]
        drive = {}

        def fake(cmd, *args):
            if cmd == "copyto":
                drive["data"] = Path(args[0]).read_text("utf8")
            if cmd == "cat":
                return drive["data"]
            if cmd == "lsjson":
                return json.dumps([{"ID": "drive123456789"}] if drive else [])

        home = base / "cloud-local/packs"
        with (
            patch.multiple(
                pub,
                HOME=home,
                CHANNEL=home / "channel.json",
                CURRENT=home / "fkae.json",
                PROFILE=home / "preferences.json",
                SECRET=base / "owner.key",
                remote=fake,
                entry=lambda p: manifest,
            ),
            patch.object(pub.files, "ROOT", base),
            patch.object(pub.files, "SERVER", mods.parent),
            patch.object(pub.files, "MODS", mods),
            patch.object(pub.files, "BACKUPS", base / "backups"),
            patch.object(pub.sync, "DATA", home),
        ):
            self.assertEqual(pub.publish([f])["version"], 1)
            self.assertEqual(pub.publish([f])["version"], 1)
            (mods.parent / "world").mkdir()
            (mods.parent / "world/level.dat").write_bytes(b"test")
            with zipfile.ZipFile(pub.files.backup()) as archive:
                self.assertEqual(json.loads(archive.read("fkae.json"))["pack"]["version"], 1)
            self.assertEqual(pub.publish([])["version"], 2)
            self.assertIsNone(pub.matching_release())
            pub.preferences(private=[f.name])
            self.assertEqual(pub.matching_release()["pack"]["version"], 2)
            self.assertNotIn((base / "owner.key").read_bytes().hex(), drive["data"])
            self.assertNotIn(str(self.root), drive["data"])
