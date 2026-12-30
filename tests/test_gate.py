import json
import unittest

from helpers import RepoTest


class Gate(RepoTest):
    def built(self, path="app/feature.py", text="NEW = 2\n"):
        self.start()
        sha = self.build(path, text)
        self.assertEqual(self.check().returncode, 0)
        return sha

    def test_clean_feature_would_merge(self):
        self.pass_all(self.built())
        result = self.gate()
        self.assertEqual((result["result"], result["reasons"]), ("would merge", []))

    def test_missing_verdict(self):
        self.pass_all(self.built(), reviewers=("code", "approver"))
        self.assertEscalates("no security verdict")

    def test_changes_verdict(self):
        sha = self.built()
        self.pass_all(sha, reviewers=("code", "approver"))
        self.verdict("security", sha, "changes")
        self.assertEscalates("security verdict is changes")

    def test_new_commit_voids_old_verdicts(self):
        self.pass_all(self.built())
        self.build(text="NEW = 3\n")
        self.assertEscalates("no check results for the current commit")
        self.check()
        self.assertEscalates("no security verdict")

    def test_auth_file_escalates(self):
        self.pass_all(self.built("app/auth.py"))
        self.assertEscalates("touches authentication")

    def test_workflow_file_escalates(self):
        self.pass_all(self.built(".github/workflows/x.yml", "on: push\n"))
        self.assertEscalates("touches .github or .claude")

    def test_new_dependency_escalates(self):
        self.pass_all(self.built("requirements.txt", "requests\n"))
        self.assertEscalates("dependency may have been added")

    def test_too_many_lines(self):
        self.pass_all(self.built(text="x = 1\n" * 401))
        self.assertEscalates("401 lines of production code")

    def test_test_lines_do_not_count(self):
        self.pass_all(self.built("tests/test_big.py", "def test_x():\n" + "    assert 1\n" * 500))
        self.assertEqual(self.gate()["result"], "would merge")

    def test_weakened_test_escalates(self):
        self.pass_all(self.built("tests/test_main.py", "def test_value():\n    assert 1\n"))
        self.assertEscalates("tests or assertions were removed")

    def test_skipped_test_escalates(self):
        self.pass_all(self.built("tests/test_skip.py", "@pytest.mark.skip\ndef test_x():\n    assert 1\n"))
        self.assertEscalates("a test skip was added")

    def test_ui_change_needs_the_ux_verdict(self):
        sha = self.built("app/templates/x.html", "<p></p>\n")
        self.pass_all(sha)
        self.assertEscalates("no ux verdict")
        self.verdict("ux", sha)
        self.assertEqual(self.gate()["result"], "would merge")

    def test_unmet_criterion(self):
        sha = self.built()
        self.pass_all(sha, reviewers=("security", "code"))
        self.verdict("approver", sha, criteria=[{"id": "AC-1", "met": False, "evidence": "e"}])
        self.assertEscalates("did not confirm every acceptance criterion")

    def test_failed_checks_cannot_be_overruled(self):
        self.start()
        sha = self.build("broken", "x\n")
        self.check()
        self.pass_all(sha)
        self.assertEscalates("checks failed: test")

    def test_spec_changed_during_the_build(self):
        self.pass_all(self.built())
        spec = self.run_dir / "spec.md"
        spec.write_text(spec.read_text().replace("it works", "anything"))
        self.assertEscalates("changed after it was approved")


class ConfiguredReviewer(RepoTest):
    config = {"commands": {"test": "true"}, "reviewers": {"security": ["builtin", "semgrep"]},
              "limits": {"max_changed_lines": 9999}}

    def test_unavailable_reviewer_escalates_and_config_cannot_loosen_limits(self):
        self.start()
        sha = self.build(text="x = 1\n" * 401)
        self.check()
        self.pass_all(sha)
        self.assertEscalates("semgrep is not available")
        self.assertEscalates("the limit is 400")


class Publish(RepoTest):
    config = {"commands": {"test": "test ! -f broken"}, "pr": True}

    def setUp(self):
        super().setUp()
        origin = self.temp / "origin.git"
        self.git("init", "-q", "--bare", str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "origin", "main")
        self.log = self.temp / "gh.log"
        fake = self.temp / "bin" / "gh"
        self.write("bin/gh", '#!/bin/sh\necho "$@" >> "$GH_LOG"\n'
                   'case "$1 $2 $*" in\n'
                   '  "pr checks"*) exit ${CI_EXIT:-0};;\n'
                   '  "pr view"*headRefOid*) printf \'{"url":"u","headRefOid":"%s"}\' "$(git rev-parse HEAD)";;\n'
                   '  "pr view"*) exit 1;;\n'
                   'esac\n', base=self.temp)
        fake.chmod(0o755)
        self.env.update(PATH=f"{fake.parent}:{self.env['PATH']}", GH_LOG=str(self.log))

    def built(self, path="app/feature.py"):
        self.start()
        sha = self.build(path, "x = 2\n")
        self.check()
        return sha

    def test_opens_a_pull_request_and_never_merges(self):
        self.pass_all(self.built())
        done = self.script("publish.py", "001-x")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        calls = self.log.read_text()
        self.assertIn("pr create --head factory/001-x --base main", calls)
        self.assertNotIn("pr merge", calls)
        self.assertTrue(self.git("ls-remote", "origin", "factory/001-x"))

    def test_red_ci_is_labelled(self):
        self.pass_all(self.built())
        self.env["CI_EXIT"] = "1"
        self.assertEqual(self.script("publish.py", "001-x").returncode, 1)
        self.assertIn("--add-label needs-human", self.log.read_text())

    def test_failed_checks_are_never_pushed(self):
        self.pass_all(self.built("broken"))
        done = self.script("publish.py", "001-x")
        self.assertIn("not pushed", done.stderr)
        self.assertFalse(self.git("ls-remote", "origin", "factory/001-x"))


class PublishOff(RepoTest):
    def test_nothing_is_pushed_without_pr_true(self):
        self.start()
        self.pass_all(self.build())
        done = self.script("publish.py", "001-x")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("No pull request", done.stdout)


if __name__ == "__main__":
    unittest.main()
