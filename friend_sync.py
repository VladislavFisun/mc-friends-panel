"""Portable Windows client. The release key and channel ID are pinned at build time."""

import json
import os
import queue
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import modsync as ms

ROOT = Path(__file__).parent
BUNDLED = getattr(sys, "frozen", False)
CHANNEL = json.loads(
    ((ROOT / "channel.json") if BUNDLED else ROOT / "cloud-local/packs/channel.json").read_text("utf8")
)
SETTINGS = Path(os.environ["LOCALAPPDATA"]) / "FKAE" / (CHANNEL["key"][:16] + ".json")
BG = "#121217"
FG = "#f1f0fc"
MUTED = "#b4b1c7"


def check(path, local):
    pack = ms.read_channel(CHANNEL, local)
    added, removed = ms.sync_profile(path, pack, CHANNEL["key"])
    return f"Версия №{pack['version']}  ·  Общих модов {len(pack['mods'])}", (
        f"Установлено {added}, перенесено в резерв {removed}."
        if added or removed
        else "Общие моды актуальны. Можно запускать игру."
    )


class Friend:
    def __init__(self, window, settings=SETTINGS):
        self.w = window
        self.settings = settings
        prefs = json.loads(settings.read_text("utf8")) if settings.exists() else {}
        window.title("F.K.A.E  /  Обновление модов")
        window.geometry("675x540")
        window.minsize(630, 530)
        window.configure(bg=BG)
        icon = ROOT / "assets/fkae.ico"
        if icon.is_file():
            window.iconbitmap(str(icon))
        window.protocol("WM_DELETE_WINDOW", self.close)
        body = tk.Frame(window, bg=BG)
        body.pack(fill="both", expand=True, padx=25, pady=20)

        def label(text, color=MUTED, size=10, bold=False, pady=2):
            w = tk.Label(
                body,
                text=text,
                fg=color,
                bg=BG,
                anchor="w",
                justify="left",
                wraplength=565,
                font=("Segoe UI", size, "bold" if bold else "normal"),
            )
            w.pack(fill="x", pady=pady)
            return w

        label("F.K.A.E     /     MINECRAFT JAVA 1.20.1     ·     FORGE 47.4.32", "#b0a7ff", 10, True)
        label("Общие моды", FG, 19, True)
        label("Обновляются только моды сборки. Личные файлы, настройки, миры и шейдеры сохраняются.")
        self.path = tk.StringVar(value=prefs.get("path", str(ms.detect_profile())))
        self.local = tk.StringVar(value=prefs.get("local", ""))
        self.automatic = tk.BooleanVar(value=prefs.get("auto", False))
        self.buttons = []

        def button(frame, title, command, primary=False):
            b = tk.Button(
                frame,
                text=title,
                command=command,
                bg="#6757cd" if primary else "#2b2a34",
                fg=FG,
                activebackground="#453e69",
                activeforeground=FG,
                relief="flat",
                cursor="hand2",
                font=("Segoe UI", 10, "bold"),
                padx=11,
                pady=5,
            )
            b.pack(side="right", padx=(8, 0))
            self.buttons.append(b)

        for title, var, pick in [
            ("Профиль игры с папкой mods", self.path, self.pick),
            ("Источник обновлений", self.local, self.file),
        ]:
            label(title, FG, 10, True, (10, 3))
            row = tk.Frame(body, bg=BG)
            row.pack(fill="x")
            button(row, "Выбрать", pick)
            if var == self.local:
                button(row, "По ссылке", lambda: self.local.set(""))
            field = tk.Entry(
                row,
                textvariable=var,
                state="readonly",
                readonlybackground="#22222b",
                fg=FG,
                font=("Segoe UI", 10),
                relief="flat",
            )
            field.pack(side="left", fill="x", expand=True, ipady=8)
        label(
            "Закрытый доступ — выберите fkae.json в Google Диске на ПК. Пустое поле — проверка по ссылке владельца.",
            size=9,
        )
        self.auto = tk.Checkbutton(
            body,
            variable=self.automatic,
            text="Проверять при открытии и каждые 5 минут, пока окно открыто",
            bg=BG,
            fg=FG,
            activebackground=BG,
            activeforeground=FG,
            selectcolor="#7564d8",
            font=("Segoe UI", 10),
            command=self.set_auto,
        )
        self.auto.pack(anchor="w", pady=8)
        self.status = label("Готово к проверке", "#91e2ba", 11, True)
        self.detail = label(
            "Закройте Minecraft перед обновлением. При первом запуске подтвердите доверие владельцу сборки."
        )
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", side="bottom", pady=6)
        button(row, "Обновить сейчас", self.start, True)
        button(row, "Открыть mods", self.open_mods)
        self.busy = False
        self.trusted = prefs.get("trusted")
        self.results = queue.Queue()
        self.timer = None
        self.w.after(120, self.poll)
        if self.automatic.get() and self.trusted == self.selection():
            self.w.after(350, self.start)

    def selection(self):
        return [self.path.get(), self.local.get()]

    def pick(self):
        path = filedialog.askdirectory(title="Укажите профиль Forge с папкой mods")
        if path:
            self.path.set(path)

    def file(self):
        path = filedialog.askopenfilename(
            title="Выберите общий fkae.json", filetypes=[("Список обновлений", "*.json")]
        )
        if path:
            self.local.set(path)

    def open_mods(self):
        path = Path(self.path.get()) / "mods"
        if path.is_dir():
            os.startfile(path)
        else:
            messagebox.showinfo("Профиль Forge", "Сначала выберите папку профиля с установленным Forge.")

    def save(self):
        ms.atomic(
            self.settings,
            {
                "path": self.path.get(),
                "local": self.local.get(),
                "auto": self.automatic.get(),
                "trusted": self.trusted,
            },
        )

    def set_auto(self):
        if self.automatic.get():
            self.start()
        else:
            self.save()

    def tick(self):
        if self.automatic.get() and self.selection() == self.trusted:
            self.start()

    def start(self):
        if self.busy:
            return
        path, local = self.selection()
        if not (Path(path) / "mods").is_dir():
            self.automatic.set(False)
            self.detail.config(
                text="Укажите папку профиля Forge 1.20.1 с подпапкой mods. Можно импортировать F.K.A.E .mrpack в Modrinth App."
            )
            return
        if self.selection() != self.trusted:
            if not messagebox.askyesno(
                "Доверять сборке F.K.A.E?",
                f"Моды — исполняемый код. Устанавливайте их только от знакомого владельца.\n\nПрофиль: {path}\nКлюч: {CHANNEL['key'][:16]}\n\nРазрешить обновление общих модов из этой сборки?",
                default="no",
            ):
                self.automatic.set(False)
                return
            self.trusted = self.selection()
        self.save()
        self.busy = True
        self.status.config(text="Проверяем список и моды…", fg="#bdb6ff")
        self.detail.config(text="Не запускайте Minecraft до окончания проверки.")
        for b in self.buttons + [self.auto]:
            b.config(state="disabled")

        def work():
            try:
                self.results.put(check(Path(path), local))
            except Exception as exc:
                self.results.put(exc)

        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        try:
            result = self.results.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            for b in self.buttons + [self.auto]:
                b.config(state="normal")
            if isinstance(result, Exception):
                self.status.config(text="Обновление не применено", fg="#ffc58a")
                self.detail.config(text=str(result)[:230])
            else:
                self.status.config(
                    text=result[0] + "  ·  " + datetime.now().strftime("%H:%M"), fg="#91e2ba"
                )
                self.detail.config(text=result[1])
            if self.timer:
                self.w.after_cancel(self.timer)
            if self.automatic.get():
                self.timer = self.w.after(300000, self.tick)
        self.w.after(120, self.poll)

    def close(self):
        if self.busy:
            self.detail.config(text="Дождитесь окончания обновления.")
        else:
            self.w.destroy()


if __name__ == "__main__":
    if "--check-channel" in sys.argv:
        try:
            ms.read_channel(CHANNEL)
        except Exception:
            sys.exit(1)
        sys.exit(0)
    root = tk.Tk()
    if "--check-window" in sys.argv:
        root.withdraw()
        Friend(root, Path(sys.executable).parent / "test-settings-missing.json")
        root.after(350, root.destroy)
    else:
        Friend(root)
    root.mainloop()
