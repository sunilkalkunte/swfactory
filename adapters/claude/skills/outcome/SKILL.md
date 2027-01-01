---
name: outcome
description: Record how a merged change turned out.
argument-hint: "<id> fine|fix|reverted"
disable-model-invocation: true
---

The person is recording how a merged change turned out: $ARGUMENTS

A hook has already recorded it, or stopped the command. `fine` means nothing needed doing, `fix` that a later change had to correct it, `reverted` that it was undone.

1. Read `.factory/<id>/run.json` and check that `outcome.result` is what was typed. If it is not, say it was not recorded and that the plugin's hooks may not be loaded. Never write the file yourself.
2. Say what was recorded, and that typing the command again replaces it.

Do nothing else.
