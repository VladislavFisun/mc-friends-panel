"""Minecraft Java status request and round-trip check."""

import json
import os
import socket
import struct
import sys
import time
import zipfile

import mc_runtime as mc


def varint(number):
    buf = bytearray()
    while number >= 128:
        buf.append(number & 127 | 128)
        number >>= 7
    buf.append(number)
    return bytes(buf)


def string(data):
    return varint(len(data)) + data


def read_exact(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise EOFError("Соединение прервано")
    return data


def read_varint(stream):
    result = 0
    for shift in range(0, 35, 7):
        byte = read_exact(stream, 1)[0]
        result |= (byte & 127) << shift
        if byte < 128:
            return result
    raise ValueError("Повреждён ответ")


def protocol(server, rt):
    """Use version.json from Mojang's installed server bundle, independent of the loader."""
    path = server / "server.jar"
    if rt.loader in ("Forge", "NeoForge"):
        path = server / f"libraries/net/minecraft/server/{rt.game}/server-{rt.game}.jar"
    try:
        with zipfile.ZipFile(path) as jar:
            info = jar.getinfo("version.json")
            if info.file_size > 65536:
                raise ValueError("Некорректное описание версии сервера.")
            data = json.loads(jar.read(info))
        number = data["protocol_version"]
        if (
            data.get("id") != rt.game
            or type(number) is not int
            or not 0 < number < 2**31
        ):
            raise ValueError("Версия серверного JAR не совпадает с версией мира.")
        return number
    except (OSError, KeyError, TypeError, zipfile.BadZipFile) as exc:
        raise ValueError(
            f"Не удалось определить протокол Minecraft {rt.game}."
        ) from exc


def handshake(host, port, state, number):
    return string(
        b"\x00"
        + varint(number)
        + string(host.encode())
        + struct.pack(">HB", port, state)
    )


def ping(host="127.0.0.1", port=25565, *, server=None):
    if server is None:
        import files

        server = files.SERVER
    rt = mc.server(server)
    number = protocol(server, rt)
    port = int(port)
    with (
        socket.create_connection((host, port), timeout=7) as sock,
        sock.makefile("rb") as stream,
    ):
        sock.sendall(handshake(host, port, 1, number) + b"\x01\x00")
        length = read_varint(stream)
        if length > 2**21 or read_varint(stream) != 0:
            raise ValueError("Неожиданный пакет")
        size = read_varint(stream)
        if size > length:
            raise ValueError("Неверная длина")
        data = json.loads(read_exact(stream, size))
        nonce = os.urandom(8)
        start = time.monotonic()
        sock.sendall(b"\x09\x01" + nonce)
        if read_exact(stream, 10) != b"\x09\x01" + nonce:
            raise ValueError("Неверный ответ на ping")
        elapsed = round(1000 * (time.monotonic() - start))
    if data["version"]["protocol"] != number:
        raise ValueError("Ответил другой сервер или версия")
    players = data["players"]
    return f"{rt.loader} {rt.game}  •  {players['online']}/{players['max']} игроков  •  {elapsed} мс"


if __name__ == "__main__":
    print(ping(*sys.argv[1:]))
