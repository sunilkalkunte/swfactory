import json
import shutil
import subprocess
import sys
import unittest

from helpers import ROOT, SPEC, RepoTest
from test_status import EVENT, STATUS, problems

SCRIPTS = ROOT / "plugin" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from common import spec_risk  # noqa: E402

# A GitHub that keeps its answers in files beside the log, and merges by squashing the branch into a bare origin.
GH = r'''#!/bin/sh
echo "$@" >> "$GH_DIR/log"
answer() { if [ -f "$GH_DIR/$1" ]; then cat "$GH_DIR/$1"; else echo "$2"; fi; }
head() { git rev-parse HEAD; }
base() { git --git-dir="$GH_DIR/../origin.git" rev-parse main; }
case "$*" in
  "repo view"*) if [ -f "$GH_DIR/visibility" ]; then printf '{"visibility":"%s"}' "$(cat "$GH_DIR/visibility")"; else exit 1; fi;;
  "pr create"*) touch "$GH_DIR/created";;
  "pr checks"*) exit 0;;
  "pr view"*state,headRefOid,baseRefName,mergeCommit*) cat "$GH_DIR/now";;
  "pr list"*) if [ -f "$GH_DIR/list" ]; then cat "$GH_DIR/list"; else exit 1; fi;;
  "pr view"*mergeStateStatus*) answer mergestate '{"mergeStateStatus":"UNKNOWN"}';;
  "api "*pulls/*/reviews*) answer reviews nothing;;
  "pr view"*mergeCommit*) printf '{"mergeCommit":{"oid":"%s"}}' "$(base)";;
  "pr view"*baseRefName*) answer pr "{\"state\":\"OPEN\",\"headRefOid\":\"$(head)\",\"baseRefName\":\"main\"}";;
  "pr view"*headRefOid*) printf '{"url":"u","headRefOid":"%s"}' "$(head)";;
  "pr view"*"--json state,mergedAt") if [ -f "$GH_DIR/merged" ]; then printf '{"state":"MERGED","mergedAt":%s}' "$(answer mergedat null)"; else echo '{"state":"OPEN","mergedAt":null}'; fi;;
  "pr view"*) test -f "$GH_DIR/created" && echo '{"url":"u"}';;
  "pr merge"*)
    test -f "$GH_DIR/refuse" && exit 1
    test -f "$GH_DIR/queued" && exit 0
    test -f "$GH_DIR/token" && { echo "https://x:$(cat "$GH_DIR/token")@github.com failed" >&2; exit 1; }
    tree=$(git rev-parse "HEAD^{tree}")
    test -f "$GH_DIR/othertree" && tree=$(git rev-parse "$(base)^{tree}")
    new=$(git commit-tree "$tree" -p "$(base)" -m squash)
    git push -q origin "$new:refs/heads/main"
    touch "$GH_DIR/merged"
    test -f "$GH_DIR/lies" && exit 1;;
  "api "*check-runs) answer checks '{"check_runs":[{"name":"checks","status":"completed","conclusion":"success","app":{"slug":"github-actions"}}]}';;
  "api "*git/ref/heads/*) answer ref "{\"object\":{\"sha\":\"$(base)\"}}";;
  "api "*rules/branches/*) answer rules '[{"type":"pull_request"},{"type":"required_status_checks","parameters":{"strict_required_status_checks_policy":true,"required_status_checks":[{"context":"checks"}]}}]';;
esac
'''


class MergeTest(RepoTest):
    config = {"commands": {"test": "true"}, "pr": True, "auto_merge": True,
              "preview": "python3 -m http.server {port} --bind 127.0.0.1"}

    def setUp(self):
        super().setUp()
        origin = self.temp / "origin.git"
        self.git("init", "-q", "--bare", "-b", "main", str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "origin", "main")
        self.github = self.temp / "github"
        self.github.mkdir()
        self.write("bin/gh", GH, base=self.temp)
        (self.temp / "bin" / "gh").chmod(0o755)
        self.env.update(PATH=f"{self.temp / 'bin'}:{self.env['PATH']}", GH_DIR=str(self.github))

    def publish(self, risk="low", path="app/feature.py", body=""):
        self.write(".factory/001-x/spec.md", SPEC.replace("risk: low", f"risk: {risk}") + body)
        self.approve()
        self.assertEqual(self.script("checks.py", "start", "001-x").returncode, 0)
        self.sha = self.build(path, "x = 2\n")
        self.check()
        self.pass_all(self.sha)
        return self.script("publish.py", "001-x")

    def says(self, name, text):
        (self.github / name).write_text(text)

    def state(self):
        return json.loads((self.run_dir / "status.json").read_text())["state"]

    def assertNotMerged(self, why, **kwargs):
        done = self.publish(**kwargs)
        self.assertIn(why, done.stdout, done.stderr)
        self.assertFalse((self.github / "merged").exists())
        self.assertNotEqual(self.state(), "merged")


class Merges(MergeTest):
    def test_a_low_risk_change_that_passes_is_merged(self):
        done = self.publish()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("with the same files as the reviewed commit", done.stdout)
        self.assertIn(f"pr merge factory/001-x --squash --match-head-commit {self.sha}",
                      (self.github / "log").read_text())
        self.assertEqual(self.git("show", "main:app/feature.py"), "x = 2")
        self.assertEqual(self.git("rev-parse", "main"), self.git("rev-parse", "origin/main"))
        status = json.loads((self.run_dir / "status.json").read_text())
        events = [json.loads(line) for line in (self.run_dir.parent / "events.jsonl").read_text().splitlines()]
        self.assertEqual(problems(status, STATUS), [])
        self.assertEqual(problems(events[-1], EVENT), [])
        self.assertEqual((status["state"], events[-1]["action"], events[-1]["result"]), ("merged", "merge", "merged"))
        self.script("gate.py", "001-x")
        self.assertEqual(self.state(), "merged")
        self.assertIn("already merged", self.script("publish.py", "001-x").stderr)

    def merge_times(self):
        """(merged_at in run.json, merged_at in the merge event)."""
        lines = (self.run_dir.parent / "events.jsonl").read_text().splitlines()
        event = [e for e in map(json.loads, lines) if e["action"] == "merge"][-1]
        self.assertEqual(problems(event, EVENT), [])
        merged = json.loads((self.run_dir / "run.json").read_text()).get("merged") or {}
        return merged.get("merged_at"), event.get("merged_at")

    def test_when_github_merged_it_is_kept(self):
        self.says("mergedat", '"2026-03-04T05:06:07Z"')
        self.publish()
        self.assertEqual(self.merge_times(), ("2026-03-04T05:06:07+00:00",) * 2)

    def test_no_merge_time_leaves_the_field_out(self):
        self.publish()
        self.assertEqual(self.merge_times(), (None, None))
        self.assertNotIn("merged_at", (self.run_dir / "run.json").read_text())
        self.assertNotIn("merged_at", (self.run_dir.parent / "events.jsonl").read_text())

    def test_the_merge_time_is_kept_when_what_was_merged_cannot_be_read(self):
        self.says("mergedat", '"2026-03-04T05:06:07Z"')
        self.git("config", "remote.origin.uploadpack", "false")  # pushes work, the fetch after the merge does not
        self.assertIn("was not updated", self.publish().stdout)
        self.assertEqual(self.merge_times(), ("2026-03-04T05:06:07+00:00",) * 2)

    def test_local_changes_are_left_alone(self):
        self.write("app/main.py", "VALUE = 'mine'\n")
        before = self.git("rev-parse", "main")
        done = self.publish()
        self.assertIn("has uncommitted changes, so it was not updated", done.stdout)
        self.assertEqual(self.git("rev-parse", "main"), before)
        self.assertEqual(self.state(), "merged")

    def test_merged_files_that_differ_give_no_link(self):
        self.says("othertree", "")
        self.assertIn("NOT the same files", self.publish().stdout)
        done = self.script("preview.py", "001-x")
        self.assertEqual(done.returncode, 1)
        self.assertIn("could not be confirmed", done.stderr)


class Record(MergeTest):
    """What is logged about each attempt, and how a merge turned out."""

    def merges(self):
        lines = (self.run_dir.parent / "events.jsonl").read_text().splitlines()
        events = [json.loads(line) for line in lines]
        for event in events:
            self.assertEqual(problems(event, EVENT), [])
        return [e for e in events if e["action"] in ("merge", "outcome")]

    def outcome(self, args, ancestors=("claude",)):
        event = {"cwd": str(self.repo), "command_source": "plugin", "command_args": args}
        code = (f"import json,sys; sys.path.insert(0, {str(SCRIPTS)!r}); import record_outcome as r\n"
                f"try: r.record(json.load(sys.stdin), lambda: {list(ancestors)!r})\n"
                "except r.Refused as e: sys.exit(str(e))")
        return subprocess.run([sys.executable, "-c", code], env=self.env, input=json.dumps(event),
                              capture_output=True, text=True)

    def test_a_merge_says_what_it_was(self):
        self.publish()
        [merge] = self.merges()
        self.assertEqual((merge["result"], merge["risk"], merge["changed_lines"], merge["reasons"]),
                         ("merged", "low", 1, []))
        self.assertEqual(json.loads((self.run_dir / "run.json").read_text())["merged"]["by"], "auto")

    def test_each_refusal_has_its_code(self):
        for name, answer, code in (("checks", '{"check_runs":[]}', "ci"), ("rules", "[]", "ruleset"),
                                   ("ref", '{"object":{"sha":"0"}}', "base_moved"), ("pr", "{}", "could_not_check")):
            with self.subTest(code=code):
                self.forget_the_task()
                self.says(name, answer)
                self.publish()
                self.assertEqual(self.merges()[-1]["reasons"], [code])
                (self.github / name).unlink()

    def forget_the_task(self):
        if self.tree.exists():
            self.git("worktree", "remove", "--force", str(self.tree))
            self.git("branch", "-qD", "factory/001-x")
            self.git("push", "-q", "origin", "--delete", "factory/001-x")
            shutil.rmtree(self.run_dir)

    def test_a_high_risk_change_says_so(self):
        self.publish(risk="high")
        [merge] = self.merges()
        self.assertEqual((merge["result"], merge["risk"], merge["reasons"]), ("not merged", "high", ["risk"]))
        status = json.loads((self.run_dir / "status.json").read_text())
        self.assertEqual((status["state"], status["merge_refusal"], status["reason_codes"]),
                         ("would_merge", ["risk"], []))
        self.assertNotIn("merged_at", merge)

    def test_a_request_that_does_not_merge_has_its_code(self):
        for name, answer, code in (("pr", '{"state":"CLOSED","headRefOid":"0","baseRefName":"main"}', "pull_request"),
                                   ("queued", "", "not_finished")):
            with self.subTest(code=code):
                self.forget_the_task()
                self.says(name, answer)
                self.publish()
                self.assertEqual(self.merges()[-1]["reasons"], [code])
                (self.github / name).unlink()

    def test_a_low_label_does_not_cover_a_protected_path(self):
        done = self.publish(path="app/auth/feature.py")
        self.assertIn("A person merges it", done.stdout)
        self.assertFalse((self.github / "merged").exists())

    def test_an_error_with_a_token_is_not_logged(self):
        self.says("token", "ghs_PLANTED")
        done = self.publish()
        self.assertIn("could not check or merge", done.stdout)
        self.assertEqual(self.merges()[-1]["reasons"], ["could_not_check"])
        for name in (self.run_dir / "status.json", self.run_dir.parent / "events.jsonl"):
            self.assertNotIn("PLANTED", name.read_text())

    def test_a_merge_reported_as_failed_is_still_swfactorys(self):
        self.says("lies", "")
        self.assertIn("with the same files", self.publish().stdout)
        self.assertEqual(self.merges()[-1]["result"], "merged")

    def test_an_outcome_is_recorded_and_can_be_replaced(self):
        self.publish()
        self.assertIn("no outcome recorded: 001-x", self.script("sync.py").stdout)
        for said in ("fine", "reverted"):
            done = self.outcome(f"001-x {said}")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads((self.run_dir / "run.json").read_text())["outcome"]["result"], said)
        self.assertEqual([e["result"] for e in self.merges() if e["action"] == "outcome"], ["fine", "reverted"])
        self.assertEqual(self.state(), "merged")
        self.assertNotIn("no outcome recorded", self.script("sync.py").stdout)

    def test_an_outcome_is_refused(self):
        self.publish(risk="high")
        self.assertIn("not recorded as merged", self.outcome("001-x fine").stderr)
        self.assertIn("one of", self.outcome("001-x great").stderr)
        self.assertIn("one of", self.outcome("001-x").stderr)

    def test_an_agent_started_session_cannot_record_one(self):
        self.publish()
        self.assertIn("another claude", self.outcome("001-x fine", ("claude", "zsh", "claude")).stderr)
        self.assertNotIn("outcome", json.loads((self.run_dir / "run.json").read_text()))


class BeforeTheBuild(MergeTest):
    def start(self, *args, risk="low"):
        self.write(".factory/001-x/spec.md", SPEC.replace("risk: low", f"risk: {risk}"))
        self.approve()
        return self.script("checks.py", "start", "001-x", *args)

    def assertStopped(self, done, why):
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn(why, done.stderr)
        self.assertFalse(self.tree.exists())
        self.assertEqual(self.git("branch", "--list", "factory/001-x"), "")

    def unpushed(self):
        self.write("docs/note.md", "x\n")
        self.commit("note")

    def test_stops_when_there_are_unpushed_commits(self):
        self.unpushed()
        self.assertStopped(self.start(), "has commits that GitHub does not")

    def test_stops_when_github_is_ahead(self):
        self.unpushed()
        self.git("push", "-q", "origin", "main")
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.assertStopped(self.start(), "has commits that yours does not")

    def test_the_person_can_build_anyway(self):
        self.unpushed()
        self.assertEqual(self.start("--anyway").returncode, 0)

    def test_a_change_that_would_not_merge_itself_is_not_stopped(self):
        self.unpushed()
        self.assertEqual(self.start(risk="high").returncode, 0)

    def test_a_remote_that_cannot_be_asked_does_not_stop_it(self):
        self.git("remote", "set-url", "origin", str(self.temp / "gone.git"))
        self.assertEqual(self.start().returncode, 0)


class Refuses(MergeTest):
    def test_the_report_says_that_high_risk_stopped_it(self):
        done = self.publish(risk="high")
        self.assertEqual(done.returncode, 0, done.stderr)
        for name in ("result.md", "pr-body.md"):
            text = (self.run_dir / name).read_text()
            self.assertIn("would merge", text)
            self.assertIn("Auto-merge: no. The spec does not say risk: low", text)
        self.assertNotIn("--add-label", (self.github / "log").read_text())

    def test_the_report_of_a_low_risk_change_does_not_say_so(self):
        self.publish()
        self.assertNotIn("Auto-merge:", (self.run_dir / "result.md").read_text())

    def test_high_risk(self):
        self.assertNotMerged("does not say risk: low", risk="high")

    def test_status_reads_the_risk_from_the_frontmatter_only(self):
        self.assertIsNone(spec_risk("---\nstatus: draft\n---\nrisk: low\n"))
        self.assertIsNone(spec_risk("---\nrisk: low\nrisk: high\n---\n"))
        self.assertEqual(spec_risk("---\nrisk: high\n---\nrisk: low\n"), "high")

    def test_a_low_risk_line_in_the_body_does_not_count(self):
        self.assertNotMerged("does not say risk: low", risk="high", body="\n## Notes\n\nrisk: low\n")

    def test_a_change_that_needs_a_person(self):
        self.assertNotMerged("A person merges it", path="app/auth.py")
        self.assertNotIn("pr merge", (self.github / "log").read_text())

    def test_a_checks_job_that_did_not_pass(self):
        self.says("checks", '{"check_runs":[{"name":"checks","status":"completed","conclusion":"skipped",'
                            '"app":{"slug":"github-actions"}}]}')
        self.assertNotMerged("checks job has not passed")

    def test_a_check_of_the_same_name_from_another_app(self):
        self.says("checks", '{"check_runs":[{"name":"checks","status":"completed","conclusion":"success",'
                            '"app":{"slug":"other"}}]}')
        self.assertNotMerged("checks job has not passed")

    def test_a_pull_request_at_another_commit(self):
        self.says("pr", '{"state":"OPEN","headRefOid":"0","baseRefName":"main"}')
        self.assertNotMerged("not open at this commit")

    def test_a_base_that_moved(self):
        self.says("ref", '{"object":{"sha":"0"}}')
        self.assertNotMerged("is not where the build started")

    def test_no_ruleset(self):
        self.says("rules", "[]")
        self.assertNotMerged("no ruleset is confirmed")

    def test_a_ruleset_that_does_not_need_an_up_to_date_branch(self):
        self.says("rules", '[{"type":"pull_request"},{"type":"required_status_checks","parameters":'
                           '{"required_status_checks":[{"context":"checks"}]}}]')
        self.assertNotMerged("no ruleset is confirmed")

    def test_an_unreadable_answer(self):
        self.says("checks", "nonsense")
        self.assertNotMerged("could not check or merge")

    def test_github_refuses(self):
        self.says("refuse", "")
        self.assertNotMerged("could not check or merge")

    def test_a_merge_that_is_only_queued(self):
        self.says("queued", "")
        self.assertNotMerged("has not merged")


class Approvals(MergeTest):
    def test_a_merge_that_githubs_rules_block_says_so(self):
        self.says("refuse", "")
        self.says("mergestate", '{"mergeStateStatus":"BLOCKED"}')
        self.assertNotMerged("code owner")
        log = (self.repo / ".factory" / "events.jsonl").read_text().splitlines()
        self.assertEqual(json.loads(log[-1])["reasons"], ["github_rules"])


class HandMerges(MergeTest):
    def merged_by_hand(self, head=None, state="MERGED", tree="HEAD", into="main"):
        """Build a high risk change, so it waits for a person, then squash it onto main as GitHub would."""
        self.publish(risk="high")
        worktree = self.run_dir / "worktree"
        base = self.git("rev-parse", "main").strip()
        files = self.git("-C", str(worktree), "rev-parse", f"{tree}^{{tree}}").strip()
        self.commit = self.git("commit-tree", files, "-p", base, "-m", "squash").strip()
        self.git("push", "-q", "origin", f"{self.commit}:refs/heads/main")
        self.says("now", json.dumps({"state": state, "headRefOid": head or self.sha, "baseRefName": into,
                                     "mergeCommit": {"oid": self.commit}, "number": 1}))

    def merges(self):
        log = (self.repo / ".factory" / "events.jsonl").read_text().splitlines()
        return [(e["actor"], e["result"]) for e in map(json.loads, log) if e["action"] == "merge"]

    def merged(self):
        return json.loads((self.run_dir / "run.json").read_text()).get("merged")

    def test_it_is_recorded_once(self):
        self.merged_by_hand()
        main = self.git("rev-parse", "main")
        self.assertIn("001-x: recorded as merged", self.script("sync.py").stdout)
        self.assertIn("Nothing new", self.script("sync.py").stdout)
        self.assertEqual(self.state(), "merged")
        self.assertEqual(self.merged(), {"sha": self.sha, "commit": self.commit, "identical": True, "by": "person"})
        self.assertEqual(self.merges()[-1], ("person", "merged"))
        self.assertEqual(self.merges().count(("person", "merged")), 1)
        self.assertEqual(self.git("rev-parse", "main"), main)  # no branch is moved
        self.assertFalse((self.github / "merged").exists())

    def test_when_a_person_merged_it_is_kept(self):
        self.merged_by_hand()
        self.says("now", json.dumps(dict(json.loads((self.github / "now").read_text()),
                                         mergedAt="2026-03-04T05:06:07Z")))
        self.script("sync.py")
        event = json.loads((self.repo / ".factory" / "events.jsonl").read_text().splitlines()[-1])
        self.assertEqual(problems(event, EVENT), [])
        self.assertEqual((self.merged()["merged_at"], event["merged_at"]), ("2026-03-04T05:06:07+00:00",) * 2)
        self.assertNotEqual(event["time"], event["merged_at"])

    def test_who_approved_the_merged_commit_is_kept(self):
        self.merged_by_hand()
        review = {"state": "APPROVED", "user": {"login": "me", "type": "User"}, "commit_id": self.sha,
                  "submitted_at": "t"}
        self.says("reviews", json.dumps([review]))
        self.script("sync.py")
        self.assertEqual(self.merged()["approved_by"], [{"by": "me", "at": "t"}])

    def test_files_that_differ_are_said_to_differ(self):
        self.merged_by_hand(tree="HEAD~1")
        self.script("sync.py")
        self.assertFalse(self.merged()["identical"])

    def test_another_head_is_not_recorded(self):
        self.merged_by_hand(head="0" * 40)
        self.assertIn("did not see", self.script("sync.py").stdout)
        self.assertIsNone(self.merged())
        self.assertNotEqual(self.state(), "merged")

    def test_an_open_pull_request_is_left_alone(self):
        self.merged_by_hand(state="OPEN")
        self.assertIn("Nothing new", self.script("sync.py").stdout)
        self.assertIsNone(self.merged())

    def forget_the_link(self):
        state = json.loads((self.run_dir / "run.json").read_text())
        del state["pr"]
        (self.run_dir / "run.json").write_text(json.dumps(state))

    def test_a_run_with_no_link_is_found_by_its_branch(self):
        self.merged_by_hand()
        self.forget_the_link()
        self.says("list", "[" + (self.github / "now").read_text() + "]")
        self.assertIn("001-x: recorded as merged", self.script("sync.py").stdout)
        self.assertEqual(self.state(), "merged")

    def test_a_run_with_no_link_and_no_answer_says_nothing(self):
        self.merged_by_hand()
        self.forget_the_link()
        self.assertEqual(self.script("sync.py").stdout.strip(), "Nothing new was merged.")
        self.assertIsNone(self.merged())

    def test_a_merge_into_another_branch_is_not_recorded(self):
        self.merged_by_hand(into="develop")
        self.assertIn("Nothing new", self.script("sync.py").stdout)
        self.assertIsNone(self.merged())

    def test_no_answer_from_github_stops_nothing(self):
        self.merged_by_hand()
        (self.github / "now").unlink()
        done = self.script("sync.py")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("could not check", done.stdout)
        self.assertIsNone(self.merged())

    def test_starting_the_next_build_records_it(self):
        self.merged_by_hand()
        self.git("pull", "-q", "--ff-only", "origin", "main")
        self.write(".factory/002-y/spec.md", SPEC.replace("001-x", "002-y"))
        self.script("record_approval.py", event={"cwd": str(self.repo), "command_source": "plugin",
                    "command_name": "swfactory:approve", "command_args": "002-y"})
        spec = self.repo / ".factory/002-y/spec.md"
        spec.write_text(spec.read_text().replace("status: draft", "status: approved"))
        done = self.script("checks.py", "start", "002-y")
        self.assertEqual(done.returncode, 0, done.stderr)
        json.loads(done.stdout)
        self.assertIn("001-x: recorded as merged", done.stderr)
        self.assertEqual(self.state(), "merged")


class FailedPush(MergeTest):
    """A git that fails a push, after really sending something or not."""

    def failing_push(self, sends, lookup="exec {git} \"$@\""):
        real = shutil.which("git")
        lookup = lookup.format(git=real)
        self.write("bin/git", f"""#!/bin/sh
case "$*" in
  *ls-remote*) {lookup};;
  *"push -u origin"*) {sends.format(git=real)}; echo "reference already exists" >&2; exit 1;;
esac
exec {real} "$@"
""", base=self.temp)
        (self.temp / "bin" / "git").chmod(0o755)
        return self.publish()

    def test_it_goes_on_when_github_has_the_commit(self):
        done = self.failing_push('{git} "$@"')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.github / "merged").exists())

    def assertStopped(self, sends, **kwargs):
        done = self.failing_push(sends, **kwargs)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("reference already exists", done.stderr)
        self.assertFalse((self.github / "created").exists())

    def test_it_stops_when_nothing_arrived(self):
        self.assertStopped(":")

    def test_it_stops_when_github_has_another_commit(self):
        self.assertStopped('{git} push -q origin main:refs/heads/factory/001-x')


    def test_it_stops_when_github_cannot_be_asked(self):
        self.assertStopped('{git} "$@"', lookup="exit 1")


class PublicDetail(MergeTest):
    """What the pull request says about a change, by who can read it."""

    PLANTED = "SECRET-HOLE"

    def body(self, visibility=None, verdict="escalate"):
        if visibility:
            self.says("visibility", visibility)
        self.write(".factory/001-x/spec.md", SPEC + f"\n## Risk\n\n{self.PLANTED} in the spec\n")
        self.approve()
        self.assertEqual(self.script("checks.py", "start", "001-x").returncode, 0)
        self.sha = self.build("app/feature.py", "x = 2\n")
        self.check()
        self.verdict("code", self.sha)
        self.verdict("security", self.sha, verdict, summary=f"{self.PLANTED}\nin the summary",
                     findings=[{"severity": "advisory", "file": "app/feature.py", "line": 1,
                                "message": f"{self.PLANTED} in a finding"}])
        self.verdict("approver", self.sha, "escalate", summary=f"{self.PLANTED} again", criteria=[
            {"id": "AC-1", "met": True, "evidence": f"{self.PLANTED} evidence"},
            {"id": "AC-2", "met": False, "evidence": "e", "person_check": f"try {self.PLANTED}"},
            {"id": f"{self.PLANTED}", "met": False, "evidence": "e", "person_check": "x"}])
        done = self.script("publish.py", "001-x")
        self.assertTrue((self.run_dir / "pr-body.md").exists(), done.stderr)
        return (self.run_dir / "pr-body.md").read_text()

    def assertBrief(self, text):
        self.assertNotIn(self.PLANTED, text)
        for shown in ("security verdict is escalate", "- security: 0 blocking, 1 advisory", "- AC-1: met",
                      "- AC-2: not confirmed", "a person has to check AC-2", "not published here"):
            self.assertIn(shown, text)
        self.assertNotIn(self.PLANTED, "".join((self.github / "log").read_text()))

    def test_a_public_repository_gets_no_reviewer_text(self):
        self.assertBrief(self.body("PUBLIC"))
        # The person still has all of it.
        self.assertIn(self.PLANTED, (self.run_dir / "result.md").read_text())

    def test_one_that_cannot_be_asked_is_treated_as_public(self):
        self.assertBrief(self.body())

    def test_a_change_that_is_not_ready_says_why_without_the_words(self):
        text = self.body("PUBLIC", verdict="changes")
        self.assertIn("security verdict is changes", text)
        self.assertNotIn(self.PLANTED, text)

    def test_a_private_repository_gets_everything(self):
        self.assertIn(f"{self.PLANTED} in a finding", self.body("PRIVATE"))

    def test_the_config_can_ask_for_everything(self):
        self.write("factory.config.json", json.dumps(dict(self.config, pr_details="full")))
        self.git("commit", "-qam", "full")
        self.git("push", "-q", "origin", "main")
        self.assertIn(f"{self.PLANTED} in a finding", self.body("PUBLIC"))


class OptedOut(MergeTest):
    def test_high_risk_says_nothing_about_auto_merge(self):
        self.config = dict(self.config, auto_merge=False)
        self.write("factory.config.json", json.dumps(self.config))
        self.git("commit", "-qam", "opt out")
        self.git("push", "-q", "origin", "main")
        self.publish(risk="high")
        self.assertNotIn("Auto-merge:", (self.run_dir / "result.md").read_text())

    config = {"commands": {"test": "true"}, "pr": True}

    def test_nothing_is_merged(self):
        done = self.publish()
        self.assertIn("A person merges it", done.stdout)
        self.assertNotIn("pr merge", (self.github / "log").read_text())


if __name__ == "__main__":
    unittest.main()
