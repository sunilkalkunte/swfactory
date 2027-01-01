#!/usr/bin/env python3
"""Record how a merged change turned out. Runs when /swfactory:outcome is typed, or sent to Claude Code.

It refuses, and stops the command, in a session that another Claude Code session started.
"""
import json
import os
import sys
from datetime import datetime, timezone

from common import FactoryError, ancestor_names, main_root, read_json, run_dir, write_json
from status import record as record_status

OUTCOMES = ("fine", "fix", "reverted")


class Refused(Exception):
    pass


def record(event, ancestors=ancestor_names):
    if event.get("command_source") != "plugin":
        return None
    words = (event.get("command_args") or "").split()
    if len(words) != 2 or words[1] not in OUTCOMES:
        raise Refused("give a task id and one of: " + ", ".join(OUTCOMES))
    feature, outcome = words
    root = main_root(event.get("cwd") or ".")
    target = run_dir(root, feature) / "run.json"
    state = read_json(target)
    if not isinstance(state, dict) or not state.get("merged"):
        raise Refused(f"{feature} is not recorded as merged. A merge you made on GitHub is picked up by "
                      "/swfactory:new")
    # A hook always runs under claude. A second claude above it means an agent started this session.
    if sum(os.path.basename(name) == "claude" for name in ancestors()) > 1:
        raise Refused("an agent may not record an outcome; this session was started by another claude")
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_json(target, dict(state, outcome={"result": outcome, "at": at}))
    record_status(root, feature, "outcome", "person", outcome, state["merged"]["sha"])
    return target


if __name__ == "__main__":
    try:
        record(json.load(sys.stdin))
    except Refused as error:
        print(f"swfactory did not record it: {error}.", file=sys.stderr)
        sys.exit(2)
    except (FactoryError, ValueError, KeyError, TypeError, OSError) as error:
        print(f"swfactory could not record the outcome: {error}", file=sys.stderr)
        sys.exit(2)
