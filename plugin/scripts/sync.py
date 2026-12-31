#!/usr/bin/env python3
"""Record the pull requests that a person merged on GitHub, so their tasks say merged.

    sync.py

A merge is recorded only when GitHub says the pull request is merged and its head is the commit the gate
decided on. It reads GitHub and fetches; it merges nothing and moves no branch. checks.py start runs it too.
Exit code 0, or 2 outside a repository.
"""
import json
import os
import subprocess
import sys

from common import FactoryError, git, main_root, read_json, write_json
from merge_change import tree
from status import record


def pull_request(root, url):
    done = subprocess.run(["gh", "pr", "view", url, "--json", "state,headRefOid,mergeCommit"], cwd=root,
                          capture_output=True, text=True, timeout=30,
                          env=dict(os.environ, GH_PROMPT_DISABLED="1"))
    if done.returncode:
        raise FactoryError("gh pr view failed")
    return json.loads(done.stdout)


def refresh_task(root, run, state):
    """What to tell the person about this task, or None if there is nothing to say."""
    feature = run.name
    pr = pull_request(root, state["pr"])
    if pr["state"] != "MERGED":
        return None
    sha = (read_json(run / "result.json") or {}).get("sha")
    if not sha or pr["headRefOid"] != sha:
        return f"{feature}: merged on GitHub with a commit the gate did not see, so it was not recorded"
    commit = pr["mergeCommit"]["oid"]
    git(root, "fetch", "-q", "origin", state["base_branch"])
    identical = tree(root, commit) == tree(root, sha)
    write_json(run / "run.json", dict(state, merged={"sha": sha, "commit": commit, "identical": identical}))
    record(root, feature, "merge", "person", "merged", sha)
    return f"{feature}: recorded as merged"


def refresh(root):
    """A line for each thing worth saying. It never raises, so it cannot stop a build."""
    lines = []
    for run in sorted((root / ".factory").glob("*")):
        state = read_json(run / "run.json")
        if not isinstance(state, dict) or not state.get("pr") or state.get("merged"):
            continue
        try:
            line = refresh_task(root, run, state)
        except (OSError, subprocess.TimeoutExpired):
            return lines + ["GitHub could not be asked about hand merges"]
        except (FactoryError, ValueError, KeyError, TypeError):
            line = f"{run.name}: could not check whether it was merged"
        if line:
            lines.append(line)
    return lines


def main(argv):
    if argv:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        root = main_root(".")
    except FactoryError as error:
        print(f"Cannot go on: {error}", file=sys.stderr)
        return 2
    print("\n".join(refresh(root)) or "Nothing new was merged.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
