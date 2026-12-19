#!/usr/bin/env python3
"""Generate the independent Windows ARM64 build from the Windows stage template."""
from __future__ import annotations

import argparse
from copy import deepcopy
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
TEMPLATE = REPO / '.github/workflows/build-win-x64-github.yml'
OUTPUT = REPO / '.github/workflows/build-win-arm64-github.yml'


def dispatch_run_name(prefix, fields, fallback):
    labels = ' '.join(f'{label}={{{index}}}' for index, (label, _) in enumerate(fields))
    arguments = ', '.join(
        "format('{0}', inputs.%s)" % input_name if input_name == 'use_upstream_cache'
        else f'inputs.{input_name}'
        for _, input_name in fields
    )
    return ("${{ github.event_name == 'workflow_dispatch' && "
            f"format('{prefix} {labels}', {arguments}) || '{fallback}' }}}}")


ARM64_RUN_NAME = dispatch_run_name(
    'warm',
    (('profile', 'build_profile'), ('jobs', 'compile_jobs'),
     ('cache', 'use_upstream_cache'), ('upstream', 'upstream_run_id')),
    'build-win-arm64-github',
)


def replace_target(value):
    if isinstance(value, str):
        return value.replace('win-x64', 'win-arm64').replace('tree-s', 'win-arm64-tree-s')
    if isinstance(value, list):
        return [replace_target(item) for item in value]
    if isinstance(value, dict):
        return {key: replace_target(item) for key, item in value.items()}
    return value


def workflow():
    source = yaml.safe_load(TEMPLATE.read_text(encoding='utf-8'))
    result = replace_target(deepcopy(source))
    events = result.pop(True) if True in result else result.pop('on')
    result = {'name': result.pop('name'), 'on': events, **result}
    result['run-name'] = ARM64_RUN_NAME
    for event in ('workflow_call', 'workflow_dispatch'):
        events[event]['inputs'] = {name: value for name, value in events[event]['inputs'].items()
                                   if name in ('build_profile', 'compile_jobs', 'use_upstream_cache', 'upstream_run_id')}
        events[event]['inputs']['use_upstream_cache']['default'] = False
    events['push']['paths'] += [
        '.github/workflows/build-win-x64-github.yml',
        'tools/gen_windows_arm64_workflow.py',
        'tools/verify_windows_bundle.py',
        'tools/tests/test_windows_arm64_workflow.py',
        'tools/tests/test_windows_arm64_build.py',
        'tools/tests/test_windows_upstream_cache.py',
        'tools/tests/test_verify_windows_bundle.py',
    ]
    result['env'].pop('CHROMIX_WINDOWS_MIGRATION_PROFILE', None)
    result['env'].update(CHROMIX_TARGET_ARCH='arm64', CHROMIX_PREFER_UPSTREAM_CACHE='0')
    for index in range(1, 13):
        job = result['jobs'][f'build-{index}']
        if index == 1:
            job.pop('if', None)
        else:
            previous = f'build-{index - 1}'
            job['if'] = ("${{ always() && needs." + previous + ".result == 'success' && needs."
                         + previous + ".outputs.finished != 'true' }}")
        steps = []
        for step in job['steps']:
            if step.get('name') in ('Download tree from previous run', 'Check explicit snapshot migration inputs',
                                     'Restore exact source-migration snapshot'):
                continue
            if (step.get('name') == 'Ensure build tree snapshot'
                    or step.get('name', '').startswith('Upload tree part')):
                step['if'] = step['if'].replace(' }}', " && steps.stage.outputs.finished != 'true' }}")
            if step.get('name') == 'Download tree from previous stage':
                step.pop('if', None)
            if step.get('id') == 'stage' and index > 1:
                step['run'] = f'build\\windows\\ci-stage.ps1 -StageIndex {index} -MaxStages 12 -FromArtifact'
            steps.append(step)
            if step.get('name') == 'Verify native process-tree cleanup':
                steps.append({
                    'name': 'Verify generated Windows ARM64 workflow',
                    'shell': 'powershell', 'timeout-minutes': 2,
                    'run': 'python tools/gen_windows_arm64_workflow.py --check\n'
                           'if ($LASTEXITCODE -ne 0) { throw "Windows ARM64 workflow generation is stale" }',
                })
            if step.get('name') == 'Upload final bundle':
                step['with']['name'] = 'win-arm64'
                steps.append({
                    'name': 'Upload final source receipt',
                    'if': "steps.stage.outputs.finished == 'true'",
                    'uses': 'actions/upload-artifact@v4',
                    'with': {'name': 'chromix-win-arm64-source-receipt',
                             'path': 'C:\\c\\dist\\source-verification.json',
                             'if-no-files-found': 'error', 'retention-days': 7},
                })
        job['steps'] = steps
    complete_step = result['jobs']['complete']['steps'][0]
    complete_step['run'] = complete_step['run'].replace('chromix-win-arm64 artifact', 'win-arm64 artifact')
    result['jobs']['verify-arm64'] = {
        'name': 'native Windows ARM64 bundle and fingerprint verification',
        'needs': 'complete',
        'if': "${{ !cancelled() && needs.complete.result == 'success' }}",
        'runs-on': 'windows-11-arm',
        'timeout-minutes': 60,
        'steps': [
            {'uses': 'actions/checkout@v4'},
            {'uses': 'actions/setup-python@v5', 'with': {'python-version': '3.13', 'architecture': 'x64'}},
            {'name': 'Download this run\'s compiled ARM64 bundle',
             'uses': 'actions/download-artifact@v4',
             'with': {'name': 'win-arm64', 'path': 'dist'}},
            {'name': 'Download this run\'s source receipt',
             'uses': 'actions/download-artifact@v4',
             'with': {'name': 'chromix-win-arm64-source-receipt', 'path': 'source-receipt'}},
            {'name': 'Verify checksum, PE architecture, version and native headless exit',
             'shell': 'pwsh', 'timeout-minutes': 5,
             'run': 'python tools/verify_windows_bundle.py --archive dist/chromix-win-arm64.zip '
                    '--sha256-file dist/SHA256SUMS --dest smoke --arch arm64 --native '
                    '--report diagnostics/native-smoke.json\n'
                    'if ($LASTEXITCODE -ne 0) { throw "native ARM64 bundle verification failed" }'},
            {'name': 'Install fingerprint verification dependencies', 'shell': 'pwsh', 'timeout-minutes': 10,
             'run': 'python -m pip install --disable-pip-version-check --timeout 30 --retries 1 '
                    '-r tools/fingerprint-requirements.txt\n'
                    'if ($LASTEXITCODE -ne 0) { throw "fingerprint dependency installation failed" }'},
            {'name': 'Verify native ARM64 fingerprint behavior', 'shell': 'pwsh', 'timeout-minutes': 40,
             'run': '$browser = (Resolve-Path smoke/chromix/chrome.exe).Path\n'
                    '$hash = (Get-FileHash -LiteralPath $browser -Algorithm SHA256).Hash.ToLowerInvariant()\n'
                    '$pins = & build/windows/read-platform-pins.ps1 -Repo $env:GITHUB_WORKSPACE\n'
                    '$version = $pins.ChromiumVersion\n'
                    'python -X utf8 tools/fingerprint_acceptance.py --browser $browser '
                    '--expected-sha256 $hash --expected-version $version '
                    '--source-report source-receipt/source-verification.json '
                    '--output-dir diagnostics/fingerprint\n'
                    'if ($LASTEXITCODE -ne 0) { throw "native ARM64 fingerprint acceptance failed" }'},
            {'name': 'Upload native verification diagnostics', 'if': '${{ always() }}',
             'uses': 'actions/upload-artifact@v4',
             'with': {'name': 'native-win-arm64-attempt-${{ github.run_attempt }}',
                      'path': 'diagnostics/', 'if-no-files-found': 'warn', 'retention-days': 7}},
        ],
    }
    return result


def retried_upload(step, part):
    """Let an upload fail once and return the step that repeats it.

    upload-artifact does not resume, so one dropped connection would discard the
    stage. The retry has its own artifact name, as an unfinished upload may still
    hold the first one; the next stage's part* pattern matches both.
    """
    retry = deepcopy(step)
    step.update({'id': f'tree_part_{part}', 'continue-on-error': True})
    retry['name'] = f'Retry upload of tree part {part}'
    retry['if'] = f"${{{{ !cancelled() && steps.tree_part_{part}.outcome == 'failure' }}}}"
    retry['with']['name'] += '-retry'
    return retry


def fresh_workflow(arch, major=156):
    """Keep each explicit source authorization separate from historical entries."""
    if major not in (156, 157, 159) or major == 157 and arch != "x64":
        raise ValueError("unsupported Windows fresh version/architecture")
    if arch not in ('x64', 'arm64'):
        raise ValueError('unsupported Windows fresh architecture')
    result = deepcopy(workflow())
    name = f'build-win-{arch}-{major}-fresh'
    result['name'] = name
    result['run-name'] = dispatch_run_name(
        f'w{major}-{arch}', (('cache', 'use_upstream_cache'), ('run', 'resume_run_id'),
                        ('jobs', 'compile_jobs')), name)
    result['on'] = {'workflow_dispatch': {'inputs': {
        'use_upstream_cache': {'type': 'boolean', 'default': True,
                               'description': f'Set false explicitly to authorize this Windows{major} fresh/native-PGO2 path.'},
        'resume_run_id': {'type': 'string', 'default': '',
                          'description': 'After failure: donor run containing the latest valid '
                                         + ('' if major == 159 else 'same-SHA ') + 'preserved tree; never fresh fallback.'},
        'compile_jobs': {'type': 'string', 'default': 'auto'},
    }}}
    result['concurrency']['group'] = name + '-${{ github.ref }}'
    result['env'] = dict(CHROMIX_BUILD_PROFILE='native', CHROMIX_TARGET_ARCH=arch,
                         CHROMIX_JOBS="${{ inputs.compile_jobs || 'auto' }}",
                         CHROMIX_USE_UPSTREAM_CACHE='0', CHROMIX_PREFER_UPSTREAM_CACHE='0',
                         DEPOT_TOOLS_WIN_TOOLCHAIN='0', DEPOT_TOOLS_METRICS='0',
                         DEPOT_TOOLS_COLLECT_METRICS='0')
    for index in range(1, 13):
        job = result['jobs'][f'build-{index}']
        job['name'] = f'Windows{major} {arch} stage {index}'
        steps = []
        for step in job['steps']:
            label = step.get('name', '')
            if label in ('Upload upstream cache diagnostics', 'Upload restored reuse evidence'):
                continue
            if label == 'Verify generated Windows ARM64 workflow':
                step['run'] = ('python tools/gen_windows_arm64_workflow.py --check\n'
                               'if ($LASTEXITCODE -ne 0) { throw "Windows workflow generation is stale" }')
            if label == 'Download tree from previous stage':
                step['with']['pattern'] = (f'win-{arch}-{major}-tree-s{index-1}-attempt-'
                    '${{ needs.build-' + str(index - 1) + '.outputs.snapshot_attempt }}-part*')
            if step.get('id') == 'stage':
                step.pop('env', None)
                step['run'] = (f'build\\windows\\ci-stage.ps1 -StageIndex {index} -MaxStages 12 -FreshNative'
                               + (' -FromSynced' if index > 1 else ' -FromSynced:([bool]$env:RESUME_RUN_ID)'))
                if index == 1:
                    step['env'] = {'RESUME_RUN_ID': '${{ inputs.resume_run_id }}'}
            if label == 'Ensure build tree snapshot':
                step['env'] = {'UPLOAD_PARTS': '${{ steps.stage.outputs.upload_parts }}',
                               'STAGE_OUTCOME': '${{ steps.stage.outcome }}'}
                step['run'] = ("if ($env:UPLOAD_PARTS -ne 'true' -or $env:STAGE_OUTCOME -ne 'success') {\n"
                               f'  . build\\windows\\ci-parts.ps1 -Root C:\\c -PartsDir C:\\parts -Mode Synced -Arch {arch}\n'
                               "}\nif (-not (Test-Path 'C:\\parts\\p1\\tree.7z.001')) { throw 'No complete snapshot volume set' }")
                step['if'] = "${{ always() && steps.stage.outputs.snapshot_safe == 'true' && steps.stage.outputs.finished != 'true' }}"
            if label.startswith('Upload tree part'):
                part = label.rsplit(' ', 1)[1]
                step['with']['name'] = f'win-{arch}-{major}-tree-s{index}-attempt-${{{{ github.run_attempt }}}}-part{part}'
                step['with']['retention-days'] = 14
            if label == 'Upload fingerprint diagnostics':
                step['with']['name'] = step['with']['name'].replace('win-arm64', f'win-{arch}')
            if label == 'Upload final bundle':
                step['with']['name'] = f'win-{arch}'
                step['with']['path'] = step['with']['path'].replace('win-arm64', f'win-{arch}')
            if label == 'Upload final source receipt' and arch == 'x64':
                continue
            if step.get('uses') == 'actions/checkout@v4':
                steps.append(step)
                steps.append({'name': f'Require explicit Windows{major} fresh authorization', 'shell': 'powershell',
                              'env': {'CACHE': '${{ inputs.use_upstream_cache }}'},
                              'run': "if ($env:CACHE -cne 'false') { throw 'Set use_upstream_cache=false explicitly; no automatic cold fallback' }"})
                if index == 1:
                    steps.append({'name': 'Restore latest valid preserved snapshot',
                                  'if': "${{ inputs.resume_run_id != '' }}", 'shell': 'powershell',
                                  'env': {'RESUME_RUN_ID': '${{ inputs.resume_run_id }}', 'GH_TOKEN': '${{ github.token }}'},
                                  'run': f'''python tools/windows{major}_fresh.py --phase snapshot --repo "$env:GITHUB_WORKSPACE" --workdir C:\\c\\chromix --arch {arch} --run-id "$env:RESUME_RUN_ID" --report "$env:RUNNER_TEMP\\windows{major}-snapshot.json"
if ($LASTEXITCODE -ne 0) {{ throw 'No valid preserved snapshot; refusing fresh fallback' }}
python tools/download_windows_snapshot.py --manifest "$env:RUNNER_TEMP\\windows{major}-snapshot.json" --destination C:\\restore --report "$env:RUNNER_TEMP\\windows{major}-download.json"
if ($LASTEXITCODE -ne 0) {{ throw 'Snapshot download/digest verification failed' }}
''' + fresh_extract() + (append_patches(arch) if major == 159 else '')})
                continue
            steps.append(step)
            if major == 159 and label.startswith('Upload tree part'):
                steps.append(retried_upload(step, part))
            if label == 'Download tree from previous stage':
                steps.append({'name': 'Restore preserved source and output', 'shell': 'powershell', 'run': fresh_extract()})
        job['steps'] = steps
    if arch == 'x64':
        del result['jobs']['verify-arm64']
        for step in result['jobs']['complete']['steps']:
            step['run'] = step['run'].replace('win-arm64', 'win-x64')
    return result



def crubit_resume_workflow():
    """Restore the fixed uploaded pre-GN donor; never enter first-source preparation."""
    result = fresh_workflow('x64', 157)
    name = 'build-win-x64-157-crubit-resume'
    result['name'] = name
    result['run-name'] = name
    result['on'] = {'workflow_dispatch': {'inputs': {
        'compile_jobs': {'type': 'string', 'default': 'auto'},
    }}}
    result['concurrency']['group'] = name + '-${{ github.ref }}'
    for index in range(1, 13):
        job = result['jobs'][f'build-{index}']
        steps = []
        for step in job['steps']:
            label = step.get('name', '')
            if label == 'Require explicit Windows157 fresh authorization':
                continue
            if step.get('uses') == 'actions/checkout@v4':
                step['with'] = {'fetch-depth': 0}
            if label == 'Restore latest valid preserved snapshot':
                steps.append({'name': 'Restore fixed Windows157 Crubit checkpoint', 'shell': 'powershell',
                    'env': {'GH_TOKEN': '${{ github.token }}'},
                    'run': r'''python tools/windows157_crubit_resume.py --phase metadata --repo "$env:GITHUB_WORKSPACE" --report "$env:RUNNER_TEMP\crubit-origin.json"
if ($LASTEXITCODE -ne 0) { throw 'Fixed Crubit donor metadata rejected' }
python tools/download_windows_snapshot.py --manifest "$env:RUNNER_TEMP\crubit-origin.json" --destination C:\restore --report "$env:RUNNER_TEMP\crubit-download.json"
if ($LASTEXITCODE -ne 0) { throw 'Fixed Crubit tree download failed; no fresh fallback' }
''' + fresh_extract() + r'''
python tools/windows157_crubit_resume.py --phase admit --repo "$env:GITHUB_WORKSPACE" --workdir C:\c\chromix --origin "$env:RUNNER_TEMP\crubit-origin.json" --download "$env:RUNNER_TEMP\crubit-download.json" --report "$env:RUNNER_TEMP\crubit-source.json"
if ($LASTEXITCODE -ne 0) { throw 'Fixed Crubit source/phase admission failed' }
'''})
                continue
            if step.get('id') == 'stage':
                step.pop('env', None)
                step['run'] = (f'build\\windows\\ci-stage.ps1 -StageIndex {index} -MaxStages 12 '
                               '-FreshNative -FromSynced -CrubitRecovery')
            if label == 'Download tree from previous stage':
                step['with']['pattern'] = (f'win-x64-157-crubit-tree-s{index-1}-attempt-'
                    '${{ needs.build-' + str(index - 1) + '.outputs.snapshot_attempt }}-part*')
            if label.startswith('Upload tree part'):
                step['with']['name'] = step['with']['name'].replace('win-x64-157-tree-', 'win-x64-157-crubit-tree-')
            steps.append(step)
        steps.append({'name': 'Upload Crubit admission evidence', 'if': '${{ always() }}',
            'uses': 'actions/upload-artifact@v4', 'with': {
                'name': 'crubit-admission-${{ github.job }}-attempt-${{ github.run_attempt }}',
                'path': '${{ runner.temp }}/crubit-*.json', 'if-no-files-found': 'ignore', 'retention-days': 14}})
        job['steps'] = steps
    return result


def render_crubit_resume():
    return ('# Generated by tools/gen_windows_arm64_workflow.py; fixed Windows157 Crubit checkpoint only.\n'
            + yaml.safe_dump(crubit_resume_workflow(), sort_keys=False, width=120))


def compiled_resume_workflow():
    """Continue only the fixed compiled stage3 checkpoint through stages4..12."""
    result = crubit_resume_workflow()
    name = 'build-win-x64-157-compiled-resume'
    result['name'] = name
    result['run-name'] = name
    result['concurrency']['group'] = name + '-${{ github.ref }}'
    first = deepcopy(result['jobs']['build-1'])
    for index in (1, 2, 3):
        del result['jobs'][f'build-{index}']
    result['jobs']['build-4'] = first
    for index in range(4, 13):
        job = result['jobs'][f'build-{index}']
        job['name'] = f'Windows157 x64 compiled stage {index}'
        if index == 4:
            job.pop('needs', None)
            job['if'] = "${{ github.ref == 'refs/heads/main' }}"
        steps = []
        for step in job['steps']:
            label = step.get('name', '')
            if label == 'Restore fixed Windows157 Crubit checkpoint':
                step['name'] = 'Restore and migrate latest compiled stage3 checkpoint'
                step['run'] = step['run'].replace('windows157_crubit_resume.py', 'windows157_compiled_resume.py')
                step['run'] = step['run'].replace('--phase admit', '--phase migrate').replace('crubit-', 'compiled-')
                step['run'] = step['run'].replace('Crubit', 'compiled stage3')
            if step.get('id') == 'stage':
                step['name'] = f'Run stage {index}'
                step['run'] = (f'build\\windows\\ci-stage.ps1 -StageIndex {index} -MaxStages 12 '
                               '-FreshNative -FromSynced -CompiledRecovery')
            if label == 'Download tree from previous stage':
                step['with']['pattern'] = (f'win-x64-157-compiled-tree-s{index-1}-attempt-'
                    '${{ needs.build-' + str(index - 1) + '.outputs.snapshot_attempt }}-part*')
            if label.startswith('Upload tree part'):
                part = label.rsplit(' ', 1)[1]
                step['with']['name'] = f'win-x64-157-compiled-tree-s{index}-attempt-${{{{ github.run_attempt }}}}-part{part}'
            if label == 'Upload Crubit admission evidence':
                step['name'] = 'Upload compiled migration evidence'
                step['with']['name'] = 'compiled-admission-${{ github.job }}-attempt-${{ github.run_attempt }}'
                step['with']['path'] = '${{ runner.temp }}/compiled-*.json'
            steps.append(step)
        job['steps'] = steps
    complete = result['jobs']['complete']
    complete['needs'] = [f'build-{index}' for index in range(4, 13)]
    for step in complete['steps']:
        for index in (1, 2, 3):
            step['run'] = step['run'].replace('${{ needs.build-' + str(index) + '.outputs.finished }},', '')
    result['jobs'] = {**{f'build-{index}': result['jobs'][f'build-{index}'] for index in range(4, 13)},
                      'complete': complete}
    return result


def arm64_compiled_resume_workflow():
    """Resume the original cache-backed ARM stage6 without changing the x64 entry."""
    result = compiled_resume_workflow()
    name = 'build-win-arm64-157-compiled-resume'
    result['name'] = result['run-name'] = name
    result['concurrency']['group'] = name + '-${{ github.ref }}'
    result['env'].update(CHROMIX_TARGET_ARCH='arm64', CHROMIX_USE_UPSTREAM_CACHE='1')
    first = deepcopy(result['jobs']['build-4'])
    for index in (4, 5, 6):
        del result['jobs'][f'build-{index}']
    result['jobs']['build-7'] = first
    source = workflow()
    for index in range(7, 13):
        job = result['jobs'][f'build-{index}']
        job['name'] = f'Windows157 ARM64 compiled stage {index}'
        for step in job['steps']:
            label = step.get('name', '')
            if label == 'Restore and migrate latest compiled stage3 checkpoint':
                step['name'] = 'Restore and migrate original ARM64 stage6 checkpoint'
                step['run'] = step['run'].replace('windows157_compiled_resume.py', 'windows157_arm64_compiled_resume.py')
                step['run'] = step['run'].replace('stage3', 'ARM64 stage6')
            if step.get('id') == 'stage':
                step['name'] = f'Run stage {index}'
                step['run'] = (f'build\\windows\\ci-stage.ps1 -StageIndex {index} -MaxStages 12 '
                               '-FromSynced -CompiledRecovery -Arch arm64')
            if label == 'Download tree from previous stage':
                step['with']['pattern'] = (f'win-arm64-157-compiled-tree-s{index-1}-attempt-'
                    '${{ needs.build-' + str(index - 1) + '.outputs.snapshot_attempt }}-part*')
            if label.startswith('Upload tree part'):
                step['if'] = step['if'].replace(' }}', " && steps.compiled_snapshot.outcome == 'success' }}")
                part = label.rsplit(' ', 1)[1]
                step['with']['name'] = f'win-arm64-157-compiled-tree-s{index}-attempt-${{{{ github.run_attempt }}}}-part{part}'
            if label == 'Ensure build tree snapshot':
                step['id'] = 'compiled_snapshot'
                step['run'] = step['run'].replace('-Arch x64', '-Arch arm64')
            if label in ('Upload fingerprint diagnostics', 'Upload final bundle'):
                step['with'] = {k: v.replace('win-x64', 'win-arm64') if isinstance(v, str) else v
                                for k, v in step['with'].items()}
        job['steps'].append(deepcopy(next(s for s in source['jobs']['build-1']['steps']
                                         if s.get('name') == 'Upload final source receipt')))
    complete = result['jobs']['complete']
    complete['needs'] = [f'build-{i}' for i in range(7, 13)]
    for step in complete['steps']:
        for index in (4, 5, 6):
            step['run'] = step['run'].replace('${{ needs.build-' + str(index) + '.outputs.finished }},', '')
        step['run'] = step['run'].replace('win-x64', 'win-arm64')
    result['jobs']['verify-arm64'] = source['jobs']['verify-arm64']
    return result


def render_arm64_compiled_resume():
    return ('# Generated by tools/gen_windows_arm64_workflow.py; original ARM64 stage6 producer only.\n'
            + yaml.safe_dump(arm64_compiled_resume_workflow(), sort_keys=False, width=120))


def render_compiled_resume():
    return ('# Generated by tools/gen_windows_arm64_workflow.py; fixed compiled Windows157 stage3 only.\n'
            + yaml.safe_dump(compiled_resume_workflow(), sort_keys=False, width=120))


def preflight_workflow(arch):
    """Fixed post-GN/precompile donors; this entry has no cold or arbitrary-run input."""
    result = fresh_workflow(arch)
    name = f'build-win-{arch}-156-preflight-resume'
    result['name'] = name
    result['run-name'] = name + ' jobs=${{ inputs.compile_jobs }}'
    result['on'] = {'workflow_dispatch': {'inputs': {
        'compile_jobs': {'type': 'string', 'default': 'auto'},
    }}}
    result['concurrency']['group'] = name + '-${{ github.ref }}'
    for index in range(1, 13):
        job = result['jobs'][f'build-{index}']
        steps = []
        for step in job['steps']:
            label = step.get('name', '')
            if label == 'Require explicit Windows156 fresh authorization':
                step = {'name': 'Require fixed main recovery', 'shell': 'powershell',
                        'run': "if ($env:GITHUB_REF -cne 'refs/heads/main') { throw 'Fixed recovery requires main' }"}
            if step.get('uses') == 'actions/checkout@v4':
                step['with'] = {'fetch-depth': 0, 'persist-credentials': False}
            if label == 'Restore latest valid preserved snapshot':
                step = {'name': 'Restore exact reviewed precompile donor', 'shell': 'powershell',
                        'env': {'GH_TOKEN': '${{ github.token }}'},
                        'run': f'''python tools/windows156_preflight_resume.py --phase metadata --arch {arch} --repo "$env:GITHUB_WORKSPACE" --report "$env:RUNNER_TEMP\\windows156-origin.json"
if ($LASTEXITCODE -ne 0) {{ throw 'Fixed donor metadata/helper review failed; no cold fallback' }}
python tools/download_windows_snapshot.py --manifest "$env:RUNNER_TEMP\\windows156-origin.json" --destination C:\\restore --report "$env:RUNNER_TEMP\\windows156-download.json"
if ($LASTEXITCODE -ne 0) {{ throw 'Fixed donor archive authentication failed' }}
''' + fresh_extract() + f'''
build/windows/ensure-windows-sdk.ps1 -Arch {arch} -ChromiumVersion 156.0.8078.79 -DownloadDir C:\\c -Install
if ($LASTEXITCODE -ne 0) {{ throw 'Pinned runtime source SDK provisioning failed' }}
python tools/windows156_preflight_resume.py --phase verify --arch {arch} --repo "$env:GITHUB_WORKSPACE" --workdir C:\\c\\chromix --origin "$env:RUNNER_TEMP\\windows156-origin.json" --download "$env:RUNNER_TEMP\\windows156-download.json" --report "$env:RUNNER_TEMP\\windows156-preflight-source.json" --environment-report "$env:RUNNER_TEMP\\windows156-environment.json"
if ($LASTEXITCODE -ne 0) {{ throw 'Unchanged source/GN/PGO verification failed; no cold fallback' }}
$evidence = 'C:\\c\\chromix\\fingerprint-diagnostics\\preflight-resume'
if (Test-Path $evidence) {{ throw 'Recovery evidence already exists' }}
New-Item -ItemType Directory -Path $evidence | Out-Null
Copy-Item "$env:RUNNER_TEMP\\windows156-*.json" $evidence
'''}
            if step.get('id') == 'stage':
                step.pop('env', None)
                step['run'] = f'build\\windows\\ci-stage.ps1 -StageIndex {index} -MaxStages 12 -FreshNative -FromSynced'
            steps.append(step)
            if label == 'Restore latest valid preserved snapshot':
                steps.append({'name': 'Upload preflight recovery evidence', 'if': '${{ always() }}',
                              'uses': 'actions/upload-artifact@v4',
                              'with': {'name': f'preflight-win-{arch}-attempt-${{{{ github.run_attempt }}}}',
                                       'path': '${{ runner.temp }}/windows156-*.json',
                                       'if-no-files-found': 'warn', 'retention-days': 14}})
        job['steps'] = steps
    return result


def render_preflight(arch):
    return ('# Generated by tools/gen_windows_arm64_workflow.py; fixed Windows156 precompile recovery only.\n'
            + yaml.safe_dump(preflight_workflow(arch), sort_keys=False, width=120))


def fresh_extract():
    return '''& 7z.exe t C:\\restore\\tree.7z.001
if ($LASTEXITCODE -ne 0) { throw 'Preserved tree archive verification failed' }
if (Test-Path C:\\c\\chromix) { throw 'Refusing to overwrite existing source/output' }
& 7z.exe x C:\\restore\\tree.7z.001 -oC:\\c -y
if ($LASTEXITCODE -ne 0) { throw 'Preserved tree restore failed' }
Remove-Item -LiteralPath C:\\restore -Recurse -Force'''


def append_patches(arch):
    return f'''
$donor = (Get-Content "$env:RUNNER_TEMP\\windows159-snapshot.json" -Raw | ConvertFrom-Json).head_sha
& git fetch --no-tags --depth 1 origin $donor
if ($LASTEXITCODE -ne 0) {{ throw 'Donor commit is unavailable' }}
& git worktree add --detach "$env:RUNNER_TEMP\\chromix-previous-repo" $donor
if ($LASTEXITCODE -ne 0) {{ throw 'Donor checkout failed' }}
python tools/append159_patches.py --workdir C:\\c\\chromix --previous-repo "$env:RUNNER_TEMP\\chromix-previous-repo" --platform windows --arch {arch}
if ($LASTEXITCODE -ne 0) {{ throw 'Preserved tree cannot be carried forward' }}'''


def render_fresh(arch, major=156):
    return (f'# Generated by tools/gen_windows_arm64_workflow.py; explicit Windows{major} fresh/native-PGO2 only.\n'
            + yaml.safe_dump(fresh_workflow(arch, major), sort_keys=False, width=120))


def render():
    return ('# Generated by tools/gen_windows_arm64_workflow.py; edit the generator or x64 template.\n'
            '# x64-host cross-build; success requires the separate native ARM64 verification job.\n'
            + yaml.safe_dump(workflow(), sort_keys=False, width=120))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    outputs = {OUTPUT: render()}
    outputs.update({OUTPUT.parent / f'build-win-{arch}-159-fresh.yml': render_fresh(arch, 159)
                    for arch in ('x64', 'arm64')})
    for path, expected in outputs.items():
        if args.check:
            if not path.is_file() or path.read_text(encoding='utf-8') != expected:
                parser.exit(1, f'{path.name} is stale; run tools/gen_windows_arm64_workflow.py\n')
        else:
            path.write_text(expected, encoding='utf-8')


if __name__ == '__main__':
    main()
