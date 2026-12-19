#!/usr/bin/env python3
"""Install the esbuild and TypeScript programs that Chromium 159 pins for Linux x64 hosts.

The lite source archive leaves them out. Their versions are the ones in
Chromium's and DevTools' DEPS; the downloads and the programs are pinned by hash.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import tempfile

try:
    from . import linux157_toolchain as packages
except ImportError:
    import linux157_toolchain as packages

TYPESCRIPT_DIR = "third_party/typescript/linux-amd64/src"
TSC = TYPESCRIPT_DIR + "/lib/tsc"
ESBUILD = "third_party/devtools-frontend/src/third_party/esbuild/esbuild"
# esbuild's JavaScript ignores ESBUILD_BINARY_PATH when it is /usr/bin/esbuild, the
# path portablelinux sets, and then looks for its platform package.
ESBUILD_MODULE = "third_party/devtools-frontend/src/node_modules/@esbuild/linux-x64"
PROGRAMS = {
    TSC: "4f2de678286401759b3fb4475bafe35b8f32b4b3a07d92642bbf37eadc9b34a4",
    ESBUILD: "e1698a3d5c6c0798fee4fd3b5cc816651f460c63d390a7a26ea4beb0b1884100",
    ESBUILD_MODULE + "/bin/esbuild": "e1698a3d5c6c0798fee4fd3b5cc816651f460c63d390a7a26ea4beb0b1884100",
}
TYPESCRIPT = {
    "url": "https://registry.npmjs.org/@typescript/typescript-linux-x64/-/typescript-linux-x64-7.0.2.tgz",
    "size": 9669334, "sha256": "7ecad6f67377e831856367ab062ef394f21506a611405bf8ac0ff039348637d3"}
ESBUILD_PACKAGE = {
    "url": "https://registry.npmjs.org/@esbuild/linux-x64/-/linux-x64-0.28.2.tgz",
    "size": 4741809, "sha256": "9573bb2233aab0f9ea7647d5cca9726113cc1768de61d66b17267f4db84488f6"}


def installed(src: Path, relative: str) -> bool:
    path = src / relative
    if not path.exists() and not path.is_symlink():
        return False
    if path.is_symlink() or packages.file_hash(path) != PROGRAMS[relative] or not os.access(path, os.X_OK):
        raise ValueError("unexpected Linux159 host tool: " + relative)
    return True


def prepare(src: Path, cache: Path) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    if not installed(src, TSC):
        # Chromium's own package carries this patch to the DOM types. It did not change since 157.
        if packages.source.digest(packages.TSGO_PATCH) != packages.TSGO_PATCH_SHA256:
            raise ValueError("unverified TypeScript patch")
        with tempfile.TemporaryDirectory(dir=cache) as temporary:
            patch = Path(temporary) / "typescript.patch"
            patch.write_bytes(packages.TSGO_PATCH)
            packages.install_bundle(src, cache, TYPESCRIPT, "typescript", TYPESCRIPT_DIR,
                                    strip="package/", patch=patch)
    if not installed(src, ESBUILD_MODULE + "/bin/esbuild"):
        packages.install_bundle(src, cache, ESBUILD_PACKAGE, "esbuild", ESBUILD_MODULE, strip="package/")
    if not installed(src, ESBUILD):
        (src / ESBUILD).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / ESBUILD_MODULE / "bin/esbuild", src / ESBUILD)
    for relative in PROGRAMS:
        if not installed(src, relative):
            raise ValueError("Linux159 host tool was not installed: " + relative)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.src.resolve(), args.cache.resolve())
