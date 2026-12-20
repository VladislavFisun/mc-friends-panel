"""No network, no accounts, no user world changes."""

import hashlib
import json
import tempfile
import time
import unittest
from collections import deque
from pathlib import Path
from unittest.mock import Mock, patch

import files
import invite_pack
import tox_groups
from panel import Panel, QApplication, Qt
from test_modsync import jar
from tox_access import GuestList
from tox_directory import Directory, checked_card
from tox_mod_files import file_stamp
from tox_social import Frames, Inbox, labels, profile, tag

app = QApplication.instance() or QApplication([])
CHAT = "ab" * 32
PEER = "cd" * 32


def sample(game=None):
    return {
        "id": game or tag(),
        "online": 3,
        "limit": 10,
        "version": "1.20.1",
        "title": "Islands",
        "pack": "Forge 47.4.32",
    }


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.node = Mock(name="node")
        self.node.name = b"Host"
        self.node.events = deque()
        self.node.groups.return_value = {0: CHAT}
        self.node.key.return_value = PEER
        self.node.savedata.return_value = b"synthetic"
        self.node.bytes.return_value = b"\x01" * 36 + b"\0\0"
        self.now = int(time.time())
        self.remote = "af" * 32

    def inbox(self):
        box = Inbox(self.root / "social.db", self.node)
        self.addCleanup(box.db.close)
        box.seen(self.remote, "Friend", self.now)
        return box

    def directory(self):
        d = Directory(self.node, self.root, [CHAT])
        self.addCleanup(d.close)
        return d

    def remote_frames(self):
        home = self.root / "guest"
        home.mkdir()
        return Frames(profile(home), "Вера")

    def connected_pair(self):
        host = self.directory()
        host.frames.name = "🦜" * 32
        home = self.root / "guest"
        home.mkdir()
        guest_node = Mock()
        guest_node.events = deque()
        guest_node.name = ("Я" * 32).encode()
        guest_node.groups.return_value = {0: CHAT}
        guest_node.key.return_value = PEER
        guest_node.savedata.return_value = b"guest"
        guest_node.bytes.return_value = b"\x02" * 36 + b"\0\0"
        guest = Directory(guest_node, home, [CHAT])
        self.addCleanup(guest.close)
        self.addCleanup(setattr, self.node.send_frame, "side_effect", None)
        self.addCleanup(setattr, guest_node.send_frame, "side_effect", None)

        def deliver(target, group, packet, peer):
            target.process(("packet", group, 1, peer is not None, packet))
            return True

        self.node.send_frame.side_effect = lambda *args: deliver(guest, *args)
        guest_node.send_frame.side_effect = lambda *args: deliver(host, *args)
        return host, guest


class Protocol(Base):
    def test_only_approved_guest_can_request_an_offered_jar(self):
        host = self.directory()
        guest = self.remote_frames()
        card = sample()
        host.publish(card, "demo.e4mc.link")
        host.process(("packet", 0, 4, False, guest.sign(CHAT, PEER, "hello", {})))
        ref = tag()
        request = {
            "id": ref, "kind": "join", "data": {"game": card["id"], "nick": "Guest"},
            "until": self.now + 120,
        }
        host.process(("packet", 0, 4, True, guest.sign(CHAT, PEER, "event", request, host.frames.id)))
        file = self.root / "shared.jar"
        file.write_bytes(b"fixture")
        digest = hashlib.sha512(b"fixture").hexdigest()
        with file.open("rb") as stream:
            host.mod_files.sources[digest] = file, file_stamp(stream)
        node = Mock(public="b" * 64, events=deque())
        host.mod_files.node = node
        token = tag()
        ask = {"ref": ref, "id": token, "digest": digest, "key": "a" * 64}

        def private(kind, payload):
            host.process(("packet", 0, 4, True, guest.sign(CHAT, PEER, kind, payload, host.frames.id)))

        private("jarAsk", ask)
        node.contact.assert_not_called()
        host.inbox.decide(guest.id, ref, True, card["id"], host.host)
        private("jarAsk", dict(ask, digest="f" * 128))
        node.contact.assert_not_called()
        private("jarAsk", ask)
        node.contact.assert_called_once_with(ask["key"])
        host.mod_files.tick(host.clock())
        node.offer.assert_not_called()
        private("jarReady", {"ref": ref, "id": token})
        host.mod_files.tick(host.clock())
        node.offer.assert_called_once()
        host.publish(None, "")
        self.assertFalse(host.mod_files.uploads)
        node.control.assert_called_once()

    def test_invited_guest_gets_mod_list_on_first_tick_after_approval(self):
        host, guest = self.connected_pair()
        host.broadcast("hello", {})
        guest.broadcast("hello", {})
        for local, remote in ((host, guest), (guest, host)):
            with local.inbox.db:
                local.inbox.contact(remote.frames.id, remote.inbox.address)

        mod = self.root / "physics.jar"
        mod.write_bytes(jar("physics", "1"))
        env = ["26.3", "Forge", "66.1.9", 25]
        card = dict(sample(),version=env[0])
        host.command("publishPack", card, "demo.e4mc.link", "invite", [mod], [], env)
        self.assertNotIn(host.frames.id, guest.snapshot()["servers"])
        host.command("invite", guest.frames.id, card["id"])
        host.tick()
        guest.command("request", host.frames.id, card["id"], "QAGuest")
        guest.tick()
        join = next(e for e in guest.snapshot()["events"] if e["kind"] == "join")
        self.assertNotIn("host", join)
        host.command("decide", guest.frames.id, join["id"], True)
        host.tick()

        token = tag()
        guest.command("packRequest", host.frames.id, join["id"], token)
        guest.tick()
        digest = hashlib.sha512(mod.read_bytes()).hexdigest()
        self.assertEqual(
            guest.snapshot()["packResult"],
            dict(id=token, mods=[[mod.name, digest, True]], env=env),
        )

    def test_guest_pack_requires_approval_and_downloads_multiple_private_pages(self):
        host, guest = self.connected_pair()
        rows = [
            [f"Мод-{i}.jar", hashlib.sha512(str(i).encode()).hexdigest(), i % 2 == 0]
            for i in range(12)
        ]
        pages = invite_pack.encode_pages(rows)
        self.assertGreater(len(pages), 1)
        env = ["1.21.1", "NeoForge", "21.1.172", 21]
        card = dict(sample(), version=env[0])
        host.publish(card, "demo.e4mc.link", pages=pages, runtime=env)
        guest.inbox.request(host.frames.id, card["id"], "Guest")
        guest.inbox.dispatch(self.now, guest.direct)
        ref = host.snapshot()["events"][0]["id"]
        token = tag()
        guest.direct(host.frames.id, "packAsk", dict(ref=ref, id=token, index=0))
        self.assertNotIn(
            "packPage", [json.loads(c.args[1])[0][6] for c in self.node.send_frame.call_args_list],
        )
        host.inbox.decide(guest.frames.id, ref, True, card["id"], host.host)
        host.inbox.dispatch(self.now, host.direct)
        guest.request_pack(host.frames.id, ref, token)
        for _ in pages:
            guest.pack_download["due"] = 0
            guest.poll_pack(guest.clock())
        self.assertEqual(
            guest.snapshot()["packResult"],
            dict(id=token, mods=rows, env=env),
        )
        self.assertTrue(all(
            c.args[2] == 1 for c in self.node.send_frame.call_args_list
            if json.loads(c.args[1])[0][6] == "packPage"
        ))
        host.publish(None, "")
        guest.request_pack(host.frames.id, ref, tag())
        self.assertIn("error", guest.snapshot()["packResult"])

    def test_signed_bundle_rejects_replaced_id_and_rollback(self):
        payload = json.loads(tox_groups.BUNDLE.read_bytes())
        self.assertEqual(len(tox_groups.verify(payload)), 3)
        with self.assertRaises(ValueError):
            tox_groups.verify(payload, payload["directory"]["version"] + 1)
        payload["directory"]["groups"][1] = CHAT
        with self.assertRaises(ValueError):
            tox_groups.verify(payload)

    def test_disconnected_and_hidden_hosts_emit_no_public_card(self):
        d = self.directory()
        d.visible = False
        d.tick()
        kinds = [
            json.loads(c.args[1])[0][6] for c in self.node.send_frame.call_args_list
        ]
        self.assertNotIn("card", kinds)
        self.assertNotIn("scan", kinds)
        d.publish(sample(), "demo.e4mc.link")
        raw = self.node.send_frame.call_args.args[1]
        self.assertLessEqual(len(raw), 1024)
        self.assertNotIn(b"demo.e4mc.link", raw)
        self.assertNotIn(b"address", raw)
        with self.assertRaises(ValueError):
            checked_card(dict(sample(), host="demo.e4mc.link"))

    def test_forgery_wrong_group_and_privacy(self):
        d = self.directory()
        f = self.remote_frames()
        card = sample()
        raw = f.sign(CHAT, PEER, "card", card)
        for packet in (
            raw.replace(b"Islands", b"SkyGrid"),
            f.sign("1" * 64, PEER, "card", card),
            f.sign(CHAT, "2" * 64, "card", card),
            b"bad",
        ):
            d.process(("packet", 0, 4, False, packet))
        self.assertFalse(d.snapshot()["servers"])
        private = f.sign(
            CHAT,
            PEER,
            "event",
            {"id": tag(), "kind": "friend", "data": {}, "until": self.now + 300},
            d.frames.id,
        )
        d.process(("packet", 0, 4, False, private))
        self.assertFalse(d.snapshot()["events"])
        d.process(("packet", 0, 4, True, private))
        self.assertEqual(len(d.snapshot()["events"]), 1)
        self.assertEqual(self.node.send_frame.call_args.args[2], 4)

    def test_withdrawal_old_card_and_invalid_route(self):
        d = self.directory()
        f = self.remote_frames()
        card = sample()
        raw = f.sign(CHAT, PEER, "card", card)
        d.packet(0, 7, False, raw)
        self.assertIn(f.id, d.snapshot()["servers"])
        d.packet(0, 7, False, f.sign(CHAT, PEER, "stop", {"id": card["id"]}))
        d.process(("packet", 0, 7, False, raw))
        self.assertFalse(d.snapshot()["servers"])
        self.node.key.return_value = "1" * 64
        self.assertFalse(d.direct(f.id, "event", {}))
        d.process(("exit", 0, 7))
        self.assertFalse(d.snapshot()["people"][f.id]["online"])

    def test_expiry_duplicate_hits_and_duplicate_names(self):
        d = self.directory()
        f = self.remote_frames()
        d.packet(0, 4, False, f.sign(CHAT, PEER, "card", sample()))
        d.clock = lambda: time.time() + 182
        d.tick()
        self.assertFalse(d.snapshot()["servers"])
        keys = {"a" * 64, "a" * 8 + "b" * 56}
        self.assertEqual(len(set(labels(keys).values())), 2)
        self.assertEqual(len(labels(keys)["a" * 64]), 12)

    def test_outbox_persists_retry_ack_and_block(self):
        b = self.inbox()
        b.request(self.remote)
        b.db.close()
        b = self.inbox()
        send = Mock(return_value=True)
        b.dispatch(self.now + 1, send)
        b.dispatch(self.now + 2, send)
        self.assertEqual(send.call_count, 1)
        payload = send.call_args.args[-1]
        b.dispatch(self.now + 12, send)
        self.assertEqual(send.call_args.args[-1], payload)
        b.ack(self.remote, {"id": payload["id"]}, self.now + 13)
        self.assertEqual(b.view(self.now)[1][0]["state"], "delivered")
        b.block(self.remote)
        self.assertFalse(b.view(self.now)[0])
        b.dispatch(self.now + 600, send)
        self.assertEqual(send.call_count, 2)

    def test_deduplicate_reject_and_expire_requests(self):
        b = self.inbox()
        body = {"id": tag(), "kind": "friend", "until": self.now + 60, "data": {}}
        for _ in range(2):
            self.assertEqual(
                b.receive(self.remote, body, self.now, ""), {"id": body["id"]}
            )
        self.assertEqual(len(b.view(self.now)[1]), 1)
        b.decide(self.remote, body["id"], False)
        self.assertEqual(b.view(self.now)[1][0]["state"], "denied")
        self.node.friend.assert_not_called()
        b.request(self.remote, tag(), "Vera")
        b.expire(self.now + 150)
        self.assertIn("expired", [r["state"] for r in b.view(self.now)[1]])

    def test_wrong_game_and_injection_do_not_trigger_requests(self):
        b = self.inbox()
        game = tag()
        obj = {
            "id": tag(),
            "kind": "join",
            "until": self.now + 60,
            "data": {"game": game, "nick": "Guest"},
        }
        with self.assertRaises(ValueError):
            b.receive(self.remote, obj, self.now, tag())
        obj["data"]["nick"] = "Bob\nop Bob"
        with self.assertRaises(ValueError):
            b.receive(self.remote, obj, self.now, game)
        self.assertFalse(b.view(self.now)[1])

    def test_crash_recovers_only_temporary_names(self):
        path = self.root / "whitelist.json"
        previous = files.offline_profile("Owner")
        path.write_text(json.dumps([previous]))
        self.assertFalse(GuestList(self.root).add("Owner"))
        self.assertTrue(GuestList(self.root).add("Boris"))
        (self.root / "ops.json").write_text(json.dumps([{"name": "Admin"}]))
        with self.assertRaises(ValueError):
            GuestList(self.root).add("admin")
        GuestList(self.root).clear()
        self.assertEqual(json.loads(path.read_bytes()), [previous])


class Tab(Base):
    def make_panel(self):
        p = Panel()
        p.setAttribute(Qt.WA_DontShowOnScreen, True)
        p.show()
        p.navigate(7)
        app.processEvents()
        self.addCleanup(p.hide)
        self.addCleanup(p.network.timer.stop)
        self.addCleanup(p.poller.stop)
        return p

    def test_navigation_search_filter_and_two_similar_names(self):
        with patch("tox_tab.Worker") as worker:
            p = self.make_panel()
            d = p.network
            worker.assert_not_called()
            self.assertTrue(d.publish.reason)
            for i, k in enumerate((PEER, CHAT)):
                d.state["people"][k] = {
                    "name": "Алексей",
                    "online": True,
                    "friend": bool(i),
                    "seen": self.now,
                }
                d.state["servers"][k] = sample()
            d.render()
            self.assertEqual(d.table.rowCount(), 2)
            d.only.click()
            self.assertEqual(d.table.rowCount(), 1)
            d.tabs.button(1).click()
            d.filter.setText("лЕКс")
            self.assertEqual(d.table.rowCount(), 2)
            self.assertNotEqual(d.table.item(0, 1).text(), d.table.item(1, 1).text())
            d.tabs.button(2).click()
            self.assertEqual(d.table.rowCount(), 1)
            p.resize(820, 540)
            app.processEvents()
            self.assertEqual(p.stack.currentWidget().horizontalScrollBar().maximum(), 0)

    def test_route_and_forge_confirmation_before_delivery(self):
        p = self.make_panel()
        d = p.network
        d.worker = Mock()
        p.running = p.ready = p.public = True
        p.online = False
        p.host = d.route = "probe.e4mc.link"
        p.results = ["OK", "Доступен"]
        p.players_text = "1/10"
        d.published = sample()
        d.state["people"][PEER] = {
            "name": "Guest",
            "seen": self.now,
            "online": True,
            "friend": False,
        }
        event = {
            "peer": PEER,
            "id": tag(),
            "nick": "Visitor",
            "game": d.published["id"],
            "state": "pending",
            "kind": "join",
            "sent": 0,
        }
        d.state["events"] = [event]
        d.select(3)
        d.table.selectRow(0)
        d.worker.submit.reset_mock()
        path = self.root / "whitelist.json"
        path.write_text("[]")
        from PySide6.QtWidgets import QMessageBox

        with (
            patch.object(files, "SERVER", self.root),
            patch.object(QMessageBox, "warning", return_value=QMessageBox.Yes),
            patch.object(p, "send") as send,
        ):
            d.primary.click()
            send.assert_called_with("whitelist reload")
            d.from_console("<Visitor> Reloaded the whitelist")
            d.worker.submit.assert_not_called()
            d.from_console(
                "[Server thread/INFO] [net.minecraft.server.MinecraftServer/]: Reloaded the whitelist"
            )
            d.worker.submit.assert_called_once_with("decide", PEER, event["id"], True)
            d.ended()
            self.assertEqual(json.loads(path.read_bytes()), [])
        d.worker = None
        p.running = p.ready = False
