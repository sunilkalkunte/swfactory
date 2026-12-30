#!/usr/bin/env python3
"""Guardrails for agents in a factory repository. Exit 2 blocks the tool call.

A determined shell command can get around these. The hard boundary is a ruleset on main.
"""
import json
import re
import shlex
import sys
from pathlib import Path

from common import CONFIG, FactoryError, git, main_root

MAIN = ("main", "master")
# Files only the factory's scripts and hooks may write.
PROTECTED = (r"(factory\.config\.json|\.factory/[^\s'\"]*(approval\.json|run\.json|result\.(json|md)|round-\d+)"
             r"|\b(security|code|ux|approver|checks)\.json)")
SPEC = r"\.factory/[^\s'\"]*spec\.md"
WRITERS = {"rm", "mv", "cp", "tee", "truncate", "ln", "touch", "chmod", "dd", "rsync", "install"}


def words(segment):
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


def pushes_to_main(parts, cwd):
    after_git = parts[parts.index("git") + 1:]
    while after_git and after_git[0].startswith("-"):
        if after_git[0] == "-C" and len(after_git) > 1:
            cwd = Path(cwd) / after_git[1]
        after_git = after_git[2 if after_git[0] in ("-C", "-c") else 1:]
    if not after_git or after_git[0] != "push":
        return False
    if {"--all", "--mirror"} & set(after_git):
        return True
    targets = [word for word in after_git[1:] if not word.startswith("-")][1:]  # the first is the remote
    for target in targets or ["HEAD"]:
        name = target.lstrip("+").split(":")[-1].removeprefix("refs/heads/")
        if name == "HEAD":
            try:
                name = git(cwd, "branch", "--show-current").strip()
            except FactoryError:
                return True
        if name in MAIN:
            return True
    return False


def bash_problem(command, cwd):
    for segment in re.split(r"&&|\|\||[;\n|]", command):
        # Redirections and a trailing & are not arguments.
        parts = words(re.sub(r"(\d*|&)>>?(&\d+|\s*[^\s]+)|<\s*[^\s]+|&\s*$", " ", segment).strip().strip("()"))
        if not parts:
            continue
        if parts[0] == "cd" and len(parts) > 1:
            cwd = Path(cwd) / parts[1]
        if "git" in parts and pushes_to_main(parts, cwd):
            return "agents may not push to main"
        if "gh" in parts:
            rest = " ".join(parts[parts.index("gh") + 1:])
            if re.match(r"pr\s+merge\b", rest) or re.match(r"api\b.*(/merge\b|/merges\b|rulesets|/protection)", rest):
                return "agents may not merge or change branch rules"
        writes = Path(parts[0]).name in WRITERS or (parts[0] == "sed" and any(p.startswith("-i") for p in parts))
        if writes and (re.search(PROTECTED, segment) or re.search(SPEC, segment)
                       or re.search(r"\.factory(/[a-z0-9-]+)?/?(\s|$)", segment)):
            return "agents may not change factory records or config"
    if re.search(rf">>?\s*[\"']?[^\s\"'|;&]*({PROTECTED}|{SPEC})", command):
        return "agents may not change factory records or config"
    return None


def write_problem(path, agent, root):
    path = Path(path).resolve()
    if path.name == CONFIG:
        return "agents may not edit the factory config"
    records = root.resolve() / ".factory"
    parts = path.relative_to(records).parts if path.is_relative_to(records) else ()
    is_spec = len(parts) == 2 and parts[1] == "spec.md"
    if agent == "swfactory:spec-writer" and not is_spec:
        return "the spec writer may only write the spec"
    if not parts or (len(parts) > 2 and parts[1] == "worktree"):
        return None
    if is_spec and agent in (None, "swfactory:spec-writer"):
        return None
    return "agents may not change factory records"


def problem(event):
    cwd = event.get("cwd") or "."
    try:
        root = main_root(cwd)
    except (FactoryError, IndexError, OSError):
        return None  # not a git repository
    if not (root / CONFIG).is_file():
        return None
    tool_input = event.get("tool_input") or {}
    if event.get("tool_name") in ("Edit", "Write", "NotebookEdit"):
        path = tool_input.get("file_path") or tool_input.get("notebook_path")
        return write_problem(Path(cwd) / path, event.get("agent_type"), root) if path else None
    return bash_problem(tool_input.get("command", ""), cwd)


if __name__ == "__main__":
    found = problem(json.load(sys.stdin))
    if found:
        print(f"Blocked by swfactory: {found}.", file=sys.stderr)
        sys.exit(2)
