"""Offline tests for the local library, Tox events and the actual Qt WebChannel."""

import json
import queue
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

import desktop_packs
import files
import game_client
import invite_pack
import join_compat
import mc_runtime as mc
import tl_profile
from desktop_state import Library
from panel import Panel, QApplication, Qt
from test_modsync import jar
from test_tox import CHAT, PEER, Base, sample

try:
    from PySide6.QtCore import QEventLoop, QTimer

    import desktop
except ImportError:
    desktop = None


class LibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.server = home / "main"
        for name in (
            "server.properties",
            "world/level.dat",
            "world/session.lock",
            "mods/test.jar",
            "ops.json",
            "logs/test.log",
            "config/example.toml",
            "libraries/server.jar",
        ):
            file = self.server / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"fixture")
        self.lib = Library(self.server, home / "library")

    def test_refresh_keeps_the_published_world_visible_until_scan_finishes(self):
        key = self.lib.create("main", "First", 0, True)
        self.lib.refresh()
        import desktop_state
        read = desktop_state.load

        def observe(path, default):
            self.assertEqual(self.lib.server(key), self.lib.home / key / "server")
            return read(path, default)

        with patch.object(desktop_state, "load", side_effect=observe):
            self.lib.refresh()

    def test_isolated_copy(self):
        key = self.lib.create("main", "Копия", 0, True)
        self.lib.refresh()
        second = self.lib.server(key)
        self.assertEqual(self.lib.describe(key)["mods"], ["test.jar"])
        self.assertEqual((second / "world/level.dat").read_bytes(), b"fixture")
        self.assertFalse((second / "world/session.lock").exists())
        self.assertFalse((second / "logs/test.log").exists())
        self.assertEqual((second / "ops.json").read_text(), "[]")
        (second / "world/level.dat").write_bytes(b"change")
        self.assertEqual((self.server / "world/level.dat").read_bytes(), b"fixture")
        self.lib.rename(key, "Другой мир", 0)
        self.lib.save(active=key, dark=True)
        other = Library(self.server, self.lib.home)
        self.assertTrue(other.prefs["dark"])
        self.assertEqual(other.worlds[key], {"title": "Другой мир", "art": 0})
        self.assertEqual(other.prefs["active"], key)

    def test_select_versions_directly_or_by_parent(self):
        root = self.server / "Папка игры"
        versions = root / "versions"
        versions.mkdir(parents=True)
        with patch.object(tl_profile, "PREFS", self.lib.home / "test-launcher.json"):
            for path in (versions, root):
                self.assertEqual(tl_profile.save(path, ""), root)
                self.assertEqual(tl_profile.settings(), (str(root), ""))
            with self.assertRaises(ValueError):
                tl_profile.save(root / "mods", "")
            self.assertEqual(tl_profile.settings(), (str(root), ""))

    def test_quick_play_uses_profile_files_and_local_server(self):
        root = self.server / "Моя игра"
        profile = root / "versions/Forge Test"
        (profile / "mods").mkdir(parents=True)
        (profile / "natives").mkdir()
        (profile / "Forge Test.jar").touch()
        (root / "assets/indexes").mkdir(parents=True)
        (root / "assets/indexes/5.json").touch()
        libs = root / "libraries"
        forge = libs / "net/minecraftforge/forge/1.20.1-47.4.32"
        forge.mkdir(parents=True)
        for side in ("client", "universal"):
            (forge / f"forge-1.20.1-47.4.32-{side}.jar").touch()
        entries = []
        for i, module in enumerate(game_client.MODULES):
            name = module + ".jar"
            (libs / name).touch()
            entries.append(
                dict(
                    name="group:" + module + ":1",
                    artifact={"path": ("libraries/" if i % 2 else "") + name},
                )
            )
        entries.append(
            dict(name="mac:only:1", rules=[dict(action="allow", os=dict(name="osx"))])
        )
        args = [
            "--launchTarget",
            "forgeclient",
            "--fml.forgeVersion",
            "47.4.32",
            "--fml.mcVersion",
            "1.20.1",
            "--fml.mcpVersion",
            game_client.MCP,
            "--quickPlayMultiplayer",
            "elsewhere.invalid:25565",
        ]
        descriptor = dict(
            mainClass=game_client.MAIN,
            arguments={"game": [dict(values=[a]) for a in args]},
            libraries=entries,
            assetIndex={"id": "5"},
        )
        (profile / "Forge Test.json").write_text(json.dumps(descriptor))
        with (
            patch.object(tl_profile, "hash_file", return_value=tl_profile.CLIENT),
            patch.object(files, "JAVA", profile / "Forge Test.jar"),
        ):
            cmd = game_client.arguments(profile, "Lime")
            self.assertEqual(cmd[cmd.index("--gameDir") + 1], str(profile))
            self.assertEqual(cmd[cmd.index("--username") + 1], "Lime")
            self.assertEqual(cmd[-2:], ["--quickPlayMultiplayer", "127.0.0.1:25565"])
            self.assertNotIn("elsewhere.invalid:25565", cmd)
            self.assertEqual(
                game_client.arguments(profile, "Lime", "friend.e4mc.link")[-2:],
                ["--quickPlayMultiplayer", "friend.e4mc.link"],
            )
            with self.assertRaises(ValueError):
                game_client.arguments(profile, "Lime", "friend.e4mc.link --username Fake")
            with self.assertRaises(ValueError):
                game_client.library_paths(
                    [dict(name="mod:test:1", artifact={"path": "../wrong.jar"})], libs
                )

    def test_invite_checks_required_versions_and_allows_optional_and_client_mods(self):
        profile = self.lib.home / "versions" / "Сборка"
        mods = profile / "mods"
        mods.mkdir(parents=True)
        required = mods / "physics.jar"
        required.write_bytes(jar("physics", "1"))
        optional = self.lib.home / "optional.jar"
        optional.write_bytes(jar("wind", "1"))
        rows = invite_pack.manifest([required], [optional])
        invite_pack.check_profile(profile, rows)

        extra = mods / "extra.jar"
        extra.write_bytes(jar("extra", "1"))
        with patch("publish_mods.modrinth_version", return_value=({}, {"server_side": "unsupported"})):
            invite_pack.check_profile(profile, rows)
        with patch("publish_mods.modrinth_version", return_value=({}, {"server_side": "required"})):
            with self.assertRaisesRegex(ValueError, "extra.jar"):
                invite_pack.check_profile(profile, rows)
        required.write_bytes(jar("physics", "2"))
        with self.assertRaisesRegex(ValueError, "physics.jar"):
            invite_pack.check_profile(profile, rows)

    def test_guest_download_includes_selected_mods_and_checks_hashes_before_install(self):
        root = self.lib.home / "game"
        base = root / "versions" / "F.K.A.E"
        (base / "natives").mkdir(parents=True)
        (base / "natives" / "native.dll").write_bytes(b"fixture")
        payloads = {}
        paths = []
        for mod in ("core", "extra", "skipped"):
            path = self.lib.home / (mod + ".jar")
            path.write_bytes(jar(mod, "1"))
            paths.append(path)
            payloads[invite_pack.modsync.sha(path)] = path.read_bytes()
        rows = invite_pack.manifest(paths[:1], paths[1:])
        chosen = rows[1][1]

        def artifact(digest):
            return {"sha512": digest, "size": len(payloads[digest])}

        def download(entry, path):
            path.write_bytes(payloads[entry["sha512"]])

        sources = []

        def fetch_peer(name, digest, path):
            sources.append(name)
            if digest == chosen:
                return "Хост не передал файл."
            path.write_bytes(payloads[digest])
            return None

        def install(game, stage, *, cancelled):
            self.assertFalse(cancelled())
            self.assertEqual(game, root)
            self.assertEqual({p.name for p in (stage / "mods").iterdir()}, {"core.jar", "extra.jar"})
            self.assertEqual((stage / "natives" / "native.dll").read_bytes(), b"fixture")
            return base

        with (
            patch("modsync.minecraft_open", return_value=False),
            patch("tl_profile.base_version", return_value=({}, base / "F.K.A.E.jar")),
            patch("publish_mods.modrinth_version", side_effect=lambda digest: (digest, {})) as modrinth,
            patch("publish_mods.download_entry", side_effect=lambda _, digest: artifact(digest)),
            patch("modsync.download", side_effect=download),
            patch("tl_profile.install", side_effect=install) as install_profile,
        ):
            self.assertEqual(invite_pack.install(root, rows, {chosen}, fetch_peer=fetch_peer), base)
            self.assertEqual(sources, ["core.jar", "extra.jar"])
            modrinth.assert_called_once_with(chosen)
            payloads[chosen] = b"wrong"
            with self.assertRaisesRegex(ValueError, "extra.jar"):
                invite_pack.install(root, rows, {chosen}, fetch_peer=fetch_peer)
            install_profile.assert_called_once()

    def test_avatar_keeps_center_and_discards_metadata(self):
        import base64
        from PySide6.QtGui import QImage
        from desktop_state import make_avatar

        source = self.lib.home / "аватар.png"
        image = QImage(6, 2, QImage.Format_ARGB32)
        image.fill(Qt.red)
        image.setText("Comment", "private")
        for y in range(2):
            image.setPixelColor(2, y, Qt.blue)
            image.setPixelColor(3, y, Qt.transparent)
        self.assertTrue(image.save(str(source)))
        value = make_avatar(source)
        result = QImage.fromData(base64.b64decode(value.split(",")[1]))
        self.assertEqual((result.width(), result.height()), (128, 128))
        self.assertEqual(result.pixelColor(0, 0), Qt.blue)
        self.assertEqual(result.pixelColor(127, 127).alpha(), 0)
        self.assertFalse(result.textKeys())
        self.lib.save(avatar=value)
        source.unlink()
        self.assertEqual(Library(self.server, self.lib.home).prefs["avatar"], value)
        self.assertFalse(self.lib.custom)
        with self.assertRaises(ValueError):
            make_avatar(self.server / "ops.json")
        for invalid in (True, 8, "../avatar.png", "data:image/png;base64,broken"):
            self.lib.save(avatar=invalid)
            self.assertEqual(Library(self.server, self.lib.home).prefs["avatar"], 0)

    def test_persistent_local_cover(self):
        self.assertEqual(self.lib.describe("main")["art"], 0)
        name = self.lib.add_cover(Path("design/assets/valley.png"))
        self.lib.rename("main", "Test", name)
        other = Library(self.server, self.lib.home)
        self.assertEqual(other.describe("main")["art"], name)
        self.assertEqual(other.custom, [name])
        other.rename("main", "Test", 0)
        self.assertEqual(Library(self.server, self.lib.home).describe("main")["art"], 0)
        with self.assertRaises(ValueError):
            self.lib.add_cover(self.server / "ops.json")
        with self.assertRaises(ValueError):
            self.lib.rename("main", "Test", "../world/level.dat")

    def test_empty_and_interrupted_creation(self):
        key = self.lib.create("main", "С нуля", 0, False)
        self.lib.refresh()
        self.assertFalse((self.lib.server(key) / "world").exists())
        with self.assertRaises(ValueError):
            self.lib.create("../", "Мир", 0, False)
        with (
            patch("desktop_state.shutil.copy2", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.lib.create("main", "Ошибка", 0, True)
        self.assertEqual(list(self.lib.home.iterdir()), [self.lib.home / key])

    def test_removing_cover_resets_all_uses_and_keeps_original(self):
        source = self.server / "mine.png"
        image = Path("design/assets/valley.png").read_bytes()
        source.write_bytes(image)
        name = self.lib.add_cover(source)
        self.lib.rename("main", "Главный", name)
        self.lib.save(cloudArt=name)
        key = self.lib.create("main", "Копия", name, True)
        self.lib.refresh()
        for invalid in [0, "../mine.png", "fake.png"]:
            with self.assertRaises(ValueError):
                self.lib.remove_cover(invalid)
        self.lib.remove_cover(name)
        other = Library(self.server, self.lib.home)
        self.assertEqual(other.custom, [])
        self.assertEqual(other.prefs["cloudArt"], 0)
        self.assertEqual(other.describe("main")["art"], 0)
        self.assertEqual(other.describe(key)["art"], 0)
        self.assertEqual(source.read_bytes(), image)
        self.assertFalse((other.covers / name).exists())

    def pack_fixture(self):
        (self.server / "mods" / files.RELAY).write_bytes(jar("e4mc", "6"))
        (self.server / "config/e4mc").mkdir()
        (self.server / "config/e4mc/e4mc.toml").write_text("hostEnabled = false")
        profile = self.server.parent / "Игра/versions/Сборка"
        folder = profile / "mods"
        folder.mkdir(parents=True)
        (folder / "items%2B1.0.jar").write_bytes(jar("items", "1"))
        (folder / "oculus.jar").write_bytes(jar("oculus", "1"))
        (folder / "old.jar.disabled").write_bytes(b"disabled")
        (folder / "unknown.jar").write_bytes(b"not a Forge mod")
        mc.record(profile, mc.DEFAULT)
        key = self.lib.add_pack(profile.parent, profile.name)
        preview = desktop_packs.preview(profile)
        return profile, key, dict(id=key, revision=preview["revision"], mods=[0])

    def test_pack_import_selection_and_removal_leave_game_and_world_intact(self):
        profile, key, selection = self.pack_fixture()
        for name in (profile.name, "../Сборка", "missing"):
            with self.assertRaises(ValueError):
                self.lib.add_pack(profile.parent, name)
        other = Library(self.server, self.lib.home)
        self.assertEqual(other.pack(key), profile)
        mods = desktop_packs.preview(profile)["mods"]
        self.assertEqual(len(mods), 3)
        self.assertEqual([mod["kind"] for mod in mods], ["other", "client", "unknown"])
        self.assertTrue(mods[1]["hint"])
        self.assertTrue(mods[2]["locked"])
        world = other.create("main", "Сервер", 0, False, selection)
        other.refresh()
        other.rename(world, "Новый", 0)
        self.assertEqual(other.client_for(world), key)
        self.assertEqual(
            Library(self.server, other.home).describe(world)["client"], key
        )
        other.remove_pack(key)
        self.assertEqual(other.client_for(world), "")
        last = Library(self.server, other.home)
        self.assertFalse(last.prefs["packs"])
        self.assertEqual(last.describe(world)["pack"], profile.name)
        self.assertEqual(
            set(last.describe(world)["mods"]), {"items%2B1.0.jar", files.RELAY}
        )
        self.assertFalse((last.server(world) / "config/example.toml").exists())
        self.assertTrue((last.server(world) / "config/e4mc/e4mc.toml").is_file())
        self.assertEqual((self.server / "mods/test.jar").read_bytes(), b"fixture")
        self.assertEqual(len(list((profile / "mods").iterdir())), 4)
        self.assertTrue(last.add_pack(profile.parent, profile.name))

    def test_pack_rejects_stale_unknown_or_incompatible_mod_selection(self):
        profile, key, selection = self.pack_fixture()
        for bad in (
            dict(mods=[-1]),
            dict(mods=[2]),
            dict(id="../wrong"),
            dict(mods=[0, 0]),
        ):
            with self.assertRaises(ValueError):
                self.lib.create("main", "Сервер", 0, False, {**selection, **bad})
        (profile / mc.MARKER).unlink()
        selection["runtime"] = join_compat.requirements()
        meta = profile / (profile.name + ".json")
        meta.write_text(
            '{"libraries":[{"name":"net.minecraftforge:fmlloader:1.21.1-52.0"}]}'
        )
        with self.assertRaisesRegex(ValueError, "1.21.1"):
            self.lib.create("main", "Сервер", 0, False, selection)
        mc.record(profile, mc.DEFAULT)
        (profile / "mods/items%2B1.0.jar").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "изменился"):
            self.lib.create("main", "Сервер", 0, False, selection)
        with self.assertRaisesRegex(ValueError, "изменился"):
            self.lib.choose_mods(key, "server", selection)
        self.assertNotIn(key, self.lib.prefs["packChoices"])
        self.assertEqual(list(self.lib.home.iterdir()), [self.lib.path])
        profile.rename(profile.with_name("Перенесено"))
        self.lib.remove_pack(key)

    def test_remove_jar_is_recoverable_and_respects_managed_mods(self):
        profile, _, _ = self.pack_fixture()
        name = "items%2B1.0.jar"
        path = profile / "mods" / name
        original = path.read_bytes()
        with patch("modsync.minecraft_open", return_value=False):
            with patch.object(desktop_packs, "managed_files", return_value={name: "managed"}):
                with self.assertRaises(ValueError):
                    desktop_packs.remove_jar(profile, name)
            desktop_packs.remove_jar(profile, name)
        self.assertFalse(path.exists())
        self.assertEqual((profile / "removed-mods" / name).read_bytes(), original)

    def test_persistent_pack_choices_and_private_zip(self):
        profile, key, selection = self.pack_fixture()
        other = profile.parent / "Другая"
        (other / "mods").mkdir(parents=True)
        name = "items%2B1.0.jar"
        (other / "mods" / name).write_bytes(jar("other", "2"))
        second = self.lib.add_pack(other.parent, other.name)
        self.lib.choose_mod(key, "server", name, False)
        self.lib.choose_mod(key, "friend", name, True)
        self.lib.choose_mod(second, "friend", name, False)
        after = Library(self.server, self.lib.home)
        rules = after.prefs["packChoices"]
        self.assertFalse(rules[key]["server"][name])
        self.assertTrue(rules[key]["friend"][name])
        self.assertFalse(rules[second]["friend"][name])
        self.assertEqual(after.prefs["activePack"], second)
        for bad in ("../items.jar", "missing.jar"):
            with self.assertRaises(ValueError):
                after.choose_mod(key, "server", bad, True)
            with self.assertRaises(ValueError):
                desktop_packs.editable_file(profile, bad)
        with patch.object(files, "OUT", self.server.parent / "share"):
            path = desktop_packs.export_profile(profile, selection)
            with ZipFile(path) as archive:
                self.assertEqual(
                    set(archive.namelist()), {"mods/", "mods/" + name, "README.txt"}
                )
                self.assertEqual(
                    archive.read("mods/" + name), (profile / "mods" / name).read_bytes()
                )
                self.assertIn(
                    "Прямое подключение", archive.read("README.txt").decode("utf-8-sig")
                )
            with self.assertRaises(ValueError):
                desktop_packs.export_profile(profile, {**selection, "mods": []})
        after.remove_pack(second)
        self.assertEqual(after.prefs["activePack"], key)
        self.assertNotIn(second, after.prefs["packChoices"])

    def test_batch_mod_selection_rejects_relay_and_stale_file_indices(self):
        profile, key, selection = self.pack_fixture()
        (profile / "mods/e4mc-forge.jar").write_bytes(jar("e4mc", "1"))
        preview = desktop_packs.preview(profile)
        self.assertEqual(preview["mods"][0]["kind"], "server")
        self.assertTrue(preview["mods"][0]["locked"])
        for role in ("server", "friend"):
            with self.assertRaisesRegex(ValueError, "изменился"):
                self.lib.choose_mods(key, role, selection)
            with self.assertRaisesRegex(ValueError, "e4mc"):
                self.lib.choose_mods(
                    key, role, {**selection, "revision": preview["revision"]}
                )
        self.assertNotIn(key, self.lib.prefs["packChoices"])

    def test_guest_access_does_not_transfer(self):
        guest = '[{"name":"Guest"}]'
        (self.server / "whitelist.json").write_text(guest)
        (self.server / ".fkae-guests.json").write_text(guest)
        key = self.lib.create("main", "Копия", 0, True)
        self.lib.refresh()
        self.assertEqual((self.lib.server(key) / "whitelist.json").read_text(), "[]")
        self.assertEqual((self.server / "whitelist.json").read_text(), guest)


class SocialTests(Base):
    def test_friends_only_chat_queue_delivery_and_duplicate(self):
        box = self.inbox()
        with self.assertRaises(ValueError):
            box.message(self.remote, "chat", {"text": "Hi"})
        with box.db:
            box.db.execute(
                "UPDATE person SET address='friend' WHERE key=?", (self.remote,)
            )
        box.message(self.remote, "chat", {"text": "<script>Привет</script>"})
        sent = []
        box.dispatch(self.now + 1, lambda k, kind, packet: sent.append(packet) or True)
        ack = box.receive(self.remote, sent[0], self.now + 1, "")
        box.receive(self.remote, sent[0], self.now + 1, "")
        box.ack(self.remote, ack, self.now + 1)
        events = box.view(self.now)[1]
        self.assertEqual({e["state"] for e in events}, {"received", "delivered"})
        self.assertEqual(len(events), 2)
        with self.assertRaises(ValueError):
            box.message(self.remote, "chat", {"text": "Я" * 200})

    def test_private_offer_never_broadcasts_or_answers_stranger(self):
        d = self.directory()
        friend = self.remote_frames()
        d.packet(0, 7, False, friend.sign(CHAT, PEER, "hello", {}))
        card = sample()
        with d.inbox.db:
            d.inbox.db.execute(
                "UPDATE person SET address='friend' WHERE key=?", (friend.id,)
            )
        self.node.send_frame.reset_mock()
        d.publish(card, "demo.e4mc.link", "invite")
        self.node.send_frame.assert_not_called()
        d.command("invite", friend.id, card["id"])
        self.assertTrue(d.allowed(friend.id))
        self.assertFalse(d.allowed(self.remote))
        d.announce()
        d.publish(None, "")
        with self.assertRaises(ValueError):
            d.command("invite", friend.id, card["id"])
        calls = self.node.send_frame.call_args_list
        self.assertEqual(
            [json.loads(call.args[1])[0][6] for call in calls],
            ["offer", "offer", "withdraw"],
        )
        for call in calls:
            self.assertEqual(call.args[2], 7)
            self.assertNotIn(b"demo.e4mc.link", call.args[1])
        self.assertFalse(d.invited)
        d.publish(sample(), "demo.e4mc.link", "friends")
        self.assertFalse(d.allowed(self.remote))
        self.assertTrue(d.allowed(friend.id))
        self.assertEqual(self.node.send_frame.call_args.args[2], 7)


@unittest.skipIf(desktop is None, "Install the desktop with python setup_poc.py --ui")
class DesktopTests(unittest.TestCase):
    def wait(self, ms=50):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def js(self, code):
        values = []
        self.w.desktop.page.runJavaScript(code, values.append)
        for _ in range(50):
            self.wait(20)
            if values:
                return values[0]
        self.fail("No JavaScript response")

    def wait_for_profiles(self, join):
        for _ in range(100):
            if join.scan is None:
                return
            self.wait(20)
        self.fail("Не завершился поиск сборок")

    def test_guest_scan_retry_manual_choice_and_changes_before_play(self):
        from PySide6.QtWidgets import QWidget

        from desktop_invite import RemoteJoin

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("tl_profile.settings", return_value=(str(root), "")))
        self.enterContext(patch("mc_install.java", return_value="java"))
        ui = QWidget()
        self.addCleanup(ui.deleteLater)
        ui.p = ui
        ui.library = Library(root / "server", root / "panel")
        card = sample()
        event = {
            "peer": PEER, "id": "ref", "game": card["id"], "kind": "join", "nick": "Lime",
            "sent": True, "state": "accepted", "host": "friend.e4mc.link",
        }
        state = {"servers": {PEER: card}, "events": [event]}
        ui.net = Mock(state=state)
        join = RemoteJoin(ui)
        join.show(PEER, "ref")
        self.addCleanup(join.dialog.reject)
        required = root / "core.jar"
        required.write_bytes(jar("core", "1"))
        rows = invite_pack.manifest([required], [])

        def receive():
            state["packResult"] = {"id": join.token, "mods": rows, "env": mc.DEFAULT.wire()}
            join.observe()
            self.wait_for_profiles(join)

        receive()
        self.assertFalse(join.local.isEnabled())
        self.assertIn("Подходящей сборки нет", join.profile_hint.text())
        self.assertTrue(join.download.isEnabled())
        for name in ("First", "Second"):
            profile = root / "versions" / name
            (profile / "mods").mkdir(parents=True)
            mc.record(profile, mc.DEFAULT)
            (profile / "mods/core.jar").write_bytes(required.read_bytes())
        join.retry.click()
        receive()
        self.assertEqual(join.profiles.currentData().name, "First")
        join.profiles.setCurrentIndex(2)
        self.assertEqual(join.profiles.currentData(), profile)
        self.assertTrue(join.local.isEnabled())
        (profile / "mods/core.jar").write_bytes(jar("core", "2"))
        with patch("game_client.prepare") as prepare, patch("game_client.launch") as launch:
            join.local.click()
            for _ in range(100):
                if not join.job:
                    break
                self.wait(20)
            self.assertIn("core.jar", join.status.text())
            prepare.assert_not_called()
            launch.assert_not_called()
        join.retry.click()
        receive()
        self.assertEqual(join.profiles.currentData().name, "First")
        join.profiles.setCurrentIndex(2)
        self.assertFalse(join.local.isEnabled())
        self.assertIn("core.jar", join.profile_hint.text())
        # A queued completion cannot restore access after the host withdraws it.
        join.retry.click()
        state["packResult"] = {"id": join.token, "mods": rows, "env": mc.DEFAULT.wire()}
        join.observe()
        stale = join.scan
        state["events"].clear()
        join.observe()
        join.show_profiles(stale, [invite_pack.ProfileMatch(profile)])
        self.assertFalse(join.local.isEnabled())
        self.assertFalse(join.download.isEnabled())
        self.assertFalse(join.retry.isEnabled())

    def test_approval_opens_pack_choice_and_local_profile_launches_to_friend(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile = root / "versions" / "My Forge"
            (profile / "mods").mkdir(parents=True)
            args = ["--launchTarget", "forgeclient", "--fml.mcVersion", "1.20.1",
                    "--fml.forgeVersion", "47.4.32", "--fml.mcpVersion", game_client.MCP]
            descriptor = json.dumps({"mainClass": game_client.MAIN, "arguments": {"game": args}})
            (profile / "My Forge.json").write_text(descriptor)
            other = root / "versions" / "Other"
            (other / "mods").mkdir(parents=True)
            (other / "Other.json").write_text(descriptor.replace("1.20.1", "1.21.1"))
            java = root / "jre/bin/java.exe"
            java.parent.mkdir(parents=True)
            java.touch()
            (java.parent.parent / "release").write_text('JAVA_VERSION="17.0.10"')
            self.enterContext(patch.object(files, "JAVA", java))
            library = Library(Path.cwd() / "server", root / "panel")
            with patch.object(desktop, "Library", return_value=library):
                panel = Panel(desktop=True, auto_network=False)
            net = panel.network
            peer, mid = ("1" * 64, "2" * 32)
            card = sample()
            net.worker = Mock(output=queue.SimpleQueue())
            net.state["people"] = {peer: dict(name="Friend", online=True, friend=True)}
            net.state["servers"] = {peer: card}
            invitation = dict(peer=peer, id="3" * 32, game=card["id"], kind="invite",
                              sent=False, state="received")
            net.state["events"] = [invitation]
            request = dict(id=peer, game=card["id"], nick="Lime")
            card["version"] = "1.16.5"
            for entry in (request, dict(request, mid=invitation["id"])):
                with self.assertRaisesRegex(ValueError, "1.16.5"):
                    panel.desktop.perform("join", entry)
            net.worker.submit.assert_not_called()
            card["version"] = "1.20.1"
            net.state["events"].append(dict(
                peer=peer, id="4" * 32, game=card["id"], nick="Lime", kind="join",
                sent=True, state="denied", created=0,
            ))
            panel.desktop.perform("join", dict(request, mid=invitation["id"]))
            panel.desktop.remote_join.observe()
            self.assertIsNotNone(panel.desktop.remote_join.pending)
            net.worker.submit.assert_called_once_with("request", peer, card["id"], "Lime")
            net.state["events"] = [dict(
                peer=peer, id=mid, game=card["id"], nick="Lime", kind="join",
                sent=True, state="accepted", host="friend.e4mc.link", created=0,
            )]
            join = panel.desktop.remote_join
            self.enterContext(patch("tl_profile.settings", return_value=(str(root), "")))
            try:
                join.observe()
                self.assertIsNotNone(join.dialog)
                self.assertFalse(join.download.isEnabled())
                net.worker.submit.assert_called_with("packRequest", peer, mid, join.token)
                net.state["packResult"] = dict(id=join.token, mods=[["add-on.jar", "a" * 128, False]], env=join_compat.requirements())
                join.observe()
                self.wait_for_profiles(join)
                self.assertEqual(join.mods.item(0).checkState(), Qt.Unchecked)
                self.assertTrue(join.download.isEnabled())
                self.assertEqual(join.profiles.currentData(), profile)
                self.assertEqual(join.local.text(), "Играть")
                self.assertTrue(join.local.isEnabled())
                self.assertIsNone(panel.desktop.client.process)
                with (
                    patch("game_client.prepare", return_value=["java", "--quickPlayMultiplayer", "friend.e4mc.link"]) as prepare,
                    patch("game_client.launch") as launch,
                ):
                    join.local.click()
                    join.local.click()
                    for _ in range(50):
                        self.wait(20)
                        if launch.called:
                            break
                    prepare.assert_called_once_with(profile, "Lime", "friend.e4mc.link", mc.DEFAULT)
                    launch.assert_called_once()
                    self.assertEqual(launch.call_args.args[0], profile)
                    self.assertEqual(launch.call_args.args[1][-1], "friend.e4mc.link")
                    self.assertIsNone(join.dialog)
                # The host can withdraw approval while Java and mods are being checked.
                join.show(peer, mid)
                net.state["packResult"] = dict(id=join.token, mods=[], env=join_compat.requirements())
                join.observe()
                self.wait_for_profiles(join)
                join.profiles.setCurrentIndex(2)
                self.assertFalse(join.local.isEnabled())
                self.assertIn("1.21.1", join.profile_hint.text())
                self.assertIn("1.20.1", join.profile_hint.text())
                join.profiles.setCurrentIndex(1)
                self.assertTrue(join.local.isEnabled())
                join.job = "in-flight"
                net.state["servers"].clear()
                with patch("game_client.launch") as launch:
                    join.start(join.job, (profile, [], "friend.e4mc.link"))
                    launch.assert_not_called()
                join.observe()
                self.assertFalse(join.download.isEnabled())
                self.assertFalse(join.local.isEnabled())
            finally:
                if join.dialog:
                    join.dialog.reject()
                net.worker = None
                panel.close()
                panel.deleteLater()
                app.processEvents()
                self.wait()

    def test_auto_connect_retry_and_manual_opt_out(self):
        app = QApplication.instance() or QApplication([])
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("tox_tab.Worker") as worker,
            patch("tox_groups.HOME", Path(tmp)),
        ):
            lib = Library(Path.cwd() / "server", tmp)
            instance = Mock(output=queue.SimpleQueue(), stopping=threading.Event())
            worker.return_value = instance
            with patch.object(desktop, "Library", return_value=lib):
                panel = Panel(desktop=True)
                try:
                    n = panel.network
                    instance.start.assert_called_once()
                    self.assertRegex(lib.prefs["nick"], r"^Player_[0-9a-f]{6}$")
                    self.assertIsNone(n.published)
                    instance.output.put(("closed", None))
                    n.poll()
                    self.assertTrue(n.retry.isActive())
                    n.retry.stop()
                    n.ensure_connected()
                    self.assertEqual(instance.start.call_count, 2)
                    panel.desktop.perform("automatic", {"enabled": False})
                    instance.output.put(("closed", None))
                    n.poll()
                    self.assertFalse(n.retry.isActive())
                    self.assertFalse(Library(lib.base, lib.home).prefs["autoTox"])
                finally:
                    panel.close()
                    panel.deleteLater()
                    app.processEvents()
                    self.wait()

    def test_auto_game_waits_for_local_ping_and_rejects_stale_starts(self):
        from PySide6.QtCore import QObject
        from desktop_client import ClientSession

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game = root / "versions/Demo"
            (game / "mods").mkdir(parents=True)
            mc.record(game, mc.DEFAULT)
            server = root / "server"
            server.mkdir()
            (server / "server.properties").write_text(
                "online-mode=false\nwhite-list=true"
            )
            (server / "whitelist.json").write_text("[]")
            ui = QObject()
            ui.library = Library(server, root / "home")
            key = ui.library.add_pack(game.parent, game.name)
            ui.sync = Mock()
            ui.allowNick = Mock()
            ui.notice = Mock()
            ui.p = Mock(running=True, ready=False, stopping=False, in_cloud=False)
            proc = ui.p.proc
            proc.poll.return_value = None
            session = ClientSession(ui)
            data = dict(id="main", client=key, nick="Lime")
            self.assertFalse(session.plan("main", data))
            ui.allowNick.emit.assert_called_once()
            self.assertEqual((server / "whitelist.json").read_text(), "[]")
            self.assertTrue(session.plan("main", dict(**data, allowNick=True)))
            self.assertEqual(ui.library.client_for("main"), key)
            session.server = proc
            with (
                patch("game_client.prepare", return_value=["java"]) as prepare,
                patch("game_client.launch") as launch,
            ):
                session.ping(True)
                prepare.assert_not_called()
                session.line("Preparing spawn area: 48%")
                self.assertIn("48%", session.loading)
                ui.p.ready = True
                session.ping(True)
                session.ping(True)
                self.wait(180)
                prepare.assert_called_once_with(game, "Lime", game_client.LOCAL_SERVER, mc.DEFAULT)
                launch.assert_called_once()
                launch.return_value.poll.return_value = None
                session.line(
                    "[Server thread/INFO] [minecraft/MinecraftServer]: Lime joined the game"
                )
                self.assertEqual(session.snapshot()["phase"], "joined")
                session.phase = "launching"
                session.line("[Server thread/INFO]: System chat: OtherLime joined the game")
                self.assertEqual(session.phase, "launching")
                session.line("[Server thread/INFO] [minecraft/MinecraftServer]: System chat: Lime joined the game")
                self.assertEqual(session.phase, "joined")
                session.reset()
                session.plan("main", data)
                session.server = proc
                session.ping(True)
                session.reset()
                self.wait(150)
                launch.assert_called_once()
                self.assertTrue(session.plan("main", dict(client="")))
                self.assertEqual(ui.library.client_for("main"), "")
                session.server = proc
                session.ping(True)
                self.wait(100)
                launch.assert_called_once()
            ui.deleteLater()
            app.processEvents()

    def test_offer_selected_mods_and_confirm_incoming_bundle(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = Library(Path.cwd() / "server", root / "library")
            folder = root / "versions"
            mods = folder / "Reef" / "mods"
            mods.mkdir(parents=True)
            for name in ("wind", "mapmod"):
                (mods / (name + ".jar")).write_bytes(jar(name, "1"))
            mc.record(folder / "Reef", mc.DEFAULT)
            key = lib.add_pack(folder, "Reef")
            lib.choose_mod(key, "friend", "wind.jar", False)
            with patch.object(desktop, "Library", return_value=lib):
                self.w = w = Panel(desktop=True, auto_network=False)
            w.setAttribute(Qt.WA_DontShowOnScreen, True)
            w.resize(1240, 880)
            net = w.network
            peer, ref = "a" * 64, "p" + "b" * 32
            net.worker = Mock(output=queue.SimpleQueue())
            net.state["people"] = {
                peer: dict(friend=True, online=True, name="QAHost", seen=int(time.time())),
                "c" * 64: dict(friend=True, online=False, name="Offline", seen=int(time.time())),
            }
            w.show()
            try:
                for _ in range(60):
                    self.wait()
                    if self.js("!!document.querySelector('.hero')"):
                        break
                self.js(f"act('sharePack:{key}')")
                for _ in range(50):
                    self.wait()
                    if self.js("!!$('[data-a^=chooseRecipient]')"):
                        break
                self.js("$('[data-a^=chooseRecipient]').click()")
                self.assertEqual(self.js("modal"), "recipient")
                self.assertEqual(self.js("$$('[data-a^=offerTo]').length"), 1)
                self.js("$('[data-a^=offerTo]').click()")
                for _ in range(40):
                    self.wait()
                    if net.worker.submit.called:
                        break
                op, recipient, prepared = net.worker.submit.call_args.args
                self.assertEqual((op, recipient), ("bundleOffer", peer))
                title, size, pages, sources, runtime = prepared
                self.assertEqual(runtime.wire(), join_compat.requirements())
                self.assertEqual([p.name for p, _ in sources.values()], ["mapmod.jar"])
                net.worker.submit.reset_mock()
                net.state["bundles"] = [dict(
                    id=ref, peer=peer, title=title, size=size, count=1, sent=False,
                    runtime=runtime.wire(), runtimeLabel=runtime.label,
                    state="pending", mods=invite_pack.decode_pages(pages), detail="",
                )]
                w.desktop.sync()
                self.wait(180)
                self.js("go('alerts')")
                self.wait(200)
                self.js("$('[data-a^=bundleView]').click()")
                self.assertIn("mapmod.jar", self.js("$('#overlay').innerText"))
                net.worker.submit.assert_not_called()
                target = folder / "FKAE-test"
                (target / "mods").mkdir(parents=True)
                with patch("friend_packs.install", return_value=target) as install:
                    self.js("$('[data-a^=bundleInstall]').click()")
                    for _ in range(40):
                        self.wait()
                        if lib.pack_id(target):
                            break
                    install.assert_called_once()
                self.assertTrue(lib.pack_id(target))
                self.assertEqual(net.worker.submit.call_args_list[0].args[:3], ("bundleAccept", peer, ref))
                net.worker.submit.assert_called_with("bundleComplete", ref, True, target.name)
            finally:
                net.worker = None
                w.close()
                w.deleteLater()
                app.processEvents()
                self.wait()

    def test_manage_assembly_without_switching_world_and_send_zip(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = Library(Path.cwd() / "server", root / "library")
            lib.rename("main", "Test", 0)
            folder = root / "versions"
            for name in ("Alpine", "Forest"):
                mods = folder / name / "mods"
                mods.mkdir(parents=True)
                mc.record(mods.parent, mc.DEFAULT)
                (mods / "shared.jar").write_bytes(jar(name.lower(), "1"))
                (mods / "oculus.jar").write_bytes(jar("oculus", "1"))
            a, b = [lib.add_pack(folder, title) for title in ("Alpine", "Forest")]
            with (
                patch.object(desktop, "Library", return_value=lib),
                patch.object(files, "OUT", root / "share"),
            ):
                self.w = w = Panel(desktop=True, auto_network=False)
                w.setAttribute(Qt.WA_DontShowOnScreen, True)
                w.resize(1240, 880)
                w.show()
                old_profile = w.manager.path
                old_server = files.SERVER
                try:
                    for _ in range(80):
                        self.wait()
                        if self.js("!!document.querySelector('.hero')"):
                            break
                    self.js("act('manage:0')")
                    self.wait(180)
                    self.assertEqual(
                        self.js("$('#active-world').selectedOptions[0].textContent"),
                        "Test",
                    )
                    self.assertTrue(
                        self.js("""(() => {
                            const picker = $('#active-world');
                            const rect = el => el.getBoundingClientRect();
                            const box = rect(picker);
                            return box.top - rect($('.world-picker label')).bottom >= 4
                                && rect($('.world-picker small')).top - box.bottom >= 4
                                && box.width > rect($('.world-picker .grow')).width - 1;
                        })()""")
                    )
                    self.assertTrue(
                        self.js("""(() => {
                            const picker = $('#active-world');
                            picker.focus();
                            render();
                            return picker === $('#active-world') && document.activeElement === picker;
                        })()""")
                    )
                    self.assertFalse(self.js("!!$('#active-pack')"))
                    self.assertTrue(self.js("!!$('#page [data-a=worldMods]')"))
                    self.js("$('#page [data-a=\"manage:2\"]').click()")
                    self.wait(220)
                    self.assertEqual(self.js("$('#active-pack').value"), b)
                    self.js(
                        f"$('#active-pack').value='{a}';$('#active-pack').dispatchEvent(new Event('change',{{bubbles:true}}))"
                    )
                    self.wait(240)
                    self.assertEqual(self.js("$('#active-pack').value"), a)
                    self.assertNotIn("Test", self.js("$('#page').innerText"))
                    self.assertFalse(self.js("!!$('#page .mod-nav')"))
                    self.assertTrue(self.js("!!$('#editor-rows [data-a^=gameToggle]')"))
                    self.js("go('packs');$('#page [data-a^=packNew]').click()")
                    self.wait(220)
                    self.assertEqual(self.js("packPreview.id"), a)
                    self.assertTrue(self.js("!!$('[data-pack-mod=\"1\"]:checked')"))
                    self.assertFalse(self.js("!!$('[data-pack-mod=\"0\"]:checked')"))
                    self.js("$('[data-pack-mod=\"1\"]').click()")
                    self.wait(200)
                    self.assertFalse(
                        lib.prefs["packChoices"][a]["server"]["shared.jar"]
                    )
                    self.js("act('close')")
                    self.wait(200)
                    self.js("$('#page [data-a^=packNew]').click()")
                    self.wait(220)
                    self.assertFalse(self.js("!!$('[data-pack-mod]:checked')"))
                    self.js("act('allMods')")
                    self.wait(120)
                    self.assertTrue(lib.prefs["packChoices"][a]["server"]["oculus.jar"])
                    self.js("act('noMods')")
                    self.wait(120)
                    self.assertFalse(
                        lib.prefs["packChoices"][a]["server"]["oculus.jar"]
                    )
                    self.js("act('close');$('#page [data-a^=editPack]').click()")
                    self.wait(220)
                    self.js("$('#page [data-a^=sharePack]').click()")
                    self.wait(180)
                    self.assertTrue(self.js("!!$('[data-choice=\"1\"]:checked')"))
                    self.assertTrue(self.js("!!$('[data-choice=\"0\"]:checked')"))
                    self.assertIn(
                        "Обычно только для клиента",
                        self.js("$('#editor-rows').innerText"),
                    )
                    self.assertEqual(self.js("$$('.share-steps > div').length"), 3)
                    self.js("$('[data-choice=\"0\"]').click()")
                    self.wait(160)
                    self.assertFalse(
                        lib.prefs["packChoices"][a]["friend"]["oculus.jar"]
                    )
                    self.assertEqual(
                        self.js("$('[data-a=selectVisibleMods]').innerText"),
                        "Выбрать все",
                    )
                    self.js("$('[data-a=selectVisibleMods]').click()")
                    self.wait(160)
                    self.assertEqual(self.js("$$('[data-choice]:checked').length"), 2)
                    self.js("""
                        $('#mod-type').value = 'client';
                        $('#mod-type').dispatchEvent(new Event('change', {bubbles:true}));
                    """)
                    self.assertEqual(self.js("$$('[data-choice]').length"), 1)
                    self.assertTrue(self.js("!!$('[data-choice=\"0\"]:checked')"))
                    self.js("""
                        $('#mod-search').value = 'shared';
                        $('#mod-search').dispatchEvent(new Event('input', {bubbles:true}));
                    """)
                    self.assertIn(
                        "Совпадений нет", self.js("$('#editor-rows').innerText")
                    )
                    self.js("""
                        $('#mod-search').value = '';
                        $('#mod-search').dispatchEvent(new Event('input', {bubbles:true}));
                        $('[data-a=clearVisibleMods]').click();
                    """)
                    self.wait(180)
                    choices = lib.prefs["packChoices"][a]
                    self.assertEqual(
                        choices["friend"], {"shared.jar": True, "oculus.jar": False}
                    )
                    self.assertFalse(choices["server"]["shared.jar"])
                    self.assertEqual(self.js("$('#mod-type').value"), "client")
                    self.assertEqual(
                        self.js("JSON.stringify(friendSelection().mods)"), "[1]"
                    )
                    self.js("$('[data-a=selectVisibleMods]').click()")
                    self.wait(180)
                    self.assertEqual(
                        self.js("JSON.stringify(friendSelection().mods)"), "[0,1]"
                    )
                    self.js("act('shareRole:1')")
                    self.wait(160)
                    self.js("$('[data-choice=\"0\"]').click()")
                    self.wait(160)
                    self.assertFalse(lib.prefs["packChoices"][a]["zip"]["oculus.jar"])
                    self.assertTrue(lib.prefs["packChoices"][a]["friend"]["oculus.jar"])
                    self.js("$('[data-choice=\"0\"]').click()")
                    self.wait(160)
                    self.js("$('[data-a=packZip]').click()")
                    for _ in range(50):
                        self.wait()
                        if self.js("modal==='zipReady'"):
                            break
                    self.assertEqual(self.js("modal"), "zipReady")
                    with ZipFile(next((root / "share").glob("*.zip"))) as archive:
                        self.assertEqual(
                            archive.read("mods/shared.jar"),
                            (folder / "Alpine/mods/shared.jar").read_bytes(),
                        )
                        self.assertEqual(
                            archive.read("mods/oculus.jar"),
                            (folder / "Alpine/mods/oculus.jar").read_bytes(),
                        )
                    with patch("desktop.QGuiApplication") as gui:
                        self.js("act('zipCopy')")
                        self.wait(120)
                        mime = gui.clipboard.return_value.setMimeData.call_args.args[0]
                        self.assertEqual(
                            Path(mime.urls()[0].toLocalFile()),
                            next((root / "share").glob("*.zip")),
                        )
                    with patch.object(w, "copy") as copy:
                        self.js("act('zipInstruction')")
                        self.wait(120)
                        copy.assert_called_once()
                    self.js("act('close');$('#page [data-a^=editPack]').click()")
                    self.wait(200)
                    with patch("modsync.minecraft_open", return_value=False):
                        self.js("act('gameToggle:1')")
                        self.wait(300)
                    self.assertTrue(
                        (folder / "Alpine/mods/shared.jar.disabled").is_file()
                    )
                    self.assertTrue((folder / "Forest/mods/shared.jar").is_file())
                    self.js("go('packs');$$('#page [data-a^=editPack]')[1].click()")
                    self.wait(220)
                    self.js("$('#page [data-a^=sharePack]').click()")
                    self.assertEqual(self.js("$('#active-pack').value"), b)
                    self.assertTrue(self.js("!!$('[data-choice=\"1\"]:checked')"))
                    self.js("$('.pack-select .remove-link').click()")
                    self.assertIn(
                        "Forest", self.js("$('#overlay .modalhead').innerText")
                    )
                    self.js("act('close')")
                    self.wait(200)
                    self.assertEqual(lib.prefs["activePack"], b)
                    self.js(
                        "$('.pack-select .remove-link').click();$('#overlay .danger').click()"
                    )
                    self.wait(280)
                    self.assertEqual(self.js("$('#active-pack').value"), a)
                    self.assertFalse(self.js("!!$('#page [data-choice]')"))
                    self.assertTrue((folder / "Forest/mods/shared.jar").is_file())
                    self.js(
                        "$('.pack-select .remove-link').click();$('#overlay .danger').click()"
                    )
                    self.wait(240)
                    self.assertFalse(
                        self.js("!!$('#active-pack, .pack-select, #editor-rows')")
                    )
                    self.assertTrue(self.js("!!$('#page [data-a=addPack]')"))
                    self.assertTrue(
                        (folder / "Alpine/mods/shared.jar.disabled").is_file()
                    )
                    self.assertEqual(w.manager.path, old_profile)
                    self.assertEqual(files.SERVER, old_server)
                    self.assertEqual(lib.prefs["active"], "main")
                finally:
                    w.close()
                    w.deleteLater()
                    app.processEvents()
                    self.wait()

    def test_custom_avatar_in_profile(self):
        app = QApplication.instance() or QApplication([])
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        lib = Library(Path.cwd() / "server", tmp)
        with patch.object(desktop, "Library", return_value=lib):
            self.w = w = Panel(desktop=True, auto_network=False)
        w.setAttribute(Qt.WA_DontShowOnScreen, True)
        w.show()
        try:
            for _ in range(80):
                self.wait()
                if self.js("!!document.querySelector('.me')"):
                    break
            with patch("desktop.QFileDialog.getOpenFileName") as pick:
                pick.return_value = ("design/assets/valley.png", "")
                self.js("act('profile');$('#display').value='Lime';act('avatarPick')")
                self.wait(250)
                self.assertEqual(self.js("$('#avatar-picker .picked img')?.naturalWidth"), 128)
                self.assertEqual(self.js("$('#display').value"), "Lime")
                self.assertEqual(lib.prefs["avatar"], 0)
                pick.return_value = ("", "")
                self.js("act('avatarPick')")
                self.wait()
                self.assertEqual(self.js("avatar"), "picked")
                self.js("act('skin:3');$('#avatar-picker .skin').click();act('saveprofile')")
                self.wait(250)
            self.assertEqual(self.js("$('.me img')?.naturalWidth"), 128)
            saved = lib.prefs["avatar"]
            self.assertEqual(self.js("$('.me img').src"), saved)
            self.js("act('profile');act('skin:2');act('close')")
            self.wait(200)
            self.js("act('profile');$('#nickname').value='Player';act('saveprofile')")
            self.wait(250)
            self.assertEqual(lib.prefs["avatar"], saved)
            self.assertEqual(lib.prefs["nick"], "Player")
            self.js("act('profile');act('skin:5');act('saveprofile')")
            self.wait(250)
            self.assertEqual(lib.prefs["avatar"], 5)
            self.assertTrue(self.js("!!$('.me .face svg')"))
        finally:
            w.close()
            w.deleteLater()
            app.processEvents()
            self.wait()

    def test_real_panel_navigation_and_data(self):
        app = QApplication.instance() or QApplication([])
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(
                desktop, "Library", return_value=Library(Path.cwd() / "server", tmp)
            ),
        ):
            self.w = Panel(desktop=True, auto_network=False)
            w = self.w
            w.setAttribute(Qt.WA_DontShowOnScreen, True)
            w.resize(1360, 860)
            w.show()
            try:
                for _ in range(80):
                    self.wait()
                    if self.js("!!document.querySelector('.hero')"):
                        break
                self.assertEqual(self.js("$('.hero h2').textContent"), "Мой мир")
                self.assertEqual(self.js("$$('canvas').length"), 0)
                self.assertFalse(w.network.worker)
                self.js("act('settings')")
                self.assertTrue(self.js("!!$('[data-a=network]')"))
                self.js("act('network')")
                self.assertEqual(
                    self.js("$('[data-a=automatic]').textContent"), "Подключить Tox"
                )
                for action in ("profile", "addfriends", "find"):
                    self.js(f"act('{action}')")
                    self.assertFalse(
                        self.js("!!$('[data-a=network],[data-a=automatic]')")
                    )
                self.js(
                    "act('profile');$('#nickname').value='Player';act('saveprofile')"
                )
                self.wait(240)
                self.assertEqual(w.desktop.library.prefs["nick"], "Player")
                self.js("act('new');act('creation:1')")
                self.assertEqual(
                    self.js(
                        "document.querySelectorAll('#cover-options .sunset').length"
                    ),
                    1,
                )
                self.js("act('close')")
                self.wait(200)
                self.js("$('.change-cover').click()")
                with patch(
                    "desktop.QFileDialog.getOpenFileName",
                    return_value=(str(Path.cwd() / "design/assets/valley.png"), ""),
                ):
                    self.js("act('coverPick')")
                    self.wait(250)
                self.assertTrue(self.js("!!$('#cover-preview .photo')"))
                self.js("act('coverSave')")
                self.wait(300)
                self.assertTrue(self.js("!!$('.hero .photo')"))
                self.js(
                    "let checkCover=new Image();checkCover.src=getComputedStyle($('.hero .photo')).backgroundImage.split('),')[0].slice(5,-1);void 0"
                )
                self.wait(300)
                self.assertGreater(self.js("checkCover.naturalWidth"), 0)
                self.js("$('.change-cover').click();$('[data-a=coverRemove]').click()")
                self.assertIn("Мой мир", self.js("$('.affected-worlds').innerText"))
                self.js("act('coverCancel')")
                self.assertTrue(self.js("!!$('#cover-preview .photo')"))
                self.js("act('coverRemove');act('coverConfirm')")
                self.wait(200)
                self.assertTrue(self.js("!!$('.hero .sunset')"))
                self.assertFalse(self.js("!!$('[data-a=coverRemove]')"))
                self.assertEqual(w.desktop.library.custom, [])
                version_dir = Path(tmp) / "Игра" / "versions"
                mods = version_dir / "Forge Test" / "mods"
                mods.mkdir(parents=True)
                (mods.parent / "Forge Test.json").write_text(json.dumps({
                    "javaVersion": {"majorVersion": 25.0},
                    "libraries": [{"name": "net.minecraftforge:forge:26.3-66.1.9:universal"}],
                }))
                (mods / "test.jar").write_bytes(jar("test", "1"))
                with (
                    patch.object(tl_profile, "PREFS", Path(tmp) / "launcher.json"),
                    patch(
                        "desktop_admin.QFileDialog.getExistingDirectory",
                        return_value=str(version_dir),
                    ),
                ):
                    self.js("act('settings');act('versions');act('tool:versionsPick')")
                    self.wait(200)
                    self.assertEqual(
                        self.js("$('#versionPath').value"), str(version_dir)
                    )
                    self.assertEqual(tl_profile.settings()[0], str(version_dir.parent))
                    self.js("$('#pack-choices [data-a=\"packAdd:0\"]').click()")
                    self.wait(240)
                    self.assertEqual(self.js("page"), "packs")
                    self.assertEqual(
                        self.js("$('.pack-row b').textContent"), "Forge Test"
                    )
                    self.js("$('.pack-row .session-main').click()")
                    self.wait(220)
                    self.assertIn("test.jar", self.js("$('#pack-preview').textContent"))
                    self.js("$('#overlay [data-a^=packNew]').click()")
                    self.wait(220)
                    self.assertEqual(self.js("$('#title').value"), "Forge Test")
                    self.assertIn("Forge 66.1.9", self.js("$('#pack-preview').textContent"))
                    self.assertTrue(self.js("!!$('[data-pack-mod]:checked')"))
                    with patch.object(w.desktop, "work") as work:
                        self.js("act('saveworld')")
                        self.wait(200)
                        self.assertEqual(work.call_args.args[1].args[-1]["mods"], [0])
                        self.assertEqual(work.call_args.args[1].args[-1]["runtime"], ["26.3", "Forge", "66.1.9", 25])
                    self.js("act('close')")
                    self.wait(180)
                    self.js("$('.pack-row .remove-link').click();act('close')")
                    self.wait(180)
                    self.assertTrue(self.js("!!$('.pack-row')"))
                    self.js(
                        "$('.pack-row .remove-link').click();$('#overlay .danger').click()"
                    )
                    self.wait(220)
                    self.assertFalse(self.js("!!$('.pack-row')"))
                    self.assertTrue((mods / "test.jar").is_file())
                    catalog = dict(
                        checked=[{}], gameCount=1, failures=0, neo=True,
                        rows=[dict(id="fabric", runtime=["26.3", "Fabric", "0.19.5", 25],
                                   source="TLauncher", relay="6.2.3-fabric-modern")],
                    )
                    with patch("mc_catalog.catalog", return_value=catalog):
                        self.js("$('[data-a=addPack]').click()")
                        self.wait(250)
                        self.assertIn("Fabric 0.19.5", self.js("$('#catalog-list').textContent"))
                        self.js("act('catalogKind:2')")
                        self.assertFalse(self.js("!!$('.catalog-row')"))
                        self.js("act('catalogKind:1');$('.catalog-row').click()")
                        self.assertEqual(self.js("$('#catalog-name').value"), "Fabric 26.3")
                        self.js("act('catalogBack');act('packSource:1')")
                        self.wait(200)
                    self.assertTrue(self.js("!!$('[data-a=\"packAdd:0\"]')"))
                    self.js("act('close')")
                    self.wait(200)
                key = "af" * 32
                w.network.state["people"][key] = dict(
                    name="<b>Игрок</b>", friend=True, online=True, seen=int(time.time())
                )
                w.network.state["servers"][key] = dict(sample(), title="А <img src=x>")
                w.desktop.sync()
                self.wait()
                for page in (
                    "home",
                    "servers",
                    "sessions",
                    "worlds",
                    "packs",
                    "friends",
                    "alerts",
                    "messages",
                ):
                    self.js(f"go('{page}')")
                    self.assertTrue(self.js("!!$('#page header')"), page)
                    self.assertFalse(self.js("!!$('#page img')"))
                    self.assertFalse(
                        self.js("!!$('[data-a=network],[data-a=automatic]')"), page
                    )
                self.assertTrue(self.js("!!$('#msg')"))
                self.js("act('addfriends');hits('игро')")
                self.assertEqual(self.js("$$('.hit').length"), 1)
                with patch.object(w.cloud.history, "load"):
                    for index in range(7):
                        self.js(f"act('manage:{index}')")
                        self.wait(120)
                        self.assertEqual(w.stack.currentIndex(), index)
                        self.assertEqual(w.screens.currentWidget(), w.desktop.view)
                        self.assertFalse(w.management.isVisible())
                        self.assertEqual(
                            self.js("$('.control-tab.chosen')?.dataset.a"),
                            f"manage:{index}",
                        )
                        if index == 2:
                            self.assertFalse(self.js("!!$('[data-jar]')"))
                            self.assertTrue(self.js("!!$('#page [data-a=addPack]')"))
                            self.js("act('worldMods')")
                            self.wait(180)
                            with (
                                patch(
                                    "files.common_jars", return_value=[Path("mod.jar")]
                                ),
                                patch("publish_mods.preferences") as save,
                            ):
                                w.reload_mods()
                                w.desktop.sync()
                                self.wait(120)
                                self.js("$('[data-jar]').click()")
                                self.wait(120)
                                self.assertNotIn("mod.jar", w.selected())
                                save.assert_called_once()
                            self.js("act('modTab:1')")
                            self.wait(120)
                            self.assertEqual(
                                self.js("$('#forge-profile option')?.textContent"),
                                "Forge Test",
                            )
                            self.js("act('modTab:2')")
                            self.wait(120)
                            self.assertTrue(self.js("!!$('[data-a=\"tool:bundle\"]')"))
            finally:
                w.close()
                w.deleteLater()
                app.processEvents()
                self.wait()
