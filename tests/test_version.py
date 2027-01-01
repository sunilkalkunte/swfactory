"""A released version's plugin files must not change."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ENV, ROOT


class VersionCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        shutil.copy(ROOT / "build.py", self.repo)
        self.write("adapters/claude/plugin.json", json.dumps({"version": "1.0.0"}))
        self.write("plugin/a.txt", "one")
        self.git("init", "-q")
        self.commit()

    def write(self, name, text):
        (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / name).write_text(text)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, env=ENV, check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "user.email=a@example.com", "-c", "user.name=a", "commit", "-qm", "c")

    def check(self):
        return subprocess.run([sys.executable, "build.py", "--check-version"], cwd=self.repo, env=ENV,
                              capture_output=True, text=True)

    def assertCheck(self, code, says):
        done = self.check()
        self.assertEqual(done.returncode, code, done.stdout)
        self.assertIn(says, done.stdout)

    def test_a_version_without_a_tag_passes(self):
        self.write("plugin/a.txt", "two")
        self.assertCheck(0, "not released yet")

    def test_a_release_allows_changes_outside_the_plugin(self):
        self.git("tag", "swfactory--v1.0.0")
        self.write("README.md", "new")
        self.commit()
        self.assertCheck(0, "same as the release")
        self.assertCheck(0, "newest release tag: swfactory--v1.0.0")

    def test_a_changed_plugin_needs_a_new_version(self):
        self.git("tag", "swfactory--v1.0.0")
        for name in ("plugin/a.txt", "plugin/b.txt"):
            with self.subTest(name=name):
                self.write(name, "two")
                self.commit()
                self.assertCheck(1, "Raise the version")
        self.write("adapters/claude/plugin.json", json.dumps({"version": "1.0.1"}))
        self.commit()
        self.assertCheck(0, "not released yet")

    def test_tags_that_cannot_be_read_do_not_pass(self):
        shutil.rmtree(self.repo / ".git")
        self.assertCheck(1, "could not be read")


if __name__ == "__main__":
    unittest.main()
