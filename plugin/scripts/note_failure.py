#!/usr/bin/env python3
"""Note on a task's status that an agent, or the session running it, stopped on an API error.

Claude Code runs it on StopFailure, which fires for the main session and for a subagent. It keeps a fixed
code and the role, never the error's text, which can hold anything. Nothing is decided from it.
"""
import json
import re
import sys

from common import CONFIG, main_root, read_json
from note_activity import ROLES
from status import now, record


def only_task(root, session):
    """The one task this session has worked on that is still under way, or None if that is not exactly one."""
    factory = root / ".factory"
    found = set()
    for path in (factory / ".activity").glob("[!.]*/*.json"):
        if (read_json(path) or {}).get("session") != session:
            continue
        run = factory / path.parent.name
        state = (read_json(run / "status.json") or {}).get("state")
        if not (run / "result.json").exists() and state not in ("merged", "stopped"):
            found.add(run.name)
    return found.pop() if len(found) == 1 else None


def note(event):
    root = main_root(event.get("cwd") or ".").resolve()
    if not (root / CONFIG).is_file():
        return
    role = ROLES.get(event.get("agent_type"))
    if event.get("agent_id") and not role:
        return  # another agent, not one of the factory's
    agent = str(event.get("agent_id") or "")
    task = None
    if role and re.fullmatch(r"[A-Za-z0-9_-]+", agent):
        task = (read_json(root / ".factory" / ".activity" / ".agents" / f"{agent}.json") or {}).get("task")
    task = task or only_task(root, str(event.get("session_id")))
    if not task:
        return
    code = "rate_limit" if event.get("error") == "rate_limit" else "api_error"
    actor = role or "session"
    record(root, task, "failure", actor, code, phase={"failure": {"code": code, "actor": actor, "at": now()}})


if __name__ == "__main__":
    try:
        note(json.load(sys.stdin))
    except Exception:
        pass  # only a display depends on this
