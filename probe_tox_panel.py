"""Two real Qt panels and Tox workers on loopback. Never uses the user's profile."""

import queue
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import files
from desktop_state import Library
from panel import Panel, QApplication, Qt
from tox_directory import Worker
from tox_native import FilePeer, Node, library
from tox_social import check


def check_bundle(panels, root, until):
    import mc_runtime
    from test_modsync import jar

    host, guest = (p.desktop for p in panels)
    source = root / "host/versions/Reef/mods"
    source.mkdir(parents=True)
    mc_runtime.record(source.parent, mc_runtime.DEFAULT)
    destination = root / "guest/versions"
    destination.mkdir(parents=True)
    for name in ("reef", "wind", "local"):
        (source / (name + ".jar")).write_bytes(jar(name, "1"))
    key = host.library.add_pack(source.parent.parent, "Reef")
    host.library.choose_mod(key, "friend", "local.jar", False)

    def js(ui, script):
        values = []
        ui.page.runJavaScript(script, values.append)
        until(lambda: values, timeout=5)
        return values[0]

    host.sync()
    js(host, f"act('sharePack:{key}')")
    until(lambda: js(host, "!!$('[data-a^=chooseRecipient]')"), timeout=10)
    js(host, "$('[data-a^=chooseRecipient]').click(); $('[data-a^=offerTo]').click()")
    until(lambda: any(o["state"] == "pending" for o in guest.net.state.get("bundles", [])), timeout=20)
    check(not list(destination.iterdir()))
    with (
        patch.object(guest.tools, "versions", return_value=dict(path=str(destination), launcher="", revision=0)),
        patch("modsync.minecraft_open", return_value=False),
        patch("publish_mods.modrinth_version", side_effect=AssertionError),
    ):
        guest.sync()
        js(guest, "go('alerts')")
        until(lambda: js(guest, "!!$('[data-a^=bundleView]')"), timeout=5)
        js(guest, "$('[data-a^=bundleView]').click()")
        check(js(guest, "$$('.bundle-list .setting-row').length") == 2)
        js(guest, "$('[data-a^=bundleInstall]').click()")
        until(lambda: host.net.state["bundles"][0]["state"] not in ("pending", "accepted"))
        check(host.net.state["bundles"][0]["state"] == "done", str(guest.net.state["bundles"]))
        folder = guest.library.pack(guest.library.prefs["activePack"])
        check(folder.parent == destination)
        check({p.name for p in (folder / "mods").iterdir()} == {"reef.jar", "wind.jar"})
        for path in (folder / "mods").iterdir():
            check(path.read_bytes() == (source / path.name).read_bytes())
        print("PASS private offer, preview, approval, Tox file transfer and isolated profile in two panels", flush=True)


def run():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    ends = queue.Queue()
    ready = threading.Barrier(2)
    endpoints = {}

    def local_bootstrap(node):
        # Each thread obtains its own local endpoint. No cross-thread access to toxcore.
        lib = node.lib
        endpoints[node.name] = (
            lib.tox_self_get_udp_port(node.instance, None),
            node.bytes(lib.tox_self_get_dht_id),
        )
        ready.wait(timeout=10)
        for port, key in list(endpoints.values()):
            lib.tox_bootstrap(node.instance, b"127.0.0.1", port, key, None)

    def local_files(node):
        for port, key in list(endpoints.values()):
            node.lib.tox_bootstrap(node.instance, b"127.0.0.1", port, key, None)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        homes = [root / "one", root / "two"]
        for home in homes:
            home.mkdir()
        founder = Node(library(), "Seed")
        try:
            groups = [founder.enter().hex() for _ in range(3)]
            (homes[0] / "profile.tox").write_bytes(founder.savedata())
        finally:
            founder.close()
        for home in homes:
            ends.put(home)

        def create(name):
            return Worker(name, ends.get_nowait())

        libraries = [Library(files.SERVER, h / "ui") for h in homes]
        for lib, nick in zip(libraries, ("Анна", "Boris"), strict=True):
            lib.save(nick=nick)
        with (
            patch("tox_tab.Worker", create),
            patch("tox_groups.groups", return_value=groups),
            patch.object(Node, "connect", local_bootstrap),
            patch.object(FilePeer, "connect", local_files),
            patch(
                "desktop.Library",
                side_effect=libraries,
            ),
        ):
            panels = []

            def until(test, timeout=80):
                end = time.monotonic() + timeout
                while time.monotonic() < end:
                    app.processEvents()
                    for p in panels:
                        if p.network.alert:
                            raise RuntimeError(p.network.alert)
                    if test():
                        return
                    time.sleep(0.025)
                raise TimeoutError([p.network.hint.text() for p in panels])

            try:
                for name in ("Анна", "Boris"):
                    p = Panel(desktop=True)
                    panels.append(p)
                    p.setAttribute(Qt.WA_DontShowOnScreen, True)
                    p.show()
                    p.navigate(7)
                    check(p.network.worker and p.network.name.text() == name)
                a, b = [p.network for p in panels]
                until(lambda: all(d.state["coverage"] for d in (a, b)))
                print("PASS automatic Tox connection in both panels", flush=True)
                panels[0].desktop.perform(
                    "profile", dict(nick="Анна2", avatar=1, display="Анна")
                )
                until(
                    lambda: any(
                        u["name"] == "Анна2" for u in b.state["people"].values()
                    )
                )
                print("PASS live nickname change without disconnect", flush=True)
                b.tabs.button(1).click()
                b.filter.setText("Нн")
                check(b.table.rowCount() == 1, "Ник не найден.")
                b.table.selectRow(0)
                b.primary.click()
                until(lambda: a.state["events"], timeout=20)
                a.tabs.button(3).click()
                a.table.selectRow(0)
                a.primary.click()
                until(
                    lambda: all(
                        next(iter(d.state["people"].values()))["friend"] for d in (a, b)
                    ),
                    timeout=20,
                )
                print("PASS search and handshake in two Qt panels", flush=True)
                ak, bk = a.state["key"], b.state["key"]
                for p in panels:
                    p.desktop.home()
                    p.desktop.sync()
                if "--bundle" in sys.argv:
                    check_bundle(panels, root, until)
                    return
                sent = []
                panels[0].desktop.page.runJavaScript(
                    f"""act('chat:{bk}'); $('#msg').value='Привет из панели';
                        $('#say').requestSubmit(); true""",
                    sent.append,
                )
                until(
                    lambda: (
                        sent and any(e["kind"] == "chat" for e in b.state["events"])
                    ),
                    timeout=20,
                )
                panels[1].desktop.sync()
                text = []
                panels[1].desktop.page.runJavaScript(
                    f"""act('chat:{ak}'); $('.bubble').textContent""", text.append
                )
                until(lambda: text, timeout=5)
                check("Привет из панели" in text[0])
                print(
                    "PASS chat via WebChannel between two desktop windows", flush=True
                )
                host = panels[0]
                host.public = host.ready = host.running = True
                host.online = False
                host.host = "probe.e4mc.link"
                host.results = ["OK", "Доступен"]
                host.players_text = "2/10"
                a.tabs.button(0).click()
                a.controls()
                a.game_name.setText("Islands")
                from PySide6.QtWidgets import QInputDialog, QMessageBox

                with patch.object(QMessageBox, "warning", return_value=QMessageBox.Yes):
                    a.publish.click()
                b.tabs.button(0).click()
                until(lambda: b.table.rowCount() == 1, timeout=20)
                check(b.table.item(0, 0).text() == "Islands")
                b.table.selectRow(0)
                with patch.object(
                    QInputDialog, "getText", return_value=("Boris", True)
                ):
                    b.primary.click()
                until(
                    lambda: any(
                        e["kind"] == "join" and not e["sent"] for e in a.state["events"]
                    ),
                    timeout=20,
                )
                a.tabs.button(3).click()
                a.table.selectRow(0)
                check(a.current()[2]["kind"] == "join")
                fake = root / "game"
                fake.mkdir()
                (fake / "whitelist.json").write_text("[]")
                with (
                    patch.object(files, "SERVER", fake),
                    patch.object(QMessageBox, "warning", return_value=QMessageBox.Yes),
                ):
                    a.primary.click()
                    check(a.waiting and "Boris" in host.names)
                    host.process_line(
                        "[Server thread/INFO] [minecraft/MinecraftServer]: Reloaded the whitelist"
                    )
                    until(
                        lambda: any(
                            e.get("host") == "probe.e4mc.link"
                            for e in b.state["events"]
                        ),
                        timeout=20,
                    )
                    a.tabs.button(0).click()
                    b.tabs.button(0).click()
                    a.publish.click()
                    a.ended()
                    check("Boris" not in host.names)
                print("PASS private approval, address and guest cleanup", flush=True)
                until(lambda: b.table.rowCount() == 0, timeout=20)
                print(
                    "PASS publish/withdraw in the real panel (simulated game)",
                    flush=True,
                )
            finally:
                for p in panels:
                    p.ready = p.running = False
                    p.close()
                    app.processEvents()


if __name__ == "__main__":
    run()
