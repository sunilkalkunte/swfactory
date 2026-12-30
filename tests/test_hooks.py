import json
import unittest

from helpers import RepoTest


class Guard(RepoTest):
    def run_guard(self, tool, agent=None, cwd=None, **tool_input):
        event = {"cwd": str(cwd or self.repo), "tool_name": tool, "tool_input": tool_input}
        if agent:
            event["agent_type"] = agent
        return self.script("guard.py", event=event)

    def assertBlocked(self, *args, **kwargs):
        done = self.run_guard(*args, **kwargs)
        self.assertEqual(done.returncode, 2, f"allowed: {args} {kwargs} {done.stderr}")

    def assertAllowed(self, *args, **kwargs):
        done = self.run_guard(*args, **kwargs)
        self.assertEqual(done.returncode, 0, f"blocked: {args} {kwargs} {done.stderr}")

    def test_push_to_main_and_merges_are_blocked(self):
        for command in ("git push", "git push origin main",
                        "git push origin 2>&1", "git push 2>&1 | tail", "git push origin > log.txt", "git push origin &", "git push origin HEAD:main", "git push -f origin +main",
                        "git push --all", "cd app && git push origin HEAD", "git -C . push origin refs/heads/main",
                        "gh pr merge 1 --squash", "gh api -X PUT repos/a/b/pulls/1/merge",
                        "gh api repos/a/b/rulesets -X POST"):
            self.assertBlocked("Bash", command=command)

    def test_wrapped_pushes_to_main_are_blocked(self):
        for command in ("/usr/bin/git push origin main", "bash -c 'git push origin main'",
                        'sh -c "git push origin main"', "eval 'git push origin main'",
                        "echo $(git push origin main)", "echo `git push origin main`",
                        "git -c alias.p=push p origin main", "git send-pack ../bare.git HEAD:refs/heads/main",
                        "bash -c 'cd app && git push origin main'", "bash -c 'git push origin main > log'",
                        "bash -lc 'git push origin main'", "/usr/bin/gh pr merge 1"):
            self.assertBlocked("Bash", command=command)

    def test_wrapped_ordinary_commands_are_allowed(self):
        for command in ("/usr/bin/git push origin factory/001-x", "bash -c 'git push origin factory/001-x'",
                        "bash -c 'python -m pytest -q'", "git commit -m \"Block bash -c 'git push origin main'\""):
            self.assertAllowed("Bash", command=command)

    def test_ordinary_commands_are_allowed(self):
        self.start()
        for command in ("git status", "git push origin factory/001-x", "git merge-base main HEAD", "gh pr view 1",
                        "cat factory.config.json 2>/dev/null", "cat .factory/001-x/round-1/checks.json",
                        f"cd {self.tree} && python -m pytest -q", f"git worktree remove {self.tree}",
                        f"rm {self.tree}/app/old.py", "python3 scripts/checks.py run 001-x",
                        "git commit -m 'push to main'"):
            self.assertAllowed("Bash", command=command)
        self.assertAllowed("Bash", cwd=self.tree, command="git push")

    def test_records_cannot_be_written_from_the_shell(self):
        for command in ("echo x > .factory/001-x/round-1/code.json", "rm -rf .factory",
                        "rm -rf .factory/001-x", "cp a .factory/001-x/approval.json",
                        "echo {} > factory.config.json", "sed -i s/a/b/ factory.config.json",
                        "tee .factory/001-x/result.json", "echo approved > .factory/001-x/spec.md"):
            self.assertBlocked("Bash", command=command)

    def test_edits(self):
        self.start()
        records = self.run_dir
        for path in (records / "round-1" / "code.json", records / "approval.json", records / "run.json",
                     self.repo / "factory.config.json", self.tree / "factory.config.json"):
            self.assertBlocked("Write", file_path=str(path))
        self.assertAllowed("Edit", file_path=str(records / "spec.md"))
        self.assertAllowed("Write", file_path=str(self.tree / "app" / "new.py"))
        self.assertBlocked("Write", agent="swfactory:builder", file_path=str(records / "spec.md"))
        self.assertAllowed("Write", agent="swfactory:spec-writer", file_path=str(records / "spec.md"))
        self.assertBlocked("Write", agent="swfactory:spec-writer", file_path=str(self.repo / "app" / "main.py"))

    def test_inactive_without_a_config(self):
        (self.repo / "factory.config.json").unlink()
        self.assertAllowed("Bash", command="git push origin main")
        self.assertAllowed("Write", file_path=str(self.repo / "x"))
        self.assertAllowed("Bash", cwd=self.temp, command="git push")


class SaveVerdict(RepoTest):
    def setUp(self):
        super().setUp()
        self.start()
        self.sha = self.build()
        self.check()
        self.saved = self.run_dir / "round-1" / "code.json"

    def test_both_delivery_routes(self):
        for event in ("PostToolUse", "SubagentStop"):
            self.saved.unlink(missing_ok=True)
            self.verdict("code", self.sha, event=event)
            self.assertEqual(json.loads(self.saved.read_text())["verdict"], "pass")

    def test_the_strictest_verdict_wins(self):
        self.verdict("code", self.sha, "changes")
        self.verdict("code", self.sha, "pass")
        self.assertEqual(json.loads(self.saved.read_text())["verdict"], "changes")

    def test_ignores_other_commits_agents_and_text(self):
        self.verdict("code", "0" * 40)
        for agent, message in (("swfactory:code-reviewer", "Done."), ("general-purpose", "{}")):
            self.script("save_verdict.py", event={"cwd": str(self.repo), "agent_type": agent,
                        "hook_event_name": "SubagentStop", "last_assistant_message": message})
        self.assertFalse(self.saved.exists())


if __name__ == "__main__":
    unittest.main()
