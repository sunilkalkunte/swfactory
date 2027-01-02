#!/usr/bin/env python3
"""Give a new feature its id: the next number, then a short slug.

    new_id.py <slug>

The number is recorded as it is given out, so a second session cannot be given it while the first is still
writing its spec. A number that ends up unused is not given out again. Exit codes: 0, or 2 cannot go on.
"""
import re
import sys

from common import FactoryError, main_root, write_json
from status import record


def new_id(root, slug):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug):
        raise FactoryError(f"not a slug: {slug!r}; use lower case letters, digits and hyphens")
    factory = root / ".factory"
    factory.mkdir(exist_ok=True)
    with open(factory / ".lock", "a") as lock:
        try:
            import fcntl  # not on Windows
            fcntl.flock(lock, fcntl.LOCK_EX)
        except ImportError:
            pass
        last = factory / ".last-id"
        used = [int(found.group(1)) for found in (re.match(r"(\d+)-", p.name) for p in factory.iterdir()) if found]
        if last.is_file():
            used.append(int(last.read_text()))
        number = max(used, default=0) + 1
        last.write_text(f"{number}\n")
    feature = f"{number:03d}-{slug}"
    # Outside the lock above: record() takes the same one, and would wait for it for ever.
    try:
        (factory / feature).mkdir(exist_ok=True)
        write_json(factory / feature / "phase.json", {"state": "drafting"})
        record(root, feature, "draft_started", "session")
    except OSError as error:  # only the display depends on it; the id is given out either way
        print(f"swfactory could not update the status of {feature}: {type(error).__name__}", file=sys.stderr)
    return feature


def main(argv):
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        print(new_id(main_root("."), argv[0]))
    except (FactoryError, ValueError, OSError) as error:
        print(f"Cannot go on: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
