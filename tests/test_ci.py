"""Both workflows, this repository's and the one init writes, are hardened the same way."""
import re
import unittest

from helpers import ROOT

WORKFLOWS = {name: (ROOT / name).read_text()
             for name in (".github/workflows/ci.yml", "core/templates/factory-ci.yml")}
CODEQL = (ROOT / ".github/workflows/codeql.yml").read_text()
USES = re.compile(r"uses:\s*(\S+?)@(.*)")


class Hardened(unittest.TestCase):
    def test_every_action_is_pinned_to_a_commit_and_says_which_version(self):
        for name, text in {**WORKFLOWS, "codeql": CODEQL}.items():
            found = USES.findall(text)
            self.assertTrue(found, name)
            for action, ref in found:
                self.assertRegex(ref, r"^[0-9a-f]{40} # v\d+\.\d+\.\d+$", f"{name}: {action}")

    def test_both_use_the_same_commit_of_an_action(self):
        # Dependabot does not look at the template, so this is what notices when they drift.
        pins = {}
        for text in WORKFLOWS.values():
            for action, ref in USES.findall(text):
                pins.setdefault(action, set()).add(ref)
        self.assertEqual({action: refs for action, refs in pins.items() if len(refs) > 1}, {})

    def test_the_gitleaks_download_is_checked_before_it_is_unpacked(self):
        sums = set()
        for name, text in WORKFLOWS.items():
            download, check, unpack = (text.index(part) for part in ("curl ", "sha256sum -c -", "tar -xzf"))
            self.assertTrue(download < check < unpack, name)
            sums.add(re.search(r'echo "([0-9a-f]{64})  ', text).group(1))
            self.assertNotRegex(text, r"curl [^\n]*\|")
        self.assertEqual(len(sums), 1)

    def test_no_credentials_are_left_behind_and_old_runs_are_cancelled(self):
        for name, text in WORKFLOWS.items():
            self.assertIn("persist-credentials: false", text, name)
            self.assertIn("contents: read", text, name)
            self.assertIn("cancel-in-progress: true", text, name)
            # The ruleset and the merge script look for a job with this name.
            jobs = re.findall(r"^  ([\w-]+):$", text.split("\njobs:\n")[1], re.MULTILINE)
            # The template has that job alone; this repository also tests other versions.
            self.assertEqual(jobs, ["checks"] if "template" in name else ["checks", "compatibility"], name)


if __name__ == "__main__":
    unittest.main()
