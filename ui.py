from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

import files
from scenery import Banner
from symbols_ui import icon

APP_NAME = "F.K.A.E"
APP_ICON = str(files.ROOT / "assets/fkae.ico")

STYLE = """
QWidget {font:14px "Segoe UI";color:#e7e7ed;background:transparent;}
QWidget#root,QScrollArea {background:#121215;border:0}
QFrame#rail {background:#101012;border-right:1px solid #27272c}
QFrame#topbar {background:#141417;border-bottom:1px solid #2a2a2e}
QFrame#card {background:#19191d;border:1px solid #2b2b31;border-radius:10px}
QFrame#tour {background:#20202c;border:1px solid #494566;border-radius:8px}
QLabel#brand {font-size:18px;font-weight:700;letter-spacing:1px}
QLabel#hero {font-size:29px;font-weight:650;color:#fff;letter-spacing:-.7px}
QLabel#title {font-size:18px;font-weight:600;letter-spacing:-.3px}
QLabel#sub {font-size:14px;font-weight:600}
QLabel#muted {color:#b4b4c0}
QLabel#meta {font-size:13px;color:#a6a6b0}
QLabel#section {font-size:12px;color:#898994;font-weight:600;padding:0 10px}
QLabel#eyebrow {color:#c4beff;font-size:12px;font-weight:600;letter-spacing:1.4px}
QLabel#ok {color:#86dcb2;font-weight:550}
QLabel#warning {color:#e5ba86}
QLabel#value {font:14px "Consolas";color:#eeeeff}
QLabel#badge {font-size:13px;font-weight:500;color:#b8b8c2;padding:4px 8px}
QLabel#count {font-size:12px;color:#bcbccd;background:#28282e;border-radius:5px;padding:2px 6px}
QLabel#current {font-size:12px;font-weight:600;color:#97e9ba;background:#1b382e;border:1px solid #2c5140;border-radius:6px;padding:0 8px}
QLabel#past {font-size:13px;color:#94949f;padding:0 4px}
QPushButton {font-weight:550;background:#26262d;color:#e3e3ed;border:1px solid #393942;
             border-radius:6px;padding:6px 12px;min-height:18px;}
QPushButton:hover {background:#303037;border-color:#494951}
QPushButton:pressed {background:#1b1b20}
QPushButton#primary {background:#7065de;color:white;border:1px solid #9189ef}
QPushButton#primary:hover {background:#8175ee}
QPushButton#danger {background:#392229;color:#ffb5af;border-color:#603439}
QPushButton#danger:hover {background:#55313c}
QPushButton#quiet {background:transparent;border-color:transparent;color:#afafbd;padding:5px 8px}
QPushButton#quiet:hover,QPushButton#openFile:hover {background:#27272c;color:white}
QPushButton#openFile {padding:2px;margin:6px;background:transparent;border:none}
QPushButton#copy {background:#222228; color:#d5d5e0; padding:4px 10px;font-size:13px}
QPushButton#copy:hover {background:#303038}
QPushButton#tab,QPushButton#railLink {text-align:left;background:transparent;color:#b9b9c3;padding:8px 10px;border:1px solid transparent;font-size:14px;font-weight:450}
QPushButton#tab:hover,QPushButton#railLink:hover {color:#efeff6;background:#1e1e23}
QPushButton#tab:checked {color:#eeedff;background:#282733;border-color:#353444;font-weight:600}
QPushButton#mode {padding:8px;font-size:14px;background:#1c1c22;color:#b5b5c5;}
QPushButton#mode:checked {color:#dbd6ff;background:#2c2947;border:1px solid #7167bd;}
QPushButton#learn {background:#292641;color:#d9d5ff;}
QPushButton#learn:hover {background:#404173;}
QPushButton[blocked="true"], QPushButton#copy[blocked="true"], QPushButton#primary[blocked="true"], QPushButton#danger[blocked="true"] {background:#202025;color:#878792;border:1px solid #2c2c32;}
QPushButton[blocked="true"]:hover, QPushButton#copy[blocked="true"]:hover, QPushButton#primary[blocked="true"]:hover, QPushButton#danger[blocked="true"]:hover {border-color:#d6af87}
QPushButton:focus, QLineEdit:focus, QListWidget:focus, QPlainTextEdit:focus {border:1px solid #9a92f2}
QPushButton[guide="true"], QPushButton#primary[guide="true"], QLineEdit[guide="true"], QListWidget[guide="true"] {border:2px solid #f4cd73;}
QLineEdit, QListWidget, QPlainTextEdit {background:#121215;border-radius:6px;border:1px solid #363640;
            padding:6px 10px; selection-background-color:#494473; selection-color:white;}
QPlainTextEdit {font:14px "Consolas"; color:#c5c6da}
QListWidget::item {padding:7px 5px;border-radius:5px}
QListWidget::item:selected {background:#343052;color:#efefff}
QListWidget::item:hover {background:#27272f}
QTableWidget {border:1px solid #2f2f36;border-radius:8px;background:#17171b;outline:none}
QTableWidget::item {color:#dcdce7;padding:0 10px;border-bottom:1px solid #28282e;}
QTableWidget::item:hover {background:#202027;}
QHeaderView {background:#1c1c22;border:0}
QHeaderView::section {color:#9e9ea9;background:#1e1e24;border:0;border-bottom:1px solid #303036;font-size:13px;font-weight:500;padding:8px 10px;}
QToolTip {color:#ededf3;background:#24242b;border:1px solid #4f4f58;padding:7px;font:14px "Segoe UI";}
QScrollBar:vertical {background:#141417;width:9px;margin:0;}
QScrollBar::handle:vertical {background:#404048;min-height:24px;border-radius:4px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent}
"""


def box(parent=None, horizontal=False, pad=0, gap=10):
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(parent)
    layout.setContentsMargins(pad, pad, pad, pad)
    layout.setSpacing(gap)
    return layout


def row(layout, gap=10):
    r = box(horizontal=True, gap=gap)
    layout.addLayout(r)
    return r


def card(layout, stretch=0, kind="card", pad=20):
    frame = QFrame()
    frame.setObjectName(kind)
    layout.addWidget(frame, stretch)
    return box(frame, pad=pad, gap=12)


def label(layout, text="", kind="muted", stretch=0, wrap=False):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(kind)
    w.setWordWrap(wrap)
    if wrap:
        w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    layout.addWidget(w, stretch)
    return w


def refresh(w):
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


class Action(QPushButton):
    """Keep blocked actions focusable, so a click or keyboard focus explains the reason."""

    def __init__(self, owner, text, callback, kind=""):
        super().__init__(text)
        self.owner = owner
        self.setObjectName(kind)
        self.reason = ""
        self.callback = callback
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self.run)

    def limit(self, reason=""):
        self.reason = reason
        self.setAccessibleDescription(reason)
        self.setToolTip(reason)
        self.setCursor(Qt.WhatsThisCursor if reason else Qt.PointingHandCursor)
        if self.property("blocked") != bool(reason):
            self.setProperty("blocked", bool(reason))
            refresh(self)

    def explain(self):
        if self.reason:
            QToolTip.showText(self.mapToGlobal(self.rect().bottomLeft()), self.reason, self)

    def enterEvent(self, e):
        super().enterEvent(e)
        self.explain()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        if e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason):
            self.explain()

    def run(self):
        if self.reason:
            self.explain()
            self.owner.feedback(self.reason)
        elif self.owner.demo and self not in self.owner.lesson_controls:
            self.owner.practice(self)
        else:
            self.callback()


class Interface:
    def btn(self, layout, title, fn, kind="", stretch=0):
        b = Action(self, title, fn, kind)
        layout.addWidget(b, stretch)
        return b

    def setup(self):
        self.setObjectName("root")
        self.setWindowIcon(QIcon(APP_ICON))
        self.setWindowTitle(APP_NAME + ("  /  Обучение" if self.demo else ""))
        self.setMinimumSize(820, 540)
        screen = self.screen().availableGeometry()
        self.resize(min(1190, screen.width() - 48), min(865 if self.demo else 790, screen.height() - 64))
        self.setStyleSheet(STYLE)
        if self.use_desktop:
            self.screens = QStackedWidget(self)
            box(self, gap=0).addWidget(self.screens)
            self.management = QWidget()
            self.screens.addWidget(self.management)
        shell = box(self.management if self.use_desktop else self, horizontal=True, gap=0)
        self.rail = QFrame()
        self.rail.setObjectName("rail")
        self.rail.setFixedWidth(204)
        shell.addWidget(self.rail)
        tabs = box(self.rail, pad=12, gap=3)
        brand = row(tabs, 8)
        brand.setContentsMargins(6, 5, 0, 14)
        label(brand).setPixmap(self.windowIcon().pixmap(32, 32))
        self.brand = label(brand, APP_NAME, "brand", 1)
        self.sections = []
        self.page_names = []
        base = box(gap=0)
        shell.addLayout(base, 1)
        header = QFrame()
        header.setObjectName("topbar")
        base.addWidget(header)
        head = box(header, horizontal=True, gap=10)
        head.setContentsMargins(18, 9, 20, 9)
        if self.use_desktop:
            self.btn(head, "←  F.K.A.E", lambda: self.desktop.home(), "quiet")
        self.collapse = self.btn(head, "", self.toggle_side, "quiet")
        self.collapse.setIcon(icon("panel"))
        self.collapse.setToolTip("Свернуть или развернуть меню")
        label(head, "Сервер", "meta")
        label(head, "/", "meta")
        self.page_name = label(head, "", "sub", 1)
        self.status = label(head, "", "badge")
        self.links = []
        self.sidebar_preference = True
        self.nav_names = []
        self.tabs = QButtonGroup(self)
        pages = [
            ("Главная", self.home),
            ("Игроки", self.players),
            ("Моды", self.mods),
            ("Копии", self.backups),
            ("Консоль", self.console_page),
        ]
        if not self.demo:
            pages.append(("Облако", self.cloud_page))
            pages.append(("Справка", self.guide_page))
            pages.append(("Сеть Tox", self.network_page))
        self.page_names = [name for name, _ in pages]
        for i in (range(5) if self.demo else (0, 1, 2, 3, 4, 5, 7, 6)):
            name = self.page_names[i]
            if i in (0, 3):
                tabs.addSpacing(10)
                self.sections.append(
                    label(tabs, "Управление" if i == 0 else "Данные и сеансы", "section")
                )
                tabs.addSpacing(4)
            if i == 6:
                tabs.addStretch()
            key = ("home", "people", "cube", "archive", "term", "cloud", "book", "network")[i]
            b = QPushButton(icon(key), "  " + name)
            b.setObjectName("tab")
            b.setCursor(Qt.PointingHandCursor)
            b.setCheckable(True)
            b.setToolTip(name)
            b.setAccessibleName(name)
            tabs.addWidget(b)
            self.tabs.addButton(b, i)
            self.nav_names.append((b, name))
        self.tabs.idClicked.connect(self.navigate)
        if not self.demo:
            title = "Обучение   F1"
            link = self.btn(tabs, "  " + title, self.learn, "railLink")
            link.setIcon(icon("learn"))
            link.setToolTip(title)
            self.nav_names.append((link, title))
            tabs.addSpacing(8)
            self.version = self.btn(tabs, "  Forge  1.20.1", self.copy_version, "railLink")
            self.version.setIcon(icon("copy"))
            self.version.setToolTip("Скопировать версию Minecraft и Forge")
            self.version.setAccessibleName("Скопировать версию")
            self.nav_names.append((self.version, "Forge  1.20.1"))
        else:
            tabs.addStretch()
            label(head, "Учебный режим", "ok")
        self.adjust_sidebar()
        self.lesson_controls = []
        if self.demo:
            holder = box()
            holder.setContentsMargins(24, 12, 24, 0)
            base.addLayout(holder)
            guide = card(holder, kind="tour", pad=14)
            top = row(guide)
            self.progress = label(top, "", "sub", 1)
            self.lesson_controls = [
                self.btn(top, "Назад", lambda: self.lesson(self.step - 1), "quiet"),
                self.btn(top, "Пропустить", lambda: self.lesson(self.step + 1), "quiet"),
                self.btn(top, "Выйти из обучения", self.close, "learn"),
            ]
            self.prompt = label(guide, "", "", wrap=True)
        self.stack = QStackedWidget()
        base.addWidget(self.stack, 1)
        for _, create in pages:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.viewport().setAutoFillBackground(False)
            page = QWidget()
            scroll.setWidget(page)
            page.setAutoFillBackground(False)
            area = box(page, gap=16)
            area.setContentsMargins(24, 20, 24, 6)
            create(area)
            self.stack.addWidget(scroll)
        self.feedback_line = label(base, "", "meta")
        self.feedback_line.setContentsMargins(28, 8, 24, 13)
        self.feedback_line.setWordWrap(True)
        self.feedback_timer = QTimer(self, singleShot=True)
        self.feedback_timer.timeout.connect(self.reset_feedback)

    def toggle_side(self):
        self.sidebar_preference = not self.sidebar_preference
        self.adjust_sidebar()

    def adjust_sidebar(self):
        expand = self.sidebar_preference and self.width() >= 1010
        self.rail.setFixedWidth(204 if expand else 66)
        self.brand.setVisible(expand)
        for lbl in self.sections:
            lbl.setVisible(expand)
        for link, name in self.nav_names:
            link.setText("  " + name if expand else "")
            link.setIconSize(QSize(18, 18))
        self.collapse.setVisible(self.width() >= 1010)

    def guide_page(self, area):
        from guide import Guide

        self.guide = Guide(self, area)

    def network_page(self, area):
        from tox_tab import NetworkTab

        self.network = NetworkTab(self, area)

    def cloud_page(self, area):
        from cloud_tab import CloudTab

        self.cloud = CloudTab(self, area)

    def home(self, area):
        hero = Banner()
        area.addWidget(hero)
        art = box(hero, pad=25, gap=5)
        art.addStretch()
        label(art, "JAVA  1.20.1    /    FORGE  47.4.32", "eyebrow")
        self.hero = label(art, "", "hero")
        self.hero_sub = label(art, "", "muted")
        art.addStretch()
        group = row(area, 16)
        self.launch_card = card(group, 46)
        self.mode_title = label(self.launch_card, "Режим запуска", "title")
        modes = row(self.launch_card)
        self.modes = QButtonGroup(self)
        for i, caption in enumerate(("Для друзей", "Только на ПК")):
            b = QPushButton(caption)
            b.setCursor(Qt.PointingHandCursor)
            b.setCheckable(True)
            b.setObjectName("mode")
            self.modes.addButton(b, i)
            modes.addWidget(b, 1)
        self.modes.button(0).setChecked(True)
        self.modes.idClicked.connect(self.select_mode)
        self.mode_hint = label(self.launch_card, wrap=True)
        self.launch_card.addStretch(1)
        self.security = label(self.launch_card, kind="warning", wrap=True)
        self.start_btn = self.btn(self.launch_card, "Запустить сервер", self.start, "primary")
        self.start_btn.setIcon(icon("play", "#ffffff"))
        self.stop_btn = self.btn(self.launch_card, "Остановить и сохранить", self.stop, "danger")
        net = card(group, 54)
        top = row(net)
        label(top, "Подключение", "title", 1)
        self.check_btn = self.btn(top, "Проверить связь", self.check, "copy")
        self.address_lines = []
        for i, title in enumerate(("На этом ПК", "Для друзей")):
            status = row(net)
            label(status, title, "sub", 1)
            result = label(status, "", "meta")
            line = row(net)
            value = label(line, "", "value", 1, True)
            copy = self.btn(line, "Копировать", lambda i=i: self.copy_address(i), "copy")
            copy.setAccessibleName("Копировать адрес. " + title)
            self.address_lines.append((value, result, copy))
        net.addStretch(1)
        self.invite = self.btn(net, "Скопировать приглашение", self.copy_invite)
        self.net_hint = label(net, kind="meta", wrap=True)

    def players(self, area):
        cardbox = card(area, 1)
        top = row(cardbox)
        label(top, "Белый список", "title", 1)
        self.auth = label(top, "", "warning")
        label(
            cardbox,
            "Войти могут только игроки из списка. Введите ник точно как в игре, включая заглавные буквы.",
            wrap=True,
        )
        edit = row(cardbox)
        self.nick = QLineEdit(placeholderText="Ник Minecraft")
        self.nick.setMaxLength(32)
        edit.addWidget(self.nick, 1)
        self.add = self.btn(edit, "Добавить", lambda: self.whitelist("add"), "primary")
        self.nick.returnPressed.connect(self.add.click)
        self.people = QListWidget()
        self.people.setMinimumHeight(100)
        cardbox.addWidget(self.people, 1)
        bottom = row(cardbox)
        self.player_count = label(bottom, "", "sub", 1)
        self.copy_nick = self.btn(
            bottom,
            "Копировать ник",
            lambda: self.copy(self.people.currentItem().text(), "Ник скопирован"),
        )
        self.remove = self.btn(bottom, "Убрать из списка", lambda: self.whitelist("remove"), "danger")
        self.player_hint = label(cardbox, kind="meta", wrap=True)
        self.nick.textChanged.connect(self.controls)
        self.people.itemSelectionChanged.connect(self.controls)

    def mods(self, area):
        if not self.demo:
            from mod_manager import ModManager

            self.manager = ModManager(self, area)
            area = self.manager.server
        body = card(area, 1)
        head = row(body)
        label(head, "Моды Forge 1.20.1", "title", 1)
        self.btn(head, "Открыть папку модов", lambda: self.folder("mods"))
        self.btn(head, "Обновить", self.reload_mods, "quiet")
        label(
            body,
            "Отмеченные моды получат все игроки. Снимите отметку с серверных модов. e4mc всегда остаётся на сервере. Перед изменениями создайте копию мира.",
            wrap=True,
        )
        self.jarlist = QListWidget()
        self.jarlist.setMinimumHeight(100)
        body.addWidget(self.jarlist, 1)
        self.jarlist.itemChanged.connect(self.controls)
        if not self.demo:
            self.jarlist.itemChanged.connect(self.manager.save_choice)
        self.empty_mods = label(
            body,
            "Общих модов пока нет\n\nДобавьте файлы .jar в папку модов и нажмите «Обновить».\nМод e4mc нужен только серверу и в ZIP не попадёт.",
            "muted",
            1,
            True,
        )
        self.empty_mods.setStyleSheet("background:#0f1824;border-radius:8px;padding:18px")
        self.empty_mods.setAlignment(Qt.AlignCenter)
        footer = row(body)
        self.mod_count = label(footer, "", "sub", 1)
        self.copy_jars = self.btn(footer, "Копировать список", self.copy_mods, "copy")
        self.btn(footer, "Папка ZIP", lambda: self.folder("share"))
        self.pack_btn = self.btn(footer, "Собрать ZIP для друзей", self.export, "primary")
        self.mod_hint = label(body, kind="meta", wrap=True)

    def backups(self, area):
        body = card(area, 1)
        head = row(body)
        label(head, "Резервные копии", "title", 1)
        self.btn(head, "Открыть папку копий", lambda: self.folder("backups"))
        self.backup_btn = self.btn(head, "Создать копию", self.backup, "primary")
        self.backup_hint = label(body, wrap=True)
        self.archive_list = QListWidget()
        self.archive_list.setMinimumHeight(100)
        body.addWidget(self.archive_list, 1)
        self.archive_list.itemSelectionChanged.connect(self.controls)
        foot = row(body)
        label(
            foot,
            "Копия содержит мир, настройки, моды и белый список. Храните её у себя.",
            "meta",
            1,
            True,
        )
        self.copy_backup = self.btn(foot, "Копировать путь", self.copy_path, "copy")

    def console_page(self, area):
        if not self.demo:
            from cloud_tab import ConsoleCloudSteps

            self.cloud_steps = ConsoleCloudSteps(self, area)
        c = card(area, 1, pad=16)
        c.setSpacing(8)
        head = row(c)
        label(head, "Консоль сервера", "title", 1)
        self.copy_log = self.btn(head, "Скопировать журнал", self.copy_console, "copy")
        self.btn(head, "Папка журналов", lambda: self.folder("logs"), "quiet")
        self.log = QPlainTextEdit(readOnly=True, maximumBlockCount=1200)
        self.log.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.log.setMinimumHeight(74)
        self.log.selectionChanged.connect(self.log_selection)
        c.addWidget(self.log, 1)
        cmd = row(c)
        self.command = QLineEdit(placeholderText="Команда без /   ·   например, list")
        cmd.addWidget(self.command, 1)
        self.send_btn = self.btn(cmd, "Отправить", self.console, "primary")
        self.command.returnPressed.connect(self.send_btn.click)
        self.command.textChanged.connect(self.controls)
        self.cmd_hint = label(c, kind="meta", wrap=True)
