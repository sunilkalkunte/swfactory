#!/usr/bin/env python3
"""Start a build and check each commit.

    checks.py start <id> [--anyway]   make the worktree for an approved spec
    checks.py run <id>     run the checks on the worktree's commit

start refuses a change that could merge itself when the branch on GitHub is not at the same commit, because
the merge would be refused after the whole build. --anyway builds it for a person to merge.

Exit codes: 0 passed, 1 a check failed, 2 cannot go on.
"""
import json
import os
import shutil
import subprocess
import sys

from approvals import approval_problem
from common import (CONFIG, MAX_ROUNDS, FactoryError, changes, git, in_venv, limited_environment,
                    load_config, low_risk, main_root, production_lines, read_json, remote_head, rounds, run_dir, ui_changed, with_venv, write_json)
from status import record
from sync import refresh

OUTPUT_LIMIT = 20000
LIMITED = ('Checks see only basic environment variables and those named in "env" in factory.config.json at the base '
           'commit. If a command needs another, commit its name there and build again.')


def behind_or_ahead(root, branch, base):
    """Why auto-merge would refuse a build from this commit, or None if the branch on GitHub is at it."""
    head = remote_head(root, branch)
    if head is None:
        return None  # GitHub cannot be asked now; the merge checks again
    if head == base:
        return None
    if not head:
        return f"{branch} is not on GitHub yet. Push it"
    ahead = subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", head, base],
                           capture_output=True).returncode == 0
    if ahead:
        return (f"your {branch} has commits that GitHub does not. Get them onto GitHub, through a pull request "
                f"if {branch} is protected, then run git pull --rebase")
    return f"{branch} on GitHub has commits that yours does not. Run git pull --rebase"


def start(root, feature, anyway=False):
    run = run_dir(root, feature)
    problem = approval_problem(root, feature)
    if problem:
        raise FactoryError(problem)
    worktree = run / "worktree"
    if worktree.exists() or git(root, "branch", "--list", f"factory/{feature}").strip():
        raise FactoryError(f"factory/{feature} or its worktree already exists")
    base_branch = git(root, "branch", "--show-current").strip()
    if not base_branch:
        raise FactoryError("check out a branch first; HEAD is detached")
    base = git(root, "rev-parse", "HEAD").strip()
    config = load_config(root, base)  # fails if the config is not committed
    limited_environment(config)  # before anything is made: a variable that is not set stops the build here
    needed = ("gitleaks", "gh") if config.get("pr") is True else ("gitleaks",)
    missing = [tool for tool in needed if not shutil.which(tool)]
    if missing:
        raise FactoryError(f"nothing was started: install {' and '.join(missing)}, which a build here needs")
    if "env" not in config:
        print(f"Note: {LIMITED}", file=sys.stderr)
    spec = (run / "spec.md").read_text(encoding="utf-8")
    if not anyway and config.get("auto_merge") is True and config.get("pr") is True and low_risk(spec):
        differs = behind_or_ahead(root, base_branch, base)
        if differs:
            raise FactoryError(f"nothing was started. This change could merge itself, but {differs}. Or run "
                               f"checks.py start {feature} --anyway to build it and merge it yourself")
    git(root, "worktree", "add", str(worktree), "-b", f"factory/{feature}")
    write_json(run / "run.json", {"id": feature, "base": base, "base_branch": base_branch})
    record(root, feature, "build_started", "checks")
    commands = config.get("commands", {})
    return {"worktree": str(worktree), "spec": str(run / "spec.md"), "base": base,
            "commands": {name: in_venv(root, command, worktree) for name, command in commands.items()}}


def shell(name, command, cwd, env=None):
    done = subprocess.run(command, cwd=cwd, env=env, shell=isinstance(command, str), stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors="replace")
    shown = command if isinstance(command, str) else " ".join(command)
    return {"name": name, "command": shown, "exit_code": done.returncode, "output": done.stdout[-OUTPUT_LIMIT:]}


def secret_scan(worktree, base):
    command = ["gitleaks", "git", "--no-banner", "--redact", f"--log-opts={base}..HEAD", "."]
    try:
        return shell("secret scan", command, worktree)
    except FileNotFoundError:
        return {"name": "secret scan", "command": "gitleaks", "exit_code": 127,
                "output": "gitleaks is not installed. A missing tool is a failure."}


def run_checks(root, feature):
    run = run_dir(root, feature)
    state = read_json(run / "run.json")
    worktree = run / "worktree"
    if not state or not worktree.is_dir():
        raise FactoryError(f"{feature} has not been started")
    base = state["base"]
    config = load_config(root, base)
    if git(worktree, "status", "--porcelain").strip():
        raise FactoryError("the worktree has uncommitted changes")
    sha = git(worktree, "rev-parse", "HEAD").strip()
    if sha == base:
        raise FactoryError("there is no new commit")
    done = rounds(run)
    if done and done[-1][2]["sha"] == sha:
        # Also stops a failed check from being retried until it passes.
        raise FactoryError(f"there is no new commit since round {done[-1][0]}")
    number = done[-1][0] + 1 if done else 1
    limit = min(config.get("limits", {}).get("max_rounds", MAX_ROUNDS), MAX_ROUNDS)
    if number > limit:
        raise FactoryError(f"all {limit} rounds are used up")
    commands = config.get("commands", {})
    if not commands:
        raise FactoryError(f"{CONFIG} at the base commit lists no commands")

    env = with_venv(root, limited_environment(config), worktree)  # first, so an unset name costs no round
    record(root, feature, "checks_started", "checks", commit=sha, state="checking")
    results = [shell(name, command, worktree, env) for name, command in commands.items()]
    results.append(secret_scan(worktree, base))
    passed = all(result["exit_code"] == 0 for result in results)
    folder = run / f"round-{number}"
    folder.mkdir(exist_ok=True)
    lines = production_lines(changes(worktree, base), config)
    note = {} if passed else {"note": LIMITED}
    write_json(folder / "checks.json",
               {"sha": sha, "base": base, "passed": passed, "changed_lines": lines, "results": results, **note})
    (folder / "diff.patch").write_text(git(worktree, "diff", base, "HEAD"), encoding="utf-8")
    record(root, feature, "checks_finished", "checks", "passed" if passed else "failed", sha)
    return {"round": number, "rounds_left": limit - number, "sha": sha, "passed": passed,
            "failed": [result["name"] for result in results if result["exit_code"]],
            "ui_changed": ui_changed(changes(worktree, base), config), "folder": str(folder),
            "diff": str(folder / "diff.patch"), "checks": str(folder / "checks.json"), **note}


def main(argv):
    anyway = argv[:1] == ["start"] and argv[2:] == ["--anyway"]
    if anyway:
        argv = argv[:2]
    if len(argv) != 2 or argv[0] not in ("start", "run"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        root = main_root(".")
        if argv[0] == "start":
            for line in refresh(root):
                print(line, file=sys.stderr)  # stdout is the JSON the build reads
        output = start(root, argv[1], anyway) if argv[0] == "start" else run_checks(root, argv[1])
    except (FactoryError, ValueError) as error:
        print(f"Cannot go on: {error}", file=sys.stderr)
        return 2
    print(json.dumps(output, indent=2))
    return 0 if output.get("passed", True) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
