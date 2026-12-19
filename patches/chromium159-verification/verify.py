#!/usr/bin/env python3
"""Replay the Chromium 159 patch stacks on exact upstream sources.

Independent of the production selector. For each platform, raw and
domain-substituted: upstream core and platform sections, then every selected
patch forward, in reverse and forward again. Nothing is compiled or run.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import apply_restored_patches as arp

PATCH_COUNTS = {"windows": 269, "macos": 265, "linux": 263}
# Overrides whose added lines differ from their predecessor's on purpose,
# because the upstream API they use changed.
ADAPTED = {
    "0040": "upstream already resets state_ there",
    "0047": "FontFaceCreationType is a scoped enum",
    "0076": "shapeText can return metrics without a font",
    "0117": "upstream null check kept in MaxChannelCount",
    "0123": "encoder task and HDR metadata follow the new upstream signatures",
    "0126": "upstream already has the closing lines of the hunk",
    "0128": "upstream already assigns the ancestor's screen infos",
    "0152": "HashAlgorithm is a scoped enum",
    "0207": "GetOriginalDeviceScaleFactor() replaces the screen info field",
    "0209": "GetOriginalScreenInfos().current() replaces GetOriginalScreenInfo()",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked(entry):
    raw = (ROOT / entry["path"]).read_bytes()
    assert digest(raw) == entry["sha256"], entry["path"]
    return raw


def apply(src, data, env, *, reverse=False):
    result = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "apply", "--no-index", "--whitespace=nowarn",
         *(["--reverse"] if reverse else []), "-"],
        cwd=src, input=data, env=env, capture_output=True, timeout=30)
    if result.returncode:
        raise ValueError(result.stderr.decode())


def added(raw):
    return Counter(line for line in raw.decode().splitlines()
                   if line.startswith("+") and line != "+" and not line.startswith("+++"))


def snapshot(src, names):
    return {name: digest((src / name).read_bytes()) if (src / name).exists() else None
            for name in sorted(names)}


def invariants(src):
    """Properties that a context-clean replay alone would not show."""
    def text(name):
        return (src / name).read_text()

    def body(source, start):
        begin = source.index(start)
        return source[begin:source.index("\n}\n", begin)]

    relay = text("services/network/p2p/socks5_udp_relay_socket.cc")
    # The only send on the host's own socket is guarded by IsThisMachine.
    assert relay.count("host_.socket->SendTo(") == 1
    send = body(relay, "int Socks5UdpRelaySocket::SendTo(")
    assert send.index("IsThisMachine(address.address())") < send.index("host_.socket->SendTo(")
    assert "SCHEME_SOCKS5" in body(relay, "void Socks5UdpRelaySocket::OnProxyResolved(")
    assert "state_ = State::kFailed;" in body(relay, "void Socks5UdpRelaySocket::FailRelay(")
    assert "channel->from == relay_endpoint_" in relay
    manager = text("services/network/p2p/socket_manager.cc")
    resolve = body(manager, "void P2PSocketManager::GetHostAddress(")
    assert resolve.index("PlaceholderFor(host_name)") < resolve.index("url_request_context_->host_resolver()")
    create = body(manager, "void P2PSocketManager::CreateSocket(")
    assert "if (relay_hosts_ && type == P2P_SOCKET_UDP) {" in create
    # Every process takes the decision from one switch, so the renderer cannot
    # gather UDP that the network service would not relay.
    assert '"uxr-webrtc-udp-proxy"' in text("content/browser/service_host/utility_process_host.cc")
    assert '"uxr-webrtc-udp-proxy") == "socks5"' in text("base/uxr_config.cc")
    factory = text("third_party/blink/renderer/modules/peerconnection/peer_connection_dependency_factory.cc")
    assert "port_config.enable_nonproxied_udp = base::IsUxrWebRtcUdpProxied();" in factory
    speech = text("third_party/blink/renderer/modules/speech/speech_synthesis.cc")
    assert "WindowsSpeechVoiceTable" not in speech and "BindUxrSpeechSynthesis(" in speech
    css_agent = text("third_party/blink/renderer/core/inspector/inspector_css_agent.cc")
    assert "Digestor digest(HashAlgorithm::kSha256);" in css_agent


def replay(work, env, fixture, selected, platform, substituted):
    src = work / f"{platform}-{'substituted' if substituted else 'raw'}"
    src.mkdir()
    for name in fixture["platform_source_files"][platform]:
        path = src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(fixture["files"][name], newline="")
    current = "upstream overlay"
    try:
        for entry in fixture["predecessors"]["core"] + fixture["predecessors"][platform]:
            if (src / entry["target"]).exists() or "new file mode" in entry["text"][:400]:
                current = entry["path"] + " " + entry["target"]
                apply(src, entry["text"].encode(), env)
        listed = set(fixture["domain_lists"][platform].splitlines()) if substituted else set()
        rules = arp._rules(fixture["domain_regex"].encode()) if substituted else []
        for name in listed:
            if (src / name).is_file():
                (src / name).write_text(arp._substitute((src / name).read_text(), rules), newline="")
        prepared = [(entry, *arp.transform_patch(checked(entry), listed, rules)) for entry in selected]
        targets = {target for _, _, entries in prepared for target, _, _ in entries}
        initial = snapshot(src, targets)

        def run(sequence, reverse=False):
            nonlocal current
            for entry, data, _ in sequence:
                current = entry["path"]
                apply(src, data, env, reverse=reverse)
            return snapshot(src, targets)

        final = run(prepared)
        assert run(prepared[::-1], reverse=True) == initial, "reverse replay is not exact"
        assert run(prepared) == final, "second forward replay differs"
        current = "invariants"
        invariants(src)
    except (ValueError, AssertionError) as error:
        return {"platform": platform, "domain_substituted": substituted, "status": "failed",
                "at": current, "error": str(error)}
    return {"platform": platform, "domain_substituted": substituted, "status": "verified",
            "patch_count": len(prepared), "initial": initial, "final": final,
            "build_verified": False, "runtime_verified": False}


def verify():
    path = ROOT / "patches/chromium159/manifest.json"
    manifest = json.loads(path.read_bytes())
    fixture = json.loads(gzip.decompress(checked(manifest["fixture"])))
    source = fixture["source"]
    assert source == json.loads((Path(__file__).parent / "source-manifest.json").read_bytes())
    assert source["version"] == manifest["chromium_version"] == "159.0.8154.58"
    for key in ("chromium_commit", "core_commit", "core_tag_object", "platform_commits", "platform_identities"):
        assert source[key] == manifest[key]
    assert fixture["files"]["chrome/VERSION"] == "MAJOR=159\nMINOR=0\nBUILD=8154\nPATCH=58\n"
    for name, entry in source["files"].items():
        raw = fixture["files"][name].encode()
        assert len(raw) == entry["bytes"] and digest(raw) == entry["sha256"], name
        assert hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest() == entry["git_blob"], name
    series = (ROOT / "patches/series").read_bytes()
    assert digest(series) == manifest["base_series_sha256"]
    names = [line.strip() for line in series.decode().splitlines() if line.strip() and line[0] != "#"]
    assert names == [entry["path"] for entry in manifest["base_patches"]] and len(names) == 224
    for entry in manifest["base_patches"] + manifest["historical_files"]:
        checked(entry)
    additions = {entry["path"]: entry for entries in manifest["additions"].values() for entry in entries}
    for root, entries in (("patches/chromium159", manifest["overrides"]),
                          ("patches/chromium159-additions", additions.values())):
        assert {p.name for p in (ROOT / root).glob("*.patch")} == {Path(e["path"]).name for e in entries}
    adapted = set()
    for entry in [*manifest["overrides"], *additions.values()]:
        raw = checked(entry)
        assert len(arp.transform_patch(raw, set(), [])[1]) == 1, entry["path"]
        if "predecessor" not in entry:
            assert entry["kind"] == "new-backend"
            continue
        predecessor = checked({"path": entry["predecessor"], "sha256": entry["predecessor_sha256"]})
        if added(predecessor) != added(raw):
            adapted.add(Path(entry["path"]).name[:4])
    assert adapted == set(ADAPTED), sorted(adapted ^ set(ADAPTED))
    overrides = {entry["original"]: entry for entry in manifest["overrides"]}
    with tempfile.TemporaryDirectory(prefix="chromix159-verify-") as temporary:
        work = Path(temporary)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(work))
        cases = []
        with ThreadPoolExecutor(4) as pool:
            for platform, count in PATCH_COUNTS.items():
                selected = [overrides.get(e["path"], e) for e in manifest["base_patches"]]
                selected += manifest["additions"][platform]
                assert len(selected) == count
                for substituted in (False, True):
                    cases.append(pool.submit(replay, work, env, fixture, selected, platform, substituted))
            results = [case.result() for case in cases]
    return {"schema_version": 1,
            "status": "verified" if all(r["status"] == "verified" for r in results) else "blocked",
            "manifest_sha256": digest(path.read_bytes()), "qualification": manifest["qualification"],
            "adapted_overrides": {number: ADAPTED[number] for number in sorted(adapted)},
            "overlay_coverage": source["overlay_coverage"], "cases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = verify()
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n", newline="")
    print(json.dumps({"status": report["status"], "adapted": report["adapted_overrides"], "cases": [
        {k: v for k, v in case.items() if k not in ("initial", "final")} for case in report["cases"]]}, indent=1))
    return int(report["status"] != "verified")


if __name__ == "__main__":
    raise SystemExit(main())
