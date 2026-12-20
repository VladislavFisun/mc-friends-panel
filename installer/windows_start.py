"""Windowed entry point shipped next to panel.py in the Windows distribution."""

import ctypes
import os
from pathlib import Path
import runpy
import sys
import traceback

ROOT = Path(__file__).resolve().parent
LOG = ROOT / "installation.log"


def main():
    os.chdir(ROOT)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    lock = kernel.CreateMutexW(None, False, r"Local\FKAE.Desktop")
    if not lock:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        ctypes.windll.user32.MessageBoxW(None, "Панель уже открыта.", "F.K.A.E", 64)
        return
    # Keep the mutex open for the entire process, including the first-run wizard.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FKAE.Minecraft.Panel")
    from first_run import prepare
    app = prepare()
    if app is not None:
        runpy.run_module("panel", run_name="__main__")


if __name__ == "__main__":
    try:
        with LOG.open("a", encoding="utf8", buffering=1) as output:
            sys.stdout = sys.stderr = output
            main()
    except Exception:
        try:
            with LOG.open("a", encoding="utf8") as output:
                traceback.print_exc(file=output)
        finally:
            ctypes.windll.user32.MessageBoxW(
                None, f"Не удалось открыть F.K.A.E. Повторите установку.\nЖурнал — {LOG}",
                "F.K.A.E", 16,
            )
        sys.exit(1)
