"""Reviewed identities for Windows releases that build Crubit from source."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Release:
    version: str
    core: str
    windows: str
    crubit_inputs: dict
    crubit_bin_sha256: str
    tooling: dict
    pgo: dict
    # Architectures authorized to build from source; the others need an upstream cache.
    fresh_arches: tuple

    @property
    def major(self) -> str:
        return self.version.split(".", 1)[0]

    @property
    def label(self) -> str:
        return "Windows" + self.major

    @property
    def receipt(self) -> str:
        return f".chromix-windows{self.major}-fresh.json"

    @property
    def overlay(self) -> str:
        return f"windows{self.major}-native.gn"


WINDOWS157 = Release(
    version="157.0.8103.78",
    core="8c886dffc6ade39d8f7df5d64ace5a8824b455e1",
    windows="20e9a348fc616bd73a366fbd5d8881613d6c5cb0",
    crubit_inputs={
        "Cargo.toml": "6858ed7e72c061faaa0251205dd38068deedec0573398513a54e3d722d8b1615",
        "Cargo.lock": "c296d483ba3a46ab228d51af4445e84c02180128d88d8ac472e6fc055b9efbfc",
    },
    crubit_bin_sha256="b236a5902e6eada4433b14dfadd472e50f8a972166a5ea1286cf34a54ac1c543",
    tooling={
        "downloads.ini": "78a25f0b00e2a8988807025fa083f3a1caa58077a5e15d58ce0aa62a9ff0e19f",
        "build.py": "c45db5298979c9b25bc5f9667fbbed42ca3af547ade0a7109ebb7c86737c3b6e",
        "flags.windows.gn": "80672194492e03c9e022f036d7918edeaeda7e7fe060c13aa6c4ed190a0ee2b2",
    },
    pgo={
        "x64": "chrome-win64-8103-1794309577-cf2b72f4243669cb9a85737ae6dc9c12adab5d81-4dab8e40e268505db4624f458ef8821ff42a7a64.profdata",
        "arm64": "chrome-win-arm64-main-1791827984-0345e8d81a06ba4b3f9957be64a2d237eaea5b09-106edaadeecbbcc690ffeac4a85ea4c14e171497.profdata",
    },
    fresh_arches=("x64",),
)
# Crubit 6cdbd6b427cbaf539e32c84d8df42a4830981304; no upstream artifact survives for either architecture.
WINDOWS159 = Release(
    version="159.0.8154.58",
    core="a0d83e70ad876025e7727266318c9e8d23b98a3b",
    windows="c1ce31f871301152b3f3bd7b298fbdd1bcc03add",
    crubit_inputs={
        "Cargo.toml": "67bdaded5ba4c957d7003998ca700b9365afe8dd89c541cb67795c4604d4bbaa",
        "Cargo.lock": "2a541972fdfd85c8fa8aaee13815a86c251f1761b6ddc422682513392a1244f5",
    },
    crubit_bin_sha256="07f1674375f1e23d5481b42babdab84958d94f78e98f443a2d7c6aa3ea286e56",
    tooling={
        "downloads.ini": "c3cdd981880babff09c6ede5cdde8ca0dfe054fafba23920d99e4566954a9119",
        "build.py": "42870708d1454cfe44d7eef143335d458a8956e3bd1e235471ccf71f2943696d",
        "flags.windows.gn": "80672194492e03c9e022f036d7918edeaeda7e7fe060c13aa6c4ed190a0ee2b2",
    },
    pgo={
        "x64": "chrome-win64-8154-1796147335-21258a673bf6320c31258fa20ebaa393fea7762c-06186ececb27a2430d9b32af44c714cec5b3ccd6.profdata",
        "arm64": "chrome-win-arm64-main-1794247099-4a017ba67f5be4b3f686c8b6ede422a18fe33eb8-e921897e5fdbefa622ae9f7b206b3f118d0aac1d.profdata",
    },
    fresh_arches=("x64", "arm64"),
)
