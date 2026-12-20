import ctypes
import json
import msvcrt
import os
import queue
import re
import sys
import threading
import time
import traceback
from datetime import datetime

import files
import mc_status

sys.path.insert(0, str(files.ROOT / "tools/qt"))
sys.path.insert(0, str(files.ROOT / "tools/qt-desktop"))
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QListWidgetItem, QMessageBox, QWidget

from lesson import Training
from ui import APP_ICON, APP_NAME, Interface

import mc_runtime
VERSION = mc_runtime.DEFAULT.label
LOCAL = "127.0.0.1:25565"
LOG_TIME = r"(?:\[\d{2}:\d{2}:\d{2}\] )?"
SERVER_INFO = LOG_TIME + r"\[Server thread/INFO\](?: \[[^\]]+\])?: "
DOMAIN = re.compile(
    LOG_TIME + r"(?:\[[^\]]+/INFO\] \[e4mc/[^\]]*\]|"
    r"\[(?:Server thread|Netty (?:NIO |Server )?IO #\d+|[^\]]*e4mc[^\]]*)/INFO\])"
    r": Domain assigned: ([a-z0-9.-]+\.e4mc\.link)\s*"
)


def worker(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


class Panel(QWidget, Interface, Training):
    def __init__(self, demo=False, *, shared=None, desktop=False, auto_network=True):
        super().__init__()
        self.desktop = None
        self.use_desktop = desktop and not demo
        self.demo = demo
        self.shared = shared
        self.cloud = None
        self.network = None
        self.world_saved = False
        self.flush_on_stop = False
        self.local_port = 25565
        self.step = 0
        self.example_name = "Alex"
        self.proc = None
        self.ready = self.running = self.stopping = self.closing = self.failed = False
        self.busy = self.host = ""
        self.public = True
        self.online = False if demo else files.settings().get("online-mode") == "true"
        self.names = []
        self.roster_error = ""
        self.results = ["", ""]
        self.pending = set()
        self.generation = 0
        self.events = queue.Queue()
        self.building = True
        self.setup()
        self.building = False
        self.poller = QTimer(self, interval=100)
        self.poller.timeout.connect(self.poll)
        if demo:
            self.lesson(0)
            QShortcut(QKeySequence("Esc"), self, activated=self.close)
        else:
            self.roster()
            self.reload_mods()
            self.reload_archives()
            self.navigate(0)
            self.note("Панель готова. После запуска здесь появятся сообщения сервера.")
            self.poller.start()
            QShortcut(QKeySequence("F1"), self, activated=self.learn)
        self.controls()
        if self.use_desktop:
            from desktop import Desktop
            self.desktop = Desktop(self, auto_network=auto_network)

    def learn(self):
        if self.desktop:
            self.desktop.manage(6)
            return
        self.tour = Panel(True)
        self.tour.setWindowModality(Qt.ApplicationModal)
        self.tour.setAttribute(Qt.WA_DeleteOnClose)
        self.tour.resize(
            self.width(), min(self.height() + 110, self.screen().availableGeometry().height() - 65)
        )
        self.tour.show()

    def folder(self, name):
        os.startfile(
            {
                "mods": files.MODS,
                "share": files.OUT,
                "backups": files.BACKUPS,
                "logs": files.SERVER / "logs",
            }[name]
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "nav_names"):
            self.adjust_sidebar()

    def navigate(self, i, *, refresh=True):
        self.tabs.button(i).setChecked(True)
        self.page_name.setText(self.page_names[i])
        self.stack.setCurrentIndex(i)
        self.stack.currentWidget().verticalScrollBar().setValue(0)
        if i == 1:
            self.roster()
        elif i == 2:
            self.reload_mods()
        elif i == 3:
            self.reload_archives()
        elif i == 5 and not self.busy and refresh:
            self.cloud.history.load()
        elif i == 6:
            self.guide.load()
        if self.network:
            self.network.navigation(i)
        self.reset_feedback()
        if self.demo:
            self.mark_goal()

    def feedback(self, text):
        if self.desktop:
            self.desktop.notice.emit(text)
        self.feedback_line.setText(text)
        self.feedback_line.setStyleSheet("color:#a1e6d3;font-size:14px")
        self.feedback_timer.start(5500)

    def reset_feedback(self):
        self.feedback_timer.stop()
        self.feedback_line.setStyleSheet("")
        if self.demo:
            self.feedback_line.setText(
                "Учебный режим   ·   Подсказка сверху ведёт по шагам. Esc возвращает к настоящему серверу."
            )
        elif self.busy:
            self.feedback_line.setText(self.busy)
        else:
            self.feedback_line.setText(
                "Наведите на серую кнопку, чтобы узнать причину.     ·     F1   Обучение"
            )

    def select_mode(self, i):
        self.public = i == 0
        self.controls()
        if self.demo:
            self.mark_goal()

    @property
    def in_cloud(self):
        return bool(self.cloud and self.cloud.live)

    @property
    def local_address(self):
        return "127.0.0.1:25566" if self.in_cloud else f"127.0.0.1:{self.local_port}"

    def controls(self, *_):
        if self.building:
            return
        live = self.running
        wait = (
            "Сервер сохраняет мир. Дождитесь остановки."
            if self.stopping
            else "Сервер загружается. Дождитесь запуска."
            if live and not self.ready
            else "Сначала запустите сервер на вкладке «Главная»."
            if not live
            else ""
        )
        if self.failed and not live:
            wait = "Запуск не удался. Проверьте ошибки на вкладке «Консоль»."
        mode = "Для друзей" if self.public else "Только на ПК"
        if self.in_cloud:
            mode = "Облако · " + mode
        state = (
            "Сохранение"
            if self.stopping
            else "Работает"
            if self.ready
            else "Запуск"
            if live
            else "Ошибка"
            if self.failed
            else "Выключен"
        )
        self.status.setText("●  " + state)
        self.status.setStyleSheet(
            "color:" + ("#8befbc" if self.ready else "#ffcf94" if live or self.failed else "#c1d1e2")
        )
        self.hero.setText(
            {
                "Сохранение": "Сохраняем мир…",
                "Работает": "Сервер работает",
                "Запуск": "Загружаем мир…",
                "Ошибка": "Сбой сервера",
                "Выключен": "Сервер выключен",
            }[state]
        )
        self.hero_sub.setText(
            "Откройте «Консоль» для подробностей."
            if self.failed
            else mode + "    /    " + (getattr(self, "players_text", "") or "Ожидаем ответ сервера")
            if live
            else "Выберите режим и запустите мир."
        )
        self.mode_title.setText("Режим запуска" if not live else mode)
        for b in self.modes.buttons():
            b.setVisible(not live)
        self.mode_hint.setText(
            "Не выключайте ПК, пока идёт сохранение."
            if self.stopping
            else "Перезапустите сервер, чтобы сменить режим. При остановке все игроки выйдут из мира."
            if live
            else "Друзья смогут войти через интернет. При каждом запуске вы получите новый адрес."
            if self.public
            else "Для проверки игры и модов на этом компьютере. Подключиться через интернет нельзя."
        )
        self.security.setText(
            "Проверка Microsoft выключена. Отправляйте адрес только друзьям. Любой, кто его знает, может взять ваш ник."
            if self.public and not self.online
            else "В игре откройте «Сетевая игра» → «Прямое подключение»."
        )
        self.start_btn.setVisible(not live)
        self.stop_btn.setVisible(live)
        self.start_btn.limit(self.busy or ("Сервер уже запущен." if live else ""))
        self.stop_btn.limit(wait if self.stopping or not live else "")
        self.stop_btn.setText(
            "Сохраняем мир…"
            if self.stopping
            else "Остановить и передать"
            if self.in_cloud
            else "Остановить и сохранить"
        )
        self.check_btn.limit(
            wait or ("Уже проверяем соединение. Дождитесь ответа." if self.pending else "")
        )
        remote = (
            "Выберите режим «Для друзей» перед запуском."
            if not self.public and not live
            else "Для внешнего адреса остановите сервер и запустите в режиме «Для друзей»."
            if not self.public
            else wait
            or ("Ждём адрес от e4mc. Если он не появился, проверьте консоль." if not self.host else "")
        )
        for i, (address, status, copy) in enumerate(self.address_lines):
            address.setText(
                self.local_address
                if not i
                else self.host
                if self.ready and self.host
                else "Только локальная игра"
                if not self.public
                else "Получаем адрес…"
                if live and not self.stopping
                else "Появится после запуска"
            )
            result = self.results[i] if self.ready else ""
            status.setText(result)
            status.setStyleSheet("color:" + ("#ffbd94" if "Нет ответа" in result else "#89daba"))
            copy.limit(remote if i else "")
        self.invite.limit(remote)
        self.net_hint.setText(
            (
                "Проверка связи и приглашение станут доступны после запуска."
                if self.public
                else "Можно скопировать локальный адрес. Приглашения доступны в режиме «Для друзей»."
            )
            if not live and not self.failed
            else wait
            or remote
            or (
                "Нет ответа. Повторите проверку и посмотрите журнал в «Консоли»."
                if "Нет ответа" in self.results
                else "В приглашении будут адрес, версия игры и инструкция. Добавьте ники на вкладке «Игроки»."
            )
        )
        self.auth.setText("Проверка Microsoft включена" if self.online else "Без проверки Microsoft")
        nick = self.nick.text().strip()
        choice = self.people.currentItem() if self.people.selectedItems() else None
        edit_block = self.roster_error or self.busy or (wait if live or self.online else "")
        need_nick = (
            "Введите ник в поле слева."
            if not nick
            else "Ник должен содержать 3–16 латинских букв, цифр или знаков _."
            if not re.fullmatch("[a-zA-Z0-9_]{3,16}", nick)
            else "Этот ник уже есть в списке."
            if nick.lower() in [n.lower() for n in self.names]
            else ""
        )
        self.add.limit(edit_block or need_nick)
        self.copy_nick.limit("Выберите ник в списке." if not choice else "")
        self.remove.limit(edit_block or self.copy_nick.reason)
        self.player_hint.setText(
            edit_block
            or (
                need_nick
                if nick and need_nick
                else "Выберите игрока в списке, чтобы скопировать ник или убрать доступ."
            )
        )
        self.player_count.setText(f"Допущено игроков: {len(self.names)}")
        count = len(self.selected())
        self.mod_count.setText(f"Выбрано: {count} из {self.jarlist.count()}")
        need_mods = (
            "Добавьте .jar в папку модов и нажмите «Обновить»."
            if not self.jarlist.count()
            else "Отметьте хотя бы один мод для игроков."
            if not count
            else ""
        )
        self.pack_btn.limit(self.busy or need_mods)
        if not self.demo:
            self.shader_btn.limit(self.busy)
            self.manager.controls()
        self.copy_jars.limit(need_mods)
        self.mod_hint.setText(
            "Клиент с шейдерами и программа обновления доступны в разделе «Для друзей»."
            if not self.jarlist.count()
            else self.pack_btn.reason
            or "Снимите отметки с серверных модов. Отправьте готовый ZIP друзьям для установки в профиль Forge."
        )
        self.backup_btn.limit(
            self.busy
            or (
                "Сначала остановите сервер на «Главной», чтобы мир не менялся во время копирования."
                if live
                else ""
            )
        )
        self.backup_hint.setText(
            self.backup_btn.reason
            or "Сохраните копию перед установкой модов. Самая новая копия вверху списка."
        )
        self.copy_backup.limit(
            "Выберите копию в списке." if not self.archive_list.selectedItems() else ""
        )
        console_wait = (
            wait
            if live or self.failed or self.demo
            else (
                self.busy
                or "Для команд запустите облачный мир выше или обычный сервер на вкладке «Главная»."
            )
        )
        self.send_btn.limit(
            console_wait
            or ("" if self.command.text().strip().lstrip("/") else "Введите команду, например list.")
        )
        self.cmd_hint.setText(
            console_wait
            or "Команда list покажет игроков в мире. Выделите текст, чтобы скопировать только нужные строки."
        )
        self.log_selection()
        if self.cloud:
            self.cloud.update()
        if self.network:
            self.network.controls()

    def copy(self, text, confirmation):
        if self.demo:
            return
        QApplication.clipboard().setText(text)
        self.feedback("✓   " + confirmation)

    def copy_address(self, i):
        self.copy(
            self.host if i else self.local_address,
            "Адрес для друзей скопирован."
            if i
            else "Локальный адрес скопирован. Он работает только на этом ПК.",
        )

    def copy_version(self):
        self.copy(mc_runtime.server(files.SERVER).label, "Версия игры скопирована.")

    def copy_invite(self):
        self.copy(
            f"{mc_runtime.server(files.SERVER).label}\nАдрес сервера: {self.host}\n"
            "Пришли мне свой ник для белого списка. В игре открой «Сетевая игра» → «Прямое подключение» и вставь адрес.\n"
            "После перезапуска адрес меняется. Не публикуй его.",
            "Приглашение скопировано. Отправьте его друзьям лично.",
        )

    def copy_mods(self):
        self.copy(mc_runtime.server(files.SERVER).label + "\n" + "\n".join(self.selected()), "Список отмеченных модов скопирован.")

    def copy_path(self):
        self.copy(self.archive_list.selectedItems()[0].data(Qt.UserRole), "Путь к архиву скопирован.")

    def log_selection(self):
        self.copy_log.setText(
            "Скопировать выделенное" if self.log.textCursor().hasSelection() else "Скопировать журнал"
        )
        self.copy_log.limit("В журнале пока нет сообщений." if self.log.document().isEmpty() else "")

    def copy_console(self):
        text = self.log.textCursor().selectedText().replace("\u2029", "\n") or self.log.toPlainText()
        self.copy(
            text,
            "Текст скопирован. Перед отправкой проверьте, нет ли в нём адреса сервера или личных данных.",
        )

    def selected(self):
        return [
            self.jarlist.item(i).text()
            for i in range(self.jarlist.count())
            if self.jarlist.item(i).checkState() == Qt.Checked
        ]

    def reload_mods(self):
        if not self.demo and self.manager.world != str(files.SERVER.resolve()):
            self.manager.load_selection()
            self.manager.status.hide()
        jars = (
            ["MoreTrees.jar", "ServerTools.jar"] if self.demo else [p.name for p in files.common_jars()]
        )
        self.jarlist.blockSignals(True)
        self.jarlist.clear()
        for name in jars:
            item = QListWidgetItem(name, self.jarlist)
            private = not self.demo and name in self.manager.private
            item.setCheckState(Qt.Unchecked if private else Qt.Checked)
        self.jarlist.blockSignals(False)
        self.empty_mods.setVisible(not jars)
        self.jarlist.setVisible(bool(jars))
        if not self.demo:
            self.manager.refresh()
        self.controls()

    def reload_archives(self):
        self.archive_list.blockSignals(True)
        self.archive_list.clear()
        if self.demo:
            self.archive_list.addItem(
                "Сегодня   ·   Учебная копия мира.zip"
                if self.step >= 7
                else "Вчера   ·   Учебная копия мира.zip"
            )
        else:
            for path in sorted(files.BACKUPS.glob("*.zip"), reverse=True):
                stat = path.stat()
                when = datetime.fromtimestamp(stat.st_mtime).strftime("%d.%m.%Y   %H:%M")
                it = QListWidgetItem(
                    f"{when}      {stat.st_size / 1048576:.1f} МБ      {path.name}", self.archive_list
                )
                it.setData(Qt.UserRole, str(path))
        self.archive_list.blockSignals(False)
        self.controls()

    def roster(self):
        if not self.demo:
            try:
                self.names = [
                    p["name"] for p in json.loads((files.SERVER / "whitelist.json").read_text("utf8"))
                ]
                self.roster_error = ""
            except (ValueError, KeyError, TypeError, OSError):
                self.roster_error = "Не удалось прочитать whitelist.json. Проверьте файл в папке server."
        selected = self.people.currentItem()
        old = selected.text() if selected else None
        self.people.blockSignals(True)
        self.people.clear()
        self.people.addItems(self.names)
        if old in self.names:
            self.people.setCurrentRow(self.names.index(old))
        self.people.blockSignals(False)
        self.controls()

    def whitelist(self, action):
        nick = self.nick.text().strip() if action == "add" else self.people.selectedItems()[0].text()
        if (
            action == "remove"
            and QMessageBox.question(
                self, "Белый список", f"Убрать {nick} из списка допущенных игроков?"
            )
            != QMessageBox.Yes
        ):
            return
        if self.online:
            self.send(f"whitelist {action} {nick}")
            self.feedback("Проверяем профиль. Результат появится в консоли.")
            QTimer.singleShot(1000, self.roster)
        else:
            try:
                files.offline_whitelist(nick, action == "add")
            except Exception as e:
                QMessageBox.warning(self, "Белый список", str(e))
                return
            self.send("whitelist reload")
            self.roster()
            self.feedback(
                f"{nick} добавлен в белый список." if action == "add" else f"{nick} удалён из списка."
            )
        self.send("whitelist list")
        self.nick.clear()

    def note(self, text):
        self.log.appendPlainText(text.rstrip())
        self.log_selection()

    def start(self):
        if self.running or self.busy or self.demo:
            return
        try:
            if self.network:
                self.network.before_start()
            props = files.settings()
            self.online = props.get("online-mode") == "true"
            self.local_port = 25566 if self.in_cloud else files.local_port(props)
            self.flush_on_stop = mc_runtime.game_number(mc_runtime.server(files.SERVER).game) >= (26,)
            self.proc = files.launch(self.public, port=self.local_port)
            self.world_saved = False
        except Exception as e:
            self.note(str(e))
            QMessageBox.warning(self, "Запуск не удался", str(e))
            return
        self.running = True
        self.failed = False
        self.host = self.players_text = ""
        self.controls()
        self.reset_feedback()
        worker(self.read_server, self.proc)

    def read_server(self, proc):
        for line in proc.stdout:
            self.events.put(("line", line))
        self.events.put(("exit", proc.wait()))

    def process_line(self, data):
        self.note(data)
        if self.desktop:
            self.desktop.client.line(data)
        if self.network:
            self.network.from_console(data)
        if re.fullmatch(SERVER_INFO + r"ThreadedAnvilChunkStorage: All dimensions are saved\s*", data):
            self.world_saved = True
        if self.stopping and self.flush_on_stop and re.fullmatch(
            SERVER_INFO + r"System chat: Saved the game\s*", data
        ):
            self.world_saved = True
        found = DOMAIN.fullmatch(data)
        if found and self.public and not self.stopping:
            self.host = found[1]
            if self.in_cloud:
                self.cloud.announced(self.host)
            if self.ready:
                self.check()
            self.controls()
        if re.match(SERVER_INFO + r"Done \(", data):
            if self.stopping:
                self.finish_stop()
                return
            self.ready = True
            self.send("whitelist list")
            self.check()
        if "whitelist" in data.lower():
            QTimer.singleShot(400, self.roster)
        if (" joined the game" in data or " left the game" in data) and self.ready:
            QTimer.singleShot(700, self.check)

    def poll(self):
        for _ in range(150):
            try:
                event, data = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "line":
                self.process_line(data)
            elif event == "cloud":
                self.cloud.done(*data)
            elif event == "history":
                self.cloud.history.done(*data)
            elif event == "cloud_info":
                self.cloud.message.setText(data)
                self.note(data)
            elif event == "exit":
                if self.network:
                    self.network.ended()
                self.proc = None
                self.failed = bool(data) or not (self.ready or self.stopping)
                self.running = self.stopping = self.ready = False
                self.host = ""
                self.results = ["", ""]
                self.pending.clear()
                self.note(f"Сервер завершил работу. Код {data}. Подробности в server/logs/latest.log.")
                if self.desktop:
                    self.desktop.stopped()
                if self.in_cloud:
                    self.cloud.switch(False)
                    if self.stack.currentIndex() != 4:
                        # The exit event must schedule publication before any status worker.
                        self.navigate(5, refresh=False)
                    if not self.failed and self.world_saved:
                        self.cloud.submit("publish")
                    else:
                        self.closing = False
                        self.cloud.error = "Сохранение не подтверждено. Публикация отменена. Обновите статус и проверьте локальный мир."
                        self.cloud.message.setText(self.cloud.error)
                    self.controls()
                    continue
                self.controls()
                if self.closing:
                    self.close()
                    return
            elif event == "ping":
                generation, i, ok, msg = data
                if generation != self.generation or not self.ready:
                    continue
                self.pending.discard(i)
                fields = msg.split("  •  ")
                self.results[i] = "Доступен  ·  " + fields[-1] if ok else "Нет ответа"
                if not i and self.desktop:
                    self.desktop.client.ping(ok)
                if not i and ok and len(fields) > 1:
                    self.players_text = fields[1]
                self.note(("Интернет  •  " if i else "На ПК  •  ") + msg)
                self.controls()
            elif event == "mods":
                self.manager.done(data)
            elif event == "job":
                self.busy = ""
                self.reload_archives()
                self.controls()
                self.reset_feedback()
                if isinstance(data, Exception):
                    QMessageBox.warning(self, "Не удалось записать архив", str(data))
                else:
                    self.note("Сохранено: " + str(data))
                    self.feedback("✓   Архив готов. " + data.name)
                    os.startfile(data.parent)

    def check(self):
        if not self.ready or self.demo:
            return
        self.generation += 1
        self.pending.clear()
        for i, host in enumerate(("127.0.0.1", self.host)):
            if host:
                self.results[i] = "Проверяем…"
                self.pending.add(i)
                worker(self.probe, self.generation, i, host, 25565 if i else self.local_port, files.SERVER)
        self.controls()

    def probe(self, generation, i, host, port, server):
        try:
            # Some releases log Done before the first status response is available.
            for attempt in range(3):
                try:
                    msg = mc_status.ping(host, port, server=server)
                    break
                except (ConnectionError, EOFError):
                    if i or attempt == 2:
                        raise
                    time.sleep(0.5 * (attempt + 1))
            self.events.put(("ping", (generation, i, True, msg)))
        except Exception as e:
            self.events.put(("ping", (generation, i, False, str(e))))

    def send(self, cmd):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.write(cmd + "\n")
                self.proc.stdin.flush()
            except OSError as e:
                self.note(str(e))

    def console(self):
        cmd = self.command.text().strip().lstrip("/")
        if not cmd or not self.ready or self.demo:
            return
        self.command.clear()
        match = re.fullmatch(r"(?:minecraft:)?whitelist\s+(add|remove)\s+(\S+)", cmd)
        if cmd.lower() == "stop":
            self.stop()
        elif match:
            self.navigate(1)
            if match[1] == "add":
                self.nick.setText(match[2])
                self.add.click()
            elif match[2] in self.names:
                self.people.setCurrentRow(self.names.index(match[2]))
                self.remove.click()
            else:
                self.feedback("Такого игрока нет в списке.")
        else:
            self.send(cmd)

    def stop(self):
        if not self.running or self.stopping or self.demo:
            return
        if self.network:
            self.network.hide_server()
        ready = self.ready
        self.stopping = True
        self.world_saved = False
        self.ready = False
        self.pending.clear()
        self.controls()
        if ready:
            self.finish_stop()
        else:
            # Some loaders ignore commands before Done. Bind the fallback to this process.
            proc = self.proc
            QTimer.singleShot(60000, lambda: self.stopping and self.proc is proc and self.send("stop"))

    def finish_stop(self):
        if self.flush_on_stop:
            self.send("save-all flush")
        self.send("stop")

    def closeEvent(self, event):
        if self.demo or (not self.busy and not self.running):
            if self.network:
                self.network.shutdown()
            event.accept()
            return
        event.ignore()
        if self.busy:
            self.feedback(self.busy)
        elif self.stopping:
            self.closing = True
        elif (
            QMessageBox.question(
                self, "Завершить игру?", "Остановить сервер, сохранить мир и закрыть панель?"
            )
            == QMessageBox.Yes
        ):
            self.closing = True
            self.stop()

    def job(self, fn, message):
        if self.busy or self.demo:
            return
        self.busy = message
        self.controls()
        self.reset_feedback()

        def work():
            try:
                result = fn()
            except Exception as e:
                result = e
            self.events.put(("job", result))

        worker(work)

    def export_shaders(self):
        jars = [files.MODS / name for name in self.selected()]
        self.job(lambda: files.shader_pack(jars), "Собираем профиль Forge с шейдерами…")

    def export(self):
        jars = [files.MODS / name for name in self.selected()]
        if jars:
            self.job(lambda: files.pack(jars), "Создаём ZIP для друзей. Дождитесь окончания записи.")

    def backup(self):
        if not self.running:
            self.job(files.backup, "Сохраняем мир. Запуск будет доступен после записи архива.")


def handle_exception(exc_type, value, tb):
    with (files.ROOT / "panel-errors.log").open("a", encoding="utf8") as log:
        traceback.print_exception(exc_type, value, tb, file=log)
    QMessageBox.critical(None, "Ошибка панели", str(value) + "\nПодробности в panel-errors.log.")


if __name__ == "__main__":
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FKAE.Minecraft.Panel")
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setWindowIcon(QIcon(APP_ICON))
    app.setStyle("Fusion")
    sys.excepthook = handle_exception
    lock = (files.ROOT / "panel.lock").open("a+b")
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        QMessageBox.information(None, APP_NAME, "Панель уже открыта. Найдите её на панели задач.")
    else:
        shared = None
        if "--shared" in sys.argv:
            import shared_world

            try:
                shared = shared_world.session(sys.argv[sys.argv.index("--shared")+1])
            except Exception as exc:
                QMessageBox.warning(None, APP_NAME, f"Не удалось открыть профиль общего мира. {exc}")
                sys.exit(1)
        modern = "--classic" not in sys.argv
        if modern:
            try:
                import desktop  # noqa: F401 - load the optional WebEngine bindings before constructing the UI
            except ImportError:
                QMessageBox.critical(None, APP_NAME, "Не найдены компоненты панели. Выполните python setup_poc.py --ui.")
                sys.exit(1)
        panel = Panel(shared=shared, desktop=modern)
        navigate = panel.desktop.manage if panel.desktop else panel.navigate
        if "--tox" in sys.argv:
            navigate(7)
        elif shared:
            navigate(5)
        elif "--cloud" in sys.argv:
            navigate(5 if modern else 4)
        elif "--versions" in sys.argv:
            navigate(5)
        elif "--help" in sys.argv:
            navigate(6)
        elif "--mods" in sys.argv:
            navigate(2)
        panel.show()
        if "--start" in sys.argv:
            QTimer.singleShot(300, panel.start)
        sys.exit(app.exec())
