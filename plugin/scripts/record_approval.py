#!/usr/bin/env python3
"""Record what a person approved. Runs only when a person types /swfactory:approve."""
import json
import sys
from datetime import datetime, timezone

from common import FactoryError, main_root, open_questions, run_dir, spec_hash, write_json


def record(event):
    if event.get("command_source") != "plugin":
        return None
    words = (event.get("command_args") or "").split()
    if not words:
        return None
    run = run_dir(main_root(event.get("cwd") or "."), words[0])
    spec = run / "spec.md"
    if not spec.is_file():
        return None
    text = spec.read_text(encoding="utf-8")
    if open_questions(text):
        return None
    target = run / "approval.json"
    write_json(target, {"id": words[0], "hash": spec_hash(text),
                        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return target


if __name__ == "__main__":
    try:
        record(json.load(sys.stdin))
    except (FactoryError, ValueError, OSError) as error:
        print(f"swfactory could not record the approval: {error}", file=sys.stderr)
        sys.exit(1)
