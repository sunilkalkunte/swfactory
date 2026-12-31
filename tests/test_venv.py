"""A repository's own virtual environment is used without being activated."""
import json
import shutil
import subprocess
import sys
import unittest

from helpers import SCRIPTS, SPEC, RepoTest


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

    def test_init_proposes_python_and_runs_it_as_a_build_will(self):
        self.make()
        (self.repo / "factory.config.json").unlink()
        self.write("requirements.txt", "pytest\n")
        found = json.loads(self.script("init.py", "detect").stdout)
        self.assertEqual(found["commands"]["test"], "python -m pytest -q")
        answers = json.dumps({"commands": {"test": "onlyinvenv"}})
        tried = subprocess.run([sys.executable, str(SCRIPTS / "init.py"), "try"], cwd=self.repo, env=self.env,
                               input=answers, capture_output=True, text=True)
        self.assertEqual(json.loads(tried.stdout)["test"]["exit_code"], 0, tried.stdout + tried.stderr)


class EditableInstall(RepoTest):
    """An editable install points at the main checkout; the worktree's code must still be the one that runs."""
    config = {"commands": {"test": "which-code"},
              "preview": "which-code && python3 -m http.server {port} --bind 127.0.0.1"}

    def install(self, layout):
        self.package = f"{layout}pkg"
        self.write(f"{self.package}/__init__.py", 'WHERE = "main"\n')
        self.git("add", "-A")
        self.git("commit", "-qm", "package")
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(self.repo / ".venv")], check=True)
        site = next((self.repo / ".venv" / "lib").glob("python*/site-packages"))
        (site / "editable.pth").write_text(str(self.repo / layout) + "\n")
        # A console script, not python -m: that adds the current folder and would hide the flat layout.
        script = self.repo / ".venv" / "bin" / "which-code"
        script.write_text(f"#!{self.repo / '.venv/bin/python'}\nimport sys, {'pkg'}\n"
                          "sys.exit(0 if pkg.WHERE == 'worktree' else 1)\n")
        script.chmod(0o755)
        self.write(".git/info/exclude", ".venv/\n__pycache__/\n")
        self.env.pop("PYTHONPATH", None)

    def run_layout(self, layout):
        self.install(layout)
        self.write(".factory/001-x/spec.md", SPEC)
        self.approve()
        done = self.script("checks.py", "start", "001-x")
        self.assertEqual(done.returncode, 0, done.stderr)
        command = json.loads(done.stdout)["commands"]["test"]
        self.build(f"{self.package}/__init__.py", 'WHERE = "worktree"\n')
        self.assertEqual(self.check().returncode, 0)
        subprocess.run(command, shell=True, cwd=self.tree, env=self.env, check=True)
        guarded = self.script("guard.py", event={"cwd": str(self.repo), "tool_name": "Bash",
                                                 "tool_input": {"command": command}})
        self.assertEqual((guarded.returncode, guarded.stdout), (0, ""), guarded.stderr)
        self.preview_serves()

    def preview_serves(self):
        """The preview command stops before serving if it imports the main checkout's code."""
        self.pass_all(self.git("-C", str(self.tree), "rev-parse", "HEAD"))
        app = subprocess.Popen([sys.executable, str(SCRIPTS / "preview.py"), "001-x"], cwd=self.repo,
                               env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            lines = []
            for line in app.stdout:
                lines.append(line)
                if line.startswith("Test link:"):
                    break
            self.assertTrue(lines and lines[-1].startswith("Test link:"), "".join(lines))
        finally:
            app.terminate()
            app.communicate(timeout=30)

    def test_a_src_layout(self):
        self.run_layout("src/")

    def test_a_flat_layout(self):
        self.run_layout("")


if __name__ == "__main__":
    unittest.main()
