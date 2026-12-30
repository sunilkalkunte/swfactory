# swfactory

Takes a requirement to a reviewed change. You approve a spec, an agent builds it in its own worktree, separate agents review the commit, and a script decides whether it would merge. A person merges.

    /plugin install swfactory --marketplace sunilkalkunte/swfactory

- `/swfactory:init` sets up a repository
- `/swfactory:new "<requirement>"` writes a spec and stops for your approval
- `/swfactory:approve <id>` approves it
- `/swfactory:build <id>` builds, reviews and reports

Needs Claude Code 2.1.323 or later, `python3`, `git` and `gitleaks`; `gh` for pull requests. It does nothing in a repository without a `factory.config.json`.

The hooks are a safety net against mistakes, not a security barrier. Read what the gate does not guarantee before relying on it: https://github.com/sunilkalkunte/swfactory
