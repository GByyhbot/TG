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
    files.extend(ROOT / n for n in ('Dockerfile', 'requirements.txt', 'release.sh', 'release.py', 'migrate_sr.py'))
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
        cmd = ['bash', stage + '/release.sh', '--project-dir', args.remote]
        if args.rollback:
            cmd += ['--rollback', args.rollback]
        stdin, stdout, stderr = client.exec_command('sudo -S -p "" ' + shlex.join(cmd), timeout=1800)
        stdin.write(password + '\n'); stdin.flush()
        for line in stdout:
            print(line, end='')
        error = stderr.read().decode('utf-8', 'replace')
        if error: print(error[-2000:])
        return stdout.channel.recv_exit_status()
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
