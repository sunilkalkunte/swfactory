import subprocess
import sys
import unittest

from helpers import SCRIPTS, RepoTest


class NewId(RepoTest):
    def next(self, slug="thing"):
        done = self.script("new_id.py", slug)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_the_first_and_the_next(self):
        self.assertEqual(self.next(), "001-thing")
        # Given out, with no folder yet: not given out again.
        self.assertEqual(self.next(), "002-thing")

    def test_it_follows_the_folders_already_there(self):
        self.write(".factory/007-a/spec.md", "x")
        self.write(".factory/007-b/spec.md", "x")
        self.assertEqual(self.next(), "008-thing")

    def test_sessions_at_the_same_time_get_different_numbers(self):
        running = [subprocess.Popen([sys.executable, str(SCRIPTS / "new_id.py"), "thing"], cwd=self.repo,
                                    env=self.env, stdout=subprocess.PIPE, text=True) for _ in range(8)]
        self.assertEqual(len({app.communicate()[0] for app in running}), 8)

    def test_a_slug_cannot_leave_the_folder(self):
        for slug in ("../x", "A", "a b", ""):
            with self.subTest(slug=slug):
                self.assertEqual(self.script("new_id.py", slug).returncode, 2)

    def test_the_guard_lets_the_new_skill_run_it(self):
        command = f'python3 "{SCRIPTS / "new_id.py"}" task-board'
        done = self.script("guard.py", event={"cwd": str(self.repo), "tool_name": "Bash",
                                              "tool_input": {"command": command}})
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
