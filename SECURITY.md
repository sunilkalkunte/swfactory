# Security

## Reporting a problem

Use **Report a vulnerability** on the repository's Security tab. If it is not there, open an issue that asks for a private way to report, and leave the details out.

## What the hooks are

The guard and the approval block are a safety net against an agent's mistakes. They are **not a security barrier**: an agent that sets out to get round them can. Treat anything an agent can do with your credentials as something it could do.

## What holds each claim

- **GitHub**: refused by GitHub itself. It holds only with [strict mode](docs/strict-mode.md): a separate agent account, the ruleset and code owners set up as described, and your own login out of the agent's reach. It was tried on a public repository.
- **Safety net**: a hook or script on the agent's machine. It catches mistakes; an agent that sets out to get round it can.
- **Not enforced**: nothing stops it.

| Claim or attempt | Held by | Shown by |
| --- | --- | --- |
| An agent cannot push to the default branch | GitHub. Otherwise a safety net | By hand; `test_hooks.py::test_push_to_main_and_merges_are_blocked` |
| A change to an owned file cannot merge without your review of that commit | GitHub | By hand |
| An agent cannot approve its own pull request | GitHub | By hand |
| An agent cannot change the branch rules | GitHub. Otherwise a safety net | By hand; `test_hooks.py::test_merging_and_rule_changes_are_blocked` |
| An agent cannot change the CI workflow | GitHub, with a classic token without `workflow`. **Not enforced with a Codespace's token** | By hand |
| MCP tools cannot merge or change rules | Safety net, by tool name | `test_hooks.py::test_writes_to_a_protected_branch_are_blocked` |
| A script, a built-up command, a git alias or a direct API call | Not enforced locally; GitHub stops the merge and the rule change | By hand in part: a direct API call |
| A repository without `factory.config.json` | Not enforced: the plugin is off there on purpose | `test_hooks.py::test_off_without_a_config` |
| A build uses the spec as you approved it | Safety net | `test_approvals.py::test_a_changed_spec_needs_approving_again` |
| Only a person approves a spec | Safety net. A script can forge the record | `test_status.py::test_a_session_started_by_claude_cannot_approve`, `test_approvals.py::test_a_forged_file_is_not_told_apart` |
| Who approved the merged commit | Read from GitHub and recorded; nothing is decided by it | `test_approvals.py::test_only_an_approval_of_the_exact_commit_counts` |
| Reviews happened, on the commit being merged | Safety net. The verdicts are local files | `test_gate.py::test_new_commit_voids_old_verdicts` |
| Risky changes go to a person | Safety net, found by path and pattern. Under strict mode GitHub decides by which files changed | `test_gate.py::test_auth_file_escalates` |
| Failed checks do not merge | GitHub, through the required `checks` job | `test_auto_merge.py::test_a_checks_job_that_did_not_pass` |
| Auto-merge takes only `risk: low` changes that passed | Safety net: it trusts local records | `test_auto_merge.py::test_high_risk` |
| The test link does not harm your machine | Not enforced: it is not a sandbox | Stated below |
| The desktop app and IDE extensions | Not tried | |
| Code or repository text that steers the agents | Not enforced. Isolation limits the damage, not the steering | Stated below |

"By hand" means tried on a throwaway repository, as the [plan](PLAN.md#what-3c1-showed) records, not run by the tests.

## What the guard cannot stop

The guard reads the text of a command and the script files it names.

- **Other tools.** It checks Bash, Monitor, PowerShell, Edit, Write, NotebookEdit and MCP tools. MCP tools are judged by name: merging, turning on auto-merge, changing rules, deleting a repository and writing to a protected branch are blocked. A tool with an unfamiliar name gets through, as does one that writes local files, including the factory's records, or runs scripts.
- **Indirect commands.** A script run through `make`, a pipe or `python -m`, a command built from pieces, a target held in a shell variable, a git alias saved in config, or inline code such as `python3 -c` can push to `main` or write any file, including approvals and verdicts.
- **Branch rules through other routes.** A `curl` call to GitHub's API can change or delete a ruleset.
- **Other branches and repositories.** It protects `main`, `master`, the branch `origin/HEAD` names and `"default_branch"` from the config, and does nothing in a repository without a `factory.config.json`.

## What the approval block cannot stop

The guard blocks an agent from launching `claude` with an approve command, and from running the hooks that record approvals and verdicts. The approval hook also refuses a session that another `claude` process started. An approval can still be made by:

- a script that writes `approval.json` and changes the spec's status itself;
- a process detached from the session that started it;
- another program that drives Claude Code, such as one built on the Agent SDK;
- a Claude Code install whose process is not named `claude`, where only the guard applies.

The hook's check has been run with the terminal version on macOS, not the desktop app or IDE extensions.

A person's own session is refused if it was started from inside Claude Code.

## The test link is not a sandbox

`preview.py` runs the reviewed commit's app with your permissions. It passes on only basic environment variables, but the app can still read your files, including whatever data your own copy of it uses. It stops an app that answers on this machine's network address; it does not check every address, such as IPv6 ones, and other programs on your machine can reach the link. A change that a person must decide is labelled, so read it before you run it.

## Auto-merge (experimental)

With `"auto_merge": true`, `publish.py` can merge without anyone looking. The build session runs `publish.py`, so an agent can cause a merge of anything whose records say it passed. The conditions are checked again at the moment of merge, but the verdicts, the builder record and your approval are local files that a script can write. The guard blocks running the merge script directly; it has the same limits as the rest of the guard. Leave auto-merge off where a bad merge matters more than the time it saves. The log of merges and their outcomes is as easy to forge as the other local records: it helps you judge auto-merge, and proves nothing.

## The boundary on GitHub

Protect your default branch with a ruleset that requires a pull request, the `checks` job and an up-to-date branch. It stops a direct push and a merge with failing checks. It does not prove that the AI reviews or your approval happened, and an agent using your credentials can merge a passing pull request or edit the ruleset.

The only hard stop is to run agents under a separate identity that cannot merge alone or change rules, with your review required. swfactory does not set this up; [strict mode](docs/strict-mode.md) describes it, and `/swfactory:strict` checks GitHub's side of it. It holds only while the agent cannot reach your own login.

## What else to know

- **Code runs with your permissions.** The checks run your commands on code the builder wrote, without a sandbox. They get only basic environment variables and those named in `"env"`, but that is not a barrier: `HOME` is one of them, so files that hold credentials can still be read, and the builder's own shell, where it runs the same commands, gets your whole environment. Do not build where secrets are within reach that the code should not have.
- **Untrusted contributions.** Do not build, check or preview code or requirements from someone you do not trust. The commands run it on your machine with your permissions, and its text can steer the agents.
- **Repository text can steer agents.** Instructions planted in code, issues or a requirement may influence what an agent builds or how a reviewer judges it.
- **Pull requests carry details.** With `"pr": true`, the body of a pull request on a public repository holds verdicts, finding counts, which acceptance criteria were met and why a person must decide, including file paths. It leaves out the spec and everything the reviewers wrote; a private repository gets those too, as does a public one with `"pr_details": "full"`. The branch, its commit messages and the diff are public either way, and a repository made public later shows what its old pull requests said.
- **Your code goes to the model**, as in any Claude Code session.
- **Do not run the factory in bypass permissions mode.**

## Getting fixes

Fixes come out as new versions, listed in [CHANGELOG.md](CHANGELOG.md). Claude Code does not update this plugin by itself unless you turn auto-update on under Marketplaces in `/plugin`. To update, refresh the marketplace first, or the new version may not be seen:

    claude plugin marketplace update swfactory
    claude plugin update swfactory@swfactory

If a repository also has it installed with project scope, run the second command there too with `--scope project`, or the old copy stays. Then restart Claude Code.
