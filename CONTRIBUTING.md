# Contributing

Open an issue before a large change, so that it can be agreed first. Report a security problem privately, as [SECURITY.md](SECURITY.md) says.

## Working on it

`plugin/` is generated from `core/` and `adapters/claude/`. Edit those, never `plugin/`.

    python3 build.py
    python3 -m unittest discover -s tests

The tests need `git`, `gh` and `gitleaks`, and run on Python 3.9 or later. CI also runs:

    ruff check .
    mypy plugin/scripts
    python3 build.py --check
    python3 build.py --check-version

## Pull requests

- One change to a pull request, with a test for what it changes.
- A change to what is installed needs a new version in `adapters/claude/plugin.json` and a line in [CHANGELOG.md](CHANGELOG.md); CI fails otherwise. [Releasing](docs/releasing.md) says how it goes out.
- The scripts use only the standard library.
- Say in the docs what has been tried and what has not.
- The repository is public: no private code, names, addresses or data, in files or in commits.
- The factory's GitHub actions are pinned by commit. A change to a pin in `.github/workflows/` needs the same change in `core/templates/factory-ci.yml`.

Contributions are under the [Apache-2.0](LICENSE) licence.
