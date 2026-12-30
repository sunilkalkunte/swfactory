---
name: approve
description: Approve a spec so that it can be built.
argument-hint: "<id>"
disable-model-invocation: true
---

The person is approving the spec with id: $ARGUMENTS

1. Read `.factory/<id>/spec.md`. If no id was given or the file does not exist, list the ids under `.factory/` with their status and stop.
2. If `status` is already `approved`, say so and stop.
3. If "Open questions" holds anything other than `None`, show the questions and stop without approving.
4. Change `status: draft` to `status: approved`. Change nothing else.
5. Show the title, risk tier and acceptance criteria that were approved, then say to run `/swfactory:build <id>`.

Do not start building.
