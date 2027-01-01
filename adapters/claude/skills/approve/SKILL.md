---
name: approve
description: Approve a spec so that it can be built.
argument-hint: "<id>"
disable-model-invocation: true
---

The person is approving the spec with id: $ARGUMENTS

A hook has already recorded what they approved, unless the spec is missing or has open questions.

1. Read `.factory/<id>/spec.md`. If no id was given or the file does not exist, list the ids under `.factory/` with their status and stop.
2. If "Open questions" holds anything other than `None`, show the questions and stop without approving.
3. If `status` is `draft`, change it to `approved`. Change nothing else.
4. Check that `.factory/<id>/approval.json` exists. If it does not, say the approval was not recorded, that the build will refuse, and that the plugin's hooks may not be loaded. Never create the file yourself.
5. Show the title, risk tier and acceptance criteria that were approved, then say to run `/swfactory:build <id>`. If `factory.config.json` says `"auto_merge": true` and the risk is `low`, say that the build will merge it without asking again if everything passes (auto-merge is experimental). Editing the spec afterwards voids the approval.

Do not start building.
