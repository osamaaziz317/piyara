"""Close the installed desktop and its own browser before Windows maintenance."""

import ctypes
import os
import time
from contextlib import contextmanager
from ctypes import wintypes
from functools import cache


DESKTOP_MUTEX = r"Global\FM Solutions Demo Desktop"
MAINTENANCE_MUTEX = DESKTOP_MUTEX + " Maintenance"
BROWSER_WINDOW = "Chrome_WidgetWin_1"


@cache
def windows_user_api():
    return ctypes.WinDLL("user32", use_last_error=True)


def visible_windows():
    user = windows_user_api()
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user.IsWindowVisible.argtypes = (wintypes.HWND,)
    user.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = (callback, wintypes.LPARAM)
    windows = []

    @callback
    def collect(window, _):
        if user.IsWindowVisible(window):
            owner = wintypes.DWORD()
            kind = ctypes.create_unicode_buffer(80)
            user.GetWindowThreadProcessId(window, ctypes.byref(owner))
            user.GetClassNameW(window, kind, len(kind))
            windows.append((window, owner.value, kind.value))
        return True

    user.EnumWindows(collect, 0)
    return windows


def browser_windows(pid):
    return [window for window, owner, kind in visible_windows() if owner == pid and kind == BROWSER_WINDOW]


def profile_browser_pid(profile):
    user = windows_user_api()
    user.FindWindowExW.argtypes = (wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
    user.FindWindowExW.restype = wintypes.HWND
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    # Chromium's single-instance window is named for its private user-data directory.
    message_window = user.FindWindowExW(wintypes.HWND(-3), None, "Chrome_MessageWindow", str(profile))
    if message_window:
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(message_window, ctypes.byref(owner))
        return owner.value or None
    return None


def request_window_close(window):
    user = windows_user_api()
    user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    # A normal close request preserves Chromium's beforeunload check for unsaved work.
    return bool(user.PostMessageW(window, 0x0010, 0, 0))


def close_event_name(pid):
    return f"{DESKTOP_MUTEX} Close {pid}"


@contextmanager
def desktop_close_event():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.CreateEventW(None, False, False, close_event_name(os.getpid()))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield lambda timeout_ms: kernel.WaitForSingleObject(handle, timeout_ms) == 0
    finally:
        kernel.CloseHandle(handle)


def signal_desktop_close(kernel, pid):
    handle = kernel.OpenEventW(2, False, close_event_name(pid))  # EVENT_MODIFY_STATE
    if not handle:
        return False
    try:
        return bool(kernel.SetEvent(handle))
    finally:
        kernel.CloseHandle(handle)


class ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
        ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
        ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
        ("name", wintypes.WCHAR * 260),
    ]


def process_snapshot(kernel):
    kernel.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = (
        wintypes.HANDLE, ctypes.POINTER(ProcessEntry)
    )
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = ProcessEntry(size=ctypes.sizeof(ProcessEntry))
        processes = {}
        if not kernel.Process32FirstW(snapshot, ctypes.byref(entry)):
            raise ctypes.WinError(ctypes.get_last_error())
        while True:
            processes[entry.pid] = (entry.parent, entry.name.casefold())
            if not kernel.Process32NextW(snapshot, ctypes.byref(entry)):
                if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                    raise ctypes.WinError(ctypes.get_last_error())
                return processes
    finally:
        kernel.CloseHandle(snapshot)


def close_desktop(executable, timeout=20):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    )
    kernel.OpenEventW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.OpenEventW.restype = wintypes.HANDLE
    kernel.SetEvent.argtypes = (wintypes.HANDLE,)

    target = os.path.normcase(str(executable))
    handles = {}
    try:
        for pid, (_, name) in process_snapshot(kernel).items():
            if name != executable.name.casefold():
                continue
            handle = kernel.OpenProcess(0x101000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
            if not handle:
                if ctypes.get_last_error() == 87:  # Process exited before it could be opened.
                    continue
                raise ctypes.WinError(ctypes.get_last_error())
            handles[pid] = handle
            image = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(image))
            if not kernel.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(size)):
                if kernel.WaitForSingleObject(handle, 0) != 0:
                    raise ctypes.WinError(ctypes.get_last_error())
            elif os.path.normcase(image.value) == target:
                continue
            kernel.CloseHandle(handles.pop(pid))

        requested = set()
        signaled = set()
        deadline = time.monotonic() + timeout
        while active := {pid for pid, handle in handles.items() if kernel.WaitForSingleObject(handle, 0) != 0}:
            if time.monotonic() >= deadline:
                raise ValueError("FM Solutions Demo is still open. Finish any unsaved work or close its window, then retry.")
            for pid in active - signaled:
                if signal_desktop_close(kernel, pid):
                    signaled.add(pid)
            processes = process_snapshot(kernel)
            for window, pid, kind in visible_windows():
                if window in requested:
                    continue
                parent, name = processes.get(pid, (0, ""))
                if (pid in active and kind == "#32770" or
                        parent in active - signaled and name in ("msedge.exe", "chrome.exe") and kind == BROWSER_WINDOW):
                    if request_window_close(window):
                        requested.add(window)
            time.sleep(0.2)
    finally:
        for handle in handles.values():
            kernel.CloseHandle(handle)
