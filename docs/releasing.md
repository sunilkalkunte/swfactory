# Releasing

An installed copy changes only when the version does, and the marketplace serves `plugin/` from `main`. So release soon after raising the version: until there is a tag, nothing stops `plugin/` changing under the same number.

1. In a pull request, raise `version` in `adapters/claude/plugin.json` (not in the marketplace file), add a `CHANGELOG.md` entry, run `python3 build.py` and merge.
2. Work from a fresh checkout of the merged `main`:

       git fetch origin main
       git worktree add ../release origin/main
       cd ../release

3. Tag it. The tag is annotated, so it publishes your git email address: check `git config user.email` first.

       claude plugin tag ./plugin --dry-run
       claude plugin tag ./plugin --push

4. Publish the release from that tag, with the changelog entry as its notes:

       gh release create swfactory--v<version> --verify-tag --title <version> --notes-file <file>

After this, CI fails a change to `plugin/` that does not raise the version.
