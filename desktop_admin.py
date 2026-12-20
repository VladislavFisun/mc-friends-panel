"""Operations available in the embedded management pages."""

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog

import desktop_packs
import files
import mc_install
import mc_runtime as mc
import tl_profile
from tox_social import NICK, check, clean
from world_history import stamp


def click(button):
    check(not button.reason, button.reason)
    button.run()


def rows(widget):
    return [widget.item(i) for i in range(widget.count())]


def selected(widget, value):
    for i, item in enumerate(rows(widget)):
        if item.text() == value:
            widget.setCurrentRow(i)
            return item
    raise ValueError("Список изменился. Обновите страницу.")


class Management:
    def __init__(self, panel):
        self.p = panel
        self.index = None
        self.revision = 0
        self.world_mods = False
        self.pack_revision = 0

    def versions(self):
        return dict(
            path=str(Path(self.p.cloud.root.text()) / "versions"),
            launcher=self.p.cloud.exe,
            revision=self.revision,
        )

    def set_versions(self, path):
        c = self.p.cloud
        root = tl_profile.save(path, c.exe if c.exe and Path(c.exe).is_file() else "")
        c.root.setText(str(root))
        c.exe = tl_profile.settings()[1]
        self.revision += 1
        self.p.feedback("Папка versions сохранена.")
        c.update()

    def profiles(self):
        return desktop_packs.profiles(self.versions()["path"])

    def snapshot(self):
        if self.index is None:
            return None
        p = self.p
        data = {"index": self.index}
        if self.index == 1:
            data.update(names=p.names, error=p.roster_error)
        elif self.index == 2:
            data.update(worldMods=self.world_mods, packRevision=self.pack_revision)
            if not self.world_mods:
                return data
            m = p.manager
            data.update(
                tab=m.tabs.currentIndex(),
                release=m.release.text(),
                key=m.key.text(),
                report=m.status.text() if not m.status.isHidden() else "",
                server=[
                    {"name": item.text(), "shared": item.checkState() == Qt.Checked}
                    for item in rows(p.jarlist)
                ],
                locked=relay.name if (relay := mc_install.relay_file(files.SERVER)) else "",
                profile=str(m.path),
                legacySync=mc.server(files.SERVER) == mc.DEFAULT and not p.in_cloud,
            )
            if m.tabs.currentIndex() == 1:
                data.update(
                    profiles=self.profiles(),
                    local=[
                        {"label": it.text(), "personal": bool(it.data(Qt.UserRole))}
                        for it in rows(m.localmods)
                    ],
                    shaders=[m.shaders.itemText(i) for i in range(m.shaders.count())],
                    shader=m.shaders.currentIndex(),
                )
        elif self.index == 3:
            data.update(archives=[item.text() for item in rows(p.archive_list)])
        elif self.index == 4:
            data.update(log=p.log.toPlainText(), hint=p.cmd_hint.text())
        elif self.index == 5:
            c = p.cloud
            h = c.history
            runtime = getattr(c.session, "runtime", None) if c.shared else mc.DEFAULT
            data.update(
                runtimeLabel=runtime.label if runtime else "",
                legacyInstall=runtime == mc.DEFAULT,
                info=c.info.text(),
                detail=c.detail.text(),
                message=c.message.text(),
                error=c.error,
                host=c.name.text(),
                install=c.install_client.isChecked(),
                public=c.public.isChecked(),
                shared=c.shared,
                drive=not c.shared or c.session.profile["main"].startswith("drive:"),
                mine=c.mine,
                saved=c.saved,
                take=c.take.text(),
                hint=c.selection_hint.text(),
                history=h.info.text() if not h.info.isHidden() else "",
                loading=h.loading,
                verified=h.verified,
                version=h.selected["name"] if h.selected else "",
                rows=[
                    dict(
                        name=r["name"],
                        number=r["number"],
                        host=r["host"],
                        date=stamp(r["date"]),
                        size=round(r["size"] / 1048576, 1),
                        current=r["current"],
                        storage=r.get("storage"),
                        duplicate=r["duplicate"],
                        link=bool(re.fullmatch("[a-zA-Z0-9_-]+", r["id"])),
                    )
                    for r in h.rows
                ],
            )
        elif self.index == 6:
            data.update(articles=p.guide.articles)
        return data

    def perform(self, data):
        p = self.p
        action = data["action"]
        value = data.get("value")
        if action in ("versionsPick", "versionsSave", "launcherPick", "launcherOpen"):
            check(not p.busy, p.busy)
            if action == "versionsPick":
                path = QFileDialog.getExistingDirectory(
                    p, "Выберите versions или папку Minecraft", p.cloud.root.text()
                )
                if path:
                    self.set_versions(path)
            elif action == "versionsSave":
                self.set_versions(value)
            elif action == "launcherPick":
                click(p.cloud.pick)
            else:
                click(p.cloud.open)
            return
        check(
            self.index is not None and data["index"] == self.index,
            "Откройте раздел заново.",
        )
        if action == "folder":
            check(value in ("mods", "share", "backups", "logs"))
            p.folder(value)
        elif self.index == 1:
            check(
                isinstance(value, str) and re.fullmatch(NICK, value),
                "Ник должен содержать 3–16 латинских букв, цифр или знаков _.",
            )
            if action == "add":
                p.nick.setText(value)
                click(p.add)
            else:
                selected(p.people, value)
                click({"remove": p.remove, "copy": p.copy_nick}[action])
        elif self.index == 2:
            check(self.world_mods, "Откройте настройки установленного сервера.")
            self.mod_action(action, value, data)
        elif self.index == 3:
            if action == "backup":
                click(p.backup_btn)
            elif action == "copy":
                selected(p.archive_list, value)
                click(p.copy_backup)
        elif self.index == 4:
            if action == "console":
                check(
                    isinstance(value, str)
                    and value.isprintable()
                    and 0 < len(value) <= 1024
                )
                p.command.setText(value)
                click(p.send_btn)
            elif action == "copy":
                if value and value in p.log.toPlainText():
                    p.copy(value, "Текст скопирован.")
                else:
                    click(p.copy_log)
        elif self.index == 5:
            self.cloud_action(action, value, data)
        elif self.index == 6 and action == "open":
            p.guide.open_source()
        else:
            raise ValueError("Действие недоступно.")

    def mod_action(self, action, value, data):
        p = self.p
        m = p.manager
        if action == "tab":
            check(value in (0, 1, 2))
            m.tabs.setCurrentIndex(value)
        elif action == "choice":
            check(not p.busy, p.busy)
            item = selected(p.jarlist, value)
            item.setCheckState(Qt.Checked if data["checked"] else Qt.Unchecked)
        elif action == "profile":
            check(not p.busy, p.busy)
            check(value in self.profiles(), "Профиль не найден.")
            m.set_profile(Path(self.versions()["path"]) / value)
        elif action == "toggle":
            selected(m.localmods, value)
            click(m.toggle)
        elif action == "shader":
            check(type(value) is int and 0 <= value < m.shaders.count())
            m.shaders.setCurrentIndex(value)
            click(m.change)
        elif action == "openLocal":
            m.open_local()
        else:
            click(
                {
                    "import": m.add,
                    "inspect": m.check,
                    "publish": m.publish,
                    "choose": m.choose,
                    "sync": m.apply,
                    "personal": m.add_local,
                    "bundle": m.bundle,
                    "instruction": m.invite,
                    "link": m.list_btn,
                    "zip": p.pack_btn,
                    "modlist": p.copy_jars,
                    "mrpack": p.shader_btn,
                }[action]
            )

    def cloud_action(self, action, value, data):
        p = self.p
        c = p.cloud
        h = c.history
        if action == "drive":
            check(not c.shared or c.session.profile["main"].startswith("drive:"))
            c.open_drive()
            return
        if action in ("history", "archive"):
            i = next((i for i, r in enumerate(h.rows) if r["name"] == value), None)
            check(i is not None and not h.loading, "Обновите список версий.")
            if action == "archive":
                button = h.table.cellWidget(i, 5)
                check(button is not None, "Нет ссылки на архив.")
                button.click()
            else:
                check(not c.shared and not p.running and not p.busy)
                h.table.selectRow(i)
                h.choose()
            return
        if action == "take":
            check(not c.live and not c.mine and not p.running and not p.busy)
            if not c.shared:
                c.name.setText(clean(data["host"].strip(), 24))
            c.install_client.setChecked(bool(data["install"]))
            c.public.setChecked(bool(data["public"]))
            c.update()
        button = {
            "refresh": c.refresh,
            "take": c.take,
            "retry": c.retry,
            "cancel": c.cancel,
            "copy": c.address,
            "single": c.single,
            "publish": c.share_pack,
            "installer": c.export_world,
            "reset": c.reset,
            "reload": h.reload,
        }[action]
        check(not button.isHidden(), "Действие недоступно для этого мира.")
        click(button)
