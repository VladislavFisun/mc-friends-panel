"""Compatibility checks for a guest. Peer data never supplies launch arguments."""

import re
from pathlib import Path

import files
import mc_runtime as mc
from tox_social import check

JAVA_MAJOR = 17
GAME_VERSION = r"[0-9]{1,3}(?:\.[0-9]{1,3}){1,2}"


def requirements():
    # Compact enough for the first signed private Tox page (1 KiB total).
    return mc.DEFAULT.wire()


def describe(runtime):
    return mc.Runtime.parse(runtime).label


def check_game(version):
    mc.game_number(version)


def check_host(runtime, advertised):
    check_game(advertised)
    check(runtime is not None, "Хост не передал версии сборки. Обновите F.K.A.E на компьютере хоста.")
    check(isinstance(runtime, list) and len(runtime) == 4 and type(runtime[3]) is int,
          "Хост передал некорректные требования к игре.")
    check(runtime[0] == advertised,
          "Версия в каталоге и ответе хоста различается. Запросите вход заново.")
    return mc.Runtime.parse(runtime)


def check_java(runtime=None):
    if runtime:
        import mc_install
        return mc_install.java(runtime.java, install=False)
    # Check the JVM that Quick Play actually starts, independent of PATH or the launcher.
    java = Path(files.JAVA)
    release = java.parent.parent / "release"
    error = (
        f"Для входа нужна Java {JAVA_MAJOR}. Восстановите Java в папке tools F.K.A.E."
    )
    check(java.is_file() and release.is_file(), error)
    match = re.search(
        r'^JAVA_VERSION="([0-9]+)(?:[."]|$)', release.read_text("utf8"), re.MULTILINE
    )
    check(match, error)
    check(
        int(match[1]) == JAVA_MAJOR, f"В F.K.A.E установлена Java {match[1]}. {error}"
    )
