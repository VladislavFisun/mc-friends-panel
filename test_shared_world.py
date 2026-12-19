import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import shared_world as cli
import world_transfer as w
from transfer_store import RcloneDrive


class Profiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(w, "SHARED", self.root / "profiles"))
        self.enterContext(
            patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "private")})
        )
        for name in ("aa", "bb", "main", "original"):
            (self.root / name).mkdir()
        (self.root / "original/level.dat").write_text("first")
        contact = cli.identity("aa", str(self.root / "aa"), "Anna")
        info = cli.read(contact)
        self.author = info["issuer"]
        cohost = cli.identity("bb", str(self.root / "bb"), "Boris", info["world_id"])
        self.invite = cli.create(
            "aa", str(self.root / "main"), self.root / "original", [cohost], 42
        )
        cli.join("bb", self.invite, self.author)

    def test_guest_after_editor_and_protection_against_overwrite(self):
        user = cli.session("bb")
        user.take("Boris")
        (user.server / "world/level.dat").write_text("next")
        result = user.publish()
        self.assertEqual(cli.session("aa").status()["version"], 43)
        archive = self.root / "main" / result["snapshot"]
        args = (
            self.root / "main/world.json",
            archive,
            self.author,
            self.root / "download",
        )
        self.assertEqual(cli.import_snapshot(*args), 43)
        self.assertEqual((self.root / "download/level.dat").read_text(), "next")
        with self.assertRaises(ValueError):
            cli.import_snapshot(*args)
        with self.assertRaises(ValueError):
            cli.import_snapshot(args[0], args[1], "f" * 64, self.root / "untrusted")
        self.assertFalse((self.root / "untrusted").exists())

    def test_panel_shows_chain_and_publishes_without_git(self):
        from panel import Panel, QApplication, Qt

        app = QApplication.instance() or QApplication([])
        b = cli.session("bb")
        with (
            patch("cloud_sync.Register", side_effect=AssertionError("Git used")),
            patch("cloud_sync.Drive", side_effect=AssertionError("legacy Drive")),
            patch("cloud_tab.sync.prepare"),
            patch("cloud_tab.threading.Thread") as thread,
        ):
            thread.side_effect = lambda target, daemon: type(
                "Job", (), {"start": staticmethod(target)}
            )()
            ui = Panel(shared=b)
            ui.setAttribute(Qt.WA_DontShowOnScreen, True)
            self.addCleanup(ui.hide)
            ui.show()
            app.processEvents()
            ui.navigate(5)
            ui.poll()
            cloud = ui.cloud
            self.assertEqual(len(cloud.history.rows), 1, cloud.error)
            self.assertIn("42", cloud.info.text())
            self.assertTrue(cloud.share_pack.isHidden())
            self.assertFalse(cloud.install_client.isChecked())

            def started():
                ui.running = ui.ready = True

            with (
                patch.object(
                    cloud, "switch", side_effect=lambda v: setattr(cloud, "live", v)
                ),
                patch.object(ui, "start", side_effect=started),
            ):
                cloud.take.click()
                ui.poll()
                self.assertTrue(ui.running, cloud.error)
                (b.server / "world/new").write_text("saved")
                ui.world_saved = True
                ui.events.put(("exit", 0))
                with patch.object(b.main, "put", side_effect=PermissionError()):
                    ui.poll()
                self.assertFalse(cloud.error)
                self.assertIn("Патч", cloud.message.text())
                self.assertEqual(len(cloud.history.rows), 2)
                self.assertIn("43", cloud.info.text())
                self.assertFalse(b.ticket.exists())
                self.assertEqual(cli.session("aa").status()["version"], 43)


class Adapter(unittest.TestCase):
    def test_drive_ambiguous_names_and_hidden_file(self):
        drive = RcloneDrive("abcdefghijklmn")
        row = {"Name": "world.json", "ID": "file1", "Size": 3}
        with (
            patch.object(drive, "_run", return_value=json.dumps([row, row])),
            self.assertRaises(ValueError),
        ):
            drive._entry("world.json")
        with (
            patch.object(drive, "_run", return_value="[]") as run,
            self.assertRaises(FileNotFoundError),
        ):
            drive.put("world.json", Path("unused"), create=False)
        self.assertEqual(run.call_count, 1)

    def test_drive_refusal_vs_timeout(self):
        drive = RcloneDrive("abcdefghijklmn")
        with (
            patch("pathlib.Path.is_file", return_value=True),
            patch("transfer_store.subprocess.run") as run,
        ):
            for reason, expected in [
                (b"Error 403: insufficientFilePermissions", PermissionError),
                (b"Error 403: rateLimitExceeded", OSError),
            ]:
                run.return_value = subprocess.CompletedProcess([], 1, stderr=reason)
                with self.assertRaises(expected) as err:
                    drive._run("lsjson", "friends:")
                self.assertIs(type(err.exception), expected)
