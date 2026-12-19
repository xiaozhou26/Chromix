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

# These recoveries accept only the exact build files of LAST157, or belong to workflows
# removed since, so their tests run on that commit.
FROZEN = {
    "test_macos157_arm64_stage5_resume": None,
    "test_macos157_x64_stage6_resume": None,
    "test_linux157_arm64_pvt_link": {
        "test_binding_rejects_each_profile_identity_drift",
        "test_parent_review_is_required"},
    "test_linux157_upload": {
        "test_generated_all_stages_match_and_native_gates_unchanged"},
    "test_linux157_x64_storage": {
        "test_parent_review_is_required_before_profile_switch",
        "test_profile_binding_rejects_each_identity_change"},
    "test_reverify_windows157_arm64": {
        "test_workflow_cannot_build_publish_or_select_latest"},
    "test_windows157_sdk_probe": {
        "test_probe_workflow_is_manual_small_and_always_uploads_whole_diagnostics"},
    "test_windows157_arm64_compiled_resume": {
        "test_exact_approved_sdk_transition_without_cold_reprepare",
        "test_full_arm_transaction_keeps_cache_receipts_pgo_outputs_and_three_source_edits",
        "test_real_arm_receipt_all232_preimages_and235_roundtrip_preserve_crlf",
        "test_scoped_windows_recipe_rejects_windows_change_but_not_linux_metadata"},
    "test_windows157_compiled_resume": {
        "test_exact_sdk_and_packing_transitions_preserve_source_recipe",
        "test_full_compiled_transaction_preserves_pgo_gn_objects_and_commits235",
        "test_recovery_orchestration_pins_and_historical_workflows_are_exact"},
}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


@cache
def repo157() -> Path:
    temporary = tempfile.TemporaryDirectory(prefix="chromix157-")
    atexit.register(temporary.cleanup)
    repo = Path(temporary.name).resolve() / "repo"
    # A clone would leave out a commit that CI fetched on its own into a shallow checkout.
    git(ROOT, "init", "--quiet", str(repo))
    objects = Path(git(ROOT, "rev-parse", "--path-format=absolute", "--git-path", "objects").strip())
    (repo / ".git/objects/info/alternates").write_text(f"{objects}\n")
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
    frozen = FROZEN.get(request.module.__name__.rpartition(".")[2], ())
    if frozen is None or request.node.originalname in frozen:
        pytest.skip(f"run this test on a checkout of {LAST157}")
    repo = repo157()
    if getattr(request.module, "ROOT", None) == ROOT:
        monkeypatch.setattr(request.module, "ROOT", repo)
    # The tests of older releases they share take their pins from this module.
    restore = sys.modules.get("tools.restore_upstream_cache")
    if restore is not None and restore.REPO == ROOT:
        monkeypatch.setattr(restore, "REPO", repo)
