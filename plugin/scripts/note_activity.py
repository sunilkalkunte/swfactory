#!/usr/bin/env python3
"""Record what each swfactory agent is doing now, for a UI: one file for each task and role.

    .factory/.activity/<id>/<role>.json

It holds times, the kind of action and at most a file path. Never a command, output or prompt, which can hold
a secret. It runs on every tool call, so it leaves early unless a swfactory agent made it, and it never
fails or blocks: nothing is decided from these files. A call by the builder or the approver also moves the
task's status.
"""
import json
import re
import sys
from pathlib import Path

ROLES = {"swfactory:spec-writer": "spec-writer", "swfactory:builder": "builder",
         "swfactory:security-reviewer": "security", "swfactory:code-reviewer": "code",
         "swfactory:ux-reviewer": "ux", "swfactory:approver": "approver"}
# The agents whose work is a state of the task.
STEPS = {"builder": "building", "approver": "approving"}
DOING = {"Read": "reading", "Grep": "reading", "Glob": "reading", "Edit": "editing", "Write": "editing",
         "NotebookEdit": "editing", "Bash": "running a command"}
TASK = re.compile(r"\.factory/([a-z0-9][a-z0-9-]*)/")


def shown_path(root, task, given):
    """The file within the task's worktree or the repository, or None for anywhere else."""
    if not isinstance(given, str) or not Path(given).is_absolute():
        return None
    path = Path(given).resolve()
    for base in (root / ".factory" / task / "worktree", root):
        if path.is_relative_to(base):
            inside = path.relative_to(base)
            # The factory's own records are not the project's files.
            return None if inside.parts[:1] == (".factory",) else inside.as_posix()
    return None


def named_task(root, role, event):
    """The task this call shows the agent to be on, or None.

    A spec writer reads earlier specs for reference, so only the spec it writes says which task is its own.
    """
    given = event.get("tool_input") or {}
    if role == "spec-writer":
        if event.get("tool_name") not in ("Write", "Edit"):
            return None
        path = given.get("file_path")
        given = {"file_path": path} if isinstance(path, str) and path.endswith("/spec.md") else {}
    for value in given.values():
        found = TASK.search(value) if isinstance(value, str) else None
        if found and (root / ".factory" / found.group(1)).is_dir():
            return found.group(1)
    return None


def session_ended(event):
    cwd = Path(event.get("cwd") or ".").resolve()
    folder = next((p / ".factory" / ".activity" for p in (cwd, *cwd.parents)
                   if (p / ".factory" / ".activity").is_dir()), None)
    if not folder:
        return
    from common import read_json, write_json
    from status import now
    for path in folder.glob("*/*.json"):
        saved = read_json(path)
        if saved and saved.get("session") == event.get("session_id") and not saved.get("finished"):
            write_json(path, dict(saved, running=False, finished=now(), ended="session ended"))


def note(event):
    name = event.get("hook_event_name")
    if name == "SessionEnd":
        return session_ended(event)
    role = ROLES.get(event.get("agent_type"))
    agent = event.get("agent_id")
    if not role or not isinstance(agent, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", agent):
        return

    from common import CONFIG, main_root, read_json, write_json
    from status import now
    root = main_root(event.get("cwd") or ".").resolve()
    if not (root / CONFIG).is_file():
        return
    activity = root / ".factory" / ".activity"
    # Which task an agent is on is only known once a call of its own names one.
    known = activity / ".agents" / f"{agent}.json"
    seen = read_json(known)
    found = None if seen and seen["task"] else named_task(root, role, event)
    # Written only when there is something new, so calls made together cannot undo what another found.
    if not seen or found:
        seen = {"task": found, "started": seen["started"] if seen else now()}
        known.parent.mkdir(parents=True, exist_ok=True)
        write_json(known, seen)
    task = seen["task"]
    if not task:
        return
    if name == "PreToolUse" and role in STEPS:
        from status import start_step
        start_step(root, task, STEPS[role])

    target = activity / task / f"{role}.json"
    saved = read_json(target) or {}
    if saved.get("agent") != agent:
        saved = {}
    given = event.get("tool_input") or {}
    moment = now()
    record = {"version": 1, "task": task, "role": role, "agent": agent, "session": str(event.get("session_id")),
              "started": seen["started"], "updated": moment, "finished": saved.get("finished"),
              "ended": saved.get("ended"), "doing": saved.get("doing"), "running": False,
              "file": saved.get("file")}
    if name in ("SubagentStart", "PreToolUse"):
        record.update(finished=None, ended=None)  # it may have been resumed
    if name == "PreToolUse":
        record.update(doing=DOING.get(event.get("tool_name"), "other"), running=True,
                      file=shown_path(root, task, given.get("file_path")))
    elif name == "SubagentStop":
        record.update(finished=moment, ended="finished")
    target.parent.mkdir(parents=True, exist_ok=True)
    write_json(target, record)


if __name__ == "__main__":
    try:
        note(json.load(sys.stdin))
    except Exception:
        pass  # only a display depends on this; a tool call must never fail because of it
