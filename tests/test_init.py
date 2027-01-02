import json
import os
import re
import stat
import subprocess
import sys
import textwrap
import unittest

from helpers import ENV, ROOT, SPEC, RepoTest

ANSWERS = {"commands": {"test": "true"}, "pr": False, "max_changed_lines": 300}
WRITTEN = ("factory.config.json", ".github/workflows/factory-ci.yml", ".claude/settings.json")


class InitTest(RepoTest):
    """A repository that has not been set up yet."""

    def setUp(self):
        super().setUp()
        (self.repo / "factory.config.json").unlink()
        (self.repo / ".gitignore").write_text("*.db")
        (self.repo / "tests" / "test_main.py").unlink()
        self.commit("not set up")
        self.fake_gh("exit 1")

    def fake_gh(self, body):
        gh = self.temp / "bin" / "gh"
        gh.parent.mkdir(exist_ok=True)
        gh.write_text(f"#!/bin/sh\n{body}\n")
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.env["PATH"] = f"{gh.parent}{os.pathsep}{ENV['PATH']}"

    def init(self, mode, answers=None):
        return subprocess.run([sys.executable, str(ROOT / "plugin" / "scripts" / "init.py"), mode], cwd=self.repo,
                              env=self.env, input=json.dumps(answers), capture_output=True, text=True)

    def detect(self):
        done = self.init("detect")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def assertRefused(self, answers=ANSWERS):
        before = self.git("status", "--porcelain", "--untracked-files=all")
        done = self.init("write", answers)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), before)


class Detect(InitTest):
    def test_python(self):
        self.write("requirements.txt", "pytest\nruff\nmypy\n")
        commands = self.detect()["commands"]
        self.assertRegex(commands["test"], r"^python3? -m pytest -q$")
        self.assertEqual((commands["lint"], commands["typecheck"]), ("ruff check .", "mypy app"))

    def test_python_proposes_only_what_is_used(self):
        self.write("tests/test_x.py", "import unittest\n")
        self.assertRegex(self.detect()["commands"]["test"], r"-m unittest discover -s tests$")
        self.assertEqual(list(self.detect()["commands"]), ["test"])

    def test_node_and_the_npm_placeholder(self):
        scripts = {"test": 'echo "Error: no test specified" && exit 1', "lint": "eslint .", "type-check": "tsc"}
        self.write("package.json", json.dumps({"scripts": scripts}))
        self.assertEqual(self.detect()["commands"],
                         {"lint": "npm run lint", "typecheck": "npm run type-check"})

    def test_both_stacks_keep_both_commands(self):
        self.write("requirements.txt", "pytest\n")
        self.write("package.json", json.dumps({"scripts": {"test": "vitest"}}))
        self.write("pnpm-lock.yaml", "")
        self.assertEqual(self.detect()["commands"]["test-js"], "pnpm test")

    def test_ruleset_states(self):
        rules = [{"type": "pull_request"}, {"type": "required_status_checks",
                 "parameters": {"required_status_checks": [{"context": "checks"}]}}]
        for body, state in ((f"echo '{json.dumps(rules)}'", "protected"), ("echo '[]'", "not protected"),
                            ("echo 'HTTP 403' >&2; exit 1", "could not check")):
            self.fake_gh(f'case "$1" in api) {body} ;; *) exit 1 ;; esac')
            self.assertEqual(self.detect()["ruleset"]["state"], state)

    def test_whether_branches_must_be_up_to_date(self):
        def required(context, **strict):
            return {"type": "required_status_checks",
                    "parameters": {"required_status_checks": [{"context": context}], **strict}}

        on = {"strict_required_status_checks_policy": True}
        off = {"strict_required_status_checks_policy": False}
        for rules, expected in (([required("checks", **on)], "required"),
                                ([required("checks", **off)], "not required"),
                                ([required("checks", **off), required("lint", **on)], "required"),
                                ([required("checks")], "could not check"),
                                ([], "not required")):
            self.fake_gh(f'case "$1" in api) echo \'{json.dumps(rules)}\' ;; *) exit 1 ;; esac')
            with self.subTest(rules=rules):
                self.assertEqual(self.detect()["ruleset"]["up_to_date"], expected)
        self.fake_gh("echo 'HTTP 403' >&2; exit 1")
        self.assertEqual(self.detect()["ruleset"]["up_to_date"], "could not check")

    def test_checks_from_every_matching_ruleset_count(self):
        def required(context):
            return {"type": "required_status_checks",
                    "parameters": {"required_status_checks": [{"context": context}]}}

        rules = [{"type": "pull_request"}, required("checks"), required("lint")]
        self.fake_gh(f'case "$1" in api) echo \'{json.dumps(rules)}\' ;; *) exit 1 ;; esac')
        self.assertEqual(self.detect()["ruleset"]["state"], "protected")

    def test_line_limit_counts_production_code_only_and_is_capped(self):
        def merged(production):
            files = [{"path": "app/a.py", "additions": production, "deletions": 0},
                     {"path": "tests/test_a.py", "additions": 5000, "deletions": 0}]
            return f"echo '{json.dumps([{'files': files}] * 12)}'"

        for production, suggested in ((120, 150), (4000, 400)):
            self.fake_gh(f'case "$1" in pr) {merged(production)} ;; *) exit 1 ;; esac')
            self.assertEqual(self.detect()["line_limit"]["suggested"], suggested)

    def test_line_limit_defaults_without_history(self):
        self.assertEqual(self.detect()["line_limit"]["suggested"], 400)

    def test_writes_nothing(self):
        self.detect()
        self.assertEqual(self.git("status", "--porcelain"), "")


class Write(InitTest):
    def test_the_files_work_with_the_factory(self):
        done = self.init("write", ANSWERS)
        self.assertEqual(done.returncode, 0, done.stderr)
        config = json.loads((self.repo / "factory.config.json").read_text())
        self.assertEqual(config["limits"], {"max_changed_lines": 300})
        self.assertEqual((self.repo / ".gitignore").read_text(), "*.db\n.factory/\n")
        self.assertIn('branches: ["main"]', (self.repo / WRITTEN[1]).read_text())
        self.commit("set up")
        self.write(".factory/001-x/spec.md", SPEC)
        self.approve()
        started = self.script("checks.py", "start", "001-x")
        self.assertEqual(started.returncode, 0, started.stderr)

    def test_the_chosen_models_are_written_and_the_rest_keep_their_default(self):
        self.assertEqual(self.init("write", dict(ANSWERS, models={"standard": "haiku"})).returncode, 0)
        config = json.loads((self.repo / "factory.config.json").read_text())
        self.assertEqual(config["models"], {"strong": "opus", "standard": "haiku"})

    def test_existing_settings_are_kept(self):
        self.write(".claude/settings.json", json.dumps({"model": "x", "enabledPlugins": {"a@b": True}}))
        self.assertEqual(self.init("write", ANSWERS).returncode, 0)
        settings = json.loads((self.repo / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["model"], "x")
        self.assertEqual(settings["enabledPlugins"], {"a@b": True, "swfactory@swfactory": True})
        self.assertEqual(settings["extraKnownMarketplaces"]["swfactory"]["source"]["repo"],
                         "sunilkalkunte/swfactory")

    def test_teammates_are_not_pinned_to_a_release(self):
        self.assertEqual(self.init("write", ANSWERS).returncode, 0)
        settings = json.loads((self.repo / ".claude" / "settings.json").read_text())
        self.assertEqual(settings["extraKnownMarketplaces"]["swfactory"],
                         {"source": {"source": "github", "repo": "sunilkalkunte/swfactory"}})
        self.assertIs(settings["enabledPlugins"]["swfactory@swfactory"], True)

    def test_the_preview_command_is_optional_and_needs_a_port(self):
        for preview in ("python -m app", 8000, ""):
            self.assertRefused(dict(ANSWERS, preview=preview))
        done = self.init("write", dict(ANSWERS, preview="python -m app --port {port}"))
        self.assertEqual(done.returncode, 0, done.stderr)
        config = json.loads((self.repo / "factory.config.json").read_text())
        self.assertEqual(config["preview"], "python -m app --port {port}")

    def test_auto_merge_is_off_unless_asked_for_and_needs_pull_requests(self):
        for answers in (dict(ANSWERS, auto_merge="yes"), dict(ANSWERS, auto_merge=True, pr=False)):
            self.assertRefused(answers)
        done = self.init("write", dict(ANSWERS, auto_merge=True, pr=True))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("auto-merge is experimental and is on", done.stdout)
        self.assertIs(json.loads((self.repo / "factory.config.json").read_text())["auto_merge"], True)

    def test_refusals_leave_the_repository_untouched(self):
        for bad in ({}, dict(ANSWERS, commands={}), dict(ANSWERS, pr="yes"), dict(ANSWERS, max_changed_lines=401),
                    dict(ANSWERS, models={"strong": "gpt"}), dict(ANSWERS, models={"tiny": "opus"})):
            self.assertRefused(bad)
        for path, text in ((".claude/settings.json", "not json"), (".claude/settings.json", "[]"),
                           (WRITTEN[1], "mine"), ("factory.config.json", "{}")):
            self.write(path, text)
            self.assertRefused()
            (self.repo / path).unlink()

    def test_records_a_default_branch_with_another_name(self):
        self.git("branch", "-m", "main", "trunk")
        warnings = json.loads(self.init("write", ANSWERS).stdout)["warnings"]
        self.assertIn("trunk is recorded as the default branch", "\n".join(warnings))
        self.assertEqual(json.loads((self.repo / "factory.config.json").read_text())["default_branch"], "trunk")


class Variables(InitTest):
    """The commands are tried with what a build's checks will see."""

    def tried(self, command, env):
        done = self.init("try", {"commands": {"test": command}, "env": env})
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["test"]["exit_code"]

    def test_only_named_variables_are_there(self):
        self.env["SECRET"] = "hunter2"
        self.assertEqual(self.tried('test -z "$SECRET"', []), 0)
        self.assertEqual(self.tried('test -n "$SECRET"', ["SECRET"]), 0)

    def test_the_names_are_written_and_ci_is_mentioned(self):
        done = self.init("write", dict(ANSWERS, env=["DATABASE_URL"]))
        self.assertIn("CI does not get DATABASE_URL", "\n".join(json.loads(done.stdout)["warnings"]))
        self.assertEqual(json.loads((self.repo / "factory.config.json").read_text())["env"], ["DATABASE_URL"])

    def test_values_are_refused(self):
        self.assertRefused(dict(ANSWERS, env={"DATABASE_URL": "x"}))


class CiInstalls(InitTest):
    """What the CI file installs, for each way a Python project can declare its dependencies."""

    def written(self, commands, **files):
        for name, content in files.items():
            self.write(name.replace("__", "."), content)
        done = self.init("write", dict(ANSWERS, commands=commands))
        self.assertEqual(done.returncode, 0, done.stderr)
        text = (self.repo / ".github" / "workflows" / "factory-ci.yml").read_text()
        block = re.search(r"name: Install Python dependencies\n +run: \|\n(.*?)\n      - ", text, re.DOTALL)
        self.assertNotIn("swfactory:python", text)
        return textwrap.dedent(block.group(1)), json.loads(done.stdout)["warnings"]

    def ran(self, block, installed=()):
        """The commands the block runs, under a python that only writes down how it was called."""
        log = self.temp / "calls"
        for name in ("python", "poetry", "pipenv"):
            fake = self.temp / "fake" / name
            fake.parent.mkdir(exist_ok=True)
            fake.write_text(f'#!/bin/sh\necho "{name} $*" >> "{log}"\n'
                            f'case "$*" in "-m pip show -q "*) case " {" ".join(installed)} " in '
                            f'*" $5 "*) exit 0;; esac; exit 1;; esac\n')
            fake.chmod(0o755)
        done = subprocess.run(["bash", "-eo", "pipefail", "-c", block], cwd=self.repo, capture_output=True, text=True,
                              env=dict(self.env, PATH=f"{self.temp / 'fake'}{os.pathsep}{self.env['PATH']}"))
        self.assertEqual(done.returncode, 0, done.stderr)
        calls = log.read_text().splitlines() if log.exists() else []
        log.unlink(missing_ok=True)
        return [call.replace("python -m pip ", "pip ") for call in calls if " show " not in call]

    def test_requirements_files(self):
        self.write("requirements-dev.txt", "ruff\n")
        block, _ = self.written({"lint": "ruff check ."}, requirements__txt="flask\n")
        self.assertEqual(self.ran(block, installed=["ruff"]),
                         ["pip install -r requirements-dev.txt", "pip install -r requirements.txt"])

    def test_no_requirements_file_does_not_fail_the_step(self):
        block, _ = self.written({"test": "true"})
        self.assertEqual(self.ran(block), [])

    def test_a_project_with_extras_and_groups(self):
        block, warnings = self.written({"test": "python -m pytest -q", "types": "A=1 mypy ."}, pyproject__toml=(
            '[project]\nname = "x"\n[project.optional-dependencies]\ndev = [\n  "pytest",\n]\ndocs = ["x"]\n'
            '[dependency-groups]\nlint = ["ruff"]\n[tool.ruff]\nselect = ["E"]\n'))
        self.assertEqual(self.ran(block, installed=["pytest"]), [
            'pip install -e .[dev,docs]', "pip install pip>=25.1", "pip install --group lint", "pip install mypy"])
        self.assertNotIn("installs nothing", "\n".join(warnings))

    def test_tool_settings_alone_do_not_make_a_package(self):
        block, _ = self.written({"lint": "ruff check ."}, pyproject__toml="[tool.ruff]\n")
        self.assertEqual(self.ran(block), ["pip install ruff"])

    def test_poetry(self):
        block, _ = self.written({"test": "pytest"}, pyproject__toml="[tool.poetry]\nname = 'x'\n")
        self.assertEqual(self.ran(block, installed=["pytest"]), [
            "pip install poetry", "poetry config virtualenvs.create false", "poetry install"])

    def test_pipfile(self):
        block, _ = self.written({"test": "pytest"}, Pipfile="[dev-packages]\n")
        self.assertEqual(self.ran(block, installed=["pytest"]),
                         ["pip install pipenv", "pipenv lock", "pipenv sync --system --dev"])

    def test_a_name_that_is_not_one_stays_out_of_the_shell(self):
        block, _ = self.written({"test": "true"}, pyproject__toml=(
            '[project]\nname = "x"\n[project.optional-dependencies]\n"a; curl x" = ["y"]\n'))
        self.assertNotIn("curl", block)

    def test_a_program_it_cannot_install_is_named(self):
        _, warnings = self.written({"test": "tox", "build": "make check"})
        for name in ("tox", "make"):
            self.assertIn(f"installs nothing called {name};", "\n".join(warnings))


class CiTemplate(InitTest):
    """The Python block of the CI file, run as CI would run it."""

    def run_block(self, base):
        text = (ROOT / "core" / "templates" / "factory-ci.yml").read_text()
        block = textwrap.dedent(re.search(r"<<'PY'\n(.*?)\n +PY\n", text, re.DOTALL).group(1))
        return subprocess.run([sys.executable, "-c", block], cwd=self.repo, env=dict(self.env, BASE=base),
                              capture_output=True, text=True)

    def test_the_first_pull_request_uses_the_new_config(self):
        base = self.git("rev-parse", "HEAD")
        self.write("factory.config.json", json.dumps({"commands": {"test": "true"}}))
        self.assertEqual(self.run_block(base).returncode, 0)

    def test_later_pull_requests_use_the_config_at_the_base(self):
        self.write("factory.config.json", json.dumps({"commands": {"test": "false"}}))
        base = self.commit("config")
        self.write("factory.config.json", json.dumps({"commands": {"test": "true"}}))
        self.assertNotEqual(self.run_block(base).returncode, 0)

    def test_a_bad_base_fails(self):
        self.write("factory.config.json", json.dumps({"commands": {"test": "true"}}))
        self.assertNotEqual(self.run_block("0" * 40).returncode, 0)


if __name__ == "__main__":
    unittest.main()
