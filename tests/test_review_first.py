import json
import re
import signal
import socket
import subprocess
import sys
import unittest
import urllib.request

from helpers import SCRIPTS, RepoTest

sys.path.insert(0, str(SCRIPTS))
from preview import outside_address  # noqa: E402


class ReadyTest(RepoTest):
    def built(self, path="app/feature.py", text="NEW = 2\n"):
        self.start()
        sha = self.build(path, text)
        self.assertEqual(self.check().returncode, 0)
        return sha

    def assertReady(self, result):
        self.assertEqual(self.gate()["result"], result)
        self.assertEqual(self.gate()["test"]["why_not"], [])
        self.assertTrue(self.gate()["test"]["ready"])

    def assertNotReady(self, text):
        test = self.gate()["test"]
        self.assertFalse(test["ready"])
        self.assertIn(text, "\n".join(test["why_not"]))


class Unsure(ReadyTest):
    def test_an_unsure_build_is_reviewed_but_never_would_merge(self):
        sha = self.built()
        self.builder(f"Committed {sha}.\n\nUNSURE: AC-1 on Windows.")
        self.pass_all(sha)
        self.assertEscalates("the builder was unsure")
        self.assertReady("needs human")

    def test_every_way_of_writing_the_line(self):
        sha = self.built()
        for line in ("UNSURE - x", "- UNSURE: x", "**UNSURE:** x", "## UNSURE"):
            (self.run_dir / "builder.json").unlink()
            self.builder(f"{sha}\n{line}", event="PostToolUse")
            self.assertEscalates("the builder was unsure")

    def test_the_word_inside_a_sentence_is_not_a_flag(self):
        sha = self.built()
        self.builder(f"{sha}: nothing I am UNSURE about.")
        self.pass_all(sha)
        self.assertReady("would merge")

    def test_a_later_round_does_not_clear_it(self):
        sha = self.built()
        self.builder(f"{sha}\nUNSURE: x")
        self.pass_all(self.build(text="NEW = 3\n"))
        self.assertEscalates("the builder was unsure")

    def test_unsure_without_a_commit_still_counts(self):
        self.start()
        self.builder("UNSURE: ruff is not installed.")
        sha = self.build()
        self.check()
        self.pass_all(sha)
        self.assertEscalates("the builder was unsure")

    def test_no_report_for_the_commit_needs_a_person(self):
        self.start()
        self.write("app/x.py", "x = 1\n", base=self.tree)
        sha = self.commit("unreported", cwd=self.tree)
        self.check()
        self.pass_all(sha)
        self.assertEscalates("no builder report was recorded for this commit")


class Ready(ReadyTest):
    def test_an_escalated_change_can_be_tested(self):
        sha = self.built("app/auth.py")
        self.pass_all(sha, reviewers=("code", "approver"))
        self.verdict("security", sha, "escalate")
        self.assertReady("needs human")

    def test_an_earlier_escalation_is_not_forgotten(self):
        sha = self.built()
        self.verdict("security", sha, "escalate")
        self.pass_all(self.build(text="NEW = 3\n"))
        self.check()
        self.pass_all(self.git("rev-parse", "HEAD", cwd=self.tree))
        self.assertEscalates("the security reviewer escalated in round 1")

    def test_changes_are_not_ready(self):
        sha = self.built()
        self.pass_all(sha, reviewers=("security", "approver"))
        self.verdict("code", sha, "changes")
        self.assertNotReady("code verdict is changes")

    def test_a_blocking_finding_is_not_ready_even_in_an_escalation(self):
        sha = self.built()
        self.pass_all(sha, reviewers=("code", "approver"))
        self.verdict("security", sha, "escalate", findings=[{"severity": "blocking"}])
        self.assertNotReady("blocking finding")

    def test_a_missing_reviewer_is_not_ready(self):
        self.pass_all(self.built(), reviewers=("security", "code"))
        self.assertNotReady("no approver verdict")

    def test_an_unmet_criterion_is_not_ready_even_when_the_approver_escalates(self):
        sha = self.built()
        self.pass_all(sha, reviewers=("security", "code"))
        self.verdict("approver", sha, "escalate", criteria=[{"id": "AC-1", "met": False}])
        self.assertNotReady("did not confirm every acceptance criterion")

    def test_a_new_commit_or_an_edit_is_not_ready(self):
        self.pass_all(self.built())
        self.write("app/feature.py", "NEW = 4\n", base=self.tree)
        self.assertNotReady("uncommitted changes")
        self.commit("more", cwd=self.tree)
        self.assertNotReady("no check results")

    def test_the_report_says_whether_to_test(self):
        self.pass_all(self.built())
        self.assertIn("Test: reviewed and ready, but the config has no preview", self.script("gate.py", "001-x").stdout)

    def test_a_formatter_comment_is_not_a_skipped_test(self):
        self.pass_all(self.built("tests/test_fmt.py", "def test_x():\n    assert [1]  # fmt: skip\n"))
        self.assertEqual(self.gate()["result"], "would merge")

    def test_a_real_skip_beside_a_formatter_comment_is_still_caught(self):
        self.pass_all(self.built("tests/test_fmt.py", "def test_x():\n    pytest.skip('x')  # fmt: skip\n"))
        self.assertEscalates("a test skip was added")

    def test_the_builder_record_is_protected(self):
        for command in ("echo {} > .factory/001-x/builder.json", "rm .factory/001-x/builder.json"):
            done = self.script("guard.py", event={"cwd": str(self.repo), "tool_name": "Bash",
                                                  "tool_input": {"command": command}})
            self.assertEqual(done.returncode, 2, command)


SERVE = f"env > env.txt; exec {sys.executable} -m http.server {{port}} --bind "


class PreviewTest(ReadyTest):
    def preview(self):
        app = subprocess.Popen([sys.executable, str(SCRIPTS / "preview.py"), "001-x"], cwd=self.repo,
                               env=self.env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(app.stdout.close)
        self.addCleanup(app.wait)
        self.addCleanup(app.send_signal, signal.SIGTERM)
        return app

    def ready(self):
        self.pass_all(self.built("page.txt", "reviewed\n"))


class Preview(PreviewTest):
    config = {"commands": {"test": "true"}, "preview": SERVE + "127.0.0.1"}

    def test_serves_the_reviewed_commit_and_cleans_up(self):
        self.ready()
        self.env["API_TOKEN"] = "not-for-the-app"
        app = self.preview()
        seen = []
        for line in app.stdout:
            seen.append(line)
            if line.startswith("Stop with"):
                break
        out = "".join(seen)
        url = re.search(r"Test link: (\S+)", out).group(1)
        self.assertIn(self.git("rev-parse", "HEAD", cwd=self.tree), out)
        self.assertEqual(urllib.request.urlopen(url + "page.txt").read(), b"reviewed\n")
        self.assertNotIn(b"API_TOKEN", urllib.request.urlopen(url + "env.txt").read())
        app.send_signal(signal.SIGTERM)
        self.assertEqual(app.wait(timeout=20), 0)
        self.assertFalse((self.run_dir / "preview").exists())
        self.assertEqual(self.git("status", "--porcelain", cwd=self.tree), "")
        port = int(url.rsplit(":", 1)[1].strip("/"))
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=1)

    def test_refuses_what_is_not_reviewed(self):
        self.built("page.txt", "x\n")
        done = self.script("preview.py", "001-x")
        self.assertEqual(done.returncode, 1)
        self.assertIn("not ready to test", done.stderr)
        self.assertFalse((self.run_dir / "preview").exists())


class OpenToTheNetwork(PreviewTest):
    config = {"commands": {"test": "true"}, "preview": SERVE + "0.0.0.0"}

    @unittest.skipUnless(outside_address(), "this machine has no other address")
    def test_is_stopped(self):
        self.ready()
        done = self.script("preview.py", "001-x")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("others on your network", done.stderr)
        self.assertNotIn("Test link:", done.stdout)


class PullRequestBody(ReadyTest):
    config = {"commands": {"test": "true"}, "pr": True, "preview": "serve {port}"}

    def test_holds_no_path_from_this_machine(self):
        origin = self.temp / "origin.git"
        self.git("init", "-q", "--bare", str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.write("bin/gh", '#!/bin/sh\ncase "$*" in\n'
                   '  "pr view"*headRefOid*) printf \'{"url":"u","headRefOid":"%s"}\' "$(git rev-parse HEAD)";;\n'
                   '  "pr view"*) echo \'{"url":"u"}\';;\nesac\n', base=self.temp)
        (self.temp / "bin" / "gh").chmod(0o755)
        self.env["PATH"] = f"{self.temp / 'bin'}:{self.env['PATH']}"
        self.pass_all(self.built())
        done = self.script("publish.py", "001-x")
        self.assertIn("preview.py", done.stdout, done.stderr)
        body = (self.run_dir / "pr-body.md").read_text()
        self.assertIn("- Test: ready", body)
        for private in ("preview.py", str(SCRIPTS), str(self.temp)):
            self.assertNotIn(private, body)


class AppFromTheVenv(PreviewTest):
    config = {"commands": {"test": "true"}, "preview": "serveit {port}"}

    def test_is_found_without_being_activated(self):
        self.write(".venv/bin/serveit", f'#!/bin/sh\nexec {sys.executable} -m http.server "$1" --bind 127.0.0.1\n')
        (self.repo / ".venv" / "bin" / "serveit").chmod(0o755)
        self.write(".venv/pyvenv.cfg", "home = /usr\n")
        self.write(".git/info/exclude", ".venv/\n")
        self.ready()
        app = self.preview()
        self.assertIn("Test link:", "".join(app.stdout.readline() for _ in range(2)))


class AppThatStops(PreviewTest):
    config = {"commands": {"test": "true"}, "preview": "test -t 1 && echo {port}"}

    def test_says_how_to_run_it_in_a_terminal(self):
        self.ready()
        done = self.script("preview.py", "001-x")
        self.assertEqual(done.returncode, 1)
        self.assertIn("run this in your own", done.stderr)
        self.assertFalse((self.run_dir / "preview").exists())


if __name__ == "__main__":
    unittest.main()
