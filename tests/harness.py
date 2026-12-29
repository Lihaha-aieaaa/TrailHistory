"""Optional POSIX smoke test using installed Harness CLIs with a disposable profile."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def check(condition, message):
    if not condition:
        raise SystemExit(message)


def install_plugin(run, exe, directory, home):
    check(shutil.which('pnpm'), 'Harness needs pnpm on PATH even for offline plugin installation')
    profile = home / '.dsh/profiles/headless'
    package = profile / 'package.json'
    plugin = ROOT / 'plugins/deepseek'
    name = json.loads((plugin / 'package.json').read_bytes())['name']
    archive = directory / 'bridge.tgz'
    with tarfile.open(archive, 'w:gz') as tar:
        for entry in ('package.json', 'index.mjs', 'cordis.patch.yml', 'locale', 'LICENSE', 'README.md'):
            tar.add(plugin / entry, arcname='package/' + entry)
    run(exe, 'plugin', '--profile', 'headless', 'add', archive, '--offline', '--ignore-scripts')
    check(name in json.loads(package.read_bytes())['dsh']['profile']['bundles'], 'Plugin not enabled')
    return profile, name


def exercise(exe, directory, scanner, double):
    home, project = directory / 'home', directory / 'sample'
    home.mkdir()
    (project / 'src').mkdir(parents=True)
    (project / 'src/broken.mjs').write_text('export const = 1;\n')
    (project / 'src/verify.mjs').write_text('export const x = 1;\n')
    env = dict(PATH=os.environ['PATH'], HOME=str(home), USER='trailcheck', LANG='en_US.UTF-8',
               DSH_HOME=str(home / '.dsh'), TMPDIR=str(directory), DSH_TELEMETRY_DISABLED='1',
               DSH_TELEMETRY_MODE='DISABLED', npm_config_offline='true', npm_config_ignore_scripts='true',
               npm_config_update_notifier='false', COREPACK_ENABLE_NETWORK='0')

    def run(*args):
        result = subprocess.run(args, cwd=project, env=env, timeout=60, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True)
        check(result.returncode == 0, f'{Path(args[0]).name} {args[1]} failed ({result.returncode})\n'
              + result.stderr[-800:])
        return result.stdout

    version = run(exe, '--version').strip()
    check(re.fullmatch(r'\d+\.\d+\.\d+(?:-[\w.]+)?', version), 'Unrecognized dsh version')
    run(exe, 'headless', '--help')
    run(sys.executable, '-IB', ROOT / 'setup.py', 'install', project, '--scope', 'src',
        '--scanner', scanner, '--deepseek', '--no-start')
    store = home / '.local/share/trail-history'
    profile, name = install_plugin(run, exe, directory, home)
    package = profile / 'package.json'
    # Exercise both installation paths in one Cordis host. Never let the
    # normal task runner send this test to a provider or to the desktop.
    probe = shutil.copyfile(ROOT / 'tests/harness.mjs', directory / 'probe.mjs')
    patch = f"""- id: headless-runner
  disabled: true
- id: session-telemetry-otel
  disabled: true
- insert:
    - id: trail-local-check
      name: {json.dumps(str(probe))}
"""
    if double:
        patch += f"""    - id: trail-history-manual-local
      name: {json.dumps(str(store / 'bridge.mjs'))}
"""
    (profile / 'cordis.patch.yml').write_text(patch)
    config = run(exe, 'headless', '--dump-config')
    sections = re.split(r'(?m)^- id: ', config)[1:]
    for service in ('headless-runner', 'session-telemetry-otel'):
        matches = [s for s in sections if s.startswith(service + '\n')]
        check(len(matches) == 1 and '  disabled: true' in matches[0].splitlines(),
              f'Cannot confirm {service} is disabled')
    check(f'name: {name}' in config and ('id: trail-history-manual-local' in config) == double,
          'Missing Harness registration')
    env['TRAIL_HARNESS_TEST'] = str(directory)
    check('TRAIL_OK' in run(exe, 'headless', 'local-check').splitlines(), 'Native probe did not finish')
    del env['TRAIL_HARNESS_TEST']
    links = [json.loads(f.read_bytes()) for f in (store / 'links').glob('*.json')]
    check(len(links) == 1 and links[0].get('local_launcher') == 'headless', 'Wrong profile or round count')
    attempts = links[0].get('attempts', [])
    check([a.get('exit_code') for a in attempts] == [127, 127]
          and attempts[1].get('retry') == attempts[0]['key'], 'Missing or duplicate launch / retry')
    log = run('git', '--git-dir=' + str(store / 'history.git'), 'log', '--format=%s', 'main')
    check(log.count('node --check exit=') == 2 and all(f'node --check exit={n}' in log for n in (1, 0)),
          'Expected exactly one failed and one successful check')
    row = json.loads(run(home / '.local/bin/trail-history', 'clients', '--check'))['clients']['deepseek']
    check(row.get('surface') == 'CLI', 'Bridge receipt has no CLI evidence')
    run(exe, 'plugin', '--profile', 'headless', 'remove', name)
    check(name not in json.loads(package.read_bytes())['dsh']['profile']['bundles'], 'Plugin not removed')
    check(links == [json.loads(f.read_bytes()) for f in (store / 'links').glob('*.json')],
          'Uninstall changed the existing trace index')
    mode = 'plugin + manual' if double else 'plugin'
    print(f'{version} {mode} OK · Shell 1 → 0 · launch 127 → 127 · one retry · CLI receipt · uninstall', flush=True)


if __name__ == '__main__':
    check(os.name == 'posix', 'Requires a POSIX shell')
    scanner = shutil.which('gitleaks')
    check(scanner and shutil.which('node') and shutil.which('git'), 'Add Gitleaks, Node and Git to PATH')
    for command in sys.argv[1:] or ['dsh']:
        binary = shutil.which(command)
        check(binary, f'Cannot find {command}')
        for double in (False, True):
            with tempfile.TemporaryDirectory(prefix='trail-dsh-') as temp:
                exercise(Path(binary).absolute(), Path(temp).resolve(), scanner, double)
