"""Chromium 159 patch selection, replay and the per-launch identity contract."""
from __future__ import annotations

import collections
import contextlib
import importlib.util
import json
from pathlib import Path
import re
import shutil

import pytest

from tools import patch_selection as selection
from tools.tests.test_patch_selection import clone_repo

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = json.loads((ROOT / selection.MANIFEST159).read_bytes())
REVIEW = json.loads((ROOT / selection.REVIEW159).read_bytes())
LAUNCH = "patches/chromium159-additions/0272-persona-launch-switches.patch"


@pytest.fixture(scope="module", params=("windows", "macos", "linux"))
def repo159(tmp_path_factory, request):
    """One copy per platform; a test that changes a file puts it back."""
    repo = clone_repo(tmp_path_factory.mktemp(request.param))
    shutil.copy2(ROOT / selection.MANIFEST159, repo / selection.MANIFEST159)
    pins = repo / "build/ungoogled-revisions.psd1"
    platform = request.param
    prefix = selection.PLATFORMS[platform]
    values = {
        prefix + "ChromiumVersion": selection.VERSION159,
        prefix + "UngoogledVersion": selection.VERSION159 + "-1",
        prefix + "UngoogledCommit": selection.CORE159,
        "Ungoogled" + prefix + "Version": selection.PLATFORM159_VERSIONS[platform],
        "Ungoogled" + prefix + "Commit": selection.PLATFORM159_COMMITS[platform],
    }
    text = pins.read_text()
    for field, value in values.items():
        text, count = re.subn(rf'(?m)^(  {field} = )"[^"]+"', rf'\g<1>"{value}"', text)
        assert count == 1
    pins.write_text(text)
    (repo / f"CHROMIUM_{prefix.upper()}_VERSION").write_text(selection.VERSION159 + "\n")
    return repo, platform


def test_selection_is_the_reviewed_stack(repo159):
    repo, platform = repo159
    identity, patches = selection.select(repo, platform)
    replaced = {"patches/" + Path(entry["path"]).name: entry["path"] for entry in MANIFEST["overrides"]}
    expected = [replaced.get(entry["path"], entry["path"]) for entry in MANIFEST["base_patches"]]
    expected += [entry["path"] for entry in MANIFEST["platforms"][platform]["additions"]]
    assert [name for name, _ in patches] == expected
    assert len(patches) == selection.PATCH_COUNTS159[platform]
    chosen = identity["selection"]
    assert chosen["version"] == selection.VERSION159
    assert chosen["core_gitlink"] == chosen["core_commit"] == selection.CORE159
    assert chosen["platform_commit"] == selection.PLATFORM159_COMMITS[platform]
    old = json.loads((ROOT / selection.MANIFEST157).read_bytes())
    assert MANIFEST["base_patches"] == old["base_patches"]
    assert MANIFEST["base_series_sha256"] == old["base_series_sha256"]


@contextlib.contextmanager
def restored(path):
    raw = path.read_bytes()
    try:
        yield raw
    finally:
        path.unlink(missing_ok=True)
        path.write_bytes(raw)


@pytest.mark.parametrize("target", ["base", "override", "addition", "manifest", "review"])
@pytest.mark.parametrize("mutation", ["contents", "missing", "extra", "symlink"])
def test_changed_inputs_are_refused(repo159, target, mutation):
    repo, platform = repo159
    name = {"base": MANIFEST["base_patches"][0]["path"], "override": MANIFEST["overrides"][0]["path"],
            "addition": MANIFEST["platforms"][platform]["additions"][-1]["path"],
            "manifest": selection.MANIFEST159, "review": selection.REVIEW159}[target]
    path, extra = repo / name, repo / Path(name).parent / "9999-extra.patch"
    if mutation == "extra" and target in ("base", "manifest"):
        pytest.skip("the base and build directories hold files of other versions")
    with restored(path) as raw:
        try:
            if mutation == "contents":
                path.write_bytes(raw + b"\n")
            elif mutation == "missing":
                path.unlink()
            elif mutation == "extra":
                extra.write_text("unreviewed")
            else:
                path.unlink()
                path.symlink_to(ROOT / name)
            with pytest.raises(selection.SelectionError):
                selection.select(repo, platform)
        finally:
            extra.unlink(missing_ok=True)
    assert selection.select(repo, platform)


@pytest.mark.parametrize("field", ["UngoogledCommit", "UngoogledVersion"])
def test_other_pins_are_refused(repo159, field):
    repo, platform = repo159
    path = repo / "build/ungoogled-revisions.psd1"
    key = selection.PLATFORMS[platform] + field
    value = "0" * 40 if field.endswith("Commit") else selection.VERSION159 + "-9"
    with restored(path):
        path.write_text(re.sub(rf'(?m)^(  {key} = )"[^"]+"', rf'\g<1>"{value}"', path.read_text()))
        with pytest.raises(selection.SelectionError):
            selection.select(repo, platform)


def test_recorded_replay_matches_the_reviewed_manifest():
    verified = json.loads((ROOT / "patches/chromium159-verification/verified.json").read_bytes())
    assert verified["status"] == "verified"
    assert verified["manifest_sha256"] == selection.REVIEW159_SHA256
    assert {(c["platform"], c["domain_substituted"]): c["patch_count"] for c in verified["cases"]} == {
        (platform, substituted): count for platform, count in selection.PATCH_COUNTS159.items()
        for substituted in (False, True)}


def test_stack_replays_on_the_official_sources():
    spec = importlib.util.spec_from_file_location(
        "chromium159_verify", ROOT / "patches/chromium159-verification/verify.py")
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    report = verifier.verify()
    assert report == json.loads((ROOT / "patches/chromium159-verification/verified.json").read_bytes())


# The launch identity. These port the patch's arithmetic, so they show what its
# tables produce, not that the compiled browser does.
def added_lines():
    lines = (ROOT / LAUNCH).read_text().splitlines()
    return "\n".join(line[1:] for line in lines if line.startswith("+") and not line.startswith("+++"))


def table(name):
    body = re.search(re.escape(name) + r"\[\] = \{(.*?)\};", added_lines(), re.S)[1]
    return [tuple(map(int, pair)) for pair in re.findall(r'\{"(\d+)", "(\d+)"\}', body)]


def pick(seed, salt, size):
    mask = (1 << 64) - 1
    z = ((seed ^ salt) + 0x9E3779B97F4A7C15) & mask
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & mask
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & mask
    return (z ^ (z >> 31)) % size


def test_the_port_uses_the_constants_in_the_patch():
    code = added_lines()
    for constant in ("0x9E3779B97F4A7C15ULL", "0xBF58476D1CE4E5B9ULL", "0x94D049BB133111EBULL",
                     "0x6d616368696e65ULL", "0x73637265656eULL"):
        assert constant in code


@pytest.mark.parametrize("machines, screens, smallest", [
    ("kPcs", "kPcScreens", (1920, 1080)), ("kMacs", "kMacScreens", (1440, 900))])
def test_seeds_reach_every_identity_evenly(machines, screens, smallest):
    machines, screens = table(machines), table(screens)
    assert all(memory in (8, 16, 32) and 1 <= cores <= 128 for cores, memory in machines)
    # Windows sized for the fixed default must still fit.
    assert all(width >= smallest[0] and height >= smallest[1] for width, height in screens)
    seen = collections.Counter((machines[pick(seed, 0x6d616368696e65, len(machines))],
                                screens[pick(seed, 0x73637265656e, len(screens))])
                               for seed in range(1, 20001))
    assert len(seen) == len(set(machines)) * len(set(screens))
    expected = {pair: machines.count(pair[0]) * screens.count(pair[1]) / len(machines) / len(screens)
                for pair in seen}
    assert all(abs(count / 20000 - expected[pair]) < 0.02 for pair, count in seen.items())


def test_a_launch_without_a_seed_draws_again_after_a_relaunch():
    code = added_lines()
    drop = code.index("command_line->RemoveSwitch(key);")
    draw = code.index('if (!command_line->HasSwitch("fingerprint"))\n      command_line->AppendSwitch("fingerprint");')
    # What the last run drew goes first; only then is a bare --fingerprint added.
    assert drop < code.index("AppendSwitchASCII(kDrawn") < draw
    listed = code[code.index("std::vector<std::string> drawn;"):draw]
    for key in ("uxr-fingerprint-seed", "uxr-canvas-seed", "uxr-audio-seed", "uxr-hw-concurrency",
                "uxr-device-memory", "uxr-screen-width", "uxr-screen-height"):
        assert f'"{key}"' in listed
