from pathlib import Path
from datetime import datetime
from zipfile import ZipFile, ZIP_DEFLATED
import re
import subprocess
import zipfile
import json
import uuid
import hashlib
import os


def io_path(path):
    """Use the Windows extended namespace for deep file operations, never for JVM arguments."""
    if os.name != 'nt':
        return path
    value = os.path.abspath(path)
    if value.startswith('\\\\?\\'):
        return Path(value)
    if value.startswith('\\\\'):
        return Path('\\\\?\\UNC\\' + value[2:])
    return Path('\\\\?\\' + value)

ROOT = Path(__file__).resolve().parent
SERVER = ROOT / 'server'
MODS = SERVER / 'mods'
OUT = ROOT / 'share'
BACKUPS = ROOT / 'backups'
JAVA = ROOT / 'tools/jdk-17.0.21.1+2-jre/bin/java.exe'
VERSION = '1.20.1-47.4.32'
RELAY = 'e4mc-forge-6.2.3.jar'
CONFIG = SERVER / 'config/e4mc/e4mc.toml'


def offline_profile(name):
    if not re.fullmatch('[a-zA-Z0-9_]{3,16}', name):
        raise ValueError('Неверный ник')
    # Minecraft's UUID.nameUUIDFromBytes("OfflinePlayer:" + name).
    key = hashlib.md5(('OfflinePlayer:' + name).encode(), usedforsecurity=False).digest()
    return {'uuid': str(uuid.UUID(bytes=key, version=3)), 'name': name}


def offline_whitelist(name, add, server=None):
    path = (server or SERVER) / 'whitelist.json'
    profiles = json.loads(path.read_text('utf8'))
    kept = [p for p in profiles if p['name'].lower() != name.lower()]
    if add:
        kept.append(offline_profile(name))
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(kept, indent=2), 'utf8')
    tmp.replace(path)


def settings(server=None):
    return dict(line.split('=', 1) for line in ((server or SERVER)/'server.properties').read_text('latin1').splitlines()
                if '=' in line and not line.startswith('#'))


def local_port(props):
    value = props.get('server-port', '25565')
    if not re.fullmatch('[1-9][0-9]{0,4}', value) or int(value) > 65535:
        raise ValueError('Укажите server-port от 1 до 65535 в server.properties.')
    return int(value)


def launch(public, server=None, port=25565):
    import mc_install
    import mc_runtime as mc
    server = server or SERVER
    config = server/'config/e4mc/e4mc.toml'
    props = settings(server)
    required = {'server-ip':'127.0.0.1', 'server-port':str(port), 'level-name':'world'}
    if public:
        required.update({'white-list':'true', 'enforce-whitelist':'true'})
    for key, value in required.items():
        if props.get(key) != value:
            raise ValueError(f'В server.properties требуется {key}={value}')
    rt = mc.server(server)
    relay = mc_install.relay_file(server)
    adapter = mc_install.relay_arguments(rt, relay)
    if relay:
        conf, count = re.subn(r'(?m)^hostEnabled = (true|false)$',
                              'hostEnabled = ' + str(public).lower(), config.read_text('utf8'))
        if count != 1:
            raise ValueError('Проверьте hostEnabled в config/e4mc/e4mc.toml')
        config.write_text(conf, 'utf8')
    elif public:
        raise ValueError(f'Нет совместимого e4mc для {rt.label}. Доступен запуск на этом ПК.')
    entry = mc_install.launcher(rt)
    if not (server / entry).is_file():
        raise ValueError(f'Не найден сервер {rt.label}. Проверьте установку.')
    binary = mc_install.java(rt.java, install=False)
    if relay and mc_install.forge18(rt):
        entry = mc_install.forge18_args(server, entry, relay)
    args = ['@' + entry] if entry.endswith('.txt') else ['-jar', entry]
    return subprocess.Popen([binary, '@user_jvm_args.txt', *adapter, *args, 'nogui'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        cwd=server.resolve(), creationflags=subprocess.CREATE_NO_WINDOW,
        text=True, encoding='utf8', errors='replace', bufsize=1)


def safe_files(folder):
    for f in folder.iterdir():
        if f.is_symlink() or f.is_junction():
            continue
        if f.is_file():
            yield f
        elif f.is_dir():
            yield from safe_files(f)


def backup():
    if not (SERVER/'world/level.dat').exists():
        raise FileNotFoundError('Мир ещё не создан')
    BACKUPS.mkdir(exist_ok=True)
    target = BACKUPS / datetime.now().strftime('world-%Y-%m-%d_%H-%M-%S.zip')
    temp = target.with_suffix('.tmp')
    try:
        with ZipFile(temp, 'w', ZIP_DEFLATED, compresslevel=2) as z:
            for f in safe_files(SERVER):
                rel = f.relative_to(SERVER)
                if rel.parts[0] in ('world','config','defaultconfigs','mods','kubejs','scripts',
                                     'server.properties','ops.json','whitelist.json','banned-ips.json',
                                     'banned-players.json','user_jvm_args.txt','fkae-runtime.json') and f.name != 'session.lock':
                    z.write(f, rel)
            if SERVER == ROOT / 'server' and (ROOT / 'cloud-local/packs/fkae.json').is_file():
                from publish_mods import matching_release

                release = matching_release()
                if release:
                    z.writestr('fkae.json', json.dumps(release, ensure_ascii=False).encode('utf8'))
        temp.rename(target)
    finally:
        temp.unlink(missing_ok=True)
    return target


def common_jars():
    return sorted(f for f in MODS.glob('*.jar') if not f.name.lower().startswith('e4mc')
                  and f.is_file() and not f.is_symlink())


def shader_pack(jars):
    """Export client graphics via Modrinth URLs and include checked shared mods."""
    manifest = json.loads((ROOT / "shaders.json").read_text("utf8"))
    default = next(
        Path(entry["path"]).name for entry in manifest["files"]
        if entry["path"].startswith("shaderpacks/ComplementaryReimagined_")
    )
    config = f"enableShaders=true\nshaderPack={default}\n"
    allowed = set(common_jars())
    OUT.mkdir(exist_ok=True)
    target = OUT / f"F.K.A.E-Forge-{VERSION}.mrpack"
    temp = target.with_suffix(".mrpack.tmp")
    try:
        with ZipFile(temp, "w", ZIP_DEFLATED) as z:
            z.writestr("modrinth.index.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            z.writestr("overrides/config/oculus.properties", config)
            for f in jars:
                if f not in allowed or not zipfile.is_zipfile(f):
                    raise ValueError(f"Проверьте файл {f.name}")
                if f.name.lower().startswith(("oculus", "embeddium-", "optifine", "rubidium-", "iris-", "sodium-")):
                    raise ValueError(f"Снимите отметку с {f.name}. В сборке уже есть Oculus и Embeddium.")
                z.write(f, "overrides/mods/" + f.name)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target


FRIEND_STEPS = (
    "1. В лаунчере создай отдельный профиль Minecraft Java 1.20.1 с Forge 47.4.32 и Java 17. "
    "Запусти его один раз и закрой игру.\r\n"
    "2. Открой папку этого профиля. Распакуй ZIP и скопируй файлы .jar из папки mods "
    "в пустую папку mods профиля. Не вкладывай mods в mods. Старые моды сохрани отдельно.\r\n"
    "3. Запусти этот профиль и сообщи мне свой игровой ник для белого списка.\r\n"
    "4. Получи у меня актуальный адрес сервера и введи его в «Сетевая игра → Прямое подключение»."
)


def instructions(runtime):
    if runtime is None:
        return FRIEND_STEPS
    return (runtime.label + "\r\n1. Создай отдельный профиль с указанными версиями игры и загрузчика. "
            "Запусти его один раз и закрой игру.\r\n" + FRIEND_STEPS.split("\r\n", 1)[1])


def pack(jars):
    allowed = set(common_jars())
    if any(f not in allowed for f in jars):
        raise ValueError("Проверьте выбранные серверные моды.")
    return write_mod_zip(jars, OUT / f'Friends-Forge-{VERSION}.zip')


def write_mod_zip(jars, target, runtime=None):
    target.parent.mkdir(exist_ok=True, parents=True)
    temp = target.with_suffix('.tmp')
    try:
        with ZipFile(temp, 'w') as z:
            z.mkdir('mods/')
            for f in jars:
                if (f.is_symlink() or f.name.lower().startswith('e4mc')
                        or f.suffix.lower() != '.jar' or not zipfile.is_zipfile(f)):
                    raise ValueError(f'Проверьте файл {f.name}')
                z.write(f, 'mods/' + f.name)
            info = ('Minecraft Java 1.20.1  /  Forge 47.4.32  /  Java 17\r\n'
                    'https://files.minecraftforge.net/net/minecraftforge/forge/index_1.20.1.html\r\n\r\n'
                    f'{FRIEND_STEPS}\r\n\r\n'
                    f'Общих модов: {len(jars)}\r\n' + '\r\n'.join(f.name for f in jars))
            if runtime:
                info = instructions(runtime) + '\r\n\r\n' + '\r\n'.join(f.name for f in jars)
            z.writestr('README.txt', info.encode('utf-8-sig'))
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target
