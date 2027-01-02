"""What counts as an approval."""
import json
import unittest

from helpers import SCRIPTS, SPEC, RepoTest

import sys
sys.path.insert(0, str(SCRIPTS))
from approvals import approval_problem, github_approvals  # noqa: E402


def review(state, sha="abc", login="me", kind="User"):
    return {"state": state, "commit_id": sha, "user": {"login": login, "type": kind}, "submitted_at": "t"}


class SpecApproval(RepoTest):
    def approved(self):
        self.write(".factory/001-x/spec.md", SPEC)
        self.approve()
        return json.loads((self.run_dir / "approval.json").read_text())

    def test_records_who_what_from_where_and_when(self):
        self.git("config", "user.name", "Ada")
        self.git("config", "user.email", "ada@example.com")
        record = self.approved()
        self.assertEqual((record["by"], record["base"]), ("Ada", self.git("rev-parse", "HEAD")))
        self.assertTrue(record["at"])
        self.assertNotIn("ada@example.com", json.dumps(record))

    def test_a_changed_spec_needs_approving_again(self):
        self.approved()
        spec = self.run_dir / "spec.md"
        spec.write_text(spec.read_text() + "\n- AC-2: more\n")
        self.assertIn("changed", approval_problem(self.repo, "001-x"))

    def test_an_older_record_and_a_moved_base_still_count(self):
        record = self.approved()
        (self.run_dir / "approval.json").write_text(json.dumps({k: record[k] for k in ("id", "hash", "at")}))
        self.write("app/other.py", "X = 1\n")
        self.commit("moved on")
        self.assertIsNone(approval_problem(self.repo, "001-x"))

    def test_a_forged_file_is_not_told_apart(self):
        """The known limit: only a review on GitHub is out of a script's reach."""
        record = self.approved()
        (self.run_dir / "approval.json").write_text(json.dumps({"id": "001-x", "hash": record["hash"]}))
        self.assertIsNone(approval_problem(self.repo, "001-x"))


class MergeApproval(unittest.TestCase):
    def test_only_an_approval_of_the_exact_commit_counts(self):
        self.assertEqual([a["by"] for a in github_approvals([review("APPROVED")], "abc")], ["me"])
        self.assertEqual(github_approvals([review("APPROVED", sha="old")], "abc"), [])

    def test_a_later_refusal_or_dismissal_takes_it_away_and_a_comment_does_not(self):
        for later in ("CHANGES_REQUESTED", "DISMISSED"):
            self.assertEqual(github_approvals([review("APPROVED"), review(later)], "abc"), [], later)
        self.assertTrue(github_approvals([review("APPROVED"), review("COMMENTED")], "abc"))

    def test_a_bot_does_not_count(self):
        self.assertEqual(github_approvals([review("APPROVED", kind="Bot")], "abc"), [])


if __name__ == "__main__":
    unittest.main()
