"""Stage code, validate a candidate image, then publish without replacing runtime config."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import shlex
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent

# 仓库根工件：镜像里只有 /app/app，而 tests/ 的口径护栏要读配置模板、compose 与文档。
# 这两项必须同时出现在 release.sh 的 validate 挂载里，否则镜像门禁 FileNotFoundError
# （tests/test_release_readiness.py 钉住这条对应关系）。
ROOT_FILES = ('Dockerfile', 'requirements.txt', 'release.sh', 'release.py',
              'config.example.yaml', 'docker-compose.yml')
ROOT_DOC_GLOB = 'docs/*.md'


def load_deploy_environment():
    """Load the ignored local credential file without printing its contents."""
    path = ROOT / '.env.deploy'
    if not path.is_file():
        return
    for raw in path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        if key.startswith('TG_DEPLOY_'):
            os.environ.setdefault(key, value)


def collect():
    files = []
    for folder in ('app', 'tests'):
        files.extend(p for p in (ROOT / folder).rglob('*')
                     if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc' and p.name != 'build_info.json')
    files.extend(ROOT / n for n in ROOT_FILES)
    files.extend(sorted(ROOT.glob(ROOT_DOC_GLOB)))
    return sorted(files)


def manifest(files):
    return {'created_at': datetime.now(timezone.utc).isoformat(),
            'files': {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in files}}


def main():
    import paramiko
    load_deploy_environment()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default=os.getenv('TG_DEPLOY_HOST', '192.168.31.95'))
    parser.add_argument('--user', default=os.getenv('TG_DEPLOY_USER'))
    parser.add_argument('--remote', default=os.getenv('TG_DEPLOY_ROOT', '/vol1/1000/TG'))
    parser.add_argument('--rollback', nargs='?', const='latest', metavar='IMAGE')
    args = parser.parse_args()
    if not args.user:
        parser.error('SSH user is required via --user or TG_DEPLOY_USER')
    password = os.getenv('TG_DEPLOY_PASSWORD') or getpass.getpass('SSH password: ')
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    # First connection uses Paramiko's warning policy; known-host mismatches still fail.
    client.set_missing_host_key_policy(paramiko.WarningPolicy())
    client.connect(args.host, username=args.user, password=password, timeout=20)
    # 长构建期间的 SSH 保活：防止 NAT/防火墙静默断连导致远端进程被杀（表现为退出码 137）
    client.get_transport().set_keepalive(15)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    stage = args.remote.rstrip('/') + '/releases/' + stamp
    try:
        sftp = client.open_sftp()
        def mkdir(path):
            try:
                sftp.stat(path)
            except FileNotFoundError:
                parent = path.rsplit('/', 1)[0]
                if parent: mkdir(parent)
                sftp.mkdir(path)
        mkdir(stage)
        files = collect()
        for local in files:
            rel = local.relative_to(ROOT).as_posix()
            target = stage + '/' + rel
            mkdir(target.rsplit('/', 1)[0])
            sftp.put(str(local), target)
        with sftp.open(stage + '/app/build_info.json', 'w') as stream:
            stream.write(json.dumps(dict(manifest(files), release=stamp), ensure_ascii=False))
        sftp.close()

        def run_remote(cmd):
            """执行远端命令并流式回显；返回退出码。"""
            stdin, stdout, stderr = client.exec_command('sudo -S -p "" ' + shlex.join(cmd), timeout=1800)
            stdin.write(password + '\n'); stdin.flush()
            for line in stdout:
                print(line, end='', flush=True)
            error = stderr.read().decode('utf-8', 'replace')
            if error: print(error[-2000:])
            return stdout.channel.recv_exit_status()

        if args.rollback:
            cmd = ['bash', stage + '/release.sh', '--project-dir', args.remote, '--rollback', args.rollback]
            return run_remote(cmd)

        # 两阶段执行：构建验证与切换分离。切换阶段幂等，
        # 连接中断（典型为退出码 137）后重跑只是再打一次 tag + 重建容器，代价几秒。
        validate_cmd = ['bash', stage + '/release.sh', '--project-dir', args.remote, '--validate']
        code = run_remote(validate_cmd)
        if code != 0:
            print(f'\nvalidate phase failed (exit {code}); retrying once (build layers are cached)')
            code = run_remote(validate_cmd)
        if code != 0:
            print(f'\nvalidate phase failed twice (exit {code}); stage kept at {stage} for inspection')
            return code

        switch_cmd = ['bash', stage + '/release.sh', '--project-dir', args.remote, '--switch']
        attempts = 3
        for attempt in range(1, attempts + 1):
            code = run_remote(switch_cmd)
            if code == 0:
                break
            print(f'\nswitch phase failed (exit {code}); attempt {attempt}/{attempts} — retrying (idempotent)')
        else:
            print(f'\nswitch phase failed {attempts} times (exit {code}); stage kept at {stage}.')
            print('Manual recovery: docker tag tg-tgcollector:release-<TS> tg-tgcollector:latest, '
                  'then docker compose up -d --no-build --force-recreate tgcollector')
            return code

        # 成功后才清理 stage（release.sh 自身就在 stage 里，不能提前删）。
        cleanup = run_remote(['bash', '-c', 'rm -rf -- ' + shlex.quote(stage)])
        if cleanup != 0:
            print(f'warning: stage cleanup failed (exit {cleanup}); remove {stage} manually')
        return 0
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
