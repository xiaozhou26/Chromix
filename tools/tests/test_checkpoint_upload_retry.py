"""A checkpoint upload that breaks off once must not cost the stage."""
from pathlib import Path
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]

from tools import validate_posix_snapshot as posix
import windows157_fresh as fresh
from windows_releases import WINDOWS159

SHA = "a" * 40
REPO = "o/r"
POSIX_PREFIX, WINDOWS_PREFIX = "chromix-mac-arm64-tree-s3-attempt-1-part", "win-x64-159-tree-s3-attempt-1-part"


def test_every_part_is_uploaded_again_after_a_failure():
    for name, jobs in (("build-posix-github", 8), ("build-win-x64-159-fresh", 12), ("build-win-arm64-159-fresh", 12)):
        workflow = yaml.safe_load((ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf-8"))
        checked = 0
        for job in workflow["jobs"].values():
            steps = job.get("steps", [])
            names = [step.get("name", "") for step in steps]
            if "Upload tree part 1" not in names:
                continue
            checked += 1
            for part in range(1, 5):
                index = names.index(f"Upload tree part {part}")
                first, retry = steps[index:index + 2]
                assert (first["id"], first["continue-on-error"]) == (f"tree_part_{part}", True)
                assert retry["name"] == f"Retry upload of tree part {part}"
                assert retry["if"] == f"${{{{ !cancelled() && steps.tree_part_{part}.outcome == 'failure' }}}}"
                # The retry fails the job, except after a finished macOS build.
                assert "finished == 'true'" in str(retry.get("continue-on-error", "finished == 'true'"))
                assert retry["with"] == {**first["with"], "name": first["with"]["name"] + "-retry"}
        assert checked == jobs


class Client:
    """One stage whose second part was uploaded again."""

    def __init__(self, prefix, retry="success", second="2-retry"):
        self.windows = prefix == WINDOWS_PREFIX
        workflow = "build-win-x64-159-fresh" if self.windows else "build-macos-arm64"
        self.run = {"id": 7, "head_sha": SHA, "head_branch": "main", "status": "completed", "run_attempt": 1,
                    "event": "workflow_dispatch", "path": f".github/workflows/{workflow}.yml",
                    "repository": {"full_name": REPO}, "head_repository": {"full_name": REPO}}
        results = {"Ensure build tree snapshot" if self.windows else "Verify handoff snapshot": "success"}
        for part in range(1, 5):
            results[f"Upload tree part {part}"] = "success"
            results[f"Retry upload of tree part {part}"] = retry if part == 2 else "skipped"
        self.jobs = [{"id": 9, "status": "completed", "head_sha": SHA, "run_id": 7, "run_attempt": 1,
                      "name": f"{WINDOWS159.label} x64 stage 3" if self.windows else "b / macos-arm64 stage 3 (resume)",
                      "steps": [{"name": name, "conclusion": result} for name, result in results.items()]}]
        self.artifacts = [{"id": number, "name": prefix + suffix, "expired": False, "size_in_bytes": 5,
                           "digest": "sha256:" + "c" * 64, "workflow_run": {"id": 7, "head_sha": SHA}}
                          for number, suffix in enumerate(("1", second), 1) if suffix]

    def get(self, path):
        return self.run

    def items(self, path, key):
        return self.artifacts if key == "artifacts" else self.jobs


def selected(client):
    if client.windows:
        return fresh.latest_snapshot(client, REPO, 7, "x64", SHA, WINDOWS159)["artifacts"]
    return posix.validate(client, REPO, 7, 3, 1, "arm64", [item["id"] for item in client.artifacts])["artifacts"]


@pytest.mark.parametrize("prefix", (POSIX_PREFIX, WINDOWS_PREFIX))
def test_a_repeated_part_is_used(prefix):
    assert [item["id"] for item in selected(Client(prefix))] == [1, 2]


@pytest.mark.parametrize("prefix", (POSIX_PREFIX, WINDOWS_PREFIX))
@pytest.mark.parametrize("retry, second", [
    ("failure", None),        # both uploads failed: the remaining parts look complete
    ("failure", "2-retry"),
    ("cancelled", None),
    ("skipped", "2-retry"),   # an artifact no retry produced
])
def test_an_incomplete_checkpoint_is_refused(prefix, retry, second):
    with pytest.raises(ValueError):
        selected(Client(prefix, retry, second))


@pytest.mark.parametrize("prefix", (POSIX_PREFIX, WINDOWS_PREFIX))
def test_the_same_part_twice_is_refused(prefix):
    client = Client(prefix)
    client.artifacts.append(dict(client.artifacts[1], id=3, name=prefix + "2"))
    with pytest.raises(ValueError):
        selected(client)
