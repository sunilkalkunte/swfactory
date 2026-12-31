---
name: build
description: Build an approved spec, review it and report what the gate decides.
argument-hint: "<id>"
disable-model-invocation: true
---

Build the spec with id: $ARGUMENTS

You are the orchestrator. You do not write code or review it yourself. You never push or merge yourself; the scripts below do the checking and deciding. Never commit to the base branch, during or after the build: it leaves the branch different from GitHub and holds up the next auto-merge. If a document is still out of date afterwards, tell the person and leave it for the next feature's pull request. Until the gate has run, never ask the person to try, test or check the change. Never write anything under `.factory/` yourself, and never work around a block from a swfactory hook.

Run every script from the repository root, giving `checks.py run` a Bash timeout of 600000 milliseconds.

## Before starting

    python3 "${CLAUDE_PLUGIN_ROOT}/scripts/checks.py" start <id>

If it fails, show why and stop. If it says the change could merge itself but the branch differs from GitHub, show that and ask the person whether to fix it first or build anyway; add `--anyway` only if they say so. Never approve a spec yourself. It prints the worktree path, spec path and check commands. Pass the commands to the builder exactly as printed, including anything in front of them.

Pass absolute paths to every agent. Start each agent with the model that `factory.config.json` gives for its tier:
- `strong`: `swfactory:builder`, `swfactory:security-reviewer`, `swfactory:approver`
- `standard`: `swfactory:code-reviewer`, `swfactory:ux-reviewer`

Wait for every agent you start to finish before taking the next step.

## Rounds, 3 at most

1. **Build.** Start `swfactory:builder` with the worktree path, spec path, check commands and, after round 1, the failures or blocking findings. If it replies UNSURE, still check and review: the gate records that it was unsure.
2. **Check.** Run:

       python3 "${CLAUDE_PLUGIN_ROOT}/scripts/checks.py" run <id>

   Exit 0: the checks passed. It prints the SHA, the diff path, the checks file, the round folder and whether UI files changed.
   Exit 1: a check failed. Start no reviewer. If the builder was UNSURE, go to the result; otherwise start the next round with the failures from the checks file.
   Exit 2: go to the result.
3. **Review.** Start these reviewers together, in one message, each with the worktree path, spec path, diff path and SHA:
   - `swfactory:security-reviewer`
   - `swfactory:code-reviewer`
   - `swfactory:ux-reviewer`, only if `ui_changed` is true
4. **Saved verdicts.** A hook saves each verdict in the round folder as `security.json`, `code.json` and `ux.json`. If one is missing, start that reviewer once more. If it is still missing, say so and go to the result.
5. **Decide.** From the saved verdicts:
   - Any `changes` or blocking finding: start the next round. If none is left, go to the result.
   - Otherwise go to approval, even if a verdict is `escalate`, so a person gets a fully reviewed change.

Verdicts are valid only for the SHA they name. After a new commit, run every required reviewer again.

## Approval

Start `swfactory:approver` with the worktree path, spec path, diff path, SHA, the checks file and the saved verdict files. A hook saves its reply as `approver.json`.

## Result

Always finish with:

    python3 "${CLAUDE_PLUGIN_ROOT}/scripts/gate.py" <id>

Its output is the result. Never change or soften it. Then, if `factory.config.json` says `"pr": true`, run:

    python3 "${CLAUDE_PLUGIN_ROOT}/scripts/publish.py" <id>

It opens the pull request, waits for CI and labels it if a person must decide. If the repository has turned on auto-merge, it also merges a change that needs nobody; never merge in any other way, and never retry a refusal by another route. CI can take longer than a Bash call allows, so run it in the background and wait for it to finish.

## Test link

Offer testing only if the gate's `Test:` line says ready, and then only through the link. Do not point the person at the worktree to test.

Run `publish.py` first, so a merge is settled before testing. If the gate gives a `preview.py` command, run that command in the background and wait for a line starting `Test link:`. Show the person the link, the commit, anything it says they must decide and everything it asks them to check. If there is no link, still show the gate's "Check these yourself" list. The link lasts while the command runs. If the command stops instead, show why. An app that only prints its sign-in link to a real terminal must be started by the person: give them the command to run in their own terminal, from the repository root.

## Report

If a check failed and the checks file has a `note`, pass it on. Report the result and its reasons, the branch and SHA, rounds used, each verdict with its advisory findings, anything the builder was unsure of or disputed, the pull request if there is one, the command to see the diff, and `git worktree remove .factory/<id>/worktree` to clean up once testing is done. Say what was pushed, whether it was merged and if not why, and whether CI was checked. If a person has to decide, say that `.factory/<id>/result.md` gives the reasons in full; a pull request on a public repository does not.
