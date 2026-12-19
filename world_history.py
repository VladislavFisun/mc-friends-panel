"""Read-only Google Drive catalogue, matched to published Git revisions."""

import json
import re
import subprocess
import threading
import time
import webbrowser
from datetime import datetime

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

import cloud_sync as sync
from symbols_ui import block, icon
from ui import box, label, row

CACHE = sync.DATA / "versions.json"


def stamp(raw, fmt="%d.%m.%Y  ·  %H:%M"):
    return datetime.fromisoformat(raw).astimezone().strftime(fmt)


class History:
    def __init__(self, cloud, area):
        self.cloud = cloud
        self.p = cloud.p
        self.loaded_at = 0
        self.loading = False
        self.sequence = 0
        self.rows = []
        self.at = ""
        self.retry = QTimer(self.p, singleShot=True)
        self.retry.timeout.connect(self.check_visible)
        head = row(area)
        label(head, "Версии мира", "title")
        self.count = label(head, "", "count")
        head.addStretch()
        self.updated = label(head, "", "meta")
        self.reload = self.p.btn(head, "Обновить", lambda: self.load(force=True), "copy")
        self.reload.setIcon(icon("refresh"))
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Версия", "Хост", "Сохранено", "Размер", "Статус", ""])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setIconSize(QSize(23, 23))
        self.table.setMinimumHeight(190)
        self.table.setVerticalScrollMode(QTableWidget.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)
        hdr = self.table.horizontalHeader()
        hdr.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        hdr.setSectionResizeMode(QHeaderView.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setMinimumSectionSize(40)
        for col, width in [(0, 132), (2, 173), (3, 99), (4, 136), (5, 47)]:
            hdr.resizeSection(col, width)
        area.addWidget(self.table, 1)
        self.info = label(area, "", "meta", wrap=True)
        self.info.hide()
        try:
            saved = json.loads(CACHE.read_text("utf8"))
            self.rows = saved["rows"]
            self.at = saved["at"]
            self.paint(cached=True)
        except (OSError, ValueError, TypeError, KeyError):
            self.rows = []
            self.at = ""
            self.paint()

    def paint(self, cached=False):
        scroll = self.table.verticalScrollBar().value()
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.rows))
        self.count.setText(str(len(self.rows)))
        self.updated.setText(
            ("Копия от " if cached else "Обновлено в ")
            + stamp(self.at, "%d.%m  %H:%M" if cached else "%H:%M")
            if self.at
            else ""
        )
        self.table.setVisible(bool(self.rows))
        grass, stone = block(), block(False)
        for i, item in enumerate(self.rows):
            current = item["current"]
            name = f"Мир №{item['number']}" if item["number"] else "Без номера"
            size = f"{item['size'] / 1048576:.1f}".replace(".", ",") + " МБ"
            for j, text in enumerate((name, item["host"], stamp(item["date"]), size)):
                cell = QTableWidgetItem(text)
                cell.setToolTip(item["name"])
                if j == 0:
                    cell.setIcon(grass if current else stone)
                if j > 0:
                    cell.setForeground(Qt.GlobalColor.lightGray)
                self.table.setItem(i, j, cell)
            chip = QWidget()
            line = box(chip, horizontal=True, gap=0)
            line.setContentsMargins(8, 0, 0, 0)
            status = (
                "Дубликат"
                if item["duplicate"]
                else "Была актуальна"
                if current and cached
                else "Актуальная"
                if current
                else "Архив"
                if item["number"]
                else "Вне истории"
            )
            badge = label(line, status, "current" if current and not cached else "past")
            badge.setFixedHeight(23)
            line.addStretch()
            self.table.setCellWidget(i, 4, chip)
            file_id = item["id"]
            if re.fullmatch("[a-zA-Z0-9_-]+", file_id):
                button = QPushButton(icon("external"), "")
                button.setObjectName("openFile")
                button.setCursor(Qt.PointingHandCursor)
                button.setAccessibleName(f"Открыть {name} на Google Диске")
                button.setToolTip("Открыть архив в Google Drive")
                button.clicked.connect(
                    lambda _, f=file_id: webbrowser.open(f"https://drive.google.com/file/d/{f}/view")
                )
                self.table.setCellWidget(i, 5, button)
        self.table.verticalScrollBar().setValue(scroll)

    def notice(self, text):
        self.info.setText(text)
        self.info.setVisible(bool(text))

    def check_visible(self):
        if self.p.stack.currentIndex() == 5:
            if self.p.busy or self.p.isMinimized():
                self.retry.start(15000)
            else:
                self.load(force=True)

    def begin(self):
        self.retry.stop()
        self.loading = True
        self.sequence += 1
        self.reload.limit("Идёт обновление списка версий.")
        self.cloud.update()
        self.updated.setText("Сверяем с Google Drive…")
        self.notice("Загружаем историю мира…" if not self.rows else "")
        return self.sequence

    def load(self, force=False):
        if self.loading or (not force and self.loaded_at and time.monotonic() - self.loaded_at < 30):
            return
        seq = self.begin()
        known = {r["name"]: {"number": r["number"], "host": r["host"]} for r in self.rows if r["number"]}

        def work():
            try:
                items = sync.Drive().versions()
                try:
                    # Keep the host's FETCH_HEAD isolated from background reads.
                    git = sync.Register(sync.DATA / "catalog")
                    rev, state = git.read()
                    publications = git.publications(rev)
                except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError):
                    state, publications = None, known
                result = (state, sync.version_rows(items, publications, (state or {}).get("snapshot")))
            except (
                OSError,
                RuntimeError,
                ValueError,
                KeyError,
                TypeError,
                subprocess.TimeoutExpired,
            ) as exc:
                result = exc
            self.p.events.put(("history", (seq, result)))

        threading.Thread(target=work, daemon=True).start()

    def invalidate(self):
        self.sequence += 1
        self.loading = False
        self.loaded_at = 0
        self.reload.limit()
        self.retry.stop()
        self.paint(cached=True)
        self.notice("")

    def done(self, seq, result):
        if seq != self.sequence:
            return
        self.loading = False
        self.reload.limit()
        self.cloud.update()
        self.retry.start(120000)
        if isinstance(result, Exception):
            self.loaded_at = 0
            self.paint(cached=True)
            self.notice("Не удалось обновить версии. " + str(result))
            if isinstance(result, (BlockingIOError, FileNotFoundError)):
                self.retry.start(30000)
            return
        state, self.rows = result
        self.loaded_at = time.monotonic()
        self.at = datetime.now().astimezone().isoformat()
        self.paint()
        if state is None:
            self.notice(
                "Архивы получены с Диска. GitHub недоступен, актуальную версию подтвердить не удалось."
            )
            return
        try:
            sync.write_json(CACHE, {"rows": self.rows, "at": self.at})
        except OSError:
            self.p.note("Не удалось сохранить локальный список версий.")
        if state.get("snapshot") and not any(item["current"] for item in self.rows):
            self.notice(
                f"Версия №{state['version']} не найдена на Диске или у архива есть дубликат. Обновите список."
            )
        elif not self.rows:
            self.notice("На Диске пока нет архивов. Первое сохранение появится после передачи мира.")
        else:
            self.notice("")
        self.cloud.accept_catalog(state)
