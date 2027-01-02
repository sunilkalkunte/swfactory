"""A task's status file and the repository's event log, for a UI to read.

Only scripts and hooks write them, through record(). The gate never reads them. They hold no check
output, error text or reviewers' prose, and a failure here never changes what a script decides.
"""
import json
import re
import sys
from datetime import datetime, timezone

from approvals import approval_problem
from common import (CONFIG, fixed_reason, load_config, low_risk, parse_verdict, read_json, rounds, run_dir, spec_status,
                    worktrees, write_json)

VERSION = 1
# The tier each agent runs at, as in the build and new skills.
TIERS = {"spec-writer": "standard", "builder": "strong", "security": "strong", "code": "standard",
         "ux": "standard", "approver": "strong"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def github_time(value):
    """A time GitHub gave, written as events write times, or None if it gave none."""
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return when.astimezone(timezone.utc).isoformat(timespec="seconds")


def configured_model(root, run, actor):
    """The model the config asks for. No hook is told which model really ran."""
    tier = TIERS.get(actor)
    if not tier:
        return None
    state = read_json(run / "run.json")
    try:
        config = load_config(root, state["base"]) if state else read_json(root / CONFIG)
        return config["models"][tier]
    except Exception:
        return None


def current_commit(root, run):
    """The commit in the task's worktree, or the last one checked if the worktree is gone."""
    worktree = run / "worktree"
    for tree in worktrees(root):
        if tree["path"] == worktree and worktree.is_dir():
            return tree["head"]
    done = rounds(run)
    return done[-1][2]["sha"] if done else None


def build(root, feature, state=None):
    """The status as the task's records show it. state names a moment that they cannot show."""
    run = run_dir(root, feature)
    spec = (run / "spec.md").read_text(encoding="utf-8")
    started = read_json(run / "run.json")
    done = rounds(run)
    number, folder, checks = done[-1] if done else (0, None, None)
    commit = current_commit(root, run) if started else None
    result = read_json(run / "result.json")
    if not result or not started or result.get("sha") != commit:
        result = None
    # Only what belongs to the current commit is shown.
    current = checks if checks and checks["sha"] == commit else None

    verdicts = {}
    if current:
        for name in ("security", "code", "ux", "approver"):
            saved = read_json(folder / f"{name}.json")
            verdict = parse_verdict(json.dumps(saved), name) if saved else None
            if verdict and verdict["sha"] == commit:
                severities = [finding["severity"] for finding in verdict["findings"]]
                verdicts[name] = {"verdict": verdict["verdict"], "blocking": severities.count("blocking"),
                                  "advisory": severities.count("advisory")}

    if state is None:
        if started and started.get("merged"):
            state = "merged"
        elif not started:
            approved = spec_status(spec) == "approved" and approval_problem(root, feature) is None
            state = "approved" if approved else "awaiting_approval"
        elif result:
            state = "would_merge" if result["result"] == "would merge" else "needs_human"
        elif not checks:
            state = "building"
        else:
            state = "reviewing" if checks["passed"] else "checks_failed"

    risk = re.search(r"^risk:\s*(low|high)\s*$", spec, re.MULTILINE)
    return {
        "version": VERSION,
        "id": feature,
        "state": state,
        "risk": risk.group(1) if risk else None,
        "round": number,
        "branch": f"factory/{feature}" if started else None,
        "commit": commit,
        "checks": [{"name": r["name"], "exit_code": r["exit_code"]} for r in current["results"]] if current else [],
        "verdicts": verdicts,
        "changed_lines": current.get("changed_lines") if current else None,
        "reasons": [fixed_reason(reason) for reason in result["reasons"]] if result else [],
        "ci": result.get("ci") if result else None,
        "pr": started.get("pr") if started else None,
        "updated": now(),
    }


def write(root, feature, action, actor, result, commit, state, reasons, merged_at):
    run = run_dir(root, feature)
    if not (run / "spec.md").is_file():
        return
    with open(run.parent / ".lock", "a") as lock:
        try:
            import fcntl  # not on Windows, and the guard must still load there
            fcntl.flock(lock, fcntl.LOCK_EX)
        except ImportError:
            pass
        status = build(root, feature, state)
        event = {"version": VERSION, "time": status["updated"], "task": feature, "actor": actor,
                 "model": configured_model(root, run, actor), "commit": commit or status["commit"],
                 "action": action, "result": result}
        if action == "merge":
            # "low" only where the merge rule reads it as low.
            low = low_risk((run / "spec.md").read_text(encoding="utf-8"))
            event.update(risk="low" if low else "high" if status["risk"] == "high" else None,
                         changed_lines=status["changed_lines"], reasons=list(reasons))
            if merged_at:
                event["merged_at"] = merged_at
        # Reviewers finish together, so the file is rebuilt and both are written while the lock is held.
        write_json(run / "status.json", status)
        with open(run.parent / "events.jsonl", "a", encoding="utf-8") as log:
            log.write(json.dumps(event) + "\n")


def record(root, feature, action, actor, result="", commit=None, state=None, reasons=(), merged_at=None):
    """Add an event and rewrite the task's status. It reports its own failures and never raises."""
    try:
        write(root, feature, action, actor, result, commit, state, reasons, merged_at)
    except Exception as error:
        print(f"swfactory could not update the status of {feature}: {type(error).__name__}", file=sys.stderr)
