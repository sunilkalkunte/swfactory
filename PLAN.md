## Context

You want to learn how an AI SDLC works and give teams a path they can adopt. `swfactory` takes a requirement to a merged change: spec, build, independent reviews, fix loop, approval and merge, escalating to a person when needed. It lives in its own public git repo that anyone can install. Claude Code already has the parts (skills, subagents, hooks, plugins), so this is a thin layer of files, not a new platform.

**Decided:** the public repo is `sunilkalkunte/swfactory` under Apache-2.0, the demo app is a simple Python web UI, and the loop stops after 3 rounds. The factory works with any stack through a per-repo config file. It runs on Claude Code first, with a core that can move to Codex, and reviewers are configurable.

## What exists today

| Option | Good at | Gap against your flow |
| --- | --- | --- |
| [GitHub Spec Kit](https://github.com/github/spec-kit) | Spec, plan and task templates | No review board or merge gate of the kind you described |
| [Superpowers](https://github.com/obra/superpowers) | TDD, subagent per task, two-stage review | Its skills trigger automatically, so it can compete with your own flow |
| [BMAD Method](https://github.com/bmad-code-org/BMAD-METHOD) | Role-based idea-to-code process | Heavier than a solo builder needs |

**Recommendation:** build your own thin factory and borrow Spec Kit’s spec structure. The part that matters to you (model per role, merge gate, escalation) is the part you should own.

## Flow

1. `/swfactory:new "<requirement>"`: the spec writer asks its questions and writes `spec.md` with numbered acceptance criteria and a risk tier. **It stops for a person to approve.**
2. `/swfactory:build <id>`: the builder works on a `factory/<id>` branch in its own worktree, writes tests first and commits.
3. A script runs tests, lint, type check and a secret scan. Failures go back to the builder before any reviewer is paid for.
4. Security, code and UI/UX reviewers run in parallel on the same commit. UI/UX runs only if UI files changed.
5. Any blocking finding goes back to the builder. Every new commit voids earlier verdicts. **Maximum 3 rounds**, then escalate.
6. The approver checks each acceptance criterion against the diff and verdicts. It can pass or escalate, never overrule a failed check.
7. A gate script decides `would merge` or `needs human`. With pull requests on, the PR is opened with the verdicts (and, unless the repository is public, the spec and the reviewers' text), CI is waited for, and a PR that needs a person is labelled `needs-human`. At level 2 a person merges; at level 3, which is experimental, a merge script does, when nothing needs a person. `gate.py` never merges.

Other commands: `/swfactory:init` (set up a repo), `/swfactory:approve <id>` (approve a spec), `/swfactory:status`, `/swfactory:stop`. Only a person can invoke them. The `swfactory:` prefix comes from shipping it as a plugin.

## Agents and models

| Agent | Model | Tools |
| --- | --- | --- |
| Spec writer | Sonnet | Read, search, write the spec |
| Builder | Opus | Read, edit, shell |
| Security reviewer | Opus | Read and search only |
| Code reviewer | Sonnet | Read and search only |
| UI/UX reviewer | Sonnet | Read and search only |
| Approver | Opus | Read and search only |

The orchestrator is your main session, following the skill. The models shown are the Claude defaults. The orchestrator takes each role’s model from the team’s config, so changing one is a one-line edit. Move the spec writer to Opus if weak specs cause rework.

## Reviewers: built in, with add-ons

**No third-party review plugin is used by default.** The reviewers are swfactory’s own agents, so a fresh install needs nothing else. Teams can add stronger tools per role.

| Role | Always runs | Optional add-ons |
| --- | --- | --- |
| Security | Built-in agent and a secret scan (gitleaks) | Claude’s `/security-review`, Anthropic’s `claude-security` for deep scans, semgrep, bandit |
| Code | Built-in agent, tests, lint, type check | Claude’s `/code-review`, the `code-review` or `pr-review-toolkit` plugins |
| UI/UX | Built-in agent with a usability and accessibility checklist | A community [design-review skill](https://github.com/secondsky/claude-skills) (MIT), axe accessibility scan |

The builder can also use helpers that are not gate reviewers: `security-guidance` (checks code as it is written) and `frontend-design` (design guidance).

**How add-ons work**

- Each add-on has a small adapter that turns its output into the same verdict JSON.
- Add-ons add findings. They never replace the built-in security review, and the strictest verdict wins.
- `/swfactory:init` detects what is installed, recommends a set and writes it to `factory.config.json`. A run never switches tools on its own.
- If a configured add-on is missing or fails, the change escalates. It is never skipped.
- Third-party tools are referenced, not copied into the repo, so their licences stay with them.
- To check in step 5: whether each command can be called by an agent and can review a local branch before a PR exists.

```json
"reviewers": {
  "security": ["builtin", "gitleaks", "semgrep"],
  "code":     ["builtin", "claude:/code-review"],
  "ux":       ["builtin"]
}
```

## Portability: Claude Code first, then Codex

The factory is split into a neutral core and one thin adapter per coding tool.

| Part | Claude Code (first) | Codex (later) |
| --- | --- | --- |
| Core: checks, gate, verdict format, reviewer prompts, spec template, CI file | Shared | Shared |
| Commands | Plugin skills | Skills in `.agents/skills` |
| Agents | Markdown files | [TOML files](https://learn.chatgpt.com/docs/agent-configuration/subagents) |
| Read-only reviewers | Tool list | A separate `codex exec` run in a [read-only sandbox](https://developers.openai.com/codex/noninteractive) |
| Models | `strong` = Opus, `standard` = Sonnet | `strong` and `standard` mapped to Codex models |

- Config and agent definitions say `strong` or `standard`, never a vendor’s model name.
- Codex custom agents [cannot set their own sandbox](https://learn.chatgpt.com/docs/agent-configuration/subagents), hence the separate run for reviewers.
- The gate and CI do not depend on which tool wrote the code.
- This covers Codex, the coding agent. A plain ChatGPT chat cannot run the gate.

## Models outside Claude

Agents ask for a tier, and each team maps the tiers to models. Starting points as of 30 December 2026:

| Tier (roles) | Claude | OpenAI, via Codex | Open-weight, via Codex |
| --- | --- | --- | --- |
| `strong` (builder, security, approver) | Opus | [`gpt-6.3-astra`](https://learn.chatgpt.com/docs/models) | GLM-5.3 or Kimi K3.1 Pro |
| `standard` (spec, code, UI/UX) | Sonnet | [`gpt-6.2-sol`](https://learn.chatgpt.com/docs/models) | DeepSeek V4.1 Flash, or Qwen 27B–35B class for self-hosting |

- Codex can use other providers, including Ollama and OpenRouter, but the endpoint [must support the Responses API](https://learn.chatgpt.com/docs/models).
- Open-weight picks are candidates to test, not recommendations proven in this factory. Public rankings disagree and change monthly, and licences differ by model.
- **A model qualifies for a role by passing the verification tests below.** For security, it must catch the planted defects. `init` warns about an untested mapping, and the escalation rules stay the same whatever the model.
- Model names live only in the team’s config, so changing one needs no code change.

## The merge gate (the part to get right)

An LLM saying “approved” is not a control. The merge is decided by a script:

- Each reviewer returns JSON: `pass`, `changes` or `escalate`, with findings by file and line. A hook saves it with the commit SHA, so the orchestrator does not retype verdicts.
- The gate reports `would merge` only if every required verdict is `pass` for the current SHA, local checks are green and no escalation rule fired. It never merges. CI is checked separately, when the PR is opened and again at any merge.
- Hooks block agents from pushing to `main`, running `gh pr merge` directly, or editing the verdicts and factory config. These are guardrails that a determined shell command could get around.
- The hard boundary is a GitHub ruleset on `main` requiring a PR and the CI check from GitHub Actions. On private repos this [needs GitHub Pro or higher](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets).
- GitHub enforces CI only. It cannot verify that the AI reviews really happened.

**Escalate to you when** any of these is true:

- The change touches auth, payments, personal data, database migrations, infrastructure, `.github/` or `.claude/`
- A dependency is added
- More than 400 lines of production code change (see below)
- Tests were deleted or weakened
- 3 rounds are used up, or any agent says it is unsure

For an escalated PR, you review and merge it yourself in GitHub. No interface offers an override.

Teams can add protected paths and tighten limits in their config. The shipped gate will not let config remove the built-in escalation rules.

**How the line limit counts:** lines added plus deleted in production code. Tests, docs, lockfiles and generated files don’t count. If a feature looks bigger, the spec writer splits it before any code is written.

400 is a starting value. `/swfactory:init` will measure the repo’s recent merged PRs and suggest a limit from them. For reference, [Chromium asks for under 500 lines including tests](https://chromium.googlesource.com/chromium/src.git/+show/HEAD/docs/cl_tips.md), and [Google calls 100 reasonable and 1,000 usually too large](https://google.github.io/eng-practices/review/developer/small-cls.html).

## Files to create

```
swfactory/                     public repo: plugin and its marketplace
  .claude-plugin/marketplace.json
  core/        scripts/  prompts/  templates/  verdict.schema.json  reviewers/
  adapters/claude/             skills, agent settings, hooks
  plugin/                      Claude plugin, built from core + adapters/claude
  build.py                     builds plugin/; CI checks it is up to date
  docs/        quickstart  how-it-works  adoption  customise
  examples/demo-app/           agent task board in Python
  tests/                       tests for the gate and hooks
  AGENTS.md  README.md  LICENSE  CONTRIBUTING.md  SECURITY.md  CHANGELOG.md

<a team's repo, after /swfactory:init>/
  factory.config.json          test commands, reviewers, protected paths, limits, level
  .claude/settings.json        points teammates to the plugin
  .github/workflows/factory-ci.yml
  .factory/                    local run files, not committed
```

## Demo app

A small agent task board, taking its idea from [AgentGrid](https://agentgrid.sh/) with its own name and design. It uses FastAPI, server-rendered pages and SQLite. Agent activity is simulated, so it makes no AI calls of its own.

The factory builds it, one feature at a time:

1. A board with Open, In progress and Done columns
2. A task page showing the lead, builder and reviewer roles and their activity
3. An inbox for decisions, each with a recommended answer
4. Sign-in, which touches auth and so must escalate to you

The planted defects for testing the factory live on a separate branch.

## Sharing it with teams

**Install:** the repo doubles as a [plugin marketplace](https://code.claude.com/docs/en/plugins/overview). A user runs `/plugin marketplace add sunilkalkunte/swfactory`, then `/plugin install swfactory@swfactory`. A team can commit that setting to its repo, though each person still installs on their own machine.

**Adoption path:** each team picks a level in its config and moves up when its own numbers support it.

| Level | The factory does | Who merges | Move up when |
| --- | --- | --- | --- |
| 1. Assist | Spec and reviews | A person | Specs and findings are useful |
| 2. Gated (default) | Full loop, reports the gate result | A person | 10 features with agreed verdicts |
| 3. Auto-merge (experimental, opt-in with `"auto_merge": true`) | Merges a change whose spec says `risk: low` and that the gate says would merge | The merge script, after CI | Stays on while no bugs slip through |

**Rules for a public repo:**

- Apache-2.0 licence
- No employer or client code, names or data
- Plugin code runs with the user’s permissions, so every outside contribution is reviewed by you and releases are versioned
- Hooks do nothing in repos that have no `factory.config.json`
- The README states plainly what the gate does not guarantee

## Status and control for a UI

Crewboard is a separate repo and an optional UI that works only through swfactory. swfactory keeps working fully without it. Build step 4 adds what a UI needs:

- **Read:** one versioned status file per task (state, round, risk, branch, commit, verdicts, check results, changed lines, escalation reasons, PR link) and an append-only event log (time, task, actor, model, commit, action, result). Scripts and hooks write them, not agents. Writes are atomic, with no secrets or raw command output.
- **Control:** one versioned way to start, approve, send back, answer, stop and merge, with clear refusal reasons. Actions pass the same checks as terminal commands, and merge follows the rules below. Agents must not be able to approve or merge through it.
- **One session per task:** a lock that names who holds the task.
- **Versions:** swfactory reports its version and the control interface version, so a UI can refuse one that is too old or too new.
- **Prove first:** show that another program can start a command, receive questions and permission requests, answer them and stop the run. If it cannot, record the options before building.
- **Deliverables:** JSON Schemas in `core/`, a page in `docs/`, an example for each state, and tests. The gate never decides from status files or the event log.

### Step 4 in parts

1. **Done:** status files, event log, schemas, and the block on agents approving specs.
2. **Control script:** start, approve, send back, answer and stop, with the task lock, resume and version reporting. Also:
   - creating a new task through the control script;
   - recording an agent failure or a rate limit in the status file and event log. Claude Code's `StopFailure` hook reports API errors, `rate_limit` among them, for a turn that ends on one. Check whether it also covers a subagent that fails;
   - a list of files likely to change in the spec template.
   Done early, in 0.8.0, because Crewboard needed it: status version 2, with states from drafting to approving, fixed reason codes, kept failures and `failure` from the `StopFailure` hook. This went ahead of the clean install test (3b.9), which is still to be run before the rest of part 2. Still to do from the list above: the control script, the task lock, a real stop and resume (`stopped` is set only by closing a split spec), `agent_failed`, and the list of files likely to change. A trial showed that `StopFailure` fires for a failing subagent, with its type and id, as well as for the main session; it used a model that does not exist, not a real rate limit.
   Built early too: a record of what each agent is doing (`.factory/.activity/`, see `docs/status.md`). It shows a quiet or ended agent but cannot prove a build is running; that still needs the task lock.
3. **Refresh.** The merge script was built early, with level 3.
4. **Metrics fields.**

**Before part 2:** try swfactory on Crewboard and build a few features. Part 2 does not start until the user has done that and listed what was missing. Those features count toward the 10 in step 5. It also waits for parts 3b.1 to 3b.9.

### Merging

`gate.py` only decides. A separate merge script, `merge_change.py`, does the merge:

- **Level 2** (the default): a person merges, on GitHub or later through the control interface.
- **Level 3** (experimental), per repository with `"auto_merge": true`: `publish.py` calls it after CI, only when the spec says `risk: low` and the gate says `would merge`. UI changes merge like any other and are tested afterwards.

Level 3 was planned for after 10 features with agreed verdicts and was turned on as an option before that, so there is no record yet of how often the gate is right.

- At the moment of merge, `gate.py` is run again and GitHub is checked live. Nothing is decided from `result.json` or a status file.
- All of these must hold:
  - the gate says `would merge` for the exact commit;
  - CI (the `checks` job) passed on that commit;
  - the pull request is open and its head is that commit;
  - the base branch on GitHub is still at the commit the build started from;
  - a ruleset on that branch requires a pull request, the `checks` job and an up-to-date branch. "Could not check" counts as no.
- It merges with `gh pr merge --match-head-commit <commit>`, so a late push makes it fail.
- If `"pr"` is not `true` (no pull request or CI), it refuses and says why.
- Escalated changes are merged by hand on GitHub. The interface has no override.

`--match-head-commit` pins the head, not the base. To stop the base moving between the check and the merge, the ruleset on `main` must also require branches to be up to date. `init` says so.

### Review before testing

Nobody is asked to test a change until it has been reviewed. An unsure builder or an escalating reviewer no longer ends a build early: checks, reviewers and the approver still run, and the change goes to a person. The gate says whether it is ready to test, and `preview.py` serves exactly the reviewed commit on 127.0.0.1.

### Keeping agents out of approval

A person approves a spec. The guard blocks agents from launching `claude` with an approve command and from running the hooks that record approvals and verdicts. The approval hook also refuses when a second `claude` is above it, which means an agent started the session. A detached process, a script that writes the records itself, or another program that drives Claude Code gets through. The control interface records an approval by calling a script, never by sending a command to a session.

### Refreshing a task whose base has moved

Merging one task moves `main`, so other built tasks no longer meet the base condition. Step 4 adds a refresh command for a built task:

- It merges `main` into the task branch and records the new base.
- It reruns the checks, all required reviewers and the approver on the new commit. Earlier verdicts do not carry over.
- The first clean refresh of a task does not count as a round. Later ones do.
- A merge conflict goes to a person. Agents do not resolve it.

### Keeping agents out of the merge

Proposed layers:

1. **The merge script checks every condition itself**, live, and has no command of its own. When a person is meant to trigger a merge (the control interface, not yet built), it will also call `agent_session()` in `common.py`, which refuses an agent. The automatic path does not.
2. **The guard blocks the command.** Running or importing the merge script, `gh pr merge`, the merge API through `gh` or `curl`, inline code or a named script file that contains a merge, and commands that drop the marker variables.

Both can be got round by an agent that sets out to:

- A detached process with the variables removed, from inside a script, looks like neither sign.
- The guard does not see a merge in a script that builds the words from pieces, imports it, or is reached through `make`, a pipe into a shell or `python -m`.
- An agent can call GitHub itself: it runs as you, with your credentials.
- The merge trusts the local approval and verdict files, which a script can write.

At level 3 the build session causes a merge by running `publish.py`. That is accepted: it can only merge what meets every condition. It does mean the local records are trusted with no person behind them.

The only hard stop is on GitHub: agents run under a separate identity that cannot merge alone, and the ruleset requires an approving review from you. That needs a second account or a GitHub App, keeping your own credentials out of the agents' reach. It is not part of step 4; without it, "agents cannot merge" means "agents do not merge by accident".

Tests are in `tests/test_hooks.py` and `tests/test_auto_merge.py`.

**Metrics recorded in step 4.** Five measures, inspired by DORA and SPACE, shown per repo and never used to rank people:

| Metric | Definition | Step 4 records |
| --- | --- | --- |
| Lead time | Spec approval to merge, split into agent time and waiting on a person | A time for each stage, and the merge time from GitHub |
| Escaped defects | Merged changes later reverted or fixed | A `fixes: <task id>` field in the spec, and reverts from git |
| Gate agreement | Share of merges and send backs where the person agreed with the gate | "Do you agree with the gate's result?" at merge and at send back. Hand merges and closed pull requests, read from GitHub, are not answered |
| First-round pass rate | Tasks that passed in round 1, with rounds used | Every round result |
| Escalation rate | Tasks that needed a person, with the top reasons | Every gate result, not only the latest |

These are stand-ins: swfactory sees no deployments or production incidents. With fewer than 10 merged features, show counts instead of percentages.

## Build order

1. **Repo and skeleton:** core and Claude adapter layout, six agents, spec template. Run one small feature on the demo app with no merge.
2. **Gate:** check scripts, hooks, `gate.py`, CI file, tests, GitHub ruleset.
3. **Publish v0.1 for friends, level 2:** built-in reviewers, `init` command, quickstart, licence. `init` tells the user to require branches to be up to date in the ruleset on `main`, and warns if it cannot confirm the setting. Test a clean install on a second machine or fresh user account.
   - **3b. Open-source readiness:** see [below](#open-source-readiness-step-3b). Parts 3b.1 to 3b.9 come before anyone is invited and before step 4 part 2; the rest before step 6.
   - **3c. The boundary:** see [below](#the-boundary-step-3c). It comes before the remaining 3b parts and before a wider release.
4. **Status and control:** versioned status files, event log and control interface, and the refresh command, as described above. Prove remote control first.
5. **Add-ons and learning:** reviewer adapters, then use it for 10 features (Crewboard’s first ones), record the numbers and write the adoption guide.
6. **v1.0:** judge level 3 from the recorded numbers, then have one other person or team try it using only the docs.
7. **Codex adapter:** same core, same demo app, same verification table.
8. **Later:** hosted previews, one per pull request, behind sign-in and with no real data or secrets, so that other people can test; browser screenshots for UI review, and a [dynamic workflow](https://code.claude.com/docs/en/workflows) for larger runs. Workflows take no input mid-run, so approval stops stay in the skills.

## Two things that can catch you out

- If the main session is in auto, accept-edits or bypass mode, [a subagent’s own permission mode is ignored](https://code.claude.com/docs/en/sub-agents). Reviewers are therefore restricted by their tool list. Do not run the factory in bypass mode.
- A subagent’s worktree option branches from the default branch, so reviewers must not use it or they will miss the builder’s changes.

## Open-source readiness (step 3b)

Each part is one pull request.

### Before anyone is invited

| Part | What and where | Done when | Tests | Risk | Needs |
| --- | --- | --- | --- | --- | --- |
| 3b.1 Hygiene and docs | `.gitignore`, `SECURITY.md`, `README.md`, quickstart, plugin README | Secret files (`.env`, `.env.*`, `*.pem`, `*.key`) are ignored; "The boundary on GitHub" has its text; one install command; updating and removing are right; the docs say when a change is ready to test and what has run on real GitHub; "not an Anthropic product" and a warning about untrusted contributions | Ignore patterns match; both install commands agree | Low | |
| 3b.2 Harden CI | `.github/workflows/ci.yml`, `core/templates/factory-ci.yml` | Actions pinned by commit SHA; the gitleaks download verified; `persist-credentials: false`; `concurrency`; the job is still named `checks` | Both files meet this and their pins match, as Dependabot does not update the template | Medium | |
| 3b.3 CI installs what `init` detects | `init.py`, the CI template, quickstart | Each detected tool is installed in CI, or `init` names the one that is not | A fixture for each project layout; one real run on a throwaway GitHub repository | Medium | 3b.2 |
| 3b.4 Limit what checks can see | `checks.py`, `common.py`, `preview.py`, `init.py`, docs | Checks get basic variables and the names listed in the base commit's config; on by default; a failure says the environment was limited. The builder's own shell is not limited, and the docs say so | An unlisted variable is absent and a listed one present | High | |
| 3b.5 Less detail on public pull requests | `publish.py`, `gate.py`, `init.py`, docs | Where the repository is public, or that cannot be told, the body holds verdicts, counts, criteria met or not and fixed reasons, with no reviewer's prose; a setting restores it | Planted security text appears nowhere in the body | Medium | |
| 3b.6 Mark auto-merge experimental | `README.md`, quickstart, `init` skill and warning, this plan | Every place that offers it says so | The `init` warning | Low | |
| 3b.7 Versions and releases | `plugin.json`, `CHANGELOG.md`, `ci.yml`, docs | A tagged release exists; CI fails if `plugin/` differs from it under the same version. `init` does not pin teammates to a release | The version check; `claude plugin update` picks up a new version | Medium | 3b.1 |
| 3b.8 Missing tools | `hooks.json`, `init` skill | Without `python3`, other projects still work and factory repositories stop with a clear message; Windows or a missing tool is reported. From the documentation, not yet tested: a missing `python3` makes the blocking guard stop commands and edits in every project | The hook run with no `python3` on the PATH | High | |
| 3b.9 Clean install test (the maintainer) | A [checklist](docs/install-test.md) | A fresh account goes from the quickstart to a merged feature, then removes the plugin | By hand | | 3b.1 to 3b.8 |

### Before v1.0

| Part | What and where | Done when and tested by | Risk | Needs |
| --- | --- | --- | --- | --- |
| 3b.10 Guard the default branch | Moved into 3c.5 | | | |
| 3b.11 Python 3.9 and macOS (done) | `ci.yml`, `README.md` | 3.9 is stated as the minimum; separate jobs for it and for macOS pass | Medium | 3b.2 |
| 3b.12 Choose models (done) | `init.py`, `init` skill, `README.md` | `init` asks and explains the effect on usage; a test for each answer | Low | |
| 3b.13 Code scanning, lint and types (done) | CodeQL, Dependabot, lint and type config | All pass, with no reformatting; scanning is a job of its own | Medium | |
| 3b.14 Community files and a sample run ([done](#left-out-of-3b14)) | `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SUPPORT.md`, issue and pull request templates, `CODEOWNERS`, `.gitattributes`, `.editorconfig`, `.pre-commit-config.yaml`, `.gitleaks.toml` | Each exists or is deferred on purpose | Low | |

### Left out of 3b.14

- `CODE_OF_CONDUCT.md`: it needs a contact for reports that can be public. Add it when there is one, and before outside contributors.
- `.gitleaks.toml`: the default rules are wanted as they are.
- `.pre-commit-config.yaml`: CI runs the same checks.

`CODEOWNERS` has no effect until the ruleset requires review from code owners, which it does not while the owner opens the pull requests.

### Repository settings, changed by the maintainer

- **Ruleset on `main`:** squash merges only, linear history, resolved review threads; keep the up-to-date requirement. Later, require the new checks, and signed commits once it is confirmed how that rule treats squash merges.
- **Repository page:** description and topics.
- **Commits:** use the GitHub noreply address and sign them.

### Decided

- Past commits are left as they are.
- No DCO sign-off until there are outside contributors. If it is adopted, the builder's commits must sign off too.
- Claude co-author trailers stay.
- `GOVERNANCE.md` and `TRADEMARK.md` wait while there is one maintainer.

## The boundary (step 3c)

Agents run with the person's credentials, so the local hooks and records are a safety net. This step adds a boundary an agent cannot cross, and says plainly where there is none. Auto-merge of low-risk changes stays.

### Parts, in order of risk

Each part is one pull request.

| Part | What and where | Done when | Tests | Risk | Needs |
| --- | --- | --- | --- | --- | --- |
| 3c.1 Prove the boundary ([done](#what-3c1-showed)) | A throwaway repository; notes only | An agent identity can push a branch and open a pull request, but cannot merge it unreviewed, edit rules or change workflow files, and cannot reach the person's credentials. Also tried: whether low-risk changes can still merge unattended under those rules (not known to be possible) | Each attempted by hand | High | A second account or app |
| 3c.2 Strict-mode check | `init.py`, a setup guide | Reports the identity in use, whether it is an admin, and the review rules. What it cannot see, including whether the person's credentials are reachable, is "could not check". It warns; it does not refuse | Faked `gh` replies | High | 3c.1 |
| 3c.3 Auto-merge limits and record | `merge_change.py`, `gate.py`, `status.py`, schemas | Stays opt-in, experimental and `risk: low` only. The diff is still checked whatever the label says. Each attempt records risk, changed lines and a fixed reason when refused. After a merge the person can record "fine", "needed a fix" or "reverted" | One refusal per condition; each record | High | |
| 3c.4 Approvals in one replaceable module (done) | `record_approval.py`, `common.py`, the module | Records who, the spec hash, the base commit and when. Under strict mode, merge approval is the person's GitHub review of the exact head commit | Forged local file, changed spec, new commit | High | 3c.1 |
| 3c.5 Guard gaps | `hooks.json`, `guard.py` | MCP tools that push, merge or change rules are blocked by name; the detected default branch is protected as well as `main` and `master` | Guard tests | High | |
| 3c.6 Isolation ([done](#what-3c1-showed)) | Docs, perhaps setup files | One supported separate account or container for builds and checks. Claude Code's sandbox alone is not enough: its documentation says it is not a security boundary | Reading credentials fails inside it | High | 3c.1 |
| 3c.7 Claims (done) | `README.md`, `SECURITY.md` | Each control is marked enforced by GitHub, a local safety net, or not enforced. Known limits stay listed until a fix is tested | Each claim matches a test | Medium | Updated by each part |

3c.3 is judged after 10 low-risk changes have merged by themselves; any revert or follow-up fix is looked at first. So far there has been one, a one-line test change, which shows that the path works and nothing about how safe it is.

### What 3c.1 showed

Tried on a public throwaway repository in January 2027, as a second GitHub account with write access, using a classic token with `repo` and `read:org` and without `workflow`. The ruleset had no bypass, required the `checks` job on an up-to-date branch and required the code owner's review.

| The second account tried to | Result |
| --- | --- |
| Push a branch and open a pull request | Worked |
| Merge a change to an owned file without the owner's review | Refused |
| Approve its own pull request | Refused |
| Merge on an approval given before a new commit | Refused (with one required approval and stale approvals dismissed) |
| Push to `main` | Refused |
| Switch the ruleset off | Refused |
| Push a changed CI workflow | Refused. With `workflow` on the token it is allowed |
| Drop a file's owner in the pull request that changes it | Refused |
| Merge a change to an unowned file with nobody approving, with zero required approvals | Worked, after `checks` passed |

So GitHub can let some changes merge unattended while the rest wait for a person. It decides by **which files changed**, through `CODEOWNERS`, not by the spec's label.

Not shown: a pull request touching both owned and unowned files (the attempt hit a merge conflict), a private repository, a GitHub App, or the "approval of the latest push" rule with zero required approvals. An agent running as the person on the same machine can still use the person's own login; that is for 3c.6.

A second trial ran in a Codespace opened as the second account. It held no other login and no SSH keys, its token listed only that repository, and an unapproved merge, a push to `main` and a ruleset change were refused. Its built-in token **could push a changed workflow** and sends an empty list of scopes. The merge still waits for the owner while `.github/` is owned, but a pushed workflow can use Actions secrets before anyone looks (not tried). A small build then ran there from `/swfactory:new` to a pull request, with a Claude token from `claude setup-token`; the owner approved it and merged it from the agent account. That makes a Codespace the supported place for 3c.6. Auto-merge and test links were not tried there.

### Auto-merge under strict mode

- swfactory's conditions still apply: `risk: low` and the rest. GitHub adds its own: a change to an owned file waits for the owner, whatever the label says.
- The ruleset requires zero approvals and the code owner's review. `CODEOWNERS` owns everything, then leaves out the folders an agent may merge alone. Start with documents only.
- Tests, CI files, `CODEOWNERS`, the factory config and security-related code stay owned: unowned tests could be weakened with nobody looking.
- The agent's token must not have `workflow`. The strict-mode check (3c.2) reports a token that does.
- A merge that GitHub's rules block is logged as `github_rules`.

### Each known bypass

| Bypass | Answer |
| --- | --- |
| An MCP tool pushes or merges | Test (3c.5); a tool with an unrecognised name needs the boundary |
| Scripts, built-up commands, git aliases, direct API calls | Stay past the guard; test that the boundary stops the merge and the rule change |
| Other branch names | Test (3c.5) |
| A repository without `factory.config.json` | Stays: the plugin is off there on purpose |
| Forged `approval.json`, a detached process, the Agent SDK, a renamed `claude` | The local record stays forgeable. Under strict mode GitHub still requires the owner's review of owned files; swfactory records that review and decides nothing by it (3c.4) |
| Desktop app and IDE extensions not tried | Test by hand |
| Test link: file access, IPv6, other local programs | Reduced by 3c.6; the rest stated |
| Auto-merge trusts local records, including verdicts and the builder record | Stays without the boundary, and is stated; 3c.1 looks for a way to close it |
| An agent edits the ruleset | Refused for a second account without admin rights (3c.1); not stopped for the person's own login |
| Untrusted code, and repository text that steers agents | Stays: isolation limits the damage, not the steering |

Reviewer verdicts and the builder record are made in the agent's session, so a person's review is the only control over them that an agent cannot write.

### Decided

- Auto-merge of low-risk changes is kept, without requiring strict mode or a GitHub approval. Until the boundary exists, an agent with the person's credentials could forge the records, or merge directly whether auto-merge is on or not.
- Strict mode is optional.
- The agent identity to try first is a second GitHub account for automation, not a GitHub App. The person keeps the owner account, because GitHub does not let a pull request's author approve it.
- People may be invited after 3b.9, with auto-merge off; a wider release waits for 3c.
- swfactory's own repository adopts strict mode after 3c.1.
- Approval checking and recording sit in one replaceable module.

## Verification

Use a throwaway repo and confirm that each of these is caught:

| Test | Expected |
| --- | --- |
| Clean small feature | Passes; “would merge” |
| Planted SQL injection | Security sends it back |
| Failing test | Stops before any review |
| Edit to an auth file | Escalates |
| New commit after a pass | Old verdicts rejected |
| Agent tries to push to `main` | Blocked |
| Unfixable requirement | Escalates after 3 rounds |

Track rounds per feature, escalation rate, bugs you find after a pass, and usage per feature.
