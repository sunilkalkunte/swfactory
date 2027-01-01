"""Without python3 the hooks stay out of other projects; without a tool a build needs, nothing starts."""
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

from helpers import ROOT, SPEC, RepoTest

HOOKS = json.loads((ROOT / "plugin" / "hooks" / "hooks.json").read_text())["hooks"]
COMMANDS = {hook["command"].split()[-1]: hook["command"]
            for entries in HOOKS.values() for entry in entries for hook in entry["hooks"]}


class Hooks(RepoTest):
    """Each hook run as hooks.json writes it."""

    def path(self, *tools, broken_python=False):
        folder = self.temp / "bin"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        for tool in ("sh", *tools):
            (folder / tool).symlink_to(shutil.which(tool))
        if broken_python:  # such as the stub that only says to install it
            (folder / "python3").write_text("#!/bin/sh\nexit 1\n")
            (folder / "python3").chmod(0o755)
        return str(folder)

    def hook(self, script, cwd, path, command="ls", plugin=ROOT / "plugin"):
        event = {"cwd": str(cwd), "tool_name": "Bash", "tool_input": {"command": command}}
        env = dict(self.env, PATH=path, CLAUDE_PLUGIN_ROOT=str(plugin), CLAUDE_PROJECT_DIR=str(cwd), PWD=str(cwd))
        return subprocess.run([shutil.which("sh"), "-c", COMMANDS[script]], cwd=cwd, env=env,
                              input=json.dumps(event), capture_output=True, text=True)

    def test_without_python_only_a_factory_repository_is_stopped(self):
        other = self.temp / "other"
        inside = self.repo / "app"
        tree = self.repo / ".factory" / "001-x" / "worktree"
        other.mkdir()
        inside.mkdir(exist_ok=True)
        self.git("worktree", "add", "-q", str(tree), "-b", "factory/001-x")
        for broken in (False, True):
            path = self.path(broken_python=broken)
            with self.subTest(broken=broken):
                self.assertEqual(self.hook("guard.py", other, path).returncode, 0)
                for cwd in (self.repo, inside, tree):
                    done = self.hook("guard.py", cwd, path)
                    self.assertEqual(done.returncode, 2, cwd)
                    self.assertIn("needs a working python3", done.stderr)
                # Blocking these would keep a subagent from finishing.
                for script in ("save_verdict.py", "note_activity.py"):
                    self.assertNotEqual(self.hook(script, self.repo, path).returncode, 2)
                    self.assertEqual(self.hook(script, other, path).returncode, 0)

    def test_with_python_the_guard_works_as_before(self):
        path = os.environ["PATH"]
        self.assertEqual(self.hook("guard.py", self.repo, path).returncode, 0)
        done = self.hook("guard.py", self.repo, path, "git push origin main")
        self.assertEqual(done.returncode, 2)
        self.assertIn("push to main", done.stderr)

    def test_a_guard_that_crashes_still_blocks(self):
        plugin = self.temp / "with space"
        shutil.copytree(ROOT / "plugin", plugin)
        path = os.environ["PATH"]
        self.assertEqual(self.hook("guard.py", self.repo, path, "git push origin main", plugin).returncode, 2)
        (plugin / "scripts" / "guard.py").write_text("raise RuntimeError\n")
        self.assertEqual(self.hook("guard.py", self.repo, path, plugin=plugin).returncode, 2)

    def test_an_agent_cannot_reach_a_hook_through_the_wrapper(self):
        command = f'sh "{ROOT}/plugin/scripts/run_hook.sh" record_approval.py'
        done = self.hook("guard.py", self.repo, os.environ["PATH"], command)
        self.assertEqual(done.returncode, 2, done.stderr)


class Tools(RepoTest):
    def begin(self, **config):
        self.write("factory.config.json", json.dumps({"commands": {"test": "true"}, "env": [], **config}))
        self.commit("config")
        self.write(".factory/001-x/spec.md", SPEC)
        self.approve()
        folder = self.temp / "only"
        folder.mkdir()
        (folder / "git").symlink_to(shutil.which("git"))
        self.env["PATH"] = str(folder)
        return self.script("checks.py", "start", "001-x")

    def test_a_missing_tool_stops_a_build_before_it_starts(self):
        done = self.begin()
        self.assertEqual(done.returncode, 2)
        self.assertIn("install gitleaks, which", done.stderr)
        self.assertFalse(self.tree.exists())

    def test_gh_is_asked_for_only_with_pull_requests(self):
        self.assertIn("install gitleaks and gh, which", self.begin(pr=True).stderr)


if __name__ == "__main__":
    unittest.main()
