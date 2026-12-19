"""Compile the patched 159 sources that choose and present a GPU, with stubs.

This runs the real selection and presentation code. It is not a browser build
and says nothing about what a GPU draws.
"""
from __future__ import annotations

from collections import Counter
import gzip
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

import test_fingerprint_gpu as gpu

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
SPEC = importlib.util.spec_from_file_location("verify159", ROOT / "patches/chromium159-verification/verify.py")
verify = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verify)

SOURCES = ("components/ungoogled/persona_profile.h", "components/ungoogled/persona_profile.cc",
           "third_party/blink/renderer/modules/webgl/gpu_fingerprint.h",
           "third_party/blink/renderer/modules/webgl/gpu_fingerprint.cc",
           "third_party/blink/renderer/modules/webgpu/gpu_adapter_info.cc",
           "third_party/blink/renderer/modules/webgl/webgl_rendering_context_base.cc",
           "third_party/blink/renderer/modules/webgl/webgl2_rendering_context_base.cc",
           "chrome/app/chrome_main.cc")
OPENGL = {  # Khronos registry values
    "GL_MAX_VERTEX_UNIFORM_VECTORS": 0x8DFB, "GL_MAX_FRAGMENT_UNIFORM_VECTORS": 0x8DFD,
    "GL_MAX_VERTEX_UNIFORM_COMPONENTS": 0x8B4A, "GL_MAX_FRAGMENT_UNIFORM_COMPONENTS": 0x8B49,
    "GL_MAX_VERTEX_UNIFORM_BLOCKS": 0x8A2B, "GL_MAX_FRAGMENT_UNIFORM_BLOCKS": 0x8A2D,
    "GL_MAX_COMBINED_UNIFORM_BLOCKS": 0x8A2E, "GL_MAX_UNIFORM_BUFFER_BINDINGS": 0x8A2F,
    "GL_MAX_UNIFORM_BLOCK_SIZE": 0x8A30, "GL_MAX_COMBINED_VERTEX_UNIFORM_COMPONENTS": 0x8A31,
    "GL_MAX_COMBINED_FRAGMENT_UNIFORM_COMPONENTS": 0x8A33, "GL_MAX_VARYING_VECTORS": 0x8DFC,
    "GL_MAX_VARYING_COMPONENTS": 0x8B4B, "GL_MAX_VERTEX_OUTPUT_COMPONENTS": 0x9122,
    "GL_MAX_FRAGMENT_INPUT_COMPONENTS": 0x9125,
    "GL_MAX_TRANSFORM_FEEDBACK_INTERLEAVED_COMPONENTS": 0x8C8A,
    "GL_MAX_TEXTURE_IMAGE_UNITS": 0x8872, "GL_MAX_VERTEX_TEXTURE_IMAGE_UNITS": 0x8B4C,
    "GL_MAX_COMBINED_TEXTURE_IMAGE_UNITS": 0x8B4D, "GL_MAX_TEXTURE_LOD_BIAS": 0x84FD,
    "GL_MAX_TEXTURE_SIZE": 0x0D33}
PLATFORM = r'''
#pragma once
#include <string>
namespace gl { enum class ANGLEImplementation { kNone=0, kD3D11=1, kOpenGL=2,
kOpenGLES=3, kNull=4, kVulkan=5, kSwiftShader=6, kMetal=7, kDefault=8, kD3D11Warp=9 }; }
namespace blink {
struct WebString { std::string text; std::string Utf8() const { return text; } };
struct Platform { struct WebGLContextInfo {
  unsigned vendor_id=0, device_id=0;
  gl::ANGLEImplementation angle_implementation=gl::ANGLEImplementation::kNone;
  WebString renderer_info;
}; }; }
'''
MAIN = r'''
#include <iostream>
#include "components/ungoogled/persona_profile.cc"
#include "third_party/blink/renderer/modules/webgl/gpu_fingerprint.cc"
// Arguments: ANGLE implementation, native renderer, then key=value settings.
int main(int argc, char** argv) {
  auto& config = base::UxrConfig::GetInstance();
  for (int i = 3; i < argc; ++i) {
    const std::string arg = argv[i];
    const auto split = arg.find('=');
    const_cast<base::UxrConfig&>(config).values[arg.substr(0, split)] = arg.substr(split + 1);
  }
  blink::Platform::WebGLContextInfo info;
  info.angle_implementation = static_cast<gl::ANGLEImplementation>(std::atoi(argv[1]));
  info.renderer_info.text = argv[2];
  std::cout << blink::GetGLVendorStringForFingerprint(info, argv[2]).value_or("<native>") << '\n'
            << blink::GetGLRendererStringForFingerprint(info, argv[2]).value_or("<native>") << '\n'
            << blink::HidesMobileTexturesForFingerprint(info)
            << blink::HasFullPrecisionForFingerprint(info) << '\n';
  const auto* gpu = ungoogled::CurrentPresentedGpu();
  std::cout << (gpu ? gpu->webgpu_vendor + " " + gpu->webgpu_architecture : "") << '\n';
  for (unsigned pname : {LIMITS})
    std::cout << blink::GetGLLimitForFingerprint(info, pname).value_or(-1) << ' ';
  std::cout << '\n';
}
'''
# As ParseGpuBackend() in base/uxr_config.cc decides it.
POLICY = r'''struct UxrConfig {
  struct Policy { bool native; };
  Policy GpuBackendPolicy() const {
    const std::string backend = Get("uxr-gpu-backend");
    return {backend.empty() ? Get("uxr-synthetic-device-tests") != "true"
                            : backend == "native"};
  }'''
SWIFTSHADER, D3D11, NULL = "6", "1", "4"
SOFTWARE = "ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)"
HARDWARE = "ANGLE (Intel, Intel(R) UHD Graphics 730 (0x00004692) Direct3D11 vs_5_0 ps_5_0, D3D11)"


@pytest.fixture(scope="module")
def sources(tmp_path_factory):
    if sys.platform == "win32":
        pytest.skip("the replay needs POSIX file modes")
    manifest = json.loads((ROOT / "patches/chromium159/manifest.json").read_bytes())
    fixture = json.loads(gzip.decompress((ROOT / manifest["fixture"]["path"]).read_bytes()))
    overrides = {entry["original"]: entry for entry in manifest["overrides"]}
    selected = [overrides.get(e["path"], e) for e in manifest["base_patches"]] + manifest["additions"]["linux"]
    work = tmp_path_factory.mktemp("replay159")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(work))
    assert verify.replay(work, env, fixture, selected, "linux", False)["status"] == "verified"
    return {name: (work / "linux-raw" / name).read_text() for name in SOURCES}


@pytest.fixture(scope="module")
def binary(sources, tmp_path_factory):
    if gpu.CXX is None:
        pytest.skip("a local C++20 compiler is required")
    directory = tmp_path_factory.mktemp("presented-gpu")
    support = gpu.CPP_SUPPORT[:gpu.CPP_SUPPORT.index("namespace wgpu {")]
    for old, new in (("std::string ToLowerASCII(std::string value) {",
                      "std::string ToLowerASCII(std::string_view text) {\n  std::string value(text);"),
                     ("struct UxrConfig {", POLICY)):
        assert support.count(old) == 1
        support = support.replace(old, new)
    files = {name: sources[name] for name in SOURCES[:4]}
    files.update({
        "base/component_export.h": "#define COMPONENT_EXPORT(component)\n",
        "base/uxr_config.h": "#pragma once\n" + support,
        "base/strings/string_util.h": '#include "base/uxr_config.h"\n',
        "build/build_config.h": "#define BUILDFLAG(flag) flag\n#define IS_WIN 0\n#define IS_LINUX 1\n#define IS_MAC 0\n",
        "third_party/blink/public/platform/platform.h": PLATFORM,
        "third_party/angle/include/GLES3/gl3.h": "#pragma once\n" + "".join(
            f"#define {name} {value:#x}\n" for name, value in OPENGL.items()),
        "main.cc": MAIN.replace("LIMITS", ", ".join(OPENGL))})
    for name, text in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    result = subprocess.run([gpu.CXX, "-std=c++20", "-O0", "-Wall", "-Wextra", "-Werror", "-pthread",
                             "-I", str(directory), str(directory / "main.cc"), "-o", str(directory / "main")],
                            text=True, capture_output=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    return directory / "main"


def run(binary, angle=SWIFTSHADER, native=SOFTWARE, seed="42", platform="Windows", **settings):
    config = {"uxr-fingerprint-enabled": "true", "uxr-fingerprint-seed": seed, "uxr-ua-platform": platform}
    config.update({key.replace("_", "-"): value for key, value in settings.items()})
    result = subprocess.run([str(binary), angle, native, *(f"{k}={v}" for k, v in config.items() if v is not None)],
                            text=True, capture_output=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    vendor, renderer, flags, webgpu, limits = result.stdout.splitlines()
    return {"vendor": vendor, "renderer": renderer, "hides_etc": flags[0] == "1", "precision": flags[1] == "1",
            "webgpu": webgpu, "limits": dict(zip(OPENGL, map(int, limits.split())))}


@pytest.mark.parametrize("platform,marker,count", [("Windows", "Direct3D11 vs_5_0 ps_5_0, D3D11)", 12),
                                                   ("Linux", "OpenGL 4.", 7), ("macOS", "ANGLE Metal Renderer: Apple M", 5)])
def test_seeds_give_varied_gpus_of_the_claimed_system(binary, platform, marker, count):
    extra = {"uxr_ua_arch": "arm"} if platform == "macOS" else {}
    seen = Counter(run(binary, seed=str(seed * 7919), platform=platform, **extra)["renderer"] for seed in range(1, 150))
    assert len(seen) >= count, seen
    for renderer in seen:
        assert marker in renderer
        assert renderer.startswith("ANGLE (") and renderer.count(", ") == 2  # ANGLE removes other commas
        assert not re.search("swiftshader|llvmpipe", renderer, re.I)


def test_one_seed_is_one_gpu_and_its_fields_agree(binary):
    first = run(binary)
    assert first == run(binary)
    assert first["precision"] and first["hides_etc"]
    for seed in range(1, 40):
        got = run(binary, seed=str(seed))
        name = re.fullmatch(r"Google Inc\. \((.*)\)", got["vendor"])[1]
        assert got["renderer"].startswith(f"ANGLE ({name}, ")
        assert got["webgpu"].split()[0] == name.lower()
        nvidia = name == "NVIDIA"
        assert got["limits"]["GL_MAX_VERTEX_UNIFORM_VECTORS"] == 4096 - nvidia
        assert got["limits"]["GL_MAX_TEXTURE_SIZE"] == -1  # SwiftShader cannot do more


def test_limits_follow_the_backend_the_name_claims(binary):
    direct3d = run(binary)["limits"]
    assert direct3d["GL_MAX_VARYING_VECTORS"] == 30 and direct3d["GL_MAX_UNIFORM_BUFFER_BINDINGS"] == 24
    metal = run(binary, platform="macOS", uxr_ua_arch="arm")
    assert metal["limits"]["GL_MAX_VERTEX_UNIFORM_VECTORS"] == 1024 and not metal["hides_etc"]
    assert set(run(binary, platform="Linux")["limits"].values()) == {-1}


def test_a_real_gpu_is_renamed_in_headless_mode_only(binary):
    window = run(binary, D3D11, HARDWARE)
    assert window["renderer"] == "<native>" and not window["precision"]
    assert set(window["limits"].values()) == {-1}
    headless = run(binary, D3D11, HARDWARE, uxr_headless="true")
    assert headless["renderer"] == run(binary)["renderer"]


@pytest.mark.parametrize("settings", [
    {"uxr_gpu_backend": "native"}, {"uxr_synthetic_device_tests": "true"}, {"uxr_fingerprint_off": "true"},
    {"uxr_webgl_real": ""}, {"uxr_disable_gpu_fingerprint": ""}, {"uxr_fingerprint_enabled": None},
    {"uxr_fingerprint_seed": None}])
def test_software_keeps_its_name_when_the_feature_is_off(binary, settings):
    for headless in (None, "true"):
        got = run(binary, uxr_headless=headless, **settings)
        assert got["vendor"] == got["renderer"] == "<native>" and not got["precision"] and not got["hides_etc"]


def test_explicit_names_win_and_a_lost_backend_stays_native(binary):
    named = run(binary, uxr_webgl_vendor="Google Inc. (NVIDIA)", uxr_webgl_renderer="ANGLE (NVIDIA, Mine Direct3D11)")
    assert (named["vendor"], named["renderer"]) == ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, Mine Direct3D11)")
    assert named["webgpu"].strip() == ""
    half = run(binary, uxr_webgl_vendor="Google Inc. (AMD)")
    assert half["vendor"] == "Google Inc. (AMD)" and half["renderer"].startswith("ANGLE (AMD, ")
    assert run(binary, uxr_webgl_vendor="Unknown")["renderer"] == "<native>"
    assert run(binary, NULL, "Null", uxr_headless="true")["renderer"] == "<native>"


def test_call_sites(sources):
    webgl = sources[SOURCES[5]]
    getter = webgl[webgl.index("ScriptValue WebGLRenderingContextBase::getParameter("):]
    # Only names WebGL 1 has: the others must stay an error there.
    head = getter[:getter.index("GetGLLimitForFingerprint(")]
    cases = set(re.findall(r"case (GL_\w+):", head[head.rindex("GetWebGLIntArrayParameter("):]))
    assert "GL_MAX_VERTEX_UNIFORM_VECTORS" in cases and "GL_MAX_VARYING_COMPONENTS" not in cases
    webgl2 = sources[SOURCES[6]]
    getter = webgl2[webgl2.index("ScriptValue WebGL2RenderingContextBase::getParameter("):]
    assert getter.index("isContextLost()") < getter.index("GetGLLimitForFingerprint(") < getter.index("switch (pname)")
    main = sources[SOURCES[7]]
    assert main.count('set_switch("uxr-headless", "true")') == 1
    assert main.index('"uxr-synthetic-device-tests") != "true"') < main.index('"uxr-headless"')
    adapter = sources[SOURCES[4]]
    assert adapter.index("if (is_fallback_adapter_)") < adapter.index("CurrentPresentedGpu()")
