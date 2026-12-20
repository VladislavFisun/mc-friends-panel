"""Rebuild with Python and JDK 25. Forge uses ASM from its own client installation."""

import hashlib
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def build(javac, name, jar, release, *options):
    source = Path(__file__).with_name(name + ".java")
    target = source.parent.parent / "assets" / jar
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [javac, "-g:none", "--release", release, *options, "-d", tmp, source], check=True
        )
        entry = f"fkae/{name}.class"
        with zipfile.ZipFile(target, "w") as archive:
            archive.writestr(
                zipfile.ZipInfo("META-INF/MANIFEST.MF"),
                f"Manifest-Version: 1.0\r\nPremain-Class: fkae.{name}\r\n\r\n".encode(),
            )
            archive.writestr(zipfile.ZipInfo(entry), (Path(tmp) / entry).read_bytes())
    print(jar, hashlib.sha256(target.read_bytes()).hexdigest())


if __name__ == "__main__":
    javac = sys.argv[1] if len(sys.argv) > 1 else "javac"
    build(javac, "E4mc263", "e4mc-263.jar", "25")
    if len(sys.argv) > 2:
        build(javac, "ForgeRead", "forge-read.jar", "17", "-classpath", sys.argv[2])
