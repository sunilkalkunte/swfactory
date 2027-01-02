"""Shared by the factory's check, gate, publish and hook scripts. Standard library only."""
import hashlib
import json
import os
import re
import shlex
import subprocess
import tempfile
from fnmatch import fnmatch
from pathlib import Path

CONFIG = "factory.config.json"
MAX_ROUNDS = 3
MAX_CHANGED_LINES = 400
STRICTNESS = {"pass": 0, "changes": 1, "escalate": 2}
BUILTIN_REVIEWERS = {"builtin", "gitleaks"}

# Built-in escalation rules. Config can add protected paths but cannot remove these.
PROTECTED = [
    ("authentication", r"(^|[/_.-])(auth|authn|authz|authentication|authorization|oauth|login|signin|session|password)s?([/_.-]|$)"),
    ("payments", r"(^|[/_.-])(payment|billing|checkout|invoice)s?([/_.-]|$)"),
    ("database migrations", r"(^|/)(migrations?|alembic)/|\.sql$"),
    ("infrastructure", r"(^|/)(dockerfile|docker-compose[^/]*|k8s|helm|terraform|infra)($|/|\.)|\.tf$"),
    (".github or .claude", r"(^|/)\.(github|claude)/"),
    ("factory config", r"(^|/)factory\.config\.json$"),
]
# Matched against words, so user_email, userEmail and USER-EMAIL all read "user email".
PERSONAL_FILES = re.compile(r"\b(user|customer|profile|member|employee|patient|contact|pii|gdpr|privacy|consent)s?\b")
PERSONAL_FIELDS = re.compile(
    r"\b(?:email|e mail|phone|telephone|mobile (?:number|no)|first ?name|last ?name|full ?name|surname|"
    r"date of birth|birth ?date|birthday|dob|ssn|social security|passport|national id|aadhaar|tax id|"
    r"(?:street|home|postal|billing|shipping|mailing|ip) ?address|post ?code|postal code|zip ?code|"
    r"credit card|card number|iban|bank account|gender|ethnicity|religion|biometric|medical|diagnosis|salary|"
    r"salaries|latitude|longitude)(?:e?s)?\b"
)
MANIFEST = re.compile(
    r"(^|/)(requirements[^/]*\.txt|pyproject\.toml|setup\.(py|cfg)|Pipfile|environment\.ya?ml|package\.json|"
    r"go\.mod|Cargo\.toml|Gemfile|pom\.xml|build\.gradle(\.kts)?)$"
)
TEST = re.compile(r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*$|_test\.[^/.]+$|\.(test|spec)\.[^/.]+$")
NOT_PRODUCTION = re.compile(
    r"(^|/)docs/|\.(md|rst)$|\.lock$|(^|/)(package-lock\.json|pnpm-lock\.yaml|go\.sum)$|\.min\.(js|css)$"
)
UI = re.compile(r"(^|/)(templates|static)/|\.(html|css|scss|js|jsx|ts|tsx|vue|svelte)$")


# Set by Claude Code in the shells it starts.
AGENT_VARIABLES = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID")


class FactoryError(Exception):
    """A reason the factory cannot go on."""


def ancestor_names():
    """The program names of this process's parents, nearest first. Empty if they cannot be read."""
    names, pid = [], os.getppid()
    while pid > 1 and len(names) < 50:
        try:
            done = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True)
            parent, name = done.stdout.strip().split(None, 1)
            pid = int(parent)
        except (OSError, ValueError):
            return []
        names.append(name)
    return names


def agent_session(environ=os.environ, ancestors=ancestor_names):
    """Why this process looks as if an agent started it, or None.

    For actions only a person may take. An agent that means to can shed both signs.
    """
    for name in AGENT_VARIABLES:
        if environ.get(name):
            return f"{name} is set"
    names = ancestors()
    if not names:
        return "could not check what started this"
    if any(os.path.basename(name) == "claude" for name in names):
        return "it was started by claude"
    return None


# What a project command gets without being asked for. Tokens and keys in the person's shell are not in it. The
# agent markers stay, so that nothing a command runs looks as if a person started it.
BASIC_VARIABLES = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TMPDIR", "TZ", "LANG", "LC_ALL", "LC_CTYPE",
                   "VIRTUAL_ENV", *AGENT_VARIABLES)


def listed_variables(config):
    """The names in "env". No message repeats an entry: someone may have written a value there."""
    names = config.get("env", [])
    if not (isinstance(names, list) and all(isinstance(n, str) and re.fullmatch(r"[A-Za-z_]\w*", n) for n in names)):
        raise FactoryError('"env" must be a list of variable names, such as ["DATABASE_URL"], without values')
    return names


def limited_environment(config, environ=None):
    """The basic variables and the ones the config names. A named one that is not set is an error."""
    environ = os.environ if environ is None else environ
    names = listed_variables(config)
    missing = [name for name in names if name not in environ]
    if missing:
        raise FactoryError(f'"env" in {CONFIG} names variables that are not set: {", ".join(missing)}')
    return {name: environ[name] for name in (*BASIC_VARIABLES, *names) if name in environ}


def venv(root):
    """The repository's own virtual environment, or None."""
    for name in (".venv", "venv"):
        folder = Path(root) / name
        if (folder / "pyvenv.cfg").is_file() and (folder / "bin").is_dir():
            return folder.resolve()
    return None


def import_path(folder, inherited):
    """PYTHONPATH with the folder's own code first, so an editable install cannot send imports elsewhere."""
    return os.pathsep.join(filter(None, [str(Path(folder) / "src"), str(folder), inherited]))


def with_venv(root, environ, tree):
    """The environment for a project command, with the repository's virtual environment first.

    A worktree has none of its own, so this is what lets a command there find the tools installed in
    the main checkout, whether or not the person activated it. tree is the folder the command runs in.
    """
    env = dict(environ)
    folder = venv(root)
    if folder:
        env["VIRTUAL_ENV"] = str(folder)
        env["PATH"] = os.pathsep.join(filter(None, [str(folder / "bin"), env.get("PATH")]))
        env["PYTHONPATH"] = import_path(tree, env.get("PYTHONPATH"))
    return env


def in_venv(root, command, tree):
    """The same for a command that an agent will type into its own shell."""
    folder = venv(root)
    if not folder or not isinstance(command, str):
        return command
    return (f"export VIRTUAL_ENV={shlex.quote(str(folder))} "
            f"PATH={shlex.quote(str(folder / 'bin'))}:\"$PATH\" "
            f"PYTHONPATH={shlex.quote(import_path(tree, os.environ.get('PYTHONPATH')))} && {command}")


def git(cwd, *args):
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if done.returncode:
        raise FactoryError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def remote_head(cwd, branch):
    """The commit of a branch on origin, "" if it has no such branch, or None if origin cannot be asked."""
    try:
        done = subprocess.run(["git", "-C", str(cwd), "ls-remote", "origin", f"refs/heads/{branch}"],
                              capture_output=True, text=True, timeout=30,
                              env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    except subprocess.TimeoutExpired:
        return None
    if done.returncode:
        return None
    return done.stdout.split()[0] if done.stdout.split() else ""


def worktrees(cwd):
    """All worktrees of the repository, the main one first."""
    found = []
    for line in git(cwd, "worktree", "list", "--porcelain").splitlines():
        key, _, value = line.partition(" ")
        if key == "worktree":
            found.append({"path": Path(value), "head": "", "branch": ""})
        elif key == "HEAD":
            found[-1]["head"] = value
        elif key == "branch":
            found[-1]["branch"] = value.removeprefix("refs/heads/")
    return found


def main_root(cwd):
    return worktrees(cwd)[0]["path"]


def run_dir(root, feature):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", feature or ""):
        raise FactoryError(f"not a feature id: {feature!r}")
    return Path(root) / ".factory" / feature


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_json(path, data):
    """Replace the file in one step, so a reader never sees part of it."""
    path = Path(path)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(json.dumps(data, indent=2) + "\n")
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load_config(root, base):
    """The config as it was at the base commit, so a change cannot loosen its own rules."""
    return json.loads(git(root, "show", f"{base}:{CONFIG}"))


def max_rounds(config):
    return min(config.get("limits", {}).get("max_rounds", MAX_ROUNDS), MAX_ROUNDS)


def spec_title(text):
    """The first # heading after the frontmatter, or None."""
    body = text.split("\n---", 1)[-1] if text.startswith("---\n") else text
    found = re.search(r"^# +(\S.*)$", body, re.MULTILINE)
    return found.group(1).strip()[:200] if found else None


def spec_status(text):
    found = re.search(r"^status:\s*(\S+)\s*$", text, re.MULTILINE)
    return found.group(1) if found else ""


def spec_hash(text):
    """Everything in the spec except its status line."""
    kept = re.sub(r"^status:.*\n", "", text, count=1, flags=re.MULTILINE)
    return hashlib.sha256(kept.strip().encode("utf-8")).hexdigest()


def spec_risk(spec):
    """"low" or "high" as the frontmatter says, else None. The body holds the requirement word for word and can say
    anything."""
    frontmatter = spec.split("\n---", 1)[0] if spec.startswith("---\n") else ""
    found = re.findall(r"^risk:(.*)$", frontmatter, re.MULTILINE)
    return found[0][1:] if found in ([" low"], [" high"]) else None


def low_risk(spec):
    return spec_risk(spec) == "low"


def open_questions(text):
    _, found, rest = text.partition("\n## Open questions")
    body = rest.split("\n## ")[0].strip().strip("-* .").lower()
    return bool(found) and body not in ("", "none")


def rounds(run):
    """(number, folder, checks) for every round that has check results, oldest first."""
    found = []
    for folder in run.glob("round-*"):
        checks = read_json(folder / "checks.json")
        if checks:
            found.append((int(folder.name.split("-")[1]), folder, checks))
    return sorted(found, key=lambda item: item[0])


def fixed_reason(reason):
    """A gate reason without the reviewer's summary: an agent's own words could quote anything."""
    return re.sub(r"^(\w+ verdict is \w+):.*", r"\1", reason, flags=re.DOTALL)


def parse_verdict(text, reviewer):
    """The verdict in an agent's report, or None if it is not a well-formed one."""
    text = (text or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    try:
        verdict = json.loads(fenced.group(1) if fenced else text)
        well_formed = (
            verdict["reviewer"] == reviewer
            and re.fullmatch(r"[0-9a-f]{40}", verdict["sha"])
            and verdict["verdict"] in STRICTNESS
            and isinstance(verdict["summary"], str)
            and all(finding["severity"] in ("blocking", "advisory") for finding in verdict["findings"])
        )
    except (ValueError, KeyError, TypeError):
        return None
    return verdict if well_formed else None


def changes(worktree, base):
    """Changed files between base and HEAD, with line counts. A rename counts as delete plus add."""
    status = git(worktree, "diff", "--no-renames", "--name-status", "-z", base, "HEAD").split("\0")
    states = dict(zip(status[1::2], status[0::2]))
    found = []
    for record in git(worktree, "diff", "--no-renames", "--numstat", "-z", base, "HEAD").split("\0"):
        if record:
            added, deleted, path = record.split("\t", 2)
            found.append({
                "path": path,
                "status": states.get(path, "M"),
                "added": 0 if added == "-" else int(added),
                "deleted": 0 if deleted == "-" else int(deleted),
            })
    return found


def matches(path, globs):
    return any(fnmatch(path, pattern) for pattern in globs)


def ui_changed(files, config):
    return any(UI.search(f["path"]) or matches(f["path"], config.get("ui_paths", [])) for f in files)


def as_words(text):
    """Lower-case words, split at punctuation, digits and changes of case."""
    text = re.sub(r"([a-z0-9])([A-Z])|([A-Z])(?=[A-Z][a-z])", r"\1\3 \2", text)
    return " ".join(re.sub(r"[^A-Za-z]+", " ", text).lower().split())


def personal_data(worktree, base, path):
    """Why a changed file looks as if it handles personal data: its name, or a field on a changed line."""
    name = PERSONAL_FILES.search(as_words(path))
    if name:
        return f"the file name says {name.group(0)}"
    diff = git(worktree, "diff", "--no-renames", "-U0", base, "HEAD", "--", path).splitlines()
    start = next((i for i, line in enumerate(diff) if line.startswith("@@")), len(diff))
    for line in diff[start:]:
        if line.startswith(("+", "-")):
            field = PERSONAL_FIELDS.search(as_words(line[1:]))
            if field:
                return f"a changed line says {field.group(0)}"
    return None


def production_lines(files, config):
    """Lines added plus deleted outside tests, docs, lockfiles and generated files."""
    return sum(
        item["added"] + item["deleted"]
        for item in files
        if not (TEST.search(item["path"]) or NOT_PRODUCTION.search(item["path"])
                or matches(item["path"], config.get("generated_paths", [])))
    )


def escalations(worktree, base, config):
    """(code, reason) for why a person must decide, worked out from git alone."""
    files = changes(worktree, base)
    limits = config.get("limits", {})
    max_lines = min(limits.get("max_changed_lines", MAX_CHANGED_LINES), MAX_CHANGED_LINES)
    reasons = []
    for item in files:
        path = item["path"]
        for name, pattern in PROTECTED:
            if re.search(pattern, path, re.IGNORECASE):
                reasons.append(("protected_change", f"touches {name}: {path}"))
                break
        else:
            if matches(path, config.get("protected_paths", [])):
                reasons.append(("protected_change", f"touches a protected path: {path}"))
        if not (TEST.search(path) or NOT_PRODUCTION.search(path)):
            why = personal_data(worktree, base, path)
            if why:
                reasons.append(("personal_data", f"may touch personal data: {path} ({why})"))
        if MANIFEST.search(path) and item["added"]:
            reasons.append(("dependency_added", f"a dependency may have been added: {path}"))
        if TEST.search(path):
            reasons.extend(("tests_weakened", reason) for reason in weakened(worktree, base, item))
    lines = production_lines(files, config)
    if lines > max_lines:
        reasons.append(("size_limit", f"{lines} lines of production code changed; the limit is {max_lines}"))
    return reasons


def weakened(worktree, base, item):
    """A rough test: deleted files, fewer assertions or tests, or new skips."""
    path = item["path"]
    if item["status"] == "D":
        return [f"a test file was deleted: {path}"]
    diff = git(worktree, "diff", "--no-renames", "-U0", base, "HEAD", "--", path).splitlines()
    added = [line[1:] for line in diff if line.startswith("+") and not line.startswith("+++")]
    removed = [line[1:] for line in diff if line.startswith("-") and not line.startswith("---")]
    check = re.compile(r"\bassert\w*|\bexpect\(|^\s*(async\s+)?def test_|^\s*(it|test)\(")
    skip = re.compile(r"\b(skip|skipif|skipIf|xfail)\b|\.(skip|only)\(")
    reasons = []
    if sum(bool(check.search(line)) for line in removed) > sum(bool(check.search(line)) for line in added):
        reasons.append(f"tests or assertions were removed: {path}")
    # "# fmt: skip" tells a formatter to leave a line alone. It skips no test.
    formatter = re.compile(r"#\s*(fmt|isort|yapf):\s*skip\b")
    if any(skip.search(formatter.sub("", line)) for line in added):
        reasons.append(f"a test skip was added: {path}")
    return reasons
