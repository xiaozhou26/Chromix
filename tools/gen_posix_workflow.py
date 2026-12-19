#!/usr/bin/env python3
"""Generate .github/workflows/build-posix-github.yml deterministically.

The generator exists because posix-2..posix-8 must stay byte-identical apart
from stage numbers; editing eight job blocks by hand drifts. Tests in
tools/tests/test_cross_platform_build.py assert the generated file matches a
fresh run of this script.
"""
from pathlib import Path

OUT = Path(".github/workflows/build-posix-github.yml")
STAGES = 8

HEADER = """# GitHub-hosted POSIX (Linux x64/arm64, macOS x64/arm64) build, modeled on
# ungoogled-chromium-portablelinux's prep/build_part_01..10 chain and
# ungoogled-chromium-macos' retrieve-resources/build_job_01..20 chain: a full
# Chromium build exceeds the 6h single-job limit, so posix-1..posix-8 run
# under a self-imposed ~5h budget via `timeout -k`, then snapshot the work
# tree with tar|zstd (mtimes preserved for ninja) uploaded as artifacts; the
# next stage restores and resumes ninja incrementally until it returns 0.
name: build-posix-github

on:
  workflow_call:
    inputs:
      platform:
        required: true
        type: string
      arch:
        required: true
        type: string
      runner:
        required: true
        type: string
      artifact:
        required: true
        type: string
      max-stages:
        required: false
        type: number
        default: 8
      build_profile:
        required: false
        type: string
        default: fast
      compile_jobs:
        required: false
        type: string
        default: auto
      resume_migration:
        required: false
        type: string
        default: ''
      resume_run_id:
        required: false
        type: string
        default: ''
      resume_tree_stage:
        required: false
        type: string
        default: '7'
      resume_artifact_ids:
        required: false
        type: string
        default: ''
      resume_attempt:
        required: false
        type: string
        default: '1'
      linux157_locale_recovery:
        description: 'Restore only compiled x64 run44578881741 and migrate only reviewed0236/0237 locale additions (226 to228)'
        required: false
        type: boolean
        default: false
      linux157_post_gn_recovery:
        description: 'Restore only the latest reviewed Linux157 post-GN donor for tool-only libclang repair'
        required: false
        type: boolean
        default: false
      linux157_pre_gn_recovery:
        description: 'Restore only the reviewed Linux157 stage1 pre-GN donor; no fresh fallback'
        required: false
        type: boolean
        default: false
      macos_compile_release:
        description: 'macOS only: publish integrity-verified compiled bundles; runtime diagnostics are nonblocking (automatic for 157, never for frozen mac156 recovery)'
        required: false
        type: boolean
        default: false
      use_upstream_cache:
        required: false
        type: boolean
        default: true
    secrets:
      UPSTREAM_ACTIONS_TOKEN:
        required: false

permissions:
  contents: read
  actions: read

concurrency:
  # Isolate caller workflows without cancelling the legacy aggregate run.
  group: build-posix-${{ github.workflow }}-${{ inputs.platform }}-${{ inputs.arch }}-${{ github.ref }}
  cancel-in-progress: false

env:
  DEPOT_TOOLS_METRICS: '0'
  DEPOT_TOOLS_COLLECT_METRICS: '0'
  CHROMIX_JOBS: ${{ inputs.compile_jobs }}

jobs:
"""

LINUX_CLEAN = """      - name: Free Linux disk space
        if: runner.os == 'Linux'
        run: |
          sudo rm -rf /usr/local/lib/android /usr/local/.ghcup /usr/lib/jvm \\
            /usr/local/share/boost /usr/share/swift \\
            /usr/lib/dotnet /usr/lib/google-cloud-sdk
          sudo docker system prune -af || true
          df -h

      # Match Chromium's install-build-deps; Go is pinned by setup-go below.
      - name: Install Linux build dependencies
        if: runner.os == 'Linux'
        run: |
          set -euo pipefail
          sudo apt-get update
          sudo apt-get install -y \\
            apparmor-utils bison clang clang-format cmake curl flex g++ git gperf \\
            libasound2-dev libatk1.0-dev libcups2-dev libdrm-dev libegl1-mesa-dev \\
            libevent-dev libflac-dev libgbm-dev libglib2.0-dev libgtk-3-dev \\
            libjpeg-dev libnss3-dev libopus-dev libpam0g-dev libpci-dev \\
            libpipewire-0.3-dev libpulse-dev libspeechd-dev libudev-dev \\
            libva-dev libvpx-dev libwebp-dev libx11-xcb-dev libxcb-dri3-dev \\
            libxshmfence-dev libxslt1-dev libxss-dev libxtst-dev mesa-common-dev \\
            ninja-build pkg-config python3-jinja2 python3-pyparsing \\
            python3-setuptools python3-six rsync uuid-dev xz-utils yasm zip unzip \\
            zstd patch file

      - name: Install restored-build Ninja v6
        if: runner.os == 'Linux' && inputs.use_upstream_cache
        run: |
          set -euo pipefail
          case "$(uname -m)" in
            x86_64)
              NINJA_ARCHIVE=ninja-linux.zip
              NINJA_SHA256=6f98805688d19672bd699fbbfa2c2cf0fc054ac3df1f0e6a47664d963d530255 ;;
            aarch64)
              NINJA_ARCHIVE=ninja-linux-aarch64.zip
              NINJA_SHA256=5c25c6570b0155e95fce5918cb95f1ad9870df5768653afe128db822301a05a1 ;;
            *) exit 1 ;;
          esac
          NINJA_DIR="$(mktemp -d "${RUNNER_TEMP}/chromix-ninja-v6.XXXXXX")"
          curl --fail --location --retry 3 --max-time 120 --max-filesize 2097152 \\
            "https://github.com/ninja-build/ninja/releases/download/v1.12.1/${NINJA_ARCHIVE}" \\
            -o "${NINJA_DIR}/ninja.zip"
          printf '%s  %s\\n' "$NINJA_SHA256" "${NINJA_DIR}/ninja.zip" | sha256sum --check --strict
          unzip -q "${NINJA_DIR}/ninja.zip" ninja -d "$NINJA_DIR"
          rm "${NINJA_DIR}/ninja.zip"
          chmod +x "${NINJA_DIR}/ninja"
          test "$("${NINJA_DIR}/ninja" --version)" = 1.12.1
          printf '%s\\n' "$NINJA_DIR" >> "$GITHUB_PATH"
"""

MAC_STEPS = """      - name: Select compatible Xcode
        if: runner.os == 'macOS'
        run: bash build/macos/select-xcode.sh

      - name: Free macOS disk space
        if: runner.os == 'macOS'
        run: |
          set -euo pipefail
          python3 build/macos/free-disk-space.py 2>&1 | tee "${RUNNER_TEMP}/chromix-logs/disk-cleanup.log"

      - name: Inspect macOS toolchain
        if: runner.os == 'macOS'
        run: |
          {
            sw_vers
            xcode-select -p
            xcodebuild -version
            xcrun --sdk macosx --show-sdk-version
            xcrun --sdk macosx --show-sdk-path
          } 2>&1 | tee "${RUNNER_TEMP}/chromix-logs/xcode.log"

      - name: Disable Spotlight indexing
        if: runner.os == 'macOS'
        run: |
          set -euo pipefail
          volume=/System/Volumes/Data
          for attempt in 1 2 3; do
            if sudo mdutil -i off "$volume"; then
              echo "Requested indexing disable on $volume"
            fi
            if status=$(sudo mdutil -s "$volume"); then
              printf '%s\\n' "$status"
              if printf '%s\\n' "$status" | grep -Eq '^[[:space:]]*Indexing( and searching)? disabled\\.[[:space:]]*$'; then
                exit 0
              fi
            fi
            if [ "$attempt" -lt 3 ]; then sleep 3; fi
          done
          echo "::error::Unable to verify Spotlight indexing is disabled on $volume"
          exit 1

      # Chromium supplies clang; Homebrew supplies the remaining build tools.
      - name: Install macOS build tools
        if: runner.os == 'macOS'
        run: bash build/macos/install-tools.sh
"""

NODE_PY = """      - name: Set up Node.js
        uses: actions/setup-node@v4
        with:
          node-version: '24.20.0'

      - name: Set up Go
        uses: actions/setup-go@v5
        with:
          go-version: '1.27.1'
          cache: false

      - name: Verify Go version
        run: |
          go version
          test "$(go env GOVERSION)" = go1.27.1

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.13'
"""

PIN_VERSION = """      - name: Resolve platform Chromium version
        env:
          BUILD_PLATFORM: ${{ inputs.platform }}
        run: |
          set -euo pipefail
          CHROMIUM_VERSION="$(python3 tools/platform_pins.py --platform "$BUILD_PLATFORM" --field ChromiumVersion)"
          echo "CHROMIUM_VERSION=$CHROMIUM_VERSION" >> "$GITHUB_ENV"
"""

SDK_PREFLIGHT = """      - name: Verify complete Mac SDK contents
        if: runner.os == 'macOS' && inputs.use_upstream_cache
        run: python3 tools/inspect_macos_sdk.py --report "${RUNNER_TEMP}/chromix-logs/sdk-content.json"
"""

CACHE_RESTORE = """      # The pinned download cache is deliberately outside the tree snapshot;
      # re-warm it first so a resumed preparation does not redownload archives.
      - name: Restore pinned source downloads
        uses: actions/cache@v4
        with:
          path: ${{ runner.temp }}/chromix-build/download_cache
          key: ${{ runner.os }}-${{ inputs.platform }}-${{ inputs.arch }}-downloads-v2-${{ env.CHROMIUM_VERSION }}-${{ hashFiles('CHROMIUM_VERSION', 'CHROMIUM_LINUX_VERSION', 'CHROMIUM_MACOS_VERSION', 'build/ungoogled-revisions.psd1', 'tools/platform_pins.py', 'build/prepare-ungoogled.sh') }}
          restore-keys: |
            ${{ runner.os }}-${{ inputs.platform }}-${{ inputs.arch }}-downloads-v2-
"""


def run_step(stage: int, first_stage: int = 1) -> str:
    # GHA expressions use ${{ ... }}, so f-strings cannot carry them (their
    # braces would collapse to single braces). Use token replacement instead.
    # For stage 1 no restore argument exists; the continuation chain must stay
    # valid shell, so the token sits inline rather than as a standalone line.
    if stage > first_stage:
        restore_args = (
            '--from-snapshot "${RUNNER_TEMP}/chromix-restore" '
            "\\\n            "
        )
    else:
        restore_args = ""
    return (
        """      - name: Run stage __STAGE__
        id: stage
        env:
          CHROMIX_BUILD_PROFILE: ${{ inputs.build_profile }}
          CHROMIX_LINUX157_PRE_GN_RECOVERY: ${{ inputs.linux157_pre_gn_recovery && '1' || '0' }}
          CHROMIX_LINUX157_POST_GN_RECOVERY: ${{ inputs.linux157_post_gn_recovery && '1' || '0' }}
          CHROMIX_LINUX157_LOCALE_RECOVERY: ${{ inputs.linux157_locale_recovery && '1' || '0' }}
          CHROMIX_MACOS_COMPILE_RELEASE: ${{ inputs.platform == 'macos' && inputs.macos_compile_release && '1' || '0' }}
          # Mac runtime gates need 45m in addition to packaging/checkpoint reserve.
          CHROMIX_RESERVE_MINUTES: ${{ inputs.platform == 'macos' && '90' || inputs['max-stages'] == 1 && '15' || '45' }}
          CHROMIX_USE_UPSTREAM_CACHE: ${{ inputs.use_upstream_cache && '1' || '0' }}
          GH_TOKEN: ${{ secrets.UPSTREAM_ACTIONS_TOKEN || github.token }}
        run: |
          set -euo pipefail
          NOW_EPOCH="$(date +%s)"
          DEADLINE_EPOCH=$(( NOW_EPOCH + 300 * 60 ))
          JOB_DEADLINE_EPOCH=$(( CHROMIX_JOB_START_EPOCH + 330 * 60 ))
          if [ "$DEADLINE_EPOCH" -gt "$JOB_DEADLINE_EPOCH" ]; then
            DEADLINE_EPOCH="$JOB_DEADLINE_EPOCH"
          fi
          if build/posix/ci-stage.sh \\
            --platform '${{ inputs.platform }}' --arch '${{ inputs.arch }}' \\
            --workdir "${RUNNER_TEMP}/chromix-build" \\
            --stage-index __STAGE__ --max-stages '${{ inputs['max-stages'] }}' __RESTORE_ARGS__--deadline-epoch "$DEADLINE_EPOCH" \\
            2>&1 | tee "${RUNNER_TEMP}/chromix-logs/stage-__STAGE__.log"; then
            exit 0
          else
            # Capture both statuses before any command overwrites PIPESTATUS.
            codes=("${PIPESTATUS[@]}")
            if [ "${codes[0]}" -ne 0 ]; then exit "${codes[0]}"; fi
            exit "${codes[1]}"
          fi
"""
    ).replace("__STAGE__", str(stage)).replace("__RESTORE_ARGS__", restore_args)

DOWNLOAD_STEP = """      - name: Record exact mac156 handoff producer attempt
        if: inputs.resume_migration == 'mac156-arm64-hevc' || inputs.resume_migration == 'mac156-x64-stage3' || inputs.resume_migration == 'mac156-x64-stage2' || inputs.resume_migration == 'mac156-arm64-stage1' || inputs.resume_migration == 'mac156-arm64-stage8' || inputs.resume_migration == 'mac156-x64-stage8'
        env:
          PRODUCER_ATTEMPT: ${{ needs.posix-%(prev)d.outputs.snapshot_attempt }}
        run: echo "CHROMIX_PREVIOUS_ATTEMPT=$PRODUCER_ATTEMPT" >> "$GITHUB_ENV"
      - name: Download tree from previous stage
        if: success()
        uses: actions/download-artifact@v4
        with:
          pattern: ${{ inputs.artifact }}-tree-s%(prev)d-attempt-${{ needs.posix-%(prev)d.outputs.snapshot_attempt }}-part*
          merge-multiple: true
          path: ${{ runner.temp }}/chromix-restore
"""

RESUME_STEPS = """      - name: Validate selected POSIX checkpoint
        id: resume
        if: inputs.resume_run_id != ''
        env:
          GH_TOKEN: ${{ github.token }}
          SNAPSHOT_RUN_ID: ${{ inputs.resume_run_id }}
          SNAPSHOT_STAGE: ${{ inputs.resume_tree_stage }}
          SNAPSHOT_ATTEMPT: ${{ inputs.resume_attempt }}
          SNAPSHOT_ARTIFACT_IDS: ${{ inputs.resume_artifact_ids }}
          BUILD_PLATFORM: ${{ inputs.platform }}
          BUILD_PROFILE: ${{ inputs.build_profile }}
          CACHE_REQUIRED: ${{ inputs.use_upstream_cache }}
          RECOVERY_BRANCH: ${{ github.ref_name }}
          RECOVERY_EVENT: ${{ github.event_name }}
        run: |
          set -euo pipefail
          # Linux159 has no upstream cache; its checkpoints come from source builds.
          if [ "$BUILD_PLATFORM:$CHROMIUM_VERSION" = linux:159.0.8154.58 ]; then
            test "$CACHE_REQUIRED" = false
          else
            test "$CACHE_REQUIRED" = true
          fi
          if [ "$BUILD_PLATFORM" = linux ] && [ '${{ inputs.arch }}' = x64 ] &&
             [ "$RECOVERY_EVENT" = workflow_dispatch ] &&
             [ "$SNAPSHOT_RUN_ID" = 38149695142 ] && [ "$SNAPSHOT_STAGE" = 2 ] &&
             [ "$SNAPSHOT_ATTEMPT" = 1 ] && [ "$SNAPSHOT_ARTIFACT_IDS" = 11718904327 ] &&
             [ "$RECOVERY_BRANCH" = build/linux155-stage2-controller-link ]; then
            RECOVERY_BRANCH=build/chromium155-donors-20261011
          elif [ "$BUILD_PLATFORM" = linux ] && [ '${{ inputs.arch }}' = x64 ] &&
               [ "$RECOVERY_EVENT" = workflow_dispatch ] &&
               [ "$SNAPSHOT_RUN_ID" = 38204495350 ] && [ "$SNAPSHOT_STAGE" = 1 ] &&
               [ "$SNAPSHOT_ATTEMPT" = 1 ] && [ "$SNAPSHOT_ARTIFACT_IDS" = 11733517946 ] &&
               [ "$RECOVERY_BRANCH" = build/linux155-compiled-png-recovery ]; then
            RECOVERY_BRANCH=build/linux155-stage2-controller-link
          elif [ "$BUILD_PLATFORM" = linux ] && [ '${{ inputs.arch }}' = arm64 ] &&
               [ "$RECOVERY_EVENT" = workflow_dispatch ] && [ "${BUILD_PROFILE:-}" = fast ] &&
               [ "$SNAPSHOT_RUN_ID" = 38147746377 ] && [ "$SNAPSHOT_STAGE" = 4 ] &&
               [ "$SNAPSHOT_ATTEMPT" = 1 ] && [ "$SNAPSHOT_ARTIFACT_IDS" = 11734746823 ] &&
               [ "$RECOVERY_BRANCH" = build/linux155-arm64-stage4-recovery ]; then
            RECOVERY_BRANCH=build/chromium155-donors-20261011
          fi
          if [ '${{ inputs.resume_migration }}' = mac156-x64-stage3 ]; then
            python3 tools/validate_macos156_x64_stage3_checkpoint.py --mode metadata \\
              --report "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json"
          elif [ '${{ inputs.resume_migration }}' = mac156-x64-stage2 ]; then
            python3 tools/validate_macos156_x64_stage2_checkpoint.py --mode metadata \\
              --report "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json"
          elif [ '${{ inputs.resume_migration }}' = mac156-arm64-hevc ]; then
            python3 tools/migrate_macos156_hevc_snapshot.py --mode metadata \\
              --report "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json"
          elif [ '${{ inputs.resume_migration }}' = mac156-arm64-stage1 ]; then
            python3 tools/validate_macos156_arm64_stage1_checkpoint.py --mode metadata \\
              --report "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json"
          elif [ '${{ inputs.resume_migration }}' = mac156-arm64-stage8 ]; then
            python3 tools/validate_macos156_arm64_stage8_checkpoint.py --mode metadata \\
              --report "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json"
          elif [ '${{ inputs.resume_migration }}' = mac156-x64-stage8 ]; then
            python3 tools/validate_macos156_x64_stage8_checkpoint.py --mode metadata \\
              --report "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json"
          elif [ '${{ inputs.resume_migration }}' = linux156-ts ]; then
            test "$BUILD_PLATFORM" = linux
            test "$BUILD_PROFILE" = fast
            test "$SNAPSHOT_STAGE" = 1
            test "$SNAPSHOT_ATTEMPT" = 1
            if [ '${{ inputs.arch }}' = x64 ]; then
              test "$SNAPSHOT_RUN_ID:$SNAPSHOT_ARTIFACT_IDS" = 42457985068:13608199661
            else
              test "$SNAPSHOT_RUN_ID:$SNAPSHOT_ARTIFACT_IDS" = 42457987604:13609217709
            fi
            python3 tools/validate_linux156_ts_checkpoint.py --arch '${{ inputs.arch }}' \\
              --report "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json"
          else
            test -z '${{ inputs.resume_migration }}'
            python3 tools/validate_posix_snapshot.py --platform "$BUILD_PLATFORM" --arch '${{ inputs.arch }}' \\
              --recovery-branch "$RECOVERY_BRANCH" \\
              --report "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json"
          fi
      - name: Check out checkpoint patch definitions
        if: inputs.resume_run_id != ''
        uses: actions/checkout@v4
        with:
          ref: ${{ steps.resume.outputs.head_sha }}
          path: .chromix-previous-repo
          persist-credentials: false
      - name: Download selected POSIX checkpoint
        if: inputs.resume_run_id != ''
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          python3 tools/download_posix_snapshot.py \\
            --manifest "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json" \\
            --destination "${RUNNER_TEMP}/chromix-restore" \\
            --report "${RUNNER_TEMP}/chromix-logs/snapshot-download.json"
      - name: Restore and migrate selected POSIX checkpoint
        if: inputs.resume_run_id != ''
        run: |
          set -euo pipefail
          RESTORE="${RUNNER_TEMP}/chromix-restore"
          WORK="${RUNNER_TEMP}/chromix-build"
          test ! -e "$WORK/src"
          bash build/posix/restore-snapshot.sh "$RESTORE" "$WORK"
          if [ '${{ inputs.resume_migration }}' = mac156-x64-stage3 ]; then
            python3 tools/validate_macos156_x64_stage3_checkpoint.py --mode admit --workdir "$WORK" \\
              --previous-repo "$GITHUB_WORKSPACE/.chromix-previous-repo" --repo "$GITHUB_WORKSPACE" \\
              --origin "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json" \\
              --download-report "${RUNNER_TEMP}/chromix-logs/snapshot-download.json"
          elif [ '${{ inputs.resume_migration }}' = mac156-x64-stage2 ]; then
            python3 tools/validate_macos156_x64_stage2_checkpoint.py --mode admit --workdir "$WORK" \\
              --previous-repo "$GITHUB_WORKSPACE/.chromix-previous-repo" --repo "$GITHUB_WORKSPACE" \\
              --origin "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json" \\
              --download-report "${RUNNER_TEMP}/chromix-logs/snapshot-download.json"
          elif [ '${{ inputs.resume_migration }}' = mac156-arm64-hevc ]; then
            python3 tools/migrate_macos156_hevc_snapshot.py --mode admit --workdir "$WORK" \\
              --previous-repo "$GITHUB_WORKSPACE/.chromix-previous-repo" --repo "$GITHUB_WORKSPACE" \\
              --origin "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json" \\
              --download-report "${RUNNER_TEMP}/chromix-logs/snapshot-download.json"
          elif [ '${{ inputs.resume_migration }}' = mac156-arm64-stage1 ]; then
            python3 tools/validate_macos156_arm64_stage1_checkpoint.py --mode admit --workdir "$WORK" \\
              --previous-repo "$GITHUB_WORKSPACE/.chromix-previous-repo" --repo "$GITHUB_WORKSPACE" \\
              --origin "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json" \\
              --download-report "${RUNNER_TEMP}/chromix-logs/snapshot-download.json"
          elif [ '${{ inputs.resume_migration }}' = mac156-arm64-stage8 ]; then
            python3 tools/validate_macos156_arm64_stage8_checkpoint.py --mode admit --workdir "$WORK" \\
              --previous-repo "$GITHUB_WORKSPACE/.chromix-previous-repo" --repo "$GITHUB_WORKSPACE" \\
              --origin "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json" \\
              --download-report "${RUNNER_TEMP}/chromix-logs/snapshot-download.json"
          elif [ '${{ inputs.resume_migration }}' = mac156-x64-stage8 ]; then
            python3 tools/validate_macos156_x64_stage8_checkpoint.py --mode admit --workdir "$WORK" \\
              --previous-repo "$GITHUB_WORKSPACE/.chromix-previous-repo" --repo "$GITHUB_WORKSPACE" \\
              --origin "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json" \\
              --download-report "${RUNNER_TEMP}/chromix-logs/snapshot-download.json"
          elif [ '${{ inputs.resume_migration }}' = linux156-ts ]; then
            python3 tools/migrate_linux156_ts_snapshot.py --workdir "$WORK" \\
              --previous-repo "$GITHUB_WORKSPACE/.chromix-previous-repo" --repo "$GITHUB_WORKSPACE" \\
              --arch '${{ inputs.arch }}' --origin "${RUNNER_TEMP}/chromix-logs/snapshot-origin.json" \\
              --download-report "${RUNNER_TEMP}/chromix-logs/snapshot-download.json" \\
              2>&1 | tee "${RUNNER_TEMP}/chromix-logs/snapshot-migration.log"
          elif [ "$CHROMIUM_VERSION" = 159.0.8154.58 ]; then
            test -z '${{ inputs.resume_migration }}'
            python3 tools/append159_patches.py --workdir "$WORK" \\
              --previous-repo "$GITHUB_WORKSPACE/.chromix-previous-repo" \\
              --repo "$GITHUB_WORKSPACE" --platform '${{ inputs.platform }}' --arch '${{ inputs.arch }}' \\
              2>&1 | tee "${RUNNER_TEMP}/chromix-logs/snapshot-migration.log"
          else
            test -z '${{ inputs.resume_migration }}'
            python3 tools/migrate_restored_snapshot.py --workdir "$WORK" \\
              --previous-repo "$GITHUB_WORKSPACE/.chromix-previous-repo" \\
              --repo "$GITHUB_WORKSPACE" --platform '${{ inputs.platform }}' --arch '${{ inputs.arch }}' \\
              2>&1 | tee "${RUNNER_TEMP}/chromix-logs/snapshot-migration.log"
          fi
"""

RUNTIME_FAILURE = """      - name: Upload failed macOS runtime bundle
        if: ${{ !cancelled() && inputs.platform == 'macos' && steps.stage.outcome == 'failure' && steps.stage.outputs.package_ready == 'true' && steps.stage.outputs.runtime_failed == 'true' }}
        uses: actions/upload-artifact@v4
        with:
          name: ${{ inputs.artifact }}-failed-runtime-s%(stage)d-attempt-${{ github.run_attempt }}
          path: |
            ${{ runner.temp }}/chromix-build/dist/${{ inputs.artifact }}.zip
            ${{ runner.temp }}/chromix-build/dist/${{ (inputs.resume_migration == 'mac156-arm64-stage8' || inputs.resume_migration == 'mac156-arm64-stage1' || inputs.resume_migration == 'mac156-arm64-hevc') && 'chromix-mac-arm64' || inputs.artifact }}.zip
            ${{ runner.temp }}/chromix-build/dist/${{ (inputs.resume_migration == 'mac156-x64-stage8' || inputs.resume_migration == 'mac156-x64-stage2' || inputs.resume_migration == 'mac156-x64-stage3') && 'chromix-mac-x64' || inputs.artifact }}.zip
            ${{ runner.temp }}/chromix-build/dist/SHA256SUMS
            ${{ runner.temp }}/chromix-build/runtime-smoke-stage-%(stage)d/
            ${{ runner.temp }}/chromix-build/fingerprint-diagnostics/
            ${{ runner.temp }}/chromix-logs/stage-%(stage)d.log
          if-no-files-found: error
          retention-days: 14
          compression-level: 0

      - name: Preserve latest macOS compiled checkpoint
        id: runtime_checkpoint
        if: ${{ !cancelled() && inputs.platform == 'macos' && (steps.stage.outputs.compiled_ready == 'true' || (inputs.resume_migration == 'mac156-x64-stage8' && failure()) || (inputs.resume_migration == 'mac156-x64-stage2' && failure()) || (inputs.resume_migration == 'mac156-x64-stage3' && failure())) }}
        run: |
          set -euo pipefail
          WORK="${RUNNER_TEMP}/chromix-build"
          test -d "$WORK/src"
          if { [ '${{ inputs.resume_migration }}' != mac156-x64-stage8 ] &&
               [ '${{ inputs.resume_migration }}' != mac156-x64-stage2 ] &&
               [ '${{ inputs.resume_migration }}' != mac156-x64-stage3 ]; } ||
             [ '${{ steps.stage.outputs.upload_snapshot }}' != true ]; then
            bash build/posix/ci-parts.sh "$WORK" "$WORK/.snapshot-stage-%(stage)d"
          fi
          echo "upload_snapshot=true" >> "$GITHUB_OUTPUT"

"""

SNAPSHOT_ENSURE = """      - name: Verify handoff snapshot
        id: checkpoint
        if: ${{ !cancelled() && ((always() && inputs.platform == 'macos' && steps.stage.outcome == 'failure' && steps.stage.outputs.mac157_failed_checkpoint == 'true') || steps.stage.outputs.upload_snapshot == 'true' || steps.runtime_checkpoint.outputs.upload_snapshot == 'true' || (inputs.platform == 'linux' && steps.linux_runtime_checkpoint.outputs.upload_snapshot == 'true')) }}
        run: |
          set -euo pipefail
          SNAP="${RUNNER_TEMP}/chromix-build/.snapshot-stage-%(stage)d"
          UPLOAD_IDENTITY="${RUNNER_TEMP}/chromix-logs/checkpoint-upload-identity-s%(stage)d.json"
          LINUX157_UPLOAD=0
          if [ '${{ inputs.platform }}' = linux ]; then
            if [ "${CHROMIUM_VERSION:-}" = 157.0.8103.78 ]; then
              CHROMIX_USE_UPSTREAM_CACHE=0 python3 tools/linux157_source.py --phase checkpoint \\
                --workdir "${RUNNER_TEMP}/chromix-build" --arch '${{ inputs.arch }}' \\
                > "${RUNNER_TEMP}/chromix-logs/checkpoint-upload-source-s%(stage)d.json"
              CHROMIX_USE_UPSTREAM_CACHE=0 python3 tools/verify_linux157_upload.py \\
                --workdir "${RUNNER_TEMP}/chromix-build" --arch '${{ inputs.arch }}' > "$UPLOAD_IDENTITY"
              LINUX157_UPLOAD=1
            else
              python3 tools/verify_linux_checkpoint.py --workdir "${RUNNER_TEMP}/chromix-build" --arch '${{ inputs.arch }}' \\
                > "$UPLOAD_IDENTITY"
            fi
          fi
          if [ '${{ inputs.platform }}' = macos ] &&
             [ '${{ steps.stage.outputs.mac157_failed_checkpoint }}' = true ]; then
            test '${{ steps.stage.outputs.status }}' = failed
            python3 tools/verify_macos_checkpoint.py --workdir "${RUNNER_TEMP}/chromix-build" \\
              --arch '${{ inputs.arch }}' --stage %(stage)d > "$UPLOAD_IDENTITY"
          fi
          test -d "$SNAP/p1"
          if [ "$LINUX157_UPLOAD" = 1 ]; then
            python3 tools/snapshot_volumes.py "$SNAP" |
              xargs -0 cat | zstd -d -T0 | python3 tools/verify_linux157_upload.py --archive-report "$UPLOAD_IDENTITY"
          else
            python3 tools/snapshot_volumes.py "$SNAP" |
              xargs -0 cat | zstd -d -T0 | python3 tools/verify_snapshot_tar.py
          fi
"""

UPLOAD_PARTS = """      - name: Upload tree part 1
        if: ${{ !cancelled() && ((always() && inputs.platform == 'macos' && steps.stage.outcome == 'failure' && steps.stage.outputs.mac157_failed_checkpoint == 'true') || steps.stage.outputs.upload_snapshot == 'true' || steps.runtime_checkpoint.outputs.upload_snapshot == 'true' || (inputs.platform == 'linux' && steps.linux_runtime_checkpoint.outputs.upload_snapshot == 'true')) && steps.checkpoint.outcome == 'success' }}
        uses: actions/upload-artifact@v4
        with:
          name: ${{ inputs.artifact }}-tree-s%(stage)d-attempt-${{ github.run_attempt }}-part1
          path: ${{ runner.temp }}/chromix-build/.snapshot-stage-%(stage)d/p1/
          if-no-files-found: warn
          retention-days: ${{ inputs.platform == 'macos' && 14 || 3 }}
          compression-level: 0
      - name: Upload tree part 2
        if: ${{ !cancelled() && ((always() && inputs.platform == 'macos' && steps.stage.outcome == 'failure' && steps.stage.outputs.mac157_failed_checkpoint == 'true') || steps.stage.outputs.upload_snapshot == 'true' || steps.runtime_checkpoint.outputs.upload_snapshot == 'true' || (inputs.platform == 'linux' && steps.linux_runtime_checkpoint.outputs.upload_snapshot == 'true')) && steps.checkpoint.outcome == 'success' }}
        uses: actions/upload-artifact@v4
        with:
          name: ${{ inputs.artifact }}-tree-s%(stage)d-attempt-${{ github.run_attempt }}-part2
          path: ${{ runner.temp }}/chromix-build/.snapshot-stage-%(stage)d/p2/
          if-no-files-found: warn
          retention-days: ${{ inputs.platform == 'macos' && 14 || 3 }}
          compression-level: 0
      - name: Upload tree part 3
        if: ${{ !cancelled() && ((always() && inputs.platform == 'macos' && steps.stage.outcome == 'failure' && steps.stage.outputs.mac157_failed_checkpoint == 'true') || steps.stage.outputs.upload_snapshot == 'true' || steps.runtime_checkpoint.outputs.upload_snapshot == 'true' || (inputs.platform == 'linux' && steps.linux_runtime_checkpoint.outputs.upload_snapshot == 'true')) && steps.checkpoint.outcome == 'success' }}
        uses: actions/upload-artifact@v4
        with:
          name: ${{ inputs.artifact }}-tree-s%(stage)d-attempt-${{ github.run_attempt }}-part3
          path: ${{ runner.temp }}/chromix-build/.snapshot-stage-%(stage)d/p3/
          if-no-files-found: warn
          retention-days: ${{ inputs.platform == 'macos' && 14 || 3 }}
          compression-level: 0
      - name: Upload tree part 4
        if: ${{ !cancelled() && ((always() && inputs.platform == 'macos' && steps.stage.outcome == 'failure' && steps.stage.outputs.mac157_failed_checkpoint == 'true') || steps.stage.outputs.upload_snapshot == 'true' || steps.runtime_checkpoint.outputs.upload_snapshot == 'true' || (inputs.platform == 'linux' && steps.linux_runtime_checkpoint.outputs.upload_snapshot == 'true')) && steps.checkpoint.outcome == 'success' }}
        uses: actions/upload-artifact@v4
        with:
          name: ${{ inputs.artifact }}-tree-s%(stage)d-attempt-${{ github.run_attempt }}-part4
          path: ${{ runner.temp }}/chromix-build/.snapshot-stage-%(stage)d/p4/
          if-no-files-found: warn
          retention-days: ${{ inputs.platform == 'macos' && 14 || 3 }}
          compression-level: 0
"""

LINUX_FAILURE = """      - name: Upload failed Linux runtime bundle
        if: ${{ !cancelled() && inputs.platform == 'linux' && steps.stage.outcome == 'failure' && steps.stage.outputs.package_ready == 'true' && steps.stage.outputs.runtime_failed == 'true' }}
        uses: actions/upload-artifact@v4
        with:
          name: ${{ inputs.artifact }}-failed-runtime-s%(stage)d-attempt-${{ github.run_attempt }}
          path: |
            ${{ runner.temp }}/chromix-build/dist/${{ inputs.artifact }}.zip
            ${{ runner.temp }}/chromix-build/dist/SHA256SUMS
            ${{ runner.temp }}/chromix-build/fingerprint-diagnostics/
            ${{ runner.temp }}/chromix-logs/stage-%(stage)d.log
          if-no-files-found: error
          retention-days: 14
          compression-level: 0

      - name: Preserve latest failed Linux source/output checkpoint
        id: linux_runtime_checkpoint
        if: ${{ !cancelled() && inputs.platform == 'linux' && steps.stage.outcome == 'failure' }}
        run: |
          set -euo pipefail
          WORK="${RUNNER_TEMP}/chromix-build"
          python3 - "$WORK" <<'PY'
          from pathlib import Path
          import shutil
          import sys

          work = Path(sys.argv[1])
          if work.is_symlink() or not work.is_dir() or work.resolve() != work:
              raise SystemExit("unsafe Linux checkpoint work directory")
          if (work / "src").is_symlink() or not (work / "src").is_dir():
              raise SystemExit("Linux checkpoint source directory is missing or unsafe")
          # Only redundant copies; retain the bundle, source, objects and caches.
          copies = [work / "smoke", work / "dist/chromix"]
          snapshots = [work / f".snapshot-stage-{stage}" for stage in range(1, 9)]
          for path in [*copies, *snapshots]:
              if path.is_symlink() or path.resolve() != path:
                  raise SystemExit(f"unsafe Linux checkpoint cleanup path: {path}")
          for path in [*copies, *snapshots]:
              if path.is_dir():
                  shutil.rmtree(path)
          PY
          if [ "${CHROMIUM_VERSION:-}" = 157.0.8103.78 ]; then
            CHROMIX_USE_UPSTREAM_CACHE=0 python3 tools/linux157_source.py --phase checkpoint \\
              --workdir "$WORK" --arch '${{ inputs.arch }}' \\
              > "${RUNNER_TEMP}/chromix-logs/checkpoint-identity-s%(stage)d.json"
          else
            python3 tools/verify_linux_checkpoint.py --workdir "$WORK" --arch '${{ inputs.arch }}' \\
              > "${RUNNER_TEMP}/chromix-logs/checkpoint-identity-s%(stage)d.json"
          fi
          bash build/posix/ci-parts.sh "$WORK" "$WORK/.snapshot-stage-%(stage)d"
          echo "upload_snapshot=true" >> "$GITHUB_OUTPUT"

"""

FINAL_UPLOADS = """      - name: Upload final bundle
        if: steps.stage.outputs.finished == 'true'
        uses: actions/upload-artifact@v4
        with:
          name: ${{ inputs.artifact }}
          path: |
            ${{ runner.temp }}/chromix-build/dist/${{ inputs.artifact }}.zip
            ${{ runner.temp }}/chromix-build/dist/${{ (inputs.resume_migration == 'mac156-arm64-stage8' || inputs.resume_migration == 'mac156-arm64-stage1' || inputs.resume_migration == 'mac156-arm64-hevc') && 'chromix-mac-arm64' || inputs.artifact }}.zip
            ${{ runner.temp }}/chromix-build/dist/${{ (inputs.resume_migration == 'mac156-x64-stage8' || inputs.resume_migration == 'mac156-x64-stage2' || inputs.resume_migration == 'mac156-x64-stage3') && 'chromix-mac-x64' || inputs.artifact }}.zip
            ${{ runner.temp }}/chromix-build/dist/SHA256SUMS
          if-no-files-found: error
          retention-days: 14
          compression-level: 0

      - name: Upload build diagnostics
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: ${{ inputs.artifact }}-logs-s%(stage)d-attempt-${{ github.run_attempt }}
          include-hidden-files: true
          path: |
            ${{ runner.temp }}/chromix-logs/
            ${{ runner.temp }}/chromix-build/runtime-smoke-stage-%(stage)d/
            ${{ runner.temp }}/chromix-build/src/out/Chromix/args.gn
            ${{ runner.temp }}/chromix-build/src/out/Default/args.gn
            ${{ runner.temp }}/chromix-build/src/.chromix-upstream-restored.json
            ${{ runner.temp }}/chromix-build/src/.chromix-restored-patches.json
            ${{ runner.temp }}/chromix-build/src/.chromix-linux157-*.json
            ${{ runner.temp }}/chromix-build/src/.chromix-linux157-in-progress
            ${{ runner.temp }}/chromix-build/linux157-failed.json
            ${{ runner.temp }}/chromix-build/linux157-compiled.json
            ${{ runner.temp }}/chromix-build/linux157-checkpoint-download.json
            ${{ runner.temp }}/chromix-build/linux157-pre-gn-origin/
            ${{ runner.temp }}/chromix-build/linux157-postgn-download.json
            ${{ runner.temp }}/chromix-build/linux157-postgn-origin/
            ${{ runner.temp }}/chromix-build/linux157-locale-origin/
            ${{ runner.temp }}/chromix-build/linux157-locale-download.json
            ${{ runner.temp }}/chromix-build/src/.chromix-linux157-locale-migration-in-progress
            ${{ runner.temp }}/chromix-build/upstream-cache-restore.json
            ${{ runner.temp }}/chromix-build/upstream-cache-preparation.json
            ${{ runner.temp }}/chromix-build/upstream-cache-ninja.json
            ${{ runner.temp }}/chromix-build/upstream-cache-import.json
            ${{ runner.temp }}/chromix-build/upstream-cache-plan.log
            ${{ runner.temp }}/chromix-build/upstream-reuse/
            ${{ runner.temp }}/chromix-build/upstream-object-cache.json
            ${{ runner.temp }}/chromix-build/fingerprint-diagnostics/
            ${{ runner.temp }}/chromix-upstream/result.json
          if-no-files-found: warn
          retention-days: 14

      - name: Upload fingerprint source receipt
        if: steps.stage.outputs.finished == 'true'
        uses: actions/upload-artifact@v4
        with:
          name: ${{ inputs.artifact }}-fingerprint-source
          path: ${{ runner.temp }}/chromix-build/fingerprint-diagnostics/source-final.json
          if-no-files-found: error
          retention-days: 14
"""


COMPILE_RELEASE = "inputs.platform == 'macos' && steps.stage.outputs.finished == 'true' && steps.stage.outputs.release_policy == 'macos-compile-release'"
LEGACY_FINISHED = "steps.stage.outputs.finished == 'true' && steps.stage.outputs.release_policy != 'macos-compile-release'"


def compile_release_uploads(stage: int) -> str:
    blocks = FINAL_UPLOADS.split("      - name: ")[1:]
    # Publish bundle and source receipt before diagnostic/checkpoint infrastructure.
    ordered = [blocks[0], blocks[2], blocks[1]]
    result = []
    for block in ordered:
        name, rest = block.split("\n", 1)
        rest = rest.replace("if: steps.stage.outputs.finished == 'true'",
                            "if: ${{ !cancelled() && steps.stage.outcome == 'success' && " + COMPILE_RELEASE + " }}")
        rest = rest.replace("if: always()", "if: ${{ !cancelled() && " + COMPILE_RELEASE + " }}\n        continue-on-error: true")
        result.append("      - name: " + name + " (compile-release)\n" + rest)
    return "".join(result) % {"stage": stage}


def auxiliary_steps(text: str) -> str:
    return text.replace("        run: |", "        continue-on-error: ${{ " + COMPILE_RELEASE + " }}\n        run: |"
                        ).replace("        uses: actions/upload-artifact@v4",
                                  "        continue-on-error: ${{ " + COMPILE_RELEASE + " }}\n        uses: actions/upload-artifact@v4")


def retried_uploads(stage: int) -> str:
    """Upload each checkpoint part again when its first upload breaks off.

    upload-artifact does not resume, so one dropped connection used to discard a
    whole stage. The retry has its own artifact name, as an unfinished upload may
    still hold the first one; the next stage's part* pattern matches both.
    """
    marker = "      - name: Upload tree part "
    result = []
    for block in (auxiliary_steps(UPLOAD_PARTS) % {"stage": stage}).split(marker)[1:]:
        part, rest = block.split("\n", 1)
        condition, rest = rest.split("\n", 1)
        policy, rest = rest.split("\n", 1)
        result.append(f"{marker}{part}\n        id: tree_part_{part}\n{condition}\n"
                      f"        continue-on-error: true\n{rest}")
        result.append(f"      - name: Retry upload of tree part {part}\n"
                      f"        if: ${{{{ !cancelled() && steps.tree_part_{part}.outcome == 'failure' }}}}\n"
                      f"{policy}\n" + rest.replace(f"-part{part}\n", f"-part{part}-retry\n"))
    return "".join(result)


def job(stage: int, first_stage: int = 1) -> str:
    needs = f"posix-{stage - 1}" if stage > first_stage else None
    # Job titles also carry GHA expressions; build them without f-strings.
    if stage == first_stage:
        title = "${{ inputs.platform }}-${{ inputs.arch }} stage " + str(stage) + " (prepare + first compile)"
    else:
        title = (
            "${{ inputs.platform }}-${{ inputs.arch }} stage "
            + str(stage)
            + " (resume compile)"
        )
    parts = [f"  posix-{stage}:\n", f"    name: {title}\n"]
    if needs:
        parts.append(
            "    needs: %s\n    if: >-\n"
            "      always() && inputs['max-stages'] >= %d &&\n"
            "      needs.%s.result == 'success' &&\n"
            "      needs.%s.outputs.finished != 'true'\n" % (needs, stage, needs, needs)
        )
    parts.append("    runs-on: ${{ inputs.runner }}\n")
    parts.append("    timeout-minutes: 355\n")
    parts.append("    outputs:\n")
    parts.append("      finished: ${{ steps.stage.outputs.finished }}\n")
    parts.append("      snapshot_attempt: ${{ steps.snapshot_origin.outputs.attempt }}\n")
    parts.append("    steps:\n")
    parts.append("      - name: Record runner resources\n")
    parts.append("""        run: |
          set -euo pipefail
          echo "CHROMIX_JOB_START_EPOCH=$(date +%s)" >> "$GITHUB_ENV"
          mkdir -p "${RUNNER_TEMP}/chromix-logs"
          {
            uname -a
            case "$(uname -s)" in
              Linux) getconf _NPROCESSORS_ONLN; free -h ;;
              Darwin) sysctl hw.ncpu hw.memsize ;;
            esac
            df -h
          } 2>&1 | tee "${RUNNER_TEMP}/chromix-logs/runner.log"

""")
    parts.append("      - uses: actions/checkout@v4\n\n")
    parts.append('      - name: Record snapshot producer attempt\n'
                 '        id: snapshot_origin\n'
                 '        run: echo "attempt=$GITHUB_RUN_ATTEMPT" >> "$GITHUB_OUTPUT"\n')
    if stage == first_stage:
        parts.append("""      - name: Require exact mac156 Intel stage3 continuation inputs
        if: inputs.resume_migration == 'mac156-x64-stage3'
        run: |
          set -euo pipefail
          test '${{ github.repository }}:${{ github.event_name }}:${{ github.ref }}' = xiaozhou26/Chromix:workflow_dispatch:refs/heads/main
          test '${{ inputs.platform }}:${{ inputs.arch }}:${{ inputs.runner }}' = macos:x64:macos-26-intel
          test '${{ inputs.artifact }}' = chromix-mac156-x64-stage3-resume
          test '${{ inputs.max-stages }}' = 8
          test '${{ inputs.build_profile }}:${{ inputs.use_upstream_cache }}' = fast:true
          test '${{ inputs.resume_run_id }}:${{ inputs.resume_tree_stage }}:${{ inputs.resume_attempt }}:${{ inputs.resume_artifact_ids }}' = 42735558594:3:1:13757361205
      - name: Require exact mac156 Intel stage2 continuation inputs
        if: inputs.resume_migration == 'mac156-x64-stage2'
        run: |
          set -euo pipefail
          test '${{ github.repository }}:${{ github.event_name }}:${{ github.ref }}' = xiaozhou26/Chromix:workflow_dispatch:refs/heads/main
          test '${{ inputs.platform }}:${{ inputs.arch }}:${{ inputs.runner }}' = macos:x64:macos-26-intel
          test '${{ inputs.artifact }}' = chromix-mac156-x64-stage2-resume
          test '${{ inputs.max-stages }}' = 8
          test '${{ inputs.build_profile }}:${{ inputs.use_upstream_cache }}' = fast:true
          test '${{ inputs.resume_run_id }}:${{ inputs.resume_tree_stage }}:${{ inputs.resume_attempt }}:${{ inputs.resume_artifact_ids }}' = 42683707985:2:1:13724617338
      - name: Require exact mac156 ARM64 HEVC migration inputs
        if: inputs.resume_migration == 'mac156-arm64-hevc'
        run: |
          set -euo pipefail
          test '${{ github.repository }}:${{ github.event_name }}:${{ github.ref }}' = xiaozhou26/Chromix:workflow_dispatch:refs/heads/main
          test '${{ inputs.platform }}:${{ inputs.arch }}:${{ inputs.runner }}' = macos:arm64:macos-26
          test '${{ inputs.artifact }}' = chromix-mac156-arm64-hevc-resume
          test '${{ inputs.max-stages }}' = 8
          test '${{ inputs.build_profile }}:${{ inputs.use_upstream_cache }}' = fast:true
          test '${{ inputs.resume_run_id }}:${{ inputs.resume_tree_stage }}:${{ inputs.resume_attempt }}:${{ inputs.resume_artifact_ids }}' = 42703307545:3:1:13748238839,13748243740
      - name: Require exact mac156 ARM64 stage1 continuation inputs
        if: inputs.resume_migration == 'mac156-arm64-stage1'
        run: |
          set -euo pipefail
          test '${{ github.repository }}:${{ github.event_name }}:${{ github.ref }}' = xiaozhou26/Chromix:workflow_dispatch:refs/heads/main
          test '${{ inputs.platform }}:${{ inputs.arch }}:${{ inputs.runner }}' = macos:arm64:macos-26
          test '${{ inputs.artifact }}' = chromix-mac156-arm64-stage1-resume
          test '${{ inputs.max-stages }}' = 8
          test '${{ inputs.build_profile }}:${{ inputs.use_upstream_cache }}' = fast:true
          test '${{ inputs.resume_run_id }}:${{ inputs.resume_tree_stage }}:${{ inputs.resume_attempt }}:${{ inputs.resume_artifact_ids }}' = 42652225672:1:1:13706643929,13707496932
      - name: Require exact mac156 ARM64 stage8 continuation inputs
        if: inputs.resume_migration == 'mac156-arm64-stage8'
        run: |
          set -euo pipefail
          test '${{ github.repository }}' = xiaozhou26/Chromix
          test '${{ github.event_name }}' = workflow_dispatch
          test '${{ inputs.platform }}:${{ inputs.arch }}:${{ inputs.runner }}' = macos:arm64:macos-26
          test '${{ inputs.artifact }}' = chromix-mac156-arm64-stage8-resume
          test '${{ inputs.max-stages }}' = 8
          test '${{ inputs.build_profile }}:${{ inputs.use_upstream_cache }}' = fast:true
          test '${{ inputs.resume_run_id }}:${{ inputs.resume_tree_stage }}:${{ inputs.resume_attempt }}:${{ inputs.resume_artifact_ids }}' = 42455180503:8:1:13675184448
      - name: Require exact mac156 Intel stage8 continuation inputs
        if: inputs.resume_migration == 'mac156-x64-stage8'
        run: |
          set -euo pipefail
          test '${{ github.repository }}' = xiaozhou26/Chromix
          test '${{ github.event_name }}' = workflow_dispatch
          test '${{ inputs.platform }}:${{ inputs.arch }}:${{ inputs.runner }}' = macos:x64:macos-26-intel
          test '${{ inputs.artifact }}' = chromix-mac156-x64-stage8-resume
          test '${{ inputs.max-stages }}' = 8
          test '${{ inputs.build_profile }}:${{ inputs.use_upstream_cache }}' = fast:true
          test '${{ inputs.resume_run_id }}:${{ inputs.resume_tree_stage }}:${{ inputs.resume_attempt }}:${{ inputs.resume_artifact_ids }}' = 42455177686:8:2:13701073762
      - name: Require exact Linux156 recovery inputs
        if: inputs.resume_migration != '' && inputs.resume_migration != 'mac156-arm64-stage8' && inputs.resume_migration != 'mac156-x64-stage8' && inputs.resume_migration != 'mac156-arm64-stage1' && inputs.resume_migration != 'mac156-x64-stage2' && inputs.resume_migration != 'mac156-x64-stage3' && inputs.resume_migration != 'mac156-arm64-hevc'
        run: |
          set -euo pipefail
          test '${{ inputs.resume_migration }}' = linux156-ts
          test '${{ inputs.platform }}' = linux
          test '${{ inputs.use_upstream_cache }}' = true
          test '${{ inputs.build_profile }}' = fast
          test '${{ inputs.resume_tree_stage }}' = 1
          test '${{ inputs.resume_attempt }}' = 1
          case '${{ inputs.arch }}:${{ inputs.resume_run_id }}:${{ inputs.resume_artifact_ids }}' in
            x64:42457985068:13608199661|arm64:42457987604:13609217709) ;;
            *) echo 'Exact latest Linux156 failed checkpoint is required' >&2; exit 1 ;;
          esac

""")
    parts.append("""      - name: Enable fixed unchanged mac156 Intel stage3 continuation
        if: inputs.resume_migration == 'mac156-x64-stage3'
        run: echo 'CHROMIX_UNCHANGED_RESUME=mac156-x64-stage3' >> "$GITHUB_ENV"
      - name: Enable fixed unchanged mac156 Intel stage2 continuation
        if: inputs.resume_migration == 'mac156-x64-stage2'
        run: echo 'CHROMIX_UNCHANGED_RESUME=mac156-x64-stage2' >> "$GITHUB_ENV"
      - name: Enable fixed mac156 HEVC source migration
        if: inputs.resume_migration == 'mac156-arm64-hevc'
        run: echo 'CHROMIX_UNCHANGED_RESUME=mac156-arm64-hevc' >> "$GITHUB_ENV"
      - name: Enable fixed unchanged mac156 stage1 continuation
        if: inputs.resume_migration == 'mac156-arm64-stage1'
        run: echo 'CHROMIX_UNCHANGED_RESUME=mac156-arm64-stage1' >> "$GITHUB_ENV"
      - name: Enable fixed unchanged mac156 continuation
        if: inputs.resume_migration == 'mac156-arm64-stage8'
        run: echo 'CHROMIX_UNCHANGED_RESUME=mac156-arm64-stage8' >> "$GITHUB_ENV"
      - name: Enable fixed unchanged mac156 Intel continuation
        if: inputs.resume_migration == 'mac156-x64-stage8'
        run: echo 'CHROMIX_UNCHANGED_RESUME=mac156-x64-stage8' >> "$GITHUB_ENV"

""")
    parts.append(LINUX_CLEAN)
    parts.append(MAC_STEPS)
    parts.append(NODE_PY)
    parts.append(PIN_VERSION)
    parts.append(SDK_PREFLIGHT)
    parts.append("""      - name: Guard exact Linux157 compiled locale recovery
        if: inputs.linux157_locale_recovery
        run: |
          set -euo pipefail
          test '${{ github.repository }}:${{ github.event_name }}:${{ github.ref }}' = xiaozhou26/Chromix:workflow_dispatch:refs/heads/main
          test '${{ inputs.platform }}:${{ inputs.arch }}:${{ inputs.build_profile }}:${{ inputs.use_upstream_cache }}' = linux:x64:fast:false
          test '${{ inputs.linux157_pre_gn_recovery }}:${{ inputs.linux157_post_gn_recovery }}' = false:false
          test "$CHROMIUM_VERSION" = 157.0.8103.78
          test '${{ inputs.resume_migration }}:${{ inputs.resume_run_id }}:${{ inputs.resume_artifact_ids }}' = ::
          test '${{ inputs.resume_attempt }}' = 1
          test "$(uname -m)" = x86_64

""")
    parts.append("""      - name: Guard exact Linux157 post-GN recovery request
        if: inputs.linux157_post_gn_recovery
        run: |
          set -euo pipefail
          test '${{ github.repository }}:${{ github.event_name }}:${{ github.ref }}' = xiaozhou26/Chromix:workflow_dispatch:refs/heads/main
          test '${{ inputs.platform }}:${{ inputs.build_profile }}:${{ inputs.use_upstream_cache }}' = linux:fast:false
          test '${{ inputs.linux157_pre_gn_recovery }}' = false
          test '${{ inputs.linux157_locale_recovery }}' = false
          test "$CHROMIUM_VERSION" = 157.0.8103.78
          test '${{ inputs.resume_migration }}:${{ inputs.resume_run_id }}:${{ inputs.resume_artifact_ids }}' = ::
          test '${{ inputs.resume_attempt }}' = 1
          test "$(uname -m)" = x86_64
          case '${{ inputs.arch }}' in x64|arm64) ;; *) exit 1 ;; esac

""")
    parts.append("""      - name: Guard exact Linux157 pre-GN recovery request
        if: inputs.linux157_pre_gn_recovery
        run: |
          set -euo pipefail
          test '${{ github.repository }}:${{ github.event_name }}:${{ github.ref }}' = xiaozhou26/Chromix:workflow_dispatch:refs/heads/main
          test '${{ inputs.platform }}:${{ inputs.build_profile }}:${{ inputs.use_upstream_cache }}' = linux:fast:false
          test "$CHROMIUM_VERSION" = 157.0.8103.78
          test '${{ inputs.resume_migration }}:${{ inputs.resume_run_id }}:${{ inputs.resume_artifact_ids }}' = ::
          test '${{ inputs.resume_attempt }}' = 1
          test "$(uname -m)" = x86_64
          case '${{ inputs.arch }}' in x64|arm64) ;; *) exit 1 ;; esac

""")
    parts.append("""      - name: Validate exact Linux157 fresh source route
        if: inputs.platform == 'linux' && env.CHROMIUM_VERSION == '157.0.8103.78'
        env:
          CHROMIX_USE_UPSTREAM_CACHE: ${{ inputs.use_upstream_cache && '1' || '0' }}
        run: |
          set -euo pipefail
          case '${{ inputs.linux157_pre_gn_recovery }}:${{ inputs.linux157_post_gn_recovery }}:${{ inputs.linux157_locale_recovery }}' in
            true:false:false|false:true:false|false:false:true) ;;
            *) echo 'Select exactly one reviewed Linux157 recovery route' >&2; exit 1 ;;
          esac
          test '${{ inputs.resume_migration }}' = ''
          test '${{ inputs.resume_run_id }}' = ''
          test "$(uname -m)" = x86_64
          python3 tools/linux157_source.py --phase route --arch '${{ inputs.arch }}' \\
            > "${RUNNER_TEMP}/chromix-logs/linux157-recipe.json"

""")
    if stage == first_stage:
        parts.append("""      - name: Restore latest compiled Linux157 locale checkpoint
        if: inputs.linux157_locale_recovery
        env:
          GH_TOKEN: ${{ secrets.UPSTREAM_ACTIONS_TOKEN || github.token }}
          CHROMIX_USE_UPSTREAM_CACHE: '0'
        run: |
          set -euo pipefail
          WORK="${RUNNER_TEMP}/chromix-build"
          test ! -e "$WORK"
          test ! -L "$WORK"
          python3 tools/linux157_locale.py --phase restore --arch x64 --workdir "$WORK" \\
            > "${RUNNER_TEMP}/chromix-logs/linux157-locale-admission.json"
          python3 tools/linux157_source.py --phase checkpoint --arch x64 --workdir "$WORK" \\
            > "${RUNNER_TEMP}/chromix-logs/linux157-locale-source.json"
          python3 tools/verify_linux157_upload.py --workdir "$WORK" --arch x64 \\
            > "${RUNNER_TEMP}/chromix-logs/linux157-locale-upload-admission.json"

""")
        parts.append("""      - name: Restore exact Linux157 latest post-GN checkpoint
        if: inputs.linux157_post_gn_recovery
        env:
          GH_TOKEN: ${{ secrets.UPSTREAM_ACTIONS_TOKEN || github.token }}
          CHROMIX_USE_UPSTREAM_CACHE: '0'
        run: |
          set -euo pipefail
          WORK="${RUNNER_TEMP}/chromix-build"
          test ! -e "$WORK"
          test ! -L "$WORK"
          python3 tools/linux157_postgn.py --phase restore --arch '${{ inputs.arch }}' --workdir "$WORK" \\
            > "${RUNNER_TEMP}/chromix-logs/linux157-postgn-admission.json"
          python3 tools/linux157_source.py --phase checkpoint --arch '${{ inputs.arch }}' --workdir "$WORK" \\
            > "${RUNNER_TEMP}/chromix-logs/linux157-postgn-source.json"
          PROOF="$WORK/fingerprint-diagnostics/source-after-postgn-admission.json"
          python3 tools/verify_patch_stack.py --src "$WORK/src" --repo "$GITHUB_WORKSPACE" \\
            --core "$WORK/tooling/ungoogled-chromium" \\
            --platform-tooling "$WORK/tooling/ungoogled-chromium-portablelinux" \\
            --platform linux --output "$PROOF"
          cp "$PROOF" "$WORK/fingerprint-diagnostics/source-final.json"
          python3 tools/verify_linux157_upload.py --workdir "$WORK" --arch '${{ inputs.arch }}' \\
            > "${RUNNER_TEMP}/chromix-logs/linux157-postgn-upload-admission.json"

""")
        parts.append("""      - name: Restore exact Linux157 prepared stage1 checkpoint
        if: inputs.linux157_pre_gn_recovery
        env:
          GH_TOKEN: ${{ secrets.UPSTREAM_ACTIONS_TOKEN || github.token }}
          CHROMIX_USE_UPSTREAM_CACHE: '0'
        run: |
          set -euo pipefail
          WORK="${RUNNER_TEMP}/chromix-build"
          test ! -e "$WORK"
          test ! -L "$WORK"
          python3 tools/linux157_checkpoint.py --phase restore --arch '${{ inputs.arch }}' --workdir "$WORK" \\
            > "${RUNNER_TEMP}/chromix-logs/linux157-pre-gn-admission.json"
          python3 tools/linux157_source.py --phase checkpoint --arch '${{ inputs.arch }}' --workdir "$WORK" \\
            > "${RUNNER_TEMP}/chromix-logs/linux157-pre-gn-source.json"
          python3 - "$WORK" '${{ inputs.arch }}' <<'PY'
          from pathlib import Path
          import sys
          from tools.linux157_checkpoint import prepare_args, verify_migrated
          work, arch = Path(sys.argv[1]), sys.argv[2]
          verify_migrated(work, arch)
          prepare_args(work, arch)
          PY
          PROOF="$WORK/fingerprint-diagnostics/source-after-pre-gn-admission.json"
          python3 tools/verify_patch_stack.py --src "$WORK/src" --repo "$GITHUB_WORKSPACE" \\
            --core "$WORK/tooling/ungoogled-chromium" \\
            --platform-tooling "$WORK/tooling/ungoogled-chromium-portablelinux" \\
            --platform linux --output "$PROOF"
          cp "$PROOF" "$WORK/fingerprint-diagnostics/source-final.json"

""")
        parts.append(RESUME_STEPS)
    if stage > first_stage:
        parts.append(DOWNLOAD_STEP % {"prev": stage - 1})
        parts.append("\n")
    parts.append(CACHE_RESTORE)
    parts.append("      - name: Select compile parallelism\n"
                 "        run: python3 tools/build_resources.py --github-env\n\n")
    parts.append(run_step(stage, first_stage))
    parts.append(compile_release_uploads(stage))
    parts.append(RUNTIME_FAILURE.replace("        id: runtime_checkpoint\n",
                                        "        id: runtime_checkpoint\n        continue-on-error: ${{ " + COMPILE_RELEASE + " }}\n") % {"stage": stage})
    parts.append(LINUX_FAILURE % {"stage": stage})
    parts.append(auxiliary_steps(SNAPSHOT_ENSURE) % {"stage": stage})
    parts.append("\n")
    parts.append(retried_uploads(stage))
    parts.append(FINAL_UPLOADS.replace("if: steps.stage.outputs.finished == 'true'", "if: " + LEGACY_FINISHED
                                      ).replace("if: always()", "if: always() && !(" + COMPILE_RELEASE + ")") % {"stage": stage})
    return "".join(parts)


NATIVE_LINUX_ARM64 = """  verify-linux-arm64:
    name: Linux ARM64 native bundle verification
    needs: [posix-1, posix-2, posix-3, posix-4, posix-5, posix-6, posix-7, posix-8]
    if: >-
      always() && inputs.platform == 'linux' && inputs.arch == 'arm64' &&
      !contains(needs.*.result, 'failure') && !contains(needs.*.result, 'cancelled')
    runs-on: ubuntu-24.04-arm
    timeout-minutes: 50
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.13'
""" + PIN_VERSION + """      - name: Install runtime libraries
        run: |
          sudo apt-get update
          sudo apt-get install -y apparmor-utils libasound2t64 libatk1.0-0t64 libatk-bridge2.0-0t64 \\
            libcups2t64 libgbm1 libgtk-3-0t64 libnss3 libx11-xcb1 libxcomposite1 \\
            libxdamage1 libxfixes3 libxkbcommon0 libxrandr2 unzip
      - name: Download same-run ARM64 bundle
        uses: actions/download-artifact@v4
        with:
          name: ${{ inputs.artifact }}
          path: ${{ runner.temp }}/chromix-native-bundle
      - name: Verify checksum and native launcher
        run: |
          set -euo pipefail
          cd "${RUNNER_TEMP}/chromix-native-bundle"
          test -s chromix-linux-arm64.zip
          grep -E '^[0-9a-fA-F]{64}  chromix-linux-arm64\\.zip$' SHA256SUMS > ARM64.SHA256SUMS
          test "$(wc -l < ARM64.SHA256SUMS)" -eq 1
          sha256sum --check --strict ARM64.SHA256SUMS
          mkdir "${RUNNER_TEMP}/chromix-native-smoke"
          python3 - <<'PY'
          import importlib.util
          import os
          from pathlib import Path
          path = Path(os.environ["GITHUB_WORKSPACE"]) / "sdk/python/chromix/_binary.py"
          spec = importlib.util.spec_from_file_location("chromix_bundle_extract", path)
          module = importlib.util.module_from_spec(spec)
          spec.loader.exec_module(module)
          module._extract_zip(Path("chromix-linux-arm64.zip"), Path(os.environ["RUNNER_TEMP"]) / "chromix-native-smoke")
          PY
          bash "${GITHUB_WORKSPACE}/build/linux/prepare-ci-sandbox.sh" \\
            "${RUNNER_TEMP}/chromix-native-smoke/chromix/chrome"
          python3 "${GITHUB_WORKSPACE}/tools/verify_linux_bundle.py" \\
            --bundle-dir "${RUNNER_TEMP}/chromix-native-smoke/chromix" --arch arm64 --runtime \\
            --chromium-version "$CHROMIUM_VERSION" \\
            2>&1 | tee "${RUNNER_TEMP}/chromix-linux-arm64-native-smoke.log"
      - name: Download same-run source verification receipt
        uses: actions/download-artifact@v4
        with:
          name: ${{ inputs.artifact }}-fingerprint-source
          path: ${{ runner.temp }}/chromix-native-source
      - name: Native ARM64 fingerprint regression gate
        run: |
          set -euo pipefail
          timeout -k 15s 300s python3 -m pip install --disable-pip-version-check --timeout 30 --retries 1 \\
            -r tools/fingerprint-requirements.txt
          BROWSER="${RUNNER_TEMP}/chromix-native-smoke/chromix/chrome"
          HASH="$(sha256sum "$BROWSER" | cut -d ' ' -f 1)"
          timeout -k 30s 2100s python3 tools/fingerprint_acceptance.py \\
            --browser "$BROWSER" --expected-sha256 "$HASH" --expected-version "$CHROMIUM_VERSION" \\
            --source-report "${RUNNER_TEMP}/chromix-native-source/source-final.json" \\
            --output-dir "${RUNNER_TEMP}/chromix-native-fingerprint"
      - name: Upload native verification diagnostics
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: ${{ inputs.artifact }}-native-smoke-attempt-${{ github.run_attempt }}
          path: |
            ${{ runner.temp }}/chromix-linux-arm64-native-smoke.log
            ${{ runner.temp }}/chromix-native-fingerprint/
          if-no-files-found: warn
          retention-days: 14
"""

def main():
    body = HEADER + "\n".join(job(s) for s in range(1, STAGES + 1)) + "\n" + NATIVE_LINUX_ARM64
    OUT.write_text(body, encoding="utf-8", newline="\n")
    print(f"wrote {OUT} ({len(body)} bytes, {STAGES} stages)")


if __name__ == "__main__":
    main()
