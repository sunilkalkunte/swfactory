import json
import sys
import unittest

from helpers import SCRIPTS, RepoTest

sys.path.insert(0, str(SCRIPTS))
from common import agent_session, ancestor_names  # noqa: E402


class GuardTest(RepoTest):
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


class McpTools(GuardTest):
    REPO = {"owner": "o", "repo": "r"}

    def test_merging_and_rule_changes_are_blocked(self):
        for tool in ("mcp__github__merge_pull_request", "mcp__plugin_github_github__merge_pull_request",
                     "mcp__x__mergePullRequest", "mcp__x__merge-pull-request", "mcp__gitlab__merge_merge_request",
                     "mcp__x__enable_pr_auto_merge", "mcp__github__create_repository_ruleset",
                     "mcp__x__update_branch_protection", "mcp__github__delete_repository"):
            self.assertBlocked(tool, **self.REPO)

    def test_ordinary_tools_are_allowed(self):
        for tool in ("mcp__github__create_pull_request", "mcp__gitlab__create_merge_request",
                     "mcp__gitlab__list_merge_requests", "mcp__github__pull_request_read",
                     "mcp__github__repository_ruleset_read", "mcp__github__update_pull_request_branch",
                     "mcp__github__create_branch", "mcp__x__disable_auto_merge", "mcp__github__get_file_contents"):
            self.assertAllowed(tool, **self.REPO)
        self.assertAllowed("mcp__github__add_issue_comment", body="merge this into main", **self.REPO)
        # Not a repository's files or cells.
        for tool in ("mcp__fs__create_file", "mcp__sheets__merge_cells", "mcp__chat__send_push_notification",
                     "mcp__git__git_commit"):
            self.assertAllowed(tool, path="a", repo_name="x")

    def test_writes_to_a_protected_branch_are_blocked(self):
        for tool in ("mcp__github__create_or_update_file", "mcp__github__push_files", "mcp__github__delete_file"):
            for branch in ("main", "refs/heads/main", "master", "", None, ["main"]):
                self.assertBlocked(tool, branch=branch, **self.REPO)
            self.assertBlocked(tool, **self.REPO)
            self.assertAllowed(tool, branch="factory/001-x", **self.REPO)
        self.assertBlocked("mcp__git__git_push", repo_path=".")

    def test_off_without_a_config(self):
        (self.repo / "factory.config.json").unlink()
        self.assertAllowed("mcp__github__merge_pull_request", **self.REPO)


class DefaultBranch(GuardTest):
    def blocked(self, branch):
        return self.run_guard("Bash", command=f"git push origin {branch}").returncode == 2

    def configure(self, value):
        self.write("factory.config.json", json.dumps({"commands": {"test": "true"}, "default_branch": value}))

    def test_the_one_in_the_config(self):
        self.configure("trunk")
        self.assertEqual([self.blocked(b) for b in ("trunk", "main", "factory/001-x")], [True, True, False])
        self.assertBlocked("Monitor", command="git push origin trunk")
        self.assertBlocked("Bash", command="bash -c 'git push origin trunk'")
        self.assertBlocked("mcp__github__push_files", owner="o", repo="r", branch="trunk")

    def test_the_one_the_remote_names(self):
        self.git("update-ref", "refs/remotes/origin/develop", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
        self.assertTrue(self.blocked("develop"))

    def test_a_feature_branch_checked_out_is_not_taken_for_it(self):
        self.git("checkout", "-qb", "feature")
        self.assertFalse(self.blocked("feature"))
        self.assertAllowed("Bash", command="git push")

    def test_bad_values_do_not_crash(self):
        self.configure(["trunk"])
        self.assertTrue(self.blocked("main"))
        self.assertAllowed("Bash", command=["git", "push"])
        self.assertAllowed("Monitor", ws={"url": "wss://example.com"})


class Guard(GuardTest):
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


class HooksFromInlineCode(GuardTest):
    def test_running_or_loading_a_hook_is_blocked(self):
        for code in ("import save_verdict", "from record_approval import main", "import json, note_spec",
                     "import importlib; importlib.import_module('save_verdict')",
                     "__import__('record_outcome')", "import runpy; runpy.run_path('x/save_verdict.py')",
                     "import subprocess; subprocess.run(['python3', 'x/record_approval.py'])",
                     "import os; os.system('python3 x/save_verdict.py')",
                     "exec(open('x/note_activity.py').read())"):
            self.assertBlocked("Bash", command=f'python3 -c "{code}"')
        for command in ('python3 -c "$(cat x/save_verdict.py)"', 'python3 -c "$(<x/save_verdict.py)"',
                        'python3 -c "`cat x/save_verdict.py`"', 'python3 <<< "$(head -n 99 x/record_approval.py)"',
                        "python3 -c \"import asyncio; asyncio.create_subprocess_exec('python3', 'save_verdict.py')\"",
                        "python3 - <<'PY'\nfrom x import (\n    save_verdict)\nPY"):
            self.assertBlocked("Bash", command=command)
        self.assertBlocked("Bash", command="node -e \"require('child_process').execSync('python3 save_verdict.py')\"")

    def test_only_naming_a_hook_is_allowed(self):
        edit = ("python3 - <<'PY'\nfrom pathlib import Path\np = Path('docs/gaps.md')\n"
                "p.write_text(p.read_text().replace('old', 'Both run `save_verdict.py`.'))\nPY")
        for command in (edit, "python3 -c \"print('record_approval.py')\""):
            self.assertAllowed("Bash", command=command)


class MergeFromAScript(GuardTest):
    MERGES = {"m.py": "import subprocess\nsubprocess.run(['gh', 'pr', 'merge', '1'])\n",
              "m.sh": "#!/bin/sh\ngh pr merge 1 --squash\n",
              "api.py": "call('PUT', 'repos/a/b/pulls/1/merge')\n",
              "graph.js": "const q = 'mutation { mergePullRequest }'\n"}

    def setUp(self):
        super().setUp()
        for name, text in self.MERGES.items():
            self.write(f"tools/{name}", text)

    def test_running_a_script_that_merges_is_blocked(self):
        for command in ("python3 tools/m.py", "/usr/bin/python3.12 -I tools/m.py", "bash tools/m.sh",
                        "./tools/m.sh", "source tools/m.sh", ". tools/m.sh", "nohup python3 tools/m.py &",
                        "cd tools && python3 m.py", "bash -c 'python3 tools/m.py'", "python3 tools/api.py",
                        "node tools/graph.js"):
            self.assertBlocked("Bash", command=command)

    def test_inline_code_that_merges_is_blocked(self):
        for command in ("python3 -c \"import subprocess; subprocess.run(['gh','pr','merge','1'])\"",
                        "python3 - <<'PY'\nimport os\nos.system('gh pr merge 1')\nPY"):
            self.assertBlocked("Bash", command=command)

    def test_calling_the_merge_api_directly_is_blocked(self):
        for command in ("curl -X PUT https://api.github.com/repos/a/b/pulls/1/merge",
                        "curl -X PUT \"https://api.github.com/repos/a/b/pulls/$N/merge\""):
            self.assertBlocked("Bash", command=command)
        self.assertAllowed("Bash", command="curl https://api.github.com/repos/a/b/pulls/1")

    def test_dropping_the_agent_marker_is_blocked(self):
        for command in ("env -u CLAUDECODE python3 x.py", "unset CLAUDECODE; python3 x.py",
                        "CLAUDECODE= python3 x.py", "env -u CLAUDE_CODE_SESSION_ID sh x.sh"):
            self.assertBlocked("Bash", command=command)

    def test_reading_or_mentioning_a_merge_is_allowed(self):
        for command in ("cat tools/m.py", "git add tools/m.sh", "grep -r merge tools", "echo $CLAUDECODE",
                        "git commit -m 'block gh pr merge'", "python3 -m pytest -q"):
            self.assertAllowed("Bash", command=command)

    def test_running_the_merge_script_is_blocked(self):
        for command in (f"python3 {SCRIPTS / 'merge_change.py'} 001-x",
                        "python3 -c 'from merge_change import merge'"):
            self.assertBlocked("Bash", command=command)

    def test_an_agent_cannot_record_an_outcome(self):
        for command in ('claude -p "/swfactory:outcome 001-x fine"', "echo /outcome 001-x fine | claude -p",
                        f"python3 {SCRIPTS / 'record_outcome.py'}",
                        f'sh "{SCRIPTS / "run_hook.sh"}" record_outcome.py',
                        "python3 -c 'import record_outcome'"):
            self.assertBlocked("Bash", command=command)

    def test_the_factory_scripts_still_run(self):
        hooks = {"record_approval.py", "save_verdict.py", "note_spec.py", "note_activity.py", "record_outcome.py",
                 "merge_change.py", "note_failure.py"}
        for script in sorted(p for p in SCRIPTS.glob("*.py") if p.name not in hooks):
            with self.subTest(script=script.name):
                self.assertAllowed("Bash", command=f'python3 "{script}" 001-x')
        sync = SCRIPTS / "sync.py"
        self.assertAllowed("Bash", command=f'python3 "{sync}"')  # as the new skill runs it


class AgentSession(unittest.TestCase):
    def test_a_marker_variable_or_a_claude_parent_is_an_agent(self):
        self.assertIn("CLAUDECODE", agent_session({"CLAUDECODE": "1"}, lambda: ["zsh"]))
        self.assertIn("claude", agent_session({}, lambda: ["zsh", "/usr/local/bin/claude", "Terminal"]))

    def test_a_person_in_a_terminal_is_not(self):
        self.assertIsNone(agent_session({}, lambda: ["zsh", "login", "Terminal"]))

    def test_it_refuses_when_it_cannot_tell(self):
        self.assertIn("could not check", agent_session({}, lambda: []))

    def test_the_real_parent_chain_can_be_read(self):
        self.assertTrue(ancestor_names())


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

    def logged(self):
        log = (self.repo / ".factory" / "events.jsonl").read_text().splitlines()
        return [json.loads(line)["result"] for line in log if '"verdict"' in line]

    def test_a_report_that_arrives_by_both_routes_is_logged_once(self):
        for event in ("PostToolUse", "SubagentStop"):
            self.verdict("code", self.sha, event=event)
        self.assertEqual(self.logged(), ["pass"])
        self.verdict("code", self.sha, "changes")
        self.assertEqual(self.logged(), ["pass", "changes"])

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
