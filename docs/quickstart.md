# Quickstart

## You need

- Claude Code 2.1.323 or later
- `git`, `python3` 3.9 or later and [`gitleaks`](https://github.com/gitleaks/gitleaks) on your PATH
- macOS or Linux. Do not install it on Windows: it is not supported, and may block commands in every project there
- [`gh`](https://cli.github.com), signed in, if you want pull requests
- A git repository with at least one commit, and tests that pass
- For Python, your tools installed in `.venv` or `venv` at the root of the repository, or already on your PATH. swfactory finds that folder itself; you do not need to activate it

## 1. Install

In Claude Code:

    /plugin marketplace add sunilkalkunte/swfactory
    /plugin install swfactory@swfactory

Then run `/reload-plugins`, or start a new session.

## 2. Set up a repository

From the root of your repository:

    /swfactory:init

It proposes your test, lint and type check commands, asks you to confirm them, and writes:

| File | What it is |
| --- | --- |
| `factory.config.json` | commands, models, line limit, whether to open pull requests, how to preview, environment variables |
| `.github/workflows/factory-ci.yml` | runs the same commands and a secret scan on GitHub |
| `.claude/settings.json` | points teammates to the plugin |
| `.gitignore` | ignores `.factory/`, where run files live |

The CI file installs what the root of your repository declares: `requirements*.txt`, a package in `pyproject.toml` or `setup.py` with its extras and dependency groups, Poetry, `Pipfile` and Node packages. It adds pytest, ruff, flake8 or mypy if a command needs one that none of those brought in, at its latest version. `init` names any other program it cannot install. Read the file and adjust it: every tool your commands use must be installed there.

**Commit these files before your first build.** A build reads the config from the commit, so that a change cannot loosen its own rules. Once the config exists, agents cannot edit it; you can.

## 3. Protect your default branch

The plugin's hooks stop ordinary mistakes, not a determined command. In your repository on GitHub: **Settings, Rules, Rulesets, New branch ruleset**. Target the default branch, then turn on:

- Require a pull request before merging
- Require status checks to pass, with **Require branches to be up to date before merging** turned on, and add `checks`

The `checks` job can be picked after it has run once, for example on the pull request that adds these files. Private repositories may need a paid GitHub plan.

The hooks protect `main`, `master` and your remote's default branch. If your default branch has another name, check that `factory.config.json` says so; `init` writes it:

    "default_branch": "trunk"

To have GitHub hold agents back as well, see [strict mode](strict-mode.md).

## 4. Build a feature

    /swfactory:new "Show how many tasks are open on the home page"

Answer the questions, read the spec, then:

    /swfactory:approve 001-open-count
    /swfactory:build 001-open-count

Use the id that `new` printed. Run these in auto or default permission mode, never bypass.

The result is **would merge** or **needs human**, with reasons. Nothing is merged for you unless you turn on auto-merge, which is experimental. Without pull requests, the change is on the `factory/<id>` branch, in `.factory/<id>/worktree`.

### Test a change

The result has a `Test:` line. It says ready only when checks passed, every reviewer and the approver reported on the same commit, nothing is blocking and every acceptance criterion is met or is one that only you can check. Those are listed for you to try, and such a change does not merge itself. A change can be ready and still need you to decide.

For a web app, give `init` a preview command with `{port}` in it, or add it to `factory.config.json` yourself and commit it before the build:

    "preview": "python -m app --port {port}"

The session then shows a link. It starts the app from a temporary copy of the reviewed commit, on 127.0.0.1 only, until you stop it. An app that prints its sign-in link only to a terminal has to be started by you, with the command shown. Packages the change adds are not installed for you. The link runs the change with your permissions: see [SECURITY.md](../SECURITY.md).

## What a pull request says

On a public repository, or one whose visibility cannot be checked, the body holds verdicts, finding counts, criteria and reasons, not the spec or anything a reviewer wrote. Read those in `.factory/<id>/`. To publish them anyway, add to `factory.config.json` and commit:

    "pr_details": "full"

## How a merge turned out

`.factory/events.jsonl` logs each attempt to merge: the risk, the lines of production code and, if refused, why. Once you know how a merged change went, type:

    /swfactory:outcome 001-open-count fine

or `fix` if a later change had to correct it, or `reverted`.

## Environment variables

The checks get only basic variables (such as `PATH`, `HOME`, `TMPDIR`, the locale and the virtual environment's) plus the ones named in `factory.config.json`, so that keys in your shell are not handed to new code. Name what your commands need, without values:

    "env": ["DATABASE_URL"]

Each named variable must be set when you build. CI does not get it by itself: set it in the CI file too. The test link gets only the basic ones.

If a check fails for want of a variable, the build cannot pick up a changed config, because it reads the one at the commit it started from. To recover:

1. Commit the name in `factory.config.json` to your branch.
2. `git worktree remove .factory/<id>/worktree` and `git branch -D factory/<id>`.
3. In `.factory/<id>/`, delete everything except `spec.md` and `approval.json`.
4. Build again.

## Auto-merge (experimental)

To have low risk changes that pass merge on their own, answer yes when `init` asks, or add to `factory.config.json` and commit:

    "pr": true,
    "auto_merge": true

It needs the ruleset from step 3, with the up-to-date setting, so private repositories may need a paid plan. It merges only if the branch on GitHub is where the build started, so `build` stops at the start if yours differs, for a change that could merge itself. If another change is merged while a build runs, that pull request waits for you. See [what has to hold](../README.md#auto-merge-experimental).

## Teammates

The committed `.claude/settings.json` turns the plugin on but does not download it. After trusting the folder, each person runs once, in the repository:

    claude plugin marketplace add sunilkalkunte/swfactory
    claude plugin install swfactory@swfactory --scope project

## If something fails

- **Secret scan fails on GitHub but not locally:** CI scans the whole history, so it can find an old secret. Rotate it, then add it to a `.gitleaksignore` file.
- **"there is no new commit":** a round runs once per commit.
- **A hook blocks something you meant to do:** do it yourself in a terminal.

## Updating

Each release has a new version, listed in the [changelog](../CHANGELOG.md). Auto-update is off unless you turn it on under Marketplaces in `/plugin`. To update, refresh the marketplace first, or the new version may not be seen:

    claude plugin marketplace update swfactory
    claude plugin update swfactory@swfactory

In a repository that has it installed with project scope, run the second there too with `--scope project`, or the old copy stays. Then restart Claude Code.

## Removing

    claude plugin uninstall swfactory@swfactory
    claude plugin marketplace remove swfactory

Run the first with `--scope project` too in each repository that has it. Then, in each repository you set up, delete `factory.config.json`, `.github/workflows/factory-ci.yml`, the `.factory/` folder and its line in `.gitignore`, and take the `swfactory` entries out of `.claude/settings.json`. Remove any `factory/` branches and worktrees you no longer want, and take `checks` out of the branch ruleset, or pull requests will wait for it.
