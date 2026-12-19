#!/usr/bin/env python3
"""Select authenticated version/platform overrides without changing legacy stacks."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

try:
    from .platform_pins import PLATFORMS, load_pins, load_shared_pins
except ImportError:
    from platform_pins import PLATFORMS, load_pins, load_shared_pins

VERSION = "154.0.8037.97"
CORE = "37085e47cf580c815a30402917d350ce97399ded"
MACOS154_CORE = "3e46b13825f808f0886e484d44532372655e5fe4"
MACOS154_ADDITIONS_ROOT = "patches/chromium154-macos"
MACOS154_ADDITIONS_MANIFEST = "build/patch-additions-macos154.json"
MACOS154_ADDITIONS_SHA256 = "be73565822a8b4177e63ea16d6e5936d263fed0fbf011366b3fcda4ec7b9a8bd"
PLATFORM_COMMITS = {
    "windows": "f03c33d7974af5b40f25b01984ded8418d60fbe4",
    "linux": "f1441a6efb4d79427d1a3180b1877bbbdb1af7aa",
    "macos": "f7ba75f94442abda7ac3ea81790c217f8636d3ba",
}
LEGACY_VERSIONS = {"152.0.7977.82", "153.0.8010.36", "153.0.8010.47"}
OVERRIDE_ROOT = "patches/chromium154"
# Original and replacement hashes bind each override to its reviewed predecessor.
OVERRIDES = {
    "0049-third_party-blink-renderer-modules-plugins-dom_plugin_array-cc.patch": (
        "4a454a46e7541c1526607206f492ee4b6f7f9db55ea5ba7e9f5899d213b915f3",
        "3799f3cf3e8c143da3675789b3431e6ba6151d58be9c2d348b95b3ffcb4969f0"),
    "0060-third_party-blink-renderer-modules-media_capabilities-media_capabilities-cc.patch": (
        "e050effa3a2cc8e84809bf5184b6c18417718cb3f9f09a1aa63dadaaf14514bb",
        "f03940003568f0568c5b81b9fe94f4fce02209b55e6b7492bd7d8589927c5f28"),
    "0061-third_party-blink-renderer-modules-media_capabilities-media_capabilities-h.patch": (
        "59fe7e3903d37f1ac92bf5deeb7e22af87938494d02f8e6b89f6671340e5bf9c",
        "a939e7968448ee4179589a1653d921b38a6968026d8c150519a5575cf117ada9"),
    "0111-global-privacy-control.patch": (
        "98af6f9657ebe1c92f2bbd170fa038d97389b6126a2962db50bf16129ab13b79",
        "0a7ef68eef8a51ebfbfb84ffd7775e56a43b8694feb7052b562ce3397e936040"),
    "0167-pdf-backend-capability.patch": (
        "7d2ca45084a5a9b206a6d5e1a7a1e13d53999f1e9786ded9ff5ff657fa09379a",
        "fa05702f631f2bcdfe5783b0d0c8163a755ade728cc81d8e438f0e52575d476d"),
    "0177-audio-graph-isolation.patch": (
        "8afa9f8ee0b8b9f5895183279e99eaf661735fd78052c93143e8da1557918bfc",
        "0a79069deaeda83a20945f393a156c66de1b73ee54ae261f6c8661132bffd068"),
    "0222-canvas-readback-shared-noise.patch": (
        "b86ce9d384d17b0ba0d0d0ca4b9dec8b5b2341afccf821c269735cf301a8fd09",
        "3260831685393468941ba4fb8869ac7ec9441c8ef4033c6c80ee360ddc8a0045"),
}


VERSION155 = "155.0.8059.39"
CORE155 = "ffeb45a2bb88bc56a1dfed31410aeb10e9efcd5a"
PLATFORM155_COMMITS = {
    "windows": "989b4382364baaddb8b3180e1eb1030ca96a7273",
    "linux": "025d99db1673a21992534551598b73ca79360762",
}
OVERRIDE155_ROOT = "patches/chromium155"
LINUX155_ADDITIONS_ROOT = "patches/chromium155-linux"
LINUX155_ADDITIONS_MANIFEST = "build/patch-additions-linux155.json"
LINUX155_LEGACY_ADDITIONS_SHA256 = "28fb67c9207bfe6e9b8314a0e56856c5136cc6a98461ad826f9ad7e8c4fbe38f"
LINUX155_ADDITIONS_SHA256 = "5480c06026cf67f27f23fc4bdff4122c294cb0a8a16c4b5dfd7865a72e6c6f1f"
WINDOWS155_ADDITIONS_ROOT = "patches/chromium155-windows"
WINDOWS155_ADDITIONS_MANIFEST = "build/patch-additions-windows155.json"
WINDOWS155_ADDITIONS_SHA256 = "4e4b2c3655b2ba1c1f5b2601d5d467ee58f98e8f535214719f1f92c5016ebddd"
OVERRIDES155 = {
    "0031-third_party-blink-renderer-platform-graphics-image_data_buffer-cc.patch": (
        "8b86c52d9df1ba45db00a09b293070be90d9dbc7463244c8ddf525017d265b7f",
        "4f6d2c1d7286d226361af69443810c2cf539a42b622dc4a8bec3910dbf065fd5"),
    "0049-third_party-blink-renderer-modules-plugins-dom_plugin_array-cc.patch": (
        "4a454a46e7541c1526607206f492ee4b6f7f9db55ea5ba7e9f5899d213b915f3",
        "3799f3cf3e8c143da3675789b3431e6ba6151d58be9c2d348b95b3ffcb4969f0"),
    "0060-third_party-blink-renderer-modules-media_capabilities-media_capabilities-cc.patch": (
        "e050effa3a2cc8e84809bf5184b6c18417718cb3f9f09a1aa63dadaaf14514bb",
        "f03940003568f0568c5b81b9fe94f4fce02209b55e6b7492bd7d8589927c5f28"),
    "0061-third_party-blink-renderer-modules-media_capabilities-media_capabilities-h.patch": (
        "59fe7e3903d37f1ac92bf5deeb7e22af87938494d02f8e6b89f6671340e5bf9c",
        "a939e7968448ee4179589a1653d921b38a6968026d8c150519a5575cf117ada9"),
    "0077-third_party-blink-renderer-modules-canvas-canvas2d-base_rendering_context_2d-h.patch": (
        "4479b87f37067cecbbe29135af9c80e500bf1e5d068763fec99c5bab033878d5",
        "148644312c9f40aa74ce630aefdea9167fd39b7a1f018f2e834995be173b29aa"),
    "0082-third_party-blink-renderer-modules-webgl-webgl_rendering_context_base-cc.patch": (
        "78da0f157e275f5c219e71b160db13a09c60aad0731b7f857d39c89bc9b0e2a4",
        "785ca10a8d8eda8847a4183af0ed97d059b3212cbd22804329a4f96b91088212"),
    "0111-global-privacy-control.patch": (
        "98af6f9657ebe1c92f2bbd170fa038d97389b6126a2962db50bf16129ab13b79",
        "0a7ef68eef8a51ebfbfb84ffd7775e56a43b8694feb7052b562ce3397e936040"),
    "0167-pdf-backend-capability.patch": (
        "7d2ca45084a5a9b206a6d5e1a7a1e13d53999f1e9786ded9ff5ff657fa09379a",
        "fa05702f631f2bcdfe5783b0d0c8163a755ade728cc81d8e438f0e52575d476d"),
    "0177-audio-graph-isolation.patch": (
        "8afa9f8ee0b8b9f5895183279e99eaf661735fd78052c93143e8da1557918bfc",
        "0a79069deaeda83a20945f393a156c66de1b73ee54ae261f6c8661132bffd068"),
    "0222-canvas-readback-shared-noise.patch": (
        "b86ce9d384d17b0ba0d0d0ca4b9dec8b5b2341afccf821c269735cf301a8fd09",
        "3260831685393468941ba4fb8869ac7ec9441c8ef4033c6c80ee360ddc8a0045"),
}


VERSION156 = "156.0.8078.79"
CORE156 = "28a211ab4ab6b83d919966a4f58a6df23cf4fb29"
PLATFORM156_COMMITS = {
    "linux": "6f0aa178c2394fc0a177edc0fd64e41f402a0418",
    "windows": "8492884eb30fdd9417ea7816aa92def805c97c74",
    "macos": "31f01756a43d55b2c4211e73ca329bfab4ebfcb2",
}
PLATFORM156_VERSIONS = {
    platform: VERSION156 + ("-1" if platform == "linux" else "-1.1")
    for platform in PLATFORM156_COMMITS
}
OVERRIDE156_ROOT = "patches/chromium156"
ADDITIONS156_ROOT = "patches/chromium156-additions"
MANIFEST156 = "build/patch-selection-156.json"
MANIFEST156_SHA256: str | None = "829004d64306565f22e63ad670befd802987b6572c17f9d7e470a76f974f86f8"
HISTORICAL_MANIFEST156_SHA256 = "92f552bcfeb8eedc06e2173f2c02ed7e9afb65ad630bf11320a7e8a5191e79da"
REVIEW156 = "patches/chromium156/manifest.json"
REVIEW156_SHA256 = "580c39f70ce151473762c26d50eaf58316b3b9f9d5a04bdafdc07315fb4b8387"


VERSION157 = "157.0.8103.78"
CORE157 = "8c886dffc6ade39d8f7df5d64ace5a8824b455e1"
PLATFORM157_COMMITS = {
    "windows": "20e9a348fc616bd73a366fbd5d8881613d6c5cb0",
    "macos": "84768e74ece113d9e68e5d774808afe6c3a8fbe6",
    "linux": "6f0aa178c2394fc0a177edc0fd64e41f402a0418",
}
# Linux has no 157 tag; its real 156 gitlink cannot certify the downstream overlay.
PLATFORM157_VERSIONS = {
    platform: VERSION156 + "-1" if platform == "linux" else VERSION157 + "-1.1"
    for platform in PLATFORM157_COMMITS
}
PLATFORM157_GITLINKS = {
    platform: CORE156 if platform == "linux" else CORE157
    for platform in PLATFORM157_COMMITS
}
PLATFORM157_STATUS = {
    platform: "reviewed-downstream-patches" if platform == "linux" else "reviewed-patches"
    for platform in PLATFORM157_COMMITS
}
PATCH_COUNTS157 = {"windows": 235, "macos": 231, "linux": 233}
OVERRIDE157_ROOT = "patches/chromium157"
ADDITIONS157_ROOT = "patches/chromium157-additions"
MANIFEST157 = "build/patch-selection-157.json"
MANIFEST157_SHA256 = "50661794f5bba0c7ba72c8c515b60886fd1b3261c5197f1f7a617d44d406e692"
REVIEW157 = "patches/chromium157/manifest.json"
REVIEW157_SHA256 = "dc5c555e6c1ab35c5368f274c3e2276179ddf54efa6ec0f0e4e2fdbb18c88537"

LINUX157_DOWNSTREAM_SHA256 = "fe4ba2c94e8224eb2d70ee9f2d059774ff51aae2129f5dbe2640127297b51646"
# Activation requires the final patch review, not just successful platform preparation.
LINUX157_VALIDATED_REVIEW_SHA256: str | None = REVIEW157_SHA256


MACOS152_VERSION = "152.0.7977.82"
MACOS152_CORE = "e71b91c6e336d0f25cfc6b9ef09298a9d2506e24"
MACOS152_PLATFORM = "038db2b41f7aeb00bbceb2f5a56912b26eb5b284"
MACOS152_OVERRIDE_ROOT = "patches/chromium152"
MACOS152_OVERRIDES = {
    "0209-display-native-screen-regressions.patch": (
        "fb94be385764e9bc6836033744596be85805d44ac9132a113e770da27c723aa1",
        "d35e08b61cdfbddf12960b670c33bd662e977d84d9aa79ce66e17b30286cead5"),
}

VERSION159 = "159.0.8154.58"
CORE159 = "a0d83e70ad876025e7727266318c9e8d23b98a3b"
PLATFORM159_COMMITS = {
    "windows": "c1ce31f871301152b3f3bd7b298fbdd1bcc03add",
    "macos": "74f46527e541c176e5237e8e7069c954211f4ec6",
    "linux": "30be1fbf9fb2923fd9442c1ace559d5370ebb450",
}
# Portable Linux published its exact 159 release as revision -2 of core -1.
PLATFORM159_VERSIONS = {
    platform: VERSION159 + ("-2" if platform == "linux" else "-1.1")
    for platform in PLATFORM159_COMMITS
}
PATCH_COUNTS159 = {"windows": 278, "macos": 274, "linux": 272}
OVERRIDE159_ROOT = "patches/chromium159"
ADDITIONS159_ROOT = "patches/chromium159-additions"
MANIFEST159 = "build/patch-selection-159.json"
MANIFEST159_SHA256 = "cef47b291d50e00b9c55b3b614ac3e88e32698a92e463f90c2f22a57f4222d8a"
REVIEW159 = "patches/chromium159/manifest.json"
REVIEW159_SHA256 = "2f927498c88e290428efde318086cb3af415ac4ecda69b31e5fc4f982fc6f1d4"


class SelectionError(ValueError):
    """Patch selection cannot establish a complete, matching stack."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(repo: Path, name: str) -> bytes:
    if (not name or any(c in name for c in "\\:\x00")
            or any(ord(c) < 32 or ord(c) == 127 for c in name)
            or any(part in ("", ".", "..") for part in name.split("/"))):
        raise SelectionError("unsafe patch input path: " + name)
    path = repo
    for part in name.split("/"):
        path = path / part
        if path.is_symlink():
            raise SelectionError("symlink patch input: " + name)
    if not path.is_file():
        raise SelectionError("missing patch input: " + name)
    return path.read_bytes()


def source_version(src: Path) -> str:
    fields = {}
    for line in read(src, "chrome/VERSION").decode("ascii").splitlines():
        if not re.fullmatch(r"(?:MAJOR|MINOR|BUILD|PATCH)=[0-9]+", line):
            raise SelectionError("malformed source chrome/VERSION")
        key, value = line.split("=")
        if key in fields:
            raise SelectionError("duplicate source version field")
        fields[key] = value
    if set(fields) != {"MAJOR", "MINOR", "BUILD", "PATCH"}:
        raise SelectionError("incomplete source version")
    return ".".join(fields[key] for key in ("MAJOR", "MINOR", "BUILD", "PATCH"))


def validate_overrides(repo: Path, root: str = OVERRIDE_ROOT,
                       overrides: dict = OVERRIDES, label: str = "154") -> None:
    directory = repo / root
    if directory.is_symlink() or not directory.is_dir():
        raise SelectionError(f"missing or linked Chromium {label} override directory")
    if {path.name for path in directory.iterdir()} != set(overrides):
        raise SelectionError(f"partial or unexpected Chromium {label} override inventory")
    for name, (original, replacement) in overrides.items():
        if digest(read(repo, "patches/" + name)) != original:
            raise SelectionError("mismatched override predecessor: " + name)
        if digest(read(repo, root + "/" + name)) != replacement:
            raise SelectionError(f"changed Chromium {label} override: " + name)


def linux155_additions(repo: Path) -> tuple[list[str], dict | None]:
    manifest = repo / LINUX155_ADDITIONS_MANIFEST
    directory = repo / LINUX155_ADDITIONS_ROOT
    # Pre-addition donors have neither input; their exact commit is authenticated by migration.
    if not manifest.exists() and not manifest.is_symlink():
        if directory.exists() or directory.is_symlink():
            raise SelectionError("Linux155 additions directory requires its pinned manifest")
        return [], None
    raw = read(repo, LINUX155_ADDITIONS_MANIFEST)
    if digest(raw) not in (LINUX155_LEGACY_ADDITIONS_SHA256, LINUX155_ADDITIONS_SHA256):
        raise SelectionError("changed Linux155 additions manifest")
    additions = json.loads(raw)
    if directory.is_symlink() or not directory.is_dir():
        raise SelectionError("missing or linked Linux155 additions directory")
    entries = additions["patches"]
    if {path.name for path in directory.iterdir()} != {Path(entry["path"]).name for entry in entries}:
        raise SelectionError("partial or unexpected Linux155 additions inventory")
    for entry in entries:
        if digest(read(repo, entry["path"])) != entry["sha256"]:
            raise SelectionError("changed Linux155 addition: " + entry["path"])
    return [entry["path"] for entry in entries], {
        "schema_version": additions["schema_version"], "kind": additions["kind"],
        "manifest": {"path": LINUX155_ADDITIONS_MANIFEST, "sha256": digest(raw)},
        "patches": entries,
    }


def macos154_additions(repo: Path) -> tuple[list[str], dict | None]:
    manifest = repo / MACOS154_ADDITIONS_MANIFEST
    directory = repo / MACOS154_ADDITIONS_ROOT
    # Pre-addition donors have neither input; their exact commit is authenticated by migration.
    if not manifest.exists() and not manifest.is_symlink():
        if directory.exists() or directory.is_symlink():
            raise SelectionError("macOS154 additions directory requires its pinned manifest")
        return [], None
    raw = read(repo, MACOS154_ADDITIONS_MANIFEST)
    if digest(raw) != MACOS154_ADDITIONS_SHA256:
        raise SelectionError("changed macOS154 additions manifest")
    additions = json.loads(raw)
    if directory.is_symlink() or not directory.is_dir():
        raise SelectionError("missing or linked macOS154 additions directory")
    entries = additions["patches"]
    if {path.name for path in directory.iterdir()} != {Path(entry["path"]).name for entry in entries}:
        raise SelectionError("partial or unexpected macOS154 additions inventory")
    for entry in entries:
        if digest(read(repo, entry["path"])) != entry["sha256"]:
            raise SelectionError("changed macOS154 addition: " + entry["path"])
    return [entry["path"] for entry in entries], {
        "schema_version": additions["schema_version"], "kind": additions["kind"],
        "manifest": {"path": MACOS154_ADDITIONS_MANIFEST, "sha256": digest(raw)},
        "patches": entries,
    }


def windows155_additions(repo: Path) -> tuple[list[str], dict | None]:
    manifest = repo / WINDOWS155_ADDITIONS_MANIFEST
    directory = repo / WINDOWS155_ADDITIONS_ROOT
    # Pre-addition donors have neither input; their exact commit is authenticated by migration.
    if not manifest.exists() and not manifest.is_symlink():
        if directory.exists() or directory.is_symlink():
            raise SelectionError("Windows155 additions directory requires its pinned manifest")
        return [], None
    raw = read(repo, WINDOWS155_ADDITIONS_MANIFEST)
    if digest(raw) != WINDOWS155_ADDITIONS_SHA256:
        raise SelectionError("changed Windows155 additions manifest")
    additions = json.loads(raw)
    if directory.is_symlink() or not directory.is_dir():
        raise SelectionError("missing or linked Windows155 additions directory")
    entries = additions["patches"]
    if {path.name for path in directory.iterdir()} != {Path(entry["path"]).name for entry in entries}:
        raise SelectionError("partial or unexpected Windows155 additions inventory")
    for entry in entries:
        if digest(read(repo, entry["path"])) != entry["sha256"]:
            raise SelectionError("changed Windows155 addition: " + entry["path"])
    return [entry["path"] for entry in entries], {
        "schema_version": additions["schema_version"], "kind": additions["kind"],
        "manifest": {"path": WINDOWS155_ADDITIONS_MANIFEST, "sha256": digest(raw)},
        "patches": entries,
    }


def validate_manifest156(manifest: object) -> dict:
    """Validate schema 1; authentication is separately enforced by select156.

    Required keys: schema_version, kind, chromium_version, core_commit,
    base_series_sha256, base_patches, overrides, platforms. base_patches is
    the ordered 224-entry root series ({path, sha256}). overrides uses
    {path, original_sha256, sha256} under patches/chromium156, retaining each
    root basename. platforms has exactly linux/windows/macos, each with
    {version, commit, core_gitlink, additions}; additions is an ordered list
    of {path, sha256} under patches/chromium156-<platform> or the shared
    patches/chromium156-additions root. Shared paths must agree on SHA256
    across platforms; their union is the exact shared inventory. Empty additions
    allow an absent or empty directory. The override directory must also contain
    the fixed, separately hash-bound REVIEW156 evidence and no unlisted files.
    """
    def fields(value, expected, label):
        if not isinstance(value, dict) or set(value) != set(expected):
            raise SelectionError("invalid Chromium 156 manifest fields: " + label)

    def sha256(value):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise SelectionError("invalid Chromium 156 manifest SHA256")

    def entries(value, root, *, overrides=False):
        if not isinstance(value, list):
            raise SelectionError("invalid Chromium 156 manifest patch list")
        paths = set()
        for entry in value:
            fields(entry, ("path", "sha256", "original_sha256") if overrides else
                   ("path", "sha256"), "patch")
            path = entry["path"]
            roots = (root,) if isinstance(root, str) else root
            pattern = "(?:" + "|".join(re.escape(item) for item in roots) + ")"
            if (not isinstance(path, str) or not re.fullmatch(
                    pattern + r"/[0-9]{4}-[A-Za-z0-9_.-]+\.patch", path)
                    or path in paths):
                raise SelectionError("unsafe or duplicate Chromium 156 manifest patch path")
            paths.add(path)
            sha256(entry["sha256"])
            if overrides:
                sha256(entry["original_sha256"])
        return paths

    fields(manifest, ("schema_version", "kind", "chromium_version", "core_commit",
                      "base_series_sha256", "base_patches", "overrides", "platforms"), "root")
    if (type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1
            or manifest["kind"] != "chromium156-patch-selection"
            or manifest["chromium_version"] != VERSION156 or manifest["core_commit"] != CORE156):
        raise SelectionError("unreviewed Chromium 156 manifest identity")
    sha256(manifest["base_series_sha256"])
    entries(manifest["base_patches"], "patches")
    if len(manifest["base_patches"]) != 224:
        raise SelectionError("Chromium 156 requires the complete 224-patch base series")
    base = {Path(entry["path"]).name: entry["sha256"] for entry in manifest["base_patches"]}
    entries(manifest["overrides"], OVERRIDE156_ROOT, overrides=True)
    for entry in manifest["overrides"]:
        if base.get(Path(entry["path"]).name) != entry["original_sha256"]:
            raise SelectionError("mismatched Chromium 156 manifest override predecessor")
    fields(manifest["platforms"], PLATFORM156_COMMITS, "platforms")
    shared = {}
    for platform, commit in PLATFORM156_COMMITS.items():
        entry = manifest["platforms"][platform]
        fields(entry, ("version", "commit", "core_gitlink", "additions"), platform)
        if (entry["version"] != PLATFORM156_VERSIONS[platform] or entry["commit"] != commit
                or entry["core_gitlink"] != CORE156):
            raise SelectionError("unreviewed Chromium 156 platform identity or core gitlink: " + platform)
        paths = entries(entry["additions"], (OVERRIDE156_ROOT + "-" + platform, ADDITIONS156_ROOT))
        basenames = [Path(path).name for path in paths]
        if len(basenames) != len(set(basenames)) or any(name in base for name in basenames):
            raise SelectionError("Chromium 156 addition collides with base or another addition")
        for patch in entry["additions"]:
            if shared.setdefault(patch["path"], patch["sha256"]) != patch["sha256"]:
                raise SelectionError("inconsistent Chromium 156 shared addition SHA256")
    return manifest


def select156(repo: Path, platform: str, series: bytes, names: list[str]) -> tuple[list[str], list[str], dict]:
    """Authenticate the fixed manifest before consuming any of its patch paths."""
    if MANIFEST156_SHA256 is None:
        raise SelectionError("Chromium 156 requires a reviewed pinned manifest SHA256")
    raw = read(repo, MANIFEST156)
    if digest(raw) not in (MANIFEST156_SHA256, HISTORICAL_MANIFEST156_SHA256):
        raise SelectionError("changed Chromium 156 selection manifest")

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise SelectionError("duplicate Chromium 156 manifest field: " + key)
            result[key] = value
        return result

    try:
        manifest = validate_manifest156(json.loads(raw, object_pairs_hook=unique_object))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise SelectionError("malformed Chromium 156 selection manifest") from exc
    if (digest(series) != manifest["base_series_sha256"]
            or names != [entry["path"] for entry in manifest["base_patches"]]):
        raise SelectionError("changed Chromium 156 base series")

    def inventory(root, entries, *, base=False):
        directory = repo / root
        if not entries and not directory.exists() and not directory.is_symlink():
            return
        if directory.is_symlink() or not directory.is_dir():
            raise SelectionError("missing or linked Chromium 156 patch directory: " + root)
        actual = {path.name for path in directory.iterdir() if not base or path.suffix == ".patch"}
        if actual != {Path(entry["path"]).name for entry in entries}:
            raise SelectionError("partial or unexpected Chromium 156 patch inventory: " + root)
        for entry in entries:
            if digest(read(repo, entry["path"])) != entry["sha256"]:
                raise SelectionError("changed Chromium 156 patch: " + entry["path"])

    inventory("patches", manifest["base_patches"], base=True)
    # The fixed review evidence is required, not a wildcard inventory exception.
    review_identity = {"path": REVIEW156, "sha256": REVIEW156_SHA256}
    inventory(OVERRIDE156_ROOT, [*manifest["overrides"], review_identity])
    shared = {}
    for target, entry in manifest["platforms"].items():
        root = OVERRIDE156_ROOT + "-" + target
        inventory(root, [patch for patch in entry["additions"] if Path(patch["path"]).parent.as_posix() == root])
        shared.update({patch["path"]: patch for patch in entry["additions"]
                       if Path(patch["path"]).parent.as_posix() == ADDITIONS156_ROOT})
    inventory(ADDITIONS156_ROOT, list(shared.values()))
    overrides = {Path(entry["path"]).name: entry["path"] for entry in manifest["overrides"]}
    additions = manifest["platforms"][platform]["additions"]
    manifest_identity = {"path": MANIFEST156, "sha256": digest(raw)}
    selection = {
        "schema_version": 1, "version": VERSION156, "platform": platform,
        "core_commit": CORE156, "platform_commit": PLATFORM156_COMMITS[platform],
        "base_series_sha256": digest(series), "manifest": manifest_identity,
        "review_manifest": review_identity,
        "core_gitlink": manifest["platforms"][platform]["core_gitlink"],
        "overrides": manifest["overrides"],
        "additions": {"schema_version": 1, "kind": manifest["kind"],
                      "manifest": manifest_identity, "patches": additions},
    }
    return ([overrides.get(Path(name).name, name) for name in names],
            [entry["path"] for entry in additions], selection)


def canonical_digest(value: object) -> str:
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def validate_linux157_downstream(value: object) -> dict:
    """Bind the complete fresh recipe and ordered nine-patch platform replacement group."""
    if (not isinstance(value, dict) or set(value) != {
            "recipe", "source_manifest", "upstream_series_sha256", "platform_overrides",
            "platform_override_group_sha256", "validation"}
            or canonical_digest(value) != LINUX157_DOWNSTREAM_SHA256):
        raise SelectionError("unreviewed Linux157 downstream recipe or platform override group")
    recipe = value["recipe"]
    if (recipe["kind"] != "linux157-downstream-fresh"
            or recipe["chromium_version"] != VERSION157
            or recipe["core_commit"] != CORE157 or recipe["core_override"] != CORE157
            or recipe["platform_commit"] != PLATFORM157_COMMITS["linux"]
            or recipe["platform_ref"] != PLATFORM157_VERSIONS["linux"]
            or recipe["platform_core_gitlink"] != CORE156
            or recipe["review"] != value["source_manifest"]
            or recipe["official_platform_tag"] is not None
            or digest(json.dumps(recipe["inputs"], sort_keys=True).encode()) != recipe["sha256"]
            or len(value["platform_overrides"]) != 9
            or canonical_digest(value["platform_overrides"]) != value["platform_override_group_sha256"]):
        raise SelectionError("invalid Linux157 origin/effective core composition")
    return value


def authenticate_linux157_downstream(repo: Path, downstream: dict, review: dict) -> None:
    """Authenticate data only; never execute recipe helpers from the selected repository."""
    validate_linux157_downstream(downstream)
    if (LINUX157_VALIDATED_REVIEW_SHA256 is None
            or LINUX157_VALIDATED_REVIEW_SHA256 != REVIEW157_SHA256):
        raise SelectionError("Chromium 157 Linux blocked: final downstream patch review is pending")
    evidence = downstream["validation"]
    origin = review.get("linux_downstream", {})
    if (evidence["status"] != "validated" or evidence["scope"] != "source-replay"
            or evidence["review_manifest"] != {"path": REVIEW157, "sha256": REVIEW157_SHA256}
            or origin.get("source_manifest") != downstream["source_manifest"]
            or origin.get("recipe_sha256") != evidence["replayed_recipe_sha256"]
            or evidence["recipe_integration"]["recipe_sha256"] != downstream["recipe"]["sha256"]
            or PLATFORM157_STATUS["linux"] != "reviewed-downstream-patches"):
        raise SelectionError("Chromium 157 Linux blocked: review does not validate the exact downstream stack")
    report_raw = read(repo, evidence["report"]["path"])
    if digest(report_raw) != evidence["report"]["sha256"]:
        raise SelectionError("changed Linux157 validation report")
    report = json.loads(report_raw)
    if report.get("status") != "verified" or report.get("manifest_sha256") != REVIEW157_SHA256:
        raise SelectionError("Linux157 validation report identity mismatch")
    cases = [case for case in report["cases"] if case["platform"] == "linux"]
    if len(cases) != 2 or [case["domain_substituted"] for case in cases] != [False, True]:
        raise SelectionError("incomplete Linux157 raw/domain-substituted validation")
    replacements = {"patches/" + Path(entry["path"]).name: entry for entry in review["overrides"]}
    expected = [{key: replacements.get(entry["path"], entry)[key] for key in ("path", "sha256")}
                for entry in review["base_patches"]]
    expected += [{key: entry[key] for key in ("path", "sha256")} for entry in review["additions"]["linux"]]
    platform_patches = [{key: entry[key] for key in ("path", "sha256")}
                        for entry in downstream["platform_overrides"]]
    for case in cases:
        replay = case["full_platform_replay"]
        roundtrip = case["roundtrip"]
        if (case["status"] != "verified" or case["architectures"] != ["x64", "arm64"]
                or case["overlay_mode"] != "downstream-nine-patch-recipe"
                or case["patch_count"] != PATCH_COUNTS157["linux"] or replay["patch_count"] != 9
                or replay["status"] != "verified" or replay["source_manifest"] != downstream["source_manifest"]
                or roundtrip["status"] != "verified" or roundtrip["patch_count"] != 9 + PATCH_COUNTS157["linux"]
                or roundtrip["scope"] != "platform9-plus-chromix233"
                or case["build_verified"] is not False or case["runtime_verified"] is not False
                or [{key: entry[key] for key in ("path", "sha256")} for entry in case["patches"]] != expected
                or [{key: entry[key] for key in ("path", "sha256")} for entry in case["predecessors"]
                    if entry.get("layer") == "linux-downstream"] != platform_patches):
            raise SelectionError("Linux157 validation does not cover the exact ordered stack")
    recipe = downstream["recipe"]
    for name, expected in recipe["inputs"].items():
        if digest(read(repo, name)) != expected:
            raise SelectionError("changed Linux157 recipe input: " + name)
    source = json.loads(read(repo, downstream["source_manifest"]["path"]))
    for field in ("chromium_version", "core_commit", "platform_commit", "platform_ref",
                  "platform_core_gitlink", "official_platform_tag"):
        if source[field] != recipe[field]:
            raise SelectionError("Linux157 source manifest disagrees with recipe identity")
    group = [{key: patch[key] for key in ("upstream_path", "upstream_sha256", "path", "sha256")}
             for patch in source["patches"]]
    if (group != downstream["platform_overrides"]
            or source["upstream_series_sha256"] != downstream["upstream_series_sha256"]):
        raise SelectionError("Linux157 source manifest platform coverage/order mismatch")
    root = "build/linux/157.0.8103.78/patches"
    directory = repo / root
    if (directory.is_symlink() or not directory.is_dir()
            or {path.name for path in directory.iterdir()} != {Path(patch["path"]).name for patch in group}):
        raise SelectionError("partial or unexpected Linux157 platform override inventory")


def validate_manifest157(manifest: object) -> dict:
    """Validate isolated 157 schema, retaining the downstream Linux platform's real identity."""
    def fields(value, expected, label):
        if not isinstance(value, dict) or set(value) != set(expected):
            raise SelectionError("invalid Chromium 157 manifest fields: " + label)

    def sha256(value):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise SelectionError("invalid Chromium 157 manifest SHA256")

    def entries(value, root, *, overrides=False):
        if not isinstance(value, list):
            raise SelectionError("invalid Chromium 157 manifest patch list")
        paths = set()
        for entry in value:
            fields(entry, ("path", "sha256", "original_sha256") if overrides else
                   ("path", "sha256"), "patch")
            path = entry["path"]
            roots = (root,) if isinstance(root, str) else root
            pattern = "(?:" + "|".join(re.escape(item) for item in roots) + ")"
            if (not isinstance(path, str) or not re.fullmatch(
                    pattern + r"/[0-9]{4}-[A-Za-z0-9_.-]+\.patch", path)
                    or path in paths):
                raise SelectionError("unsafe or duplicate Chromium 157 manifest patch path")
            paths.add(path)
            sha256(entry["sha256"])
            if overrides:
                sha256(entry["original_sha256"])
        return paths

    fields(manifest, ("schema_version", "kind", "chromium_version", "core_commit",
                      "base_series_sha256", "base_patches", "overrides", "platforms"), "root")
    if (type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1
            or manifest["kind"] != "chromium157-patch-selection"
            or manifest["chromium_version"] != VERSION157 or manifest["core_commit"] != CORE157):
        raise SelectionError("unreviewed Chromium 157 manifest identity")
    sha256(manifest["base_series_sha256"])
    entries(manifest["base_patches"], "patches")
    if len(manifest["base_patches"]) != 224:
        raise SelectionError("Chromium 157 requires the complete 224-patch base series")
    base = {Path(entry["path"]).name: entry["sha256"] for entry in manifest["base_patches"]}
    entries(manifest["overrides"], OVERRIDE157_ROOT, overrides=True)
    for entry in manifest["overrides"]:
        if base.get(Path(entry["path"]).name) != entry["original_sha256"]:
            raise SelectionError("mismatched Chromium 157 manifest override predecessor")
    fields(manifest["platforms"], PLATFORM157_COMMITS, "platforms")
    shared = {}
    for platform, commit in PLATFORM157_COMMITS.items():
        entry = manifest["platforms"][platform]
        fields(entry, ("version", "commit", "core_gitlink", "selection_status", "additions",
                       *(("downstream",) if platform == "linux" else ())), platform)
        if platform == "linux":
            validate_linux157_downstream(entry["downstream"])
        if (entry["version"] != PLATFORM157_VERSIONS[platform] or entry["commit"] != commit
                or entry["core_gitlink"] != PLATFORM157_GITLINKS[platform]
                or entry["selection_status"] != PLATFORM157_STATUS[platform]):
            raise SelectionError("unreviewed Chromium 157 platform identity or core gitlink: " + platform)
        paths = entries(entry["additions"], ADDITIONS157_ROOT)
        if len(entry["additions"]) + 224 != PATCH_COUNTS157[platform]:
            raise SelectionError("incomplete Chromium 157 additions: " + platform)
        basenames = [Path(path).name for path in paths]
        if len(basenames) != len(set(basenames)) or any(name in base for name in basenames):
            raise SelectionError("Chromium 157 addition collides with base or another addition")
        for patch in entry["additions"]:
            if shared.setdefault(patch["path"], patch["sha256"]) != patch["sha256"]:
                raise SelectionError("inconsistent Chromium 157 shared addition SHA256")
    return manifest


def select157(repo: Path, platform: str, series: bytes, names: list[str]) -> tuple[list[str], list[str], dict]:
    """Authenticate the fixed manifest before consuming any of its patch paths."""
    if platform not in PLATFORM157_COMMITS:
        raise SelectionError("Chromium 157 requires an explicit supported platform")
    if platform == "linux" and LINUX157_VALIDATED_REVIEW_SHA256 is None:
        raise SelectionError("Chromium 157 Linux blocked: final downstream patch review is pending")
    if MANIFEST157_SHA256 is None:
        raise SelectionError("Chromium 157 requires a reviewed pinned manifest SHA256")
    raw = read(repo, MANIFEST157)
    if digest(raw) != MANIFEST157_SHA256:
        raise SelectionError("changed Chromium 157 selection manifest")

    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise SelectionError("duplicate Chromium 157 manifest field: " + key)
            result[key] = value
        return result

    try:
        manifest = validate_manifest157(json.loads(raw, object_pairs_hook=unique_object))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise SelectionError("malformed Chromium 157 selection manifest") from exc
    if (digest(series) != manifest["base_series_sha256"]
            or names != [entry["path"] for entry in manifest["base_patches"]]):
        raise SelectionError("changed Chromium 157 base series")

    def inventory(root, entries, *, base=False):
        directory = repo / root
        if not entries and not directory.exists() and not directory.is_symlink():
            return
        if directory.is_symlink() or not directory.is_dir():
            raise SelectionError("missing or linked Chromium 157 patch directory: " + root)
        actual = {path.name for path in directory.iterdir() if not base or path.suffix == ".patch"}
        if actual != {Path(entry["path"]).name for entry in entries}:
            raise SelectionError("partial or unexpected Chromium 157 patch inventory: " + root)
        for entry in entries:
            if digest(read(repo, entry["path"])) != entry["sha256"]:
                raise SelectionError("changed Chromium 157 patch: " + entry["path"])

    inventory("patches", manifest["base_patches"], base=True)
    # The fixed review evidence is required, not a wildcard inventory exception.
    review_identity = {"path": REVIEW157, "sha256": REVIEW157_SHA256}
    inventory(OVERRIDE157_ROOT, [*manifest["overrides"], review_identity])
    review = json.loads(read(repo, REVIEW157))
    if platform == "linux":
        authenticate_linux157_downstream(repo, manifest["platforms"]["linux"]["downstream"], review)
    if (manifest["base_patches"] != review["base_patches"]
            or manifest["overrides"] != [
                {key: entry[key] for key in ("path", "original_sha256", "sha256")}
                for entry in review["overrides"]]):
        raise SelectionError("Chromium 157 selection disagrees with fixed patch review")
    shared = {}
    for target, entry in manifest["platforms"].items():
        if entry["additions"] != [
                {key: patch[key] for key in ("path", "sha256")}
                for patch in review["additions"][target]]:
            raise SelectionError("Chromium 157 additions disagree with fixed patch review: " + target)
        root = OVERRIDE157_ROOT + "-" + target
        inventory(root, [patch for patch in entry["additions"] if Path(patch["path"]).parent.as_posix() == root])
        shared.update({patch["path"]: patch for patch in entry["additions"]
                       if Path(patch["path"]).parent.as_posix() == ADDITIONS157_ROOT})
    inventory(ADDITIONS157_ROOT, list(shared.values()))
    overrides = {Path(entry["path"]).name: entry["path"] for entry in manifest["overrides"]}
    additions = manifest["platforms"][platform]["additions"]
    manifest_identity = {"path": MANIFEST157, "sha256": digest(raw)}
    selection = {
        "schema_version": 1, "version": VERSION157, "platform": platform,
        "core_commit": CORE157, "platform_commit": PLATFORM157_COMMITS[platform],
        "base_series_sha256": digest(series), "manifest": manifest_identity,
        "review_manifest": review_identity,
        "core_gitlink": manifest["platforms"][platform]["core_gitlink"],
        "selection_status": manifest["platforms"][platform]["selection_status"],
        "overrides": manifest["overrides"],
        "additions": {"schema_version": 1, "kind": manifest["kind"],
                      "manifest": manifest_identity, "patches": additions},
    }
    if platform == "linux":
        selection["downstream"] = manifest["platforms"]["linux"]["downstream"]
        selection["platform_version"] = PLATFORM157_VERSIONS["linux"]
        selection["effective_core_commit"] = CORE157
    return ([overrides.get(Path(name).name, name) for name in names],
            [entry["path"] for entry in additions], selection)


def select159(repo: Path, platform: str, series: bytes, names: list[str]) -> tuple[list[str], list[str], dict]:
    """Select the 159 stack; the pinned manifest SHA256 fixes every path and patch hash."""
    raw = read(repo, MANIFEST159)
    if digest(raw) != MANIFEST159_SHA256:
        raise SelectionError("changed Chromium 159 selection manifest")
    raw_review = read(repo, REVIEW159)
    if digest(raw_review) != REVIEW159_SHA256:
        raise SelectionError("changed Chromium 159 patch review")
    manifest, review = json.loads(raw), json.loads(raw_review)
    if (manifest["kind"] != "chromium159-patch-selection"
            or manifest["chromium_version"] != VERSION159 or manifest["core_commit"] != CORE159
            or set(manifest["platforms"]) != set(PLATFORM159_COMMITS)):
        raise SelectionError("unreviewed Chromium 159 manifest identity")
    if (digest(series) != manifest["base_series_sha256"]
            or names != [entry["path"] for entry in manifest["base_patches"]]):
        raise SelectionError("changed Chromium 159 base series")
    for target, entry in manifest["platforms"].items():
        if (entry["version"] != PLATFORM159_VERSIONS[target] or entry["commit"] != PLATFORM159_COMMITS[target]
                or entry["core_gitlink"] != CORE159 or entry["selection_status"] != "reviewed-patches"
                or len(names) + len(entry["additions"]) != PATCH_COUNTS159[target]):
            raise SelectionError("unreviewed Chromium 159 platform identity: " + target)
        if entry["additions"] != [{key: patch[key] for key in ("path", "sha256")}
                                  for patch in review["additions"][target]]:
            raise SelectionError("Chromium 159 additions disagree with fixed patch review: " + target)
    if (manifest["base_patches"] != review["base_patches"]
            or manifest["overrides"] != [{key: entry[key] for key in ("path", "original_sha256", "sha256")}
                                         for entry in review["overrides"]]):
        raise SelectionError("Chromium 159 selection disagrees with fixed patch review")

    def inventory(root, entries, *, base=False):
        directory = repo / root
        if directory.is_symlink() or not directory.is_dir():
            raise SelectionError("missing or linked Chromium 159 patch directory: " + root)
        actual = {root + "/" + path.name for path in directory.iterdir()
                  if not base or path.suffix == ".patch"}
        if actual != {entry["path"] for entry in entries}:
            raise SelectionError("partial or unexpected Chromium 159 patch inventory: " + root)
        for entry in entries:
            if digest(read(repo, entry["path"])) != entry["sha256"]:
                raise SelectionError("changed Chromium 159 patch: " + entry["path"])

    review_identity = {"path": REVIEW159, "sha256": REVIEW159_SHA256}
    manifest_identity = {"path": MANIFEST159, "sha256": MANIFEST159_SHA256}
    inventory("patches", manifest["base_patches"], base=True)
    inventory(OVERRIDE159_ROOT, [*manifest["overrides"], review_identity])
    inventory(ADDITIONS159_ROOT, [patch for entry in manifest["platforms"].values()
                                  for patch in entry["additions"]])
    overrides = {Path(entry["path"]).name: entry["path"] for entry in manifest["overrides"]}
    additions = manifest["platforms"][platform]["additions"]
    selection = {
        "schema_version": 1, "version": VERSION159, "platform": platform,
        "core_commit": CORE159, "platform_commit": PLATFORM159_COMMITS[platform],
        "base_series_sha256": digest(series), "manifest": manifest_identity,
        "review_manifest": review_identity, "core_gitlink": CORE159,
        "selection_status": manifest["platforms"][platform]["selection_status"],
        "overrides": manifest["overrides"],
        "additions": {"schema_version": 1, "kind": manifest["kind"],
                      "manifest": manifest_identity, "patches": additions},
    }
    return ([overrides.get(Path(name).name, name) for name in names],
            [entry["path"] for entry in additions], selection)


def select(repo: Path, platform: str | None = None, *, src: Path | None = None,
           core: Path | None = None) -> tuple[dict, list[tuple[str, bytes]]]:
    """Return raw selected-byte identity and ordered (physical path, bytes)."""
    repo = Path(repo)
    if platform is not None and platform not in PLATFORMS:
        raise SelectionError("unsupported patch platform: " + platform)
    series = read(repo, "patches/series")
    names = [line.split("#", 1)[0].strip() for line in series.decode("utf-8").splitlines()]
    names = [name for name in names if name]
    if not names or len(names) != len(set(names)):
        raise SelectionError("empty or duplicate patch series")
    if any(not re.fullmatch(r"patches/[^/]+\.patch", name) for name in names):
        raise SelectionError("unsafe series: must name root patch files only")
    pinfile = repo / "build/ungoogled-revisions.psd1"
    pins = None
    if pinfile.exists() or pinfile.is_symlink():
        read(repo, "build/ungoogled-revisions.psd1")
        read(repo, "CHROMIUM_VERSION")
        if platform:
            filename = "CHROMIUM_" + PLATFORMS[platform].upper() + "_VERSION"
            if (repo / filename).exists() or (repo / filename).is_symlink():
                read(repo, filename)
        try:
            pins = load_pins(repo, platform) if platform else load_shared_pins(repo)
        except (OSError, ValueError) as exc:
            raise SelectionError(str(exc)) from exc
    elif any((repo / name).exists() or (repo / name).is_symlink() for name in
             ("CHROMIUM_VERSION", "CHROMIUM_LINUX_VERSION", "CHROMIUM_WINDOWS_VERSION",
              "CHROMIUM_MACOS_VERSION", OVERRIDE_ROOT, MACOS152_OVERRIDE_ROOT,
              OVERRIDE155_ROOT, LINUX155_ADDITIONS_ROOT, LINUX155_ADDITIONS_MANIFEST,
              MACOS154_ADDITIONS_ROOT, MACOS154_ADDITIONS_MANIFEST,
              WINDOWS155_ADDITIONS_ROOT, WINDOWS155_ADDITIONS_MANIFEST,
              OVERRIDE157_ROOT, ADDITIONS157_ROOT, MANIFEST157,
              OVERRIDE159_ROOT, ADDITIONS159_ROOT, MANIFEST159,
              *(OVERRIDE157_ROOT + "-" + target for target in PLATFORM157_COMMITS),
              OVERRIDE156_ROOT, ADDITIONS156_ROOT, MANIFEST156,
              *(OVERRIDE156_ROOT + "-" + target for target in PLATFORM156_COMMITS))):
        raise SelectionError("patch version selection requires complete repository pins")
    version = pins["ChromiumVersion"] if pins else None
    macos152 = platform == "macos" and version == MACOS152_VERSION
    if src is not None and version is not None:
        source_version_path = Path(src) / "chrome/VERSION"
        if version in (VERSION, VERSION155, VERSION156, VERSION157, VERSION159) or macos152 or source_version_path.is_symlink():
            observed = source_version(Path(src))
            if observed != version:
                raise SelectionError("source version does not match selected repository pins")
    if core is not None and version is not None:
        core_version_path = Path(core) / "chromium_version.txt"
        if version in (VERSION, VERSION155, VERSION156, VERSION157, VERSION159) or macos152 or core_version_path.is_symlink():
            observed = read(Path(core), "chromium_version.txt").decode("ascii").strip()
            if observed != version:
                raise SelectionError("core version does not match selected repository pins")
    selected = names
    selection = None
    if version == VERSION:
        if platform not in PLATFORM_COMMITS:
            raise SelectionError("Chromium 154 overrides require Windows, Linux, or macOS")
        prefix = "Ungoogled" + PLATFORMS[platform]
        core_commit = MACOS154_CORE if platform == "macos" else CORE
        platform_version = VERSION + ("-1.1" if platform in ("windows", "macos") else "-1")
        if (pins["UngoogledCommit"] != core_commit or pins["UngoogledVersion"] != VERSION + "-1"
                or pins[prefix + "Commit"] != PLATFORM_COMMITS[platform]
                or pins[prefix + "Version"] != platform_version):
            raise SelectionError("Chromium 154 core/platform pins do not match reviewed overrides")
        validate_overrides(repo)
        if len(names) != 224 or not {"patches/" + name for name in OVERRIDES}.issubset(names):
            raise SelectionError("Chromium 154 requires the complete 224-patch base series")
        selected = [OVERRIDE_ROOT + "/" + Path(name).name if Path(name).name in OVERRIDES else name
                    for name in names]
        selection = {"schema_version": 1, "version": VERSION, "platform": platform,
                     "core_commit": core_commit, "platform_commit": PLATFORM_COMMITS[platform],
                     "base_series_sha256": digest(series)}
    elif version == VERSION155:
        if platform not in PLATFORM155_COMMITS:
            raise SelectionError("Chromium 155 overrides require Windows or Linux")
        prefix = "Ungoogled" + PLATFORMS[platform]
        platform_version = VERSION155 + ("-1.1" if platform == "windows" else "-1")
        if (pins["UngoogledCommit"] != CORE155
                or pins["UngoogledVersion"] != VERSION155 + "-1"
                or pins[prefix + "Commit"] != PLATFORM155_COMMITS[platform]
                or pins[prefix + "Version"] != platform_version):
            raise SelectionError("Chromium 155 core/platform pins do not match reviewed overrides")
        validate_overrides(repo, OVERRIDE155_ROOT, OVERRIDES155, "155")
        if len(names) != 224 or not {"patches/" + name for name in OVERRIDES155}.issubset(names):
            raise SelectionError("Chromium 155 requires the complete 224-patch base series")
        selected = [OVERRIDE155_ROOT + "/" + Path(name).name
                    if Path(name).name in OVERRIDES155 else name for name in names]
        selection = {"schema_version": 1, "version": VERSION155, "platform": platform,
                     "core_commit": CORE155, "platform_commit": PLATFORM155_COMMITS[platform],
                     "base_series_sha256": digest(series)}
    elif version == VERSION156:
        if platform not in PLATFORM156_COMMITS:
            raise SelectionError("Chromium 156 overrides require Windows, Linux, or macOS")
        prefix = "Ungoogled" + PLATFORMS[platform]
        if (pins["UngoogledCommit"] != CORE156 or pins["UngoogledVersion"] != VERSION156 + "-1"
                or pins[prefix + "Commit"] != PLATFORM156_COMMITS[platform]
                or pins[prefix + "Version"] != PLATFORM156_VERSIONS[platform]):
            raise SelectionError("Chromium 156 core/platform pins do not match reviewed overrides")
        selected, additions156, selection = select156(repo, platform, series, names)
    elif version == VERSION157:
        if platform not in PLATFORM157_COMMITS:
            raise SelectionError("Chromium 157 overrides require Windows, Linux, or macOS")
        if platform == "linux" and LINUX157_VALIDATED_REVIEW_SHA256 is None:
            raise SelectionError("Chromium 157 Linux blocked: final downstream patch review is pending")
        prefix = "Ungoogled" + PLATFORMS[platform]
        if (pins["UngoogledCommit"] != CORE157 or pins["UngoogledVersion"] != VERSION157 + "-1"
                or pins[prefix + "Commit"] != PLATFORM157_COMMITS[platform]
                or pins[prefix + "Version"] != PLATFORM157_VERSIONS[platform]):
            raise SelectionError("Chromium 157 core/platform pins do not match reviewed overrides")
        selected, additions157, selection = select157(repo, platform, series, names)
    elif version == VERSION159:
        if platform not in PLATFORM159_COMMITS:
            raise SelectionError("Chromium 159 overrides require Windows, Linux, or macOS")
        prefix = "Ungoogled" + PLATFORMS[platform]
        if (pins["UngoogledCommit"] != CORE159 or pins["UngoogledVersion"] != VERSION159 + "-1"
                or pins[prefix + "Commit"] != PLATFORM159_COMMITS[platform]
                or pins[prefix + "Version"] != PLATFORM159_VERSIONS[platform]):
            raise SelectionError("Chromium 159 core/platform pins do not match reviewed overrides")
        selected, additions159, selection = select159(repo, platform, series, names)
    elif macos152:
        if (pins["UngoogledCommit"] != MACOS152_CORE
                or pins["UngoogledVersion"] != MACOS152_VERSION + "-1"
                or pins["UngoogledMacOSCommit"] != MACOS152_PLATFORM
                or pins["UngoogledMacOSVersion"] != MACOS152_VERSION + "-1.1"):
            raise SelectionError("Chromium 152 macOS core/platform pins do not match reviewed overrides")
        validate_overrides(repo, MACOS152_OVERRIDE_ROOT, MACOS152_OVERRIDES, "152 macOS")
        if len(names) != 224 or not {"patches/" + name for name in MACOS152_OVERRIDES}.issubset(names):
            raise SelectionError("Chromium 152 macOS requires the complete 224-patch base series")
        selected = [MACOS152_OVERRIDE_ROOT + "/" + Path(name).name
                    if Path(name).name in MACOS152_OVERRIDES else name for name in names]
        selection = {"schema_version": 1, "version": MACOS152_VERSION, "platform": platform,
                     "core_commit": MACOS152_CORE, "platform_commit": MACOS152_PLATFORM,
                     "base_series_sha256": digest(series)}
    elif version is not None and version not in LEGACY_VERSIONS:
        raise SelectionError("unsupported Chromium patch version: " + version)
    effective_series = series
    if selection:
        mapping = dict(zip(names, selected, strict=True))
        effective_series = "".join(
            line.replace(name, mapping[name], 1) if (name := line.split("#", 1)[0].strip()) else line
            for line in series.decode("utf-8").splitlines(keepends=True)).encode("utf-8")
    if version == VERSION155 and platform == "linux":
        additions, addition_identity = linux155_additions(repo)
        if addition_identity is not None:
            selected = [*selected, *additions]
            if not effective_series.endswith(b"\n"):
                effective_series += b"\n"
            effective_series += "".join(name + "\n" for name in additions).encode("utf-8")
            selection["additions"] = addition_identity
    if version == VERSION and platform == "macos":
        additions, addition_identity = macos154_additions(repo)
        if addition_identity is not None:
            selected = [*selected, *additions]
            if not effective_series.endswith(b"\n"):
                effective_series += b"\n"
            effective_series += "".join(name + "\n" for name in additions).encode("utf-8")
            selection["additions"] = addition_identity
    if version == VERSION155 and platform == "windows":
        additions, addition_identity = windows155_additions(repo)
        if addition_identity is not None:
            selected = [*selected, *additions]
            if not effective_series.endswith(b"\n"):
                effective_series += b"\n"
            effective_series += "".join(name + "\n" for name in additions).encode("utf-8")
            selection["additions"] = addition_identity
    if version == VERSION156 and additions156:
        selected = [*selected, *additions156]
        if not effective_series.endswith(b"\n"):
            effective_series += b"\n"
        effective_series += "".join(name + "\n" for name in additions156).encode("utf-8")
    if version == VERSION157 and additions157:
        selected = [*selected, *additions157]
        if not effective_series.endswith(b"\n"):
            effective_series += b"\n"
        effective_series += "".join(name + "\n" for name in additions157).encode("utf-8")
    if version == VERSION159:
        selected = [*selected, *additions159]
        if not effective_series.endswith(b"\n"):
            effective_series += b"\n"
        effective_series += "".join(name + "\n" for name in additions159).encode("utf-8")
    patches = [(name, read(repo, name)) for name in selected]
    identity = {"series_sha256": digest(effective_series),
                "patches": [{"path": name, "sha256": digest(raw)} for name, raw in patches]}
    if selection:
        identity["selection"] = selection
    return identity, patches


def preparation_key(repo: Path, platform: str, style: str) -> str:
    """Retain historical key encodings; hash selected bytes for reviewed overrides."""
    identity, patches = select(repo, platform)
    hasher = hashlib.sha256()
    if style == "posix":
        for name in ("build/prepare-ungoogled.sh", "build/apply-patches.sh", "patches/series"):
            hasher.update(name.encode())
            hasher.update(read(repo, name))
    elif style != "windows":
        raise SelectionError("unsupported preparation key style")
    if "selection" in identity:
        hasher.update(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode())
    for name, raw in patches:
        if style == "posix":
            hasher.update(name.encode())
        hasher.update(raw)
    payload = "build/windows/lite-tarball-files"
    root = repo / payload
    if root.is_symlink():
        raise SelectionError("symlink lite payload")
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise SelectionError("symlink lite payload")
        if path.is_file():
            name = path.relative_to(repo).as_posix()
            hasher.update((name if style == "posix" else path.relative_to(root).as_posix()).encode())
            hasher.update(read(repo, name))
    return hasher.hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--platform", choices=tuple(PLATFORMS), required=True)
    parser.add_argument("--src", type=Path)
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument("--paths", action="store_true")
    output.add_argument("--json", action="store_true")
    output.add_argument("--key", choices=("windows", "posix"))
    args = parser.parse_args(argv)
    try:
        identity, patches = select(args.repo, args.platform, src=args.src)
        if args.key:
            print(preparation_key(args.repo, args.platform, args.key))
        elif args.paths:
            print("\n".join(name for name, _ in patches))
        else:
            print(json.dumps(identity, sort_keys=True))
    except (OSError, ValueError) as exc:
        print("patch selection: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
