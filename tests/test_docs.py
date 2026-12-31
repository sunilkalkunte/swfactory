"""What the documents and ignore rules promise."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT


def install_commands(path):
    lines = (ROOT / path).read_text().splitlines()
    return [line.strip() for line in lines if line.startswith(("    /plugin marketplace add", "    /plugin install"))]


class Documents(unittest.TestCase):
    def test_the_quickstart_and_the_plugin_say_to_install_the_same_way(self):
        found = install_commands("docs/quickstart.md")
        self.assertEqual(len(found), 2)
        self.assertEqual(install_commands("adapters/claude/README.md"), found)


class Ignored(unittest.TestCase):
    def test_secret_files_are_not_committed_by_mistake(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["git", "init", "-q", folder], check=True)
            (Path(folder) / ".gitignore").write_text((ROOT / ".gitignore").read_text())

            def ignored(name):
                return subprocess.run(["git", "-C", folder, "check-ignore", "-q", name]).returncode == 0

            for name in (".env", ".env.local", "server.pem", "deploy.key", "sub/.env"):
                self.assertTrue(ignored(name), name)
            self.assertFalse(ignored(".env.example"))


if __name__ == "__main__":
    unittest.main()
