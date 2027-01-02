import json
import subprocess
import sys
import unittest

from helpers import ROOT, SCRIPTS, SPEC, RepoTest
from test_hooks import GuardTest

sys.path.insert(0, str(SCRIPTS))
from record_approval import NestedSession, record as record_approval  # noqa: E402
from status import TIERS  # noqa: E402

STATUS = json.loads((ROOT / "core" / "status.schema.json").read_text())
EVENT = json.loads((ROOT / "core" / "event.schema.json").read_text())
EXAMPLES = ROOT / "docs" / "examples" / "status"
TYPES = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool, "null": type(None)}


def problems(value, schema, at="$"):
    """Where a value does not fit a schema. Knows only the keywords these two schemas use."""
    if "enum" in schema and value not in schema["enum"]:
        return [f"{at}: {value!r} is not one of {schema['enum']}"]
    wanted = schema.get("type")
    if wanted:
        wanted = [wanted] if isinstance(wanted, str) else wanted
        if not any(isinstance(value, TYPES[name]) for name in wanted):
            return [f"{at}: {value!r} is not {wanted}"]
    if isinstance(value, int) and value < schema.get("minimum", value):
        return [f"{at}: {value} is below the minimum"]
    found = []
    if isinstance(value, dict):
        known = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        found += [f"{at}: {key} is missing" for key in schema.get("required", []) if key not in value]
        for key, item in value.items():
            if key in known:
                found += problems(item, known[key], f"{at}.{key}")
            elif extra is False:
                found.append(f"{at}: {key} is not allowed")
            elif isinstance(extra, dict):
                found += problems(item, extra, f"{at}.{key}")
    if isinstance(value, list):
        for index, item in enumerate(value):
            found += problems(item, schema.get("items", {}), f"{at}[{index}]")
    return found


class StatusTest(RepoTest):
    def status(self):
        status = json.loads((self.run_dir / "status.json").read_text())
        self.assertEqual(problems(status, STATUS), [])
        if status["state"] in ("needs_human", "needs_answers"):
            self.assertTrue(status["reason_codes"], status)
        return status

    def events(self):
        lines = (self.repo / ".factory" / "events.jsonl").read_text().splitlines()
        events = [json.loads(line) for line in lines]
        for event in events:
            self.assertEqual(problems(event, EVENT), [])
        return events

    def written(self, agent="swfactory:spec-writer", path=None):
        event = {"cwd": str(self.repo), "tool_name": "Write", "agent_type": agent,
                 "tool_input": {"file_path": str(path or self.run_dir / "spec.md")}}
        done = self.script("note_spec.py", event=event)
        self.assertEqual(done.returncode, 0, done.stderr)

    def recorded(self):
        return "".join((path.read_text() for path in
                        (self.run_dir / "status.json", self.repo / ".factory" / "events.jsonl")))


class Lifecycle(StatusTest):
    def test_from_spec_to_would_merge(self):
        self.write(".factory/001-x/spec.md", SPEC)
        self.written()
        self.assertEqual((self.status()["state"], self.status()["risk"]), ("awaiting_approval", "low"))
        self.approve()
        self.written(agent=None)  # the approve skill's status edit
        self.assertEqual(self.status()["state"], "approved")
        self.assertEqual(self.script("checks.py", "start", "001-x").returncode, 0)
        self.assertEqual(self.status()["state"], "building")
        sha = self.build()
        self.assertEqual(self.check().returncode, 0)
        status = self.status()
        self.assertEqual((status["state"], status["round"], status["commit"], status["branch"]),
                         ("reviewing", 1, sha, "factory/001-x"))
        self.assertEqual(status["changed_lines"], 1)
        self.assertEqual([c["name"] for c in status["checks"]], ["test", "secret scan"])
        self.pass_all(sha)
        self.assertEqual(self.status()["verdicts"]["code"], {"verdict": "pass", "blocking": 0, "advisory": 0})
        self.gate()
        self.assertEqual(self.status()["state"], "would_merge")
        self.assertEqual([(e["actor"], e["action"], e["result"]) for e in self.events()], [
            ("spec-writer", "spec_written", ""), ("person", "approval", "recorded"),
            ("session", "spec_written", ""), ("checks", "build_started", ""), ("checks", "checks_started", ""),
            ("checks", "checks_finished", "passed"), ("security", "verdict", "pass"), ("code", "verdict", "pass"),
            ("approver", "verdict", "pass"), ("gate", "gate", "would merge")])

    def test_status_outlives_the_worktree(self):
        self.start()
        sha = self.build()
        self.check()
        self.pass_all(sha)
        self.gate()
        self.git("worktree", "remove", str(self.tree))
        self.written(agent=None)
        status = self.status()
        self.assertEqual((status["state"], status["commit"], status["changed_lines"]), ("would_merge", sha, 1))

    def test_failed_checks_and_a_new_commit(self):
        self.start()
        self.build("broken", "x\n")
        self.check()
        self.assertEqual(self.status()["state"], "checks_failed")
        self.assertNotEqual(self.status()["checks"][0]["exit_code"], 0)
        (self.tree / "broken").unlink()
        sha = self.build()
        self.check()
        self.verdict("code", sha, "changes")
        self.gate()
        self.assertEqual(self.status()["state"], "needs_human")
        later = self.build("app/later.py")
        self.check()
        status = self.status()
        self.assertEqual((status["state"], status["commit"], status["verdicts"], status["reasons"]),
                         ("reviewing", later, {}, []))

    def test_the_configured_model_is_recorded(self):
        self.write("factory.config.json", json.dumps(dict(self.config, models={"strong": "s1", "standard": "s2"})))
        self.commit("models")
        self.start()
        sha = self.build()
        self.check()
        self.verdict("security", sha)
        self.verdict("code", sha)
        models = {e["actor"]: e["model"] for e in self.events()}
        self.assertEqual((models["security"], models["code"], models["checks"]), ("s1", "s2", None))

    def test_tiers_match_the_agents(self):
        agents = json.loads((ROOT / "adapters" / "claude" / "agents.json").read_text())["agents"]
        names = {"security-reviewer": "security", "code-reviewer": "code", "ux-reviewer": "ux"}
        self.assertEqual(TIERS, {names.get(name, name): settings["tier"] for name, settings in agents.items()})

    def test_parallel_verdicts_are_all_kept(self):
        self.start()
        sha = self.build()
        self.check()
        running = []
        for reviewer in ("security", "code", "ux", "approver"):
            data = {"reviewer": reviewer, "sha": sha, "verdict": "pass", "summary": "s", "findings": []}
            agent = "swfactory:approver" if reviewer == "approver" else f"swfactory:{reviewer}-reviewer"
            event = {"cwd": str(self.repo), "agent_type": agent, "hook_event_name": "SubagentStop",
                     "last_assistant_message": json.dumps(data)}
            process = subprocess.Popen([sys.executable, str(SCRIPTS / "save_verdict.py")], cwd=self.repo,
                                       env=self.env, stdin=subprocess.PIPE, text=True)
            process.stdin.write(json.dumps(event))
            running.append(process)
        for process in running:
            process.stdin.close()
        self.assertEqual([process.wait() for process in running], [0, 0, 0, 0])
        self.assertEqual(sorted(self.status()["verdicts"]), ["approver", "code", "security", "ux"])
        self.assertEqual(sum(e["action"] == "verdict" for e in self.events()), 4)

    def test_nothing_is_recorded_for_an_unknown_task(self):
        self.script("gate.py", "002-none")
        self.assertFalse((self.repo / ".factory" / "002-none" / "status.json").exists())
        self.assertFalse((self.repo / ".factory" / "events.jsonl").exists())
        self.written(path=self.repo / "app" / "spec.md")
        self.assertFalse((self.repo / ".factory" / "events.jsonl").exists())


class Fields(StatusTest):
    def test_title_limit_and_when_the_state_changed(self):
        self.write(".factory/001-x/spec.md", SPEC)
        self.written()
        first = self.status()
        self.assertEqual((first["version"], first["title"], first["max_rounds"]), (2, "X", 3))
        self.assertEqual(first["state_since"], first["updated"])
        old = "2020-01-01T00:00:00+00:00"
        (self.run_dir / "status.json").write_text(json.dumps(dict(first, state_since=old)))
        self.written()
        self.assertEqual(self.status()["state_since"], old)
        self.approve()
        self.written(agent=None)
        self.assertNotEqual(self.status()["state_since"], old)

    def test_state_since_stays_when_only_other_fields_change(self):
        self.start()
        sha = self.build()
        self.check()
        old = "2020-01-01T00:00:00+00:00"
        (self.run_dir / "status.json").write_text(json.dumps(dict(self.status(), state_since=old)))
        self.verdict("code", sha)
        status = self.status()
        self.assertEqual((status["state"], status["state_since"]), ("reviewing", old))
        self.assertIn("code", status["verdicts"])

    def test_a_version_1_file_keeps_its_last_write_as_state_since(self):
        self.write(".factory/001-x/spec.md", SPEC)
        old = "2020-01-01T00:00:00+00:00"
        self.write(".factory/001-x/status.json", json.dumps({"version": 1, "state": "awaiting_approval",
                                                             "updated": old}))
        self.written()
        self.assertEqual(self.status()["state_since"], old)

    def test_a_task_without_a_spec_has_a_status(self):
        self.write(".factory/001-x/phase.json", json.dumps({"state": "drafting"}))
        self.written()  # records although there is no spec
        status = self.status()
        self.assertEqual((status["state"], status["title"], status["risk"]), ("drafting", None, None))

    def test_needs_human_always_has_a_code(self):
        self.start()
        self.build("app/auth.py")
        self.check()
        self.gate()
        status = self.status()
        self.assertEqual(status["stopped_at"], "review")
        self.assertIn("protected_change", status["reason_codes"])
        saved = json.loads((self.run_dir / "result.json").read_text())
        del saved["codes"]  # as a result saved before there were codes
        (self.run_dir / "result.json").write_text(json.dumps(saved))
        self.written(agent=None)
        self.assertEqual(self.status()["reason_codes"], ["unrecorded"])

    def test_rounds_exhausted_only_when_another_round_was_needed(self):
        self.write("factory.config.json", json.dumps(dict(self.config, limits={"max_rounds": 1})))
        self.commit("one round")
        self.start()
        sha = self.build()
        self.check()
        self.pass_all(sha)
        self.assertEqual(self.gate()["result"], "would merge")
        self.verdict("code", sha, "changes")
        self.gate()
        self.assertEqual(self.status()["reason_codes"], ["verdict_changes", "rounds_exhausted"])
        self.assertEqual(self.status()["stopped_at"], "review")

    def test_a_commit_after_the_last_round_says_the_rounds_ran_out(self):
        self.write("factory.config.json", json.dumps(dict(self.config, limits={"max_rounds": 1})))
        self.commit("one round")
        self.start()
        sha = self.build()
        self.check()
        self.verdict("code", sha, "changes")
        self.build("app/later.py")
        self.assertEqual(self.check().returncode, 2)
        self.gate()
        self.assertEqual(self.status()["reason_codes"], ["no_check_results", "rounds_exhausted"])

    def test_an_approver_that_leaves_a_check_for_a_person_stops_at_approval(self):
        self.start()
        sha = self.build()
        self.check()
        self.pass_all(sha, ("security", "code"))
        self.verdict("approver", sha, criteria=[{"id": "AC-1", "met": False, "person_check": "try it"}])
        self.gate()
        status = self.status()
        self.assertEqual((status["stopped_at"], status["reason_codes"]), ("approval", ["person_check"]))

    def test_a_gate_that_cannot_run_is_recorded_and_kept(self):
        self.start()
        sha = self.build()
        self.check()
        good = (self.run_dir / "run.json").read_text()
        (self.run_dir / "run.json").write_text(json.dumps({"base": "0" * 40}))
        self.assertEqual(self.script("gate.py", "001-x").returncode, 1)
        self.written(agent=None)  # a later record keeps it
        status = self.status()
        self.assertEqual((status["state"], status["stopped_at"], status["reason_codes"]),
                         ("needs_human", "gate", ["gate_error"]))
        self.assertIn("gate_error", [event["action"] for event in self.events()])
        (self.run_dir / "run.json").write_text(good)
        self.assertNotEqual(self.build("app/later.py"), sha)
        self.assertEqual(self.check().returncode, 0)
        self.assertEqual(self.status()["reason_codes"], [])


class SpecStage(StatusTest):
    def stage(self, *args, code=0):
        done = self.script("spec_stage.py", *args)
        self.assertEqual(done.returncode, code, done.stderr)
        return done.stdout.strip()

    def new(self):
        self.assertEqual(self.script("new_id.py", "x").stdout.strip(), "001-x")

    def now(self):
        status = self.status()
        return status["state"], status["stopped_at"], status["reason_codes"]

    def test_from_the_id_to_the_spec(self):
        self.new()
        self.assertEqual(self.now(), ("drafting", None, []))
        self.stage("questions", "001-x")
        self.assertEqual(self.now(), ("needs_answers", "spec", ["questions"]))
        self.stage("drafting", "001-x")
        self.assertEqual(self.now(), ("drafting", None, []))
        self.write(".factory/001-x/spec.md", SPEC)
        self.written()
        self.assertEqual(self.now(), ("awaiting_approval", None, []))
        self.stage("questions", "001-x", code=2)
        self.assertEqual([e["action"] for e in self.events()],
                         ["draft_started", "answers_needed", "draft_started", "spec_written"])

    def test_a_split_is_closed_only_while_it_waits(self):
        self.new()
        self.stage("close", "001-x", code=2)  # still drafting
        self.stage("questions", "001-x")
        self.stage("close", "001-x", code=2)  # waiting, but not on a split
        self.stage("split", "001-x")
        self.assertEqual(self.now(), ("needs_answers", "spec", ["split"]))
        self.assertEqual(self.stage("splits"), "001-x")
        self.stage("close", "001-x")
        self.assertEqual(self.now(), ("stopped", "spec", []))
        self.assertEqual((self.events()[-1]["action"], self.events()[-1]["actor"]), ("stopped", "person"))
        self.assertEqual(self.stage("splits"), "")
        for command in ("drafting", "questions", "split", "close"):  # a closed task stays closed
            self.stage(command, "001-x", code=2)
        self.assertEqual(self.now(), ("stopped", "spec", []))

    def test_a_task_with_a_spec_or_a_build_is_not_closed(self):
        self.new()
        self.stage("split", "001-x")
        for name in ("spec.md", "run.json"):
            self.write(f".factory/001-x/{name}", "{}")
            self.stage("close", "001-x", code=2)
            (self.run_dir / name).unlink()
        self.stage("close", "001-x")

    def test_an_id_that_was_not_given_out_gets_no_status(self):
        self.stage("questions", "009-none", code=2)
        self.assertFalse((self.repo / ".factory" / "009-none").exists())


class Steps(StatusTest):
    def call(self, role, agent="a1", tool="Read"):
        event = {"cwd": str(self.repo), "hook_event_name": "PreToolUse", "agent_type": f"swfactory:{role}",
                 "agent_id": agent, "session_id": "s", "tool_name": tool,
                 "tool_input": {"file_path": str(self.tree / "app" / "main.py")}}
        done = self.script("note_activity.py", event=event)
        self.assertEqual(done.returncode, 0, done.stderr)

    def actions(self, name):
        return [event["action"] for event in self.events()].count(name)

    def test_a_fix_round_shows_building_until_checks_start(self):
        self.start()
        self.call("builder")
        self.assertEqual(self.actions("fix_round_started"), 0)  # the first round already shows it
        sha = self.build("broken", "x\n")
        self.check()
        self.assertEqual(self.status()["state"], "checks_failed")
        self.call("builder")  # the same agent, resumed
        self.call("builder")
        self.assertEqual((self.status()["state"], self.actions("fix_round_started")), ("building", 1))
        (self.tree / "broken").unlink()
        later = self.build()
        self.written(agent=None)  # another record, after the builder's commit
        self.assertEqual(self.status()["state"], "building")
        self.assertNotEqual(sha, later)
        self.assertEqual(self.check().returncode, 0)
        self.assertEqual(self.status()["state"], "reviewing")

    def test_the_approver_shows_approving_until_the_gate(self):
        self.start()
        sha = self.build()
        self.check()
        self.call("approver")
        self.call("approver")
        self.assertEqual((self.status()["state"], self.actions("approval_started")), ("approving", 1))
        self.pass_all(sha)
        self.assertEqual(self.status()["state"], "approving")
        self.gate()
        self.assertEqual(self.status()["state"], "would_merge")

    def test_a_gate_that_cannot_run_is_not_hidden_by_the_approver(self):
        self.start()
        self.build()
        self.check()
        self.call("approver")
        good = (self.run_dir / "run.json").read_text()
        (self.run_dir / "run.json").write_text(json.dumps({"base": "0" * 40}))
        self.assertEqual(self.script("gate.py", "001-x").returncode, 1)
        status = self.status()
        self.assertEqual((status["state"], status["reason_codes"]), ("needs_human", ["gate_error"]))
        (self.run_dir / "run.json").write_text(good)
        self.call("approver")
        self.assertEqual(self.status()["state"], "approving")

    def test_a_task_that_was_not_started_is_left_alone(self):
        self.write(".factory/001-x/spec.md", SPEC)
        self.call("builder")
        self.assertFalse((self.run_dir / "status.json").exists())


class Failures(StatusTest):
    call = Steps.call

    def fail(self, role=None, agent="a1", error="rate_limit", session="s"):
        event = {"cwd": str(self.repo), "hook_event_name": "StopFailure", "session_id": session, "error": error,
                 "error_details": "hunter2-do-not-record", "last_assistant_message": "hunter2-do-not-record"}
        if role:
            event.update(agent_type=role, agent_id=agent)
        done = self.script("note_failure.py", event=event)
        self.assertEqual(done.returncode, 0, done.stderr)

    def failed(self):
        failure = self.status()["failure"]
        return failure and (failure["code"], failure["actor"])

    def test_an_agent_and_the_session_are_recorded_and_the_next_step_clears_it(self):
        self.start()
        self.call("builder")
        self.fail("swfactory:builder")
        self.assertEqual((self.failed(), self.status()["state"]), (("rate_limit", "builder"), "building"))
        self.assertNotIn("hunter2", self.recorded())
        sha = self.build()
        self.check()
        self.assertIsNone(self.failed())
        self.fail("swfactory:security-reviewer", agent="a2", error="server_error")  # named no task yet
        self.assertEqual(self.failed(), ("api_error", "security"))
        self.verdict("code", sha)  # another reviewer finishing does not clear it
        self.assertEqual(self.failed(), ("api_error", "security"))
        self.verdict("security", sha)
        self.assertIsNone(self.failed())
        self.fail()
        self.assertEqual(self.failed(), ("rate_limit", "session"))

    def test_a_spec_waiting_for_approval_does_not_take_another_tasks_failure(self):
        self.write(".factory/001-x/spec.md", SPEC)
        self.written()
        event = {"cwd": str(self.repo), "hook_event_name": "PreToolUse", "agent_type": "swfactory:spec-writer",
                 "agent_id": "w1", "session_id": "s", "tool_name": "Write",
                 "tool_input": {"file_path": str(self.run_dir / "spec.md")}}
        self.script("note_activity.py", event=event)
        self.fail("swfactory:spec-writer", agent="w2")
        self.fail()
        self.assertIsNone(self.failed())

    def test_nothing_is_recorded_where_the_task_is_not_known(self):
        self.start()
        self.call("builder")
        self.fail(session="another")
        self.fail("general-purpose", agent="a9")
        self.assertIsNone(self.failed())


class TheGateDoesNotReadThem(StatusTest):
    def test_forged_or_broken_files_change_nothing(self):
        self.start()
        sha = self.build()
        self.check()
        self.verdict("code", sha, "changes")
        forged = json.dumps({"version": 1, "state": "would_merge", "verdicts": {}})
        (self.run_dir / "status.json").write_text(forged)
        (self.repo / ".factory" / "events.jsonl").write_text(forged + "\n")
        self.assertEqual(self.gate()["result"], "needs human")
        self.pass_all(sha)
        self.verdict("code", sha)  # the stricter verdict stays, so the result does too
        for phase in ('{"held": {"code": "gate_error"}, "state": "merged"}', "not json", "[]"):
            (self.run_dir / "phase.json").write_text(phase)
            self.assertEqual(self.gate()["result"], "needs human", phase)

    def test_missing_files_change_nothing(self):
        self.start()
        sha = self.build()
        self.check()
        self.pass_all(sha)
        (self.run_dir / "status.json").unlink()
        (self.repo / ".factory" / "events.jsonl").unlink()
        self.assertEqual(self.gate()["result"], "would merge")

    def test_a_status_failure_does_not_change_an_exit_code(self):
        self.start()
        self.build()
        (self.run_dir / "status.json").unlink()
        (self.run_dir / "status.json").mkdir()  # so that it cannot be written
        done = self.check()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("could not update the status", done.stderr)


class Published(StatusTest):
    """The publish step, with a gh that keeps a copy of the status as it is while CI runs."""

    config = {"commands": {"test": "true"}, "pr": True}

    def built(self):
        self.start()
        sha = self.build()
        self.check()
        return sha

    def setUp(self):
        super().setUp()
        origin = self.temp / "origin.git"
        self.git("init", "-q", "--bare", str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "origin", "main")
        self.write("bin/gh", '#!/bin/sh\n'
                   'case "$1 $2 $*" in\n'
                   '  "pr create"*) touch "$GH_LOG.created";;\n'
                   '  "pr checks"*) cp ../status.json ../during.json; exit ${CI_EXIT:-0};;\n'
                   '  "pr view"*headRefOid*) printf \'{"url":"u","headRefOid":"%s"}\' "$(git rev-parse HEAD)";;\n'
                   '  "pr view"*) test -f "$GH_LOG.created" && echo \'{"url":"u"}\';;\n'
                   'esac\n', base=self.temp)
        (self.temp / "bin" / "gh").chmod(0o755)
        self.env.update(PATH=f"{self.temp / 'bin'}:{self.env['PATH']}", GH_LOG=str(self.temp / "gh.log"))

    def publish(self, ci_exit, ci, state):
        self.pass_all(self.built())
        self.env["CI_EXIT"] = ci_exit
        self.script("publish.py", "001-x")
        during = json.loads((self.run_dir / "during.json").read_text())
        self.assertEqual(problems(during, STATUS), [])
        self.assertEqual((during["state"], during["pr"]), ("waiting_for_ci", "u"))
        status = self.status()
        self.assertEqual((status["state"], status["ci"], status["pr"]), (state, ci, "u"))
        self.assertEqual([(e["action"], e["result"]) for e in self.events()][-2:],
                         [("pull_request", "open"), ("ci", ci)])

    def test_green_ci(self):
        self.publish("0", "passed", "would_merge")

    def test_red_ci(self):
        self.publish("1", "failed", "needs_human")
        status = self.status()
        self.assertEqual((status["stopped_at"], status["reason_codes"]), ("ci", ["ci_failed"]))

    def test_a_failed_push_is_recorded(self):
        self.pass_all(self.built())
        self.git("remote", "set-url", "origin", str(self.temp / "gone.git"))
        self.assertEqual(self.script("publish.py", "001-x").returncode, 1)
        self.assertEqual(self.status()["state"], "needs_human")
        self.script("note_spec.py", event={"cwd": str(self.repo), "tool_input":
                                           {"file_path": str(self.run_dir / "spec.md")}})
        status = self.status()
        self.assertEqual((status["state"], status["stopped_at"], status["reason_codes"]),
                         ("needs_human", "pull_request", ["pull_request_failed"]))
        self.assertIn(("pull_request", "failed"), [(e["action"], e["result"]) for e in self.events()])


class Checking(StatusTest):
    config = {"commands": {"test": "cp ../status.json ../during.json"}}

    def test_no_results_are_shown_while_a_commit_is_checked(self):
        self.start()
        self.build()
        self.check()
        sha = self.build("app/more.py")
        self.check()
        during = json.loads((self.run_dir / "during.json").read_text())
        self.assertEqual(problems(during, STATUS), [])
        self.assertEqual((during["state"], during["commit"], during["round"], during["checks"], during["verdicts"],
                          during["changed_lines"]), ("checking", sha, 1, [], {}, None))


class NoSecrets(StatusTest):
    SECRET = "hunter2-do-not-record"
    config = {"commands": {"test": "echo hunter2-do-not-record; false"}}

    def test_check_output_and_verdict_summaries_are_left_out(self):
        self.start()
        sha = self.build()
        self.check()
        self.verdict("code", sha, "changes", summary=f"the key is {self.SECRET}\nsecond line {self.SECRET}",
                     findings=[{"severity": "blocking", "file": "a", "line": 1, "message": self.SECRET}])
        self.gate()
        self.assertIn(self.SECRET, (self.run_dir / "result.json").read_text())  # it was there to leak
        self.assertIn("code verdict is changes", self.status()["reasons"])
        self.assertNotIn(self.SECRET, self.recorded())


class NoSecretsInErrors(StatusTest):
    SECRET = NoSecrets.SECRET
    config = {"commands": {"test": "true"}, "pr": True}

    def test_error_text_is_left_out(self):
        self.start()
        self.build()
        self.check()
        self.git("remote", "add", "origin", str(self.temp / self.SECRET))  # no such repository
        done = self.script("publish.py", "001-x")
        self.assertIn(self.SECRET, done.stderr)  # it was there to leak
        self.assertNotIn(self.SECRET, self.recorded())


class Approval(StatusTest):
    def event(self):
        return {"cwd": str(self.repo), "command_source": "plugin", "command_args": "001-x"}

    def test_a_session_started_by_claude_cannot_approve(self):
        self.write(".factory/001-x/spec.md", SPEC)
        with self.assertRaises(NestedSession):
            record_approval(self.event(), lambda: ["python3", "claude", "zsh", "/usr/local/bin/claude", "zsh"])
        self.assertFalse((self.run_dir / "approval.json").exists())
        self.assertEqual(self.events()[-1]["result"], "refused")
        record_approval(self.event(), lambda: ["claude", "zsh", "Terminal"])
        self.assertTrue((self.run_dir / "approval.json").exists())

    def test_the_hook_stops_the_command_when_it_refuses(self):
        self.write(".factory/001-x/spec.md", SPEC)
        claude = self.temp / "claude"
        claude.symlink_to("/bin/sh")
        hook = f"{sys.executable} {SCRIPTS / 'record_approval.py'}"
        # "; exit $?" keeps each shell running above the next, as claude stays above what it starts.
        inner = f"{hook}; exit $?"
        done = subprocess.run([str(claude), "-c", f"{claude} -c '{inner}'; exit $?"], env=self.env,
                              input=json.dumps(self.event()), capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("may not approve", done.stderr)
        self.assertFalse((self.run_dir / "approval.json").exists())


class AgentsCannotApprove(GuardTest):
    def test_launching_claude_with_an_approve_command_is_blocked(self):
        for command in ('claude -p "/swfactory:approve 001-x"', "claude -p '/approve 001-x'",
                        "/usr/local/bin/claude --print /swfactory:approve 001-x",
                        'echo "/swfactory:approve 001-x" | claude -p', "cd app && nohup claude -p /approve &",
                        "env FOO=1 timeout 60 claude -p '/swfactory:approve 001-x'",
                        "bash -c 'claude -p \"/swfactory:approve 001-x\"'",
                        "for i in 001-x; do claude -p \"/swfactory:approve $i\"; done"):
            self.assertBlocked("Bash", command=command)

    def test_running_a_hook_is_blocked(self):
        hook = SCRIPTS / "record_approval.py"
        for command in (f"echo '{{}}' | python3 {hook}", f"python3 {SCRIPTS / 'save_verdict.py'} < event.json",
                        f"python3 {SCRIPTS / 'note_spec.py'}", f"{hook} <<'EOF'\n{{}}\nEOF",
                        "python3 -c 'import record_approval'", f"bash -c 'python3 {hook}'"):
            self.assertBlocked("Bash", command=command)

    def test_mentioning_them_is_allowed(self):
        for command in ("grep -r /swfactory:approve adapters/claude", "cat plugin/scripts/record_approval.py",
                        "git commit -m 'block claude -p /swfactory:approve'", "claude -p 'summarise the diff'",
                        "git add adapters/claude/hooks/save_verdict.py", "echo 'run /swfactory:approve 001-x'",
                        "claude -p 'read skills/approve/SKILL.md'"):
            self.assertAllowed("Bash", command=command)

    def test_status_files_are_protected(self):
        self.start()
        for command in ("echo {} > .factory/001-x/status.json", "rm .factory/001-x/status.json",
                        "echo {} >> .factory/events.jsonl", "tee -a .factory/events.jsonl",
                        "echo {} > .factory/001-x/phase.json"):
            self.assertBlocked("Bash", command=command)
        self.assertBlocked("Write", file_path=str(self.run_dir / "status.json"))
        self.assertAllowed("Bash", command="cat .factory/001-x/status.json")
        self.assertAllowed("Bash", command=f"echo {{}} > {self.tree}/app/status.json")
        self.assertAllowed("Bash", command="echo {} > events.jsonl")


class Examples(unittest.TestCase):
    def test_every_state_has_an_example_that_fits(self):
        states = STATUS["properties"]["state"]["enum"]
        self.assertEqual(sorted(p.stem for p in EXAMPLES.glob("*.json")), sorted(states))
        for state in states:
            example = json.loads((EXAMPLES / f"{state}.json").read_text())
            self.assertEqual(problems(example, STATUS), [], state)
            self.assertEqual(example["state"], state)

    def test_the_example_events_fit(self):
        lines = (EXAMPLES.parent / "events.jsonl").read_text().splitlines()
        self.assertTrue(lines)
        for line in lines:
            self.assertEqual(problems(json.loads(line), EVENT), [], line)


if __name__ == "__main__":
    unittest.main()
