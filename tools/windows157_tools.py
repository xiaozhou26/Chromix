#!/usr/bin/env python3
"""Validate exact Windows host generators and prepare the fresh Crubit tool."""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import struct
import stat
import tempfile
import subprocess
import sys

try:
    from . import install_windows_metagen_bindings as metagen
    from .platform_pins import load_pins
    from .windows_releases import Release, WINDOWS157
except ImportError:
    import install_windows_metagen_bindings as metagen
    from platform_pins import load_pins
    from windows_releases import Release, WINDOWS157

VERSION = WINDOWS157.version
CORE = WINDOWS157.core
WINDOWS = WINDOWS157.windows
CRUBIT_ROOT = "third_party/rust-toolchain/crubit"
HOST_TRIPLE = "x86_64-pc-windows-msvc"
CRUBIT_BIN_MANIFEST = "cargo/cc_bindings_from_rs/cc_bindings_from_rs/Cargo.toml"
CRUBIT_BIN_SHA256 = WINDOWS157.crubit_bin_sha256
CRUBIT_INPUTS = WINDOWS157.crubit_inputs
TOOLING = WINDOWS157.tooling
PGO = WINDOWS157.pgo
MINIBRANCH = b"MINIBRANCH_BASE_VERSION=\n"


def file(path: Path) -> Path:
    metagen.local(path)
    if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size == 0:
        raise ValueError("invalid Windows157 dependency: " + json.dumps(file_evidence(path), sort_keys=True))
    return path


def sha(path: Path) -> str:
    with file(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_pins(repo: Path, release: Release = WINDOWS157) -> None:
    pins = load_pins(repo, "windows")
    if (pins["ChromiumVersion"], pins["UngoogledCommit"], pins["UngoogledWindowsCommit"]) != (
            release.version, release.core, release.windows):
        raise ValueError(release.label + " tools require exact source pins")


def pe_executable(path: Path) -> None:
    with file(path).open("rb") as stream:
        dos = stream.read(64)
        if len(dos) != 64 or dos[:2] != b"MZ":
            raise ValueError("Windows157 host tool requires AMD64 PE: " + str(path))
        offset = struct.unpack_from("<I", dos, 60)[0]
        if offset < 64 or offset + 26 > path.stat().st_size:
            raise ValueError("invalid host PE offset")
        stream.seek(offset)
        header = stream.read(26)
        machine, sections = struct.unpack_from("<HH", header, 4)
        optional, flags, magic = struct.unpack_from("<HHH", header, 20)
        if (header[:4] != b"PE\0\0" or machine != 0x8664 or magic != 0x20B
                or not flags & 2 or flags & 0x2000 or not 1 <= sections <= 96
                or optional < 112 or offset + 24 + optional + sections * 40 > path.stat().st_size):
            raise ValueError("Windows157 host tool requires AMD64 PE executable")


def inputs(src: Path, release: Release = WINDOWS157) -> Path:
    root = src / CRUBIT_ROOT
    for name, expected in release.crubit_inputs.items():
        if sha(root / "lib/third_party/crubit" / name) != expected:
            raise ValueError("exact Crubit input SHA256 mismatch: " + name)
    return root


def dependencies(src: Path, release: Release = WINDOWS157) -> None:
    expected = [f"{key}={value}" for key, value in
                zip(("MAJOR", "MINOR", "BUILD", "PATCH"), release.version.split("."))]
    if file(src / "chrome/VERSION").read_text().splitlines() != expected:
        raise ValueError(release.label + " source version mismatch")
    metagen.validate_sources(src, release.version)
    root = inputs(src, release)
    for relative in ("third_party/node/win/node.exe", "third_party/ninja/ninja.exe",
                     "third_party/llvm-build/Release+Asserts/bin/clang-cl.exe",
                     "third_party/llvm-build/Release+Asserts/bin/llvm-profdata.exe",
                     "third_party/dawn/tools/golang/windows-amd64/bin/go.exe",
                     "third_party/devtools-frontend/src/third_party/esbuild/esbuild.exe",
                     "third_party/typescript/windows-amd64/src/lib/tsc.exe"):
        pe_executable(src / relative)
    pe_executable(root / "bin/cc_bindings_from_rs.exe")
    drivers = list((root / "bin").glob("rustc_driver*.dll"))
    if not drivers:
        raise ValueError("Crubit rustc_driver runtime missing")
    for driver in drivers:
        metagen.validate_library(file(driver))
        if sha(driver) != sha(src / "third_party/rust-toolchain/bin" / driver.name):
            raise ValueError("Crubit rustc_driver differs from host Rust toolchain")
    if file(src / "build/util/MINIBRANCH").read_bytes() != MINIBRANCH:
        raise ValueError(f"exact {release.major} branch MINIBRANCH mismatch")
    declarations = file(src / "third_party/typescript/windows-amd64/src/lib/lib.dom.d.ts").read_text()
    if (declarations.count("set innerHTML(html: string|TrustedHTML);") != 2
            or "set src(url: string|TrustedScriptURL);" not in declarations
            or "hidden: boolean;" not in declarations):
        raise ValueError(release.label + " native TypeScript DOM modifications missing")


def restored_fingerprint(src: Path) -> dict:
    result = {}
    for name, relative in {
        "typescript": "third_party/typescript/windows-amd64/src/lib/tsc.exe",
        "typescript_dom": "third_party/typescript/windows-amd64/src/lib/lib.dom.d.ts",
        "esbuild": "third_party/devtools-frontend/src/third_party/esbuild/esbuild.exe",
        "crubit": CRUBIT_ROOT + "/bin/cc_bindings_from_rs.exe",
    }.items():
        result[name] = {"path": relative, "sha256": sha(src / relative)}
    return result


def cargo_environment(rust: Path, target: Path) -> dict:
    environment = dict(os.environ)
    for key in tuple(environment):
        if key.startswith(("CARGO_BUILD_", "CARGO_TARGET_")) or key in (
                "RUSTFLAGS", "CARGO_ENCODED_RUSTFLAGS", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER"):
            del environment[key]
    environment.update(RUSTC=str(rust / "rustc.exe"), CARGO_HOME=str(target / "cargo_home"),
                       RUSTFLAGS="-Ctarget-feature=+crt-static")
    return environment


def file_evidence(path: Path) -> dict:
    result = {"path": str(path), "exists": path.exists(), "is_symlink": path.is_symlink()}
    try:
        info = path.lstat()
        result.update(size=info.st_size, nlink=info.st_nlink, mode=info.st_mode,
                      device=info.st_dev, inode=info.st_ino,
                      reparse=bool(getattr(info, "st_file_attributes", 0) & 0x400))
    except OSError as error:
        result["stat_error"] = type(error).__name__
    return result


def cargo_aliases(path: Path) -> list[Path]:
    if (path.name != "cc_bindings_from_rs.exe" or path.parent.name != "release"
            or path.parent.parent.name != HOST_TRIPLE or path.parent.parent.parent.name != "crubit"
            or path.parent.parent.parent.parent.name != "out"):
        raise ValueError("Cargo hardlink exemption requires the exact host release output")
    metagen.local(path)
    try:
        info = path.stat()
    except OSError as error:
        raise ValueError("unverified Cargo output file: " + json.dumps(file_evidence(path), sort_keys=True)) from error
    if not stat.S_ISREG(info.st_mode) or info.st_size == 0 or info.st_nlink not in (1, 2):
        raise ValueError("unverified Cargo output file: " + json.dumps(file_evidence(path), sort_keys=True))
    if info.st_nlink == 1:
        return []
    directory = path.parent / "build/cc_bindings_from_rs"
    metagen.local(directory)
    aliases = []
    for candidate in directory.glob("*/out/cc_bindings_from_rs.exe"):
        if not re.fullmatch("[0-9a-f]{16}", candidate.parent.parent.name):
            continue
        metagen.local(candidate)
        if candidate.samefile(path):
            aliases.append(candidate)
    if len(aliases) != 1 or aliases[0].stat().st_nlink != 2:
        raise ValueError("Cargo hardlink lacks exactly one owned build output alias")
    return aliases


@contextmanager
def locked_file(path: Path):
    """Deny Windows writes/deletes through every hardlink while copying."""
    metagen.local(path)
    if os.name == "nt":
        import msvcrt
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateFileW
        create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        create.restype = wintypes.HANDLE
        close = kernel.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        close.restype = wintypes.BOOL
        # FILE_SHARE_READ excludes write/delete access on the underlying NTFS file.
        handle = create(str(path), 0x80000000, 1, None, 3, 0x00200000, None)
        if handle == ctypes.c_void_p(-1).value:
            raise OSError(ctypes.get_last_error(), "cannot lock Cargo output against external writers", str(path))
        class FileAttributeTagInfo(ctypes.Structure):
            _fields_ = [("attributes", wintypes.DWORD), ("tag", wintypes.DWORD)]
        query = kernel.GetFileInformationByHandleEx
        query.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        query.restype = wintypes.BOOL
        attributes = FileAttributeTagInfo()
        if not query(handle, 9, ctypes.byref(attributes), ctypes.sizeof(attributes)):
            error = ctypes.get_last_error()
            close(handle)
            raise OSError(error, "cannot inspect locked Cargo handle", str(path))
        if attributes.attributes & 0x400:
            close(handle)
            raise ValueError("locked Cargo handle is a reparse point")
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except BaseException:
            close(handle)
            raise
    else:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as stream:
        yield stream


IDENTITY_FIELDS = ("volume_serial", "file_id", "size", "last_write", "creation", "links", "attributes")


class FileTime(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]


class ByHandleFileInformation(ctypes.Structure):
    _fields_ = [("attributes", wintypes.DWORD), ("creation", FileTime),
                ("access", FileTime), ("write", FileTime), ("volume", wintypes.DWORD),
                ("size_high", wintypes.DWORD), ("size_low", wintypes.DWORD),
                ("links", wintypes.DWORD), ("index_high", wintypes.DWORD), ("index_low", wintypes.DWORD)]


def combined(high: int, low: int) -> int:
    return high << 32 | low


def windows_handle_info(stream) -> dict:
    import msvcrt
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    query = kernel.GetFileInformationByHandle
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(ByHandleFileInformation)]
    query.restype = wintypes.BOOL
    info = ByHandleFileInformation()
    if not query(msvcrt.get_osfhandle(stream.fileno()), ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return {"volume_serial": info.volume, "file_id": combined(info.index_high, info.index_low),
            "size": combined(info.size_high, info.size_low),
            "last_write": combined(info.write.high, info.write.low),
            "creation": combined(info.creation.high, info.creation.low),
            "links": info.links, "attributes": info.attributes,
            "last_access": combined(info.access.high, info.access.low)}


def windows_stable_identity(info: dict) -> tuple:
    if (info["attributes"] & (0x400 | 0x10) or info["links"] not in (1, 2)
            or info["size"] <= 0 or info["file_id"] == 0):
        raise ValueError("not an ordinary bounded-link file handle")
    return tuple(info[key] for key in IDENTITY_FIELDS)


def windows_path_info(path: Path) -> dict:
    with locked_file(path) as stream:
        return windows_handle_info(stream)


def file_identity(info) -> tuple:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def stream_identity(stream) -> tuple:
    if os.name == "nt":
        return windows_stable_identity(windows_handle_info(stream))
    return file_identity(os.fstat(stream.fileno()))


def path_identity(path: Path) -> tuple:
    if os.name == "nt":
        return windows_stable_identity(windows_path_info(path))
    return file_identity(path.stat())


def validate_locked_identity(source, path: Path, aliases: list[Path], expected: tuple) -> None:
    if stream_identity(source) != expected or path_identity(path) != expected or cargo_aliases(path) != aliases:
        raise ValueError("Cargo output identity changed while locked")
    if any(path_identity(alias) != expected for alias in aliases):
        raise ValueError("Cargo owned alias identity changed while locked")


@contextmanager
def locked_cargo_output(path: Path):
    """Keep every authenticated Cargo filename open without write/delete sharing."""
    aliases = cargo_aliases(path)
    with ExitStack() as locks:
        source = locks.enter_context(locked_file(path))
        before = stream_identity(source)
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError("locked Cargo output is not a regular file")
        alias_handles = [locks.enter_context(locked_file(alias)) for alias in aliases]

        def validate():
            validate_locked_identity(source, path, aliases, before)
            if any(stream_identity(handle) != before for handle in alias_handles):
                raise ValueError("held Cargo alias identity changed while locked")

        validate()
        try:
            yield source, aliases, before
        finally:
            validate()


@contextmanager
def private_cargo_output(path: Path):
    with locked_cargo_output(path) as (source, aliases, before):
        with tempfile.TemporaryDirectory(prefix=".chromix-crubit-private-", dir=path.parent) as temporary:
            private = Path(temporary) / "cc_bindings_from_rs.exe"
            hasher = hashlib.sha256()
            with private.open("xb") as output:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    hasher.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            validate_locked_identity(source, path, aliases, before)
            pe_executable(private)
            print(json.dumps({"cargo_private_copy": file_evidence(private), "source": file_evidence(path),
                              "owned_aliases": [str(alias) for alias in aliases], "pe": "AMD64-PE32+",
                              "sha256": hasher.hexdigest()}, sort_keys=True))
            if sha(private) != hasher.hexdigest() or private.stat().st_nlink != 1:
                raise ValueError("private Cargo copy identity mismatch")
            yield private
            validate_locked_identity(source, path, aliases, before)


def publish_cargo_output(built: Path, executable: Path) -> dict:
    metagen.local(executable)
    if executable.exists():
        raise ValueError("Crubit install destination already exists")
    executable.parent.mkdir(parents=True, exist_ok=True)
    with private_cargo_output(built) as private:
        expected = sha(private)
        with tempfile.TemporaryDirectory(prefix=".chromix-crubit-install-", dir=executable.parent) as temporary:
            staged = Path(temporary) / executable.name
            with private.open("rb") as source, staged.open("xb") as destination:
                shutil.copyfileobj(source, destination)
                destination.flush()
                os.fsync(destination.fileno())
            pe_executable(staged)
            if sha(staged) != expected:
                raise ValueError("Crubit staged output differs from private copy")
            if os.name == "nt":
                os.rename(staged, executable)  # Windows rename fails if destination already exists.
            else:
                os.link(staged, executable)
                staged.unlink()
            pe_executable(executable)
            if sha(executable) != expected:
                raise ValueError("Crubit published output differs from private copy")
    return {"status": "published", "sha256": expected, "path": str(executable),
            "nlink": executable.stat().st_nlink, "pe": "AMD64-PE32+"}


def cargo_output(stdout: str, src: Path, target: Path) -> Path:
    expected = target / HOST_TRIPLE / "release/cc_bindings_from_rs.exe"
    manifest = src / CRUBIT_ROOT / "lib/third_party/crubit" / CRUBIT_BIN_MANIFEST
    matches = []
    finished = []
    for line in stdout.splitlines():
        message = json.loads(line)
        if message.get("reason") == "build-finished":
            finished.append(message.get("success"))
        if message.get("reason") != "compiler-artifact" or message.get("target", {}).get("name") != "cc_bindings_from_rs":
            continue
        if (message["target"].get("kind") != ["bin"]
                or message.get("profile", {}).get("test") is not False
                or not message.get("executable") or not message.get("manifest_path")
                or Path(message["manifest_path"]).resolve() != manifest.resolve()
                or Path(message["executable"]).resolve() != expected.resolve()
                or str(message["executable"]) not in message.get("filenames", [])):
            raise ValueError("unverified Crubit Cargo compiler-artifact")
        matches.append(expected)
    if finished != [True] or len(matches) != 1:
        raise ValueError("Crubit Cargo build lacks one authenticated host binary result")
    print(json.dumps({"cargo_output": file_evidence(expected), "target_root": str(target),
                      "manifest_path": str(manifest), "json_executable": str(matches[0])}, sort_keys=True))
    with private_cargo_output(expected):
        pass
    return expected


def prepare(src: Path, work: Path, release: Release = WINDOWS157) -> None:
    metagen.validate_runtime(metagen.runtime_info())
    if metagen.source_contract(src, src / "out/Chromix", release.version) not in release.fresh_arches:
        raise ValueError(release.label + " fresh host tools require an authorized source target")
    metagen.validate_sources(src, release.version)
    for name, expected in release.tooling.items():
        data = file(work / "tooling/ungoogled-chromium-windows" / name).read_bytes()
        if hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest() != expected:
            raise ValueError(release.label + " upstream tool SHA256 mismatch: " + name)
    marker = src / "build/util/MINIBRANCH"
    # The exact tags sit on refs/branch-heads/<BUILD>, not on a minibranch ref.
    if marker.exists():
        if file(marker).read_bytes() != MINIBRANCH:
            raise ValueError("preserved MINIBRANCH differs from exact tag")
    else:
        metagen.local(marker)
        marker.write_bytes(MINIBRANCH)
    root = inputs(src, release)
    executable = root / "bin/cc_bindings_from_rs.exe"
    if not executable.exists():
        rust = src / "third_party/rust-toolchain/bin"
        for name in ("cargo.exe", "rustc.exe"):
            pe_executable(rust / name)
        target = src / "out/crubit"
        if sha(root / "lib/third_party/crubit" / CRUBIT_BIN_MANIFEST) != release.crubit_bin_sha256:
            raise ValueError("Crubit binary Cargo manifest SHA256 mismatch")
        environment = cargo_environment(rust, target)
        result = subprocess.run([str(rust / "cargo.exe"), "build", "--release", "--locked",
                        "--target", HOST_TRIPLE, "--message-format=json-render-diagnostics",
                        "-p", "cc_bindings_from_rs", "--bin", "cc_bindings_from_rs",
                        "--manifest-path", str(root / "lib/third_party/crubit/Cargo.toml"),
                        "--target-dir", str(target)], cwd=src, env=environment, check=True,
                        stdout=subprocess.PIPE, text=True, timeout=3600)
        evidence = work / "fingerprint-diagnostics"
        evidence.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix="crubit-cargo-", suffix=".jsonl", dir=evidence,
                                         mode="w", encoding="utf-8", delete=False) as report:
            report.write(result.stdout)
        built = cargo_output(result.stdout, src, target)
        print(json.dumps({"cargo_install": publish_cargo_output(built, executable)}, sort_keys=True))
        for dll in rust.glob("*.dll"):
            metagen.validate_library(file(dll))
            shutil.copy2(dll, executable.parent / dll.name)
    pe_executable(executable)
    subprocess.run([str(executable), "--help"], check=True, stdout=subprocess.DEVNULL, timeout=60)


def probe(src: Path, out: Path, arch: str, release: Release = WINDOWS157) -> None:
    metagen.validate_runtime(metagen.runtime_info())
    metagen.source_contract(src, out, release.version)
    dependencies(src, release)
    arguments = file(out / "args.gn").read_text()
    for key, expected in (("chrome_pgo_phase", "2"), ("target_cpu", json.dumps(arch)),
                          ("host_cpu", '"x64"')):
        values = re.findall(r"(?m)^\s*" + key + r"\s*=\s*([^\r\n#]+)", arguments)
        if key == "host_cpu" and not values:
            continue
        if [value.strip() for value in values] != [expected]:
            raise ValueError(release.label + " requires target-matched native PGO2 and AMD64 host")
    for relative, expected in (("third_party/node/win/node.exe", "v24.12.0"),
                               ("third_party/devtools-frontend/src/third_party/esbuild/esbuild.exe", "0.28.2"),
                               ("third_party/typescript/windows-amd64/src/lib/tsc.exe", "Version 7.0.2")):
        result = subprocess.run([str(src / relative), "--version"], check=True, capture_output=True, text=True, timeout=60)
        if result.stdout.strip() != expected:
            raise ValueError(release.label + " host generator version mismatch: " + relative)
    target = "win64" if arch == "x64" else "win-arm64"
    if file(src / f"chrome/build/{target}.pgo.txt").read_text().strip() != release.pgo[arch]:
        raise ValueError(release.label + " exact target PGO selector mismatch")
    profile = file(src / "chrome/build/pgo_profiles" / release.pgo[arch])
    subprocess.run([str(src / "third_party/llvm-build/Release+Asserts/bin/llvm-profdata.exe"), "show", str(profile)],
                   check=True, timeout=120)
    subprocess.run([str(src / CRUBIT_ROOT / "bin/cc_bindings_from_rs.exe"), "--help"],
                   check=True, stdout=subprocess.DEVNULL, timeout=60)


def main(release: Release = WINDOWS157) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--arch", choices=("x64", "arm64"), required=True)
    parser.add_argument("--phase", choices=("prepare", "probe"), required=True)
    args = parser.parse_args()
    try:
        checked_pins(args.repo, release)
        src = args.workdir.resolve() / "src"
        restored = (src / ".chromix-upstream-restored.json").exists()
        if args.phase == "prepare":
            if restored or args.arch not in release.fresh_arches:
                raise ValueError(f"{release.label} tool preparation is fresh {'/'.join(release.fresh_arches)} only")
            import windows157_fresh
            windows157_fresh.initialize(args.repo, args.workdir, args.arch, resume=True, release=release)
            prepare(src, args.workdir, release)
        else:
            if args.arch not in release.fresh_arches and not restored:
                raise ValueError(f"{release.label} {args.arch.upper()} requires exact upstream restore")
            probe(src, src / ("out/Default" if restored else "out/Chromix"), args.arch, release)
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"{release.label} host tool validation failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
