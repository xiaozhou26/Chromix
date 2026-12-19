"""The fixed failed x64 checkpoint resumes once, without a cold-build fallback."""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
STAGE = ROOT / "build/windows/ci-stage.ps1"


def test_stage_guard_keeps_receipt_verification_and_native_acceptance_mandatory():
    text = STAGE.read_text()
    start = text.index("if ($MigrationReceipt -or $MigrationDonorRepo)")
    guard = text[start:text.index("} elseif ($FromSynced)", start)]
    for token in ("-not $FromSynced", "$FromArtifact", "$StageIndex -ne 8", "$Arch -cne 'x64'",
                  "$BuildProfile -cne 'native'", "-not $RequireUpstreamCache", "$ValidateOnly",
                  "$env:GITHUB_JOB -cne 'build-8'", "CHROMIX_WINDOWS_CACHE_REQUIRED",
                  "--prepare-report", "--target-sha $env:GITHUB_SHA", "--migration-receipt $MigrationReceipt"):
        assert token in guard
    assert "snapshot_safe true" not in guard
    assert text.index("--prepare-report") < text.index('tools\\restore_upstream_cache.py") --phase verify')
    assert text.index('--prepare-report') < text.index('& "$PSScriptRoot\\prepare-ungoogled.ps1"')
    assert text.index('& "$PSScriptRoot\\prepare-ungoogled.ps1"') < text.index('if ($FromSynced) { Write-OutVar snapshot_safe true }')
    final = text[text.index('if ($rc -eq 0) {'):]
    assert final.index("Verify-FinalBundle") < final.index("Write-OutVar finished true")
    native = text[text.index("function Verify-FinalBundle"):text.index('Write-Host "==> Chromix CI stage')]
    assert "Invoke-FingerprintAcceptance -Browser $chrome" in native
    assert "--source-report" in text and "--expected-version" in text
    assert "$metagenBindings --configure" in text and "$metagenBindings --src" in text
    arm_guard = text[text.index('} elseif ($FromSynced)'):text.index('if (-not $FromArtifact -and -not $FromSynced')]
    assert '$arm64MigrationReceipt = Get-Content' in arm_guard
    assert '$migrationreceipt' not in arm_guard.lower()
