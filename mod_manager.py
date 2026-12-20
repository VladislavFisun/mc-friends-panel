"""Mod ownership, publication and local profile controls in F.K.A.E."""

import os
import re
import shutil
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QTabWidget,
    QWidget,
)

import files
import modsync as ms
import publish_mods as pub
from symbols_ui import icon
from ui import box, card, label, row


def add_jar(folder, src, local=True):
    if local and ms.minecraft_open():
        raise ValueError("Закройте Minecraft.")
    import mc_runtime
    runtime = mc_runtime.detect(folder.parent) if local else mc_runtime.server(folder.parent)
    ms.metadata(src, runtime, "CLIENT" if local else "SERVER")
    ms.plain(folder).mkdir(exist_ok=True)
    dest = ms.plain(folder) / ms.filename(src.name)
    if dest.exists() or dest.with_name(dest.name + ".disabled").exists():
        raise ValueError("Файл уже есть. Сначала сохраните прежнюю версию отдельно.")
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        tmp = Path(temp) / "import.tmp"
        shutil.copyfile(src, tmp)
        tmp.rename(dest)
    return "Добавлен " + dest.name


def toggle_jar(f):
    if ms.minecraft_open():
        raise ValueError("Закройте Minecraft.")
    name = f.name[:-9] if f.name.lower().endswith(".disabled") else f.name + ".disabled"
    other = f.with_name(name)
    if other.exists():
        raise ValueError("Файл с таким именем уже есть. Сначала сохраните его отдельно.")
    ms.plain(f).rename(other)
    return "Изменения вступят в силу при следующем запуске Minecraft."


class ModManager:
    def __init__(self, p, area):
        self.p = p
        self.path = pub.profile()
        self.load_selection()
        area.setSpacing(12)
        top = row(area)
        label(top, "Менеджер модов", "hero", 1)
        self.release = label(top, "", "ok")
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane {border:0; margin-top:12px}
            QTabBar::tab {padding:8px 18px; color:#b8b8c5;border-bottom:2px solid #2b2b34;}
            QTabBar::tab:selected {border-bottom:2px solid #958bff;color:white;background:#22212d}
            QTabBar::tab:hover {color:#eeeeff}
            QComboBox {padding:6px; border:1px solid #464650; background:#212128; border-radius:5px}
            QComboBox QAbstractItemView {background:#232329;selection-background-color:#49406a}
        """)
        area.addWidget(self.tabs, 1)
        self.server = self.tab("Сервер")
        self.local = self.tab("Мой профиль")
        self.friends = self.tab("Для друзей")
        self.status = label(area, "", "muted", wrap=True)
        self.status.hide()

        head = row(self.server)
        self.add = p.btn(head, "Добавить .jar", lambda: self.import_mod(False))
        self.check = p.btn(head, "Проверить", self.check_mods)
        head.addStretch()
        self.publish = p.btn(head, "Опубликовать сборку", self.confirm, "primary")
        self.publish.setIcon(icon("cloud", "#ffffff"))

        own = card(self.local, 1, pad=15)
        pr = row(own)
        label(pr, "Профиль Forge", "title", 1)
        self.choose = p.btn(pr, "Выбрать папку", self.choose_profile, "copy")
        self.apply = p.btn(pr, "Обновить общие моды", self.sync, "primary")
        self.location = label(own, "", "meta", wrap=True)
        self.localmods = QListWidget()
        self.localmods.setMinimumHeight(90)
        own.addWidget(self.localmods, 1)
        opts = row(own)
        self.add_local = p.btn(opts, "Добавить личный мод", lambda: self.import_mod(True))
        p.btn(opts, "Папка mods", self.open_local, "quiet")
        opts.addStretch()
        self.toggle = p.btn(opts, "Вкл. / выкл.", self.toggle_mod)
        self.localmods.currentRowChanged.connect(self.controls)
        bar = row(own)
        label(bar, "Шейдеры", "sub")
        self.shaders = QComboBox()
        self.shaders.setMinimumContentsLength(12)
        bar.addWidget(self.shaders, 1)
        self.change = p.btn(bar, "Применить", self.set_shader)
        label(
            own,
            "Выбор шейдера и личные моды остаются на этом ПК. Закройте Minecraft перед изменениями.",
            "meta",
            wrap=True,
        )

        client = card(self.friends, pad=17)
        header = row(client)
        label(header, "Автообновление  ·  Windows", "title", 1)
        self.bundle = p.btn(header, "Показать ZIP", self.open_bundle, "primary")
        label(
            client,
            "Один раз передайте друзьям F.K.A.E-Sync.zip. Внутри — приложение FKAE-Sync.exe, начальный профиль .mrpack и инструкция.",
            wrap=True,
        )
        label(
            client,
            "Друг выбирает профиль игры, сверяет ключ и разрешает обновления. Проверка выполняется при открытии и каждые 5 минут, пока приложение работает.",
            "muted",
            wrap=True,
        )
        self.key = label(client, "", "ok", wrap=True)
        links = row(client)
        self.invite = p.btn(links, "Копировать инструкцию", self.copy_invite, "copy")
        self.list_btn = p.btn(links, "Копировать ссылку на список", self.copy_list, "copy")
        links.addStretch()
        graphics = card(self.friends, pad=17)
        title = row(graphics)
        label(title, "Разовая сборка с графикой", "title", 1)
        p.shader_btn = p.btn(title, "Собрать .mrpack", p.export_shaders)
        label(graphics, "Complementary Reimagined  ·  Unbound  ·  MakeUp Ultra Fast", "ok", wrap=True)
        label(
            graphics,
            "Для импорта в Modrinth App. Включает выбранные общие моды. Последующие обновления через FKAE-Sync сохранят настройки графики.",
            "muted",
            wrap=True,
        )
        self.friends.addStretch()
        self.tabs.currentChanged.connect(self.refresh)

    def tab(self, title):
        widget = QWidget()
        self.tabs.addTab(widget, title)
        return box(widget, gap=10)

    def load_selection(self):
        self.world = str(files.SERVER.resolve())
        prefs = pub.load(pub.PROFILE)
        if files.SERVER == files.ROOT / "server":
            self.private = set(prefs.get("private", []))
        else:
            self.private = set(prefs.get("worldPrivate", {}).get(self.world, []))

    def save_choice(self, item):
        if self.p.in_cloud:
            return
        if item.checkState() == Qt.Checked:
            self.private.discard(item.text())
        else:
            self.private.add(item.text())
        if files.SERVER == files.ROOT / "server":
            pub.preferences(private=sorted(self.private))
        else:
            saved = pub.load(pub.PROFILE).get("worldPrivate", {})
            pub.preferences(worldPrivate={**saved, self.world: sorted(self.private)})

    def refresh(self, *_):
        if self.p.building:
            return
        release = pub.load(pub.CURRENT).get("pack")
        self.release.setText(
            f"Сборка №{release['version']}  ·  Общих модов {len(release['mods'])}"
            if release
            else "Нет публикаций"
        )
        channel = pub.load(pub.CHANNEL)
        self.key.setText(
            "Ключ владельца   " + channel["key"][:16] if channel else "Ключ появится после публикации."
        )
        if self.tabs.currentIndex() == 1:
            self.location.setText(str(self.path))
            self.localmods.clear()
            managed = pub.load(self.path / ".fkae/installed.json").get("files", {})
            folder = self.path / "mods"
            for f in sorted(folder.glob("*")):
                if not f.name.lower().endswith((".jar", ".jar.disabled")):
                    continue
                kind = (
                    "Общий"
                    if f.name in managed
                    else "Выключен"
                    if f.name.endswith(".disabled")
                    else "Личный"
                )
                item = QListWidgetItem(kind + "    ·    " + f.name, self.localmods)
                if f.name not in managed:
                    item.setData(Qt.UserRole, f.name)
            self.shaders.clear()
            self.shaders.addItem("Выключены", "")
            for f in sorted((self.path / "shaderpacks").glob("*.zip")):
                self.shaders.addItem(f.stem, f.name)
            conf = self.path / "config/oculus.properties"
            if conf.is_file():
                values = dict(
                    s.split("=", 1)
                    for s in conf.read_text("utf8", errors="replace").splitlines()
                    if "=" in s
                )
                if values.get("enableShaders") == "true":
                    self.shaders.setCurrentIndex(self.shaders.findData(values.get("shaderPack", "")))
        self.controls()

    def controls(self, *_):
        p = self.p
        if p.building:
            return
        wait = p.busy or ("Остановите сервер перед изменением сборки." if p.running else "")
        self.publish.limit(
            wait
            or (
                "Сначала добавьте хотя бы один общий мод."
                if not p.selected() and not pub.load(pub.CURRENT).get("pack", {}).get("mods")
                else ""
            )
        )
        self.add.limit(wait)
        self.check.limit(p.busy)
        good = (self.path / "mods").is_dir()
        missing = p.busy or ("" if good else "Выберите папку профиля с подпапкой mods.")
        self.choose.limit(p.busy)
        self.add_local.limit(missing)
        self.apply.limit(missing or ("" if pub.CURRENT.is_file() else "Сначала опубликуйте сборку."))
        selected = self.localmods.currentItem()
        self.toggle.limit(
            missing
            or (
                ""
                if selected and selected.data(Qt.UserRole)
                else "Выберите личный мод. Общие моды меняет издатель."
            )
        )
        self.change.limit(
            missing
            or (
                ""
                if (self.path / "config/oculus.properties").is_file()
                else "Сначала установите и запустите профиль с Oculus."
            )
        )
        self.bundle.limit(
            ""
            if (files.OUT / "F.K.A.E-Sync.zip").is_file()
            else "На ПК издателя выполните python build_friend.py."
        )
        for b in (self.invite, self.list_btn):
            b.limit("" if pub.CHANNEL.is_file() else "Сначала опубликуйте сборку.")

    def report(self, text, error=False):
        self.status.setText(text)
        self.status.setStyleSheet("color:#ffc187" if error else "color:#9fe2bc")
        self.status.show()
        self.p.note(text)

    def task(self, message, fn):
        p = self.p
        if p.busy or p.demo:
            return
        p.busy = message
        self.status.hide()
        p.controls()
        p.reset_feedback()

        def work():
            try:
                result = fn()
            except Exception as exc:
                result = exc
            p.events.put(("mods", result))

        threading.Thread(target=work, daemon=True).start()

    def done(self, result):
        self.p.busy = ""
        self.p.reload_mods()
        self.p.reset_feedback()
        self.report(str(result), isinstance(result, Exception))

    def choose_profile(self):
        path = QFileDialog.getExistingDirectory(
            self.p, "Выберите профиль с папкой mods", str(self.path.parent)
        )
        if path:
            self.set_profile(Path(path))

    def set_profile(self, target):
        if not (target / "mods").is_dir() or target.resolve() in (
            files.ROOT / "server", pub.sync.DATA / "server", files.SERVER.resolve()
        ):
            self.report("Укажите профиль игры с подпапкой mods, отдельно от сервера.", True)
            return
        pub.preferences(profile=str(target))
        self.path = target
        self.refresh()

    def open_local(self):
        folder = self.path / "mods"
        if folder.is_dir():
            os.startfile(folder)
        else:
            self.report("Выберите профиль Forge.", True)

    def import_mod(self, local):
        name, _ = QFileDialog.getOpenFileName(self.p, "Добавить мод сервера", "", "Forge (*.jar)")
        if not name:
            return
        folder = (self.path / "mods") if local else files.MODS

        self.task("Проверяем файл…", lambda: add_jar(folder, Path(name), local))

    def toggle_mod(self):
        f = self.path / "mods" / self.localmods.currentItem().data(Qt.UserRole)

        self.task("Переключаем личный мод…", lambda: toggle_jar(f))

    def set_shader(self):
        path = self.path / "config/oculus.properties"
        name = self.shaders.currentData()

        def change():
            if ms.minecraft_open():
                raise ValueError("Закройте Minecraft.")
            if name is None:
                raise ValueError("Выберите шейдер из списка.")
            raw = ms.plain(path).read_bytes()
            lines = raw.splitlines(keepends=True)
            data = b"".join(s for s in lines if not re.match(rb"^(shaderPack|enableShaders)=", s))
            tmp = path.with_suffix(".fkae-tmp")
            with tmp.open("xb") as f:
                f.write(
                    data.rstrip(b"\r\n")
                    + b"\n"
                    + f"enableShaders={str(bool(name)).lower()}\nshaderPack={name}\n".encode()
                )
            tmp.replace(path)
            return "Шейдеры обновлены только в личном профиле."

        self.task("Сохраняем настройку…", change)

    def check_mods(self):
        server = sorted(files.MODS.glob("*.jar"))
        chosen = [files.MODS / name for name in self.p.selected()]

        def check():
            import mc_runtime
            runtime = mc_runtime.server(files.SERVER)
            ms.inspect_mods(server, "SERVER", runtime=runtime)
            ms.inspect_mods(chosen, "CLIENT", runtime=runtime)
            return f"Проверены объявления модов и обязательные зависимости. На сервере {len(server)}, у игроков {len(chosen)}. Перед игрой проверьте запуск."

        self.task("Читаем зависимости Forge…", check)

    def confirm(self):
        chosen = [files.MODS / name for name in self.p.selected()]
        count = len(chosen)
        text = (
            f"Опубликовать список для друзей? Общих модов — {count}.\n"
            + "\n".join(f.name for f in chosen[:8])
            + (f"\nЕщё {count - 8}" if count > 8 else "")
            + "\n\n"
            "В список попадут имена, версии и ссылки Modrinth. При обновлении устаревшие общие моды будут перемещены в резерв. Настройки и личные файлы сохранятся.\n\n"
            "Это сборка обычного сервера. Для облачного мира действует отдельная проверка модов."
        )
        if (
            QMessageBox.question(
                self.p,
                "Публикация сборки",
                text,
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            != QMessageBox.Yes
        ):
            return

        def publish():
            pack = pub.publish(chosen)
            return f"Опубликована сборка №{pack['version']}. Чтобы обновить свою игру, откройте «Мой профиль»."

        self.task("Подтверждаем версии на Modrinth и публикуем список…", publish)

    def sync(self):
        path = self.path

        def work():
            pack, (added, removed) = pub.sync_self(path)
            return f"Профиль обновлён до №{pack['version']}. Установлено {added}, в резерв перенесено {removed}."

        self.task("Обновляем общие моды…", work)

    def open_bundle(self):
        os.startfile(files.OUT)

    def copy_invite(self):
        key = pub.load(pub.CHANNEL)["key"][:16]
        self.p.copy(
            f"F.K.A.E · Forge 1.20.1. Распакуй F.K.A.E-Sync.zip, закрой Minecraft и запусти FKAE-Sync.exe. Выбери папку профиля с mods. Ключ владельца {key}. Оставь источник пустым и включи автопроверку.",
            "Инструкция скопирована.",
        )

    def copy_list(self):
        self.p.copy(
            "https://drive.google.com/open?id=" + pub.load(pub.CHANNEL)["file_id"],
            "Ссылка на подписанный список скопирована.",
        )
