"""The ARM64 migration resumes a verified tree once, with no cold-build path."""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
STAGE = ROOT / "build/windows/ci-stage.ps1"


def test_prerestored_entry_is_fail_closed_and_cannot_reextract():
    text = STAGE.read_text()
    start = text.index("if ($FromSynced) {")
    guard = text[start:text.index("if ($FromArtifact) {", start)]
    for condition in ("$FromArtifact -or $StageIndex -ne 13", "$Arch -cne 'arm64'",
                      "-not $RequireUpstreamCache", "$ValidateOnly", "$BuildProfile -cne 'native'"):
        assert condition in guard
    for required in ("src\\.chromix-upstream-restored.json", "src\\.chromix-restored-patches.json",
                     "src\\.chromix-source-ready", "src\\out\\Default\\build.ninja",
                     ".chromix-windows154-arm64-migration.json", "out\\Chromix"):
        assert required in guard
    for binding in ("$arm64MigrationReceipt.target_sha -cne $env:GITHUB_SHA",
                    "$arm64MigrationReceipt.previous_sha -cne '15a6425cfbd7a7ecd4a69ad206d0650778bf8253'",
                    "$arm64MigrationReceipt.patch_count -ne 224", "$arm64MigrationReceipt.donor_run_id -ne 37455471388",
                    "$arm64MigrationReceipt.donor_job_id -ne 113438156537"):
        assert binding in guard
    assert 'if (-not $FromArtifact -and -not $FromSynced -and $StageIndex -gt 1)' in guard
    assert 'Write-OutVar snapshot_safe false\nAssert-CiScripts' in text
    extraction = text[text.index("if ($FromArtifact) {", start):text.index("if ($env:CHROMIX_WINDOWS_VERIFY_SOURCE_REPO", start)]
    assert '$FromSynced' not in extraction
    assert '7z restore failed' in extraction
    require_receipt = text.index('required upstream cache: restore receipt missing; refusing cold preparation or compilation')
    preparation = text.index('& "$PSScriptRoot\\prepare-ungoogled.ps1"')
    safe = text.index('if ($FromSynced) { Write-OutVar snapshot_safe true }')
    assert start < require_receipt < preparation < safe
    assert '-RequireMarker:(($FromArtifact -or $FromSynced) -and $Arch -eq "arm64")' in text
