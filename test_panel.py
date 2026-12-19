"""Run with python -m unittest test_panel on Windows; no real Java or clipboard changes."""

import unittest
from unittest.mock import Mock, patch

from panel import LOCAL, VERSION, Panel, QApplication, Qt

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")


class PanelTests(unittest.TestCase):
    def make_panel(self, demo=False):
        w = Panel(demo)
        w.setAttribute(Qt.WA_DontShowOnScreen, True)
        w.show()
        app.processEvents()
        self.addCleanup(w.hide)
        return w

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
