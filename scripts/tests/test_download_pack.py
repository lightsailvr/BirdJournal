"""What scripts/download-pack.sh leaves under packs/, which ships whole in the app (#220): the bundled packs, and nothing
else. A pack the app no longer bundles (Los Angeles, once North America is the bundled pack) is removed from there, and
a pack fetched by name that the app does not bundle is unpacked under build/packs/ instead.

Each test runs a copy of the script in a throwaway repository whose zips are already in build/pack-downloads/ with the
manifest's checksums, so nothing is fetched.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile


SCRIPTS = Path(__file__).resolve().parents[1]


class DownloadPackTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.repo = Path(self.temporary.name) / "repo"
        (self.repo / "scripts" / "lib").mkdir(parents=True)
        shutil.copy(SCRIPTS / "download-pack.sh", self.repo / "scripts" / "download-pack.sh")
        shutil.copy(SCRIPTS / "lib" / "download.sh", self.repo / "scripts" / "lib" / "download.sh")
        self.packs = self.repo / "packs"
        self.packs.mkdir()
        (self.packs / "README.md").write_text("what packs/ is\n")
        pins = [self.zipped("the-bundled-one", 1, bundled=True), self.zipped("a-download", 4, bundled=False)]
        (self.packs / "manifest.json").write_text(json.dumps({"packs": pins}))
        # No network: a `gh` or `curl` call would fail the test rather than fetch anything.
        bin_folder = Path(self.temporary.name) / "bin"
        bin_folder.mkdir()
        for tool in ("gh", "curl"):
            (bin_folder / tool).write_text(f'#!/bin/sh\necho "{tool} was called" >&2\nexit 1\n')
            (bin_folder / tool).chmod(0o755)
        self.environment = dict(os.environ, PATH=f"{bin_folder}:{os.environ['PATH']}")
        self.environment.pop("GITHUB_TOKEN", None)

    def zipped(self, pack_id, version, bundled):
        """A pack's zip in build/pack-downloads/ under the name the script keeps it by, and its pin."""
        work = Path(self.temporary.name) / f"{pack_id}-work"
        work.mkdir()
        with sqlite3.connect(work / "pack.sqlite") as db:
            db.execute("create table pack (id text, version integer)")
            db.execute("insert into pack values (?, ?)", (pack_id, version))
        downloads = self.repo / "build" / "pack-downloads"
        downloads.mkdir(parents=True, exist_ok=True)
        archive = downloads / f"{pack_id}-v{version}.zip"
        with zipfile.ZipFile(archive, "w") as zip_file:
            zip_file.write(work / "pack.sqlite", "pack.sqlite")
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        return {"id": pack_id, "version": version, "bundled": bundled, "release": f"pack-{pack_id}-v{version}",
                "asset": f"{pack_id}.zip", "sha256": digest}

    def run_script(self, *arguments):
        result = subprocess.run(["bash", str(self.repo / "scripts" / "download-pack.sh"), *arguments],
                                text=True, capture_output=True, check=False, env=self.environment)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_it_unpacks_the_bundled_pack_into_packs(self):
        self.run_script()
        self.assertTrue((self.packs / "the-bundled-one" / "pack.sqlite").is_file())
        self.assertFalse((self.packs / "a-download").exists(), "a download never goes where the app ships from")

    def test_it_removes_the_folder_of_a_pack_the_app_no_longer_bundles(self):
        stale = self.packs / "a-download"
        stale.mkdir()
        (stale / "pack.sqlite").write_text("the pack as it was when the app bundled it")
        (self.packs / "the-bundled-one.unpacking").mkdir()
        result = self.run_script()
        self.assertFalse(stale.exists(), result.stdout)
        self.assertFalse((self.packs / "the-bundled-one.unpacking").exists(), "a half-unpacked folder would ship too")
        self.assertIn("removed  a-download", result.stdout)
        self.assertEqual(sorted(path.name for path in self.packs.iterdir()), ["README.md", "manifest.json", "the-bundled-one"])

    def test_it_removes_a_stale_folder_even_when_the_bundled_pack_is_already_there(self):
        self.run_script()
        (self.packs / "a-download").mkdir()
        result = self.run_script()
        self.assertIn("ok       the-bundled-one", result.stdout)
        self.assertFalse((self.packs / "a-download").exists())

    def test_a_linked_folder_is_unlinked_and_what_it_points_to_is_left_alone(self):
        """A folder under packs/ that is a link (to a pack built elsewhere) goes; the build it points to stays."""
        elsewhere = self.repo / "build" / "packs" / "a-download"
        elsewhere.mkdir(parents=True)
        (elsewhere / "pack.sqlite").write_text("a pack built elsewhere")
        (self.packs / "a-download").symlink_to(elsewhere, target_is_directory=True)
        self.run_script()
        self.assertFalse((self.packs / "a-download").exists() or (self.packs / "a-download").is_symlink())
        self.assertTrue((elsewhere / "pack.sqlite").is_file(), "removing the link must not empty its target")

    def test_a_pack_named_that_the_app_does_not_bundle_is_unpacked_under_build(self):
        self.run_script("a-download")
        self.assertTrue((self.repo / "build" / "packs" / "a-download" / "pack.sqlite").is_file())
        self.assertFalse((self.packs / "a-download").exists(), "everything under packs/ ships in the app")

    def test_naming_the_bundled_pack_unpacks_it_into_packs(self):
        self.run_script("the-bundled-one")
        self.assertTrue((self.packs / "the-bundled-one" / "pack.sqlite").is_file())


if __name__ == "__main__":
    unittest.main()
