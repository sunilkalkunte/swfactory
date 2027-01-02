# Changelog

## 0.8.0

- `status.json` and events are version 2. **Update anything that reads version 1 first:** there are new states, fields, actions, reason codes and the actor `builder`. Old event lines stay version 1.
- New states: `drafting`, `needs_answers`, `approving` and `stopped`. `building` now also shows during a fix round.
- `status.json` adds `title`, `state_since`, `max_rounds`, `stopped_at`, `reason_codes`, `failure`, `outcome` and `merge_refusal`.
- A gate that cannot run, and a pull request that fails to open, now show `needs_human` and stay that way.
- `failure` records an API error that stopped an agent or the session. It can miss some; [docs/status.md](docs/status.md) says which.
- A spec that was split can be closed: `/swfactory:new` asks when you start one of its features. There is no command yet that stops a build.

## 0.7.1

- The saved diff is exactly what git writes. A lone carriage return was turned into a newline.
- `status.json` reads the risk from the spec's frontmatter, as the merge rule does.
- The guard no longer blocks inline code that only names a hook script. It still blocks inline code that imports one, or names one and can run or load code.

## 0.7.0

- The record of a merge now keeps when GitHub says the pull request was merged, for auto-merges and for merges you make yourself. Merges recorded before this have no such time.

If you read `events.jsonl`: `merge` events have a new field, `merged_at`. `time` is unchanged.

## 0.6.0

- Spec approvals also record who approved, by git's `user.name`, and the commit you were on. Older approvals still count.
- For a pull request you merge yourself, the record keeps who approved that commit on GitHub.
- An auto-merge that GitHub's rules block is logged as `github_rules`, not as `could_not_check`.
- `init` asks which models the agents use.
- [SECURITY.md](SECURITY.md#what-holds-each-claim) says what holds each claim.

## 0.5.1

- `/swfactory:strict` now says "could not check" for a token that lists no permissions. It said "in place" for a Codespace token, which can change workflows.

## 0.5.0

- `/swfactory:strict` checks whether GitHub would stop an agent from merging without you: the account, the token, the branch rules, bypass and code owners. It reads and reports only.
- [Strict mode](docs/strict-mode.md) describes the setup it checks.

## 0.4.0

- The guard now checks MCP tools. It blocks those that merge, turn on auto-merge, change branch rules, delete a repository or write to a protected branch, going by their names.
- It protects your default branch, whatever it is called, as well as `main` and `master`. If yours has another name and you set up before this, add `"default_branch"` to `factory.config.json`.

## 0.3.0

- Each attempt to auto-merge is logged with its risk, size and why it was refused.
- `/swfactory:outcome <id> fine|fix|reverted` records how a merged change turned out.
- A merge that GitHub made but reported as failed is now recorded as swfactory's.

If you read `events.jsonl`: `merge` events have new fields, and there is a new action, `outcome`.

## 0.2.1

- Without a working `python3`, the plugin now stays out of the way of other projects. In a repository set up with it, the guard still blocks and says why.
- A build stops before it starts if `gitleaks` is missing, or `gh` where pull requests are on.

## 0.2.0

If you already use swfactory:

- **Checks see fewer environment variables.** They get only basic ones and those named in `"env"` in `factory.config.json`. See [environment variables](docs/quickstart.md#environment-variables).
- **Pull requests on public repositories say less.** The spec and the reviewers' text are left out. `"pr_details": "full"` puts them back.
- **`init` does not change a CI file it wrote before.** The fixes to the generated file are not in yours: copy them from `plugin/templates/factory-ci.yml`.

Also new:

- All reviewers run before anyone is asked to test, and a preview command gives a link to the reviewed commit.
- Auto-merge, off by default and experimental.
- Merges you make by hand are recorded.
- The repository's `.venv` is used, and an editable install is imported from the worktree.
- The generated CI installs what the repository declares, and its actions and gitleaks are pinned.

## 0.1.0

The first version. It was never tagged or released.
