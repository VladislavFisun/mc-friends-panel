"""Pinned c-toxcore Windows API. Instances belong to a single worker thread."""

import ctypes as c
import hashlib
import tarfile
import urllib.request
from collections import deque
from pathlib import Path

VERSION = "0.2.25"
ARCHIVE = f"toxcore-v{VERSION}-windows-x86_64.tar.gz"
ROOT = Path(__file__).parent / "tools"
LIB = "toxcore-windows-x86_64/bin/libtoxcore.dll"
ARCHIVE_SHA = "86ed66343169148383f3bcfc682228bccff58c98bc511f1d34cafaf50cd3d76a"
DLL_SHA = "6655190b8cdad523b1a2bdfd8f1c4d70f8363749235be00f76d070aad4b0868b"


def install():
    ROOT.mkdir(exist_ok=True)
    if (ROOT / LIB).is_file() and hashlib.sha256(
        (ROOT / LIB).read_bytes()
    ).hexdigest() == DLL_SHA:
        return
    file = ROOT / ARCHIVE
    if not file.exists():
        url = f"https://github.com/TokTok/c-toxcore/releases/download/v{VERSION}/{ARCHIVE}"
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read(32 * 1024**2)
        if hashlib.sha256(data).hexdigest() != ARCHIVE_SHA:
            raise ValueError("Неверная контрольная сумма загрузки.")
        file.write_bytes(data)
    if hashlib.sha256(file.read_bytes()).hexdigest() != ARCHIVE_SHA:
        raise ValueError("Проверьте архив c-toxcore.")
    with tarfile.open(file) as package:
        dll = package.extractfile(LIB).read()
    if hashlib.sha256(dll).hexdigest() != DLL_SHA:
        raise ValueError("Проверьте библиотеку.")
    (ROOT / LIB).parent.mkdir(parents=True, exist_ok=True)
    if not (ROOT / LIB).exists():
        (ROOT / LIB).write_bytes(dll)


ptr, num, size, boolean = c.c_void_p, c.c_uint32, c.c_size_t, c.c_bool
on_join = c.CFUNCTYPE(None, ptr, num, num, ptr)
on_packet = c.CFUNCTYPE(None, ptr, num, num, ptr, size, ptr)
on_exit = c.CFUNCTYPE(None, ptr, num, num, num, ptr, size, ptr, size, ptr)
on_self = c.CFUNCTYPE(None, ptr, num, ptr)


def library():
    path = ROOT / LIB
    if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != DLL_SHA:
        raise RuntimeError(
            "Установите проверенную библиотеку: python tox_probe.py --install"
        )
    lib = c.CDLL(str(path))

    def bind(name, result, *args):
        f = getattr(lib, "tox_" + name)
        f.argtypes = args
        f.restype = result

    bind("options_new", ptr, ptr)
    bind("options_free", None, ptr)
    for option in (
        "ipv6_enabled",
        "local_discovery_enabled",
        "experimental_groups_persistence",
    ):
        bind("options_set_" + option, None, ptr, boolean)
    bind("options_set_savedata_type", None, ptr, num)
    bind("options_set_savedata_data", boolean, ptr, ptr, size)
    bind("new", ptr, ptr, ptr)
    bind("kill", None, ptr)
    bind("iterate", None, ptr, ptr)
    bind("get_savedata_size", size, ptr)
    bind("get_savedata", None, ptr, ptr)
    bind("self_get_public_key", None, ptr, ptr)
    bind("self_get_dht_id", None, ptr, ptr)
    bind("self_get_udp_port", c.c_uint16, ptr, ptr)
    bind("bootstrap", boolean, ptr, c.c_char_p, c.c_uint16, ptr, ptr)
    bind("add_tcp_relay", boolean, ptr, c.c_char_p, c.c_uint16, ptr, ptr)
    bind("self_get_connection_status", num, ptr)
    bind("self_get_address", None, ptr, ptr)
    bind("friend_add_norequest", num, ptr, ptr, ptr)
    bind("friend_by_public_key", num, ptr, ptr, ptr)
    bind("friend_delete", boolean, ptr, num, ptr)
    bind("group_get_group_list_size", num, ptr)
    bind("group_get_group_list", None, ptr, ptr)
    bind("group_self_set_name", boolean, ptr, num, ptr, size, ptr)
    bind("group_self_get_public_key", boolean, ptr, num, ptr, ptr)
    bind("group_peer_get_public_key", boolean, ptr, num, num, ptr, ptr)
    bind("group_is_connected", boolean, ptr, num, ptr)
    bind("group_reconnect", boolean, ptr, num, ptr)
    bind("group_disconnect", boolean, ptr, num, ptr)
    bind("group_send_custom_packet", boolean, ptr, num, boolean, ptr, size, ptr)
    bind("callback_group_custom_packet", None, ptr, on_packet)
    bind("callback_group_peer_exit", None, ptr, on_exit)
    bind("callback_group_self_join", None, ptr, on_self)
    bind("group_new", num, ptr, num, ptr, size, ptr, size, ptr)
    bind("group_join", num, ptr, ptr, ptr, size, ptr, size, ptr)
    bind("group_get_chat_id", boolean, ptr, num, ptr, ptr)
    bind("group_peer_get_name_size", size, ptr, num, num, ptr)
    bind("group_peer_get_name", boolean, ptr, num, num, ptr, ptr)
    bind("callback_group_peer_join", None, ptr, on_join)
    bind("callback_group_custom_private_packet", None, ptr, on_packet)
    bind(
        "group_send_custom_private_packet",
        boolean,
        ptr,
        num,
        num,
        boolean,
        ptr,
        size,
        ptr,
    )
    return lib


class Peer:
    def __init__(self, lib, name, saved=None):
        self.lib = lib
        self.name = name.encode()
        self.joins = []
        self.received = []
        self.peers = {}
        opt = lib.tox_options_new(None)
        if not opt:
            raise MemoryError
        try:
            lib.tox_options_set_ipv6_enabled(opt, False)
            lib.tox_options_set_local_discovery_enabled(opt, False)
            lib.tox_options_set_experimental_groups_persistence(opt, True)
            if saved:
                lib.tox_options_set_savedata_type(opt, 1)
                if not lib.tox_options_set_savedata_data(opt, saved, len(saved)):
                    raise ValueError("Не удалось восстановить профиль.")
            err = num()
            self.instance = lib.tox_new(opt, c.byref(err))
            if not self.instance or err.value:
                self.close()
                raise RuntimeError(f"tox_new: {err.value}")
        finally:
            lib.tox_options_free(opt)
        self.join_cb = on_join(
            lambda _, group, peer, ctx: self.joins.append((group, peer))
        )
        self.packet_cb = on_packet(
            lambda _, group, peer, data, n, ctx: self.received.append(
                c.string_at(data, n)
            )
        )
        lib.tox_callback_group_peer_join(self.instance, self.join_cb)
        lib.tox_callback_group_custom_private_packet(self.instance, self.packet_cb)

    def close(self):
        if self.instance:
            self.lib.tox_kill(self.instance)
            self.instance = None

    def bytes(self, fn, n=32):
        buf = c.create_string_buffer(n)
        fn(self.instance, buf)
        return buf.raw

    def bootstrap(self, other):
        port = self.lib.tox_self_get_udp_port(other.instance, None)
        key = other.bytes(self.lib.tox_self_get_dht_id)
        if not self.lib.tox_bootstrap(self.instance, b"127.0.0.1", port, key, None):
            raise RuntimeError("Не удалось связать тестовые узлы.")

    def enter(self, chat=None):
        err = num()
        if chat is None:
            self.group = self.lib.tox_group_new(
                self.instance, 0, b"FKAE", 4, self.name, len(self.name), c.byref(err)
            )
        else:
            self.group = self.lib.tox_group_join(
                self.instance, chat, self.name, len(self.name), None, 0, c.byref(err)
            )
        if err.value:
            raise RuntimeError(f"Tox group: {err.value}")
        return self.chat_id()

    def chat_id(self):
        buf = c.create_string_buffer(32)
        if not self.lib.tox_group_get_chat_id(self.instance, self.group, buf, None):
            raise RuntimeError("Отсутствует ID группы.")
        return buf.raw

    def tick(self):
        self.lib.tox_iterate(self.instance, None)
        while self.joins:
            group, peer = self.joins.pop()
            n = self.lib.tox_group_peer_get_name_size(self.instance, group, peer, None)
            if 0 < n <= 128:
                buf = c.create_string_buffer(n)
                if self.lib.tox_group_peer_get_name(
                    self.instance, group, peer, buf, None
                ):
                    self.peers[buf.raw] = peer

    def send(self, recipient, data):
        peer = self.peers[recipient.name]
        err = num()
        if not self.lib.tox_group_send_custom_private_packet(
            self.instance, self.group, peer, True, data, len(data), c.byref(err)
        ):
            raise RuntimeError(f"Не отправлен приватный пакет: {err.value}")


# IPv4 bootstrap and relay endpoints, from https://nodes.tox.chat/json.
# These nodes introduce peers to Tox. They do not operate the FKAE groups.
NODES = (
    (
        b"144.217.167.73",
        33445,
        "7E5668E0EE09E19F320AD47902419331FFEE147BB3606769CFBE921A2A2FD34C",
    ),
    (
        b"139.162.110.188",
        443,
        "F76A11284547163889DDC89A7738CF271797BF5E5E220643E97AD3C7E7903D55",
    ),
    (
        b"172.105.109.31",
        33445,
        "D46E97CF995DC1820B92B7D899E152A217D36ABE22730FEA4B6BF1BFC06C617C",
    ),
    (
        b"172.104.215.182",
        443,
        "DA2BD927E01CD05EBCC2574EBE5BEBB10FF59AE0B2105A7D1E2B40E49BB20239",
    ),
)


class Node(Peer):
    """Keep callbacks alive. Never call back into toxcore from a callback."""

    def __init__(self, lib, name, saved=None):
        super().__init__(lib, name, saved)
        self.events = deque(maxlen=1024)
        self.callbacks = {}

        def listen(kind, callback, fn):
            self.callbacks[kind] = callback(fn)
            getattr(lib, "tox_callback_group_" + kind)(
                self.instance, self.callbacks[kind]
            )

        def receive(private):
            def packet(_, g, p, buf, n, ctx):
                if 0 < n <= 1024:
                    self.events.append(("packet", g, p, private, c.string_at(buf, n)))

            return packet

        listen("custom_packet", on_packet, receive(False))
        listen("custom_private_packet", on_packet, receive(True))
        listen(
            "peer_join",
            on_join,
            lambda _, g, p, ctx: self.events.append(("join", g, p)),
        )
        listen("self_join", on_self, lambda _, g, ctx: self.events.append(("self", g)))
        listen(
            "peer_exit",
            on_exit,
            lambda _, g, p, *args: self.events.append(("exit", g, p)),
        )

    def connect(self):
        for host, port, key in NODES:
            self.lib.tox_bootstrap(self.instance, host, 33445, bytes.fromhex(key), None)
            self.lib.tox_add_tcp_relay(
                self.instance, host, port, bytes.fromhex(key), None
            )

    def savedata(self):
        return self.bytes(
            self.lib.tox_get_savedata, self.lib.tox_get_savedata_size(self.instance)
        )

    def groups(self):
        count = self.lib.tox_group_get_group_list_size(self.instance)
        nums = (num * count)()
        if count:
            self.lib.tox_group_get_group_list(self.instance, nums)
        result = {}
        for g in nums:
            self.group = g
            result[g] = self.chat_id().hex()
        return result

    def rename(self, g):
        if not self.lib.tox_group_self_set_name(
            self.instance, g, self.name, len(self.name), None
        ):
            raise RuntimeError("Не удалось установить ник участника.")

    def key(self, g, p=None):
        buf = c.create_string_buffer(32)
        ok = (
            self.lib.tox_group_self_get_public_key(self.instance, g, buf, None)
            if p is None
            else self.lib.tox_group_peer_get_public_key(self.instance, g, p, buf, None)
        )
        return buf.raw.hex() if ok else None

    def send_frame(self, g, data, p=None):
        if p is None:
            return self.lib.tox_group_send_custom_packet(
                self.instance, g, True, data, len(data), None
            )
        return self.lib.tox_group_send_custom_private_packet(
            self.instance, g, p, True, data, len(data), None
        )

    def friend(self, address, add=True):
        key = bytes.fromhex(address)[:32]
        error = num()
        number = self.lib.tox_friend_by_public_key(self.instance, key, c.byref(error))
        if add and error.value:
            self.lib.tox_friend_add_norequest(self.instance, key, c.byref(error))
            if error.value:
                raise ValueError("Tox отклонил контакт.")
        if not add and not error.value:
            self.lib.tox_friend_delete(self.instance, number, None)
