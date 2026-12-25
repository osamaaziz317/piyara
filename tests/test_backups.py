"""Exercise the desktop's JSON backup publication and rotation without a live shop."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from installer.clean_seed import clean_workspace
from shop import backups


class DesktopBackupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.workspace = clean_workspace()
        self.workspace["data"]["profile"]["name"] = "Shop / Test"

    def test_rotation_preserves_manual_files_and_other_clients(self):
        manual = self.folder / "FM-Backup-FM-001-2026-12-01.json"
        manual.write_text("manual", encoding="utf-8")
        other = backups.write_backup(self.folder / "second", self.workspace)
        for index in range(backups.KEEP_BACKUPS + 2):
            self.workspace["data"]["profile"]["city"] = str(index)
            latest = backups.write_backup(self.folder, self.workspace)
        files = backups.saved_backups(self.folder)
        self.assertEqual(len(files), backups.KEEP_BACKUPS)
        self.assertEqual(files[0], latest)
        self.assertEqual(json.loads(latest.read_text(encoding="utf-8")), self.workspace)
        self.assertEqual(manual.read_text(encoding="utf-8"), "manual")
        self.assertTrue(other.is_file())

    def test_interrupted_write_preserves_last_good_copy(self):
        previous = backups.write_backup(self.folder, self.workspace)
        with patch.object(backups.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                backups.write_backup(self.folder, self.workspace)
        self.assertEqual(list(self.folder.iterdir()), [previous])
        self.assertEqual(json.loads(previous.read_text(encoding="utf-8")), self.workspace)
