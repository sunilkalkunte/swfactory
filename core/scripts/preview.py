#!/usr/bin/env python3
"""Start the app from the reviewed commit and give a link to test it.

    preview.py <id>

It refuses unless the gate says the change is ready to test. The command is "preview" in the config at
the base commit, with {port} where the port goes. It runs in a temporary checkout of the reviewed commit
until it is stopped. This is not a sandbox: the app runs with your permissions, as the tests do.

Exit codes: 0 stopped after giving a link, 1 no link.
"""
import os
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time

from common import AGENT_VARIABLES, FactoryError, git, load_config, main_root, read_json, run_dir, with_venv
from gate import evaluate

WAIT_SECONDS = 30
# Tokens and keys in the person's shell are not handed to the app. The agent markers stay, so that
# nothing the app runs looks as if a person started it.
KEPT = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE",
        "VIRTUAL_ENV", *AGENT_VARIABLES)


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def answers(address, port):
    try:
        with socket.create_connection((address, port), timeout=1):
            return True
    except OSError:
        return False


def outside_address():
    """This machine's address on its network, or None. Connecting a UDP socket sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
        except OSError:
            return None
        address = probe.getsockname()[0]
    return None if address.startswith("127.") else address


def wait_for(app, port):
    for _ in range(WAIT_SECONDS * 5):
        if app.poll() is not None:
            return None
        for address in ("127.0.0.1", "::1"):
            if answers(address, port):
                return address
        time.sleep(0.2)
    return None


def stop(app):
    """The command and everything it started."""
    for number in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(app.pid, number)
        except ProcessLookupError:
            break
        try:
            app.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    app.wait()


def remove(root, folder):
    if folder.exists():
        try:
            git(root, "worktree", "remove", "--force", str(folder))
        except FactoryError:
            shutil.rmtree(folder, ignore_errors=True)
    git(root, "worktree", "prune")


def serve(root, feature, command, result):
    folder = run_dir(root, feature) / "preview"
    remove(root, folder)  # left behind if an earlier preview was killed
    git(root, "worktree", "add", "--detach", str(folder), result["sha"])
    app = None
    try:
        port = free_port()
        env = with_venv(root, {name: os.environ[name] for name in KEPT if name in os.environ}, folder)
        env.update(PORT=str(port), PYTHONDONTWRITEBYTECODE="1")
        app = subprocess.Popen(command.replace("{port}", str(port)), shell=True, cwd=folder, env=env,
                               start_new_session=True)
        address = wait_for(app, port)
        if not address:
            mine = f"python3 {shlex.quote(os.path.abspath(__file__))} {feature}"
            raise FactoryError(f"the app did not answer on port {port}. If it needs a real terminal, run this "
                               f"in your own, from the repository root: {mine}")
        other = outside_address()
        if other and answers(other, port):
            raise FactoryError(f"the app also answers on {other}, so others on your network could open it. "
                               "Make the preview command listen on 127.0.0.1 only")
        host = f"[{address}]" if ":" in address else address
        print(f"\nTest link: http://{host}:{port}/\nReviewed commit: {result['sha']}")
        if result["reasons"]:
            print("A person must decide this change:")
            print("\n".join(f"- {reason}" for reason in result["reasons"]))
        if result["test"]["try"]:
            print("Check these yourself:")
            print("\n".join(f"- {item}" for item in result["test"]["try"]))
        print("Stop with Ctrl+C.", flush=True)
        app.wait()
    finally:
        if app:
            stop(app)
        remove(root, folder)


def interrupted(number, frame):
    raise KeyboardInterrupt


def main(argv):
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 1
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        root = main_root(".")
        result = evaluate(root, argv[0])
        if not result["test"]["ready"]:
            raise FactoryError("not ready to test: " + "; ".join(result["test"]["why_not"]))
        state = read_json(run_dir(root, argv[0]) / "run.json")
        merged = state.get("merged")
        if merged:
            if not (merged.get("identical") and merged.get("sha") == result["sha"]):
                raise FactoryError("what was merged could not be confirmed to be what was reviewed")
            print(f"Merged as {merged['commit']}, with the same files as the reviewed commit.")
        command = load_config(root, state["base"]).get("preview")
        if not (isinstance(command, str) and "{port}" in command):
            raise FactoryError('the config at the base commit has no "preview" command with {port} in it')
        serve(root, argv[0], command, result)
    except KeyboardInterrupt:
        pass
    except (FactoryError, ValueError, OSError) as error:
        print(f"No test link: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
