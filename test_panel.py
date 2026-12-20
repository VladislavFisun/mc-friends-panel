"""Run with python -m unittest test_panel on Windows; no real Java or clipboard changes."""

import unittest
from unittest.mock import Mock, patch

from panel import LOCAL, VERSION, Panel, QApplication, Qt

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")


class PanelTests(unittest.TestCase):
    def test_263_fabric_and_neoforge_relay_and_save_messages(self):
        w = self.make_panel()
        w.public, w.flush_on_stop = True, True
        w.process_line("[12:20:00] [Server thread/INFO]: <Guest> [Netty NIO IO #1/INFO]: Domain assigned: fake.e4mc.link")
        self.assertFalse(w.host)
        for prefix in ("", " [e4mc/]"):
            w.host = ""
            w.process_line("[12:20:00] [Netty NIO IO #1/INFO]" + prefix + ": Domain assigned: test.e4mc.link\n")
            self.assertEqual(w.host, "test.e4mc.link")
        for prefix in ("", " [minecraft/MinecraftServer]"):
            msg = "[12:20:00] [Server thread/INFO]" + prefix + ": System chat: Saved the game\n"
            w.stopping = w.world_saved = False
            w.process_line(msg)
            self.assertFalse(w.world_saved)
            w.stopping = True
            w.process_line("[12:20:00] [Server thread/INFO]: <Guest> " + msg)
            self.assertFalse(w.world_saved)
            w.process_line(msg)
            self.assertTrue(w.world_saved)
        w.stopping = False

    def test_early_stop_waits_for_done_and_flushes_before_stop(self):
        w = self.make_panel()
        w.running = w.flush_on_stop = True
        with patch.object(w, "send") as send:
            w.stop()
            send.assert_not_called()
            w.process_line('[12:20:00] [Server thread/INFO]: Done (0.454s)! For help, type "help"')
            self.assertEqual([c.args[0] for c in send.call_args_list], ["save-all flush", "stop"])
            self.assertFalse(w.ready)
        w.running = w.stopping = False

    def test_local_probe_retries_early_disconnect_before_auto_join(self):
        panel = Mock()
        with patch("mc_status.ping", side_effect=[EOFError(), "Ready"]) as ping, patch("panel.time.sleep"):
            Panel.probe(panel, 7, 0, "127.0.0.1", 25565, "server")
        self.assertEqual(ping.call_count, 2)
        panel.events.put.assert_called_once_with(("ping", (7, 0, True, "Ready")))

    def make_panel(self, demo=False):
        w = Panel(demo)
        w.setAttribute(Qt.WA_DontShowOnScreen, True)
        w.show()
        app.processEvents()
        self.addCleanup(w.hide)
        return w

    def test_world_mod_selection_is_independent_of_other_worlds(self):
        import tempfile
        from pathlib import Path

        import files
        import publish_mods

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("Test", "Other"):
                mods = root / name / "mods"
                mods.mkdir(parents=True)
                (mods / "shared.jar").write_bytes(b"fixture")
                (mods.parent / "server.properties").write_text("online-mode=false")
                (mods.parent / "whitelist.json").write_text("[]")
            with (
                patch.object(publish_mods, "PROFILE", root / "prefs.json"),
                patch.object(files, "SERVER", root / "Test"),
                patch.object(files, "MODS", root / "Test/mods"),
            ):
                w = self.make_panel()
                w.reload_mods()
                w.jarlist.item(0).setCheckState(Qt.Unchecked)
                self.assertEqual(w.selected(), [])
                for world, expected in (("Other", ["shared.jar"]), ("Test", [])):
                    files.SERVER = root / world
                    files.MODS = files.SERVER / "mods"
                    w.reload_mods()
                    self.assertEqual(w.selected(), expected)

    def test_shader_bundle_and_shared_mods(self):
        import json
        import tempfile
        from pathlib import Path
        from zipfile import ZipFile

        import files

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            mods = root / "mods"
            mods.mkdir()
            with patch.object(files, "OUT", root / "share"), patch.object(files, "MODS", mods):
                w = self.make_panel()
                w.navigate(2)
                self.assertFalse(w.shader_btn.reason)
                with patch.object(w, "job") as job:
                    w.shader_btn.click()
                    result = job.call_args.args[0]()
                self.assertEqual(result.suffix, ".mrpack")
                with ZipFile(result) as pack:
                    manifest = json.loads(pack.read("modrinth.index.json"))
                    self.assertEqual(
                        manifest["dependencies"], {"minecraft": "1.20.1", "forge": "47.4.32"}
                    )
                    paths = [entry["path"] for entry in manifest["files"]]
                    self.assertEqual(sum(name.startswith("shaderpacks/") for name in paths), 3)
                    self.assertEqual(sum(name.startswith("mods/") for name in paths), 2)
                    for entry in manifest["files"]:
                        self.assertTrue(entry["downloads"][0].startswith("https://cdn.modrinth.com/"))
                        self.assertEqual(len(entry["hashes"]["sha512"]), 128)
                        self.assertEqual(entry["env"]["server"], "unsupported")
                    config = pack.read("overrides/config/oculus.properties").decode()
                    selected = config.split("shaderPack=")[1].strip()
                    self.assertIn("shaderpacks/" + selected, paths)
                    self.assertIn("enableShaders=true", config)
                shared = mods / "shared.jar"
                relay = mods / files.RELAY
                for jar in [shared, relay]:
                    with ZipFile(jar, "w") as archive:
                        archive.writestr("data", "test")
                with ZipFile(files.shader_pack([shared])) as pack:
                    self.assertIn("overrides/mods/shared.jar", pack.namelist())
                    self.assertNotIn("overrides/mods/" + relay.name, pack.namelist())
                with self.assertRaises(ValueError):
                    files.shader_pack([relay])

    def test_brand_and_markdown_help(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        w = self.make_panel()
        self.assertEqual(w.windowTitle(), "F.K.A.E")
        self.assertEqual(w.brand.text(), w.windowTitle())
        self.assertTrue(
            {16, 32, 256}.issubset({size.width() for size in w.windowIcon().availableSizes()})
        )
        w.tabs.button(6).click()
        g = w.guide
        self.assertEqual(g.menu.count(), 8)
        self.assertEqual(g.title.text(), "Первый запуск")
        self.assertNotIn("**", g.reader.toPlainText())
        with patch("panel.QApplication.clipboard") as clipboard:
            g.copy.click()
            clipboard.return_value.setText.assert_called_with("127.0.0.1:25565")
            g.search.setText("25566")
            self.assertEqual(g.title.text(), "Облачный мир")
            self.assertTrue(g.reader.extraSelections())
            g.copy.click()
            clipboard.return_value.setText.assert_called_with("127.0.0.1:25566")
            g.next.click()
            self.assertEqual(g.title.text(), "Решение проблем")
            g.prev.click()
            self.assertEqual(g.title.text(), "Облачный мир")
        g.search.setText("отсутствующая фраза")
        self.assertEqual(g.menu.count(), 0)
        self.assertTrue(g.copy.isHidden())
        g.search.clear()
        with TemporaryDirectory() as temp, patch("guide.SOURCE", Path(temp) / "guide.md") as source:
            g.load()
            self.assertIn("недоступна", g.title.text())
            source.write_text("## Пример\n**Тест**", encoding="utf8")
            w.navigate(6)
            self.assertEqual(g.menu.count(), 1)
            self.assertEqual(g.reader.toPlainText(), "Тест")
            with patch("guide.subprocess.Popen") as editor:
                g.open_source()
                editor.assert_called_once_with(["notepad.exe", str(source)])

    def test_training_is_isolated(self):
        with (
            patch("panel.files.launch") as launch,
            patch("panel.files.offline_whitelist") as edit,
            patch("panel.files.pack") as pack,
            patch("panel.files.backup") as backup,
            patch("panel.QApplication.clipboard") as clipboard,
        ):
            w = self.make_panel(True)
            w.start_btn.click()
            w.check_btn.click()
            w.invite.click()
            self.assertEqual(w.step, 3)
            w.nick.setText("TestFriend")
            w.add.click()
            self.assertIn("TestFriend", w.names)
            w.command.setText("stop")
            w.send_btn.click()
            self.assertEqual(w.step, 4)
            w.command.setText("list")
            w.send_btn.click()
            w.stop_btn.click()
            w.backup_btn.click()
            w.pack_btn.click()
            self.assertEqual(w.step, 7)
            w.jarlist.item(1).setCheckState(Qt.Unchecked)
            w.pack_btn.click()
            self.assertEqual(w.step, 8)
            w.lesson_controls[1].click()
            self.assertEqual(w.step, 0)
            for operation in (launch, edit, pack, backup, clipboard):
                operation.assert_not_called()

    def test_hints_and_copy(self):
        w = self.make_panel()
        with patch("panel.QApplication.clipboard") as clipboard:
            put = clipboard.return_value.setText
            w.address_lines[0][2].click()
            put.assert_called_with(LOCAL)
            w.version.click()
            put.assert_called_with(VERSION)
            put.reset_mock()
            w.invite.click()
            self.assertTrue(w.invite.reason)
            self.assertIn(w.invite.reason, w.feedback_line.text())
            put.assert_not_called()
            self.assertTrue(w.add.reason)
            self.assertTrue(w.remove.reason)
            self.assertTrue(w.check_btn.reason)
            w.running = True
            w.controls()
            self.assertTrue(w.send_btn.reason)
            self.assertTrue(w.backup_btn.reason)
            w.ready = True
            w.host = "test.example"
            w.controls()
            w.invite.click()
            invitation = put.call_args.args[0]
            self.assertIn(VERSION, invitation)
            self.assertIn(w.host, invitation)
            self.assertNotIn(LOCAL, invitation)
            w.address_lines[1][2].click()
            put.assert_called_with(w.host)
            w.navigate(4)
            w.log.selectAll()
            w.copy_log.click()
            put.assert_called_with(w.log.toPlainText())
            w.running = w.ready = False
            w.controls()

    def test_lesson_navigation(self):
        w = self.make_panel(True)
        w.tabs.button(3).click()
        self.assertEqual(w.stack.currentIndex(), 3)
        w.backup_btn.click()
        self.assertEqual(w.stack.currentIndex(), 0)
        w.lesson_controls[1].click()
        self.assertEqual(w.step, 1)
        w.lesson_controls[0].click()
        self.assertEqual(w.step, 0)

    def test_console_cloud_steps(self):
        w = self.make_panel()
        w.navigate(4)
        steps = w.cloud_steps
        cloud = w.cloud
        with patch.object(cloud, "submit") as submit, patch("panel.QApplication.clipboard") as clipboard:
            steps.refresh.click()
            submit.assert_called_once_with("status")
            cloud.state = {"version": 3, "owner": {"name": "Alex"}}
            cloud.update()
            steps.start.click()
            self.assertIn("Alex", steps.hint.text())
            submit.assert_called_once_with("status")
            cloud.state["owner"] = None
            cloud.update()
            steps.start.click()
            submit.assert_called_with("take")
            cloud.session = Mock()
            cloud.session.owned.return_value = False

            def simulated_start():
                w.running = w.ready = True

            with (
                patch.object(cloud, "switch", side_effect=lambda active: setattr(cloud, "live", active)),
                patch.object(w, "start", side_effect=simulated_start),
            ):
                cloud.done("take", {"version": 3, "owner": {"name": "Vlad"}})
                self.assertEqual(w.stack.currentIndex(), 4)
                self.assertFalse(steps.stop.reason)
                w.host = "public.example"
                steps.copy.click()
                clipboard.return_value.setText.assert_called_once_with("127.0.0.1:25566")
                steps.stop.click()
                self.assertTrue(w.stopping)
                w.world_saved = True
                w.events.put(("exit", 0))
                w.poll()
                submit.assert_called_with("publish")
                cloud.done("publish", {"version": 4, "owner": None})
                self.assertEqual(w.stack.currentIndex(), 4)
                self.assertIn("№4", steps.status.text())
                self.assertIn("Копия проверена", steps.hint.text())
            steps.toggle.click()
            self.assertTrue(steps.body.isHidden())
            steps.toggle.click()
            self.assertFalse(steps.body.isHidden())

    def test_world_history_and_compact_menu(self):
        from PySide6.QtWidgets import QLabel

        from cloud_sync import version_rows

        with (
            patch("world_history.CACHE"),
            patch("world_history.sync.write_json"),
            patch("cloud_tab.sync.Session") as session,
        ):
            session.return_value.owned.return_value = False
            w = self.make_panel()
            h = w.cloud.history
            with patch.object(h, "load") as load:
                w.navigate(5)
                load.assert_called_once()
            name = "world-" + "a" * 32 + ".zip"
            items = [{"Name": name, "ID": "test_id", "Size": 1000, "ModTime": "2026-01-01T10:00:00Z"}]
            rows = version_rows(items, {name: {"number": 7, "host": "Vlad"}}, name)
            result = ({"snapshot": name, "version": 7, "owner": None}, rows)
            h.done(h.begin(), result)
            w.resize(820, 600)
            app.processEvents()
            self.assertEqual(w.rail.width(), 66)
            self.assertEqual(h.table.horizontalScrollBar().maximum(), 0)
            self.assertEqual(h.table.item(0, 0).text(), "Мир №7")

            def badge():
                return h.table.cellWidget(0, 4).findChild(QLabel).text()

            self.assertEqual(badge(), "Актуальная")
            with patch("world_history.webbrowser.open") as open_file:
                h.table.cellWidget(0, 5).click()
                open_file.assert_called_once_with("https://drive.google.com/file/d/test_id/view")
            stale = h.begin()
            h.done(h.begin(), RuntimeError("Нет сети"))
            h.done(stale, result)
            self.assertEqual(badge(), "Была актуальна")
            self.assertIn("Нет сети", h.info.text())
            self.assertIn("Копия от", h.updated.text())

    def test_choose_old_world_and_confirm_launch(self):
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMessageBox

        from cloud_sync import ArchiveChoice, version_rows

        with (
            patch("world_history.CACHE"),
            patch("world_history.sync.write_json"),
            patch("cloud_tab.sync.Session") as session,
            patch("world_history.History.load"),
            patch("cloud_tab.QMessageBox.question") as question,
        ):
            session.return_value.owned.return_value = False
            w = self.make_panel()
            w.navigate(5)
            c, h = w.cloud, w.cloud.history
            old, latest = ["world-" + x * 32 + ".zip" for x in "ab"]
            items = [
                {"Name": name, "ID": name[6:10], "Size": 10, "ModTime": "2026-01-01T10:00:00Z"}
                for name in (old, latest)
            ]
            known = {old: {"number": 1, "host": "Alex"}, latest: {"number": 2, "host": "Vlad"}}
            result = (
                {"snapshot": latest, "version": 2, "owner": None},
                version_rows(items, known, latest),
            )
            h.done(h.begin(), result)
            app.processEvents()
            with patch.object(c, "submit") as submit:
                pos = h.table.visualItemRect(h.table.item(1, 1)).center()
                QTest.mouseClick(h.table.viewport(), Qt.LeftButton, pos=pos)
                self.assertEqual(h.selected["name"], old)
                self.assertIn("№1", c.take.text())
                self.assertEqual(w.cloud_steps.start.text(), c.take.text())
                seq = h.begin()
                self.assertTrue(c.take.reason)
                h.done(seq, result)
                self.assertEqual(h.table.currentRow(), 1)
                question.return_value = QMessageBox.Cancel
                c.take.click()
                submit.assert_not_called()
                question.return_value = QMessageBox.Yes
                w.cloud_steps.start.click()
                submit.assert_called_once_with("take", ArchiveChoice(old, 1, latest))
                h.done(h.begin(), RuntimeError("Нет сети"))
                self.assertTrue(c.take.reason)
                c.reset.click()
                self.assertIsNone(h.selected)
                self.assertEqual(c.take.text(), "Получить мир и запустить")

    def test_catalogue_refresh_and_github_outage(self):
        with (
            patch("world_history.CACHE"),
            patch("world_history.sync.write_json"),
            patch("world_history.sync.Register") as git,
            patch("world_history.sync.Drive") as drive,
            patch("world_history.threading.Thread") as thread,
        ):
            thread.side_effect = lambda target, daemon: Mock(start=target)
            git.return_value.read.side_effect = RuntimeError("offline")
            drive.return_value.versions.return_value = [
                {"Name": "world-" + "b" * 32 + ".zip", "Size": 123, "ModTime": "2026-01-01T10:00:00Z"}
            ]
            w = self.make_panel()
            w.navigate(5)
            w.poll()
            h = w.cloud.history
            self.assertEqual(len(h.rows), 1)
            self.assertFalse(h.rows[0]["current"])
            self.assertIn("GitHub недоступен", h.info.text())
            self.assertEqual(h.retry.interval(), 120000)
            w.navigate(4)
            h.check_visible()
            drive.return_value.versions.assert_called_once()
            with patch("cloud_tab.sync.Session") as session:
                s = session.return_value
                s.status.return_value = {"snapshot": None, "owner": None, "version": 0}
                s.drive.versions.return_value = []
                s.owned.return_value = False
                w.cloud_steps.refresh.click()
                w.poll()
                s.drive.versions.assert_called_once()
                self.assertFalse(h.loading)
                self.assertEqual(h.rows, [])
                self.assertIn("пока нет", h.info.text())

    def test_console_cannot_stop_local_as_cloud(self):
        w = self.make_panel()
        w.navigate(4)
        w.running = w.ready = True
        w.controls()
        with patch.object(w, "send") as send:
            w.cloud_steps.stop.click()
            send.assert_not_called()
        self.assertFalse(w.stopping)
        w.running = w.ready = False
        w.cloud.done("status", RuntimeError("Ошибка связи"))
        self.assertIn("Ошибка связи", w.cloud_steps.hint.text())
