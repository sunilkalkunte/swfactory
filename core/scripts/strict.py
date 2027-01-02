#!/usr/bin/env python3
"""Say whether GitHub would stop an agent that uses this login from getting work in without a person.

It reads and reports. It sets nothing up, stops nothing, and cannot tell whether the person's own login is
out of the agent's reach.

    strict.py
"""
import base64
import json
import re
import sys

from common import CONFIG, MANIFEST, PROTECTED, TEST, FactoryError, main_root
from init import run

OK, NO, UNKNOWN = "in place", "not in place", "could not check"
ACTIONS = 15368  # the id of GitHub Actions, which the required check has to come from
OWNER_FILES = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")  # the order GitHub looks in
FOLDER = re.compile(r"/?[\w.-]+(/[\w.-]+)*/")


class Unread(Exception):
    """GitHub did not give an answer that can be relied on."""


def gh(root, *args):
    done = run(root, "gh", *args)
    if done is None:
        raise Unread("gh is not installed or did not answer")
    if done.returncode:
        raise Unread((done.stderr.strip().splitlines() or ["gh failed"])[-1][:200])
    return done.stdout


def api(root, path):
    try:
        return json.loads(gh(root, "api", path))
    except ValueError:
        raise Unread("gh gave an unexpected reply") from None


def finding(item, state, detail):
    return {"item": item, "state": state, "detail": detail}


def account(root, repo, login):
    admin = (repo.get("permissions") or {}).get("admin")
    if admin is None:
        return finding("account", UNKNOWN, f"what {login} may do here is not in GitHub's reply")
    if admin:
        return finding("account", NO, f"{login} is an admin here and can change the rules; agents need their own "
                                      "account, without admin rights")
    return finding("account", OK, f"{login} is not an admin here")


def token(root):
    headers = gh(root, "api", "-i", "user").split("\n\n")[0]
    found = re.search(r"^x-oauth-scopes:(.*)$", headers, re.IGNORECASE | re.MULTILINE)
    # Some tokens, such as a Codespace's, send the header empty and can still change workflows.
    if not found or not found.group(1).strip():
        return finding("token", UNKNOWN, "this kind of token does not list its permissions; it must not be able "
                                         "to change workflows")
    if "workflow" in [scope.strip() for scope in found.group(1).split(",")]:
        return finding("token", NO, "the token has the workflow scope, so it can change what CI runs")
    return finding("token", OK, "the token has no workflow scope")


def rules(root, branch):
    """The findings about the branch rules, and whether every change needs an approval."""
    found = api(root, f"repos/{{owner}}/{{repo}}/rules/branches/{branch}")
    if not isinstance(found, list):
        raise Unread("GitHub's reply was not a list of rules")
    reviews = [rule["parameters"] for rule in found if rule["type"] == "pull_request"]
    status = [rule["parameters"] for rule in found if rule["type"] == "required_status_checks"]
    checks = [check for rule in status for check in rule["required_status_checks"] if check["context"] == "checks"]
    wanted = (
        ("pull request", bool(reviews), "require a pull request"),
        ("code owner review", any(r.get("require_code_owner_review") for r in reviews),
         "require review from code owners"),
        ("stale approvals", any(r.get("dismiss_stale_reviews_on_push") for r in reviews),
         "dismiss stale approvals when commits are pushed"),
        ("up to date", any(s.get("strict_required_status_checks_policy") for s in status),
         "require branches to be up to date before merging"),
        ("checks job", any(c.get("integration_id") == ACTIONS for c in checks),
         "require the check named checks, with GitHub Actions as its source, so that no one else can report it"),
    )
    findings = [finding(item, OK if met else NO, f"the ruleset on {branch} does" if met else f"set in the ruleset: {what}")
                for item, met, what in wanted]
    ids = {rule["ruleset_id"] for rule in found if rule["type"] in ("pull_request", "required_status_checks")}
    findings.append(bypass(root, ids))
    return findings, any(r.get("required_approving_review_count") for r in reviews)


def bypass(root, ids):
    if not ids:
        return finding("no bypass", NO, "there are no rules to hold anyone to")
    try:
        answers = [api(root, f"repos/{{owner}}/{{repo}}/rulesets/{one}").get("current_user_can_bypass")
                   for one in sorted(ids)]
    except Unread as error:
        return finding("no bypass", UNKNOWN, str(error))
    if any(answer not in (None, "never") for answer in answers):
        return finding("no bypass", NO, "this account can bypass a ruleset; take it off the bypass list")
    if None in answers:
        return finding("no bypass", UNKNOWN, "GitHub does not say whether this account can bypass the rules")
    return finding("no bypass", OK, "this account cannot bypass the rules")


def covers(pattern, path):
    """Whether a CODEOWNERS pattern covers a file. Only `*`, folders and plain paths are understood."""
    if pattern == "*":
        return True
    plain = pattern.strip("/")
    anchored = pattern.startswith("/") or "/" in plain
    if not pattern.endswith("/"):
        return anchored and path == plain
    return path.startswith(plain + "/") if anchored else f"/{plain}/" in f"/{path}"


def must_stay_owned(path):
    return bool(TEST.search(path) or MANIFEST.search(path) or path in (CONFIG, *OWNER_FILES)
                or path.startswith(".github/") or any(re.search(p, path, re.IGNORECASE) for _, p in PROTECTED))


def owners(root, branch, agent):
    names = api(root, f"repos/{{owner}}/{{repo}}/git/trees/{branch}?recursive=1")
    files = [entry["path"] for entry in names["tree"] if entry["type"] == "blob"]
    where = next((name for name in OWNER_FILES if name in files), None)
    if not where:
        return finding("code owners", NO, f"there is no CODEOWNERS file on {branch}, so nothing waits for you")
    if api(root, f"repos/{{owner}}/{{repo}}/codeowners/errors")["errors"]:
        return finding("code owners", NO, f"GitHub reports errors in {where}; a line with one protects nothing")
    text = base64.b64decode(api(root, f"repos/{{owner}}/{{repo}}/contents/{where}?ref={branch}")["content"])
    lines = [line.split("#")[0].split() for line in text.decode("utf-8").splitlines()]
    entries = [(words[0], words[1:]) for words in lines if words]
    if not entries or entries[0][0] != "*" or not entries[0][1]:
        return finding("code owners", NO, f"start {where} with * and your account, so that everything is owned "
                                          "unless left out")
    named = {name.lower() for _, people in entries for name in people}
    if agent and f"@{agent}".lower() in named:
        return finding("code owners", NO, f"{agent} is a code owner; only people's accounts should be")
    if any("/" in name for name in named):
        return finding("code owners", UNKNOWN, f"{where} names a team, and who is in it was not checked")
    open_ = [pattern for pattern, people in entries if not people]
    if any(not FOLDER.fullmatch(pattern) for pattern in open_):
        return finding("code owners", UNKNOWN, f"{where} leaves a pattern without an owner that is not a plain "
                                               "folder")
    if names.get("truncated"):
        return finding("code owners", UNKNOWN, "the repository is too large to list")
    unowned = []
    for path in files:
        people = []
        for pattern, these in entries:
            if covers(pattern, path):
                people = these
        if not people:
            unowned.append(path)
    risky = [path for path in unowned if must_stay_owned(path)]
    if risky:
        return finding("code owners", NO, f"these can be merged without you and should be owned: "
                                          f"{', '.join(risky[:5])}")
    left = f"can be merged without you: {', '.join(open_)}" if open_ else "every file has an owner"
    return finding("code owners", OK, left)


def own_login(root, login):
    done = run(root, "gh", "auth", "status")
    text = (done.stdout + done.stderr) if done else ""
    others = sorted(set(re.findall(r"Logged in to \S+ (?:account|as) (\S+)", text)) - {login})
    if others:
        return finding("your own login", NO, f"gh here is also signed in as {', '.join(others)}, which an agent "
                                             "can use")
    return finding("your own login", UNKNOWN, "SSH keys, the keychain and git's saved logins are not looked at; "
                                              "run agents where yours are not")


def inspect(root):
    """(findings, whether every change needs an approval)."""
    findings, approvals = [], False

    def attempt(item, ask):
        try:
            findings.append(ask())
        except Unread as error:
            findings.append(finding(item, UNKNOWN, str(error)))
        except (KeyError, TypeError, ValueError, AttributeError):
            findings.append(finding(item, UNKNOWN, "GitHub's reply was not as expected"))

    try:
        login = api(root, "user")["login"]
        repo = api(root, "repos/{owner}/{repo}")
        branch = repo["default_branch"]
    except (Unread, KeyError, TypeError) as error:
        return [finding("GitHub", UNKNOWN, str(error) if isinstance(error, Unread)
                        else "GitHub's reply was not as expected")], False
    attempt("account", lambda: account(root, repo, login))
    attempt("token", lambda: token(root))
    try:
        found, approvals = rules(root, branch)
        findings += found
    except (Unread, KeyError, TypeError, ValueError, AttributeError) as error:
        findings.append(finding("branch rules", UNKNOWN, str(error) if isinstance(error, Unread)
                                else "GitHub's reply was not as expected"))
    # An admin is the person, who should be a code owner. Anyone else is taken to be the agents' account.
    agent = None if (repo.get("permissions") or {}).get("admin") else login
    attempt("code owners", lambda: owners(root, branch, agent))
    attempt("your own login", lambda: own_login(root, login))
    return findings, approvals


def report(findings, approvals):
    lines = [f"{f['state']:>15}  {f['item']}: {f['detail']}" for f in findings]
    github = [f for f in findings if f["item"] != "your own login"]
    ready = len(github) > 1 and all(f["state"] == OK for f in github)
    lines += ["", "GitHub's side is in place. Whether your own login is out of the agent's reach cannot be "
                  "confirmed from here." if ready else
              "GitHub's side is not fully in place: an agent may be able to get work in without you."]
    if approvals:
        lines.append("The rules require an approval, so every change waits for a person and nothing merges by itself.")
    return "\n".join(lines)


def main(argv):
    if argv:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        root = main_root(".")
    except FactoryError as error:
        print(f"Cannot go on: {error}", file=sys.stderr)
        return 2
    print(report(*inspect(root)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
