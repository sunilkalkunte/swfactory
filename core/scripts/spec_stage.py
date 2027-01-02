#!/usr/bin/env python3
"""Say where a spec that is not written yet stands, for the status file. The new skill runs it.

    spec_stage.py questions <id>   the spec writer asked questions
    spec_stage.py split <id>       the spec writer proposed splitting the feature
    spec_stage.py drafting <id>    the answers are in and the spec writer starts again
    spec_stage.py splits           list the tasks that wait on a split
    spec_stage.py close <id>       close one of those, once the person has said to

Nothing is decided from what it writes. Exit codes: 0, or 2 cannot go on.
"""
import sys

from common import FactoryError, main_root, read_json, run_dir
from status import record

# command: (phase to keep, event action, actor, event result)
MOVES = {
    "questions": ({"state": "needs_answers", "codes": ["questions"]}, "answers_needed", "session", "questions"),
    "split": ({"state": "needs_answers", "codes": ["split"]}, "answers_needed", "session", "split"),
    "drafting": ({"state": "drafting", "codes": None}, "draft_started", "session", ""),
    "close": ({"state": "stopped", "codes": None}, "stopped", "person", ""),
}


def waits_on_split(run):
    phase = read_json(run / "phase.json")
    return (isinstance(phase, dict) and phase.get("state") == "needs_answers" and phase.get("codes") == ["split"]
            and not (run / "spec.md").exists() and not (run / "run.json").exists())


def splits(root):
    return [run.name for run in sorted((root / ".factory").glob("*")) if waits_on_split(run)]


def move(root, command, feature):
    run = run_dir(root, feature)
    if command == "close":
        if not waits_on_split(run):
            raise FactoryError(f"{feature} is not waiting on a split, so it was not closed")
    elif ((read_json(run / "phase.json") or {}).get("state") not in ("drafting", "needs_answers")
          or (run / "spec.md").exists()):
        raise FactoryError(f"{feature} is not a task whose spec is being written")
    phase, action, actor, result = MOVES[command]
    record(root, feature, action, actor, result, phase=phase)


def main(argv):
    if argv != ["splits"] and not (len(argv) == 2 and argv[0] in MOVES):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        root = main_root(".")
        if argv == ["splits"]:
            print("\n".join(splits(root)))
        else:
            move(root, *argv)
    except (FactoryError, OSError) as error:
        print(f"Cannot go on: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
