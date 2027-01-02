"""The strict-mode check, against replies of the shape GitHub gave for the boundary test repository."""
import base64
import copy
import json
import sys
import unittest

from helpers import SCRIPTS, RepoTest

OWNERS = "* @me\n/docs/\n"
RULES = [
    {"type": "pull_request", "ruleset_id": 1, "parameters": {
        "required_approving_review_count": 0, "require_code_owner_review": True,
        "dismiss_stale_reviews_on_push": True}},
    {"type": "required_status_checks", "ruleset_id": 1, "parameters": {
        "strict_required_status_checks_policy": True,
        "required_status_checks": [{"context": "checks", "integration_id": 15368}]}},
]
FILES = ["README.md", ".github/CODEOWNERS", ".github/workflows/ci.yml", "app/a.py", "docs/notes.md",
         "tests/test_a.py", "factory.config.json"]
GH = r'''#!/usr/bin/env python3
import json, os, sys
replies = json.load(open(os.environ["GH_REPLIES"]))
key = " ".join(sys.argv[1:])
if key not in replies:
    sys.exit("HTTP 403: not allowed")
sys.stdout.write(replies[key])
'''


class Strict(RepoTest):
    def setUp(self):
        super().setUp()
        self.write("bin/gh", GH, base=self.temp)
        (self.temp / "bin" / "gh").chmod(0o755)
        self.env.update(PATH=f"{self.temp / 'bin'}:{self.env['PATH']}", GH_REPLIES=str(self.temp / "replies.json"))
        self.login, self.admin, self.scopes, self.bypass = "agent", False, "read:org, repo", "never"
        self.rules, self.owners, self.files, self.errors = copy.deepcopy(RULES), OWNERS, list(FILES), []
        self.status, self.changed = "Logged in to github.com account agent (keyring)\n", {}

    def check(self):
        base = "api repos/{owner}/{repo}"
        ruleset = {} if self.bypass is None else {"current_user_can_bypass": self.bypass}
        headers = "HTTP/2.0 200 OK\n" + ("" if self.scopes is None else f"X-Oauth-Scopes: {self.scopes}\n")
        replies = {
            "api user": json.dumps({"login": self.login}),
            "api -i user": headers + "\n{}",
            base: json.dumps({"default_branch": "main", "permissions": {"admin": self.admin}}),
            f"{base}/rules/branches/main": json.dumps(self.rules),
            f"{base}/rulesets/1": json.dumps(ruleset),
            f"{base}/rulesets/2": json.dumps(ruleset),
            f"{base}/git/trees/main?recursive=1": json.dumps(
                {"tree": [{"path": p, "type": "blob"} for p in self.files]}),
            f"{base}/codeowners/errors": json.dumps({"errors": self.errors}),
            f"{base}/contents/.github/CODEOWNERS?ref=main": json.dumps(
                {"content": base64.b64encode(self.owners.encode()).decode()}),
            "auth status": self.status,
        }
        replies.update(self.changed)
        (self.temp / "replies.json").write_text(json.dumps({k: v for k, v in replies.items() if v is not None}))
        done = self.script("strict.py")
        self.assertEqual(done.returncode, 0, done.stderr)
        states = {}
        for line in done.stdout.split("\n\n")[0].splitlines():
            for state in ("not in place", "in place", "could not check"):
                if line.strip().startswith(state):
                    states[line.strip()[len(state):].split(":")[0].strip()] = state
                    break
        return states, done.stdout

    def assertItem(self, item, state):
        states, out = self.check()
        self.assertEqual(states.get(item), state, out)
        self.assertNotIn("GitHub's side is in place", out)
        return out

    def test_the_tested_setup_is_in_place(self):
        states, out = self.check()
        self.assertEqual({k: v for k, v in states.items() if v != "in place"},
                         {"your own login": "could not check"}, out)
        self.assertIn("GitHub's side is in place", out)
        self.assertIn("can be merged without you: /docs/", out)
        self.assertNotIn("strict mode is on", out.lower())

    def test_an_admin(self):
        self.admin = True
        self.assertItem("account", "not in place")

    def test_the_person_may_be_a_code_owner_but_the_agent_not(self):
        self.owners = "* @agent\n"
        self.admin = True
        self.assertEqual(self.check()[0]["code owners"], "in place")
        self.admin = False
        self.assertItem("code owners", "not in place")

    def test_a_token_that_can_change_workflows_or_does_not_say(self):
        self.scopes = "repo, workflow"
        self.assertItem("token", "not in place")
        for unlisted in (None, ""):
            self.scopes = unlisted
            self.assertItem("token", "could not check")

    def test_each_rule(self):
        for item, rule, name, value in (
                ("code owner review", 0, "require_code_owner_review", False),
                ("stale approvals", 0, "dismiss_stale_reviews_on_push", False),
                ("up to date", 1, "strict_required_status_checks_policy", False),
                ("checks job", 1, "required_status_checks", [{"context": "checks"}])):
            with self.subTest(item=item):
                self.rules = copy.deepcopy(RULES)
                self.rules[rule]["parameters"][name] = value
                self.assertItem(item, "not in place")
        self.rules = []
        self.assertItem("pull request", "not in place")

    def test_two_rulesets_together_are_enough(self):
        self.rules[1]["ruleset_id"] = 2
        self.assertIn("GitHub's side is in place", self.check()[1])

    def test_required_approvals_are_mentioned(self):
        self.rules[0]["parameters"]["required_approving_review_count"] = 1
        self.assertIn("every change waits for a person", self.check()[1])

    def test_bypass(self):
        for answer, state in (("always", "not in place"), ("pull_requests_only", "not in place"),
                              (None, "could not check")):
            self.bypass = answer
            self.assertItem("no bypass", state)

    def test_code_owners(self):
        for owners, state in (("/app/ @me\n", "not in place"), ("* @me\n* \n", "could not check"),
                              ("* @agent\n", "not in place"), ("* @me\n/tests/\n", "not in place"),
                              ("* @me\n/.github/\n", "not in place"), ("* @me\napp/\n", "in place"),
                              ("* @me\n*.py\n", "could not check"), ("* @org/team\n", "could not check")):
            with self.subTest(owners=owners):
                self.owners = owners
                self.assertEqual(self.check()[0]["code owners"], state)
        self.owners, self.errors = OWNERS, [{"line": 1}]
        self.assertItem("code owners", "not in place")
        self.errors, self.files = [], ["app/a.py"]
        self.assertItem("code owners", "not in place")

    def test_a_folder_owned_again_is_not_open(self):
        self.owners = "* @me\n/app/\n/app/auth/ @me\n"
        self.files = FILES + ["app/auth/a.py"]
        self.assertEqual(self.check()[0]["code owners"], "in place")

    def test_another_login_on_this_machine(self):
        self.status += "Logged in to github.com account me (keyring)\n"
        states, out = self.check()
        self.assertEqual(states["your own login"], "not in place", out)

    def test_nothing_unread_reads_as_in_place(self):
        base = "api repos/{owner}/{repo}"
        for key, item in (("api -i user", "token"), (f"{base}/rules/branches/main", "branch rules"),
                          (f"{base}/rulesets/1", "no bypass"), (f"{base}/codeowners/errors", "code owners"),
                          ("api user", "GitHub"), (base, "GitHub")):
            for reply in (None, "not json", "{}"):
                if key == "api -i user" and reply:
                    continue
                if reply == "{}" and item == "no bypass":
                    continue  # the missing field, tested above
                with self.subTest(key=key, reply=reply):
                    self.changed = {key: reply}
                    self.assertItem(item, "could not check")

    def test_without_gh(self):
        (self.temp / "bin" / "gh").write_text("#!/bin/sh\nexit 127\n")
        self.assertItem("GitHub", "could not check")

    def test_the_guard_lets_it_run(self):
        event = {"cwd": str(self.repo), "tool_name": "Bash",
                 "tool_input": {"command": f'python3 "{SCRIPTS / "strict.py"}"'}}
        self.assertEqual(self.script("guard.py", event=event).returncode, 0)


if __name__ == "__main__":
    unittest.main()
