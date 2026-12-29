"""Windows desktop entry point with startup errors and an application mutex."""

import argparse
import ctypes
import os
import sys
from ctypes import wintypes

from shop.windows_desktop import DESKTOP_MUTEX, MAINTENANCE_MUTEX


class DesktopParser(argparse.ArgumentParser):
    def exit(self, status=0, message=None):
        if status:
            raise RuntimeError((message or "FM Solutions Demo could not start.").strip())
        super().exit(status, message)


def run():
    import app

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    message_box = ctypes.windll.user32.MessageBoxW
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.OpenMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    lock = kernel.CreateMutexW(None, False, DESKTOP_MUTEX)
    if not lock or ctypes.get_last_error() == 183:
        if lock:
            kernel.CloseHandle(lock)
        message_box(None, "FM Solutions Demo is already open. Check the taskbar.", "FM Solutions Demo", 0x40)
        return
    try:
        maintenance = kernel.OpenMutexW(0x100000, False, MAINTENANCE_MUTEX)
        if maintenance or ctypes.get_last_error() != 2:  # ERROR_FILE_NOT_FOUND
            if maintenance:
                kernel.CloseHandle(maintenance)
            message_box(None, "FM Solutions Demo is being updated or removed. Open it after Setup finishes.", "FM Solutions Demo", 0x40)
            return
        with open(os.devnull, "w", encoding="utf-8") as null:
            sys.stdout = sys.stdout or null
            sys.stderr = sys.stderr or null
            while True:
                try:
                    app.main(DesktopParser)
                    return
                except (OSError, RuntimeError, ValueError) as error:
                    if message_box(None, str(error), "FM Solutions Demo", 0x15) != 4:
                        return
    finally:
        kernel.CloseHandle(lock)


if __name__ == "__main__":
    run()
