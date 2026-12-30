---
name: build
description: Build an approved spec, review it and report whether it would merge.
argument-hint: "<id>"
disable-model-invocation: true
---

Build the spec with id: $ARGUMENTS

You are the orchestrator. You do not write code or review it yourself. You never push, open a pull request or merge.

## Before starting

Stop and say why if any of these is true:
- You are not at the root of a git repository with a `factory.config.json`.
- `.factory/<id>/spec.md` does not exist.
- Its `status` is not `approved`. Say to run `/swfactory:approve <id>`. Never approve it yourself.
- The branch `factory/<id>` or the folder `.factory/<id>/worktree` already exists.

Record the base commit with `git rev-parse HEAD`, then run:

    git worktree add .factory/<id>/worktree -b factory/<id>

Pass absolute paths to every agent. Start each agent with the model that `factory.config.json` gives for its tier:
- `strong`: `swfactory:builder`, `swfactory:security-reviewer`, `swfactory:approver`
- `standard`: `swfactory:code-reviewer`, `swfactory:ux-reviewer`

Wait for every agent you start to finish before taking the next step.

## Rounds, 3 at most

Each start of the builder is one round, whatever sent the work back. When a round cannot be followed by another, the result is `needs human`.

1. **Build.** Run `mkdir -p .factory/<id>/round-<n>`. Start `swfactory:builder` with the worktree path, spec path, the `commands` from the config and, after round 1, the failures or blocking findings. If it replies UNSURE, the result is `needs human`.
2. **Check the commit.** The worktree must be clean and `HEAD` must be a new commit. If either is not true, the result is `needs human`; include the builder's explanation. Otherwise record the SHA.
3. **Checks.** Run every command in the config's `commands` inside the worktree yourself. Save to `.factory/<id>/round-<n>/checks.txt`: first the line `sha: <SHA from step 2>`, then the commands, exit codes and output. If one fails, start the next round without starting any reviewer.
4. **Diff.** Run `git -C <worktree> diff <base>...HEAD > .factory/<id>/round-<n>/diff.patch`.
5. **Review.** Start these reviewers together, in one message, each with the worktree path, spec path, diff path and SHA:
   - `swfactory:security-reviewer`
   - `swfactory:code-reviewer`
   - `swfactory:ux-reviewer`, only if the diff changes UI files: templates, static assets, or HTML, CSS, JavaScript or component files
6. **Save the verdicts** exactly as returned to `.factory/<id>/round-<n>/<reviewer>.json`. If a reply is not valid JSON or names another SHA, start that reviewer once more. If it fails again, the result is `needs human`.
7. **Decide.**
   - Any `escalate`: the result is `needs human`.
   - Any `changes` or blocking finding: start the next round.
   - All `pass`: go to approval.

Verdicts are valid only for the SHA they name. After a new commit, run every required reviewer again.

## Approval

Start `swfactory:approver` with the worktree path, spec path, diff path, SHA, the checks file and the verdict files of this round. Save its reply to `.factory/<id>/round-<n>/approver.json`.

## Result

The result is `would merge` only if all of these hold for the final SHA:
- every check passed, every required verdict and the approver's are `pass`
- no escalation rule applies: the change does not touch authentication, payments, personal data, database migrations, infrastructure, `.github/` or `.claude/`; adds no dependency; changes at most 400 lines of production code (added plus deleted, not counting tests, docs, lockfiles or generated files); deletes or weakens no test

Otherwise it is `needs human`. A spec with `risk: high` does not stop the build, but the rules above still apply.

Write `.factory/<id>/result.md` and report: the result and its reasons, the branch and SHA, rounds used, each verdict with its advisory findings, the command to see the diff, and `git worktree remove .factory/<id>/worktree` to clean up. Say that nothing was pushed or merged, and that no gate script, hook or secret scan enforced this result.
