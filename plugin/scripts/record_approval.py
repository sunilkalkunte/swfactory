#!/usr/bin/env python3
"""Record what a person approved. Runs when /swfactory:approve is typed, or sent to Claude Code.

It refuses, and stops the command, in a session that another Claude Code session started.
"""
import json
import os
import sys
from datetime import datetime, timezone

from common import FactoryError, ancestor_names, main_root, open_questions, run_dir, spec_hash, write_json
from status import record as record_status


class NestedSession(Exception):
    pass


def record(event, ancestors=ancestor_names):
    if event.get("command_source") != "plugin":
        return None
    words = (event.get("command_args") or "").split()
    if not words:
        return None
    root = main_root(event.get("cwd") or ".")
    run = run_dir(root, words[0])
    spec = run / "spec.md"
    if not spec.is_file():
        return None
    text = spec.read_text(encoding="utf-8")
    if open_questions(text):
        return None
    # A hook always runs under claude. A second claude above it means an agent started this session.
    if sum(os.path.basename(name) == "claude" for name in ancestors()) > 1:
        record_status(root, words[0], "approval", "session", "refused")
        raise NestedSession("an agent may not approve a spec; this session was started by another claude")
    target = run / "approval.json"
    write_json(target, {"id": words[0], "hash": spec_hash(text),
                        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    record_status(root, words[0], "approval", "person", "recorded")
    return target


if __name__ == "__main__":
    try:
        record(json.load(sys.stdin))
    except NestedSession as error:
        print(f"Blocked by swfactory: {error}.", file=sys.stderr)
        sys.exit(2)
    except (FactoryError, ValueError, OSError) as error:
        print(f"swfactory could not record the approval: {error}", file=sys.stderr)
        sys.exit(1)
