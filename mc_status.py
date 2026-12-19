"""Minecraft Java 1.20.1 status request and round-trip check."""
import json
import os
import socket
import struct
import sys
import time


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


def handshake(host, port, state):
    return string(b'\x00' + varint(763) + string(host.encode()) + struct.pack('>HB', port, state))


def ping(host='127.0.0.1', port=25565):
    with socket.create_connection((host, port), timeout=7) as sock, sock.makefile('rb') as stream:
        sock.sendall(handshake(host, port, 1) + b'\x01\x00')
        length = read_varint(stream)
        if length > 2**21 or read_varint(stream) != 0:
            raise ValueError('Неожиданный пакет')
        size = read_varint(stream)
        if size > length:
            raise ValueError('Неверная длина')
        data = json.loads(read_exact(stream, size))
        nonce = os.urandom(8)
        start = time.monotonic()
        sock.sendall(b'\x09\x01' + nonce)
        if read_exact(stream, 10) != b'\x09\x01' + nonce:
            raise ValueError('Неверный ответ на ping')
        elapsed = round(1000 * (time.monotonic() - start))
    if data['version']['protocol'] != 763 or not 'forgeData' in data:
        raise ValueError('Ответил другой сервер или версия')
    players = data['players']
    return f"Forge 1.20.1  •  {players['online']}/{players['max']} игроков  •  {elapsed} мс"


if __name__ == '__main__':
    print(ping(*sys.argv[1:]))
