"""A throwaway factory repository, driven through the built plugin's scripts."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "plugin" / "scripts"
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@example.com", PYTHONDONTWRITEBYTECODE="1")
SPEC = """---
id: 001-x
status: draft
risk: low
---

# X

## Acceptance criteria

- AC-1: it works

## Open questions

None
"""


class RepoTest(unittest.TestCase):
    config = {"commands": {"test": "test ! -f broken"}}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.repo = self.temp / "repo"
        self.repo.mkdir()
        self.env = dict(ENV)
        self.git("init", "-q", "-b", "main")
        self.write("factory.config.json", json.dumps(self.config))
        self.write(".gitignore", ".factory/\n")
        self.write("app/main.py", "VALUE = 1\n")
        self.write("tests/test_main.py", "def test_value():\n    assert 1\n    assert 2\n")
        self.commit("start")
        self.run_dir = self.repo / ".factory" / "001-x"
        self.tree = self.run_dir / "worktree"

    def git(self, *args, cwd=None):
        done = subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, capture_output=True,
                              text=True, check=True)
        return done.stdout.strip()

    def write(self, path, text, base=None):
        target = (base or self.repo) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self, message, cwd=None):
        self.git("add", "-A", cwd=cwd)
        self.git("commit", "-qm", message, cwd=cwd)
        return self.git("rev-parse", "HEAD", cwd=cwd)

    def script(self, name, *args, event=None):
        return subprocess.run([sys.executable, str(SCRIPTS / name), *args], cwd=self.repo, env=self.env,
                              input=json.dumps(event) if event is not None else None,
                              capture_output=True, text=True)

    def approve(self):
        self.script("record_approval.py", event={"cwd": str(self.repo), "command_source": "plugin",
                                                 "command_name": "swfactory:approve", "command_args": "001-x"})
        spec = self.run_dir / "spec.md"
        spec.write_text(spec.read_text().replace("status: draft", "status: approved"))

    def start(self):
        self.write(".factory/001-x/spec.md", SPEC)
        self.approve()
        done = self.script("checks.py", "start", "001-x")
        self.assertEqual(done.returncode, 0, done.stderr)

    def build(self, path="app/feature.py", text="NEW = 2\n"):
        self.write(path, text, base=self.tree)
        sha = self.commit("feature", cwd=self.tree)
        self.builder(f"Committed {sha}.")
        return sha

    def builder(self, message, event="SubagentStop"):
        payload = {"cwd": str(self.repo), "agent_type": "swfactory:builder", "hook_event_name": event}
        if event == "PostToolUse":
            payload.update(tool_name="SubagentHandback", tool_input={"message": message})
        else:
            payload["last_assistant_message"] = message
        done = self.script("save_verdict.py", event=payload)
        self.assertEqual(done.returncode, 0, done.stderr)

    def check(self):
        return self.script("checks.py", "run", "001-x")

    def verdict(self, reviewer, sha, result="pass", event="PostToolUse", **extra):
        data = {"reviewer": reviewer, "sha": sha, "verdict": result, "summary": "s", "findings": []}
        if reviewer == "approver":
            data["criteria"] = [{"id": "AC-1", "met": True, "evidence": "e"}]
        data.update(extra)
        name = "swfactory:approver" if reviewer == "approver" else f"swfactory:{reviewer}-reviewer"
        payload = {"cwd": str(self.repo), "agent_type": name, "hook_event_name": event}
        if event == "PostToolUse":
            payload.update(tool_name="SubagentHandback", tool_input={"message": json.dumps(data)})
        else:
            payload["last_assistant_message"] = json.dumps(data)
        done = self.script("save_verdict.py", event=payload)
        self.assertEqual(done.returncode, 0, done.stderr)

    def pass_all(self, sha, reviewers=("security", "code", "approver")):
        for reviewer in reviewers:
            self.verdict(reviewer, sha)

    def gate(self):
        done = self.script("gate.py", "001-x")
        result = json.loads((self.run_dir / "result.json").read_text())
        self.assertEqual(done.returncode, 0 if result["result"] == "would merge" else 1, done.stderr)
        return result

    def assertEscalates(self, text):
        result = self.gate()
        self.assertEqual(result["result"], "needs human")
        self.assertIn(text, "\n".join(result["reasons"]))
