"""Carry a checkpoint of an earlier commit over appended patches, on real 159 sources."""
from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import append159_patches as tool
import apply_restored_patches as arp
import patch_selection
import platform_pins
import windows157_fresh as fresh
from windows_releases import WINDOWS157, WINDOWS159

REVIEW = json.loads((ROOT / patch_selection.REVIEW159).read_bytes())
FIXTURE = json.loads(gzip.decompress((ROOT / REVIEW["fixture"]["path"]).read_bytes()))
VERIFIED = json.loads((ROOT / "patches/chromium159-verification/verified.json").read_bytes())
FIX = "patches/chromium159-additions/0273-speech-voice-string-api.patch"
SPEECH = "third_party/blink/renderer/modules/speech/uxr_speech_synthesis.cc"


def digest(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture(scope="module")
def donor(tmp_path_factory):
    """The repository as it was before FIX and anything after it was appended."""
    repo = tmp_path_factory.mktemp("donor") / "repo"
    repo.mkdir()
    for name in ("patches", "build", "tools"):
        shutil.copytree(ROOT / name, repo / name, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    for path in ROOT.glob("CHROMIUM*VERSION"):
        shutil.copy2(path, repo / path.name)
    selector = repo / "tools/patch_selection.py"
    text = selector.read_text()
    dropped = set()
    for name, field in ((patch_selection.MANIFEST159, "platforms"), (patch_selection.REVIEW159, "additions")):
        path = repo / name
        before = digest(path.read_bytes())
        value = json.loads(path.read_bytes())
        for platform, entry in value[field].items():
            patches = entry["additions"] if field == "platforms" else entry
            index = [patch["path"] for patch in patches].index(FIX)
            dropped |= {patch["path"] for patch in patches[index:]}
            count = len(value["base_patches"]) + index
            del patches[index:]
            text = text.replace(f'"{platform}": {patch_selection.PATCH_COUNTS159[platform]}', f'"{platform}": {count}')
        path.write_text(json.dumps(value, indent=2) + "\n")
        text = text.replace(before, digest(path.read_bytes()))
    for name in dropped:
        (repo / name).unlink()
    selector.write_text(text)
    return repo


def checkpoint(work, donor, platform, arch, *, restored=False):
    """Source files of the donor's finished preparation, with its markers."""
    src = work / "src"
    core, tooling = work / "tooling/ungoogled-chromium", work / "tooling" / tool.TOOLING[platform]
    for path in (src, core, tooling):
        path.mkdir(parents=True)
    for name in [*FIXTURE["platform_source_files"][platform], "chrome/VERSION"]:
        path = src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(FIXTURE["files"][name], newline="")

    def apply(data):
        subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--no-index", "--whitespace=nowarn", "-"],
                       cwd=src, input=data, check=True, capture_output=True)
    for entry in FIXTURE["predecessors"]["core"] + FIXTURE["predecessors"][platform]:
        if (src / entry["target"]).exists() or "new file mode" in entry["text"][:400]:
            apply(entry["text"].encode())
    old, key = tool.donor(donor, platform, "windows" if platform == "windows" else "posix")
    (core / "chromium_version.txt").write_text(patch_selection.VERSION159 + "\n")
    (core / "domain_regex.list").write_text(FIXTURE["domain_regex"])
    listed = FIXTURE["domain_lists"][platform]
    ((tooling if platform == "windows" else core) / "domain_substitution.list").write_text(listed)
    if restored:
        rules = arp._rules(FIXTURE["domain_regex"].encode())
        for name in listed.splitlines():
            if (src / name).is_file():
                (src / name).write_text(arp._substitute((src / name).read_text(), rules), newline="")
        result = subprocess.run([sys.executable, str(donor / "tools/apply_restored_patches.py"), "--src", str(src),
                                 "--repo", str(donor), "--core", str(core), "--platform-tooling", str(tooling),
                                 "--platform", platform, "--patch-bin", "patch"], capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
    else:
        for patch in old["patches"]:
            apply((donor / patch["path"]).read_bytes())
    pins = platform_pins.load_pins(ROOT, platform)
    (src / tool.READY).write_text(tool.ready_key(platform, arch, pins, key) + "\n")
    if platform == "windows":
        (src / ".chromix-patches").write_text(key + "\r\n", newline="")
    return src


def final(platform, substituted):
    case, = [case for case in VERIFIED["cases"]
             if case["platform"] == platform and case["domain_substituted"] is substituted]
    return case["final"]


@pytest.mark.parametrize("platform,arch,restored", [
    ("linux", "x64", False), ("linux", "arm64", False), ("windows", "x64", False), ("macos", "arm64", True)])
def test_result_is_the_full_patch_stack(tmp_path, donor, platform, arch, restored):
    src = checkpoint(tmp_path, donor, platform, arch, restored=restored)
    names = final(platform, restored)
    before = {name: (src / name).stat().st_mtime_ns for name in names if (src / name).exists()}
    assert "voice.StartsWith(" in (src / SPEECH).read_text()
    report = tool.append(tmp_path, donor, ROOT, platform, arch)
    assert report["status"] == "appended" and FIX in report["appended"] and SPEECH in report["changed_files"]
    assert {name: digest((src / name).read_bytes()) if (src / name).exists() else None for name in names} == names
    # Ninja must rebuild the changed files and only those.
    changed = {name for name, stamp in before.items() if (src / name).stat().st_mtime_ns != stamp}
    assert changed == set(report["changed_files"]) & set(before)
    assert all((src / name).stat().st_mtime_ns > before[name] for name in changed)
    style = "windows" if platform == "windows" else "posix"
    key = patch_selection.preparation_key(ROOT, platform, style)
    assert (src / tool.READY).read_text().strip().endswith("|" + key)
    if platform == "windows":
        assert (src / ".chromix-patches").read_text().strip() == key
    assert not (src / arp.IN_PROGRESS).exists()
    # The same step is harmless for a checkpoint of the current commit.
    assert tool.append(tmp_path, ROOT, ROOT, platform, arch)["status"] == "unchanged"


def test_other_trees_are_refused(tmp_path, donor):
    src = checkpoint(tmp_path, donor, "linux", "x64")
    content = (src / SPEECH).read_bytes()

    def refused(message, arch="x64", previous=donor):
        with pytest.raises(ValueError, match=message):
            tool.append(tmp_path, previous, ROOT, "linux", arch)
    refused("source-ready marker", arch="arm64")
    refused("source-ready marker", previous=ROOT)
    (src / arp.IN_PROGRESS).touch()
    refused("interrupted")
    (src / arp.IN_PROGRESS).unlink()
    script = donor / "build/prepare-ungoogled.sh"
    original = script.read_bytes()
    try:
        script.write_bytes(original + b"#\n")
        refused("source preparation changed")
    finally:
        script.write_bytes(original)
    assert (src / SPEECH).read_bytes() == content
    (src / SPEECH).write_bytes(content.replace(b"voice.StartsWith(", b"voice.Other("))
    refused("does not apply")
    assert not (src / arp.IN_PROGRESS).exists()


def test_a_changed_earlier_patch_is_refused(tmp_path, donor, monkeypatch):
    checkpoint(tmp_path, donor, "linux", "x64")
    old, key = tool.donor(donor, "linux", "posix")
    old["patches"][-1] = dict(old["patches"][-1], sha256="0" * 64)
    monkeypatch.setattr(tool, "donor", lambda *args: (old, key))
    with pytest.raises(ValueError, match="an earlier patch changed"):
        tool.append(tmp_path, donor, ROOT, "linux", "x64")


def test_windows_takes_159_checkpoints_of_earlier_main_commits_only():
    old, new = "a" * 40, "b" * 40

    class Client:
        def __init__(self, release, branch):
            self.run = {"id": 7, "head_sha": old, "head_branch": branch, "status": "completed", "run_attempt": 1,
                        "event": "workflow_dispatch",
                        "path": f".github/workflows/build-win-x64-{release.major}-fresh.yml",
                        "repository": {"full_name": "o/r"}, "head_repository": {"full_name": "o/r"}}
            self.label, self.major = release.label, release.major

        def get(self, path):
            return self.run

        def items(self, path, key):
            if key == "artifacts":
                return [{"name": f"win-x64-{self.major}-tree-s1-attempt-1-part1", "expired": False, "size_in_bytes": 5,
                         "digest": "sha256:" + "c" * 64, "workflow_run": {"id": 7, "head_sha": old}}]
            steps = ["Ensure build tree snapshot", *(f"Upload tree part {n}" for n in range(1, 5))]
            return [{"name": f"{self.label} x64 stage 1", "status": "completed", "head_sha": old, "run_id": 7,
                     "run_attempt": 1, "steps": [{"name": name, "conclusion": "success"} for name in steps]}]

    found = fresh.latest_snapshot(Client(WINDOWS159, "main"), "o/r", 7, "x64", new, WINDOWS159)
    assert (found["head_sha"], found["stage"]) == (old, 1)
    for release, branch in ((WINDOWS159, "topic"), (WINDOWS157, "main")):
        with pytest.raises(ValueError, match="producer identity"):
            fresh.latest_snapshot(Client(release, branch), "o/r", 7, "x64", new, release)


def test_workflows_run_the_step_before_compiling():
    posix = (ROOT / ".github/workflows/build-posix-github.yml").read_text()
    restore = posix.index("bash build/posix/restore-snapshot.sh \"$RESTORE\" \"$WORK\"")
    assert restore < posix.index("tools/append159_patches.py") < posix.index("- name: Run stage 1\n")
    for arch in ("x64", "arm64"):
        text = (ROOT / f".github/workflows/build-win-{arch}-159-fresh.yml").read_text()
        assert text.count("append159_patches.py") == 1
        assert text.index("append159_patches.py") < text.index("- name: Run stage 1\n")
        assert "append159" not in (ROOT / f".github/workflows/build-win-{arch}-github.yml").read_text()
