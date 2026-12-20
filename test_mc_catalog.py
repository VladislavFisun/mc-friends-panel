"""Version discovery, verified artifacts and isolated downloads. No external I/O."""

import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import desktop_packs
import desktop_state
import mc_catalog as cat
import mc_install as install
import mc_runtime as mc
import modsync

FABRIC = mc.Runtime("26.3", "Fabric", "0.19.5", 25)


def file_info(data=b"relay"):
    return {
        "filename": "e4mc-fabric-test.jar",
        "primary": True,
        "url": "https://cdn.modrinth.com/data/qANg5Jrr/versions/example/e4mc-fabric-test.jar",
        "hashes": {"sha512": hashlib.sha512(data).hexdigest()},
    }


def listing():
    mojang = {
        "versions": [
            {"id": "26.3", "type": "release"},
            {"id": "26.4", "type": "snapshot"},
        ]
    }
    tl = {
        "versions": [
            {"id": s}
            for s in (
                "Forge 26.3",
                "Fabric 26.3",
                "FabricSodium 26.3",
                "OptiFine 26.3",
                "Fabric 26.4",
            )
        ]
    }
    v = dict(
        date_published="2026-01-01",
        version_type="release",
        version_number="6.2.3",
        loaders=["fabric"],
        game_versions=["26.3", "26.4"],
        files=[file_info()],
    )
    releases = [
        v,
        dict(v, loaders=["forge"], version_type="beta"),
        dict(v, loaders=["neoforge"]),
    ]
    return cat.match_catalog(
        mojang, tl, releases, {"26.3": "26.3.0.119"}, lambda *args: FABRIC
    )


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"

    def test_exact_loader_and_release_intersection(self):
        data = listing()
        self.assertEqual(len(data["checked"]), 5)
        self.assertEqual(data["gameCount"], 1)
        self.assertEqual(
            [r["runtime"][1] for r in data["rows"]], ["Fabric", "NeoForge"]
        )
        self.assertTrue(data["checked"][0]["reason"])
        self.assertEqual(data["checked"][1]["id"], data["checked"][2]["id"])
        self.assertNotIn("cdn.modrinth", json.dumps(cat.view(data)))
        self.assertEqual(
            cat.neoforge_versions(
                b"<metadata><versioning><versions><version>21.1.12</version>"
                b"<version>21.1.99-beta</version><version>26.3.0.99</version></versions></versioning></metadata>"
            ),
            {"1.21.1": "21.1.12", "26.3": "26.3.0.99"},
        )

    def test_local_qa_requires_exact_runtime_and_relay_pin(self):
        rows = [
            dict(id=key, runtime=list(runtime), relay=relay, source="test",
                 file={"hashes": {"sha512": digest}})
            for key, (runtime, relay, digest) in cat.LOCAL_QA.items()
        ]
        data = dict(listing(), rows=[*rows, dict(rows[0], id="other"),
                                   dict(rows[0], runtime=["1.20.1", "Fabric", "0.16.14", 17]),
                                   dict(rows[1], runtime=["1.21.1", "NeoForge", "21.1.172", 21]),
                                   dict(rows[0], relay="new-release"),
                                   dict(rows[1], file={"hashes": {"sha512": "0" * 128}}),
                                   dict(rows[1], file=None)])
        self.assertEqual([r["localQA"] for r in cat.view(data)["rows"]],
                         [True, True, False, False, False, False, False, False])

    def test_cached_catalog_survives_outage(self):
        with (
            patch.object(cat, "CACHE", self.root / "list.json"),
            patch.object(cat, "scan", return_value=listing()) as scan,
        ):
            first = cat.catalog()
            self.assertEqual(cat.catalog(), first)
            scan.assert_called_once()
            scan.side_effect = OSError("offline")
            self.assertIn("warning", cat.catalog(True))
            self.assertEqual(cat.catalog(), first)

    def test_263_adapter_requires_exact_publisher_file_and_verified_agent(self):
        for rt in (FABRIC, mc.Runtime("26.3", "NeoForge", "26.3.0.119", 25)):
            release = install.relay_263(rt)
            path = self.root / release["filename"]
            path.write_bytes(b"unexpected content")
            row = dict(runtime=rt.wire(), file=release)
            self.assertFalse(cat.local_only(row))
            with self.assertRaisesRegex(ValueError, "несовместима"):
                install.relay_arguments(rt, path)
            self.assertEqual(install.relay_arguments(mc.DEFAULT, path), [])
            self.assertEqual(install.relay_arguments(rt, None), [])
            real = install.digest
            with patch.object(install, "digest", side_effect=lambda p, alg:
                              release["hashes"]["sha512"] if p == path else real(p, alg)):
                args = install.relay_arguments(rt, path)
                self.assertEqual(len(args), 1)
                self.assertTrue(args[0].endswith("e4mc-263.jar"))
                with patch.object(install, "ADAPTER_SHA256", "0" * 64):
                    with self.assertRaisesRegex(ValueError, "e4mc-263.jar"):
                        install.relay_arguments(rt, path)

    def test_upgrade_preserves_existing_relay_config_and_mods(self):
        config = self.root / "config/e4mc/e4mc.toml"
        config.parent.mkdir(parents=True)
        config.write_text("hostEnabled = false\n# custom\n")
        with patch.object(install, "relay", return_value=True) as relay:
            install.add_relay_263(FABRIC, self.root)
            relay.assert_called_once_with(FABRIC, self.root, release=install.relay_263(FABRIC))
            self.assertIn("# custom", config.read_text())
            existing = self.root / "mods/e4mc-custom.jar"
            existing.write_bytes(b"existing")
            with self.assertRaises(ValueError):
                install.add_relay_263(FABRIC, self.root)
            self.assertEqual(existing.read_bytes(), b"existing")
            relay.assert_called_once()

    def test_incompatible_relay_is_excluded_before_creating_profile(self):
        for loader, filename in [
            ("Fabric", "e4mc-fabric-6.2.3-modern.jar"),
            ("NeoForge", "e4mc-neoforge-6.2.3.jar"),
        ]:
            data = listing()
            row = next(r for r in data["rows"] if r["runtime"][1] == loader)
            row["file"] = dict(row["file"], filename=filename)
            self.assertTrue(cat.local_only(row))
            with (
                patch.object(install, "java", return_value="java"),
                patch.object(install, "relay") as relay,
                patch.object(install, "template"),
                patch.object(cat.mc_client, "install"),
            ):
                profile = cat.create(self.home, row, loader, lambda _: None)
            relay.assert_not_called()
            self.assertEqual(mc.read_json(profile / ".fkae-catalog.json"), {"localOnly": True})

    def test_short_pin_and_old_cache_are_both_readable(self):
        digest = "f" * 128
        with patch.object(install, "CACHE", self.root / ("cache" * 8)):
            path = install.relay_pin(FABRIC, digest)
            self.assertLess(len(path.name), 80)
            old = install.files.io_path(install.CACHE / "relays" / (FABRIC.key + "-" + digest + ".json"))
            try:
                modsync.atomic(old, {"old": True})
                self.assertEqual(install.relay_pin(FABRIC, digest, legacy=True), old)
                modsync.atomic(path, {"old": False})
                self.assertEqual(install.relay_pin(FABRIC, digest, legacy=True), path)
            finally:
                old.unlink(missing_ok=True)

    def test_no_profile_after_failure_or_invalid_name(self):
        for name in ("..", "x/y", "x\\y", "CON", "C:foo", "a.", "", " "):
            with self.assertRaises(ValueError):
                cat.destination(self.home, name)
        with (
            patch.object(install, "java", return_value="java"),
            patch.object(install, "relay", return_value=None),
        ):
            with self.assertRaisesRegex(ValueError, "e4mc"):
                cat.create(self.home, listing()["rows"][0], "New", lambda _: None)
        self.assertFalse(cat.destination(self.home, "New").exists())

    def test_generated_profile_pins_server_relay_without_copying_into_client(self):
        lib = desktop_state.Library(self.root / "server", self.home)
        lib.base.mkdir()
        (lib.base / "server.properties").write_text("level-name=world")
        template = self.root / "template"
        template.mkdir()
        (template / "server.jar").write_bytes(b"test")
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr(
                "fabric.mod.json", json.dumps(dict(id="e4mc", version="6.2.3"))
            )
        artifact = self.root / "relay.jar"
        artifact.write_bytes(data.getvalue())
        info = file_info(data.getvalue())
        row = dict(listing()["rows"][0], file=info)
        original = install.modrinth_file
        with (
            patch.object(install, "CACHE", self.root / "cache"),
            patch.object(install, "java", return_value="java"),
            patch.object(install, "template", return_value=template),
            patch.object(install, "download", return_value=artifact),
            patch.object(cat.mc_client, "install") as client,
            patch.object(
                install, "modrinth_file", wraps=install.modrinth_file
            ) as fetch,
        ):

            def get_file(rt, project, prefix, release=None):
                if project == "fabric-api":
                    return api, api.name
                return original(rt, project, prefix, release)

            api = self.root / "fabric-api.jar"
            with zipfile.ZipFile(api, "w") as archive:
                archive.writestr(
                    "fabric.mod.json", json.dumps(dict(id="fabric-api", version="1"))
                )
            fetch.side_effect = get_file
            pack = cat.create(self.home, row, "Моя игра", lambda _: None)
            client.assert_called_once_with(FABRIC, "java")
            self.assertEqual(mc.detect(pack, legacy=False), FABRIC)
            self.assertEqual(desktop_packs.jars(pack), [])
            key = lib.add_pack(pack.parent, pack.name)
            with self.assertRaisesRegex(ValueError, "уже есть"):
                cat.create(self.home, row, pack.name, lambda _: None)
            selection = dict(
                id=key,
                mods=[],
                revision=desktop_packs.revision([]),
                runtime=FABRIC.wire(),
            )
            world = lib.create("main", "Test", 0, False, selection)
            lib.refresh()
            self.assertTrue(lib.describe(world)["relay"])
            self.assertEqual(
                modsync.sha(install.relay_file(lib.server(world))),
                info["hashes"]["sha512"],
            )
            self.assertEqual(desktop_packs.jars(pack), [])
            lib.remove_pack(key)
            self.assertTrue(pack.exists())

    def test_profile_label_cannot_override_descriptor(self):
        with patch.object(
            cat,
            "tl_json",
            return_value={
                "inheritsFrom": "1.20.1",
                "libraries": [{"name": "net.fabricmc:fabric-loader:0.17.2"}],
            },
        ):
            with self.assertRaisesRegex(ValueError, "расходится"):
                cat.profile_version("26.3", "Fabric")
