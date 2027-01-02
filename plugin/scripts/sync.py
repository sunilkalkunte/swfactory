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

from approvals import github_approvals
from common import FactoryError, main_root, read_json, write_json
from merge_change import tree
from status import github_time, record


FIELDS = "state,headRefOid,baseRefName,mergeCommit,number,mergedAt"


def gh(root, *args):
    done = subprocess.run(["gh", "pr", *args], cwd=root, capture_output=True, text=True, timeout=30,
                          env=dict(os.environ, GH_PROMPT_DISABLED="1"))
    if done.returncode:
        raise FactoryError(f"gh pr {args[0]} failed")
    return json.loads(done.stdout)


def approved_by(root, number, sha):
    """Who approved the merged commit on GitHub, or None if that could not be read."""
    try:
        done = subprocess.run(["gh", "api", f"repos/{{owner}}/{{repo}}/pulls/{int(number)}/reviews?per_page=100"],
                              cwd=root, capture_output=True, text=True, timeout=30,
                              env=dict(os.environ, GH_PROMPT_DISABLED="1"))
        return None if done.returncode else github_approvals(json.loads(done.stdout), sha)
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        return None


def fetch(root, branch):
    done = subprocess.run(["git", "-C", str(root), "fetch", "-q", "origin", branch], capture_output=True,
                          timeout=30, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    if done.returncode:
        raise FactoryError("git fetch failed")


def refresh_task(root, run, state, sha):
    """What to tell the person about this task, or None if there is nothing to say."""
    feature = run.name
    if state.get("pr"):
        found = [gh(root, "view", state["pr"], "--json", FIELDS)]
    else:  # a run record from before it kept the link, or a pull request a person opened
        found = gh(root, "list", "--state", "merged", "--head", f"factory/{feature}", "--json", FIELDS)
    merged = [pr for pr in found
              if pr["state"] == "MERGED" and pr["baseRefName"] == state["base_branch"]]
    if not merged:
        return None
    reviewed = [pr for pr in merged if pr["headRefOid"] == sha]
    if not sha or not reviewed:
        return f"{feature}: merged on GitHub with a commit the gate did not see, so it was not recorded"
    commit = reviewed[0]["mergeCommit"]["oid"]
    fetch(root, state["base_branch"])
    identical = tree(root, commit) == tree(root, sha)
    merged = {"sha": sha, "commit": commit, "identical": identical, "by": "person"}
    approvals = approved_by(root, reviewed[0].get("number"), sha)
    if approvals is not None:
        merged["approved_by"] = approvals
    merged_at = github_time(reviewed[0].get("mergedAt"))
    if merged_at:
        merged["merged_at"] = merged_at
    write_json(run / "run.json", dict(state, merged=merged))
    record(root, feature, "merge", "person", "merged", sha, merged_at=merged_at)
    return f"{feature}: recorded as merged"


def unjudged(root):
    """Tasks swfactory merged that nobody has said anything about since."""
    found = []
    for run in sorted((root / ".factory").glob("*")):
        state = read_json(run / "run.json")
        if isinstance(state, dict) and (state.get("merged") or {}).get("by") == "auto" and not state.get("outcome"):
            found.append(run.name)
    if not found:
        return []
    return [f"Merged by swfactory with no outcome recorded: {', '.join(found)}. When you know how each went, "
            "type /swfactory:outcome <id> fine, fix or reverted"]


def refresh(root):
    """A line for each thing worth saying. It never raises, so it cannot stop a build.

    A task with no recorded pull request may belong to a repository that is not on GitHub at all, so failing
    to ask about it says nothing.
    """
    lines = unjudged(root)
    for run in sorted((root / ".factory").glob("*")):
        state = read_json(run / "run.json")
        if not isinstance(state, dict) or state.get("merged"):
            continue
        sha = (read_json(run / "result.json") or {}).get("sha")
        linked = bool(state.get("pr"))
        if not linked and not sha:
            continue  # the gate has not decided, so there is nothing to have merged
        try:
            line = refresh_task(root, run, state, sha)
        except (OSError, subprocess.TimeoutExpired):
            return lines + (["GitHub could not be asked about hand merges"] if linked else [])
        except (FactoryError, ValueError, KeyError, TypeError):
            line = f"{run.name}: could not check whether it was merged" if linked else None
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
