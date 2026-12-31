"""The checks see only basic variables and the ones the config names."""
import json
import shutil
import unittest

from helpers import SPEC, RepoTest

SEE = 'test -z "$SECRET" && test "$CLAUDECODE" = 1'


class Limited(RepoTest):
    config = {"commands": {"test": SEE}}

    def setUp(self):
        super().setUp()
        self.env.update(SECRET="hunter2", CLAUDECODE="1")

    def configure(self, **config):
        self.write("factory.config.json", json.dumps({"commands": {"test": SEE}, **config}))
        self.commit("config")

    def begin(self):
        self.write(".factory/001-x/spec.md", SPEC)
        self.approve()
        return self.script("checks.py", "start", "001-x")

    def checked(self):
        self.build()
        done = self.check()
        return done, json.loads((self.run_dir / "round-1" / "checks.json").read_text())

    def test_an_unnamed_variable_is_not_there(self):
        self.begin()
        done, checks = self.checked()
        self.assertEqual(done.returncode, 0, checks["results"][0]["output"])
        self.assertNotIn("note", checks)

    def test_a_named_one_is_and_a_failure_says_how_to_add_one(self):
        self.configure(env=["SECRET"])
        self.assertNotIn("Note:", self.begin().stderr)
        done, checks = self.checked()
        self.assertEqual(done.returncode, 1)
        self.assertIn('"env"', checks["note"])
        self.assertIn('"env"', json.loads(done.stdout)["note"])

    def test_a_repository_from_before_is_told_when_a_build_starts(self):
        self.assertIn("Note: Checks see only", self.begin().stderr)

    def test_a_change_cannot_name_its_own_variables(self):
        self.begin()
        self.write("factory.config.json", json.dumps({"commands": {"test": SEE}, "env": ["SECRET"]}), base=self.tree)
        done, _ = self.checked()
        self.assertEqual(done.returncode, 0)

    def test_a_name_that_is_not_set_stops_before_anything_is_made(self):
        self.configure(env=["NOT_SET_HERE"])
        done = self.begin()
        self.assertEqual(done.returncode, 2)
        self.assertIn("NOT_SET_HERE", done.stderr)
        self.assertFalse(self.tree.exists())

    def test_a_name_unset_during_a_build_costs_no_round(self):
        self.configure(env=["SECRET"])
        self.begin()
        self.build()
        del self.env["SECRET"]
        self.assertEqual(self.check().returncode, 2)
        self.assertFalse((self.run_dir / "round-1").exists())

    def test_values_are_refused_without_being_repeated(self):
        for env in ("SECRET", {"SECRET": "hunter2"}, ["SECRET=hunter2"], [1]):
            with self.subTest(env=env):
                self.configure(env=env)
                done = self.begin()
                self.assertEqual(done.returncode, 2)
                self.assertIn('"env" must be a list', done.stderr)
                self.assertNotIn("hunter2", done.stderr + done.stdout)
                shutil.rmtree(self.run_dir)

    def test_the_documented_recovery_gives_a_fresh_first_round(self):
        self.configure(commands={"test": 'test -n "$SECRET"'})
        self.begin()
        self.assertEqual(self.checked()[0].returncode, 1)
        self.configure(commands={"test": 'test -n "$SECRET"'}, env=["SECRET"])
        self.git("worktree", "remove", str(self.tree))
        self.git("branch", "-qD", "factory/001-x")
        for path in self.run_dir.iterdir():
            if path.name not in ("spec.md", "approval.json"):
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        done = self.script("checks.py", "start", "001-x")
        self.assertEqual(done.returncode, 0, done.stderr)
        done, _ = self.checked()
        self.assertEqual((done.returncode, json.loads(done.stdout)["round"]), (0, 1))


if __name__ == "__main__":
    unittest.main()
