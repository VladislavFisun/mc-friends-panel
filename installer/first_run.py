"""Graphical setup for game files. Runs under the bundled Windows interpreter."""

import os
import traceback

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QHBoxLayout, QLabel, QProgressBar,
    QPushButton, QVBoxLayout, QWidget,
)
from PySide6 import QtWebEngineWidgets  # Load before creating QApplication.

import files
import mc_install
import mc_runtime
import setup_poc

LOG = files.ROOT / "installation.log"
EULA = files.SERVER / "eula.txt"


def accepted():
    return EULA.is_file() and "eula=true" in EULA.read_text("utf8").splitlines()


def ready():
    return (
        accepted()
        and mc_install.java_version(files.JAVA) == 17
        and (files.SERVER / mc_install.launcher(mc_runtime.DEFAULT)).is_file()
        and all((files.SERVER / name).is_file() for name in (
            "server.properties", "user_jvm_args.txt", "whitelist.json",
        ))
        and (files.SERVER / ".fkae-ready").is_file()
    )


class PrepareGame(QThread):
    status = Signal(str)
    error = ""

    def run(self):
        try:
            with LOG.open("ab", buffering=0) as log:
                setup_poc.install(graphical=True, progress=self.status.emit, log=log)
            (files.SERVER / ".fkae-ready").write_text("1\n", encoding="ascii")
            if not ready():
                raise ValueError("Не все файлы сервера установлены.")
        except Exception as exc:
            traceback.print_exc()
            self.error = str(exc) or type(exc).__name__


class Wizard(QDialog):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.setWindowTitle("Первый запуск F.K.A.E")
        self.setFixedWidth(560)
        self.setStyleSheet("""
            QDialog, QWidget { background: #141c21; color: #eef4f3; font: 11pt 'Segoe UI'; }
            QLabel#title { font: bold 19pt 'Segoe UI'; }
            QLabel#muted { color: #c1ccce; }
            QPushButton { background: #29373d; border: 0; border-radius: 8px; padding: 10px 18px; }
            QPushButton:hover { background: #364950; }
            QPushButton#go { font-weight: bold; color: #102b23; background: #73e5b3; }
            QPushButton#go:hover { background: #93f4c9; }
            QPushButton:disabled, QPushButton#go:disabled { background: #2b373d; color: #92a1a5; }
            QProgressBar { background: #29373d; border: 0; border-radius: 4px; height: 8px; }
            QProgressBar::chunk { background: #73e5b3; border-radius: 4px; }
            QCheckBox { spacing: 9px; }
            QCheckBox::indicator { width: 18px; height: 18px; }
            QCheckBox::indicator:unchecked { border: 1px solid #a2b9bc; border-radius: 4px; background: #243237; }
            QCheckBox::indicator:unchecked:hover { border-color: #73e5b3; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        banner = QLabel()
        banner.setAlignment(Qt.AlignCenter)
        banner.setFixedSize(560, 136)
        art = QPixmap(str(files.ROOT / "design/assets/sunset.png"))
        banner.setPixmap(art.scaled(banner.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
        layout.addWidget(banner)
        body = QWidget()
        layout.addWidget(body)
        content = QVBoxLayout(body)
        content.setContentsMargins(28, 22, 28, 26)
        content.setSpacing(14)
        self.title = QLabel("Подготовим F.K.A.E к игре")
        self.title.setObjectName("title")
        content.addWidget(self.title)
        self.detail = QLabel(
            "Панель загрузит Java 17, сервер Minecraft 1.20.1, Forge и e4mc. "
            "Обычно это занимает несколько минут. Потребуется подключение к интернету."
        )
        self.detail.setObjectName("muted")
        self.detail.setWordWrap(True)
        content.addWidget(self.detail)
        self.link = QLabel('<a style="color:#73e5b3" href="https://www.minecraft.net/ru-ru/eula">'
                           'Прочитать лицензионное соглашение Minecraft</a>')
        self.link.setOpenExternalLinks(True)
        content.addWidget(self.link)
        self.agree = QCheckBox("Я принимаю условия EULA Minecraft")
        self.agree.setVisible(not accepted())
        content.addWidget(self.agree)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.hide()
        content.addWidget(self.bar)
        actions = QHBoxLayout()
        actions.addStretch()
        self.logs = QPushButton("Открыть журнал")
        self.logs.clicked.connect(lambda: os.startfile(LOG))
        self.logs.hide()
        actions.addWidget(self.logs)
        self.go = QPushButton("Установить и открыть")
        self.go.setObjectName("go")
        self.go.setEnabled(accepted())
        self.agree.toggled.connect(self.go.setEnabled)
        self.go.clicked.connect(self.start)
        actions.addWidget(self.go)
        content.addLayout(actions)

    def reject(self):
        if self.worker is None:
            super().reject()

    def start(self):
        if self.worker is not None or not (accepted() or self.agree.isChecked()):
            return
        if not accepted():
            files.SERVER.mkdir(parents=True, exist_ok=True)
            EULA.write_text("eula=true\n", encoding="ascii")
        self.go.hide()
        self.link.hide()
        self.logs.hide()
        self.agree.hide()
        self.bar.show()
        self.title.setText("Установка компонентов")
        self.detail.setText("Проверка файлов")
        self.worker = PrepareGame(self)
        self.worker.status.connect(self.detail.setText)
        self.worker.finished.connect(self.install_finished)
        self.worker.start()

    def install_finished(self):
        error = self.worker.error
        self.worker.deleteLater()
        self.worker = None
        if not error:
            self.accept()
            return
        self.bar.hide()
        self.title.setText("Установка прервалась")
        self.detail.setText(
            "Проверьте интернет и свободное место на диске. Уже загруженные файлы "
            "сохранятся. Подробности записаны в журнал."
        )
        self.logs.show()
        self.go.setText("Повторить")
        self.go.show()


def prepare():
    setup_poc.check_components()
    app = QApplication([])
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(files.ROOT / "assets/fkae.ico")))
    if not ready() and Wizard().exec() != QDialog.Accepted:
        return None
    return app
