"""Run the real release shell against fake Docker/curl commands."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(os.name == 'posix' and shutil.which('bash'), 'requires bash')
class ReleaseFlowTests(unittest.TestCase):
    def scenario(self, failure=''):
        script = Path(__file__).parents[1] / 'release.sh'
        if not script.is_file():
            self.skipTest('release.sh is not mounted')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'release.sh').write_bytes(script.read_bytes())
            fake = '''#!/usr/bin/env python3
import json,os,pathlib,sys
r=pathlib.Path(os.environ['FAKE_ROOT']);name=sys.argv[1];a=sys.argv[2:]
with (r/'calls').open('a', encoding='utf-8') as f:f.write(json.dumps([name,*a])+'\\n')
if name=='curl':
 if os.environ.get('FAKE_FAILURE')=='smoke' and not (r/'failed').exists():
  (r/'failed').touch();sys.exit(22)
 sys.exit(0)
if a[0]=='compose' and '--format' in a:
 print(json.dumps({'services':{'tgcollector':{'mem_limit':536870912}}}));sys.exit(0)
if a and a[0]=='run' and 'app.preflight' in a:
 for item in a:
  if item.endswith('/database-backup:/backup:rw'):
   backup=pathlib.Path(item.split(':/backup:rw',1)[0]);backup.mkdir(parents=True,exist_ok=True);(backup/'collector.db').touch()
if a[0]=='inspect':
 if 'Health' in a[2]:print('healthy')
 else:print('new-image' if (r/'new').exists() else 'old-image')
elif a[:2]==['image','inspect']:print('new-image')
elif a[0]=='tag' and a[-1]=='tg-tgcollector:latest':
 if a[1]=='old-image':(r/'new').unlink(missing_ok=True)
 else:(r/'new').touch()
elif a[0]=='compose' and 'up' in a and os.environ.get('FAKE_FAILURE')=='switch' and not (r/'failed').exists():
 (r/'failed').touch();sys.exit(1)
'''
            helper = root / 'fake.py'
            helper.write_text(fake, encoding='utf-8')
            bash_env = root / 'bash-env'
            # 用当前解释器而不是裸 `python3`：Windows 上 `python3` 会命中应用执行别名存根。
            python = sys.executable.replace('\\', '/')
            bash_env.write_text(
                f'docker() {{ "{python}" "{helper}" docker "$@"; }}\n'
                f'curl() {{ "{python}" "{helper}" curl "$@"; }}\n'
                'export -f docker curl\n', encoding='utf-8')
            env = dict(os.environ, BASH_ENV=str(bash_env), FAKE_ROOT=str(root),
                       FAKE_FAILURE=failure)
            result = subprocess.run(['bash', str(root / 'release.sh')], env=env,
                                    text=True, capture_output=True, timeout=15,
                                    encoding='utf-8', errors='replace')
            call_log = root / 'calls'
            if not call_log.exists():
                self.fail(f'release invoked no fake commands: rc={result.returncode} stdout={result.stdout!r} stderr={result.stderr!r}')
            calls = [json.loads(line) for line in call_log.read_text(encoding='utf-8').splitlines()]
            return result, calls

    def test_backup_precedes_build_and_success_does_not_rollback(self):
        result, calls = self.scenario()
        self.assertEqual(result.returncode, 0, result.stderr)
        backup = next(i for i, a in enumerate(calls) if a[:3] == ['docker', 'tag', 'old-image'])
        build = next(i for i, a in enumerate(calls) if a[:2] == ['docker', 'build'])
        self.assertLess(backup, build)
        self.assertNotIn(['docker', 'tag', 'old-image', 'tg-tgcollector:latest'], calls)

    def test_switch_and_smoke_failure_restore_running_image(self):
        for failure in ('switch', 'smoke'):
            with self.subTest(failure=failure):
                result, calls = self.scenario(failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(['docker', 'tag', 'old-image', 'tg-tgcollector:latest'], calls)

    def test_release_snapshot_moves_to_rotating_backup_directory(self):
        script = (Path(__file__).parents[1] / 'release.sh').read_text(encoding='utf-8')
        self.assertIn('data/db-backups/collector-release-$TS.db', script)
        self.assertIn('rm -rf -- "$STAGE"', script)
