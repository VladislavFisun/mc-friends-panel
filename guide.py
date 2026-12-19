"""Offline help, one article per Markdown level-two heading."""

import re
import subprocess

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QTextBlockFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QTextBrowser,
    QTextEdit,
)

import files
from symbols_ui import icon
from ui import box, card, label, row

SOURCE = files.ROOT / "GUIDE.md"


class Reader(QTextBrowser):
    def loadResource(self, kind, url: QUrl):
        # The guide is text-only. Markdown image references must not read local or remote files.
        return None


class Guide:
    def __init__(self, panel, area):
        self.panel = panel
        self.source = None
        self.articles = []
        self.address = ""
        head = row(area)
        label(head, "Справка", "hero", 1)
        self.search = QLineEdit(placeholderText="Поиск по справке")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Поиск по справке")
        self.search.setFixedWidth(275)
        head.addWidget(self.search)

        body = box(horizontal=True, gap=16)
        area.addLayout(body, 1)
        side = box(gap=8)
        body.addLayout(side)
        self.count = label(side, "СОДЕРЖАНИЕ", "eyebrow")
        self.menu = QListWidget()
        self.menu.setAccessibleName("Темы справки")
        self.menu.setFixedWidth(209)
        self.menu.setStyleSheet("""
            QListWidget {background:transparent; border:0; padding:0; outline:0;}
            QListWidget::item {padding:10px 8px; margin-bottom:2px;}
        """)
        side.addWidget(self.menu, 1)
        self.menu.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        source = panel.btn(side, "Открыть GUIDE.md", self.open_source, "quiet")
        source.setIcon(icon("external"))
        source.setToolTip("Открыть исходный Markdown в Блокноте")

        article = card(body, 1, pad=21)
        top = row(article)
        self.number = label(top, "", "eyebrow", 1)
        self.copy = panel.btn(top, "Копировать адрес", self.copy_address, "copy")
        self.copy.setIcon(icon("copy"))
        self.title = label(article, "", "title", wrap=True)
        self.reader = Reader()
        self.reader.setOpenLinks(False)
        self.reader.setOpenExternalLinks(False)
        self.reader.setAccessibleName("Текст справки")
        self.reader.setStyleSheet("""
            QTextBrowser {border:0; color:#d5d5df; font:15px "Segoe UI";
                          selection-background-color:#554e90; selection-color:white;}
        """)
        self.reader.document().setDocumentMargin(0)
        article.addWidget(self.reader, 1)
        foot = row(article)
        self.prev = panel.btn(foot, "←  Назад", lambda: self.step(-1), "quiet")
        foot.addStretch()
        self.next = panel.btn(foot, "Далее  →", lambda: self.step(1))
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.menu.setFocus)
        self.menu.currentRowChanged.connect(self.render)

    def open_source(self):
        try:
            if not SOURCE.is_file():
                raise FileNotFoundError
            subprocess.Popen(["notepad.exe", str(SOURCE)])
        except OSError:
            self.panel.feedback("Не удалось открыть GUIDE.md в Блокноте. Проверьте файл в папке панели.")

    def load(self):
        try:
            content = SOURCE.read_text("utf-8-sig")
        except (OSError, UnicodeError):
            content = ""
        if self.source == content:
            return
        self.source = content
        pieces = re.split(r"^##[ \t]+(.+)$", content, flags=re.MULTILINE)
        self.articles = list(zip(pieces[1::2], pieces[2::2], strict=True))
        self.filter()

    def filter(self):
        query = self.search.text().strip().casefold()
        self.menu.blockSignals(True)
        self.menu.clear()
        for index, (title, text) in enumerate(self.articles):
            if query in (title + "\n" + text).casefold():
                item = QListWidgetItem(title, self.menu)
                item.setData(Qt.UserRole, index)
                item.setToolTip(title)
        self.menu.blockSignals(False)
        self.count.setText(f"НАЙДЕНО  ·  {self.menu.count()}" if query else "СОДЕРЖАНИЕ")
        if self.menu.count():
            self.menu.setCurrentRow(0)
        else:
            self.render(-1)

    def step(self, offset):
        self.menu.setCurrentRow(self.menu.currentRow() + offset)

    def copy_address(self):
        self.panel.copy(self.address, "Локальный адрес скопирован.")

    def render(self, pos):
        self.prev.setVisible(pos > 0)
        self.next.setVisible(0 <= pos < self.menu.count() - 1)
        self.reader.setExtraSelections([])
        self.reader.verticalScrollBar().setValue(0)
        if pos < 0:
            self.copy.hide()
            self.number.setText("F.K.A.E")
            self.title.setText("Ничего не найдено" if self.articles else "Справка недоступна")
            self.reader.setPlainText(
                "Попробуйте другое слово или очистите поиск."
                if self.articles
                else "Проверьте файл GUIDE.md рядом с программой. Названия тем должны начинаться с ##."
            )
            return
        index = self.menu.item(pos).data(Qt.UserRole)
        title, text = self.articles[index]
        self.number.setText(f"ТЕМА  {index + 1:02}  /  {len(self.articles):02}")
        self.title.setText(title)
        self.address = next(iter(re.findall(r"127\.0\.0\.1:2556[56]\b", text)), "")
        self.copy.setVisible(bool(self.address))
        doc = self.reader.document()
        doc.setMarkdown(text.strip(), QTextDocument.MarkdownDialectGitHub | QTextDocument.MarkdownNoHTML)
        block = doc.begin()
        while block.isValid():
            fmt = block.blockFormat()
            fmt.setLineHeight(131, QTextBlockFormat.ProportionalHeight.value)
            fmt.setTopMargin(10 if fmt.headingLevel() else 0)
            fmt.setBottomMargin(8)
            QTextCursor(block).setBlockFormat(fmt)
            block = block.next()
        cursor = QTextCursor(doc)
        query = self.search.text().strip()
        hits = []
        while query:
            cursor = doc.find(query, cursor)
            if cursor.isNull():
                break
            hit = QTextEdit.ExtraSelection()
            hit.cursor = cursor
            hit.format.setBackground(QColor("#514780"))
            hit.format.setForeground(QColor("white"))
            hits.append(hit)
        self.reader.setExtraSelections(hits)
        if hits:
            first = QTextCursor(hits[0].cursor)
            first.clearSelection()
            self.reader.setTextCursor(first)
            self.reader.ensureCursorVisible()
        else:
            self.reader.moveCursor(QTextCursor.Start)
            self.reader.verticalScrollBar().setValue(0)
