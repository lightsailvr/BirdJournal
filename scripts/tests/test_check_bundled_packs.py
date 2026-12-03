"""The build guard rejects stale packs without touching real downloaded artifacts."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "check-bundled-packs.py"


class BundledPackCheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.packs = Path(self.temporary.name) / "packs with spaces"
        self.folder = self.packs / "the-bundled-pack"
        self.folder.mkdir(parents=True)
        (self.packs / "manifest.json").write_text(json.dumps({"packs": [
            {"id": "the-bundled-pack", "version": 12, "sha256": "pinned-checksum", "bundled": True},
            {"id": "not-bundled", "version": 9, "sha256": "unused", "bundled": False},
        ]}))
        (self.folder / ".unpacked-sha256").write_text("pinned-checksum\n")
        with closing(sqlite3.connect(self.folder / "pack.sqlite")) as connection, connection:
            connection.execute("CREATE TABLE pack (id TEXT, version INTEGER)")
            connection.execute("INSERT INTO pack VALUES ('the-bundled-pack', 12)")

    def run_check(self, succeeds):
        result = subprocess.run([sys.executable, str(SCRIPT), "--packs-dir", str(self.packs)],
                                text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0 if succeeds else 1, result.stderr)
        if not succeeds:
            self.assertIn("scripts/download-pack.sh", result.stderr)
        return result

    def test_matching_bundle_passes_and_unbundled_packs_are_not_required(self):
        self.run_check(True)

    def test_stale_marker_fails_with_the_repair_command(self):
        (self.folder / ".unpacked-sha256").write_text("old-checksum\n")
        self.assertIn("the-bundled-pack", self.run_check(False).stderr)

    def test_missing_marker_fails(self):
        (self.folder / ".unpacked-sha256").unlink()
        self.run_check(False)

    def test_missing_database_fails_even_with_matching_marker(self):
        (self.folder / "pack.sqlite").unlink()
        self.run_check(False)

    def test_stale_database_fails_even_with_matching_marker(self):
        with closing(sqlite3.connect(self.folder / "pack.sqlite")) as connection, connection:
            connection.execute("UPDATE pack SET version = 11")
        self.run_check(False)

    def test_a_folder_of_a_pack_the_manifest_does_not_bundle_fails(self):
        """#220: everything under packs/ ships in the app, so a leftover Los Angeles folder beside North America would too."""
        stale = self.packs / "not-bundled"
        stale.mkdir()
        (stale / ".unpacked-sha256").write_text("unused\n")
        self.assertIn("not-bundled", self.run_check(False).stderr)

    def test_invalid_database_fails(self):
        (self.folder / "pack.sqlite").write_text("not SQLite")
        self.run_check(False)


if __name__ == "__main__":
    unittest.main()
