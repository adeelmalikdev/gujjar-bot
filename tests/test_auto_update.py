"""Runs deploy/auto-update.sh against a local repository, with stand-ins for systemctl and install.sh."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "deploy" / "auto-update.sh"

pytestmark = pytest.mark.skipif(not (shutil.which("bash") and shutil.which("git")), reason="needs bash and git")

# The bot's state is files in $BOT: pid, active, restarts.
SYSTEMCTL = """#!/bin/bash
case "$*" in
    *MainPID*) cat "$BOT/pid" ;;
    *NRestarts*) cat "$BOT/restarts" ;;
    is-active*) [ "$(cat "$BOT/active")" = yes ] ;;
esac
"""

# Behaves as gujjarbot/mode says: good, crash (at once), crash-later, or no-install.
INSTALL = """#!/bin/bash
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
mode=$(cat "$root/gujjarbot/mode")
echo "$mode" >>"$BOT/installs"
[ "$mode" != no-install ] || exit 1
echo $(($(cat "$BOT/pid") + 1)) >"$BOT/pid"
echo 0 >"$BOT/restarts"
if [ "$mode" = crash ]; then echo no >"$BOT/active"; exit 1; fi
echo yes >"$BOT/active"
[ "$mode" != crash-later ] || echo 1 >"$BOT/restarts"
git -C "$root" rev-parse HEAD >"$STATE_DIRECTORY/installed"
"""


class Server:
    def __init__(self, path: Path):
        self.repo, self.state, self.bot = path / "repo", path / "state", path / "bot"
        bin_dir = path / "bin"
        for folder in (self.repo / "deploy", self.repo / "gujjarbot", self.state, self.bot, bin_dir):
            folder.mkdir(parents=True)
        (bin_dir / "systemctl").write_text(SYSTEMCTL)
        (bin_dir / "systemctl").chmod(0o755)
        (self.repo / "deploy" / "install.sh").write_text(INSTALL)
        for name, value in {"pid": "100", "active": "yes", "restarts": "0"}.items():
            (self.bot / name).write_text(value)
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "REPO": str(self.repo),
            "STATE_DIRECTORY": str(self.state),
            "SETTLE_SECONDS": "0",
            "BOT": str(self.bot),
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        self.git("init", "--quiet", "--initial-branch=main")
        self.first = self.merge("good")
        (self.state / "installed").write_text(self.first)

    def git(self, *args: str) -> str:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        command = ["git", "-C", str(self.repo), *identity, *args]
        return subprocess.run(command, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def merge(self, mode: str, file: str = "gujjarbot/code.py") -> str:
        (self.repo / "gujjarbot" / "mode").write_text(mode)
        with (self.repo / file).open("a") as changed:
            changed.write("# changed\n")
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", mode)
        return self.git("rev-parse", "HEAD")

    def check(self) -> int:
        return subprocess.run(["bash", str(SCRIPT)], env=self.env, capture_output=True, text=True).returncode

    @property
    def installs(self) -> list[str]:
        log = self.bot / "installs"
        return log.read_text().split() if log.exists() else []

    @property
    def installed(self) -> str:
        return (self.state / "installed").read_text().strip()


@pytest.fixture
def server(tmp_path: Path) -> Server:
    return Server(tmp_path)


def test_nothing_new_does_nothing(server):
    assert server.check() == 0
    assert server.installs == []


def test_new_code_is_installed_once(server):
    new = server.merge("good")
    assert server.check() == 0
    assert server.check() == 0
    assert server.installs == ["good"]
    assert server.installed == new


def test_unknown_installed_version_is_replaced(server):
    (server.state / "installed").unlink()
    assert server.check() == 0
    assert server.installed == server.first


@pytest.mark.parametrize("file", ["README.md", "deploy/LAUNCH.md", "test_new.py"])
def test_documents_and_tests_do_not_restart_the_bot(server, file):
    new = server.merge("good", file)
    assert server.check() == 0
    assert server.installs == []
    assert server.installed == new


@pytest.mark.parametrize("mode", ["crash", "crash-later"])
def test_crashing_version_is_rolled_back_and_not_retried(server, mode):
    server.merge(mode)
    assert server.check() == 1
    assert server.installs == [mode, "good"]
    assert server.installed == server.first
    assert (server.bot / "active").read_text().strip() == "yes"
    assert server.check() == 0
    assert server.installs == [mode, "good"]


def test_fix_after_a_crash_is_installed(server):
    server.merge("crash")
    server.check()
    fixed = server.merge("good")
    assert server.check() == 0
    assert server.installed == fixed


def test_failed_install_leaves_the_bot_alone_and_retries_after_an_hour(server):
    server.merge("no-install")
    assert server.check() == 1
    assert (server.bot / "pid").read_text() == "100"
    assert server.check() == 0
    assert server.installs == ["no-install"]
    marker = server.state / "retry-later"
    an_hour_ago = marker.stat().st_mtime - 3700
    os.utime(marker, (an_hour_ago, an_hour_ago))
    assert server.check() == 1
    assert server.installs == ["no-install", "no-install"]
