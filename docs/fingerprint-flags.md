# Public fingerprint flags

This is the contract of the **current source patch stack**, whose platform versions
are pinned in `build/ungoogled-revisions.psd1`, not a claim about previously
released binaries. Rebuild the browser and use the matching Python/Node SDK checkout. Upstream descriptions saying “148+” or “150+”
do not prove that an older Chromix executable contains these changes.

All flags below work through browser `args`; patch `0036` also normalizes them
for direct executable launches. No JavaScript init-script injection is required.
One browser launch has one immutable persona, shared with its renderers/workers;
these are not independent per-BrowserContext identities.

## Flags and defaults

Without `--fingerprint`, every launch draws a random seed. The identity stays the
same until the browser exits, and the next start draws another one, also when the
browser relaunches itself. `--fingerprint=<seed>` pins it: the same seed gives the
same values on every start. `--fingerprint=off` disables persona overrides as
described below. Closing the last window does not always end the process (background
mode, macOS); the identity changes only once the process has exited.

The seed picks CPU cores with memory, screen size, and the Canvas/WebGL/audio
perturbation. It varies the GPU name only in headless mode and without a
working GPU, and never fonts, user agent or voices. An
explicit field flag always wins over the seed. This applies from Chromium 159 on;
older builds kept fixed values and needed `--fingerprint` to be present.

| Flag | Current implementation |
|---|---|
| `--fingerprint=<seed>` | Nonzero decimal uint64 seed that pins the identity. Absent or bare: a new random seed per launch. SDK launches also draw one each time, persistent profiles included, unless `persist_fingerprint=True` / `persistFingerprint: true` reuses the one saved with the profile. |
| `--fingerprint-platform` | `windows` / `Win32`, `macos` / `MacIntel`, `linux` / `Linux x86_64`. Same-OS generic aliases retain native high-entropy OS fields; cross-OS aliases use declared desktop defaults. |
| `--fingerprint-gpu-backend` | `native` (ordinary launch default) / `compatibility`. Native suppresses legacy noise, Bridge and capability/identity overrides. Explicit `pixel-noise=seeded` is a separate opt-in readback policy, not an identity override. Synthetic tests default to compatibility unless native is explicit. |
| `--fingerprint-pixel-noise` | `native` / `seeded`, default **seeded**. Seed-stable RGB perturbation for supported Canvas 8-bit paths and bounded opaque default-framebuffer WebGL RGBA8 TypedArray readback. Requires a valid effective canvas seed; off/global noise=false wins. No automatic synthetic mode, Bridge or GPU identity changes. New patches require a rebuilt binary; see [scope and verification](pixel-noise.md). |
| `--fingerprint-gpu-vendor` | Explicit WebGL `UNMASKED_VENDOR_WEBGL` presentation in **compatibility** mode on nonsuppressed contexts. Native mode retains the real identity. From 159 on it also applies in the default mode when headless or drawn in software. |
| `--fingerprint-gpu-renderer` | Explicit WebGL `UNMASKED_RENDERER_WEBGL` presentation under the same compatibility/context guards. Public WebGPU keeps its complete native Dawn identity. |
| `--fingerprint-hardware-concurrency` | `navigator.hardwareConcurrency`, picked by the seed together with the memory (PC 4–24, Mac 8–12); **8** when only the memory is set. SDK accepts integers 1–128. Does not allocate or emulate CPU cores. |
| `--fingerprint-device-memory` | `navigator.deviceMemory`, picked by the seed (8, 16 or 32 GB); **8** when only the cores are set; positive values up to 32 are rounded to the nearest supported bucket: 0.25, 0.5, 1, 2, 4, 8, 16, 32. Does not change V8 heap limits. |
| `--fingerprint-screen-width` | Picked by the seed: 1920×1080, 1920×1200, 2560×1440, 2560×1600 or 3440×1440 on Windows/Linux; 1440×900, 1680×1050, 1920×1080 or 2560×1440 on macOS. Once any geometry flag is set, the default is **1920** (**1440** on macOS). DIP screen geometry uses the launch display backend, not isolated screen getters. |
| `--fingerprint-screen-height` | Picked with the width; otherwise **1080** on Windows/Linux, **900** on macOS. Width/height must be positive integers no greater than 32768. |
| `--fingerprint-brand` | `Chrome`, `Edge`, `Opera`, `Vivaldi` (case-insensitive). Changes UA/Client Hints branding, not the browser engine or vendor-specific features. |
| `--fingerprint-brand-version` | Numeric browser-brand version. Chrome also uses it for its engine token unless an explicit `uxr-ua-full-version` wins. Edge/Opera/Vivaldi retain a separate Chromium engine version and append `Edg` / `OPR` / `Vivaldi` UA tokens. |
| `--fingerprint-platform-version` | Numeric Client Hints platform version. Does not change the host OS. |
| `--fingerprint-timezone` | IANA timezone, for example `America/New_York`. Also retained in off mode when explicitly supplied. |
| `--fingerprint-locale` | Language tag, for example `en-US`; normalized language configuration and Accept-Language. Also retained in off mode when explicitly supplied. |
| `--fingerprint-storage-quota` | Integer **MiB** (1024² bytes), default **102400 MiB**. Launch-local browser quota policy, shared by origin estimates, Storage Buckets and legacy quota APIs. `0` is a valid zero quota. |
| `--fingerprint-taskbar-height` | Default **48** Windows, **95** macOS, **0** Linux. Reserves that height from the emulated work area; does not resize the physical OS taskbar/dock. |
| `--fingerprint-windows-font-metrics` | Opt-in Linux → Windows font metric alignment. Requires a Windows persona and actual matching Windows font files; otherwise no-op. See the font boundary below. |
| `--fingerprint-font-policy` / `--fingerprint-font-whitelist` | `native` / `restricted`. Restricted requires 1–256 installed family names and checks resolved native fonts, fallback and Local Font Access. Downloaded author fonts remain usable. |
| `--fingerprint-audio-render` / `--fingerprint-audio-seed` | `native` / `isolated` (default). Isolation processes the actual audio output bus; requires a nonzero decimal uint64 audio seed or fingerprint seed. Sample rates/devices remain native. |
| `--fingerprint-audio-sample-rate` / `--fingerprint-audio-output-latency` / `--fingerprint-audio-max-channel-count` | 3000–768000 Hz / seconds 0–1 / 1–32. Rate of a context that names none, reported output latency, and an upper bound on channels (never more than the device has). A claimed Windows or macOS on another host defaults to 48000 Hz, and to a typical latency when the host has no sound card. |
| `--fingerprint-media-devices` | `auto` (default) / `persona` / `native`. `auto` lists the claimed system's microphone, speakers and camera only when the claimed OS is not the host's. Captures then come from Chromium's fake devices: a test picture and beeps, not a real camera. |
| `--fingerprint-microphones` / `-speakers` / `-cameras` | Number of devices, 0–8, default 1. Only with persona devices. |
| `--fingerprint-microphone-labels` / `-speaker-labels` / `-camera-labels` | Device names separated by `\|`. Only with persona devices. |
| `--fingerprint-webauthn-uvpaa` | `true` / `false`: whether a platform authenticator (Windows Hello, Touch ID) is reported. Default: the host's answer, or that of the claimed OS when it differs. It does not add an authenticator. |
| `--fingerprint-webrtc-udp-proxy` | `socks5` / `off`. Sends WebRTC UDP through the SOCKS5 proxy's relay. On by default behind a single `socks5://` proxy; the proxy must support UDP ASSOCIATE, otherwise UDP stays closed. See below. |
| `--fingerprint-timer-resolution` | Decimal integer **milliseconds**, 0–1000. Zero/unset keeps native precision; positive values quantize V8 wall clocks and Blink public timestamps. |
| `--fingerprint-codec-h264/vp8/vp9/av1/hevc` | Set each family separately to `native` / `disabled`; an explicit empty value also disables it. Shared capability and operation restrictions never add codec support. See the backend boundary below. |
| `--fingerprint-max-touch-points` / `--fingerprint-pointer` / `--fingerprint-hover` | 0–16 / `fine,coarse,none` / `hover,none`. Configure WebPreferences; fine plus positive touch points enables mixed input. Invalid combinations fail before snapshot publication. |
| `--fingerprint-color-scheme` / `--fingerprint-preferred-contrast` | `light,dark` / `no-preference,more,less`. Effective settings drive both CSS queries and styling. |
| `--fingerprint-forced-colors` | `active,none,true,false,1,0`; also controls actual author-style color replacement. |
| `--fingerprint-reduced-motion/reduced-transparency/inverted-colors` | Separate boolean switches applied to effective WebPreferences. |
| `--fingerprint-hdr` / `--fingerprint-keyboard-layout` | Public values must be `native`. Synthetic keyboard fixtures additionally accept `us` / `en-US`; they do not install an input layout. |
| `--fingerprint-webrtc-ip` | Literal IPv4/IPv6 or `auto`. Rewrites **local presentation copies** of ICE candidates, SDP and stats. `geoip=True` / `geoip: true` supplies the resolved exit IP unless an explicit IP wins. See routing/resolution below. |
| `--fingerprint-noise=false` | Keeps identity seeds and disables fingerprint perturbation paths, including optional graph audio isolation and compatibility Canvas text metrics. |
| `--fingerprint=off` | Native-persona debug mode. Also accepts `false`, `0`, `disable`, `disabled` (case-insensitive). Removes fingerprint seeds/platform and identity overrides; explicit locale/timezone remain. |
| `--fingerprint-allow-3p-cookies` | Launch-only opt-in for third-party cookies; default **off**. Removes the presence-only phaseout test switch and applies the cookie backend policy without changing persisted preferences. |
| `--fingerprint-sapi-voices=false` | Keeps the host's voices. By default a claimed Windows or macOS on another host lists that system's voices; speaking one fires the usual events but makes no sound. With the host's own OS the native inventory is used. |
| `--enable-blink-features=FakeShadowRoot` | Explicit Blink feature: exposes closed **author** roots through `element.shadowRoot`. Default off; UA-internal roots and native `OpenShadowRoot()` semantics remain unchanged. |

Public boolean flags accept `true/1/on/enable/enabled` (or no value), and
`false/0/off/disable/disabled`. SDKs reject malformed public numeric/boolean
values before launch. An explicit `--uxr-*` field normally takes precedence over
its public alias; conflicting geometry aliases are rejected in SDK synthetic
geometry mode. Use `--key=value`, not two separate arguments.

## Identity templates are not a measured device pool

Ordinary seeded launches with a window and a working GPU do not present a
generated GPU. Synthetic
tests retain platform-compatible tuples: three Windows, three Linux, three
macOS ARM and two macOS Intel templates. Their weights are deterministic test
choices, **not measured market shares**. Explicit public WebGL hints require
compatibility mode and remain presentation-only: recognized one-sided hints select a compatible counterpart;
unknown one-sided hints leave the missing side empty rather than borrowing an
unrelated native identity. Complete explicit pairs remain the caller's values
only when the context guard permits presentation.

Ordinary launches default to the shared native GPU policy introduced by
`0158`–`0164` and made the default by `0172`–`0173`. Python and Node no longer
inject `--ignore-gpu-blocklist`; native driver restrictions and fallback apply.

On Linux, Chromix adds `--enable-unsafe-swiftshader` unless you pass
`--disable-software-rasterizer`. Chromium 159 otherwise gives pages no WebGL in
headless mode or on a machine without a GPU. Headless mode then always uses
SwiftShader, as before 159, even next to a GPU; pass `--enable-gpu` to use the
GPU. With a window it is only the fallback. Upstream calls the switch unsafe because SwiftShader compiles shaders
from untrusted pages on the CPU.

In headless mode, and in any context drawn in software, pages are told about a
GPU picked by the seed for the claimed OS instead of SwiftShader (patches
`0278`–`0285`, Chromium 159). It is another one on every launch, stays while the
browser runs and is pinned by `--fingerprint=<seed>`. With a window, a working
GPU keeps its real name. `--fingerprint-gpu-vendor` and `--fingerprint-gpu-renderer`
name the GPU themselves; `--fingerprint-gpu-backend=native` and
`--fingerprint=off` turn this off.

Only the name and what can be adjusted safely follow the choice: limits are
lowered to those of Direct3D 11 or Metal, ETC/ASTC textures are hidden on GPUs
without them, and shader precision reads as on a GPU. Limits where SwiftShader is
below a real GPU stay as they are, for example `MAX_TEXTURE_SIZE` 8192 instead of
16384, because a page would fail when using more. Drawing speed and the exact
pixels are still those of the real renderer, and `requestAdapter()` still returns
null where there is no WebGPU. A detector that checks these can tell.

Patches `0101`/`0102` and `0147` use the actual drawing buffer's provider metadata
and unmodified `GL_RENDERER`. ANGLE SwiftShader/WARP/null, Microsoft Basic Render
Driver and recognized native software renderers suppress these overrides, even with
GPU compositing enabled; from 159 on they present the seeded GPU described above. Context restoration rechecks the current provider; it
does not mutate the launch persona or poison another context's identity.

Patch `0148` preserves the complete native Dawn adapter identity in public mode,
including when WebGL strings were explicitly configured. WebGL and WebGPU may
legitimately use different GPUs on hybrid systems. Headless mode is the exception:
there vendor and architecture name the presented GPU, and limits and features stay native. WebGPU template/explicit
identity overrides require synthetic mode; fallback adapters still stay native.

Public GPU identity flags preserve actual GL limits, extensions, shader
precision, readback and Dawn capabilities. Changing a string does not provide
another GPU backend. CPU/RAM getters similarly do not change scheduling,
SIMD/Wasm support or allocation limits.

The older independently seeded hardware/display and GL-capability test paths
and GPU identity templates require `--uxr-synthetic-device-tests=true`. They are separate from the
public defaults above. Legacy font substitutions and Canvas readback/
export noise also remain synthetic-test opt-ins. The separate [explicit pixel-noise mode](pixel-noise.md) enables supported pixel paths without synthetic device settings. WebGL capability/audio/client-rect
getter-only perturbations have **not** been restored by this compatibility work.

[Measured device mode](device-pool.md) selects evidence-backed whole native
records and launches with `--fingerprint=off`. It does not use these defaults
or convert these GPU templates into measured hardware records.

## Backend policy boundaries

See [backend policy and runnable acceptance](backend-policy.md) for patch wiring
and the full matrix. Audio isolation uses a seed-dependent rounding threshold
on a `2^-20` sample grid after actual node processing. It preserves graph
consistency but does not prove cross-platform DSP equivalence or physical-device
privacy. `noise=false` and off mode disable that processing.

Codec disabling applies to the shared supported-types layer, renderer
DecoderSelector, WebCodecs encoders, MediaRecorder and WebRTC software/hardware
factories. DRM, remote/Media Foundation decoders and other utility/GPU paths
still need matching native integration tests. The legacy
`supported[,smooth][,power-efficient]` values only reduce capability results;
they cannot enable playback, acceleration or a missing codec.

Touch `none` with a positive count, `coarse` with zero, and `none` with hover
are rejected. Preferences describe effective settings; injected test input is
not a physical touchscreen. HDR/gamut remain tied to the actual display.

## Geometry and quota semantics

- Supplying only one screen dimension or a taskbar/work-area field completes
  the missing screen dimensions from the platform defaults and leaves the
  screen out of what the seed picks.
- Available width/height cannot exceed screen dimensions; taskbar height must
  agree with an explicitly supplied available height. Native window size and
  page viewport are distinct from screen size. SDK default page viewport stays
  native unless explicit viewport or synthetic geometry is requested.
- Quota is a browser-side policy, not a renderer-only `storage.estimate()` lie.
  Real usage, disk exhaustion, per-bucket caps and native errors remain;
  explicit DevTools quota overrides take precedence. Static origin/bucket
  reporting returns the effective override rather than a disk-based estimate
  or a larger requested bucket cap. An explicit zero override means no new
  allocation; it is not the native zero/unlimited sentinel. Privileged
  unlimited storage keeps its native policy. This is not a disk-size
  reservation. The maximum accepted MiB value is **8796093022207**, checked
  before multiplication into signed 64-bit bytes.

## WebRTC IP and proxy resolution

An explicit IP is parsed as a literal, never as a hostname. The presentation
override covers local `icecandidate` events, candidate address/related-address
fields, local SDP including offer/answer results, local candidate stats and
local candidate-error addresses. Remote candidates/descriptions are untouched.
Zero placeholders and TURN relay allocations are preserved. No candidates or
successful STUN responses are fabricated.

An exact published local SDP passed back to `setLocalDescription()` is restored
to its cached native SDP before libwebrtc parses it. Arbitrarily edited SDP is
not reverse-guessed. Publishing substituted addresses to a peer still does not
make them reachable: the actual socket/proxy/TURN configuration owns routing.

### Python / Node

- Resolve before Playwright launch through the **effective** proxy (including
  launch/context proxy overrides or a single raw `--proxy-server`).
- `auto` and GeoIP use the SDK's existing `http://ip-api.com` JSON endpoint;
  GeoIP resolves timezone/locale and reuses the same exit IP without a second
  lookup. Explicit timezone/locale/IP win. This HTTP metadata is not independent
  verification of a route.
- Metadata transport supports HTTP/HTTPS proxies and SOCKS4/4a/5/5h (`socks`
  means SOCKS5). SOCKS5 username/password authentication is supported by the
  **metadata client**. SOCKS5/4a resolve destination names at the proxy; SOCKS4
  needs local IPv4 DNS. This does not add SOCKS authentication or every URL
  alias to Chromium/Playwright's browser proxy backend.
- No environment proxy discovery, redirect following, direct fallback or
  alternate proxy retry. PAC/auto-detect and multi-route raw configurations are
  rejected for metadata lookup. Empty raw proxies, raw proxy credentials and
  different simultaneous raw/Playwright proxy endpoints are rejected; matching
  endpoints may retain the high-level proxy credentials. Omitted default ports
  and equivalent IPv6 spellings do not create a false conflict. A proxy
  conflicting with `--no-proxy-server` is rejected. Without a high-level proxy,
  `--no-proxy-server` selects direct even if other raw proxy flags are present.
  Failures stop launch.
- Default total timeout is 10 seconds, configurable by
  `CLOAKBROWSER_GEOIP_TIMEOUT_SECONDS` in `(0, 60]`; response limit is 64 KiB.
  Python system DNS may outlast the deadline, but a late connection does not
  send the lookup request. Python needs IANA timezone data (for example `tzdata`
  on Windows).
- Proxied launches default to
  `--force-webrtc-ip-handling-policy=disable_non_proxied_udp` unless an explicit
  native policy was supplied. Raw PAC/auto-detect launches receive this default
  too, although metadata lookup still rejects those routes. Changing a later context's proxy does not change
  the browser's already frozen persona/IP.

### Direct executable

`--fingerprint-webrtc-ip=auto` resolves once via **https://api.ipify.org**, after
the browser network service is ready and before the first renderer snapshot.
It uses a 10-second deadline and 256-byte limit, no cookies, redirects, cache
or retry. Explicit fixed proxy routes use an isolated network context with no
bypass/fallback list. Without a command-line proxy it uses the system network
context; `--no-proxy-server` explicitly selects direct.

Native auto rejects empty explicit proxy routes, PAC/auto-detect, route lists
and proxy URIs containing credentials; `--no-proxy-server` takes precedence
over other raw proxy flags. Use the SDK's prelaunch resolution for metadata proxy credentials;
normal Chromium/Playwright proxy support still determines browser connectivity.
Failure aborts startup rather than switching to another route. The native
resolver checks that the persona is not frozen both before and after the
asynchronous lookup. Startup integration still requires a matching Chromium build test.

`webrtc-fake-srflx` and `webrtc-fake-srflx-allow-udp` remain retired. Supporting
`webrtc-ip` does not re-enable them.

Direct proxy-server/PAC/auto-detect launches also receive the non-proxied-UDP
restriction unless `--no-proxy-server` or an explicit native policy wins.

Behind a single `socks5://` proxy, WebRTC UDP uses the proxy's UDP ASSOCIATE
relay, with the same credentials as TCP. Nothing falls back to a direct route:
if the proxy refuses the relay, WebRTC gathers no UDP candidates. A page never
gets a candidate with an address of this machine, since these builds have no
mDNS names to hide it behind; two connections within one page therefore need a
STUN or TURN server. Use `--fingerprint-webrtc-udp-proxy=off` to keep UDP
disabled. The relay was checked with a compiled Linux x64 browser and a local
test proxy, not yet with a commercial one.

## Fonts, voices, cookies and off mode

Font metrics use bounded OS/2/hhea table reads only after the resolved family
matches the Windows-font allowlist. Missing/substituted fonts, invalid tables
and variable MVAR metrics leave native metrics unchanged. This aligns selected
ascent/descent/leading values, **not** the complete DirectWrite rasterizer,
hinting, glyph fallback or shaping. On Linux install the actual fonts or supply
`fonts_dir` / `fontsDir` so Fontconfig can load them; naming a font is not enough.

`font-policy=restricted` requires an explicit installed family pool; SDK font
directories can supply the default whitelist before validation. Resolved native
families and glyph fallback stay within that pool, including `src:local` lookup.
Missing pools use an empty mandatory fallback face. UTF-8 names survive the
renderer snapshot; ASCII case-insensitive family matching is not font-file
attestation. Author fonts downloaded through CSS remain available.

Voices, media devices and the WebAuthn platform authenticator answer for the
claimed OS when it is not the host's; on the same OS the native inventory and
backend are used. PDF plugin overrides still require
`--uxr-synthetic-device-tests=true`.

Third-party cookie opt-in changes the general launch policy, not SameSite/Secure
requirements or site-specific content blocks. It is not a promise that any
particular embedded login/payment flow completes.

For native-persona comparison, use only `--fingerprint=off`, with GeoIP off and
no explicit timezone/locale, Playwright emulation or other feature overrides.
Explicit cookie and `FakeShadowRoot` opt-ins are independent and can still be
applied. Off mode restores the patched UA/GPU/hardware/display/voice/noise and
automation getter controls; it does not uninstall ungoogled Chromium or undo
unrelated browser fixes.

## Examples

Use an executable rebuilt with this source stack:

```powershell
.\chrome.exe --fingerprint=42 --fingerprint-platform=windows `
  --fingerprint-brand=Edge --fingerprint-brand-version=152.0.0.0 `
  --fingerprint-hardware-concurrency=8 --fingerprint-device-memory=8 `
  --fingerprint-screen-width=1920 --fingerprint-screen-height=1080 `
  --fingerprint-taskbar-height=48 --fingerprint-storage-quota=102400 `
  --fingerprint-timezone=Asia/Shanghai --fingerprint-locale=zh-CN `
  --fingerprint-noise=false --fingerprint-allow-3p-cookies `
  --enable-blink-features=FakeShadowRoot
```

```python
from chromix import launch

browser = launch(
    proxy="http://127.0.0.1:8080",
    geoip=True,
    args=["--fingerprint=42", "--fingerprint-noise=false"],
)
browser.close()
```

```javascript
import { launch } from '@xiaoxiaofeihh/chromix';

const browser = await launch({
  proxy: 'http://127.0.0.1:8080',
  geoip: true,
  args: ['--fingerprint=42', '--fingerprint-noise=false'],
});
await browser.close();
```

## Verification scope

`tools/tests/test_fingerprint_features.py` compiles the public normalizer,
quota parser and shadow binding contracts. Backend tests execute extracted
GPU/IP/font helpers; GPU/WebRTC suites retain native capability/STUN invariants.
SDK suites exercise all launch paths plus loopback HTTP/TLS/SOCKS transports.
`tools/tests/test_fingerprint_quota_backend.py` round-trips independent quota
source excerpts and compiles the actual reporting/allocation-check methods
against callback/database shims. It covers bucket caps, zero overrides, native
errors, default/named buckets, privileged storage and asynchronous DevTools changes.
These are not full Chromium translation-unit builds or browser acceptance.

The [native regression gate](fingerprint-acceptance.md) must run on an executable
from this exact source stack. No matching rebuilt browser or passing release
gate has been recorded for this compatibility update. In particular, native
startup auto, storage writes/buckets, third-party cookie behavior, cross-OS
font rendering and speech synthesis still need integration evidence.
