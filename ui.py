from PySide6.QtCore import Qt, QTimer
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

from scenery import Banner, cube

STYLE = """
QWidget {font: 14px "Segoe UI"; color:#edf4fa; background:transparent;}
QWidget#root, QScrollArea {background:#0d141e; border:0}
QFrame#card {background:#15202e; border:1px solid #253345; border-radius:14px;}
QFrame#tour {background:#222841; border:1px solid #626399; border-radius:12px;}
QLabel#brand {font-size:21px;font-weight:700}
QLabel#hero {font-size:30px;font-weight:700}
QLabel#title {font-size:18px;font-weight:600}
QLabel#sub {font-size:15px;font-weight:600;}
QLabel#muted {color:#b4c3d5}
QLabel#meta {font-size:13px;color:#a6b8cf}
QLabel#eyebrow {color:#80e7bc; font-size:12px; font-weight:700; letter-spacing:1.6px}
QLabel#ok {color:#72e8b3; font-weight:600;}
QLabel#warning {color:#ffcf94}
QLabel#value {font: 15px "Consolas";color:#ecf5ff}
QLabel#badge {font-weight:600; color:#b8c8db; background:#1b2838; padding:6px 12px;border-radius:12px}
QPushButton {font-weight:600;background:#26384d;color:#eef6ff;border:2px solid transparent;
             border-radius:8px;padding:7px 13px;min-height:18px;}
QPushButton:hover {background:#354d65}
QPushButton:pressed {background:#1b2c3d}
QPushButton#primary {background:#6ce3af;color:#082c26}
QPushButton#primary:hover {background:#95f0c7}
QPushButton#danger {background:#492a36;color:#ffb5af}
QPushButton#danger:hover {background:#673441}
QPushButton#quiet {background:transparent;color:#a8cee9;padding:5px 8px}
QPushButton#quiet:hover {background:#243549}
QPushButton#copy {background:#21344a; color:#c8e5ff; padding:4px 10px;font-size:13px}
QPushButton#copy:hover {background:#33526c}
QPushButton#tab {background:transparent;color:#b1c0d3;padding:10px 19px;border-radius:0;font-size:15px}
QPushButton#tab:hover {color:#eef5ff;background:#172333}
QPushButton#tab:checked {color:#7ceaba;border-bottom:3px solid #6ce3af}
QPushButton#mode {padding:8px;font-size:14px;background:#1c2a3a;color:#c1d0df;}
QPushButton#mode:checked {color:#83edbf;background:#183731;border:1px solid #459e80;}
QPushButton#learn {background:#2c3457;color:#d9d5ff;}
QPushButton#learn:hover {background:#404973;}
QPushButton[blocked="true"], QPushButton#copy[blocked="true"], QPushButton#primary[blocked="true"], QPushButton#danger[blocked="true"] {background:#202c3b;color:#9badbe;}
QPushButton[blocked="true"]:hover, QPushButton#copy[blocked="true"]:hover, QPushButton#primary[blocked="true"]:hover, QPushButton#danger[blocked="true"]:hover {border-color:#d6af87}
QPushButton:focus, QLineEdit:focus, QListWidget:focus, QPlainTextEdit:focus {border:2px solid #94baef}
QPushButton[guide="true"], QLineEdit[guide="true"], QListWidget[guide="true"] {border:2px solid #f4cd73;}
QLineEdit, QListWidget, QPlainTextEdit {background:#0f1824;border-radius:8px;border:2px solid #263749;
            padding:7px 10px; selection-background-color:#255f54; selection-color:white;}
QPlainTextEdit {font:14px "Consolas"; color:#cbdbeb}
QListWidget::item {padding:7px 5px;border-radius:5px}
QListWidget::item:selected {background:#204b48;color:#e3fff5}
QListWidget::item:hover {background:#213448}
QToolTip {color:#fff3dc;background:#2c3546;border:1px solid #61748a;padding:7px;font:14px "Segoe UI";}
QScrollBar:vertical {background:#111b26;width:12px;margin:0;}
QScrollBar::handle:vertical {background:#3e536a;min-height:24px;border-radius:5px}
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
        self.setWindowIcon(cube())
        self.setWindowTitle("Обучение  /  Сервер друзей" if self.demo else "Minecraft  /  Сервер друзей")
        self.setMinimumSize(820, 540)
        screen = self.screen().availableGeometry()
        self.resize(min(1020, screen.width() - 48), min(810 if self.demo else 700, screen.height() - 64))
        self.setStyleSheet(STYLE)
        base = box(self, gap=0)
        head = row(base, 12)
        head.setContentsMargins(26, 18, 26, 12)
        label(head).setPixmap(self.windowIcon().pixmap(38, 38))
        label(head, "Сервер друзей", "brand")
        self.status = label(head, "", "badge")
        head.addStretch()
        if not self.demo:
            self.version = self.btn(head, "Скопировать версию", self.copy_version, "copy")
            self.version.setToolTip("Скопировать версию Minecraft и Forge")
            self.btn(head, "Обучение   F1", self.learn, "learn")
            self.btn(head, "Справка", self.help, "quiet")
        else:
            label(head, "ТРЕНИРОВКА   /   Мир и файлы не изменятся", "ok")
        tabs = row(base, 4)
        tabs.setContentsMargins(24, 0, 24, 0)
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
        for i, (name, _) in enumerate(pages):
            b = QPushButton(name)
            b.setObjectName("tab")
            b.setCursor(Qt.PointingHandCursor)
            b.setCheckable(True)
            tabs.addWidget(b)
            self.tabs.addButton(b, i)
        tabs.addStretch()
        self.tabs.idClicked.connect(self.navigate)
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
            area.setContentsMargins(24, 18, 24, 6)
            create(area)
            self.stack.addWidget(scroll)
        self.feedback_line = label(base, "", "meta")
        self.feedback_line.setContentsMargins(28, 8, 24, 13)
        self.feedback_line.setWordWrap(True)
        self.feedback_timer = QTimer(self, singleShot=True)
        self.feedback_timer.timeout.connect(self.reset_feedback)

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
            bottom, "Копировать ник", lambda: self.copy(self.people.currentItem().text(), "Ник скопирован")
        )
        self.remove = self.btn(bottom, "Убрать из списка", lambda: self.whitelist("remove"), "danger")
        self.player_hint = label(cardbox, kind="meta", wrap=True)
        self.nick.textChanged.connect(self.controls)
        self.people.itemSelectionChanged.connect(self.controls)

    def mods(self, area):
        body = card(area, 1)
        head = row(body)
        label(head, "Моды для Forge 1.20.1", "title", 1)
        self.btn(head, "Открыть папку модов", lambda: self.folder("mods"))
        self.btn(head, "Обновить", self.reload_mods, "quiet")
        label(
            body,
            "Перед изменениями остановите сервер и создайте копию мира. Поместите файлы .jar и их зависимости в папку модов, затем нажмите «Обновить».",
            wrap=True,
        )
        self.jarlist = QListWidget()
        self.jarlist.setMinimumHeight(100)
        body.addWidget(self.jarlist, 1)
        self.jarlist.itemChanged.connect(self.controls)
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
            foot, "Копия содержит мир, настройки, моды и белый список. Храните её у себя.", "meta", 1, True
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
