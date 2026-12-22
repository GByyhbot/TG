"""Stage code, validate a candidate image, then publish without replacing runtime config."""
import argparse
import base64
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
# 两个点文件同样被 tests/test_build_context_ignore.py 读取；`"$STAGE"/*` 不匹配点文件，
# 所以 release.sh 里为它们单开了一条挂载循环。
ROOT_FILES = ('Dockerfile', 'requirements.txt', 'release.sh', 'release.py',
              'config.example.yaml', 'docker-compose.yml', '.dockerignore', '.gitignore')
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
    # 前端工程源码随发布一起走：镜像的 fe 阶段要 `npm ci` + `vite build`，
    # 而 tests/ 的前端守卫（CSS/导航口径一致性）会直接读 frontend/src。
    # node_modules 与 dist 不上传（前者由锁文件重建，后者在镜像里构建）。
    files.extend(p for p in (ROOT / 'frontend').rglob('*')
                 if p.is_file()
                 and '__pycache__' not in p.parts
                 and 'node_modules' not in p.parts
                 and 'dist' not in p.relative_to(ROOT / 'frontend').parts)
    files.extend(ROOT / n for n in ROOT_FILES)
    files.extend(sorted(ROOT.glob(ROOT_DOC_GLOB)))
    return sorted(files)


def manifest(files):
    return {'created_at': datetime.now(timezone.utc).isoformat(),
            'files': {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in files}}


# --- SSH 主机密钥：校验、观测与接入（O-06 / M-07）---------------------------------
# 这三件事必须共用同一个 known_hosts 口径，否则「connect 读 A、--trust-host-key 写 B」
# 会让发布通道看起来在校验，实际每次都在走缺省策略。tests/test_release_hostkey.py 钉住。

def known_hosts_path():
    """主机密钥文件的唯一来源（可用 TG_DEPLOY_KNOWN_HOSTS 指到别处）。"""
    return os.path.expanduser(os.getenv('TG_DEPLOY_KNOWN_HOSTS', '~/.ssh/known_hosts'))


def host_key_pattern(host, port=22):
    return host if port == 22 else '[%s]:%d' % (host, port)


def host_key_line(host, key, port=22):
    return '%s %s %s' % (host_key_pattern(host, port), key.get_name(),
                         base64.b64encode(key.asbytes()).decode('ascii'))


def host_key_fingerprint(key):
    return 'SHA256:' + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode('ascii')


def normalize_fingerprint(value):
    """比对用口径：`ssh-keygen -lf` 打印的 SHA256 不带 base64 补位的 `=`，
    照抄过来必须还能对上，否则严格比较会把正确指纹判成不匹配（然后人就回去放宽策略了）。"""
    text = str(value or '').strip().lower()
    if text.startswith('sha256:'):
        text = text[len('sha256:'):]
    return text.rstrip('=')


def fetch_host_key(host, port=22, timeout=15):
    """只做传输层握手取主机密钥，不发送任何凭据——密钥没核实前不能把密码交给对方。"""
    import socket

    import paramiko
    sock = socket.create_connection((host, port), timeout=timeout)
    try:
        transport = paramiko.Transport(sock)
        try:
            transport.start_client(timeout=timeout)
            return transport.get_remote_server_key()
        finally:
            transport.close()
    finally:
        sock.close()


def _known_hosts_hosts(line):
    head = line.split(' ', 1)[0]
    return head.split(',') if head and not line.lstrip().startswith('#') else []


def apply_host_keys(client, reject_policy=None):
    """校验用的密钥集与 `--trust-host-key` 写入的是同一个文件。

    新机器没有 known_hosts 是正常状态，不是错误——此时只是让 RejectPolicy 走拒绝分支，
    由 host_key_guidance 给出接入命令；把它当异常抛出会让人顺手改回宽松策略。
    `reject_policy` 只为测试注入（候选镜像不装 paramiko），生产调用留空即真策略。
    """
    if reject_policy is None:
        import paramiko
        reject_policy = paramiko.RejectPolicy
    client.load_system_host_keys()
    path = known_hosts_path()
    if os.path.isfile(path):
        client.load_host_keys(path)
    client.set_missing_host_key_policy(reject_policy())
    return path


def pin_host_key(host, expect_fingerprint, path=None, port=22):
    """带外指纹一致才把密钥写进 known_hosts；不一致返回 ('rejected', 实测指纹) 且不改文件。"""
    key = fetch_host_key(host, port)
    got = host_key_fingerprint(key)
    target = known_hosts_path() if path is None else path
    if normalize_fingerprint(expect_fingerprint) != normalize_fingerprint(got):
        return 'rejected', got
    pattern = host_key_pattern(host, port)
    lines = []
    if os.path.isfile(target):
        with open(target, encoding='utf-8', errors='replace') as handle:
            lines = [line for line in handle.read().splitlines()
                     if pattern not in _known_hosts_hosts(line)]
    lines.append(host_key_line(host, key, port))
    body = '\n'.join(lines) + '\n'
    directory = os.path.dirname(target) or '.'
    os.makedirs(directory, exist_ok=True)
    tmp = os.path.join(directory, '.known_hosts.tmp')
    # 凭据文件从创建起就是 0600，并在同一目录里原子替换（H-04 同一口径）。
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w',
                   encoding='utf-8', newline='\n') as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, target)
    return 'pinned', got


def host_key_guidance(host, error, port=22):
    """校验失败时给出可比对的指纹与确切的接入命令，且绝不涉及密码。"""
    lines = ['主机密钥校验未通过：%s' % error,
             '发布通道要求密钥先核实，未核实不会继续上传或改动线上。']
    try:
        got = host_key_fingerprint(fetch_host_key(host, port))
    except Exception as exc:
        return '\n'.join(lines + ['（再次取密钥失败，请在同一网络环境用 ssh-keygen -H -F 核对：%s）' % exc])
    lines += ['实测指纹 %s' % got,
              '带外核对（NAS 控制台 `ssh-keygen -lf /etc/ssh/ssh_host_*_key.pub`）后接入：',
              '  python release.py --trust-host-key --expect-fingerprint %s' % got]
    return '\n'.join(lines)


def main():
    import paramiko
    load_deploy_environment()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default=os.getenv('TG_DEPLOY_HOST', '192.168.31.95'))
    parser.add_argument('--user', default=os.getenv('TG_DEPLOY_USER'))
    parser.add_argument('--remote', default=os.getenv('TG_DEPLOY_ROOT', '/vol1/1000/TG'))
    parser.add_argument('--rollback', nargs='?', const='latest', metavar='IMAGE')
    parser.add_argument('--show-host-key', action='store_true',
                        help='只握手取主机密钥并打印指纹，不认证、不发布')
    parser.add_argument('--trust-host-key', action='store_true',
                        help='把实测密钥写入 known_hosts（需 --expect-fingerprint 带外核对），不发布')
    parser.add_argument('--expect-fingerprint', metavar='SHA256:...')
    args = parser.parse_args()

    # 密钥观测/接入是独立动作：不发密码、不上传代码，避免"顺手把发布也跑了"。
    if args.show_host_key:
        key = fetch_host_key(args.host)
        print('%s\n%s' % (host_key_fingerprint(key), host_key_line(args.host, key)))
        return 0
    if args.trust_host_key:
        if not args.expect_fingerprint:
            parser.error('--trust-host-key 需要 --expect-fingerprint，先按 --show-host-key 的指纹带外核对')
        state, got = pin_host_key(args.host, args.expect_fingerprint)
        print('%s %s (%s) -> %s' % (state, args.host, got, known_hosts_path()))
        return 0 if state == 'pinned' else 2
    if not args.user:
        parser.error('SSH user is required via --user or TG_DEPLOY_USER')
    password = os.getenv('TG_DEPLOY_PASSWORD') or getpass.getpass('SSH password: ')
    client = paramiko.SSHClient()
    apply_host_keys(client)
    # M-07/O-06：未知或变更的密钥直接拒绝——发布通道能改线上 compose，静默接受等于
    # 把凭据和代码一起交给中间人。首次接入走 --trust-host-key（带外指纹核对）。
    try:
        client.connect(args.host, username=args.user, password=password, timeout=20)
    except paramiko.BadHostKeyException as error:
        raise SystemExit(host_key_guidance(args.host, error))
    except paramiko.SSHException as error:
        if 'not found in known_hosts' not in str(error):
            raise
        raise SystemExit(host_key_guidance(args.host, error))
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
