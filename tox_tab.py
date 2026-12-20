"""Opt-in social panel. Connection and publication are distinct user choices."""

import json
import re
import time
from datetime import datetime
from html import escape

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
)

import files
import mc_runtime as mc
import publish_mods
import tox_groups
from tox_access import GuestList
from tox_directory import Worker
from tox_social import ADDRESS, NICK, clean, labels, normalized, tag
from ui import card, label, row

SECTIONS = ("Серверы", "Люди", "Друзья", "Заявки")
STATES = {
    "pending": "Ждёт ответа",
    "queue": "В очереди",
    "delivered": "Доставлено",
    "accepted": "Принято",
    "denied": "Отказ",
    "closed": "Игра закрыта",
    "expired": "Срок истёк",
}


def empty_view():
    return {
        "people": {},
        "servers": {},
        "events": [],
        "coverage": [],
        "network": False,
        "limited": False,
        "key": "",
        "game": "",
    }


def line(layout, hint, limit=48):
    edit = QLineEdit()
    edit.setPlaceholderText(hint)
    edit.setAccessibleName(hint)
    edit.setMaxLength(limit)
    edit.setMinimumWidth(60)
    layout.addWidget(edit, 1)
    return edit


class NetworkTab:
    def __init__(self, p, area):
        self.p = p
        self.worker = None
        self.state = empty_view()
        self.page = 0
        self.shown = False
        self.published = None
        self.audience = ""
        self.browsing = False
        self.automatic = False
        self.retry_seconds = 5
        self.retry = QTimer(p, singleShot=True)
        self.retry.timeout.connect(self.ensure_connected)
        self.waiting = None
        self.route = ""
        self.rows = []
        self.alert = ""
        self.next_ping = 0
        self.last_game = None
        self.last_pending = 0
        area.setSpacing(12)
        top = card(area, pad=15)
        head = row(top)
        label(head, "Сеть Tox", "title")
        self.status = label(head, "Отключено", "meta", 1)
        self.name = line(head, "Ваш ник", 32)
        try:
            self.name.setText(
                json.loads((tox_groups.HOME / "settings.json").read_bytes())["name"]
            )
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self.connect = p.btn(head, "Подключиться", self.toggle, "primary")
        self.hint = label(
            top,
            "После подключения участники групп увидят ваш ник. Прямое соединение может раскрыть IP. Сервер останется скрытым до публикации.",
            "meta",
            wrap=True,
        )
        nav = row(area, 6)
        self.tabs = QButtonGroup(p)
        for i, name in enumerate(SECTIONS):
            button = p.btn(nav, name, lambda i=i: self.select(i), "mode", 1)
            button.setCheckable(True)
            self.tabs.addButton(button, i)
        self.tabs.button(0).setChecked(True)
        directory = card(area, 1, pad=15)
        filters = row(directory)
        self.title = label(filters, "Открытые игры", "title")
        self.count = label(filters, "0", "count")
        self.filter = line(filters, "Сервер, ник хоста или сборка", 64)
        self.filter.textChanged.connect(self.render)
        self.only = p.btn(filters, "Только друзья", self.render, "mode")
        self.only.setCheckable(True)
        self.table = QTableWidget()
        self.table.setStyleSheet(
            "QTableWidget::item:selected {background:#353052;color:#efefff;}"
            "QTableWidget::item:selected:hover {background:#433e65;color:#ffffff;}"
        )
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.StrongFocus)
        self.table.setShowGrid(False)
        self.table.setMinimumHeight(155)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.horizontalHeader().setMinimumSectionSize(60)
        self.table.itemSelectionChanged.connect(self.selection)
        self.table.doubleClicked.connect(self.details)
        directory.addWidget(self.table, 1)
        self.empty = QLabel(self.table.viewport())
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.empty.setStyleSheet("color:#a6a6b0; padding: 18px;")
        self.description = label(directory, "", "meta", wrap=True)
        buttons = row(directory)
        self.key = p.btn(buttons, "Профиль", self.details, "quiet")
        self.block = p.btn(buttons, "Блокировать", self.block_person, "quiet")
        buttons.addStretch()
        self.deny = p.btn(buttons, "Отклонить", lambda: self.decide(False), "danger")
        self.primary = p.btn(buttons, "Запросить вход", self.action, "primary")
        self.publish_box = card(area, pad=15)
        tools = row(self.publish_box)
        label(tools, "Мой сервер", "sub")
        self.game_name = line(tools, "Название игры")
        self.pack = line(tools, "Сборка")
        self.pack.setText(mc.server(files.SERVER).label[:48])
        self.publish = p.btn(tools, "Опубликовать", self.toggle_server)
        self.server_hint = label(self.publish_box, "", "meta", wrap=True)
        self.timer = QTimer(p, interval=180)
        self.timer.timeout.connect(self.poll)
        self.render()

    def navigation(self, index):
        self.shown = index == 7
        self.watch()
        if self.shown:
            self.timer.start()
            self.render()
        elif not self.worker:
            self.timer.stop()

    def watch(self):
        if self.worker:
            self.worker.submit(
                "visible", self.browsing or (self.shown and self.page == 0)
            )

    def set_automatic(self, enabled):
        self.automatic = enabled
        self.retry.stop()
        self.retry_seconds = 5
        if enabled:
            self.ensure_connected()
        elif self.worker and not self.worker.stopping.is_set():
            self.toggle()

    def ensure_connected(self):
        if self.automatic and not self.worker and not self.p.closing:
            self.toggle()

    def toggle(self):
        if self.worker:
            self.hide_server()
            self.worker.stopping.set()
            self.connect.limit("Завершаем соединение…")
            return
        try:
            nickname = clean(self.name.text().strip())
            self.worker = Worker(nickname)
        except ValueError:
            self.p.feedback("Укажите ник длиной от 1 до 32 символов.")
            self.name.setFocus()
            return
        self.alert = ""
        self.worker.start()
        self.timer.start()
        self.watch()
        self.render()

    def shutdown(self):
        if self.p.desktop and self.p.desktop.call:
            self.p.desktop.call.reject()
        self.automatic = False
        self.retry.stop()
        if self.worker:
            self.worker.stopping.set()
            self.worker.join(timeout=3)

    def select(self, index):
        self.page = index
        self.tabs.button(index).setChecked(True)
        self.filter.clear()
        self.table.clearSelection()
        self.watch()
        self.render()

    def poll(self):
        if self.table.rowCount() == 0:
            self.empty.setGeometry(self.table.viewport().rect())
        if self.waiting and time.monotonic() >= self.waiting[-1]:
            self.abort_approval()
            self.p.feedback(
                "Сервер не подтвердил обновление списка. Адрес не отправлен."
            )
        while self.worker and not self.worker.output.empty():
            kind, data = self.worker.output.get_nowait()
            if kind == "closed":
                self.worker = None
                self.state = empty_view()
                self.route = ""
                self.published = None
                self.audience = ""
                self.abort_approval()
                self.connect.limit()
                if self.automatic and not self.p.closing:
                    self.retry.start(self.retry_seconds * 1000)
                    self.retry_seconds = min(self.retry_seconds * 2, 120)
                elif not self.shown:
                    self.timer.stop()
            elif kind == "voice":
                if self.p.desktop and self.p.desktop.call:
                    self.p.desktop.call.receive(*data)
                continue
            elif kind in ("error", "notice"):
                self.alert = data or "Не удалось подключиться к Tox."
                self.p.feedback(self.alert)
                if self.published and not self.state["game"]:
                    self.hide_server()
            elif kind == "view":
                self.state = data
                if data["network"] or data["coverage"]:
                    self.retry_seconds = 5
            self.render()
        if self.published and self.worker:
            p = self.p
            if (
                not p.ready
                or not p.running
                or p.stopping
                or not p.public
                or p.host != self.route
                or p.results[1] == "Нет ответа"
            ):
                self.hide_server()
                self.p.feedback("Сервер скрыт. Проверьте доступность адреса.")
            elif time.monotonic() > self.next_ping and not p.pending:
                self.next_ping = time.monotonic() + 80
                p.check()
            elif self.available():
                slots = self.slots()
                if slots and slots != self.last_game:
                    self.last_game = slots
                    self.published.update(online=slots[0], limit=slots[1])
                    self.worker.submit("publish", self.published.copy(), self.route)
        self.controls()

    def render(self, *_):
        prev = self.current()
        page = self.page
        data = self.state
        people = data["people"]
        tags = labels(people)
        self.name.setReadOnly(bool(self.worker))
        self.connect.setText("Отключиться" if self.worker else "Подключиться")
        self.status.setText(
            "В сети"
            if data["network"] or data["coverage"]
            else "Подключение…"
            if self.worker
            else "Отключено"
        )
        if self.alert:
            hint = self.alert
        elif not self.worker:
            hint = "Участники увидят ваш ник. Прямое соединение может раскрыть IP. Подключение не публикует ваш сервер."
        elif data["coverage"]:
            hint = (
                "Группы "
                + ", ".join(map(str, data["coverage"]))
                + " из 3   ·   В сети "
                + str(sum(p["online"] for p in people.values()))
            )
            if data["limited"]:
                hint += "   ·   Повышенная нагрузка, список может быть неполным"
        else:
            hint = "Ищем участников групп. Без связи с ними каталог недоступен. Резервные группы подключаются через 15 секунд."
        self.hint.setText(hint)
        pending = sum(e["state"] == "pending" and not e["sent"] for e in data["events"])
        self.tabs.button(3).setText("Заявки" + (f"  {pending}" if pending else ""))
        if pending > self.last_pending:
            self.p.feedback("Новая заявка в разделе «Сеть Tox → Заявки».")
        self.last_pending = pending
        self.title.setText(
            ("Открытые игры", "Поиск людей", "Мои друзья", "Заявки")[page]
        )
        self.filter.setPlaceholderText(
            (
                "Сервер, ник хоста или сборка",
                "Часть ника или метка",
                "Ник друга",
                "Ник или тип заявки",
            )[page]
        )
        self.only.setVisible(page == 0)
        self.publish_box.parentWidget().setVisible(page == 0)
        self.table.setAccessibleName(self.title.text())
        query = normalized(self.filter.text().strip())
        self.rows = []

        def add(k, values, event=None):
            if query in normalized(" ".join(values)):
                self.rows.append((k, values, event))

        def person(k):
            return people[k]["name"] + "  ·  " + tags[k]

        if page == 0:
            headers = ("Название", "Хост", "Версия и сборка", "Места")
            for k, card_data in sorted(
                data["servers"].items(), key=lambda i: normalized(i[1]["title"])
            ):
                if not self.only.isChecked() or people[k]["friend"]:
                    add(
                        k,
                        [
                            card_data["title"],
                            person(k),
                            card_data["version"] + "  ·  " + card_data["pack"],
                            f"{card_data['online']} / {card_data['limit']}",
                        ],
                    )
        elif page in (1, 2):
            headers = ("Ник", "Метка", "Статус", "Связь")
            for k, p in sorted(
                people.items(),
                key=lambda i: (not i[1]["online"], normalized(i[1]["name"]), i[0]),
            ):
                if page == 2 and not p["friend"]:
                    continue
                status = (
                    "В сети"
                    if p["online"]
                    else datetime.fromtimestamp(p["seen"]).strftime("%d.%m в %H:%M")
                )
                add(
                    k,
                    [p["name"], tags[k], status, "Друг" if p["friend"] else "Участник"],
                )
        else:
            headers = ("Профиль", "Заявка", "Направление", "Статус")
            for e in sorted(data["events"], key=lambda e: e["state"] != "pending"):
                if e["kind"] not in ("friend", "join"):
                    continue
                add(
                    e["peer"],
                    [
                        person(e["peer"]),
                        "Дружба" if e["kind"] == "friend" else "Вход · " + e["nick"],
                        "Исходящая" if e["sent"] else "Входящая",
                        STATES.get(e["state"], "Закрыта"),
                    ],
                    e,
                )
        self.count.setText(str(len(self.rows)))
        t = self.table
        t.blockSignals(True)
        t.clearSelection()
        t.setColumnCount(4)
        t.setHorizontalHeaderLabels(headers)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        t.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        t.setRowCount(len(self.rows))
        for i, (k, values, event) in enumerate(self.rows):
            for j, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setToolTip(escape(text))
                t.setItem(i, j, item)
            if (
                prev
                and k == prev[0]
                and (prev[2] or {}).get("id") == (event or {}).get("id")
            ):
                t.selectRow(i)
        t.blockSignals(False)
        self.empty.setVisible(not self.rows)
        self.empty.setGeometry(self.table.viewport().rect())
        self.empty.setText(
            "Введите ник и подключитесь к Tox"
            if not self.worker
            else "Совпадений нет"
            if query
            else (
                "Сейчас нет видимых серверов"
                if data["coverage"]
                else "Каталог пока недоступен",
                "Ищем игроков в группах Tox",
                "Найдите игрока в разделе «Люди»",
                "Заявок пока нет",
            )[page]
        )
        self.selection()
        self.controls()

    def current(self):
        if self.table.selectedItems():
            i = self.table.currentRow()
            if 0 <= i < len(self.rows):
                return self.rows[i]
        return None

    def selection(self):
        item = self.current()
        key, _, event = item or ("", None, None)
        self.key.limit("" if item else "Выберите строку.")
        self.block.limit(self.key.reason)
        self.description.setText(
            (
                "Сведения об игре указал хост. Адрес доступен только после одобрения.",
                "Поиск без учёта регистра. Показаны участники в сети и встреченные за последние 7 дней.",
                "Метка отличает профили с одинаковыми никами. Нажмите «Профиль», чтобы сверить ключ.",
                "Заявка на вход действует две минуты, на дружбу — семь дней.",
            )[self.page]
        )
        text = "Запросить вход"
        reason = self.key.reason
        incoming = event and event["state"] == "pending" and not event["sent"]
        self.deny.setVisible(bool(incoming))
        self.primary.setVisible(self.page != 2)
        if self.page == 1:
            text = "Добавить в друзья"
            if item and self.state["people"][key]["friend"]:
                reason = "Вы уже друзья."
        elif self.page == 3:
            text = (
                "Принять" if not event or not event.get("host") else "Скопировать адрес"
            )
            if event and not incoming and not event.get("host"):
                reason = "Для этой заявки действий нет."
        self.primary.setText(text)
        self.primary.limit(reason)

    def details(self, *_):
        item = self.current()
        if not item:
            return
        k = item[0]
        dialog = QMessageBox(self.p)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setWindowTitle("Профиль F.K.A.E")
        dialog.setText(self.state["people"][k]["name"] + "\n\n" + k)
        button = dialog.addButton("Скопировать ключ", QMessageBox.ActionRole)
        dialog.addButton(QMessageBox.Close)
        dialog.exec()
        if dialog.clickedButton() == button:
            self.p.copy(k, "Ключ профиля скопирован.")

    def block_person(self):
        item = self.current()
        if not item:
            return
        self.block_key(item[0])

    def block_key(self, k):
        if (
            QMessageBox.question(
                self.p,
                "Заблокировать профиль?",
                f"Скрыть профиль {k[:12]}, удалить дружбу и заявки на этом ПК?",
            )
            == QMessageBox.Yes
            and self.worker
        ):
            if self.waiting and self.waiting[0] == k:
                self.abort_approval()
            self.worker.submit("block", k)

    def action(self):
        item = self.current()
        if not item or not self.worker:
            return
        key, _, e = item
        self.alert = ""
        if self.page == 0:
            game = self.state["servers"][key]["id"]
            candidate = self.name.text().strip()
            nick, ok = QInputDialog.getText(
                self.p,
                "Запросить вход",
                "Ник в Minecraft, который увидит хост",
                text=candidate if re.fullmatch(NICK, candidate) else "",
            )
            if ok and self.worker:
                if not re.fullmatch(NICK, nick):
                    self.p.feedback(
                        "Ник Minecraft содержит 3–16 латинских букв, цифр или знаков _."
                    )
                    return
                self.worker.submit("request", key, game, nick)
                self.select(3)
        elif self.page == 1:
            self.worker.submit("request", key, "", "")
            self.select(3)
        elif e and e.get("host"):
            self.p.copy(e["host"], "Адрес игры скопирован.")
        elif e:
            self.decide(True)

    def slots(self):
        found = re.match(r"(\d+)/(\d+)", getattr(self.p, "players_text", ""))
        return tuple(map(int, found.groups())) if found else None

    def available(self):
        p = self.p
        return bool(
            p.running
            and p.public
            and p.ready
            and not p.stopping
            and not p.online
            and re.fullmatch(ADDRESS, p.host)
            and p.results[1].startswith("Доступен")
            and self.slots()
        )

    def controls(self):
        if self.published:
            self.publish.setText("Скрыть сервер")
            self.publish.limit()
            self.server_hint.setText(
                {
                    "public": "Виден всем в группах.",
                    "friends": "Виден друзьям.",
                    "invite": "Виден приглашённым.",
                }.get(self.audience, "")
                + " Адрес получат только одобренные игроки."
            )
        else:
            self.publish.setText("Опубликовать")
            reason = (
                "Подключитесь к Tox и запустите сервер в режиме «Для друзей»."
                if not self.worker or not self.state["key"]
                else "Временный допуск поддерживается только в режиме без проверки аккаунтов."
                if self.p.online
                else "Запустите сервер для друзей и проверьте доступность адреса e4mc."
                if not self.available()
                else ""
            )
            self.publish.limit(reason)
            self.server_hint.setText(
                reason
                or "Сервер скрыт. Укажите название и сборку для публичного каталога."
            )
        self.game_name.setReadOnly(bool(self.published))
        self.pack.setReadOnly(bool(self.published))

    def toggle_server(self, audience="public", *, replace=False):
        if self.published and not replace:
            self.hide_server()
            return
        if not self.worker or not self.available():
            return
        try:
            title = clean(self.game_name.text().strip(), 48)
            pack = clean(self.pack.text().strip(), 48)
            if re.search(
                r"https?://|\.e4mc\.link|drive\.google",
                title + " " + pack,
                re.IGNORECASE,
            ):
                raise ValueError("Уберите ссылки и адрес из названия или сборки.")
        except ValueError as exc:
            self.p.feedback(str(exc))
            return
        if (
            QMessageBox.warning(
                self.p,
                "Разрешить запросы на вход?",
                "Название и сборку увидят "
                + {
                    "public": "все участники групп, включая незнакомых",
                    "friends": "друзья в Tox",
                    "invite": "только приглашённые друзья",
                }[audience]
                + ". Ник Minecraft можно подменить. Игрок может переслать адрес другим людям. Подтверждайте вход только тем, кому доверяете.",
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            != QMessageBox.Yes
        ):
            return
        if not self.worker or not self.available():
            return
        from desktop_invite import choose_offer

        desktop = getattr(self.p, "desktop", None)
        client = None
        if desktop:
            profile = desktop.library.client_for(desktop.active)
            if profile:
                client = desktop.library.pack(profile)
        if client is None and mc.server(files.SERVER) == mc.DEFAULT:
            profile = publish_mods.profile()
            if (profile / "mods").is_dir():
                client = profile
        try:
            if client:
                try:
                    mc.server(files.SERVER).match(mc.detect(client, legacy=False))
                except (ValueError, OSError):
                    client = None
            offer = choose_offer(self.p, files.SERVER, client)
        except (OSError, ValueError) as exc:
            self.p.feedback(str(exc))
            return
        if offer is None or not self.worker or not self.available():
            return
        if self.published:
            self.hide_server()
        self.alert = ""
        self.route = self.p.host
        self.last_game = self.slots()
        self.next_ping = time.monotonic() + 80
        self.published = {
            "id": tag(),
            "title": title,
            "pack": pack,
            "online": self.last_game[0],
            "limit": self.last_game[1],
            "version": mc.server(files.SERVER).game,
        }
        self.audience = audience
        self.worker.submit("publishPack", self.published.copy(), self.route, audience, *offer, mc.server(files.SERVER).wire())
        self.controls()

    def hide_server(self):
        self.abort_approval()
        if self.worker and self.published:
            self.worker.submit("publish", None, "")
        self.route = ""
        self.published = None
        self.audience = ""
        self.controls()

    def before_start(self):
        GuestList(files.SERVER).clear()

    def ended(self):
        self.hide_server()
        try:
            GuestList(files.SERVER).clear()
            self.p.roster()
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.p.note("Проверьте временный допуск перед запуском. " + str(exc))

    def decide(self, yes):
        item = self.current()
        if not item or not self.worker:
            return
        key, _, event = item
        self.resolve_request(key, event, yes)

    def resolve_request(self, key, event, yes):
        if not self.worker:
            return
        if not event or event["state"] != "pending" or event["sent"]:
            return
        self.alert = ""
        if not yes or event["kind"] == "friend":
            if self.waiting and self.waiting[:2] == (key, event["id"]):
                self.abort_approval()
            self.worker.submit("decide", key, event["id"], yes)
            return
        if self.waiting:
            self.p.feedback("Сначала дождитесь подтверждения предыдущего допуска.")
            return
        nick = event["nick"]
        if not re.fullmatch(NICK, nick):
            return
        if (
            QMessageBox.warning(
                self.p,
                "Временный допуск",
                f"Разрешить {nick} вход до остановки сервера и отправить адрес профилю {key[:12]}? Игровой ник можно подменить.",
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            != QMessageBox.Yes
        ):
            return
        if (
            not self.worker
            or not self.available()
            or self.route != self.p.host
            or not self.published
            or self.published["id"] != event["game"]
            or self.waiting
        ):
            self.p.feedback("Сеанс или адрес больше не подтверждены.")
            return
        try:
            guests = GuestList(files.SERVER)
            added = guests.add(nick)
            self.waiting = (
                key,
                event["id"],
                nick if added else "",
                guests,
                time.monotonic() + 10,
            )
            self.p.send("whitelist reload")
            self.p.roster()
            self.p.feedback("Ждём подтверждения белого списка от сервера…")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.p.feedback(str(exc))

    def abort_approval(self):
        if not self.waiting:
            return
        _, _, nick, guests, _ = self.waiting
        self.waiting = None
        if nick:
            try:
                guests.clear(nick)
                self.p.send("whitelist reload")
                self.p.roster()
            except (OSError, ValueError, TypeError, KeyError) as exc:
                self.p.note("Проверьте допуск игрока. " + str(exc))

    def from_console(self, text):
        if not self.waiting or not re.fullmatch(
            r"(?:\[[^\]\r\n]+\]\s+)?\[Server thread/INFO\]"
            r"(?:\s+\[(?:minecraft/(?:MinecraftServer|DedicatedServer)|net\.minecraft\.server\.MinecraftServer/)\])?: Reloaded the whitelist\s*",
            text,
        ):
            return
        key, mid, _, _, deadline = self.waiting
        event = next(
            (
                e
                for e in self.state["events"]
                if e["peer"] == key and e["id"] == mid and e["state"] == "pending"
            ),
            None,
        )
        if (
            time.monotonic() >= deadline
            or not event
            or event["nick"] not in self.p.names
            or not self.worker
            or not self.available()
            or self.route != self.p.host
            or not self.published
            or self.published["id"] != event["game"]
        ):
            self.abort_approval()
            return
        self.waiting = None
        self.worker.submit("decide", key, mid, True)
        self.p.feedback("Допуск подтверждён. Отправляем адрес лично игроку.")
