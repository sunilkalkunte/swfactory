# swfactory

Takes a requirement to a reviewed change. You approve a spec, an agent builds it in its own worktree, separate agents review the commit, and a script decides whether it would merge. A person merges, unless you turn on auto-merge, which is experimental.

    /plugin marketplace add sunilkalkunte/swfactory
    /plugin install swfactory@swfactory

- `/swfactory:init` sets up a repository
- `/swfactory:new "<requirement>"` writes a spec and stops for your approval
- `/swfactory:approve <id>` approves it
- `/swfactory:build <id>` builds, reviews and reports

Needs macOS or Linux, Claude Code 2.1.323 or later, `python3` 3.9 or later, `git` and `gitleaks`; `gh` for pull requests. It does nothing in a repository without a `factory.config.json`.

Scripts and hooks keep a status file for each task and an event log under `.factory/`, for a user interface to read.

The hooks are a safety net against mistakes, not a security barrier. Read what the gate does not guarantee before relying on it: https://github.com/sunilkalkunte/swfactory
