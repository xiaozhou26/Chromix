#!/usr/bin/env python3
"""Carry a Chromium 159 checkpoint forward over patches appended after it was made.

The checkpoint's own commit states which patches its tree holds. They must be an
unchanged prefix of the current list, with the same pins and preparation inputs;
only the remaining patches are applied. Every other file keeps its time stamp, so
Ninja rebuilds what the new patches touch. prepare-ungoogled and
verify_patch_stack.py still check the result as they do for every stage.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import apply_restored_patches as arp
import patch_selection
import platform_pins

READY = ".chromix-source-ready"
INPUTS = {"posix": ("build/prepare-ungoogled.sh", "build/apply-patches.sh"),
          "windows": ("build/windows/prepare-ungoogled.ps1",)}
COMMIT = {"linux": "UngoogledLinuxCommit", "macos": "UngoogledMacOSCommit", "windows": "UngoogledWindowsCommit"}
TOOLING = {"linux": "ungoogled-chromium-portablelinux", "macos": "ungoogled-chromium-macos",
           "windows": "ungoogled-chromium-windows"}


class AppendError(ValueError):
    pass


def require(condition, message: str) -> None:
    if not condition:
        raise AppendError(message)


def donor(repo: Path, platform: str, style: str) -> tuple[dict, str]:
    """Selection and key of the checkpoint's commit, from that commit's own selector."""
    def run(*options):
        result = subprocess.run([sys.executable, str(repo / "tools/patch_selection.py"), "--repo", str(repo),
                                 "--platform", platform, *options], capture_output=True, text=True, timeout=120)
        require(result.returncode == 0, "checkpoint patch selection failed: " + result.stderr.strip())
        return result.stdout.strip()
    return json.loads(run("--json")), run("--key", style)


def payload(repo: Path) -> dict:
    root = repo / arp.LITE
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def ready_key(platform: str, arch: str, pins: dict, key: str) -> str:
    if platform == "windows":
        return "|".join((pins["ChromiumVersion"], pins["UngoogledCommit"], pins[COMMIT[platform]], key))
    return "|".join((platform, arch, pins["ChromiumVersion"], pins["UngoogledCommit"], pins[COMMIT[platform]], key))


def marker(src: Path, name: str) -> str:
    path = src / name
    require(path.is_file() and not path.is_symlink(), "checkpoint marker is missing: " + name)
    return path.read_text(encoding="ascii").strip()


def patched(src: Path, patches: list[tuple[str, bytes]], listed: set[str], rules: list) -> dict[str, tuple]:
    """Apply the patches to copies outside SRC; return new content and mode per file."""
    environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    with tempfile.TemporaryDirectory(prefix="chromix-append-") as temporary:
        stage = Path(temporary).resolve()
        require(not stage.is_relative_to(src), "temporary directory must be outside the source tree")
        environment.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                           GIT_CEILING_DIRECTORIES=str(stage.parent))
        modes = {}
        for name, raw in patches:
            data, entries = arp.transform_patch(raw, listed, rules)
            for target, _, mode in entries:
                if target in modes:
                    continue
                path = arp._path(src, target)
                modes[target] = mode or 0o644
                if path.exists():
                    copy = stage / target
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    copy.write_bytes(path.read_bytes())
                    modes[target] = stat.S_IMODE(path.stat().st_mode)
            result = subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--no-index",
                                     "--whitespace=nowarn", "-"], cwd=stage, input=data, env=environment,
                                    capture_output=True, timeout=60)
            require(result.returncode == 0, f"appended patch does not apply: {name}\n"
                    + result.stderr.decode(errors="replace"))
        return {target: ((stage / target).read_bytes() if (stage / target).exists() else None, mode)
                for target, mode in modes.items()}


def append(work: Path, previous: Path, repo: Path, platform: str, arch: str) -> dict:
    work, previous, repo = (Path(path).resolve() for path in (work, previous, repo))
    src = work / "src"
    style = "windows" if platform == "windows" else "posix"
    pins = platform_pins.load_pins(repo, platform)
    require(pins["ChromiumVersion"] == patch_selection.VERSION159, "only Chromium 159 checkpoints can be carried forward")
    require(platform_pins.load_pins(previous, platform) == pins, "checkpoint has different source pins")
    for name in INPUTS[style]:
        require((previous / name).read_bytes().replace(b"\r\n", b"\n")
                == (repo / name).read_bytes().replace(b"\r\n", b"\n"), "source preparation changed: " + name)
    require(payload(previous) == payload(repo), "lite source payload changed")
    require(patch_selection.source_version(src) == pins["ChromiumVersion"], "checkpoint source has another version")
    for name in (arp.IN_PROGRESS, ".chromix-patch-in-progress", ".chromix-layer-in-progress",
                 ".chromix-domain-substitution-in-progress"):
        require(not (src / name).exists(), "checkpoint was interrupted during preparation: " + name)

    old, old_key = donor(previous, platform, style)
    selected, patches = patch_selection.select(repo, platform)
    key = patch_selection.preparation_key(repo, platform, style)
    count = len(old["patches"])
    require(selected["patches"][:count] == old["patches"],
            "an earlier patch changed; only appended patches can be carried forward")
    require(marker(src, READY) == ready_key(platform, arch, pins, old_key), "source-ready marker is not the checkpoint's")
    if platform == "windows":
        require(marker(src, ".chromix-patches") == old_key, "patch marker is not the checkpoint's")
    added = patches[count:]
    report = {"platform": platform, "arch": arch, "appended": [name for name, _ in added], "changed_files": []}
    if old_key == key:
        return dict(report, status="unchanged")

    listed, rules, restored = set(), [], src / arp.MARKER
    core, tooling = work / "tooling/ungoogled-chromium", work / "tooling" / TOOLING[platform]
    if restored.exists():
        identity, transformed, lite = arp._load(repo, core, tooling, platform)
        saved = json.loads(restored.read_bytes())
        before = saved["identity"]
        require(before["series"]["patches"] == old["patches"], "restored source holds other patches")
        require({name: value for name, value in before.items() if name not in ("series", "selection")}
                == {name: value for name, value in identity.items() if name not in ("series", "selection")},
                "restored source used other preparation inputs")
        names = set(lite) | {entry[0] for _, _, entries in transformed[:count] for entry in entries}
        require(arp._completed(src, before, names), "restored source is incomplete")
    if restored.exists() or (src / ".chromix-domain-substituted").exists():
        rules = arp._rules(arp._read(core, "domain_regex.list"))
        lists = arp._read(tooling if platform == "windows" else core, "domain_substitution.list")
        listed = {arp._relative(line) for line in lists.decode("utf-8").splitlines() if line}

    results = patched(src, added, listed, rules)
    (src / arp.IN_PROGRESS).write_text("appending patches to a checkpoint\n", encoding="ascii")
    for target, (data, mode) in sorted(results.items()):
        path = arp._path(src, target)
        if data is None:
            path.unlink(missing_ok=True)
        elif not path.exists() or path.read_bytes() != data:
            path.parent.mkdir(parents=True, exist_ok=True)
            newest = path.stat().st_mtime_ns + 1_000_000_000 if path.exists() else 0
            arp._atomic_write(path, data, mode, max(time.time_ns(), newest))
        report["changed_files"].append(target)
    if restored.exists():
        outputs = dict(saved["outputs"], **{target: arp._sha(data) if data is not None else None
                                            for target, (data, _) in results.items()})
        arp._atomic_write(restored, arp._json({"schema_version": arp.SCHEMA, "identity": identity,
                                               "identity_sha256": arp._sha(arp._json(identity)), "outputs": outputs}))
    if platform == "windows":
        for name in (".chromix-patches", ".chromix-patch-selection"):
            arp._atomic_write(src / name, (key + "\n").encode())
    arp._atomic_write(src / READY, (ready_key(platform, arch, pins, key) + "\n").encode())
    (src / arp.IN_PROGRESS).unlink()
    if restored.exists():
        arp.run_apply(src, repo, core, tooling, platform, "patch", check=True)
    return dict(report, status="appended")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--previous-repo", type=Path, required=True, help="checkout of the checkpoint's commit")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--platform", choices=tuple(TOOLING), required=True)
    parser.add_argument("--arch", choices=("x64", "arm64"), required=True)
    args = parser.parse_args()
    try:
        report = append(args.workdir, args.previous_repo, args.repo, args.platform, args.arch)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"checkpoint cannot be carried forward: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
