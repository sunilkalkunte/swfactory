# swfactory

A small software factory for [Claude Code](https://code.claude.com). It takes a requirement to a reviewed change:

1. `/swfactory:new "<requirement>"`: a spec writer asks its questions and writes a spec with numbered acceptance criteria. It stops.
2. `/swfactory:approve <id>`: you approve it.
3. `/swfactory:build <id>`: a builder works on its own branch and worktree, tests first. A script runs your tests, lint, type check and a secret scan. Security, code and UI reviewers read the same commit. Findings go back to the builder, for 3 rounds at most. A builder that says it is unsure is still reviewed, and the change goes to a person.
4. An approver checks each acceptance criterion, and a gate script reports **would merge** or **needs human**. With pull requests on, it opens one and waits for CI. **A person merges it**, unless you turn on [auto-merge](#auto-merge-experimental), which is experimental.
5. Once the change is reviewed, you can test it through a [local link](docs/quickstart.md#test-a-change) to exactly the reviewed commit.

swfactory is an independent project for Claude Code. It is not made or endorsed by Anthropic.

It runs a repository's code and commands on your machine with your permissions, without a sandbox. Do not use it on code or requirements from someone you do not trust.

Start with the [quickstart](docs/quickstart.md), or look at [a sample run](docs/sample-run.md). A user interface can follow a task through [status files, an event log and a record of what each agent is doing](docs/status.md).

## Models

`init` asks which model each tier uses, and `factory.config.json` keeps the answer: `"models": {"strong": "opus", "standard": "sonnet"}`. `strong` is the builder, the security reviewer and the approver; `standard` is the spec writer, the code reviewer and the UI reviewer. A stronger model uses more of your plan's allowance, and a weaker one is likelier to miss things.

## Auto-merge (experimental)

Auto-merge has had little use on real repositories, and its rules may change.

Each attempt is logged with its risk, size and, if refused, why. When you know how a merged change went, type `/swfactory:outcome <id> fine`, `fix` or `reverted`, so that there is something to judge auto-merge by.

Off unless `factory.config.json` says `"auto_merge": true` and `"pr": true`. The pull request is then squash merged when all of these hold, checked again at that moment:

- the approved spec says `risk: low`;
- the gate says would merge for that exact commit; advisory findings do not stop it;
- the `checks` job passed on it, and the pull request is open with it as head;
- the default branch on GitHub is still where the build started;
- a ruleset on it requires a pull request, the `checks` job and an up-to-date branch.

Otherwise it says which did not hold and leaves the pull request for you. Nobody looks at a change that merges this way before it reaches your branch, so a problem found afterwards is undone with a revert.

## What it sends to a person

Changes to authentication, payments, personal data, database migrations, infrastructure, `.github/`, `.claude/` or the factory config; added dependencies; more than 400 lines of production code; removed or skipped tests; 3 rounds used up; a reviewer that is unsure. These are found from file paths and simple patterns, so they can miss things and can flag things that are fine.

### The personal data rule

A production file is sent to a person if its name says user, customer, profile, member, employee, patient, contact, PII, GDPR, privacy or consent, or if a line added or removed in it names a common field such as email, phone, first or last name, date of birth, a postal or IP address, a national ID, a card or bank number, salary, gender, religion, medical details or a location in latitude and longitude. It cannot be switched off in the config.

It will miss:

- **Data under other names:** `name`, `address`, `contact_info`, `mail`, `uid`, a column called `c7`, or words run together such as `useremail`.
- **Other languages and regions:** only the English words above are known, and most countries' ID numbers are not.
- **Code that handles personal data without naming it:** logging a whole request, `SELECT *`, serialising a whole record, exporting a table, or changing who may see a page.
- **Changes near the data:** only the changed lines and the file's name are read, not the rest of the file.
- **Tests and docs:** real people's details pasted into test data or documentation are not looked for.
- **Actual values:** it looks for field names, not for an email address or a phone number written in the code.

The security reviewer is also told to escalate personal data, which may catch some of these; it is a language model and may not. A project that works with these fields every day will be sent to a person often.

## What the gate does not guarantee

[SECURITY.md](SECURITY.md#what-holds-each-claim) says for each claim whether GitHub enforces it, a local safety net catches mistakes, or nothing does.

- **That the change is correct or safe.** The reviewers are language models reading code. They miss things.
- **That anything on GitHub enforces the reviews.** GitHub can require the CI check. It cannot verify that the AI reviews happened.
- **That an auto-merged change was reviewed.** The reviews and your approval are files on your machine, which an agent with a shell could forge. CI and the ruleset are the only checks outside it.
- **That only a person approved a spec.** The guard stops an agent running the approval hook or launching `claude` with an approve command, and the hook refuses a session that another Claude Code session started. A person's own session is refused too if it was started from inside Claude Code. A detached process, a script that writes the files itself, or another program that drives Claude Code can still approve.
- **That agents cannot get round the hooks.** The hooks read the text of a command. A script such as `python3 -c` can still push, or write a verdict file. Protect your default branch with a ruleset that requires a pull request, the `checks` job and an up-to-date branch.
- **That your data stays local.** Your code is sent to the model, as in any Claude Code session.

Do not run it in bypass permissions mode. Its scripts and hooks run with your permissions. [SECURITY.md](SECURITY.md) lists what the guard and the approval block cannot stop, and how to report a problem.

## Status

Version 0.6, built-in reviewers only ([changelog](CHANGELOG.md)). Commands and checks are detected for Python and Node; other stacks work if you give the commands and edit the CI file. It needs Python 3.9 or later. It is used on macOS, and CI runs its tests on Linux and macOS. Windows is not supported.

On real GitHub, the generated CI file has been run for Python and npm projects, not for pnpm or yarn. Pull requests from builds, the `needs-human` label, one auto-merge and the record of merges made by hand have been run with a Python repository.

The checks see only basic environment variables and the ones named in `"env"` in `factory.config.json`; the builder's own shell is not limited. See [environment variables](docs/quickstart.md#environment-variables).

For Python, a `.venv` or `venv` at the root of your main checkout is used for the builder, the checks and the preview without being activated. The folder a command runs in, and its `src` folder, are put first on `PYTHONPATH`, so a package installed there in editable mode is imported from the worktree. A package kept in any other folder is still imported from the main checkout, and so is one installed in an environment other than these two.

For Node, only npm has been tried, not pnpm or yarn. Checks run in a worktree inside your repository and use the `node_modules` of your main checkout, so install dependencies there first.

## Working on it

`plugin/` is generated from `core/` and `adapters/claude/`. Edit those, then run `python3 build.py` and `python3 -m unittest discover -s tests`. The design is in [PLAN.md](PLAN.md), and [releasing](docs/releasing.md) says how a version goes out. See [contributing](CONTRIBUTING.md) and [support](SUPPORT.md).

## Licence

[Apache-2.0](LICENSE)
