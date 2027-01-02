"""Approvals, kept in one place: what a person approved, when, and of exactly what.

A spec approval is a local file, which a script can write. An approval of the merged commit is read from
GitHub, where a ruleset can require it and the agent's account cannot give it to its own pull request.
"""
import subprocess
from datetime import datetime, timezone

from common import FactoryError, git, read_json, run_dir, spec_hash, spec_status, write_json


def approver_name(root):
    """The name git has here, never the email. It is a claim, not proof of who typed the command."""
    done = subprocess.run(["git", "-C", str(root), "config", "user.name"], capture_output=True, text=True)
    return done.stdout.strip() or None


def record_spec_approval(root, feature, text):
    try:
        base = git(root, "rev-parse", "HEAD").strip()
    except FactoryError:
        base = None
    target = run_dir(root, feature) / "approval.json"
    write_json(target, {"id": feature, "hash": spec_hash(text), "by": approver_name(root), "base": base,
                        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return target


def approval_problem(root, feature):
    """Why the spec is not approved as it stands, or None. The base commit moving does not cancel an approval."""
    run = run_dir(root, feature)
    try:
        spec = (run / "spec.md").read_text(encoding="utf-8")
    except OSError:
        return f"{feature} has no spec"
    record = read_json(run / "approval.json")
    if spec_status(spec) != "approved":
        return f"the spec is not approved. Run /swfactory:approve {feature}"
    if not record:
        return f"no approval was recorded. Run /swfactory:approve {feature}"
    if record.get("hash") != spec_hash(spec):
        return f"the spec changed after it was approved. Run /swfactory:approve {feature}"
    return None


def github_approvals(reviews, sha):
    """Who approved exactly this commit, from GitHub's list of a pull request's reviews, oldest first.

    A person's later request for changes, or a dismissal, takes their approval away. A comment does not.
    """
    latest = {}
    for review in reviews:
        if review["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED") and review["user"]["type"] == "User":
            latest[review["user"]["login"]] = review
    return [{"by": login, "at": review["submitted_at"]} for login, review in latest.items()
            if review["state"] == "APPROVED" and review["commit_id"] == sha]
