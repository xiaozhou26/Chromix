"""Chromium 159 source pins and the build routes that depend on them."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import macos_restored_generators as mac
import platform_pins
import linux159_tools as linux_tools
import windows157_fresh as fresh
import windows157_tools as windows_tools
from tools import patch_selection as selection
from windows_releases import WINDOWS157, WINDOWS159


@pytest.mark.parametrize("platform", ["windows", "macos", "linux"])
def test_repository_is_pinned_to_the_reviewed_release(platform):
    pins = platform_pins.load_pins(ROOT, platform)
    prefix = "Ungoogled" + selection.PLATFORMS[platform]
    assert pins["ChromiumVersion"] == selection.VERSION159
    assert pins["UngoogledCommit"] == selection.CORE159
    assert pins[prefix + "Commit"] == selection.PLATFORM159_COMMITS[platform]
    assert pins[prefix + "Version"] == selection.PLATFORM159_VERSIONS[platform]


def test_release_identities_agree():
    assert (WINDOWS159.version, WINDOWS159.core, WINDOWS159.windows) == (
        selection.VERSION159, selection.CORE159, selection.PLATFORM159_COMMITS["windows"])
    assert mac.PINS159 == (
        selection.VERSION159, selection.CORE159, selection.PLATFORM159_COMMITS["macos"])


def test_macos_recognises_the_159_typescript_package(tmp_path, monkeypatch):
    root = tmp_path / mac.package_path("node-typescript157")
    root.mkdir(parents=True)
    (root / "package.json").write_text("{}")
    with pytest.raises(ValueError, match="unknown macOS generator package"):
        mac.package_identity(tmp_path, "node-typescript157", pins=mac.PINS159)
    tree = mac.tree_digest([["package.json", (root / "package.json").stat().st_mode & 0o7777, mac.sha256(b"{}")]])
    monkeypatch.setattr(mac, "NODE_TYPESCRIPT159_OFFICIAL",
                        {**mac.NODE_TYPESCRIPT159_OFFICIAL, "files": 1, "tree_sha256": tree})
    found = mac.package_identity(tmp_path, "node-typescript157", pins=mac.PINS159)
    assert found["variant"] == "chromium159-official-patched-pruned-domains"
    with pytest.raises(ValueError, match="unknown macOS generator package"):
        mac.package_identity(tmp_path, "node-typescript157", pins=mac.PINS157)
    # Without the pins a check silently compares with the 157 package.
    source = Path(mac.__file__).read_text()
    calls = re.findall(r"(?<!def )package_identity\(.*", source)
    assert calls and all("pins=pins" in call for call in calls)


@pytest.mark.parametrize("arch", ["x64", "arm64"])
def test_windows_source_build_prepares_and_resumes(tmp_path, arch):
    fresh.initialize(ROOT, tmp_path, arch, resume=False, release=WINDOWS159)
    receipt = json.loads((tmp_path / WINDOWS159.receipt).read_text())
    assert receipt == fresh.identity(arch, WINDOWS159)
    assert (receipt["chromium_version"], receipt["arch"], receipt["host"]) == (selection.VERSION159, arch, "x64")
    (tmp_path / "src").mkdir(exist_ok=True)
    text = fresh.overlay(ROOT, tmp_path, arch, WINDOWS159).read_text()
    assert 'chrome_pgo_phase = 2' in text and 'host_cpu = "x64"' in text
    other = "arm64" if arch == "x64" else "x64"
    with pytest.raises(ValueError, match="identity mismatch"):
        fresh.initialize(ROOT, tmp_path, other, resume=True, release=WINDOWS159)


def test_windows_157_recipe_refuses_the_159_pins(tmp_path):
    with pytest.raises(ValueError, match="exact official source pins"):
        fresh.initialize(ROOT, tmp_path, "x64", resume=False, release=WINDOWS157)
    with pytest.raises(ValueError, match="exact source pins"):
        windows_tools.checked_pins(ROOT, WINDOWS157)
    windows_tools.checked_pins(ROOT, WINDOWS159)


@pytest.mark.parametrize("arch, target", [("x64", "win64"), ("arm64", "win-arm64")])
def test_windows_profile_must_be_the_tags(tmp_path, arch, target):
    path = tmp_path / f"chrome/build/{target}.pgo.txt"
    path.parent.mkdir(parents=True)
    path.write_text(WINDOWS157.pgo[arch] + "\n")
    with pytest.raises(ValueError, match="Chromium159 tag"):
        fresh.profile(tmp_path, arch, WINDOWS159)


def linux_build(tmp_path, arch, machine="x86_64", **env):
    """Run build.sh on a pretend host. Every case here must stop before it creates anything."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uname = bin_dir / "uname"
    uname.write_text(f'#!/bin/sh\n[ "$1" = -m ] && echo {machine} || echo Linux\n')
    uname.chmod(0o755)
    work = tmp_path / "work"
    clean = {k: v for k, v in os.environ.items() if not k.startswith("CHROMIX_")}
    result = subprocess.run(["bash", str(ROOT / "build/build.sh"), str(work), arch],
                            env={**clean, "PATH": f"{bin_dir}:{os.environ['PATH']}", **env},
                            capture_output=True, text=True, timeout=30)
    assert not work.exists()
    return result


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX build script")
@pytest.mark.parametrize("arch", ["x64", "arm64"])
def test_linux_refuses_the_upstream_cache(tmp_path, arch):
    result = linux_build(tmp_path, arch, CHROMIX_USE_UPSTREAM_CACHE="1")
    assert result.returncode == 2 and "builds from source" in result.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX build script")
def test_linux_needs_an_x64_host(tmp_path):
    result = linux_build(tmp_path, "arm64", machine="aarch64")
    assert result.returncode == 2 and "x64 build host" in result.stderr


def test_linux_uses_chromiums_own_crubit(tmp_path):
    script = (ROOT / "build/build.sh").read_text()
    ours = re.search(r"printf '(rust_crubit_root.*?)' >", script)[1].replace("\\n", "\n")
    upstream = tmp_path / "flags.linux.gn"
    upstream.write_text('use_sysroot=true\nrust_crubit_root="//third_party/rust-toolchain/crubit/"\n'
                        'added_rust_stdlib_libs=["addr2line", "adler2", "gimli", "miniz_oxide"]\n')
    (tmp_path / "ours.gn").write_text(ours)
    output = tmp_path / "args.gn"
    subprocess.run([sys.executable, str(ROOT / "tools/merge_gn_args.py"), str(output),
                    str(upstream), str(ROOT / "build/args.gn"), str(tmp_path / "ours.gn")], check=True, timeout=30)
    values = dict(re.findall(r"(?m)^(\w+)\s*=\s*(.+)$", output.read_text()))
    assert values["rust_crubit_root"] == '"//third_party/rust-toolchain"'
    assert values["added_rust_stdlib_libs"] == "[]"
    assert values["use_sysroot"] == "true"


def test_linux_tools_are_pinned_and_wired_into_the_build(tmp_path, monkeypatch):
    source = json.loads((ROOT / "build/linux/157.0.8103.78/source.json").read_text())["downloads"]
    assert (linux_tools.TYPESCRIPT, linux_tools.ESBUILD_PACKAGE) == (source["tsgo"], source["esbuild"])
    build = (ROOT / "build/build.sh").read_text()
    assert build.index("tools/linux159_tools.py") < build.index("sudo ln -sfn") < build.index("domain_substitution.py")
    for relative in (linux_tools.TSC, linux_tools.ESBUILD):
        assert ":" + relative in build

    monkeypatch.setattr(linux_tools.packages, "download", lambda *_: pytest.fail("downloaded"))
    for relative in linux_tools.PROGRAMS:
        path = tmp_path / relative
        path.parent.mkdir(parents=True)
        path.write_bytes(b"other")
        path.chmod(0o755)
    with pytest.raises(ValueError, match="unexpected Linux159 host tool"):
        linux_tools.prepare(tmp_path, tmp_path / "cache")
    monkeypatch.setattr(linux_tools, "PROGRAMS", dict.fromkeys(
        linux_tools.PROGRAMS, linux_tools.packages.file_hash(path)))
    linux_tools.prepare(tmp_path, tmp_path / "cache")
