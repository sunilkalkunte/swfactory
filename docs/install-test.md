# Clean install test

Goes from the [quickstart](quickstart.md) to a merged feature on a fresh account, then removes the plugin. It finds what only works on the machine swfactory was built on.

Follow the quickstart as a newcomer would. Where you have to know something it does not say, write that down: it is a finding, even if you get past it. Do not fix anything during the test.

## Before you start

1. Make a new macOS user account (System Settings, Users & Groups) and log in to it.
2. Install or reach Claude Code, `git`, `python3`, `gitleaks` and `gh`. Homebrew tools installed by another account are usable once `/opt/homebrew/bin` is on your PATH. Sign in with `claude` and `gh auth login`.
3. The test repository is public, so that it can have a ruleset on a free plan. Set your git email to the noreply address GitHub shows under Settings, Emails:

       git config --global user.name "<name>"
       git config --global user.email "<noreply address>"

4. Make the repository, with sample code only:

       mkdir swfactory-trial && cd swfactory-trial
       git init -b main
       python3 -m venv .venv && .venv/bin/pip install pytest ruff
       printf '.venv/\n__pycache__/\n' > .gitignore
       printf 'pytest\nruff\n' > requirements-dev.txt
       mkdir app tests && touch app/__init__.py
       printf 'def greet(name):\n    return f"Hello, {name}"\n' > app/hello.py
       printf 'from app.hello import greet\n\n\ndef test_greet():\n    assert greet("Ada") == "Hello, Ada"\n' > tests/test_hello.py
       git add -A && git commit -m "Start"
       gh repo create swfactory-trial --public --source . --push

## The test

Tick each line, or write what happened instead.

| Do (quickstart section) | Expect | Result |
| --- | --- | --- |
| Install (1) | `claude plugin list` shows swfactory at the newest version in [CHANGELOG.md](../CHANGELOG.md) | |
| `/swfactory:init` (2), with pull requests on and auto-merge off | It proposes pytest and ruff, writes the four files and leaves the commit to you | |
| Commit the files and push `main` | The `checks` job passes on GitHub | |
| Add the ruleset (3) | It accepts `checks` | |
| `/swfactory:new "greet() with an empty name says Hello, stranger"` (4) | Questions if any, then a spec with numbered criteria | |
| `/swfactory:approve <id>` | It records the approval and shows what you approved | |
| `/swfactory:build <id>`, in auto or default mode | Reviews, a gate result and a pull request; the body does not hold the spec | |
| Read the diff, then merge the pull request on GitHub | CI passed on it | |
| `git pull`, then `/swfactory:new "a second small change"` and stop at the spec | It says the first task was recorded as merged | |
| In a folder without `factory.config.json`, ask Claude to run a shell command | swfactory blocks and prints nothing | |
| Remove the plugin (Removing), then open a new session in the repository and in the other folder | No `/swfactory:` commands and no hook messages | |

## Afterwards

Delete the repository (Settings, Delete this repository) and the macOS account. Record the date, the version, the macOS version and every finding. The test passes when a newcomer could have got through with the documents alone.
