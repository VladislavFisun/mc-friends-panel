"""Verify the shipped ZIP in isolation. No network or personal data."""

import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest.mock import patch
import zipfile

import build_host
import mc_install
import setup_poc


class HostReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_archive_can_bootstrap_without_original_folder(self):
        path = self.root / "host.zip"
        first = build_host.build(path)
        self.assertEqual(first, build_host.build(path))
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            self.assertIn("FKAE/INSTALL.cmd", names)
            self.assertIn("FKAE/СЕРВЕР.cmd", names)
            for name in names:
                self.assertTrue(name.startswith("FKAE/"))
                self.assertNotRegex(name, r"(?i)/(tools|server|cloud-local|backups|share|\.git)/")
                self.assertNotRegex(name, r"(?i)\.(tox|conf|key|pem|log|db)$")
            archive.extractall(self.root)
        folder = self.root / "FKAE"
        args = [sys.executable, "-B", "-I", "-S", "-c",
                "import sys; sys.path.insert(0,'.'); import setup_poc; setup_poc.check_components()"]
        subprocess.run(args, cwd=folder, check=True)
        for jar in ("forge-read.jar", "e4mc-263.jar"):
            path = folder / "assets" / jar
            data = path.read_bytes()
            path.write_bytes(b"damaged")
            proc = subprocess.run(args, cwd=folder, capture_output=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(jar.encode(), proc.stderr)
            path.write_bytes(data)
        self.assertFalse((folder / "tools").exists())

    def test_recover_after_interrupted_bootstrap(self):
        target = self.root / "test.zip"
        target.write_bytes(b"partial")
        sha = hashlib.sha256(b"complete").hexdigest()

        def fetch(args, **kwargs):
            args[args.index("--output") + 1].write_bytes(b"complete")

        with patch.object(setup_poc, "TOOLS", self.root), patch.object(
            setup_poc.subprocess, "run", side_effect=fetch
        ) as download:
            for _ in range(2):
                self.assertEqual(setup_poc.fetch("https://example.invalid", target.name, sha), target)
            download.assert_called_once()
            self.assertEqual(target.read_bytes(), b"complete")
            with self.assertRaises(ValueError):
                setup_poc.fetch("https://example.invalid", target.name, "1" * 64)
            self.assertEqual(target.read_bytes(), b"complete")

    def test_pinned_temurin_releases(self):
        for major in (17, 21, 25):
            url, sha = mc_install.java_release(major)
            self.assertIn(f"/adoptium/temurin{major}-binaries/releases/download/", url)
            self.assertRegex(sha, r"^[a-f0-9]{64}$")

    def test_retry_interrupted_transfer_but_never_accept_wrong_checksum(self):
        sha = hashlib.sha256(b"verified").hexdigest()
        with patch.object(mc_install, "CACHE", self.root), patch("mc_install.time.sleep"), patch(
            "mc_install.request",
            side_effect=[urllib.error.URLError("aborted"), io.BytesIO(b"verified"), io.BytesIO(b"bad")],
        ) as request:
            result = mc_install.download("https://example.invalid", sha)
            self.assertEqual(result.read_bytes(), b"verified")
            with self.assertRaises(ValueError):
                mc_install.download("https://example.invalid", "0" * 64)
            self.assertEqual(request.call_count, 3)
