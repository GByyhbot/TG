"""Run the real release shell against fake Docker/curl commands.

只在候选镜像里跑：`os.name == 'posix'` 不是保守，是必需——本机 `bash` 会命中
`C:\\Windows\\System32\\bash.exe`（WSL 存根），它不接受 `-c` 脚本而是打印
「没有已安装的 Linux 发行版」后退出，于是三条断言全部以「release invoked no fake
commands」失败。2026-11-26 目录挂载改动（H-04）让本地全绿、镜像红 3 项，就是这条
跳过造成的盲区：**改了 release.sh 不能只靠本地全量**，要么显式用 Git Bash 跑本模块，
要么等镜像门禁。
"""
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
    def scenario(self, failure='', layout='dir'):
        """layout 选择项目目录里的配置摆放：目录挂载（H-04 之后）/ 旧单文件 / 缺失。"""
        script = Path(__file__).parents[1] / 'release.sh'
        if not script.is_file():
            self.skipTest('release.sh is not mounted')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'release.sh').write_bytes(script.read_bytes())
            if layout == 'dir':
                (root / 'config').mkdir()
                (root / 'config' / 'config.yaml').write_text('admin: {}\n', encoding='utf-8')
            elif layout == 'legacy':
                (root / 'config.yaml').write_text('admin: {}\n', encoding='utf-8')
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

    def test_both_config_layouts_reach_the_build(self):
        """H-04 的兼容层：目录布局与旧单文件都要走通——发布不会替存量安装迁移 compose。"""
        for layout in ('dir', 'legacy'):
            with self.subTest(layout=layout):
                result, calls = self.scenario(layout=layout)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(any(a[:2] == ['docker', 'build'] for a in calls),
                                '%s 布局没走到 docker build，配置解析把它挡在了前面' % layout)

    def test_missing_config_fails_before_touching_image_state(self):
        """缺配置必须在建 `prev-$TS` 标签之前退出：否则半途失败还得靠回滚收拾。"""
        result, calls = self.scenario(layout='none')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('No config.yaml in', result.stderr)
        touched = [a for a in calls if a[:2] in (['docker', 'build'], ['docker', 'tag'], ['docker', 'run'])]
        self.assertEqual([], touched, '配置缺失却已经开始动镜像')
