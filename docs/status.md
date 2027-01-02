# Status files and the event log

For a user interface to read. swfactory's scripts and hooks write them; the gate never reads them.

| File | What it is | Format |
| --- | --- | --- |
| `.factory/<id>/status.json` | Where one task stands now. Replaced in one step, so a reader never sees half a file | [status.schema.json](../core/status.schema.json) |
| `.factory/events.jsonl` | One line for each thing that happened, for all tasks. Only added to | [event.schema.json](../core/event.schema.json) |

Both carry a `version`, now `2`. It changes if a field or a fixed value is added, changes meaning or goes; refuse a version you do not know. `events.jsonl` is only added to, so it keeps its version 1 lines, and a task's `status.json` stays version 1 until something is next recorded for it. Read both.

## What each agent is doing

`.factory/.activity/<id>/<role>.json` holds the last thing each agent did on a task: [schema](../core/activity.schema.json), [example](examples/activity.json). A new agent in the same role replaces the file.

- `running` is true while a tool call is under way, such as a test run. `doing` and `file` describe the last call.
- `file` is relative to the worktree or the repository, and null for anything outside them.
- `finished` is set when the agent stops, or when its session ends (`ended` says which). An agent stopped by an API error may report no stop, so its file stays unfinished until the session ends.
- **It cannot prove that a build is running.** A session that is killed sends no end, so compare `updated` with the time now and say "quiet", not "working".
- An agent appears once one of its own calls names the task. A spec writer reads older specs, so it appears only when it writes its own.
- When an agent makes several calls at once, `running` turns false as soon as the first one ends.
- No commands, output or prompts are kept, so there are no log lines to show.

## States

| State | Meaning | Example |
| --- | --- | --- |
| `drafting` | The spec is being written | [example](examples/status/drafting.json) |
| `needs_answers` | The spec writer asked questions, or proposed splitting the feature | [example](examples/status/needs_answers.json) |
| `awaiting_approval` | The spec is written and no valid approval exists | [example](examples/status/awaiting_approval.json) |
| `approved` | A person approved the spec; the build has not started | [example](examples/status/approved.json) |
| `building` | The builder is at work: before the first check, or fixing findings | [example](examples/status/building.json) |
| `checking` | The checks are running | [example](examples/status/checking.json) |
| `checks_failed` | The last checked commit failed a check | [example](examples/status/checks_failed.json) |
| `reviewing` | The checks passed; the gate has not decided | [example](examples/status/reviewing.json) |
| `approving` | The approver is checking each criterion | [example](examples/status/approving.json) |
| `waiting_for_ci` | The pull request is open and CI is running | [example](examples/status/waiting_for_ci.json) |
| `would_merge` | The gate says it would merge. A person merges it, or auto-merge tries to | [example](examples/status/would_merge.json) |
| `needs_human` | A person must decide; `reasons` says why | [example](examples/status/needs_human.json) |
| `merged` | The pull request was merged, by auto-merge or by a person. For a person's merge, `run.json` keeps who approved that commit on GitHub, when it could be read | [example](examples/status/merged.json) |
| `stopped` | The task was closed and will not be built | [example](examples/status/stopped.json) |

`building` also shows while the builder fixes findings, and `approving` from the approver's first call that names the task until the gate runs. `stopped` is set only when a person closes a task that waits on a split; there is no command yet that stops a build.

An [example event log](examples/events.jsonl) is also given.

## Fields added in version 2

| Field | Meaning |
| --- | --- |
| `title` | The first heading of the spec, or null |
| `state_since` | When `state` last changed. For a version 1 file rewritten in the same state, its last write, which is approximate |
| `max_rounds` | The round limit that applies |
| `stopped_at` | With `needs_human`, `needs_answers` or `stopped`, where the task got to |
| `reason_codes` | Fixed codes from [the schema](../core/status.schema.json). With `needs_human`, never empty: `unrecorded` for a result saved before version 2 |
| `failure` | An API error that stopped an agent or the session: `rate_limit` or `api_error`, which role, and when. Cleared by the next step. The state does not change |
| `outcome` | What a person said of a merged change, and when |
| `merge_refusal` | Why auto-merge last refused this commit |

## What to expect

- **`failure` can miss things.** An agent that fails before any tool call of its own names a task, and a failure of the main session, are recorded only if that session has worked on exactly one build still under way. A failure while drafting is not recorded unless that spec writer had already written to its spec. It was tried with a model that does not exist, not with a real rate limit. Nothing sets `agent_failed` yet.
- **`failure` can outlast the problem.** A builder resumed in the first round records nothing, so it stays until the checks start, and a rerun reviewer clears it only with its verdict. Compare `failure.at` with `updated` in the activity file.

- **It shows the last recorded event.** If a person edits a spec in an editor, the status does not change until the next script or hook runs. Do not treat it as permission to do anything.
- **A script that is stopped part way leaves the last state**, so `checking` or `waiting_for_ci` can be out of date. Compare `updated` with the time now.
- **A fix round or the approver shows from its first tool call that names the task**, so for a moment after it starts the state is still the one before.
- **If opening the pull request fails**, the state is `needs_human` with the code `pull_request_failed` and a `pull_request` event whose result is `failed`. `reasons` can be empty: the error text is shown in the session only, as it can hold a token.
- **If the gate cannot run**, the state is `needs_human` with the code `gate_error`. Both are kept until the gate runs again, a pull request opens or a new commit is made.
- **Before the spec is written**, `title` and `risk` are null. A session that is closed while drafting or while asking leaves `drafting` or `needs_answers`; compare `state_since` with the time now. `needs_answers` does not hold the questions.
- **A merge by a person is recorded later.** The task stays `would_merge` or `needs_human` until `/swfactory:new`, a build start or `scripts/sync.py` asks GitHub. The `merge` event has the actor `person`, and its `time` is when it was recorded, not when it was merged; that is `merged_at`. It is recorded only if the pull request's head is the commit the gate decided on. A merge made without a pull request is not recorded, nor is one whose pull request changed after the review, for example with GitHub's "Update branch".
- **A `merge` event with the result `not merged`** leaves the state `would_merge`. Its `reasons` are fixed codes; the full text is shown in the session only.
- **`merge` events carry `risk` and `changed_lines`.** The lines are production code only, so a change to tests or docs shows 0.
- **`merged_at` is when GitHub says the pull request was merged**, on a `merge` event for a merge, by auto-merge or by a person, and in `run.json`. `time` is still when the event was written. It is left out if GitHub gave no merge time, and in records made before 0.7.0.
- **An `outcome` event** says how a merged change turned out: `fine`, `fix` or `reverted`, as a person typed with `/swfactory:outcome`. A later one replaces an earlier one.
- **The builder has one event, `fix_round_started`**, and none for the first round. `checks_started` names the commit it made.
- **`model` is the model the config asks for.** Claude Code does not tell a hook which model ran.
- **No check output, error text or reviewers' prose.** `reasons` can name files and field names. Read the verdict files for the findings.
- **They are not proof.** A script an agent writes could change them.
