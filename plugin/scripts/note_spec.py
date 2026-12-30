#!/usr/bin/env python3
"""Update a task's status when an agent writes or edits its spec."""
import json
import sys
from pathlib import Path

from common import CONFIG, FactoryError, main_root
from status import record


def note(event):
    cwd = event.get("cwd") or "."
    path = (event.get("tool_input") or {}).get("file_path")
    if not path:
        return
    root = main_root(cwd).resolve()
    path = (Path(cwd) / path).resolve()
    records = root / ".factory"
    if not (root / CONFIG).is_file() or path.name != "spec.md" or path.parent.parent != records:
        return
    actor = "spec-writer" if event.get("agent_type") == "swfactory:spec-writer" else "session"
    record(root, path.parent.name, "spec_written", actor)


if __name__ == "__main__":
    try:
        note(json.load(sys.stdin))
    except (FactoryError, ValueError, OSError, IndexError):
        pass  # not a factory repository; there is nothing to note
