"""A repository's own virtual environment is used without being activated."""
import json
import shutil
import subprocess
import unittest

from helpers import SPEC, RepoTest


class Venv(RepoTest):
    config = {"commands": {"test": "onlyinvenv"}}

    def make(self, name=".venv", marker=True):
        self.write(f"{name}/bin/onlyinvenv", '#!/bin/sh\ntest "$VIRTUAL_ENV" != ""\n')
        (self.repo / name / "bin" / "onlyinvenv").chmod(0o755)
        if marker:
            self.write(f"{name}/pyvenv.cfg", "home = /usr\n")
        self.write(".git/info/exclude", f"{name}/\n")
        self.env.pop("VIRTUAL_ENV", None)

    def started(self):
        self.write(".factory/001-x/spec.md", SPEC)
        self.approve()
        done = self.script("checks.py", "start", "001-x")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.build()
        return json.loads(done.stdout)["commands"]["test"]

    def test_the_checks_and_the_builder_find_it(self):
        for name in (".venv", "venv"):
            with self.subTest(name=name):
                self.make(name)
                command = self.started()
                self.assertEqual(self.check().returncode, 0)
                # What the builder types, in its own shell, in the worktree.
                subprocess.run(command, shell=True, cwd=self.tree, env=self.env, check=True)
                self.git("worktree", "remove", "--force", str(self.tree))
                self.git("branch", "-qD", "factory/001-x")
                shutil.rmtree(self.run_dir)
                shutil.rmtree(self.repo / name)

    def test_a_folder_that_is_not_one_is_left_alone(self):
        self.make(marker=False)
        self.assertEqual(self.started(), "onlyinvenv")
        self.assertEqual(self.check().returncode, 1)

    def test_init_proposes_python_and_says_how_to_run_it(self):
        self.make()
        (self.repo / "factory.config.json").unlink()
        self.write("requirements.txt", "pytest\n")
        found = json.loads(self.script("init.py", "detect").stdout)
        self.assertEqual(found["commands"]["test"], "python -m pytest -q")
        self.assertIn(str(self.repo / ".venv" / "bin"), found["run_prefix"])


if __name__ == "__main__":
    unittest.main()
