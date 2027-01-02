import json
import shutil
import unittest

from helpers import SPEC, RepoTest


class Start(RepoTest):
    def test_refuses_a_draft_spec(self):
        self.write(".factory/001-x/spec.md", SPEC)
        done = self.script("checks.py", "start", "001-x")
        self.assertEqual(done.returncode, 2)
        self.assertIn("not approved", done.stderr)

    def test_refuses_a_status_changed_by_hand(self):
        self.write(".factory/001-x/spec.md", SPEC.replace("draft", "approved"))
        self.assertIn("no approval was recorded", self.script("checks.py", "start", "001-x").stderr)

    def test_refuses_a_spec_changed_after_approval(self):
        self.write(".factory/001-x/spec.md", SPEC)
        self.approve()
        spec = self.run_dir / "spec.md"
        spec.write_text(spec.read_text().replace("it works", "it does anything"))
        self.assertIn("changed after", self.script("checks.py", "start", "001-x").stderr)

    def test_no_approval_is_recorded_with_open_questions(self):
        self.write(".factory/001-x/spec.md", SPEC.replace("\nNone\n", "\n- which colour?\n"))
        self.approve()
        self.assertFalse((self.run_dir / "approval.json").exists())

    def test_rejects_an_id_that_leaves_the_folder(self):
        self.assertEqual(self.script("checks.py", "start", "../x").returncode, 2)


class Run(RepoTest):
    def test_passes_and_records_the_commit(self):
        self.start()
        sha = self.build()
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        saved = json.loads((self.run_dir / "round-1" / "checks.json").read_text())
        self.assertEqual((saved["sha"], saved["passed"]), (sha, True))

    def test_the_saved_diff_keeps_a_lone_carriage_return(self):
        self.start()
        self.build("app/feature.py", "A = 'x\ry'\n")
        self.assertEqual(self.check().returncode, 0)
        self.assertIn(b"+A = 'x\ry'\n", (self.run_dir / "round-1" / "diff.patch").read_bytes())

    def test_a_failing_command_fails(self):
        self.start()
        self.build("broken", "x\n")
        done = self.check()
        self.assertEqual(done.returncode, 1)
        self.assertEqual(json.loads(done.stdout)["failed"], ["test"])

    def test_a_secret_fails(self):
        self.start()
        # Built from parts so that this file holds no string that looks like a key.
        token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
        self.build("app/key.py", f'GITHUB_TOKEN = "{token}"\n')
        done = self.check()
        self.assertEqual(json.loads(done.stdout)["failed"], ["secret scan"], done.stdout)

    def test_a_missing_tool_fails(self):
        self.start()
        self.build()
        self.env["PATH"] = str(self.temp / "bin")
        (self.temp / "bin").mkdir()
        for tool in ("git", "sh"):
            (self.temp / "bin" / tool).symlink_to(shutil.which(tool))
        done = self.check()
        self.assertIn("secret scan", json.loads(done.stdout)["failed"])

    def test_uncommitted_changes_stop_it(self):
        self.start()
        self.build()
        self.write("app/loose.py", "x = 1\n", base=self.tree)
        self.assertEqual(self.check().returncode, 2)

    def test_the_builder_cannot_change_the_commands(self):
        self.start()
        self.write("broken", "x\n", base=self.tree)
        self.build("factory.config.json", json.dumps({"commands": {"test": "true"}}))
        self.assertEqual(self.check().returncode, 1)

    def test_the_same_commit_is_not_checked_twice(self):
        self.start()
        self.build("broken", "x\n")
        self.assertEqual(self.check().returncode, 1)
        saved = (self.run_dir / "round-1" / "checks.json").read_text()
        done = self.check()
        self.assertEqual(done.returncode, 2)
        self.assertIn("no new commit", done.stderr)
        self.assertEqual((self.run_dir / "round-1" / "checks.json").read_text(), saved)

    def test_a_fourth_round_is_refused(self):
        self.start()
        for number in range(1, 4):
            self.build(text=f"NEW = {number}\n")
            self.assertEqual(self.check().returncode, 0)
        self.build(text="NEW = 4\n")
        done = self.check()
        self.assertEqual(done.returncode, 2)
        self.assertIn("rounds are used up", done.stderr)


if __name__ == "__main__":
    unittest.main()
