"""Build the standalone Windows x64 setup from pinned tools and isolated wheels."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

import build_host
import setup_poc

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "installer"
WORK = ROOT / "tools/installer-build"
OUTPUT = ROOT / "share/FKAE-Setup.exe"
PYTHON = (
    "https://www.python.org/ftp/python/3.13.12/python-3.13.12-embed-amd64.zip",
    "76f238f606250c87c6beac75dccd35ee99070a13490555936abb6cb64ecce3d0",
)
NSIS = (
    "https://downloads.sourceforge.net/project/nsis/NSIS%203/3.11/nsis-3.11.zip",
    "c7d27f780ddb6cffb4730138cd1591e841f4b7edb155856901cdf5f214394fa1",
)
QT_MODULES = set("""
Core Gui Widgets Network OpenGL OpenGLWidgets PrintSupport Qml QmlMeta QmlModels
QmlWorkerScript Quick QuickWidgets Svg SvgWidgets WebEngineCore WebEngineWidgets
WebChannel Multimedia Positioning QuickControls2 Xml Sql DBus Concurrent ShaderTools
""".split())


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def extract(name, source):
    url, expected = source
    archive = WORK / (name + ".zip")
    if not archive.is_file() or sha(archive) != expected:
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            part = Path(tmp) / "download"
            with urllib.request.urlopen(url, timeout=90) as response, part.open("wb") as out:
                shutil.copyfileobj(response, out)
            if sha(part) != expected:
                raise ValueError(f"Checksum mismatch: {name}")
            part.replace(archive)
    dest = WORK / name
    with zipfile.ZipFile(archive) as z:
        z.extractall(dest)
        return {Path(n): dest / n for n in z.namelist() if not n.endswith("/")}


def include_package(path):
    if path.parts[0] == "bin" or "__pycache__" in path.parts:
        return False
    if path.suffix in (".pyc", ".pdb", ".lib", ".h", ".pyi"):
        return False
    if path.parts[0] != "PySide6":
        return True
    if len(path.parts) == 2:
        if path.suffix == ".dll" and path.stem.startswith("Qt6"):
            return path.stem[3:] in QT_MODULES
        if path.suffix == ".pyd":
            return path.stem[2:] in QT_MODULES
        return path.suffix in (".py", ".dll", ".json") or path.name == "QtWebEngineProcess.exe"
    if path.parts[1] == "plugins":
        return path.parts[2] in ("platforms", "imageformats", "iconengines", "styles",
                                 "multimedia", "networkinformation", "tls")
    if path.parts[1] == "translations":
        return path.name in ("ru.pak", "en-US.pak", "qtbase_ru.qm", "qtwebengine_ru.qm")
    if path.parts[1] == "resources":
        return ".debug." not in path.name
    return path.parts[1] == "support"


def packages():
    requirements = SOURCE / "requirements.txt"
    location = WORK / ("packages-" + sha(requirements)[:12])
    if not location.exists():
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            stage = Path(tmp) / "packages"
            subprocess.run([sys.executable, "-m", "pip", "install", "--no-compile",
                            "--only-binary=:all:", "-r", requirements, "--target", stage], check=True)
            stage.rename(location)
    return {f.relative_to(location): f for f in location.rglob("*")
            if f.is_file() and include_package(f.relative_to(location))}


def payload():
    files = {Path(n): ROOT / n for n in build_host.FILES if not n.endswith(".cmd")}
    files[Path("FKAE.exe")] = WORK / "FKAE.exe"
    for name in ("windows_start.py", "first_run.py"):
        files[Path(name)] = SOURCE / name
    runtime = extract("python", PYTHON)
    config = WORK / "python313._pth"
    config.write_text("python313.zip\n.\npackages\n..\n", encoding="ascii")
    runtime[Path(config.name)] = config
    files.update({Path("runtime") / n: f for n, f in runtime.items()})
    files.update({Path("runtime/packages") / n: f for n, f in packages().items()})
    return files


def write_scripts(files):
    install, remove, folders = [], [], set()
    current = None
    for rel, src in sorted(files.items(), key=lambda pair: (str(pair[0].parent), str(pair[0]))):
        if rel.is_absolute() or ".." in rel.parts or src.name != rel.name or not src.is_file():
            raise ValueError(rel)
        if current != rel.parent:
            current = rel.parent
            install.append('SetOutPath "$INSTDIR' + (f'\\{current}' if current.parts else '') + '"')
        install.append('File "' + str(src).replace("$", "$$") + '"')
        remove.append(f'Delete "$INSTDIR\\{rel}"')
        folders.update(p for p in rel.parents if p.parts)
    for folder in sorted(folders, key=lambda p: (-len(p.parts), str(p))):
        remove.append(f'RMDir "$INSTDIR\\{folder}"')
    for filename, lines in (("payload.nsh", install), ("remove.nsh", remove)):
        (WORK / filename).write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def build():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13) or sys.maxsize < 2**32:
        raise SystemExit("Build with Python 3.13 x64 on Windows.")
    setup_poc.check_components()
    WORK.mkdir(exist_ok=True, parents=True)
    extract("nsis", NSIS)
    compiler = WORK / "nsis/nsis-3.11/makensis.exe"
    command = [compiler, "/V2", "/INPUTCHARSET", "UTF8", f"/DROOT={ROOT}", f"/DWORK={WORK}"]
    subprocess.run([*command, SOURCE / "launcher.nsi"], check=True)
    files = payload()
    print(len(files), "files", sum(f.stat().st_size for f in files.values()), "bytes", flush=True)
    write_scripts(files)
    subprocess.run([*command, SOURCE / "setup.nsi"], check=True)
    OUTPUT.parent.mkdir(exist_ok=True)
    os.replace(WORK / OUTPUT.name, OUTPUT)
    OUTPUT.with_suffix(".exe.sha256").write_text(f"{sha(OUTPUT)}  {OUTPUT.name}\n", encoding="ascii")
    print(OUTPUT, sha(OUTPUT))


if __name__ == "__main__":
    build()
