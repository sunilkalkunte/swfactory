---
name: init
description: Set up this repository for swfactory.
disable-model-invocation: true
---

Set up the repository you are in for swfactory. You write no files yourself: `init.py` does, after the person has confirmed what goes in them. Never commit or push.

1. From the repository root, run:

       python3 "${CLAUDE_PLUGIN_ROOT}/scripts/init.py" detect

   If `python3` does not run or is older than 3.9, say that swfactory needs 3.9 or later and stop. Windows is not supported: say so and stop. If the command fails for another reason, show why and stop. If `already_present` lists `factory.config.json` or the CI file, say so and stop: setup is not repeated, and a person edits those files by hand. If `gitleaks` is missing, say that every build will fail until it is installed.
2. Show the proposed commands and ask the person to confirm or correct them, whether builds should open pull requests (recommend `pr_default`), the line limit (recommend `line_limit.suggested`, and give its basis; it cannot be above 400), and, if the repository runs as a web app, a preview command that starts it on 127.0.0.1 with `{port}` for the port number (for example `python -m app --port {port}`). It is what gives a test link after a build; leave it out if there is nothing to open. Ask too whether any command needs environment variables, such as a database address: the checks see only basic ones and those named here. Take names only, never values. If builds open pull requests, also ask whether to turn on auto-merge: recommend no, say that it is experimental, and say that with it on, a change whose spec says `risk: low` and that passes every check is merged into the default branch with nobody looking first. Ask which models the agents should use, recommending the defaults: `strong` (`opus`) for the builder, the security reviewer and the approver, and `standard` (`sonnet`) for the spec writer, the code reviewer and the UI reviewer. Each can be `opus`, `sonnet`, `haiku` or `fable`. Say that a stronger model uses more of their plan's allowance and a weaker one is likelier to miss things; give no figures. If no command was found, ask for one. Do not invent commands.
3. Try the confirmed commands as a build's checks will run them, with a Bash timeout of 600000 milliseconds:

       python3 "${CLAUDE_PLUGIN_ROOT}/scripts/init.py" try <<'ANSWERS'
       {"commands": {"test": "..."}, "env": []}
       ANSWERS

   Show any that fail, and ask whether to change it, keep it or name a variable it needs. Every correction must happen now: once the config exists, a hook stops agents from editing it.
4. Write the files, passing the answers on standard input:

       python3 "${CLAUDE_PLUGIN_ROOT}/scripts/init.py" write <<'ANSWERS'
       {"commands": {"test": "..."}, "pr": true, "max_changed_lines": 400, "preview": "python -m app --port {port}", "auto_merge": false, "env": [], "models": {"strong": "opus", "standard": "sonnet"}}
       ANSWERS

5. Report the files written and every warning. Always say that the ruleset on the default branch must require branches to be up to date before merging, and unless `ruleset.up_to_date` is `required`, warn: `not required` means it is off, `could not check` means it could not be confirmed. Then report `ruleset.state` and `ruleset.detail` from step 1:
   - `protected`: say so.
   - `not protected`: warn that nothing on GitHub stops a push to the branch, and that the hooks are only a safety net. Give the steps: repository Settings, Rules, Rulesets, New branch ruleset; target the default branch; turn on "Require a pull request before merging" and "Require status checks to pass", turn on "Require branches to be up to date before merging", and add the check named `checks`. The check can be picked after it has run once. Private repositories may need a paid GitHub plan.
   - `could not check`: say it was not checked and why. Do not call the branch unprotected.

   Never create or change a ruleset yourself.
6. Say what to do next: review the files, commit them (through a pull request if the branch is protected) and only then run `/swfactory:new "<requirement>"`, because a build reads the config from the commit. Teammates install the plugin once with `claude plugin install swfactory@swfactory --scope project`, after `claude plugin marketplace add sunilkalkunte/swfactory`.
