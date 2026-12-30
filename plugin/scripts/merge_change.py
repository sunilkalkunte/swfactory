"""Merge a feature's pull request when nothing needs a person. publish.py calls it after CI.

It has no command of its own. Every condition is checked again, live, at the moment of the merge:

- the config at the base commit says "auto_merge": true and "pr": true;
- the approved spec says risk: low;
- the gate says would merge for the exact commit;
- the checks job from GitHub Actions passed on that commit;
- the pull request is open with that commit as its head;
- the branch on GitHub is still where the build started;
- a ruleset on the branch requires a pull request, the checks job and an up-to-date branch.
"""
import json
import re
import subprocess

from common import FactoryError, git, load_config, read_json, run_dir, write_json
from gate import evaluate
from init import ruleset
from status import record


def gh(cwd, *args):
    done = subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True)
    if done.returncode:
        raise FactoryError(f"gh {' '.join(args[:2])}: {done.stderr.strip()}")
    return done.stdout


def opted_in(root, base):
    config = load_config(root, base)
    return config.get("auto_merge") is True and config.get("pr") is True


def refusals(root, feature, state, sha):
    """Every reason not to merge this commit. Empty only if all the conditions hold."""
    run = run_dir(root, feature)
    worktree = run / "worktree"
    base, branch = state["base"], state["base_branch"]
    result = evaluate(root, feature)
    found = []
    if not opted_in(root, base):
        found.append('the config at the base commit does not say "auto_merge": true and "pr": true')
    if result["sha"] != sha or result["result"] != "would merge":
        found.append("the gate does not say would merge for this commit")
    spec = (run / "spec.md").read_text(encoding="utf-8")
    # The frontmatter only: the requirement is copied into the body word for word and can say anything.
    frontmatter = spec.split("\n---", 1)[0] if spec.startswith("---\n") else ""
    if re.findall(r"^risk:(.*)$", frontmatter, re.MULTILINE) != [" low"]:
        found.append("the spec does not say risk: low")

    runs = json.loads(gh(worktree, "api", f"repos/{{owner}}/{{repo}}/commits/{sha}/check-runs"))["check_runs"]
    checks = [r for r in runs if r["name"] == "checks" and r["app"]["slug"] == "github-actions"]
    if not checks or any(r["status"] != "completed" or r["conclusion"] != "success" for r in checks):
        found.append("the checks job has not passed on this commit")
    pr = json.loads(gh(worktree, "pr", "view", f"factory/{feature}", "--json", "state,headRefOid,baseRefName"))
    if (pr["state"], pr["headRefOid"], pr["baseRefName"]) != ("OPEN", sha, branch):
        found.append("the pull request is not open at this commit")
    head = json.loads(gh(worktree, "api", f"repos/{{owner}}/{{repo}}/git/ref/heads/{branch}"))["object"]["sha"]
    if head != base:
        found.append(f"{branch} on GitHub is not where the build started; push or update {branch}")
    rules = ruleset(root, branch)
    if rules["state"] != "protected" or rules["up_to_date"] != "required":
        found.append(f"no ruleset is confirmed to require a pull request, the checks job and an up-to-date "
                     f"{branch}")
    return found


def tree(cwd, commit):
    return git(cwd, "rev-parse", f"{commit}^{{tree}}").strip()


def update_local(root, branch, commit):
    """Fast-forward the person's branch if it is checked out with no changes. Never anything else."""
    if git(root, "branch", "--show-current").strip() != branch:
        return f"{branch} is not checked out, so it was not updated"
    if git(root, "status", "--porcelain", "--untracked-files=no").strip():
        return f"{branch} has uncommitted changes, so it was not updated"
    git(root, "merge", "--ff-only", "-q", commit)
    return f"your local {branch} is up to date"


def after_merge(root, feature, state, sha):
    """What was merged, and whether it is what was reviewed. A failure here does not undo the merge."""
    run = run_dir(root, feature)
    merged = {"sha": sha, "commit": None, "identical": False}
    write_json(run / "run.json", dict(state, merged=merged))
    branch = state["base_branch"]
    try:
        merged["commit"] = json.loads(gh(run / "worktree", "pr", "view", f"factory/{feature}", "--json",
                                         "mergeCommit"))["mergeCommit"]["oid"]
        git(root, "fetch", "-q", "origin", branch)
        merged["identical"] = tree(root, merged["commit"]) == tree(root, sha)
        write_json(run / "run.json", dict(state, merged=merged))
        note = update_local(root, branch, merged["commit"])
    except (FactoryError, ValueError, KeyError, TypeError, OSError):
        return f"Merged into {branch} on GitHub. Your local {branch} was not updated."
    same = "the same files as" if merged["identical"] else "NOT the same files as"
    return (f"Merged into {branch} as {merged['commit']}, with {same} the reviewed commit {sha}; {note}.")


def merge(root, feature, sha):
    """(whether it merged, what to tell the person)."""
    run = run_dir(root, feature)
    state = read_json(run / "run.json")
    try:
        found = refusals(root, feature, state, sha)
        if not found:
            gh(run / "worktree", "pr", "merge", f"factory/{feature}", "--squash", "--match-head-commit", sha)
            done = json.loads(gh(run / "worktree", "pr", "view", f"factory/{feature}", "--json", "state"))
            if done["state"] != "MERGED":
                found = ["GitHub accepted the request but has not merged the pull request"]
    except (FactoryError, ValueError, KeyError, TypeError, OSError) as error:
        found = [f"could not check or merge: {error}"]
    if found:
        record(root, feature, "merge", "publish", "not merged", sha)
        return False, "Not merged automatically; a person merges it:\n" + "\n".join(f"- {r}" for r in found)
    message = after_merge(root, feature, state, sha)
    record(root, feature, "merge", "publish", "merged", sha)
    return True, message
