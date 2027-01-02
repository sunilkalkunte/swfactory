"""A task's status file and the repository's event log, for a UI to read.

Only scripts and hooks write them, through record(). The gate never reads them. They hold no check
output, error text or reviewers' prose, and a failure here never changes what a script decides.
"""
import json
import sys
from datetime import datetime, timezone

from approvals import approval_problem
from common import (CONFIG, fixed_reason, load_config, max_rounds, parse_verdict, read_json, rounds, run_dir,
                    spec_risk, spec_status, spec_title, worktrees, write_json)

VERSION = 2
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
    try:
        return config_of(root, read_json(run / "run.json"))["models"][tier]
    except Exception:
        return None


def config_of(root, state):
    """The config as the build reads it: at its base commit, or in the repository before it starts. {} if neither."""
    try:
        config = load_config(root, state["base"]) if state else read_json(root / CONFIG)
    except Exception:
        return {}
    return config if isinstance(config, dict) else {}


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
    # A task whose spec is not written yet has only phase.json, which says where it is.
    spec = (run / "spec.md").read_text(encoding="utf-8") if (run / "spec.md").is_file() else ""
    phase = read_json(run / "phase.json") or {}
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

    given = state
    if state is None:
        if not spec:
            state = phase.get("state") or "drafting"
        elif started and started.get("merged"):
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

    # Something that failed after the records were made, for this commit. Nothing else shows it.
    held = phase.get("held")
    if not held or held.get("commit") != commit or given or state == "merged":
        held = None
    if held:
        state = "needs_human"
    # The builder in a fix round, or the approver, at work. Nothing in the task's other records says so.
    step = phase.get("step")
    if step and not given and state != "merged" and (
            step.get("round") == number if step["name"] == "building" else step.get("commit") == commit):
        state = step["name"]
    waiting = state in ("needs_human", "needs_answers")
    if state in ("needs_answers", "stopped"):
        stopped_at = "spec"
    elif waiting:
        stopped_at = (held or {}).get("stopped_at") or (result or {}).get("stopped_at")
    else:
        stopped_at = None
    refusal = phase.get("merge_refusal")
    merged = (started or {}).get("merged")
    outcome = (started or {}).get("outcome")
    # A result saved before reasons had codes has none.
    codes = [held["code"]] if held else []
    if state == "needs_answers":
        codes = phase.get("codes") or []
    if result and result["result"] != "would merge":
        codes = (result.get("codes") or ["unrecorded"]) + codes
    updated = now()
    return {
        "version": VERSION,
        "id": feature,
        "title": spec_title(spec),
        "state": state,
        "state_since": updated,
        "risk": spec_risk(spec),
        "round": number,
        "max_rounds": max_rounds(config_of(root, started)),
        "branch": f"factory/{feature}" if started else None,
        "commit": commit,
        "checks": [{"name": r["name"], "exit_code": r["exit_code"]} for r in current["results"]] if current else [],
        "verdicts": verdicts,
        "changed_lines": current.get("changed_lines") if current else None,
        "reasons": [fixed_reason(reason) for reason in result["reasons"]] if result else [],
        "stopped_at": stopped_at,
        "reason_codes": list(dict.fromkeys(codes or ["unrecorded"])) if waiting else [],
        "failure": phase.get("failure") if state != "merged" else None,
        "outcome": {"result": outcome["result"], "at": outcome["at"]} if merged and outcome else None,
        "merge_refusal": refusal["codes"] if refusal and refusal["sha"] == commit and state != "merged" else [],
        "ci": result.get("ci") if result else None,
        "pr": started.get("pr") if started else None,
        "updated": updated,
    }


def save_phase(root, run, changes):
    """Keep what the task's other records cannot show. A value of None removes it."""
    phase = read_json(run / "phase.json") or {}
    for name, value in changes.items():
        if value is None:
            phase.pop(name, None)
        elif name == "held":
            phase[name] = dict(value, commit=current_commit(root, run) if (run / "run.json").is_file() else None)
        else:
            phase[name] = value
    if phase or (run / "phase.json").is_file():
        write_json(run / "phase.json", phase)


def write(root, feature, action, actor, result, commit, state, reasons, merged_at, phase):
    run = run_dir(root, feature)
    # Not any folder: the gate makes one for whatever id it is given.
    if not ((run / "spec.md").is_file() or (run / "phase.json").is_file()):
        return
    with open(run.parent / ".lock", "a") as lock:
        try:
            import fcntl  # not on Windows, and the guard must still load there
            fcntl.flock(lock, fcntl.LOCK_EX)
        except ImportError:
            pass
        saved = read_json(run / "phase.json") or {}
        failure = saved.get("failure")
        changes = dict(phase or {})
        # Checked under the lock, so calls made together log one start.
        if changes.get("step") and saved.get("step") == changes["step"] and not failure:
            return
        # The next step clears a failure. Another reviewer's verdict is not that: reviewers run together.
        if failure and action != "failure" and (action != "verdict" or actor == failure["actor"]):
            changes["failure"] = None
        if changes:
            save_phase(root, run, changes)
        status = build(root, feature, state)
        before = read_json(run / "status.json")
        if isinstance(before, dict) and before.get("state") == status["state"]:
            # A version 1 file has no state_since, and its last write is the nearest there is.
            status["state_since"] = before.get("state_since") or before.get("updated") or status["updated"]
        event = {"version": VERSION, "time": status["updated"], "task": feature, "actor": actor,
                 "model": configured_model(root, run, actor), "commit": commit or status["commit"],
                 "action": action, "result": result}
        if action == "merge":
            event.update(risk=status["risk"], changed_lines=status["changed_lines"], reasons=list(reasons))
            if merged_at:
                event["merged_at"] = merged_at
        # Reviewers finish together, so the file is rebuilt and both are written while the lock is held.
        write_json(run / "status.json", status)
        with open(run.parent / "events.jsonl", "a", encoding="utf-8") as log:
            log.write(json.dumps(event) + "\n")


def start_step(root, feature, name):
    """Note that the builder or the approver is at work, from its own tool calls. It never raises."""
    try:
        run = run_dir(root, feature)
        started = read_json(run / "run.json")
        if not started or started.get("merged") or not (run / "worktree").is_dir():
            return
        if name == "building":
            done = rounds(run)
            if not done:
                return  # the first round already shows as building
            step, action, actor = {"name": name, "round": done[-1][0]}, "fix_round_started", "builder"
        else:
            step, action, actor = {"name": name, "commit": current_commit(root, run)}, "approval_started", "approver"
        record(root, feature, action, actor, phase={"step": step, "held": None})
    except Exception as error:
        print(f"swfactory could not update the status of {feature}: {type(error).__name__}", file=sys.stderr)


def record(root, feature, action, actor, result="", commit=None, state=None, reasons=(), merged_at=None,
           phase=None):
    """Add an event and rewrite the task's status. It reports its own failures and never raises."""
    try:
        write(root, feature, action, actor, result, commit, state, reasons, merged_at, phase)
    except Exception as error:
        print(f"swfactory could not update the status of {feature}: {type(error).__name__}", file=sys.stderr)
