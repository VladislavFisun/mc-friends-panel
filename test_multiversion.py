"""Offline contract tests. Official publishers are never contacted by this suite."""

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import cloud_sync
import desktop_packs
import desktop_state
import files
import game_client
import invite_pack
import join_compat
import mc_client
import mc_install
import mc_runtime as mc
import mc_status
import modsync


FABRIC = mc.Runtime("1.21.1", "Fabric", "0.16.14", 21)
NEW_FORGE = mc.Runtime("26.3", "Forge", "66.1.9", 25)


class MultiTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.profile = self.root / "versions/New"
        self.profile.mkdir(parents=True)
        self.meta = self.profile / "New.json"
        self.base = self.root / "server"
        self.base.mkdir()
        (self.base / "server.properties").write_text(
            "server-ip=127.0.0.1\nserver-port=25565\nlevel-name=world\nwhite-list=true\nenforce-whitelist=true\n"
        )
        (self.base / "libraries").mkdir()
        (self.base / "libraries/stale").touch()
        self.library = desktop_state.Library(self.base, self.root / "home")

    def test_loopback_ports_and_address_validation(self):
        mc.record(self.profile, FABRIC)
        with patch("modsync.minecraft_open", return_value=False), patch("mc_client.command") as cmd:
            game_client.prepare(self.profile, "Player", "127.0.0.1:25577", FABRIC)
            self.assertEqual(cmd.call_args.args[2], "127.0.0.1:25577")
            for bad in ("127.0.0.1:0", "127.0.0.1:65536", "127.0.0.1:1 abc", "192.168.1.1:25565"):
                with self.assertRaises(ValueError):
                    game_client.prepare(self.profile, "Player", bad, FABRIC)
            cmd.assert_called_once()

    def test_quilt_aliases_and_nested_loader_requirements(self):
        self.assertTrue(modsync.predicate_matches("2.9.9", "^2.0.0"))
        self.assertFalse(modsync.predicate_matches("3.0.0", "^2.0.0"))
        self.assertFalse(modsync.predicate_matches("2.2.0", "~2.1.0"))
        old = mc.Runtime("1.19.4", "Quilt", "0.18.5", 17)
        new = mc.Runtime("1.19.4", "Quilt", "0.30.2", 17)
        nested = io.BytesIO()
        with zipfile.ZipFile(nested, "w") as archive:
            archive.writestr("quilt.mod.json", json.dumps({"quilt_loader": {
                "id": "qsl", "version": "1.0", "depends": [{"id": "quilt_loader", "versions": ">=0.18.10"}]
            }}))
        jar = self.root / "outer.jar"
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr("quilt.mod.json", json.dumps({"quilt_loader": {
                "id": "api", "version": "9.0.0", "jars": ["lib.jar"],
                "provides": [{"id": "alias", "version": "2.1.0"}]
            }}))
            archive.writestr("lib.jar", nested.getvalue())
        with self.assertRaisesRegex(ValueError, "0.18.10"):
            modsync.inspect_mods([jar], "SERVER", runtime=old)
        self.assertEqual(modsync.inspect_mods([jar], "SERVER", runtime=new)["alias"], "2.1.0")

    def test_readiness_uses_installed_protocol_without_forge_data(self):
        mc.record(self.base, FABRIC)
        with zipfile.ZipFile(self.base / "server.jar", "w") as archive:
            archive.writestr(
                "version.json", json.dumps({"id": "1.21.1", "protocol_version": 767})
            )
        with (
            patch("mc_status.socket.create_connection") as connect,
            patch("mc_status.os.urandom", return_value=b"12345678"),
        ):
            sock = connect.return_value.__enter__.return_value
            for protocol in (767, 763):
                payload = json.dumps(
                    {
                        "version": {"name": "1.21.1", "protocol": protocol},
                        "players": {"online": 2, "max": 8},
                    }
                ).encode()
                frame = mc_status.string(b"\0" + mc_status.string(payload))
                sock.makefile.return_value = io.BytesIO(frame + b"\x09\x0112345678")
                if protocol == 767:
                    self.assertIn("2/8", mc_status.ping(server=self.base))
                    self.assertIn(
                        mc_status.varint(767), sock.sendall.call_args_list[0].args[0]
                    )
                else:
                    with self.assertRaisesRegex(ValueError, "версия"):
                        mc_status.ping(server=self.base)

    def test_no_guessing_from_mods_folder(self):
        (self.profile / "mods").mkdir()
        view = desktop_packs.preview(self.profile)
        self.assertIn("нет описания версии", view["error"])
        self.assertIsNone(view["runtime"])
        key = self.library.add_pack(self.profile.parent, self.profile.name)
        with self.assertRaisesRegex(ValueError, "нет описания версии"):
            self.library.create(
                "main",
                "Unknown",
                0,
                False,
                dict(id=key, revision=view["revision"], mods=[]),
            )

    def test_detect_all_loaders_and_jvm(self):
        for name, runtime in [
            ("net.minecraftforge:forge:26.3-66.1.9:universal", NEW_FORGE),
            (
                "net.minecraftforge:fmlloader:1.20.1-47.4.10",
                mc.Runtime("1.20.1", "Forge", "47.4.10", 17),
            ),
            (
                "net.neoforged:neoforge:21.1.172",
                mc.Runtime("1.21.1", "NeoForge", "21.1.172", 21),
            ),
            ("net.fabricmc:fabric-loader:0.16.14", FABRIC),
            (
                "org.quiltmc:quilt-loader:0.27.1",
                mc.Runtime("1.20.1", "Quilt", "0.27.1", 17),
            ),
        ]:
            with self.subTest(name=name):
                self.meta.write_text(
                    json.dumps(
                        {
                            "inheritsFrom": runtime.game,
                            "libraries": [{"name": name}],
                            "javaVersion": {"majorVersion": float(runtime.java)},
                        }
                    )
                )
                self.assertEqual(mc.detect(self.profile), runtime)
                self.assertEqual(
                    desktop_packs.preview(self.profile)["runtime"], runtime.wire()
                )
                self.assertEqual(
                    join_compat.check_host(runtime.wire(), runtime.game), runtime
                )
        self.assertEqual(mc.server(self.base), mc.DEFAULT)
        self.assertEqual(mc.java_major("1.20.5"), 21)
        with self.assertRaises(ValueError):
            mc.detect(self.root / "unknown", legacy=False)

    def test_untrusted_or_stale_descriptor_is_refused(self):
        for env in (
            ["1.21.1", "Forge", "../2.0", 21],
            ["1.21.1", "Forge", "1.0", 17],
            ["1.21.1", "Fabric", "0.16.14", 20],
            ["1.21.1", "Vanilla", "1.20.1", 21],
            ["1.21.1", "Quilt", "-javaagent:bad", 21],
            ["1.21.1", "Quilt", "0.27.1", True],
        ):
            with self.assertRaises(ValueError):
                join_compat.check_host(env, "1.21.1")
        with self.assertRaises(ValueError):
            join_compat.check_host(NEW_FORGE.wire(), FABRIC.game)
        with self.assertRaises(ValueError):
            FABRIC.match(mc.Runtime("1.21.1", "Fabric", "0.16.10", 21))

    def test_vanilla_creation_clone_and_launch(self):
        rt = mc.Runtime("1.21.1", "Vanilla", "1.21.1", 21)
        self.meta.write_text(
            json.dumps({"id": rt.game, "mainClass": "net.minecraft.client.main.Main"})
        )
        self.assertFalse((self.profile / "mods").exists())
        key = self.library.add_pack(self.profile.parent, self.profile.name)
        temp = self.root / "template"
        temp.mkdir()
        (temp / "server.jar").write_bytes(b"vanilla")
        with patch("mc_install.template", return_value=temp) as template:
            world = self.library.create(
                "main",
                "New",
                0,
                False,
                dict(
                    id=key,
                    mods=[],
                    revision=desktop_packs.revision([]),
                    runtime=rt.wire(),
                ),
            )
            template.assert_called_once_with(rt)
        self.library.refresh()
        self.assertFalse(self.library.describe(world)["relay"])
        server = self.library.server(world)
        self.assertFalse((server / "libraries/stale").exists())
        self.assertEqual(mc.server(server), rt)
        (server / "world").mkdir()
        (server / "world/level.dat").write_bytes(b"save")
        clone = self.library.create(world, "Copy", 0, True)
        self.library.refresh()
        target = self.library.server(clone)
        self.assertEqual(mc.server(target), rt)
        self.assertEqual((target / "server.jar").read_bytes(), b"vanilla")
        with (
            patch("mc_install.java", return_value="java21"),
            patch("files.subprocess.Popen") as popen,
        ):
            files.launch(False, target)
            self.assertEqual(
                popen.call_args.args[0],
                ["java21", "@user_jvm_args.txt", "-jar", "server.jar", "nogui"],
            )
            with self.assertRaisesRegex(ValueError, "e4mc"):
                files.launch(True, target)
            self.assertEqual(popen.call_count, 1)

    def test_mod_side_loader_and_version(self):
        jar = self.root / "widget.jar"
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr(
                "fabric.mod.json",
                json.dumps(
                    {
                        "id": "widget",
                        "version": "2.1",
                        "environment": "client",
                        "depends": {
                            "minecraft": ">=1.21 <1.22",
                            "fabricloader": ">=0.16.0",
                            "java": ">=21",
                        },
                    }
                ),
            )
        self.assertIn("widget", modsync.inspect_mods([jar], "CLIENT", runtime=FABRIC))
        with self.assertRaisesRegex(ValueError, "client"):
            modsync.inspect_mods([jar], "SERVER", runtime=FABRIC)
        with self.assertRaisesRegex(ValueError, "Forge"):
            modsync.inspect_mods([jar], "CLIENT", runtime=mc.DEFAULT)
        with self.assertRaisesRegex(ValueError, "minecraft"):
            modsync.inspect_mods(
                [jar], "CLIENT", runtime=mc.Runtime("1.20.1", "Fabric", "0.16.14", 17)
            )

    def test_managed_guest_without_tlauncher_never_runs_peer_arguments(self):
        with (
            patch("modsync.minecraft_open", return_value=False),
            patch("mc_client.command", return_value=["java"]) as cmd,
        ):
            folder = invite_pack.install(
                self.root, [], set(), fetch_peer=None, runtime=FABRIC
            )
            self.assertEqual(mc.detect(folder), FABRIC)
            self.assertEqual(
                game_client.prepare(folder, "Player", "demo.e4mc.link", FABRIC),
                ["java"],
            )
            with self.assertRaises(ValueError):
                game_client.prepare(folder, "Player", "-jar bad.jar", FABRIC)
            with self.assertRaises(ValueError):
                game_client.prepare(folder, "Player", "demo.e4mc.link", NEW_FORGE)
            self.assertEqual(cmd.call_count, 1)

    def test_shared_mod_needs_exact_artifact_and_keeps_mismatches(self):
        server = self.root / "node/server"
        server.mkdir(parents=True)
        (self.base / "mods").mkdir()
        (self.base / "mods/widget.jar").write_bytes(b"correct")
        required = cloud_sync.mods(self.base)
        with patch.object(files, "SERVER", self.base):
            cloud_sync.prepare_mods(server, FABRIC, required, {})
            self.assertEqual(cloud_sync.mods(server), required)
            jar = server / "mods/widget.jar"
            jar.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                cloud_sync.prepare_mods(server, FABRIC, required, {})
            self.assertEqual(jar.read_bytes(), b"changed")

    def test_forge_read_adapter_is_limited_to_tested_clients(self):
        for version in ("47.4.10", "47.4.20", "47.4.32"):
            rt = mc.Runtime("1.20.1", "Forge", version, 17)
            arg, = mc_install.client_agents(rt)
            self.assertTrue(arg.startswith("-javaagent:"))
            self.assertTrue(arg.endswith("forge-read.jar"))
        for rt in (FABRIC, NEW_FORGE, mc.Runtime("1.20.1", "Forge", "47.1.0", 17)):
            self.assertEqual(mc_install.client_agents(rt), [])
        with patch.object(mc_install, "FORGE_READ_SHA256", "0" * 64):
            with self.assertRaisesRegex(ValueError, "forge-read.jar"):
                mc_install.client_agents(mc.DEFAULT)

    def test_client_commands_for_old_and_new_protocols(self):
        legacy = mc.Runtime("1.19.4", "Vanilla", "1.19.4", 17)
        with (
            patch.object(mc_client, "launcher") as lib,
            patch.object(mc_client, "install"),
            patch.object(mc_install, "java", return_value="java"),
        ):
            lib.return_value.command.get_minecraft_command.side_effect = lambda *args: [
                "java",
                "--gameDir",
                str(self.profile),
            ]
            for rt, tail in (
                (legacy, ["--server", "127.0.0.1", "--port", "25565"]),
                (NEW_FORGE, ["--quickPlayMultiplayer", "127.0.0.1:25565"]),
            ):
                args = mc_client.command(
                    self.profile, files.offline_profile("Player"), "127.0.0.1:25565", rt
                )
                self.assertEqual(args[-len(tail) :], tail)
