#!/usr/bin/env python3
"""Save a reviewer's verdict straight from its report, so nobody retypes it.

In auto mode the report arrives through the SubagentHandback tool; otherwise it is the
subagent's last message. Anything that is not a well-formed verdict is ignored.
"""
import json
import sys

from common import STRICTNESS, FactoryError, parse_verdict, read_json, rounds, run_dir, worktrees, write_json
from status import record

REVIEWERS = {
    "swfactory:security-reviewer": "security",
    "swfactory:code-reviewer": "code",
    "swfactory:ux-reviewer": "ux",
    "swfactory:approver": "approver",
}


def save(event):
    reviewer = REVIEWERS.get(event.get("agent_type"))
    if not reviewer:
        return None
    if event.get("hook_event_name") == "PostToolUse":
        if event.get("tool_name") != "SubagentHandback":
            return None
        report = event.get("tool_input", {}).get("message")
    else:
        report = event.get("last_assistant_message")
    verdict = parse_verdict(report, reviewer)
    if not verdict:
        return None
    trees = worktrees(event.get("cwd") or ".")
    for tree in trees:
        if tree["head"] != verdict["sha"] or not tree["branch"].startswith("factory/"):
            continue
        feature = tree["branch"].removeprefix("factory/")
        done = rounds(run_dir(trees[0]["path"], feature))
        if done and done[-1][2]["sha"] == verdict["sha"]:
            target = done[-1][1] / f"{reviewer}.json"
            saved = read_json(target)
            # The strictest verdict for a commit wins.
            if saved and STRICTNESS.get(saved.get("verdict"), 0) > STRICTNESS[verdict["verdict"]]:
                return None
            write_json(target, verdict)
            record(trees[0]["path"], feature, "verdict", reviewer, verdict["verdict"], verdict["sha"])
            return target
    return None


if __name__ == "__main__":
    try:
        save(json.load(sys.stdin))
    except (FactoryError, ValueError, OSError) as error:
        print(f"swfactory could not save a verdict: {error}", file=sys.stderr)
        sys.exit(1)
