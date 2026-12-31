"""Criteria that only a person can check: the change can be tried, and never merges itself."""
import unittest

from helpers import RepoTest

PASS = {"id": "AC-1", "met": True, "evidence": "e"}
TRY = "Stop the server.\nThe banner appears."


def unchecked(number=2, person_check=TRY):
    return {"id": f"AC-{number}", "met": False, "evidence": "e", "person_check": person_check}


class PersonChecks(RepoTest):
    def reviewed(self, *criteria, verdict="escalate", **extra):
        self.start()
        sha = self.build()
        self.check()
        self.pass_all(sha, ("security", "code"))
        self.verdict("approver", sha, verdict, criteria=list(criteria), **extra)
        return self.gate()

    def test_the_change_can_be_tried_and_a_person_decides(self):
        result = self.reviewed(PASS, unchecked())
        self.assertTrue(result["test"]["ready"], result["test"]["why_not"])
        self.assertEqual(result["result"], "needs human")
        self.assertIn("a person has to check AC-2", result["reasons"])
        report = (self.run_dir / "result.md").read_text()
        self.assertIn("## Check these yourself\n\n- AC-2: Stop the server. The banner appears.", report)
        self.assertNotIn("banner", (self.run_dir / "status.json").read_text())

    def test_a_pass_verdict_still_needs_the_person(self):
        result = self.reviewed(PASS, unchecked(), verdict="pass")
        self.assertEqual(result["result"], "needs human")

    def assertNotReady(self, *criteria, **extra):
        result = self.reviewed(*criteria, **extra)
        self.assertFalse(result["test"]["ready"])

    def test_another_unmet_criterion_is_not_ready(self):
        self.assertNotReady(unchecked(), {"id": "AC-3", "met": False, "evidence": "e"})

    def test_a_blank_check_is_not_one(self):
        self.assertNotReady(PASS, unchecked(person_check="  "))

    def test_a_blocking_finding_is_still_not_ready(self):
        self.assertNotReady(unchecked(), findings=[{"severity": "blocking", "file": "a", "line": 1, "message": "m"}])

    def test_an_odd_id_is_not_repeated(self):
        result = self.reviewed(PASS, {"id": "secret words", "met": False, "evidence": "e", "person_check": "x"})
        self.assertIn("a person has to check a criterion", result["reasons"])


if __name__ == "__main__":
    unittest.main()
