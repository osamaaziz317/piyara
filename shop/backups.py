"""Automatic desktop backups in the same format as Setup's manual export."""

import ctypes
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, UUID, uuid5

import psycopg

from .db import business, connect, dumps
from .importer import checked, snapshot


KEEP_BACKUPS = 30
BACKUP_NAME = re.compile(r"FM-Backup-[\w -]{1,40}-\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}-\d{6}\.json")


def documents_directory():
    if os.name == "nt":
        # Respect Windows Documents folder redirection.
        path = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, path):
            raise OSError("Windows could not locate your Documents folder.")
        return Path(path.value)
    return Path.home() / "Documents"


def backup_directory(conn, root=None):
    # All businesses have the display ID FM-001. Keep their retention separate.
    identity = conn.execute("SELECT current_setting('fm_solutions.installation', true) AS id").fetchone()["id"]
    if identity:
        key = UUID(identity)
    else:
        # Development databases can predate installation IDs.
        key = uuid5(NAMESPACE_URL, f"{conn.info.host}:{conn.info.port}/{conn.info.dbname}")
    return (root or documents_directory() / "FM Solutions Backups") / str(key)


def saved_backups(directory):
    if not directory.exists():
        return []
    files = [
        path for path in directory.iterdir()
        if BACKUP_NAME.fullmatch(path.name) and not path.is_symlink() and path.is_file()
    ]
    return sorted(files, key=lambda path: (path.stat().st_mtime_ns, path.name), reverse=True)


def backup_info(conn, root=None):
    try:
        directory = backup_directory(conn, root)
        files = saved_backups(directory)
    except OSError:
        return {"error": "Could not read the automatic backup folder."}
    return {"directory": str(directory), "latest": files[0].name if files else None, "limit": KEEP_BACKUPS}


def write_backup(directory, data):
    workspace = checked(data)
    name = re.sub(r"[^\w -]+", "-", workspace["profile"]["name"])[:40].strip(" -") or "FM"
    stamp = datetime.now().strftime("%Y-%m-%d-%H-%M-%S-%f")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"FM-Backup-{name}-{stamp}.json"
    temporary = None
    try:
        with NamedTemporaryFile(dir=directory, mode="w", encoding="utf-8", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(dumps(data))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)

    # Rotate only after publishing the complete file, even if the clock moved back.
    previous = [path for path in saved_backups(directory) if path != target]
    for expired in previous[KEEP_BACKUPS - 1:]:
        expired.unlink(missing_ok=True)
    return target


def save_current_backup(root=None):
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        directory = backup_directory(conn, root)
        data = snapshot(conn, business(conn))
    return write_backup(directory, data)


def backup_on_close(remote=None):
    try:
        if remote:
            message = remote.backup()
            if not message:
                return
        else:
            path = save_current_backup()
            if path.stat().st_size <= 120 * 1024 * 1024:
                return
            message = f"Backup saved to {path}. This file exceeds the 120 MB restore limit in Setup."
    except (OSError, psycopg.Error, ValueError, KeyError, TypeError, ArithmeticError) as error:
        message = ("Automatic backup could not finish. Check your database, free space and Documents folder, "
                   f"then reopen FM Solutions and download a backup from Setup.\n\n{type(error).__name__}")
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, message, "FM Solutions backup", 0x30)
    else:
        print(message, file=sys.stderr)
