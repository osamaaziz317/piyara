"""Windows desktop entry point with startup errors and an application mutex."""

import argparse
import ctypes
import os
import sys
from ctypes import wintypes


class DesktopParser(argparse.ArgumentParser):
    def exit(self, status=0, message=None):
        if status:
            raise RuntimeError((message or "FM Solutions could not start.").strip())
        super().exit(status, message)


def run():
    import app

    kernel = ctypes.windll.kernel32
    message_box = ctypes.windll.user32.MessageBoxW
    kernel.CreateMutexW.restype = wintypes.HANDLE
    lock = kernel.CreateMutexW(None, False, r"Global\FM Solutions Desktop")
    if not lock or kernel.GetLastError() == 183:
        message_box(None, "FM Solutions is already open. Check the taskbar.", "FM Solutions", 0x40)
        return
    try:
        with open(os.devnull, "w", encoding="utf-8") as null:
            sys.stdout = sys.stdout or null
            sys.stderr = sys.stderr or null
            while True:
                try:
                    app.main(DesktopParser)
                    return
                except (OSError, RuntimeError, ValueError) as error:
                    if message_box(None, str(error), "FM Solutions", 0x15) != 4:
                        return
    finally:
        kernel.CloseHandle(wintypes.HANDLE(lock))


if __name__ == "__main__":
    run()
