# swfactory

A small software factory for [Claude Code](https://code.claude.com). It takes a requirement to a reviewed change:

1. `/swfactory:new "<requirement>"`: a spec writer asks its questions and writes a spec with numbered acceptance criteria. It stops.
2. `/swfactory:approve <id>`: you approve it.
3. `/swfactory:build <id>`: a builder works on its own branch and worktree, tests first. A script runs your tests, lint, type check and a secret scan. Security, code and UI reviewers read the same commit. Findings go back to the builder, for 3 rounds at most.
4. An approver checks each acceptance criterion, and a gate script reports **would merge** or **needs human**. With pull requests on, it opens one and waits for CI. **A person merges it.**

Start with the [quickstart](docs/quickstart.md).

## What it sends to a person

Changes to authentication, payments, database migrations, infrastructure, `.github/`, `.claude/` or the factory config; added dependencies; more than 400 lines of production code; removed or skipped tests; 3 rounds used up; a reviewer that is unsure. These are found from file paths and simple patterns, so they can miss things and can flag things that are fine.

## What the gate does not guarantee

- **That the change is correct or safe.** The reviewers are language models reading code. They miss things.
- **That anything on GitHub enforces the reviews.** GitHub can require the CI check. It cannot verify that the AI reviews happened.
- **That agents cannot get round the hooks.** The hooks read the text of a command. A script such as `python3 -c` can still push, or write a verdict file. Protect your default branch with a ruleset that requires a pull request and the `checks` job.
- **That your data stays local.** Your code is sent to the model, as in any Claude Code session.

Do not run it in bypass permissions mode. Its scripts and hooks run with your permissions.

## Status

Version 0.1, built-in reviewers only. Commands and checks are detected for Python and Node; other stacks work if you give the commands and edit the CI file. It has been run on macOS. Windows is not supported.

On real GitHub, the generated CI file and opening a pull request from a build have each been run on a small Python repository. The `needs-human` label and CI for Node have not.

For Node, only npm has been tried, not pnpm or yarn. Checks run in a worktree inside your repository and use the `node_modules` of your main checkout, so install dependencies there first.

## Working on it

`plugin/` is generated from `core/` and `adapters/claude/`. Edit those, then run `python3 build.py` and `python3 -m unittest discover -s tests`. The design is in [PLAN.md](PLAN.md).

## Licence

[Apache-2.0](LICENSE)
