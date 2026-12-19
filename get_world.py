"""Standalone TLauncher importer, either read-only cloud or a bundled snapshot."""

import json
import os
import queue
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import cloud_sync as sync
import files
import tl_profile as tl
import world_pack

BUNDLE = files.ROOT / "snapshot.json"


def install(root):
    if not BUNDLE.is_file():
        session = sync.Session(sync.DATA / "reader")
        session.copy_latest(root)
        return session.installed
    snapshot = json.loads(BUNDLE.read_text("utf8"))
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for key in ("world", "client"):
            source = files.ROOT / (key + ".zip")
            if tl.hash_file(source) != snapshot[key]:
                raise ValueError("Повреждён установщик. Запросите новую копию.")
        sync.unpack(files.ROOT / "world.zip", stage)
        world_pack.unpack_pack(files.ROOT / "client.zip", stage)
        return tl.install(root, stage / "client", stage / "world", snapshot["version"])


def main():
    window = tk.Tk()
    window.title("F.K.A.E  /  TLauncher")
    window.resizable(False, False)
    bg = "#14141b"
    window.configure(bg=bg)
    icon = files.ROOT / "assets/fkae.ico"
    if icon.is_file():
        window.iconbitmap(str(icon))
    root, exe = tl.settings()
    folder = tk.StringVar(value=root)
    launcher = tk.StringVar(value=exe)
    info = tk.StringVar(
        value="Закройте Minecraft и TLauncher. Убедитесь, что Forge 1.20.1 уже запускался."
    )
    body = tk.Frame(window, bg=bg, padx=25, pady=22)
    body.pack()
    buttons = []

    def label(text, size=10, color="#efedf9", bold=False):
        item = tk.Label(
            body,
            text=text,
            anchor="w",
            bg=bg,
            fg=color,
            font=("Segoe UI", size, "bold" if bold else "normal"),
        )
        item.pack(fill="x", pady=3)
        return item

    def button(row, text, command, primary=False):
        b = tk.Button(
            row,
            text=text,
            command=command,
            bg="#6757cd" if primary else "#333241",
            fg="white",
            font=("Segoe UI", 10, "bold"),
            padx=14,
            pady=6,
            relief="flat",
            cursor="hand2",
        )
        b.pack(side="right", padx=(8, 0))
        buttons.append(b)
        return b

    label(
        "F.K.A.E      /      MINECRAFT 1.20.1     ·     FORGE 47.4.32",
        10,
        "#b8abff",
        True,
    )
    title = (
        "Мир №" + str(json.loads(BUNDLE.read_text("utf8"))["version"])
        if BUNDLE.exists()
        else "Последняя версия из облака"
    )
    label(title, 19, bold=True)
    label(
        "Отдельная копия для одиночной игры. Общий мир и ваши сборки сохранятся.",
        10,
        "#c4c0d3",
    )

    def select(var, fn):
        path = fn()
        if path:
            var.set(path)

    for name, var, pick in [
        (
            "Папка игры TLauncher с каталогом versions",
            folder,
            lambda: filedialog.askdirectory(initialdir=folder.get()),
        ),
        (
            "TLauncher.exe  ·  необязательно",
            launcher,
            lambda: filedialog.askopenfilename(filetypes=[("TLauncher", "*.exe")]),
        ),
    ]:
        label(name, bold=True)
        row = tk.Frame(body, bg=bg)
        row.pack(fill="x", pady=(2, 10))
        button(row, "Выбрать", lambda v=var, f=pick: select(v, f))
        entry = tk.Entry(
            row,
            textvariable=var,
            bg="#252431",
            fg="white",
            insertbackground="white",
            relief="flat",
            font=("Segoe UI", 10),
            width=62,
        )
        entry.pack(side="left", fill="x", expand=True, ipady=8)
        buttons.append(entry)
    note = label("", 10, "#9fefce")
    note.configure(textvariable=info, wraplength=550, justify="left", height=3)
    actions = tk.Frame(body, bg=bg)
    actions.pack(fill="x")
    events = queue.Queue()

    def finish():
        try:
            result = events.get_nowait()
        except queue.Empty:
            window.after(150, finish)
            return
        window.protocol("WM_DELETE_WINDOW", window.destroy)
        for widget in buttons:
            widget.configure(state="normal")
        if isinstance(result, Exception):
            info.set("Установка не завершена. Проверьте путь и повторите.")
            messagebox.showerror("F.K.A.E", str(result))
        else:
            info.set(
                f"Готово! Выберите {result.name} в TLauncher, затем откройте «Одиночная игра». Если лаунчер открыт, перезапустите его."
            )
            start.configure(state="disabled")

    def begin():
        try:
            root = tl.save(folder.get(), launcher.get())
        except (ValueError, OSError) as exc:
            messagebox.showerror("F.K.A.E", str(exc))
            return
        for widget in buttons:
            widget.configure(state="disabled")
        info.set("Проверяем мир, моды и Forge. Первая установка может занять несколько минут…")
        window.protocol("WM_DELETE_WINDOW", lambda: info.set("Дождитесь завершения установки."))

        def work():
            try:
                events.put(install(root))
            except Exception as exc:
                events.put(exc)

        threading.Thread(target=work, daemon=True).start()
        finish()

    def open_launcher():
        try:
            tl.save(folder.get(), launcher.get())
            if not launcher.get():
                raise ValueError("Укажите путь к TLauncher.exe.")
            os.startfile(launcher.get())
        except (ValueError, OSError) as exc:
            messagebox.showerror("F.K.A.E", str(exc))

    start = button(actions, "Установить мир и моды", begin, True)
    button(actions, "Открыть TLauncher", open_launcher)
    window.mainloop()


if __name__ == "__main__":
    if "--check" in sys.argv and BUNDLE.exists():
        # Exercise the packaged importer without touching the actual game directory.
        import shutil

        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            source = tl.detect()
            for name in ("Forge 1.20.1.json", "Forge 1.20.1.jar"):
                target = base / "versions/Forge 1.20.1" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / "versions/Forge 1.20.1" / name, target)
            forge = json.loads((files.ROOT / "forge_tl.json").read_text("utf8"))
            for rel in forge["generated"] + [x["artifact"]["path"] for x in forge["libraries"]]:
                target = base / "libraries" / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / "libraries" / rel, target)
            result = install(base)
            if (
                not list(result.glob("saves/*/level.dat"))
                or not (result / (result.name + ".json")).is_file()
            ):
                raise RuntimeError("Неполная установка.")
    else:
        main()
