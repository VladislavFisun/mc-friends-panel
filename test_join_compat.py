"""Offline compatibility checks for the public and invitation paths."""

import json
from unittest.mock import patch

import files
import game_client
import invite_pack
import join_compat
import mc_runtime as mc
from test_modsync import jar
from test_tox import Base, sample
from tox_directory import checked_card


class JoinTests(Base):
    def test_auto_pick_prefers_exact_mods_then_active_profile_without_network(self):
        versions = self.root / "versions"
        active = versions / "Active"
        other = self.root / "downloaded/versions/Registered"
        extra = versions / "Personal"
        outdated = versions / "Old"
        wrong_runtime = versions / "Other Forge"
        for path in (active, other, extra, outdated, wrong_runtime):
            (path / "mods").mkdir(parents=True)
            mc.record(path, mc.DEFAULT)
        mc.record(wrong_runtime, mc.Runtime("1.20.1", "Forge", "47.4.10", 17))
        required = self.root / "required.jar"
        required.write_bytes(jar("core", "1"))
        optional = self.root / "optional.jar"
        optional.write_bytes(jar("wind", "1"))
        rows = invite_pack.manifest([required], [optional])
        for profile in (active, other, extra, wrong_runtime):
            (profile / "mods/renamed.jar").write_bytes(required.read_bytes())
        (active / "mods/optional.jar").write_bytes(optional.read_bytes())
        (extra / "mods/local.jar").write_bytes(jar("visual", "1"))
        (outdated / "mods/required.jar").write_bytes(jar("core", "2"))

        def find(preferred):
            return invite_pack.match_profiles(
                [other, active], preferred, versions, rows, mc.DEFAULT, lambda: False
            )

        with patch.object(invite_pack, "lookup") as lookup:
            results = find(active)
            self.assertEqual(len(results), 5)
            self.assertEqual([m.path for m in results[:3]], [active, other, extra])
            self.assertEqual([m.extras for m in results[:3]], [0, 0, 1])
            self.assertEqual(find(extra)[0].path, other)
            reasons = {m.path: m.error for m in results}
            self.assertIn("required.jar", reasons[outdated])
            self.assertIn("47.4.10", reasons[wrong_runtime])
            lookup.assert_not_called()
            lookup.return_value = ({}, {"server_side": "required"})
            with self.assertRaisesRegex(ValueError, "local.jar"):
                invite_pack.check_profile(extra, rows, mc.DEFAULT)
            lookup.assert_called_once()

    def test_no_auto_pick_for_invalid_dependency_or_corrupt_profile(self):
        versions = self.root / "versions"
        profile = versions / "Missing dependency"
        (profile / "mods").mkdir(parents=True)
        mc.record(profile, mc.DEFAULT)
        (profile / "mods/map.jar").write_bytes(jar(
            "map", "1", '[[dependencies.map]]\nmodId="base"\nmandatory=true\n'
        ))
        broken = versions / "Broken"
        (broken / "mods").mkdir(parents=True)
        (broken / "Broken.json").write_text("{")
        matches = invite_pack.match_profiles([], None, versions, [], mc.DEFAULT, lambda: False)
        self.assertEqual(len(matches), 2)
        self.assertTrue(all(m.error for m in matches))
        self.assertIn("base", next(m.error for m in matches if m.path == profile))
        self.assertEqual(invite_pack.match_profiles([], None, versions, [], mc.DEFAULT, lambda: True), [])

    def test_incompatible_public_card_or_invitation_never_sends_nick(self):
        directory = self.directory()
        card = checked_card(dict(sample(), version="1.16.5"))
        with (
            patch.object(
                directory, "snapshot", return_value={"servers": {self.remote: card}}
            ),
            patch.object(directory.inbox, "request") as send,
        ):
            with self.assertRaisesRegex(ValueError, "1.16.5.*1.18"):
                directory.command("request", self.remote, card["id"], "Guest")
            send.assert_not_called()
        for value in ("1.21.1 beta", "", None, 123, "1.20.1\n"):
            with self.assertRaises(ValueError):
                checked_card(dict(card, version=value))

    def test_first_private_page_must_match_supported_runtime_before_mods(self):
        directory = self.directory()
        for env, reason in (
            (None, "не передал"),
            (["1.21.1", "Forge", "47.4.32", 17], "каталоге"),
            (["1.20.1", "Forge", "../47", 17], "загрузчик"),
            (["1.20.1", "Other", "0.16.0", 17], "загрузчик"),
            (["1.20.1", "Forge", "47.4.32", 11], "Java 17"),
            (["1.20.1", "Forge", "47.4.32", True], "некорректные"),
        ):
            with self.subTest(env=env):
                directory.pack_download = {
                    "peer": self.remote,
                    "ref": "r",
                    "id": "t",
                    "pages": [],
                    "total": None,
                    "version": "1.20.1",
                }
                packet = {
                    "ref": "r",
                    "id": "t",
                    "index": 0,
                    "total": 1,
                    "page": "AA==",
                    "env": env,
                }
                with patch.object(invite_pack, "decode_pages") as decode:
                    directory.receive_pack(self.remote, packet, self.now)
                    decode.assert_not_called()
                self.assertIsNone(directory.pack_download)
                self.assertIn(reason, directory.pack_result["error"])
                self.assertNotIn("mods", directory.pack_result)

    def test_checks_java_used_by_the_panel(self):
        java = self.root / "jre/bin/java.exe"
        java.parent.mkdir(parents=True)
        java.touch()
        release = java.parent.parent / "release"
        with patch.object(files, "JAVA", java):
            with self.assertRaisesRegex(ValueError, "Java 17"):
                join_compat.check_java()
            release.write_text('JAVA_VERSION="21.0.2"')
            with self.assertRaisesRegex(ValueError, "Java 21.*Java 17"):
                join_compat.check_java()
            release.write_text('JAVA_VERSION="17.0.12"')
            join_compat.check_java()

    def test_local_profile_is_checked_by_metadata_not_folder_name(self):
        profile = self.root / "versions" / "Forge 1.20.1"
        profile.mkdir(parents=True)
        path = profile / (profile.name + ".json")
        args = [
            "--launchTarget",
            "forgeclient",
            "--fml.mcVersion",
            "1.20.1",
            "--fml.forgeVersion",
            "47.4.32",
            "--fml.mcpVersion",
            game_client.MCP,
        ]
        valid = {"mainClass": game_client.MAIN, "arguments": {"game": args}}
        for descriptor, reason in (
            (dict(valid, inheritsFrom="1.21.1"), "1.21.1"),
            (dict(valid, javaVersion={"majorVersion": 21}), "Java 21"),
            (
                dict(valid, libraries=[{"name": "net.fabricmc:fabric-loader:0.16.0"}]),
                "Fabric",
            ),
            (
                dict(valid, libraries=[{"name": "net.neoforged:neoforge:21.1.1"}]),
                "NeoForge",
            ),
        ):
            path.write_text(json.dumps(descriptor))
            with self.assertRaisesRegex(ValueError, reason):
                game_client.profile_version(profile)
        path.write_text(json.dumps(valid).replace("47.4.32", "47.4.31"))
        with self.assertRaisesRegex(ValueError, "47.4.31.*47.4.32"):
            game_client.profile_version(profile)
        self.assertEqual(
            game_client.profile_version(profile, remote=False)[1], "47.4.31"
        )
