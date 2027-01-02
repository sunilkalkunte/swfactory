#!/usr/bin/env python3
"""Guardrails for agents in a factory repository. Exit 2 blocks the tool call.

This is a safety net against mistakes, not a security barrier: it reads the command text and the
scripts a command names. A push from a script, a merge that a script builds from pieces or imports
from elsewhere, a git alias saved in config or a target held in a shell variable gets through.
MCP tools are judged by their names and branch, so one with an unfamiliar name gets through too.
The hard boundary is a ruleset on the default branch.
"""
import json
import re
import shlex
import sys
from pathlib import Path

from common import CONFIG, FactoryError, as_words, git, main_root, read_json

MAIN = ("main", "master")
# Files only the factory's scripts and hooks may write.
PROTECTED = (r"(factory\.config\.json|\.factory/[^\s'\"]*(approval\.json|run\.json|builder\.json|result\.(json|md)|round-\d+)"
             r"|\.factory/([a-z0-9-]+/)?(status\.json|events\.jsonl|phase\.json)"
             r"|\.factory/\.activity"
             r"|\b(security|code|ux|approver|checks)\.json)")
SPEC = r"\.factory/[^\s'\"]*spec\.md"
SHELLS = {"sh", "bash", "zsh", "dash"}
# A pull request merge, written as a command, an argument list or an API call.
MERGES = re.compile(r"\bgh\W+pr\W+merge\b|/pulls/[^\s'\"]*/merge\b|\bmergePullRequest\b")
INTERPRETER = re.compile(r"python[\d.]*|node|source|sh|bash|zsh|dash")
INLINE_CODE = re.compile(r"\b(python[\d.]*|node)\b[^\n]*(\s-[ce]\b|<<)")
UNMARKS = re.compile(r"(\bunset\b|\s-u)\s+CLAUDE(CODE|_CODE_SESSION_ID)\b|\bCLAUDE(CODE|_CODE_SESSION_ID)=")
# Run by Claude Code itself. An agent running one could make up an approval or a verdict.
HOOKS = {"record_approval.py", "save_verdict.py", "note_spec.py", "note_activity.py", "record_outcome.py",
         "note_failure.py", "run_hook.sh"}
HOOK_NAMES = r"\b(record_approval|save_verdict|note_spec|note_activity|record_outcome|note_failure)\b"
# Inline code that only names a hook, such as an edit to a document, is let through.
HOOK_NAMED = re.compile(HOOK_NAMES)
# A parenthesised import can run over several lines.
HOOK_IMPORTED = re.compile(rf"\b(import|from)\b([^\n;(]*\([^)]*|[^\n;]*){HOOK_NAMES}")
# A hook's source read by the shell into the code, as in $(cat file) or $(<file).
HOOK_SUBSTITUTED = re.compile(rf"(\$\(|`)\s*(<|(cat|head|tail|sed|awk)\b)[^)`]*{HOOK_NAMES}")
# Ways for inline code to run or load another file.
LAUNCHES = re.compile(r"\b(\w*subprocess\w*|child_process|system|popen|pty|exec\w*|spawn\w*|posix_spawn\w*|eval|runpy|run_path"
                      r"|run_module|import_module|__import__|spec_from_file_location|SourceFileLoader|require)\b")
# Merges a pull request. Only publish.py calls it, after checking every condition.
MERGE_SCRIPT = "merge_change.py"
APPROVE = re.compile(r"(?<![\w.-])/(swfactory:)?(approve|outcome)(?![\w/.-])")
# Words that may come before the program that a command really starts.
WRAPPERS = {"env", "nohup", "time", "exec", "command", "setsid", "timeout", "nice", "stdbuf", "xargs",
            "do", "then", "else", "!"}
WRITERS = {"rm", "mv", "cp", "tee", "truncate", "ln", "touch", "chmod", "dd", "rsync", "install"}
# For MCP tools. A tool that starts with one of these, or ends in "read", changes nothing.
READS = {"get", "list", "search", "read", "describe", "view", "show", "find", "check", "compare"}
# Inputs that say a tool works on a repository, and not on files or documents of some other kind.
REPOSITORY = {"owner", "repo", "repository", "project_id", "projectId", "repo_path"}


def guarded(root):
    """The branches agents may not write to: main, master and the repository's default branch."""
    names = set(MAIN)
    try:
        head = git(root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD").strip()
        names.add(head.split("/", 1)[-1])
    except FactoryError:
        pass  # not set, as in a repository that was never cloned
    config = read_json(root / CONFIG)
    if isinstance(config, dict) and isinstance(config.get("default_branch"), str):
        names.add(config["default_branch"])
    return names


def mcp_problem(tool, inputs, branches):
    """Judged by the tool's name, never by the text it is given, which may only mention a merge."""
    name = as_words(tool.split("__")[-1])
    parts = name.split()
    if not parts or parts[0] in READS or parts[-1] == "read":
        return None
    words = set(parts)
    on_repository = bool(REPOSITORY & set(inputs))
    merging = name.replace("merge request", "request_")  # "merge request" is a thing, not the act of merging
    if ("merge" in merging.split() or "automerge" in words) and "disable" not in words and (
            on_repository or words & {"auto", "automerge", "pull", "pr", "branch", "branches", "request"}):
        return "agents may not merge"
    if words & {"ruleset", "rulesets"} or {"branch", "protection"} <= words:
        return "agents may not change branch rules"
    if "delete" in words and words & {"repository", "repo"} and len(words) == 2:
        return "agents may not delete a repository"
    writes = ("push" in words or {"commit", "files"} <= words or (
        words & {"file", "files", "ref"}
        and words & {"create", "update", "delete", "write", "upload", "move"}
        and not words & {"comment", "review", "note", "status"}))
    if writes and on_repository:
        branch = inputs.get("branch") or inputs.get("ref")
        # No branch means the default one.
        if not isinstance(branch, str) or branch.removeprefix("refs/heads/") in branches:
            return "agents may not write to main or the default branch"
    return None


def words(segment):
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


def calls(parts, program):
    """The arguments after each use of a program, however its path is written."""
    return [parts[i + 1:] for i, part in enumerate(parts) if Path(part).name == program]


def run_targets(parts):
    """The words that may name a script file which this command runs."""
    for i, part in enumerate(parts):
        if i == 0 and part == ".":
            targets = parts[1:2]
        elif INTERPRETER.fullmatch(Path(part).name):
            targets = parts[i + 1:]
        elif i == 0 and "/" in part:
            targets = [part]
        else:
            continue
        yield from targets


def merges_in_a_script(parts, cwd):
    """Whether the command runs a readable script file that merges a pull request."""
    for target in run_targets(parts):
        script = Path(cwd) / target
        try:
            if script.is_file() and script.stat().st_size < 1_000_000:
                if MERGES.search(script.read_text(encoding="utf-8", errors="replace")):
                    return True
        except OSError:
            pass
    return False


def starts_claude(parts):
    for part in parts:
        if Path(part).name in ("claude", "claude-code"):
            return True
        # Skip wrappers, their options and durations, and variable assignments.
        if not (Path(part).name in WRAPPERS or part.startswith("-") or re.fullmatch(r"\w+=.*|\d+[smhd]?", part)):
            return False
    return False


def nested_commands(command):
    """Commands carried inside another: shell -c, eval, $(...) and backticks."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = []
    found = []
    for i, token in enumerate(tokens):
        name = Path(re.split(r"[;&|(]", token)[-1]).name
        if name in SHELLS:
            for flag, script in zip(tokens[i + 1:], tokens[i + 2:]):
                if re.fullmatch(r"-\w*c", flag):
                    found.append(script)
                    break
        elif name == "eval":
            found.append(" ".join(tokens[i + 1:]))
    if "$(" in command or "`" in command:
        found += re.split(r"\$\(|`|\)", command)
    return found


def pushes_to_main(after_git, cwd, branches):
    while after_git and after_git[0].startswith("-"):
        if after_git[0] == "-C" and len(after_git) > 1:
            cwd = Path(cwd) / after_git[1]
        if after_git[0] == "-c" and len(after_git) > 1 and after_git[1].lower().startswith("alias."):
            return True  # an alias made up on the spot could be a push under another name
        after_git = after_git[2 if after_git[0] in ("-C", "-c") else 1:]
    if not after_git or after_git[0] not in ("push", "send-pack"):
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
        if name in branches:
            return True
    return False


def bash_problem(command, cwd, branches, whole=None):
    whole = whole or command  # an approve command may be piped in from another part
    if INLINE_CODE.search(command) and (HOOK_IMPORTED.search(command) or HOOK_SUBSTITUTED.search(command)
                                        or HOOK_NAMED.search(command) and LAUNCHES.search(command)):
        return "agents may not run the factory's hooks"
    if UNMARKS.search(command):
        return "agents may not hide that they are agents"
    if INLINE_CODE.search(command) and (MERGES.search(command) or re.search(r"\bmerge_change\b", command)):
        return "agents may not merge"
    for segment in re.split(r"&&|\|\||[;\n|]", command):
        # Redirections and a trailing & are not arguments.
        parts = words(re.sub(r"(\d*|&)>>?(&\d+|\s*[^\s]+)|<\s*[^\s]+|&\s*$", " ", segment).strip().strip("()"))
        if not parts:
            continue
        if parts[0] == "cd" and len(parts) > 1:
            cwd = Path(cwd) / parts[1]
        if any(pushes_to_main(args, cwd, branches) for args in calls(parts, "git")):
            return "agents may not push to main or the default branch"
        if any(Path(target).name in HOOKS for target in run_targets(parts)):
            return "agents may not run the factory's hooks"
        if any(Path(target).name == MERGE_SCRIPT for target in run_targets(parts)):
            return "agents may not merge"
        if starts_claude(parts) and APPROVE.search(whole):
            return "agents may not approve specs or record outcomes"
        if merges_in_a_script(parts, cwd):
            return "agents may not merge"
        if any(Path(part).name in ("curl", "wget") for part in parts) and MERGES.search(segment):
            return "agents may not merge"
        for args in calls(parts, "gh"):
            rest = " ".join(args)
            if re.match(r"pr\s+merge\b", rest) or re.match(r"api\b.*(/merge\b|/merges\b|rulesets|/protection)", rest):
                return "agents may not merge or change branch rules"
        writes = Path(parts[0]).name in WRITERS or (parts[0] == "sed" and any(p.startswith("-i") for p in parts))
        if writes and (re.search(PROTECTED, segment) or re.search(SPEC, segment)
                       or re.search(r"\.factory(/[a-z0-9-]+)?/?(\s|$)", segment)):
            return "agents may not change factory records or config"
    if re.search(rf">>?\s*[\"']?[^\s\"'|;&]*({PROTECTED}|{SPEC})", command):
        return "agents may not change factory records or config"
    for inner in nested_commands(command):
        found = bash_problem(inner, cwd, branches, whole)
        if found:
            return found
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
    tool = event.get("tool_name") or ""
    if tool.startswith("mcp__"):
        return mcp_problem(tool, tool_input, guarded(root))
    if tool in ("Edit", "Write", "NotebookEdit"):
        path = tool_input.get("file_path") or tool_input.get("notebook_path")
        return write_problem(Path(cwd) / path, event.get("agent_type"), root) if path else None
    command = tool_input.get("command")
    return bash_problem(command, cwd, guarded(root)) if isinstance(command, str) else None


if __name__ == "__main__":
    found = problem(json.load(sys.stdin))
    if found:
        print(f"Blocked by swfactory: {found}.", file=sys.stderr)
        sys.exit(2)
