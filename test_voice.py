"""Offline signed-packet tests and two local Qt WebRTC endpoints, no devices."""

import base64
import json
import queue
import time
import unittest
import zlib
from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_tox
from tox_social import tag
from voice_room import MAX_SDP, pages, unpack

try:
    from PySide6.QtCore import QEventLoop, QStringListModel, Qt, QTimer, QUrl
    from PySide6.QtWebEngineCore import QWebEnginePermission
    from PySide6.QtWidgets import QDialogButtonBox, QMessageBox, QTabWidget, QWidget

    import desktop
    import desktop_voice
except ImportError:
    desktop = None


class RoomTests(test_tox.Base):
    def pair(self, approve=True):
        host, guest = self.connected_pair()
        self.card = test_tox.sample()
        host.publish(self.card, "demo.e4mc.link")
        guest.inbox.request(host.frames.id, host.game, "Guest")
        guest.inbox.dispatch(self.now, guest.direct)
        self.ref = host.snapshot()["events"][0]["id"]
        if approve:
            host.inbox.decide(guest.frames.id, self.ref, True, host.game, host.host)
            host.inbox.dispatch(self.now, host.direct)
        return host, guest

    def test_denied_or_pending_cannot_join_or_signal(self):
        host, guest = self.pair(False)
        guest.direct(host.frames.id, "voice", {"join": "a" * 16, "ref": self.ref})
        self.assertFalse(host.voice.hosted)
        guest.voice_output = Mock()
        guest.command("voiceJoin", "a" * 16, host.frames.id, host.game, self.ref)
        self.assertEqual(guest.voice_output.call_args.args[1], "end")
        with self.assertRaises(ValueError):
            host.voice.fragment(guest.frames.id, {"t": ""})
        with self.assertRaises(ValueError):
            host.frames.read(
                guest.frames.sign(test_tox.CHAT, test_tox.PEER, "voice", {}),
                test_tox.CHAT,
                test_tox.PEER,
                False,
                self.now,
            )

    def test_private_signal_and_shutdown(self):
        host, guest = self.pair()
        guest.voice_output = Mock()
        a, b = host.frames.id, guest.frames.id
        guest.command("voiceJoin", "b" * 16, a, host.game, self.ref)
        guest.tick()
        host.command("voiceJoin", "a" * 16, a, host.game, "")
        host.tick()
        self.assertEqual(host.voice.members, {a: "a" * 16, b: "b" * 16})
        self.assertEqual(guest.voice.members, host.voice.members)
        sdp = "v=0\r\n" + "".join(tag() for _ in range(60))
        host.command("voiceSignal", "a" * 16, b, "b" * 16, sdp)
        for i in range(20):
            host.voice.flush(self.now + i)
        guest.voice_output.assert_called_with(
            "b" * 16, "signal", {"key": a, "token": "a" * 16, "sdp": sdp}
        )
        self.assertTrue(
            all(
                call.args[2] is not None and len(call.args[1]) <= 1024
                for call in self.node.send_frame.call_args_list
                if json.loads(call.args[1])[0][6] in ("voice", "rtc")
            )
        )
        host.publish(None, "")
        self.assertFalse(host.voice.members or guest.voice.members or host.voice.hosted)

    def test_block_and_timeout(self):
        host, guest = self.pair()
        guest.command("voiceJoin", "b" * 16, host.frames.id, host.game, self.ref)
        guest.tick()
        host.tick()
        self.assertEqual(guest.voice.members, {guest.frames.id: "b" * 16})
        host.command("block", guest.frames.id)
        host.tick()
        self.assertFalse(host.voice.hosted)
        guest.voice.tick(self.now + 25)
        self.assertFalse(guest.voice.token)

    def test_size_limits(self):
        self.assertEqual(unpack(pages("v=0\r\n")), "v=0\r\n")
        with self.assertRaises(ValueError):
            unpack([base64.b64encode(zlib.compress(b"v=0" + b"x" * MAX_SDP)).decode()])
        with self.assertRaises(ValueError):
            pages("v=0" + "x" * MAX_SDP)

    def test_large_roster_and_old_session(self):
        host, guest = self.pair()
        room = host.voice
        guest.voice_output = Mock()
        for i in range(72):
            room.admit(f"{i:064x}", f"{i:016x}", tag(), self.now)
        guest.command("voiceJoin", "b" * 16, host.frames.id, host.game, self.ref)
        guest.tick()
        self.assertEqual(len(room.hosted), 73)
        room.publish_page(self.now)
        self.assertFalse(guest.voice.members)
        # Lose one page. No partial participant lists should reach the UI.
        with patch.object(host, "direct", return_value=False):
            room.publish_page(self.now + 1)
        for i in range(2, len(room.roster_pages)):
            room.publish_page(self.now + i)
        guest.voice_output.assert_not_called()
        room.publish_page(self.now + 14)
        room.publish_page(self.now + 15)
        self.assertEqual(
            guest.voice.members, {k: row[0] for k, row in room.hosted.items()}
        )
        guest.voice_output.assert_called_once()
        guest.voice.tick(self.now + 16)
        room.publish_page(self.now + 16)
        self.assertNotIn("p", json.loads(self.node.send_frame.call_args.args[1])[0][8])
        room.receive(f"{1:064x}", {"bye": "0" * 16}, self.now)
        self.assertEqual(len(room.hosted), 73)
        room.receive(f"{1:064x}", {"bye": f"{1:016x}"}, self.now)
        self.assertEqual(len(room.hosted), 72)
        guest.command("voiceLeave", "b" * 16)
        guest.command("voiceJoin", "c" * 16, host.frames.id, host.game, self.ref)
        guest.tick()
        guest.command("voiceLeave", "b" * 16)
        self.assertEqual(guest.voice.token, "c" * 16)
        self.assertEqual(len(room.hosted), 72)

    def group(self, count):
        # In-process Tox group with distinct signing keys and real admission events.
        clients = []

        def route(sender, group, packet, peer):
            for idx, client in enumerate(clients):
                if idx != sender and (peer is None or idx == peer):
                    client.process(("packet", group, sender, peer is not None, packet))
            return True

        for i in range(count):
            home = self.root / str(i)
            home.mkdir()
            node = Mock()
            node.name = f"Player{i}".encode()
            node.events = deque()
            node.groups.return_value = {0: test_tox.CHAT}
            node.key.side_effect = lambda g, p=None, me=i: (
                f"{me if p is None else p:064x}"
            )
            node.savedata.return_value = b"fixture"
            node.bytes.return_value = bytes([i + 1]) * 36 + b"\0\0"
            node.send_frame.side_effect = lambda *args, me=i: route(me, *args)
            client = test_tox.Directory(node, home, [test_tox.CHAT])
            clients.append(client)
            self.addCleanup(client.close)
        self.addCleanup(clients.clear)
        for client in clients:
            client.broadcast("hello", {})
        self.card = test_tox.sample()
        host = clients[0]
        host.publish(self.card, "demo.e4mc.link")
        for i, guest in enumerate(clients[1:]):
            guest.inbox.request(host.frames.id, host.game, f"Guest{i}")
            guest.inbox.dispatch(self.now, guest.direct)
            ref = guest.snapshot()["events"][0]["id"]
            host.inbox.decide(guest.frames.id, ref, True, host.game, host.host)
            host.inbox.dispatch(self.now, host.direct)
        return clients

    @unittest.skipIf(desktop is None, "Install Qt WebEngine")
    def test_source_consent(self):
        class Fixture(QWidget):
            joined = False
            closed = False
            picker = None

        w = Fixture()
        w.setAttribute(Qt.WA_DontShowOnScreen)
        request = Mock()
        request.windowsModel.return_value = QStringListModel(["Test game"])
        request.screensModel.return_value = QStringListModel(["Display"])
        desktop_voice.CallWindow.choose_source(w, request)
        request.cancel.assert_called_once()
        w.joined = True
        with patch("desktop_voice.QDialog.open"):
            for idx in (0, 1):
                desktop_voice.CallWindow.choose_source(w, request)
                tabs = w.picker.findChild(QTabWidget)
                tabs.setCurrentIndex(idx)
                ok = w.picker.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                self.assertFalse(ok.isEnabled())
                view = tabs.currentWidget()
                view.setCurrentIndex(view.model().index(0, 0))
                self.assertTrue(ok.isEnabled())
                ok.click()
            request.selectWindow.assert_called_once()
            request.selectScreen.assert_called_once()
            desktop_voice.CallWindow.choose_source(w, request)
            w.picker.reject()
            self.assertEqual(request.cancel.call_count, 2)

        request.origin.return_value = QUrl("file:///")
        request.permissionType.return_value = (
            QWebEnginePermission.PermissionType.MediaAudioCapture
        )
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            desktop_voice.CallWindow.permission(w, request)
        request.deny.assert_called_once()
        request.grant.assert_not_called()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            desktop_voice.CallWindow.permission(w, request)
        request.grant.assert_called_once()
        request.permissionType.return_value = (
            QWebEnginePermission.PermissionType.MediaVideoCapture
        )
        desktop_voice.CallWindow.permission(w, request)
        self.assertEqual(request.deny.call_count, 2)
        w.deleteLater()

    @unittest.skipIf(desktop is None, "Install Qt WebEngine")
    def test_panel_access_and_revocation(self):
        host, guest = self.pair()
        library = desktop.Library(self.root / "server", self.root / "desktop")
        with patch.object(desktop, "Library", return_value=library):
            panel = test_tox.Panel(desktop=True, auto_network=False)
        ui, net = panel.desktop, panel.network
        net.worker = Mock(output=queue.SimpleQueue())
        net.state = guest.snapshot()
        try:
            with self.assertRaises(ValueError):
                ui.perform("voice", {"id": host.frames.id, "mid": tag()})
            with (
                patch.object(desktop_voice, "ice_servers", return_value=[]),
                patch.object(desktop_voice.CallWindow, "showNormal"),
            ):
                ui.perform("voice", {"id": host.frames.id, "mid": self.ref})
            call = ui.call
            self.assertTrue(ui.snapshot()["callOpen"])
            self.assertFalse(call.joined)
            call.bridge.join(False)
            self.assertFalse(call.joined)
            call.bridge.join(True)
            net.worker.submit.assert_called_with(
                "voiceJoin", call.token, host.frames.id, host.game, self.ref
            )
            call.bridge.status(True, True)
            self.assertTrue(ui.snapshot()["sharing"])
            net.state["events"] = []
            ui.sync()
            self.assertIsNone(ui.call)
            net.worker.submit.assert_called_with("voiceLeave", call.token)
        finally:
            net.worker = None
            panel.close()
            panel.deleteLater()

    @unittest.skipIf(desktop is None, "Install Qt WebEngine")
    def test_qt_loopback(self):
        clients = self.group(5)
        host = clients[0]
        windows = []

        def wait(ms):
            loop = QEventLoop()
            QTimer.singleShot(ms, loop.quit)
            loop.exec()

        def js(w, code):
            values = []
            w.page.runJavaScript(code, values.append)
            for _ in range(100):
                wait(10)
                if values:
                    return values[0]
            self.fail("Нет ответа WebEngine")

        def until(w, code, timeout=10):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if js(w, code):
                    return
                wait(60)
            details = [
                js(
                    win,
                    """
                JSON.stringify([...peers.values()].map(p => ({
                  receiving: !!p.rx, distributed: p.distributed,
                  direct: p.videoSender?.track?.readyState,
                  w: p.video.videoWidth, frames: p.video.webkitDecodedFrameCount,
                  visible: !p.video.hidden, connected: p.connected
                })))
            """,
                )
                for win in windows
                if not win.closed
            ]
            self.fail(f"{code} / {details}")

        panel = QWidget()
        timer = QTimer()
        timer.setInterval(30)

        def poll():
            for d in clients:
                d.tick()

        timer.timeout.connect(poll)
        try:
            for d in clients:
                net = SimpleNamespace(
                    state=d.snapshot(),
                    worker=SimpleNamespace(submit=d.command),
                    name=SimpleNamespace(text=lambda: "Tester"),
                )
                ui = SimpleNamespace(p=panel, net=net, notice=Mock())
                with patch.object(desktop_voice, "ice_servers", return_value=[]):
                    w = desktop_voice.CallWindow(
                        ui,
                        host.frames.id,
                        "" if d is host else d.snapshot()["events"][0]["id"],
                        self.card,
                        desktop.LocalPage,
                    )
                w.setAttribute(Qt.WA_DontShowOnScreen)
                w.page.setAudioMuted(True)
                w.show()
                windows.append(w)
                d.voice_output = w.receive
                until(w, "!!document.getElementById('contribute')?.onchange")
                self.assertTrue(js(w, "document.getElementById('join').disabled"))
                js(w, "document.getElementById('contribute').click()")
                js(w, "document.getElementById('join').click()")
            timer.start()
            a, b = windows[0], windows[-1]
            for w in windows:
                until(
                    w,
                    "peers.size === 4 && [...peers.values()].every(p => p.channel?.readyState === 'open')",
                    30,
                )
                self.assertIn(
                    "5", js(w, "document.getElementById('status').textContent")
                )
            self.assertTrue(js(a, "!mic && !screenTrack"))
            js(
                a,
                """
              const canvas = document.createElement('canvas');
              canvas.width = 640; canvas.height = 360;
              const pen = canvas.getContext('2d');
              const texture = pen.createImageData(640, 360);
              for (let i = 0; i < texture.data.length; i += 4) {
                texture.data[i] = Math.random()*255;
                texture.data[i+3] = 255;
              }
              pen.putImageData(texture, 0, 0);
              setInterval(() => {
                pen.fillStyle = 'hsl(' + Date.now()%360 + ',80%,60%)';
                pen.fillRect(0,0,300,150);
              }, 100);
              const ac = new AudioContext(), dest = ac.createMediaStreamDestination();
              const osc = ac.createOscillator();
              osc.connect(dest); osc.start(); ac.resume();
              publish('audio', dest.stream.getAudioTracks()[0]);
              publish('video', canvas.captureStream(10).getVideoTracks()[0]);
            """,
            )
            for w in windows[1:]:
                until(
                    w,
                    "peers.get(cfg.host).canvas.getContext('2d').getImageData(1,1,1,1).data[3] > 0 && peers.get(cfg.host).voice && relay.sent > 0 && relay.received > 0",
                )
            self.assertTrue(
                js(
                    a,
                    "[...peers.values()].every(p => p.distributed && !p.videoSender.track)",
                )
            )
            js(
                b,
                """
              let energy = 0;
              setInterval(() => peers.get(cfg.host)?.pc.getStats().then(stats =>
                stats.forEach(s => {if (s.type==='inbound-rtp' && s.kind==='audio')
                  energy = s.totalAudioEnergy;})), 100);
            """,
            )
            until(b, "energy > 0")
            js(b, "document.getElementById('sound').click()")
            self.assertTrue(js(b, "[...peers.values()][0].audio.muted"))
            # A relay leaves mid-stream. The others must continue distributing.
            windows[1].reject()
            until(b, "peers.size === 3")
            before = js(b, "relay.sent")
            until(b, f"relay.sent > {before} && !!peers.get(cfg.host).rx")
            # The last viewer gets the original video track directly.
            windows[2].reject()
            windows[3].reject()
            until(
                b,
                "peers.size === 1 && !peers.get(cfg.host).rx && !peers.get(cfg.host).video.hidden && peers.get(cfg.host).video.videoWidth > 0",
            )
            self.assertTrue(
                js(a, "[...peers.values()][0].videoSender.track === screenTrack")
            )
            frames = js(
                b,
                "peers.get(cfg.host).video.getVideoPlaybackQuality().totalVideoFrames",
            )
            until(
                b,
                f"peers.get(cfg.host).video.getVideoPlaybackQuality().totalVideoFrames > {frames}",
            )
            js(a, "publish('audio', null); publish('video', null)")
            until(
                b,
                "peers.get(cfg.host).video.hidden && !peers.get(cfg.host).voice",
            )
            a.reject()
            until(b, "peers.size === 0")
        finally:
            timer.stop()
            for w in windows:
                if not w.closed:
                    w.reject()
            wait(100)
            panel.deleteLater()


if __name__ == "__main__":
    unittest.main()
