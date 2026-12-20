"""Offline tests of the Windows package manifest and first-run dialog."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import build_installer as build
import panel
from installer import first_run

app = panel.QApplication.instance() or panel.QApplication([])


class InstallerTests(unittest.TestCase):
    def test_webengine_runtime_and_no_developer_tools(self):
        for name in (
            "PySide6/QtWebEngineProcess.exe", "PySide6/QtWebEngineCore.pyd",
            "PySide6/Qt6WebEngineCore.dll", "PySide6/plugins/platforms/qwindows.dll",
            "PySide6/resources/icudtl.dat", "PySide6/translations/qtwebengine_locales/ru.pak",
            "shiboken6/Shiboken.pyd", "minecraft_launcher_lib/command.py",
            "cryptography/hazmat/bindings/_rust.pyd", "certifi/cacert.pem",
        ):
            self.assertTrue(build.include_package(Path(name)), name)
        for name in ("PySide6/designer.exe", "bin/cli.exe", "PySide6/QtDesigner.pyd",
                     "PySide6/resources/test.debug.pak"):
            self.assertFalse(build.include_package(Path(name)), name)

    def test_uninstaller_only_removes_installed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "example.dll"
            path.write_bytes(b"fixture")
            with patch.object(build, "WORK", root):
                build.write_scripts({Path("runtime/example.dll"): path})
                text = (root / "remove.nsh").read_text("utf-8-sig")
                self.assertIn('Delete "$INSTDIR\\runtime\\example.dll"', text)
                self.assertNotIn("/r", text.lower())
                self.assertNotIn("*", text)
                self.assertNotIn("server", text)
                with self.assertRaises(ValueError):
                    build.write_scripts({Path("../example.dll"): path})

    def test_first_run_never_accepts_eula_on_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "eula.txt"
            with patch.object(first_run, "EULA", path):
                dialog = first_run.Wizard()
                self.assertFalse(dialog.go.isEnabled())
                dialog.start()
                self.assertIsNone(dialog.worker)
                dialog.agree.setChecked(True)
                self.assertTrue(dialog.go.isEnabled())
                dialog.reject()
                self.assertFalse(path.exists())
                dialog.deleteLater()

    def test_embedded_setup_does_not_prompt_or_install_pip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            setup = first_run.setup_poc
            with (
                patch.object(setup.files, "SERVER", root),
                patch.object(setup.files, "MODS", root / "mods"),
                patch.object(setup.files, "OUT", root / "share"),
                patch.object(setup.files, "BACKUPS", root / "backups"),
                patch.object(setup, "TOOLS", root / "tools"),
                patch.object(setup, "install_panel") as pip,
                patch("builtins.input") as prompt,
                self.assertRaisesRegex(ValueError, "EULA"),
            ):
                setup.install(graphical=True)
            pip.assert_not_called()
            prompt.assert_not_called()
            self.assertFalse((root / "eula.txt").exists())
