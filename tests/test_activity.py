"""What each agent is doing, recorded for a UI."""
import json
import unittest

from helpers import ROOT, SCRIPTS, SPEC, RepoTest
from test_hooks import GuardTest
from test_status import problems

SCHEMA = json.loads((ROOT / "core" / "activity.schema.json").read_text())


class Activity(RepoTest):
    def setUp(self):
        super().setUp()
        self.write(".factory/001-x/spec.md", SPEC)
        self.tree.mkdir(parents=True)

    def hook(self, name, role="builder", agent="a1", session="s1", tool=None, **given):
        kind = {"security": "swfactory:security-reviewer", "code": "swfactory:code-reviewer"}
        event = {"cwd": str(self.repo), "hook_event_name": name, "session_id": session,
                 "agent_id": agent, "agent_type": kind.get(role, f"swfactory:{role}")}
        if tool:
            event.update(tool_name=tool, tool_input=given)
        done = self.script("note_activity.py", event=event)
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def activity(self, role="builder", task="001-x"):
        record = json.loads((self.repo / ".factory" / ".activity" / task / f"{role}.json").read_text())
        self.assertEqual(problems(record, SCHEMA), [])
        return record

    def test_a_command_is_running_until_it_ends_and_is_not_kept(self):
        command = f"cd {self.tree} && TOKEN=hunter2 pytest"
        self.hook("SubagentStart")
        self.hook("PreToolUse", tool="Bash", command=command)
        self.assertEqual((self.activity()["doing"], self.activity()["running"]), ("running a command", True))
        for end in ("PostToolUse", "PostToolUseFailure"):
            self.hook(end, tool="Bash", command=command)
            self.assertFalse(self.activity()["running"])
        self.assertIsNone(self.activity()["finished"])
        kept = "".join(p.read_text() for p in (self.repo / ".factory" / ".activity").rglob("*.json"))
        self.assertNotIn("hunter2", kept)
        self.assertNotIn("pytest", kept)

    def test_the_file_is_shown_relative_to_the_worktree_or_left_out(self):
        for given, shown in ((self.tree / "app" / "x.py", "app/x.py"), (self.repo / "README.md", "README.md"),
                             (self.run_dir / "spec.md", None), ("/etc/passwd", None)):
            with self.subTest(given=given):
                self.hook("PreToolUse", tool="Read", file_path=str(self.run_dir / "spec.md"))
                self.hook("PreToolUse", tool="Edit", file_path=str(given))
                self.assertEqual(self.activity()["file"], shown)

    def test_agents_and_tasks_at_once_are_kept_apart(self):
        self.write(".factory/002-y/spec.md", SPEC)
        other = self.repo / ".factory" / "002-y" / "spec.md"
        self.hook("PreToolUse", "security", "a1", tool="Read", file_path=str(self.run_dir / "spec.md"))
        self.hook("PreToolUse", "code", "a2", tool="Read", file_path=str(self.run_dir / "spec.md"))
        self.hook("PreToolUse", "code", "a3", tool="Read", file_path=str(other))
        self.assertEqual(self.activity("security")["agent"], "a1")
        self.assertEqual(self.activity("code")["agent"], "a2")
        self.assertEqual(self.activity("code", "002-y")["agent"], "a3")

    def test_stopping_and_ending_the_session(self):
        spec = str(self.run_dir / "spec.md")
        self.hook("PreToolUse", "security", "a1", tool="Read", file_path=spec)
        self.hook("SubagentStop", "security", "a1")
        self.hook("PreToolUse", tool="Read", file_path=spec, agent="a2")
        self.script("note_activity.py", event={"cwd": str(self.repo), "hook_event_name": "SessionEnd",
                                               "session_id": "s1"})
        self.assertEqual(self.activity("security")["ended"], "finished")
        self.assertEqual((self.activity()["ended"], self.activity()["running"]), ("session ended", False))

    def test_a_spec_writer_belongs_to_the_spec_it_writes(self):
        self.write(".factory/002-y/spec.md", SPEC)
        mine = str(self.repo / ".factory" / "002-y" / "spec.md")
        self.hook("PreToolUse", "spec-writer", tool="Read", file_path=str(self.run_dir / "spec.md"))
        self.assertFalse((self.repo / ".factory" / ".activity" / "001-x").exists())
        self.hook("PreToolUse", "spec-writer", tool="Write", file_path=mine)
        self.assertEqual(self.activity("spec-writer", "002-y")["doing"], "editing")
        self.assertFalse((self.repo / ".factory" / ".activity" / "001-x").exists())

    def test_a_resumed_agent_is_no_longer_finished(self):
        spec = str(self.run_dir / "spec.md")
        for resume in ("SubagentStart", "PreToolUse"):
            self.hook("PreToolUse", tool="Read", file_path=spec)
            self.hook("SubagentStop")
            self.hook(resume, **({"tool": "Read", "file_path": spec} if resume == "PreToolUse" else {}))
            self.assertEqual((self.activity()["finished"], self.activity()["ended"]), (None, None))

    def test_a_call_that_names_no_task_keeps_the_one_known(self):
        self.hook("PreToolUse", tool="Read", file_path=str(self.run_dir / "spec.md"))
        self.hook("PreToolUse", tool="Read", file_path=str(self.repo / "README.md"))
        self.assertEqual(self.activity()["file"], "README.md")

    def test_others_write_nothing(self):
        for agent in ("general-purpose", None):
            self.script("note_activity.py", event={"cwd": str(self.repo), "hook_event_name": "PreToolUse",
                        "agent_type": agent, "agent_id": "a1", "tool_name": "Read",
                        "tool_input": {"file_path": str(self.run_dir / "spec.md")}})
        (self.repo / "factory.config.json").unlink()
        self.hook("PreToolUse", tool="Read", file_path=str(self.run_dir / "spec.md"))
        self.assertFalse((self.repo / ".factory" / ".activity").exists())

    def test_bad_input_never_fails(self):
        for event in ([], "x", {"hook_event_name": "PreToolUse", "cwd": "/nowhere", "agent_id": "a",
                                "agent_type": "swfactory:builder"}):
            self.assertEqual(self.script("note_activity.py", event=event).returncode, 0)

    def test_the_example_fits(self):
        example = json.loads((ROOT / "docs" / "examples" / "activity.json").read_text())
        self.assertEqual(problems(example, SCHEMA), [])


class Guarded(GuardTest):
    def test_agents_cannot_write_or_fake_activity(self):
        self.assertBlocked("Bash", command="echo x > .factory/.activity/001-x/notes")
        self.assertBlocked("Bash", command=f'python3 "{SCRIPTS / "note_activity.py"}"')
        self.assertBlocked("Write", file_path=str(self.repo / ".factory/.activity/001-x/builder.json"), content="x")


if __name__ == "__main__":
    unittest.main()
