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
            with self.assertRaises(ValueError):
                game_client.library_paths(
                    [dict(name="mod:test:1", artifact={"path": "../wrong.jar"})], libs
                )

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
        meta = profile / (profile.name + ".json")
        meta.write_text(
            '{"libraries":[{"name":"net.minecraftforge:fmlloader:1.21.1-52.0"}]}'
        )
        with self.assertRaisesRegex(ValueError, "1.21.1"):
            self.lib.create("main", "Сервер", 0, False, selection)
        meta.write_text("{}")
        (profile / "mods/items%2B1.0.jar").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "изменился"):
            self.lib.create("main", "Сервер", 0, False, selection)
        with self.assertRaisesRegex(ValueError, "изменился"):
            self.lib.choose_mods(key, "server", selection)
        self.assertNotIn(key, self.lib.prefs["packChoices"])
        self.assertEqual(list(self.lib.home.iterdir()), [self.lib.path])
        profile.rename(profile.with_name("Перенесено"))
        self.lib.remove_pack(key)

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
                prepare.assert_called_once_with(game, "Lime")
                launch.assert_called_once()
                launch.return_value.poll.return_value = None
                session.line(
                    "[Server thread/INFO] [minecraft/MinecraftServer]: Lime joined the game"
                )
                self.assertEqual(session.snapshot()["phase"], "joined")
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
                    self.assertTrue(self.js("!!$('[data-pack-mod]:checked')"))
                    with patch.object(w.desktop, "work") as work:
                        self.js("act('saveworld')")
                        self.wait(200)
                        self.assertEqual(work.call_args.args[1].args[-1]["mods"], [0])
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
                    self.js("$('[data-a=addPack]').click()")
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
