"""Offline tests for the local library, Tox events and the actual Qt WebChannel."""

import json
import queue
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import tl_profile
from desktop_state import Library
from panel import Panel, QApplication, Qt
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
                version_dir = Path(tmp) / "Игра" / "versions"
                (version_dir / "Forge Test" / "mods").mkdir(parents=True)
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
