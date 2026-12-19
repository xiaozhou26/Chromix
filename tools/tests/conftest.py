"""Run the Chromium 157 tests against the 157 pins.

Those tests read the repository's pinned versions, which have moved on. They get
a copy of the repository that holds today's tools with the pins of the last 157
commit, so they still show that the current code handles 157.
"""
from __future__ import annotations

import atexit
from functools import cache
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import pytest

ROOT = Path(__file__).resolve().parents[2]
LAST157 = "7fda8b8d84632bdcc142283d35966c1fa3558d9c"
PINS = {"CHROMIUM_VERSION", "CHROMIUM_LINUX_VERSION", "CHROMIUM_MACOS_VERSION", "CHROMIUM_WINDOWS_VERSION",
        "UNGOOGLED_VERSION", "UNGOOGLED_WINDOWS_VERSION", "build/ungoogled-revisions.psd1",
        "build/upstream-cache.json", "build/versions.txt"}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


@cache
def repo157() -> Path:
    temporary = tempfile.TemporaryDirectory(prefix="chromix157-")
    atexit.register(temporary.cleanup)
    repo = Path(temporary.name).resolve() / "repo"
    git(ROOT, "clone", "--quiet", "--shared", "--no-checkout", str(ROOT), str(repo))
    git(repo, "update-ref", "--no-deref", "HEAD", git(ROOT, "rev-parse", LAST157 + "^{commit}").strip())
    git(repo, "reset", "--quiet")
    git(repo, "checkout", "--", *sorted(PINS), "build", "patches", "tools", "sdk", ".github", "assets/fonts")
    changed = git(ROOT, "diff", "--name-only", "--no-renames", "--diff-filter=d", LAST157, "--", "build", "tools", "sdk", ".github")
    added = git(ROOT, "ls-files", "--others", "--exclude-standard", "--", "build", "tools", "sdk", ".github")
    for name in set(changed.splitlines() + added.splitlines()) - PINS:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, repo / name)
    return repo


@pytest.fixture(autouse=True)
def chromium157_repository(request, monkeypatch):
    if "157" not in request.module.__name__:
        return
    repo = repo157()
    if getattr(request.module, "ROOT", None) == ROOT:
        monkeypatch.setattr(request.module, "ROOT", repo)
    # The tests of older releases they share take their pins from this module.
    restore = sys.modules.get("tools.restore_upstream_cache")
    if restore is not None and restore.REPO == ROOT:
        monkeypatch.setattr(restore, "REPO", repo)
