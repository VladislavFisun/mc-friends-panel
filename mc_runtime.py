"""Versioned Minecraft installations. Only identifiers, never commands or paths, travel with a world."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

GAME_VERSION = r"[0-9]{1,3}(?:\.[0-9]{1,3}){1,2}"
LOADER_VERSION = r"[0-9]+(?:\.[0-9]+){1,4}(?:[-+][A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*)?"
LOADERS = ("Forge", "NeoForge", "Fabric", "Quilt", "Vanilla")
MARKER = "fkae-runtime.json"


def game_number(game):
    if not isinstance(game, str) or not re.fullmatch(GAME_VERSION, game):
        raise ValueError("Не удалось определить версию Minecraft.")
    parts = tuple(map(int, game.split(".")))
    if parts < (1, 18) or (parts[0] != 1 and parts[0] < 26):
        raise ValueError(
            f"Minecraft {game} не поддерживается. Нужен релиз 1.18 или новее."
        )
    return parts


def java_major(game):
    version = game_number(game)
    return 25 if version >= (26,) else 21 if version >= (1, 20, 5) else 17


@dataclass(frozen=True)
class Runtime:
    game: str
    loader: str
    version: str
    java: int

    def __post_init__(self):
        minimum = java_major(self.game)
        if (
            self.loader not in LOADERS
            or not isinstance(self.version, str)
            or len(self.version) > 32
            or not re.fullmatch(LOADER_VERSION, self.version)
        ):
            raise ValueError(
                "Неизвестный загрузчик или некорректная версия загрузчика."
            )
        if self.loader == "Vanilla" and self.game != self.version:
            raise ValueError("Версия Vanilla должна совпадать с Minecraft.")
        if (
            type(self.java) is not int
            or self.java not in (17, 21, 25)
            or self.java < minimum
        ):
            raise ValueError(
                f"Minecraft {self.game} требует Java {minimum} или новее. Получено Java {self.java}."
            )

    @classmethod
    def parse(cls, raw):
        if isinstance(raw, cls):
            return raw
        if not isinstance(raw, list) or len(raw) != 4:
            raise ValueError("Некорректное описание окружения Minecraft.")
        return cls(*raw)

    def wire(self):
        return [self.game, self.loader, self.version, self.java]

    @property
    def key(self):
        return f"{self.game}-{self.loader.lower()}-{self.version}-j{self.java}"

    @property
    def label(self):
        loader = (
            self.loader if self.loader == "Vanilla" else f"{self.loader} {self.version}"
        )
        return f"Minecraft {self.game} · {loader} · Java {self.java}"

    def match(self, actual):
        if self.game != actual.game:
            raise ValueError(
                f"В сборке Minecraft {actual.game}, нужен Minecraft {self.game}."
            )
        if (self.loader, self.version) != (actual.loader, actual.version):
            raise ValueError(
                f"В сборке {actual.loader} {actual.version}, нужен {self.loader} {self.version}."
            )
        if self.java < actual.java:
            raise ValueError(
                f"Сборка требует Java {actual.java}, для входа используется Java {self.java}."
            )


DEFAULT = Runtime("1.20.1", "Forge", "47.4.32", 17)


def read_json(path):
    if (
        path.is_symlink()
        or path.is_junction()
        or not path.is_file()
        or path.stat().st_size > 4_000_000
    ):
        raise ValueError(
            f"Не удалось прочитать {path.name}. Проверьте профиль Minecraft."
        )
    try:
        data = json.loads(path.read_text("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"Повреждено описание {path.name}.") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Некорректное описание {path.name}.")
    return data


def server(folder):
    marker = Path(folder) / MARKER
    if not marker.exists():
        return DEFAULT
    return Runtime.parse(read_json(marker).get("runtime"))


def record(folder, runtime):
    (folder / MARKER).write_text(json.dumps({"runtime": runtime.wire()}), "utf8")


def detect(profile, *, legacy=True):
    """Understand TLauncher and standard launcher descriptors, including inherited profiles."""
    profile = Path(profile)
    if profile.is_symlink() or profile.is_junction():
        raise ValueError("Выберите обычную папку профиля.")
    marker = profile / MARKER
    if marker.is_file():
        return server(profile)
    path = profile / (profile.name + ".json")
    if not path.exists():
        if legacy:
            return DEFAULT
        raise ValueError(
            "В сборке нет описания версии Minecraft. Запустите её один раз через лаунчер."
        )
    return descriptor(read_json(path), profile.name, legacy=legacy)


def descriptor(data, name, *, legacy=False):
    """Read version identifiers only. Launcher arguments and URLs never become commands."""
    try:
        args = [
            v
            for a in data.get("arguments", {}).get("game", [])
            for v in (a.get("values", []) if isinstance(a, dict) else [a])
            if isinstance(v, str)
        ]
        libraries = [a["name"].split(":") for a in data.get("libraries", [])]
        major = data.get("javaVersion", {}).get("majorVersion")
    except (AttributeError, TypeError, KeyError) as exc:
        raise ValueError("Некорректный профиль Minecraft.") from exc

    def option(flag):
        if flag not in args:
            return ""
        i = args.index(flag) + 1
        if args.count(flag) != 1 or i >= len(args):
            raise ValueError(f"Проверьте параметр {flag} в описании профиля.")
        return args[i]

    game = option("--fml.mcVersion")
    inherited = data.get("inheritsFrom", "")
    if isinstance(inherited, str) and re.fullmatch(GAME_VERSION, inherited):
        if game and game != inherited:
            raise ValueError(
                f"В профиле указаны разные версии Minecraft {game} и {inherited}."
            )
        game = inherited
    loader, version = "", ""
    for lib in libraries:
        if len(lib) < 3:
            continue
        group, artifact, value = lib[:3]
        if (group, artifact) == ("net.neoforged", "neoforge"):
            loader, version = "NeoForge", value
        elif (group, artifact) == ("net.fabricmc", "fabric-loader"):
            loader, version = "Fabric", value
        elif (group, artifact) == ("org.quiltmc", "quilt-loader"):
            loader, version = "Quilt", value
        elif (
            group == "net.minecraftforge"
            and artifact in ("forge", "fmlloader")
            and loader in ("", "Forge")
        ):
            mc, _, forge = value.partition("-")
            if game and game != mc:
                raise ValueError(f"Профиль Minecraft {game} содержит библиотеки {mc}.")
            game, loader, version = mc, "Forge", forge
    if option("--fml.neoForgeVersion"):
        loader, version = "NeoForge", option("--fml.neoForgeVersion")
    elif option("--fml.forgeVersion") and loader in ("", "Forge"):
        if version and version != option("--fml.forgeVersion"):
            raise ValueError("Версия Forge расходится с установленными библиотеками.")
        loader, version = "Forge", option("--fml.forgeVersion")
    if not game:
        for value in (
            data.get("clientVersion"),
            data.get("jar"),
            data.get("id"),
            name,
        ):
            if isinstance(value, str) and re.fullmatch(GAME_VERSION, value):
                game = value
                break
    if not loader and data.get("mainClass") == "net.minecraft.client.main.Main":
        loader, version = "Vanilla", game
    if not game or not loader:
        if legacy and not data:
            return DEFAULT
        raise ValueError(
            f"Не удалось определить Minecraft и загрузчик профиля {name}."
        )
    java = java_major(game)
    if major is not None:
        if type(major) not in (int, float) or major not in (8, 16, 17, 21, 25):
            raise ValueError(f"Неизвестная версия Java {major}.")
        java = max(java, int(major))
    return Runtime(game, loader, version, java)
