#!/usr/bin/env python3
"""Decide whether a built feature would merge. It never pushes or merges.

    gate.py <id>

Exit codes: 0 would merge, 1 needs a person.
"""
import json
import sys

from common import (BUILTIN_REVIEWERS, FactoryError, approval_problem, changes, escalations, git, load_config,
                    main_root, parse_verdict, read_json, rounds, run_dir, ui_changed, write_json)
from status import record


def evaluate(root, feature):
    run = run_dir(root, feature)
    state = read_json(run / "run.json")
    worktree = run / "worktree"
    result = {"id": feature, "result": "needs human", "sha": "", "round": 0, "reasons": [], "verdicts": {},
              "ci": "not checked"}
    reasons = result["reasons"]
    if not state or not worktree.is_dir():
        reasons.append("the build was not started by checks.py")
        return result
    base = state["base"]
    config = load_config(root, base)
    sha = result["sha"] = git(worktree, "rev-parse", "HEAD").strip()

    problem = approval_problem(root, feature)
    if problem:
        reasons.append(problem)
    if git(worktree, "status", "--porcelain").strip():
        reasons.append("the worktree has uncommitted changes")
    for role, tools in config.get("reviewers", {}).items():
        for tool in sorted(set(tools) - BUILTIN_REVIEWERS):
            reasons.append(f"the configured {role} reviewer {tool} is not available yet")
    reasons.extend(escalations(worktree, base, config))

    done = rounds(run)
    if not done or done[-1][2]["sha"] != sha:
        reasons.append("there are no check results for the current commit")
        return result
    result["round"], folder, checks = done[-1]
    if not checks["passed"]:
        failed = ", ".join(r["name"] for r in checks["results"] if r["exit_code"])
        reasons.append(f"checks failed: {failed}")

    required = ["security", "code", "approver"]
    if ui_changed(changes(worktree, base), config):
        required.insert(2, "ux")
    for reviewer in required:
        saved = read_json(folder / f"{reviewer}.json")
        verdict = parse_verdict_data(saved, reviewer)
        if not verdict:
            reasons.append(f"no {reviewer} verdict was saved for this round")
            continue
        result["verdicts"][reviewer] = verdict["verdict"]
        if verdict["sha"] != sha:
            reasons.append(f"the {reviewer} verdict is for an older commit")
        elif verdict["verdict"] != "pass":
            reasons.append(f"{reviewer} verdict is {verdict['verdict']}: {verdict['summary']}")
        elif any(f["severity"] == "blocking" for f in verdict["findings"]):
            reasons.append(f"the {reviewer} verdict has a blocking finding")
        elif reviewer == "approver":
            criteria = verdict.get("criteria") or []
            if not criteria or not all(c.get("met") is True for c in criteria):
                reasons.append("the approver did not confirm every acceptance criterion")
    if not reasons:
        result["result"] = "would merge"
    return result


def parse_verdict_data(saved, reviewer):
    return parse_verdict(json.dumps(saved), reviewer) if saved else None


def report(result):
    lines = [f"# {result['id']}: {result['result']}", "", f"- Commit: {result['sha']}",
             f"- Rounds used: {result['round']}", f"- CI: {result['ci']}", "", "## Verdicts", ""]
    lines += [f"- {name}: {verdict}" for name, verdict in result["verdicts"].items()] or ["- none"]
    lines += ["", "## Reasons a person must decide", ""]
    lines += [f"- {reason}" for reason in result["reasons"]] or ["- none"]
    return "\n".join(lines) + "\n"


def main(argv):
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 1
    try:
        root = main_root(".")
        result = evaluate(root, argv[0])
        run = run_dir(root, argv[0])
        run.mkdir(parents=True, exist_ok=True)
        write_json(run / "result.json", result)
        (run / "result.md").write_text(report(result), encoding="utf-8")
        record(root, argv[0], "gate", "gate", result["result"], result["sha"])
    except (FactoryError, ValueError, KeyError) as error:
        print(f"needs human: the gate could not run: {error}", file=sys.stderr)
        return 1
    print(report(result))
    return 0 if result["result"] == "would merge" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
