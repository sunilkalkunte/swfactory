#!/usr/bin/env python3
"""Open a pull request for a built feature and wait for CI. A person merges it, unless the repository has
opted into auto-merge and nothing needs a person.

    publish.py <id>

Runs only if the config at the base commit says "pr": true. Exit codes: 0 merged or ready to merge, 1 needs a person.
"""
import json
import re
import subprocess
import sys
import time

from common import FactoryError, fixed_reason, git, load_config, main_root, read_json, remote_head, rounds, run_dir, write_json
from gate import evaluate, report
from merge_change import merge, opted_in
from status import record

LABEL = "needs-human"


def gh(cwd, *args, check=True):
    done = subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True)
    if check and done.returncode:
        raise FactoryError(f"gh {' '.join(args[:2])}: {done.stderr.strip()}")
    return done


def full_detail(worktree, config):
    """Whether the pull request may carry the spec and the reviewers' words. Unless the config asks for it, only
    where the repository is known not to be public."""
    if config.get("pr_details") == "full":
        return True
    done = gh(worktree, "repo", "view", "--json", "visibility", check=False)
    try:
        return not done.returncode and json.loads(done.stdout)["visibility"] in ("PRIVATE", "INTERNAL")
    except (ValueError, KeyError, TypeError):
        return False


def brief(run, result):
    """Verdicts, counts, criteria and fixed reasons. Nothing that an agent wrote."""
    test = dict(result["test"], why_not=[fixed_reason(reason) for reason in result["test"]["why_not"]],
                **{"try": [f"{item.split(':')[0]}: see the report on the author's machine"
                           for item in result["test"]["try"]]})
    shown = dict(result, reasons=[fixed_reason(reason) for reason in result["reasons"]], test=test)
    folder = rounds(run)[-1][1]
    parts = [report(shown, public=True), "## Findings", ""]
    criteria = []
    for name in result["verdicts"]:
        verdict = read_json(folder / f"{name}.json")
        severities = [finding["severity"] for finding in verdict["findings"]]
        parts.append(f"- {name}: {severities.count('blocking')} blocking, {severities.count('advisory')} advisory")
        if name == "approver":
            criteria = verdict.get("criteria") or []
    lines = [f"- {c['id']}: {'met' if c.get('met') is True else 'not confirmed'}" for c in criteria
             if re.fullmatch(r"AC-\d+", str(c.get("id")))]
    parts += ["", "## Acceptance criteria", ""] + (lines or ["- none recorded"])
    parts += ["", "The spec and the reviewers' text are not published here. They are on the author's machine."]
    return "\n".join(parts)[:60000]


def body(run, result, full):
    if not full:
        return brief(run, result)
    spec = (run / "spec.md").read_text(encoding="utf-8")
    folder = rounds(run)[-1][1]
    parts = [report(result, public=True), "## Spec", "", spec, "## Verdict details"]
    for name in result["verdicts"]:
        parts += ["", f"<details><summary>{name}</summary>", "", "```json",
                  (folder / f"{name}.json").read_text(encoding="utf-8").strip(), "```", "</details>"]
    return "\n".join(parts)[:60000]


def wait_for_ci(worktree, branch):
    for _ in range(6):
        done = gh(worktree, "pr", "checks", branch, "--watch", check=False)
        if "no checks reported" not in done.stderr:
            return "passed" if done.returncode == 0 else "failed"
        time.sleep(10)
    return "no checks ran"


def publish(root, feature):
    run = run_dir(root, feature)
    state = read_json(run / "run.json")
    if not state:
        raise FactoryError(f"{feature} has not been started")
    if load_config(root, state["base"]).get("pr") is not True:
        return None
    if state.get("merged"):
        raise FactoryError("this feature is already merged")
    result = evaluate(root, feature)
    done = rounds(run)
    # Never push a commit whose checks, including the secret scan, did not pass.
    if not done or done[-1][2]["sha"] != result["sha"] or not done[-1][2]["passed"]:
        raise FactoryError("not pushed: the checks have not passed for this commit")
    try:
        return open_pull_request(root, feature, state, result)
    except (FactoryError, ValueError, OSError):
        # The error text can hold a remote URL with a token in it, so none of it is recorded.
        record(root, feature, "pull_request", "publish", "failed", result["sha"],
               phase={"held": {"code": "pull_request_failed", "stopped_at": "pull_request"}})
        raise


def push(worktree, branch, sha):
    """A push can report failure after GitHub has taken it, so what GitHub holds decides."""
    try:
        git(worktree, "push", "-u", "origin", branch)
    except FactoryError:
        if remote_head(worktree, branch) != sha:
            raise


def open_pull_request(root, feature, state, result):
    run = run_dir(root, feature)
    worktree = run / "worktree"
    branch = f"factory/{feature}"
    push(worktree, branch, result["sha"])
    full = full_detail(worktree, load_config(root, state["base"]))
    (run / "pr-body.md").write_text(body(run, result, full), encoding="utf-8")
    existing = gh(worktree, "pr", "view", branch, "--json", "url", check=False)
    if existing.returncode:
        title = f"{feature}: built by swfactory"
        gh(worktree, "pr", "create", "--head", branch, "--base", state["base_branch"], "--title", title,
           "--body-file", str(run / "pr-body.md"))
    opened = gh(worktree, "pr", "view", branch, "--json", "url", check=False)
    if not opened.returncode:
        write_json(run / "run.json", dict(state, pr=json.loads(opened.stdout).get("url")))
    record(root, feature, "pull_request", "publish", "open", result["sha"], "waiting_for_ci", phase={"held": None})
    result["ci"] = wait_for_ci(worktree, branch)
    pr = json.loads(gh(worktree, "pr", "view", branch, "--json", "url,headRefOid").stdout)
    result["pr"] = pr["url"]
    late = []
    if result["ci"] != "passed":
        late.append(("ci_failed", f"CI: {result['ci']}"))
    if pr["headRefOid"] != result["sha"]:
        late.append(("head_mismatch", "the pull request is not at the commit that was checked"))
    for code, reason in late:
        result["codes"].append(code)
        result["reasons"].append(reason)
    if late:
        result["stopped_at"] = "ci"
    if result["reasons"]:
        result["result"] = "needs human"
    (run / "pr-body.md").write_text(body(run, result, full), encoding="utf-8")
    gh(worktree, "pr", "edit", branch, "--body-file", str(run / "pr-body.md"))
    if result["result"] == "needs human":
        gh(worktree, "label", "create", LABEL, "--color", "B60205", check=False)
        gh(worktree, "pr", "edit", branch, "--add-label", LABEL)
    else:
        gh(worktree, "pr", "edit", branch, "--remove-label", LABEL, check=False)
    write_json(run / "result.json", result)
    write_json(run / "run.json", dict(state, pr=result["pr"]))
    (run / "result.md").write_text(report(result) + f"\n{result['pr']}\n", encoding="utf-8")
    record(root, feature, "ci", "publish", result["ci"], result["sha"])
    return result


def main(argv):
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 1
    try:
        result = publish(main_root("."), argv[0])
    except (FactoryError, ValueError, OSError) as error:
        print(f"needs human: {error}", file=sys.stderr)
        return 1
    if result is None:
        print('No pull request: the config does not say "pr": true.')
        return 0
    print(report(result) + f"\nPull request: {result['pr']}")
    if result["result"] != "would merge":
        print("A person merges it.")
        return 1
    root = main_root(".")
    state = read_json(run_dir(root, argv[0]) / "run.json")
    if opted_in(root, state["base"]):
        print(merge(root, argv[0], result["sha"])[1])
    else:
        print("A person merges it.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
