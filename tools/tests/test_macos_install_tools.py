"""Check the macOS tool installer with stand-ins for brew, curl and uname."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[2]/'build/macos/install-tools.sh'
pytestmark = pytest.mark.skipif(os.name != 'posix', reason='POSIX shell contract')
PROVIDES = {'ninja': ['ninja'], 'coreutils': ['gsplit', 'gtimeout'], 'gpatch': ['gpatch'], 'zstd': ['zstd']}
MOCK = '''
import json, os, sys
from pathlib import Path
root = Path(os.environ['MOCK_ROOT']); cfg = json.loads((root/'config.json').read_text())
name, args = Path(sys.argv[1]).name, sys.argv[2:]
with (root/'calls').open('a') as log: log.write(' '.join([name, *args]) + '\\n')
def provide(formula):
    for tool in cfg['provides'][formula]:
        (root/'bin'/tool).write_text('#!/bin/sh\\n'); (root/'bin'/tool).chmod(0o755)
    (root/('has-'+formula)).touch()
if name == 'uname': print(cfg['machine'])
elif name == 'curl':
    url = next(a for a in args if a.startswith('https://'))
    if any(url.startswith(m) for m in cfg['down']): sys.exit(28)
    Path(args[args.index('-o')+1]).write_text(url)
elif args[0] == 'list': sys.exit(0 if (root/('has-'+args[-1])).exists() else 1)
elif args[0] == 'info':
    print(json.dumps({'formulae': [{'urls': {'stable': {'url': cfg['urls'][args[-1]]}}}]}))
elif args[0] == '--cache': print(root/'cache'/'downloads'/(args[-1]+'.tar.xz'))
elif args[0] == 'install':
    count = root/('tries-'+args[1]); n = int(count.read_text()) if count.exists() else 0
    count.write_text(str(n+1))
    if n < cfg['fail'].get(args[1], 0): sys.exit(1)
    if args[1] not in cfg['broken']: provide(args[1])
    else: (root/('has-'+args[1])).touch()
else: sys.exit('unexpected call')
'''


def run(tmp_path, installed=('ninja', 'zstd'), machine='x86_64', down=(), fail=None, broken=()):
    bin_dir = tmp_path/'bin'
    bin_dir.mkdir()
    (tmp_path/'mock.py').write_text(MOCK)
    for name in ('brew', 'curl', 'uname', 'sleep'):
        body = 'exit 0' if name == 'sleep' else f'exec "{sys.executable}" "{tmp_path}/mock.py" "$0" "$@"'
        (bin_dir/name).write_text('#!/bin/sh\n'+body+'\n')
        (bin_dir/name).chmod(0o755)
    (bin_dir/'python3').symlink_to(sys.executable)
    for name in ('bash', 'mkdir', 'dirname', 'mv', 'rm', 'env'):
        (bin_dir/name).symlink_to(Path('/bin')/name if (Path('/bin')/name).exists() else Path('/usr/bin')/name)
    for formula in installed:
        (tmp_path/('has-'+formula)).touch()
        for tool in PROVIDES[formula]:
            (bin_dir/tool).write_text('#!/bin/sh\n')
            (bin_dir/tool).chmod(0o755)
    (tmp_path/'config.json').write_text(json.dumps({
        'machine': machine, 'down': list(down), 'fail': fail or {}, 'broken': list(broken), 'provides': PROVIDES,
        'urls': {'coreutils': 'https://ftpmirror.gnu.org/coreutils/coreutils-9.12.tar.xz',
                 'gpatch': 'https://ftpmirror.gnu.org/gnu/patch/patch-2.8.1.tar.xz',
                 'ninja': 'https://github.com/ninja-build/ninja/archive/v1.13.2.tar.gz',
                 'zstd': 'https://github.com/facebook/zstd/archive/v1.6.0.tar.gz'}}))
    result = subprocess.run(['/bin/bash', str(SCRIPT)], text=True, capture_output=True, timeout=30,
                            env={'PATH': str(bin_dir), 'MOCK_ROOT': str(tmp_path), 'HOME': str(tmp_path)})
    calls = (tmp_path/'calls').read_text().splitlines()
    return result, calls, [c for c in calls if c.startswith('brew install')]


def test_installed_formulae_are_never_upgraded(tmp_path):
    result, _, installs = run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert installs == ['brew install coreutils', 'brew install gpatch']


def test_intel_takes_gnu_sources_from_a_mirror(tmp_path):
    result, calls, _ = run(tmp_path)
    assert result.returncode == 0, result.stderr
    cache = tmp_path/'cache/downloads'
    assert (cache/'coreutils.tar.xz').read_text() == 'https://mirrors.kernel.org/gnu/coreutils/coreutils-9.12.tar.xz'
    assert (cache/'gpatch.tar.xz').read_text() == 'https://mirrors.kernel.org/gnu/patch/patch-2.8.1.tar.xz'
    assert not list(cache.glob('*.part'))
    assert calls.index('brew install coreutils') > next(i for i, c in enumerate(calls) if c.startswith('curl'))


def test_next_mirror_is_used_when_one_is_down(tmp_path):
    result, _, _ = run(tmp_path, down=['https://mirrors.kernel.org'])
    assert result.returncode == 0, result.stderr
    assert (tmp_path/'cache/downloads/gpatch.tar.xz').read_text().startswith('https://mirrors.ocf.berkeley.edu/gnu/')


def test_homebrew_still_tries_when_every_mirror_is_down(tmp_path):
    result, _, installs = run(tmp_path, down=['https://'])
    assert result.returncode == 0, result.stderr
    assert '::warning::' in result.stdout
    assert installs == ['brew install coreutils', 'brew install gpatch']
    assert not list((tmp_path/'cache/downloads').iterdir())


def test_arm_runner_uses_bottles_without_fetching_sources(tmp_path):
    result, calls, installs = run(tmp_path, machine='arm64')
    assert result.returncode == 0, result.stderr
    assert len(installs) == 2 and not [c for c in calls if c.startswith('curl')]


def test_non_gnu_sources_are_left_to_homebrew(tmp_path):
    result, calls, installs = run(tmp_path, installed=('coreutils', 'gpatch'))
    assert result.returncode == 0, result.stderr
    assert installs == ['brew install ninja', 'brew install zstd']
    assert not [c for c in calls if c.startswith('curl')]


def test_install_is_retried_and_then_fails(tmp_path):
    result, _, installs = run(tmp_path, fail={'coreutils': 2})
    assert result.returncode == 0, result.stderr
    assert installs.count('brew install coreutils') == 3


def test_persistent_failure_fails_the_step(tmp_path):
    result, _, installs = run(tmp_path, fail={'coreutils': 9})
    assert result.returncode == 1
    assert installs == ['brew install coreutils']*3
    assert '::error::Unable to install coreutils' in result.stdout


def test_missing_tool_after_installation_fails(tmp_path):
    result, _, _ = run(tmp_path, broken=['gpatch'])
    assert result.returncode == 1
    assert '::error::gpatch is missing' in result.stdout
