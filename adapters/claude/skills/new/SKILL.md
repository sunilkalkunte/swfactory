---
name: new
description: Write a spec for a new feature and stop for approval.
argument-hint: "<requirement>"
disable-model-invocation: true
---

Write a spec for this requirement:

$ARGUMENTS

1. Check that you are at the root of a git repository with at least one commit and a `factory.config.json`. If not, say what is missing and stop; without a `factory.config.json`, say to run `/swfactory:init`. If the requirement is empty, ask for it.
2. Run `git check-ignore -q .factory/`. If `.factory/` is not ignored, add it to `.git/info/exclude`.
   Then run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/sync.py"`, which records pull requests merged by hand since last time, and pass on what it says. Go on whatever it says.
3. The `spec_stage.py` commands below only update a display, so go on whatever they print or return.
   Choose a short slug, such as `task-board`, and run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/new_id.py" <slug>`. Use the id it prints, such as `001-task-board`; never work out the number yourself.
   Then run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/spec_stage.py" splits`. It lists earlier tasks whose requirement the spec writer proposed splitting. If it lists any, ask the person whether this requirement is one of the features from one of them, and whether to close that task. Only if they say yes, run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/spec_stage.py" close <that id>`.
4. Start the `swfactory:spec-writer` agent with the model that `factory.config.json` gives for `standard`. Pass it the requirement word for word, the id, the repository path and the spec path `.factory/<id>/spec.md`, all paths absolute.
5. If it replies QUESTIONS, run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/spec_stage.py" questions <id>`, then ask the person those questions, showing the recommended answers. Do not answer them yourself. Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/spec_stage.py" drafting <id>` and start the agent again with the same inputs plus the questions and answers. Repeat until it writes the spec.
6. If it replies SPLIT, run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/spec_stage.py" split <id>`, show the proposed features and stop.
7. Show the whole spec, then say: review or edit `.factory/<id>/spec.md`, then run `/swfactory:approve <id>`.

Stop there. Never change `status` yourself and never start building.
