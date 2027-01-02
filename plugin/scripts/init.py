#!/usr/bin/env python3
"""Set up a repository for the factory. It commits and pushes nothing.

    init.py detect    print what would be set up, as JSON; writes nothing
    init.py write     write the files; reads the confirmed answers as JSON on stdin

Exit codes: 0 done, 2 cannot go on.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from common import (CONFIG, MAX_CHANGED_LINES, NOT_PRODUCTION, TEST, FactoryError, git, limited_environment,
                    listed_variables, main_root, venv, with_venv)

CI = ".github/workflows/factory-ci.yml"
SETTINGS = ".claude/settings.json"
TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "factory-ci.yml"
MODELS = {"strong": "opus", "standard": "sonnet"}
MODEL_NAMES = ("opus", "sonnet", "haiku", "fable")  # what the build skill can pass when it starts an agent
MARKETPLACE = {"source": {"source": "github", "repo": "sunilkalkunte/swfactory"}}
PLUGIN = "swfactory@swfactory"
GUARDED_BRANCHES = ("main", "master")
MIN_MERGED_PRS = 10
PYTHON_FILES = ("pyproject.toml", "setup.cfg", "setup.py", "tox.ini", "Pipfile")
PYTHONS = ("python", "python3")
PYTHON_TOOLS = ("pytest", "ruff", "flake8", "mypy")
ON_THE_RUNNER = (*PYTHONS, "unittest", "pip", "node", "npm", "npx", "pnpm", "yarn", "true", "false", "")


def run(cwd, *command):
    """The finished process, or None if the program is not installed."""
    try:
        return subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=60)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def repository():
    root = main_root(".")
    if root.resolve() != Path(git(".", "rev-parse", "--show-toplevel").strip()).resolve():
        raise FactoryError("run this from the main checkout, not a worktree")
    try:
        git(root, "rev-parse", "HEAD")
    except FactoryError:
        raise FactoryError("the repository has no commit yet") from None
    return root


def default_branch(root):
    head = run(root, "git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if head.returncode == 0:
        return head.stdout.strip().split("/", 1)[1]
    for name in GUARDED_BRANCHES:
        if git(root, "branch", "--list", name).strip():
            return name
    return git(root, "branch", "--show-current").strip() or "main"


def python_commands(root):
    requirements = sorted(root.glob("requirements*.txt"))
    text = "\n".join(read_text(path) for path in [*requirements, *(root / name for name in PYTHON_FILES)])
    tests = list(root.glob("tests/**/test_*.py")) + list(root.glob("test_*.py"))
    if not (requirements or tests or any((root / name).is_file() for name in PYTHON_FILES)):
        return {}

    def uses(tool, *files):
        return bool(re.search(rf"\b{tool}\b", text)) or any((root / name).is_file() for name in files)

    # A virtual environment always has "python", and so does CI.
    python = "python" if venv(root) or shutil.which("python") else "python3"
    commands = {}
    if uses("pytest", "pytest.ini", "conftest.py", "tests/conftest.py"):
        commands["test"] = f"{python} -m pytest -q"
    elif tests:
        folder = " -s tests" if (root / "tests").is_dir() else ""
        commands["test"] = f"{python} -m unittest discover{folder}"
    if uses("ruff", "ruff.toml", ".ruff.toml"):
        commands["lint"] = "ruff check ."
    elif uses("flake8", ".flake8"):
        commands["lint"] = "flake8"
    if uses("mypy", "mypy.ini", ".mypy.ini"):
        target = next((name for name in ("app", "src") if (root / name).is_dir()), ".")
        commands["typecheck"] = f"mypy {target}"
    return commands


def program(command):
    """The program or module a command runs, past any variables set in front of it."""
    words = command.split()
    while words and re.match(r"\w+=", words[0]):
        words = words[1:]
    if len(words) > 2 and words[0] in PYTHONS and words[1] == "-m":
        return words[2]
    return words[0] if words else ""


def listed(text, section):
    """The names of the lists in one table of a pyproject.toml. Read by line: Python 3.9 has no TOML reader."""
    found = re.search(rf"^\[{re.escape(section)}\]\s*$(.*?)(?=^\[|\Z)", text, re.MULTILINE | re.DOTALL)
    # Only names that are safe to put in the CI file's shell commands.
    return re.findall(r"^([A-Za-z0-9._-]+)\s*=\s*\[", found.group(1), re.MULTILINE) if found else []


def python_install(root, commands):
    """The CI lines that install what this repository declares, then any checking tool still missing."""
    lines = []
    text = read_text(root / "pyproject.toml")
    if re.search(r"^\[tool\.poetry[\].]", text, re.MULTILINE):
        lines += ["python -m pip install poetry", "poetry config virtualenvs.create false", "poetry install"]
    elif (root / "setup.py").is_file() or re.search(r"^\[(project|build-system)\]", text, re.MULTILINE):
        extras = ",".join(listed(text, "project.optional-dependencies"))
        lines.append(f'python -m pip install -e ".[{extras}]"' if extras else "python -m pip install -e .")
    groups = listed(text, "dependency-groups")
    if groups:
        lines.append('python -m pip install "pip>=25.1"')
        lines.append("python -m pip install " + " ".join(f"--group {name}" for name in groups))
    if (root / "Pipfile").is_file():
        # pipenv installs into CI's Python only from a lock file, so one is made where none is committed.
        lines += ["python -m pip install pipenv", "if [ ! -f Pipfile.lock ]; then pipenv lock; fi",
                  "pipenv sync --system --dev"]
    for tool in sorted({program(command) for command in commands.values()} & set(PYTHON_TOOLS)):
        lines.append(f"python -m pip show -q {tool} >/dev/null 2>&1 || python -m pip install {tool}")
    return lines


def not_installed(commands):
    """Programs a command runs that nothing in the CI file is known to install."""
    return sorted({program(command) for command in commands.values()} - set(PYTHON_TOOLS) - set(ON_THE_RUNNER))


def node_commands(root):
    try:
        scripts = json.loads(read_text(root / "package.json")).get("scripts", {})
    except (ValueError, AttributeError):
        return {}
    manager = ("pnpm" if (root / "pnpm-lock.yaml").is_file()
               else "yarn" if (root / "yarn.lock").is_file() else "npm")
    commands = {}
    if scripts.get("test") and "no test specified" not in scripts["test"]:
        commands["test"] = f"{manager} test"
    if "lint" in scripts:
        commands["lint"] = f"{manager} run lint"
    typecheck = next((name for name in ("typecheck", "type-check") if name in scripts), None)
    if typecheck:
        commands["typecheck"] = f"{manager} run {typecheck}"
    return commands


def detect_commands(root):
    commands = python_commands(root)
    for name, command in node_commands(root).items():
        commands[f"{name}-js" if name in commands else name] = command
    return commands


def line_limit(root):
    """A limit from recent merged pull requests, counted the way the gate counts. Never above the maximum."""
    fallback = {"suggested": MAX_CHANGED_LINES, "basis": "the default"}
    done = run(root, "gh", "pr", "list", "--state", "merged", "--limit", "30", "--json", "files")
    if not done or done.returncode:
        return fallback
    try:
        sizes = sorted(
            sum(f["additions"] + f["deletions"] for f in pr["files"]
                if not (TEST.search(f["path"]) or NOT_PRODUCTION.search(f["path"])))
            for pr in json.loads(done.stdout)
        )
    except (ValueError, KeyError, TypeError):
        return fallback
    if len(sizes) < MIN_MERGED_PRS:
        return fallback
    typical = sizes[(len(sizes) * 8 - 1) // 10]  # 80 in 100 were no larger than this
    suggested = min(MAX_CHANGED_LINES, max(50, -(-typical // 50) * 50))
    return {"suggested": suggested, "basis": f"8 in 10 of the last {len(sizes)} merged pull requests fit in it"}


def unchecked(detail):
    return {"state": "could not check", "detail": detail, "up_to_date": "could not check"}


def ruleset(root, branch):
    """Whether a GitHub ruleset protects the branch. An error is never reported as "not protected"."""
    done = run(root, "gh", "api", f"repos/{{owner}}/{{repo}}/rules/branches/{branch}")
    if done is None:
        return unchecked("gh is not installed or did not answer")
    if done.returncode:
        return unchecked(done.stderr.strip()[-300:])
    try:
        rules = json.loads(done.stdout)  # from every ruleset that matches, so a type can appear twice
        types = {rule["type"] for rule in rules}
        contexts = [check["context"] for rule in rules if rule["type"] == "required_status_checks"
                    for check in rule["parameters"]["required_status_checks"]]
        strict = [rule["parameters"].get("strict_required_status_checks_policy")
                  for rule in rules if rule["type"] == "required_status_checks"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return unchecked("gh gave an unexpected reply")
    # One ruleset that asks for it is enough. A reply that does not say is not a "no".
    up_to_date = ("required" if True in strict
                  else "could not check" if None in strict else "not required")
    missing = []
    if "pull_request" not in types:
        missing.append("a required pull request")
    if "checks" not in contexts:
        missing.append("the required check named checks")
    if missing:
        return {"state": "not protected", "detail": f"no ruleset on {branch} gives " + " or ".join(missing)
                + "; classic branch protection is not looked at", "up_to_date": up_to_date}
    return {"state": "protected", "detail": f"{branch} requires a pull request and the checks job",
            "up_to_date": up_to_date}


def detect(root):
    branch = default_branch(root)
    remote = run(root, "git", "remote", "get-url", "origin")
    github = bool(remote and remote.returncode == 0 and "github.com" in remote.stdout)
    return {
        "root": str(root),
        "branch": branch,
        "guarded_branch": branch in GUARDED_BRANCHES,
        "commands": detect_commands(root),
        "tools": {name: bool(shutil.which(name)) for name in ("gitleaks", "gh")},
        "github_remote": github,
        "pr_default": github and bool(shutil.which("gh")),
        "line_limit": line_limit(root),
        "ruleset": ruleset(root, branch),
        "already_present": [path for path in (CONFIG, CI, SETTINGS) if (root / path).exists()],
    }


def try_commands(root, answers):
    """Run each command with what a build's checks will see, so that a variable it needs shows up now."""
    env = with_venv(root, limited_environment(answers), root)
    results = {}
    for name, command in answers["commands"].items():
        done = subprocess.run(command, cwd=root, env=env, shell=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, errors="replace")
        results[name] = {"exit_code": done.returncode, "output": done.stdout[-4000:]}
    return results


def check_commands(answers):
    if not isinstance(answers, dict):
        raise FactoryError("the answers must be a JSON object")
    commands = answers.get("commands")
    if not (isinstance(commands, dict) and commands
            and all(isinstance(c, str) and c.strip() for c in commands.values())):
        raise FactoryError("give at least one command, each a non-empty string")
    listed_variables(answers)


def check_answers(answers):
    check_commands(answers)
    if not isinstance(answers.get("pr"), bool):
        raise FactoryError('"pr" must be true or false')
    preview = answers.get("preview")
    if preview is not None and not (isinstance(preview, str) and "{port}" in preview):
        raise FactoryError('"preview" must be a command with {port} where the port number goes')
    if not isinstance(answers.get("auto_merge", False), bool):
        raise FactoryError('"auto_merge" must be true or false')
    if answers.get("auto_merge") and not answers["pr"]:
        raise FactoryError('"auto_merge" needs "pr": true, because it merges a pull request after CI')
    limit = answers.get("max_changed_lines")
    if type(limit) is not int or not 1 <= limit <= MAX_CHANGED_LINES:
        raise FactoryError(f'"max_changed_lines" must be a whole number from 1 to {MAX_CHANGED_LINES}')
    models = answers.get("models", {})
    if not (isinstance(models, dict) and set(models) <= set(MODELS) and all(m in MODEL_NAMES for m in models.values())):
        raise FactoryError(f'"models" may set "strong" and "standard", each to one of {", ".join(MODEL_NAMES)}')


def merged_settings(root):
    path = root / SETTINGS
    try:
        settings = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        marketplaces = settings.setdefault("extraKnownMarketplaces", {})
        plugins = settings.setdefault("enabledPlugins", {})
        marketplaces.setdefault("swfactory", MARKETPLACE)
        plugins[PLUGIN] = True
    except (OSError, ValueError, AttributeError, TypeError):
        raise FactoryError(f"{SETTINGS} is not a settings file this can add to; fix it first") from None
    return json.dumps(settings, indent=2) + "\n"


def write(root, answers):
    check_answers(answers)
    for path in (CONFIG, CI):
        if (root / path).exists():
            raise FactoryError(f"{path} already exists; this repository is already set up, or partly so")
    settings = merged_settings(root)
    branch = default_branch(root)
    workflow = TEMPLATE.read_text(encoding="utf-8").replace("branches: [main]", f"branches: [{json.dumps(branch)}]")
    steps = python_install(root, answers["commands"])
    workflow = workflow.replace("          # swfactory:python\n", "".join(f"          {line}\n" for line in steps))
    ignore = read_text(root / ".gitignore")
    config = {"commands": answers["commands"], "models": {**MODELS, **answers.get("models", {})},
              "limits": {"max_changed_lines": answers["max_changed_lines"]}, "pr": answers["pr"],
              "env": listed_variables(answers)}
    if answers.get("auto_merge"):
        config["auto_merge"] = True
    if answers.get("preview"):
        config["preview"] = answers["preview"]
    if branch not in GUARDED_BRANCHES:
        config["default_branch"] = branch  # so that the guard protects it in every clone

    files = {}
    if not {".factory", ".factory/", "/.factory", "/.factory/"} & set(ignore.splitlines()):
        files[".gitignore"] = ignore + ("\n" if ignore and not ignore.endswith("\n") else "") + ".factory/\n"
    files[CI] = workflow
    files[SETTINGS] = settings
    # Last: the config switches the guard on and stops a second run, so a failure part way must not leave it.
    files[CONFIG] = json.dumps(config, indent=2) + "\n"
    for name, content in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    warnings = []
    if answers.get("auto_merge"):
        warnings.append("auto-merge is experimental and is on: a low risk change that passes is merged with "
                        "nobody looking first. It happens only once a ruleset requires a pull request, the checks "
                        "job and an up-to-date branch. /swfactory:strict says whether GitHub would stop an agent from "
                        "merging on its own")
    for name in files:
        ignored = run(root, "git", "check-ignore", "-q", name)
        if ignored and ignored.returncode == 0:
            warnings.append(f"{name} is ignored by git, so teammates and CI will not get it")
    if branch not in GUARDED_BRANCHES:
        warnings.append(f"{branch} is recorded as the default branch, which the guard protects as well as main and "
                        "master; change default_branch in the config if that is wrong")
    for name in not_installed(answers["commands"]):
        warnings.append(f"the CI file installs nothing called {name}; add it there unless your dependencies or "
                        "the runner provide it")
    if config["env"]:
        warnings.append(f"CI does not get {', '.join(config['env'])} by itself; set each in the CI file")
    if not shutil.which("gitleaks"):
        warnings.append("gitleaks is not installed; every build will fail its secret scan until it is")
    return {"written": list(files), "warnings": warnings}


def main(argv):
    if argv not in (["detect"], ["try"], ["write"]):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        root = repository()
        if argv == ["detect"]:
            output = detect(root)
        elif argv == ["write"]:
            output = write(root, json.load(sys.stdin))
        else:
            answers = json.load(sys.stdin)
            if not isinstance(answers, dict):
                raise FactoryError("the answers must be a JSON object")
            check_commands(answers)
            output = try_commands(root, answers)
    except (FactoryError, ValueError, OSError) as error:
        print(f"Cannot go on: {error}", file=sys.stderr)
        return 2
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
