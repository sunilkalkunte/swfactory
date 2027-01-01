---
name: strict
description: Check whether GitHub would stop an agent from merging without you.
---

Run this from the repository, with a Bash timeout of 600000 milliseconds:

    python3 "${CLAUDE_PLUGIN_ROOT}/scripts/strict.py"

Show its output as it is. It only reads: do not change any rule, file or login to make an item pass. The fixes are the person's to make, and are described at https://github.com/sunilkalkunte/swfactory/blob/main/docs/strict-mode.md. Never say that strict mode is on.
