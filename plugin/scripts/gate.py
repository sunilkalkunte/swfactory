#!/usr/bin/env python3
"""Decide whether a built feature would merge. It never pushes or merges.

    gate.py <id>

It also says whether the change is ready for a person to test: reviewed, with nothing left to fix.

Exit codes: 0 would merge, 1 needs a person.
"""
import json
import re
import shlex
import sys
from pathlib import Path

from approvals import approval_problem
from common import (BUILTIN_REVIEWERS, FactoryError, changes, escalations, git, load_config,
                    low_risk, main_root, max_rounds, parse_verdict, read_json, rounds, run_dir, ui_changed, write_json)
from status import record


def evaluate(root, feature):
    run = run_dir(root, feature)
    state = read_json(run / "run.json")
    worktree = run / "worktree"
    result = {"id": feature, "result": "needs human", "sha": "", "round": 0, "reasons": [], "verdicts": {},
              "codes": [], "stopped_at": "gate", "ci": "not checked", "test": {"ready": False, "why_not": [], "preview": False, "try": []}}
    reasons, why_not = result["reasons"], result["test"]["why_not"]

    def problem(code, reason, untestable=False):
        """Every problem needs a person. Some also mean the change is not ready to be tried. The code is for the
        status file."""
        result["codes"].append(code)
        reasons.append(reason)
        if untestable:
            why_not.append(reason)

    if not state or not worktree.is_dir():
        problem("not_started", "the build was not started by checks.py", True)
        result["stopped_at"] = "build"
        return result
    base = state["base"]
    config = load_config(root, base)
    result["test"]["preview"] = bool(config.get("preview"))
    sha = result["sha"] = git(worktree, "rev-parse", "HEAD").strip()
    spec = run / "spec.md"
    # Not a reason: the change can still pass. It only says why nothing will merge it.
    result["held_by_risk"] = (config.get("auto_merge") is True and config.get("pr") is True
                              and spec.is_file() and not low_risk(spec.read_text(encoding="utf-8")))

    invalid = approval_problem(root, feature)
    if invalid:
        problem("approval_invalid", invalid, True)
    if git(worktree, "status", "--porcelain").strip():
        problem("uncommitted_changes", "the worktree has uncommitted changes", True)
    for role, tools in config.get("reviewers", {}).items():
        for tool in sorted(set(tools) - BUILTIN_REVIEWERS):
            problem("reviewer_unavailable", f"the configured {role} reviewer {tool} is not available yet")
    for code, reason in escalations(worktree, base, config):
        problem(code, reason)
    builder = read_json(run / "builder.json") or {}
    if builder.get("unsure"):
        problem("builder_unsure", "the builder was unsure; read its report")
    if builder.get("sha") != sha:
        problem("no_builder_report", "no builder report was recorded for this commit")

    done = rounds(run)
    for number, folder, _ in done[:-1]:
        for reviewer in ("security", "code", "ux", "approver"):
            if (read_json(folder / f"{reviewer}.json") or {}).get("verdict") == "escalate":
                problem("verdict_escalate", f"the {reviewer} reviewer escalated in round {number}")
    if not done or done[-1][2]["sha"] != sha:
        problem("no_check_results", "there are no check results for the current commit", True)
        result["stopped_at"] = "build"
        # A commit made after the last round is refused a check, which is how the rounds run out.
        if done and done[-1][0] >= max_rounds(config):
            problem("rounds_exhausted", f"all {max_rounds(config)} rounds are used up")
        return result
    result["round"], folder, checks = done[-1]
    if not checks["passed"]:
        failed = ", ".join(r["name"] for r in checks["results"] if r["exit_code"])
        problem("checks_failed", f"checks failed: {failed}", True)

    # Whether another round is needed, and what did not get through this one.
    again, held = not checks["passed"], set()
    required = ["security", "code", "approver"]
    if ui_changed(changes(worktree, base), config):
        required.insert(2, "ux")
    for reviewer in required:
        saved = read_json(folder / f"{reviewer}.json")
        verdict = parse_verdict_data(saved, reviewer)
        if not verdict:
            problem("verdict_missing", f"no {reviewer} verdict was saved for this round", True)
            held.add(reviewer)
            continue
        result["verdicts"][reviewer] = verdict["verdict"]
        if verdict["sha"] != sha:
            problem("stale_verdict", f"the {reviewer} verdict is for an older commit", True)
            held.add(reviewer)
            continue
        blocking = any(f["severity"] == "blocking" for f in verdict["findings"])
        again = again or blocking or verdict["verdict"] == "changes"
        if verdict["verdict"] != "pass":
            held.add(reviewer)
            problem(f"verdict_{verdict['verdict']}", f"{reviewer} verdict is {verdict['verdict']}: {verdict['summary']}",
                    verdict["verdict"] == "changes")
        if blocking:
            held.add(reviewer)
            problem("blocking_finding", f"the {reviewer} verdict has a blocking finding", True)
        if reviewer == "approver":
            criteria = verdict.get("criteria") or []
            if not criteria or any(c.get("met") is not True or person_check(c) for c in criteria):
                held.add(reviewer)
            if not criteria or not all(c.get("met") is True or person_check(c) for c in criteria):
                problem("criterion_unconfirmed", "the approver did not confirm every acceptance criterion", True)
            for criterion in filter(person_check, criteria):
                name = str(criterion.get("id", ""))
                name = name if re.fullmatch(r"AC-\d+", name) else "a criterion"
                # The reason reaches the status file, so the approver's words stay out of it.
                problem("person_check", f"a person has to check {name}")
                result["test"]["try"].append(f"{name}: {person_check(criterion)}")
    limit = max_rounds(config)
    if again and result["round"] >= limit:
        problem("rounds_exhausted", f"all {limit} rounds are used up")
    if not checks["passed"]:
        result["stopped_at"] = "checks"
    elif held - {"approver"}:
        result["stopped_at"] = "review"
    elif held:
        result["stopped_at"] = "approval"
    result["test"]["ready"] = not why_not
    if not reasons:
        result["result"] = "would merge"
    return result


def person_check(criterion):
    """What a person has to try for this criterion, on one line, or "" if nothing."""
    text = criterion.get("person_check")
    return " ".join(text.split()) if isinstance(text, str) else ""


def parse_verdict_data(saved, reviewer):
    return parse_verdict(json.dumps(saved), reviewer) if saved else None


def testing(result, public=False):
    test = result["test"]
    if not test["ready"]:
        return "not ready. " + "; ".join(test["why_not"])
    if not test["preview"]:
        return "reviewed and ready, but the config has no preview command, so there is no link"
    if public:
        return "ready"  # the command holds a path on this machine, which names the person
    script = Path(__file__).resolve().with_name("preview.py")
    return f"ready. Start the link with: python3 {shlex.quote(str(script))} {result['id']}"


def report(result, public=False):
    lines = [f"# {result['id']}: {result['result']}", "", f"- Commit: {result['sha']}",
             f"- Rounds used: {result['round']}", f"- CI: {result['ci']}", f"- Test: {testing(result, public)}",
             "", "## Verdicts", ""]
    if result.get("held_by_risk") and result["result"] == "would merge":
        lines.insert(-3, "- Auto-merge: no. The spec does not say risk: low, so a person merges it")
    lines += [f"- {name}: {verdict}" for name, verdict in result["verdicts"].items()] or ["- none"]
    lines += ["", "## Reasons a person must decide", ""]
    lines += [f"- {reason}" for reason in result["reasons"]] or ["- none"]
    if result["test"].get("try"):
        lines += ["", "## Check these yourself", ""] + [f"- {item}" for item in result["test"]["try"]]
    return "\n".join(lines) + "\n"


def main(argv):
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 1
    root = None
    try:
        root = main_root(".")
        result = evaluate(root, argv[0])
        run = run_dir(root, argv[0])
        run.mkdir(parents=True, exist_ok=True)
        write_json(run / "result.json", result)
        (run / "result.md").write_text(report(result), encoding="utf-8")
        record(root, argv[0], "gate", "gate", result["result"], result["sha"], phase={"held": None, "step": None})
    except (FactoryError, ValueError, KeyError, OSError) as error:
        if root:
            record(root, argv[0], "gate_error", "gate", phase={"held": {"code": "gate_error", "stopped_at": "gate"},
                                                          "step": None})
        print(f"needs human: the gate could not run: {error}", file=sys.stderr)
        return 1
    print(report(result))
    return 0 if result["result"] == "would merge" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
