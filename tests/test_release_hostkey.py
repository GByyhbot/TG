# -*- coding: utf-8 -*-
"""M-07 / O-06：发布通道必须校验 SSH 主机密钥，未知或变更的密钥直接拒绝。

原来的写法是 `load_system_host_keys()` + `WarningPolicy()`：paramiko 的
`load_system_host_keys` 只读 `/etc/ssh/ssh_known_hosts`（Windows 上是
`%PROGRAMDATA%\\ssh\\ssh_known_hosts`），**不含 `~/.ssh/known_hosts`**，所以 NAS 的
密钥对 paramiko 来说每次都是「首次见到」，WarningPolicy 只是打一行告警就继续——
密码和整份代码一起发给了没验证过的对端。

现在的口径：校验文件与入库文件必须是同一个（`known_hosts_path()`），首次接入走
`--trust-host-key` 且要求带外核对过的指纹，指纹不符就不写文件。

本模块不 import paramiko——候选镜像的 `requirements.txt` 里没有它，测试里引用它就
会在镜像门禁 `ModuleNotFoundError`（§16 踩过）。策略类由参数注入，
`release.apply_host_keys` 在注入时不碰 paramiko，默认分支才 import。
"""
import base64
import inspect
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import release  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class FakeKey:
    """够用的主机密钥替身：apply_host_keys/pin_host_key 只用 asbytes() 与 get_name()。"""

    def __init__(self, blob=b'fake-ed25519-blob', name='ssh-ed25519'):
        self.blob = blob
        self.name = name

    def asbytes(self):
        return self.blob

    def get_name(self):
        return self.name


class RecordingClient:
    def __init__(self):
        self.calls = []
        self.policy = None

    def load_system_host_keys(self):
        self.calls.append('system')

    def load_host_keys(self, filename):
        self.calls.append(('user', filename))

    def set_missing_host_key_policy(self, policy):
        self.calls.append('policy')
        self.policy = policy


class RecorderPolicy:
    def __init__(self):
        pass


def silent_policy_hits(source):
    """源码头上的「静默接受未知密钥」写法；返回命中的策略名，供正反两组断言共用。"""
    return sorted({name for name in ('WarningPolicy', 'AutoAddPolicy') if name in source})


class HostKeyPolicyTests(unittest.TestCase):
    def test_the_pinned_file_is_the_one_used_for_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            known = os.path.join(directory, 'known_hosts')
            Path(known).write_text('10.0.0.1 ssh-ed25519 AAAA\n', encoding='utf-8')
            client = RecordingClient()
            with patch.dict(os.environ, {'TG_DEPLOY_KNOWN_HOSTS': known}):
                self.assertEqual(known, release.apply_host_keys(client, reject_policy=RecorderPolicy))
        self.assertIn('system', client.calls)
        self.assertIn(('user', known), client.calls,
                      'known_hosts 根本没被载入，RejectPolicy 只能把每台主机都当首次见到')
        self.assertIsInstance(client.policy, RecorderPolicy)

    def test_missing_known_hosts_is_rejection_not_a_crash(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = os.path.join(directory, 'sub', 'known_hosts')
            client = RecordingClient()
            with patch.dict(os.environ, {'TG_DEPLOY_KNOWN_HOSTS': missing}):
                self.assertEqual(missing, release.apply_host_keys(client, reject_policy=RecorderPolicy))
        self.assertNotIn('user', [call[0] for call in client.calls if isinstance(call, tuple)])
        self.assertIsInstance(client.policy, RecorderPolicy,
                              '文件缺失就跳过策略设置，等于回到静默接受')

    def test_release_source_no_longer_accepts_unknown_keys_silently(self):
        source = (ROOT / 'release.py').read_text(encoding='utf-8')
        self.assertIn('paramiko.RejectPolicy', source)
        self.assertEqual([], silent_policy_hits(source),
                         '发布通道里还留着不校验主机密钥的策略')

    def test_scanner_catches_a_silent_policy(self):
        # 反证：上一条不是空断言，写回旧策略就会被抓住。
        self.assertEqual(['WarningPolicy'], silent_policy_hits('p = paramiko.WarningPolicy()\n'))
        self.assertEqual([], silent_policy_hits('p = paramiko.RejectPolicy()\n'))


class PinHostKeyTests(unittest.TestCase):
    def setUp(self):
        self.key = FakeKey()
        self.fingerprint = release.host_key_fingerprint(self.key)
        self.fetch = patch.object(release, 'fetch_host_key',
                                  return_value=self.key)
        self.fetch.start()
        self.addCleanup(self.fetch.stop)

    def test_a_mismatching_fingerprint_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            known = os.path.join(directory, 'known_hosts')
            original = '10.0.0.1 ssh-ed25519 AAAA\n# comment\n'
            Path(known).write_text(original, encoding='utf-8')
            state, got = release.pin_host_key('192.0.2.7', 'SHA256:not-the-real-one', path=known)
            self.assertEqual('rejected', state)
            self.assertEqual(self.fingerprint, got)
            self.assertEqual(original, Path(known).read_text(encoding='utf-8'),
                             '指纹没对上却已经改了信任库——那就变成先信后问了')
            self.assertEqual(['known_hosts'], sorted(os.listdir(directory)),
                             '失败路径留下了多余文件（临时文件没清）')

    def test_matching_fingerprint_writes_a_parseable_line(self):
        with tempfile.TemporaryDirectory() as directory:
            known = os.path.join(directory, 'known_hosts')
            Path(known).write_text('10.0.0.1 ssh-ed25519 AAAA\n# keep me\n', encoding='utf-8')
            state, got = release.pin_host_key('192.0.2.7', self.fingerprint, path=known)
            self.assertEqual('pinned', state)
            self.assertEqual(self.fingerprint, got)
            body = Path(known).read_text(encoding='utf-8').splitlines()
            self.assertIn('# keep me', body, '入库时把无关行吃掉了')
            entry = [line for line in body if line.startswith('192.0.2.7 ')]
            self.assertEqual(1, len(entry))
            _host, name, blob = entry[0].split(' ')
            self.assertEqual('ssh-ed25519', name)
            self.assertEqual(self.key.asbytes(), base64.b64decode(blob + '=='))
            self.assertEqual([], [x for x in os.listdir(directory) if x.endswith('.tmp')])

    def test_repining_replaces_the_stale_entry_instead_of_duplicating(self):
        # 密钥轮换后如果两条并存，SSH 取第一条匹配 → 新入库的那条形同没写。
        with tempfile.TemporaryDirectory() as directory:
            known = os.path.join(directory, 'known_hosts')
            Path(known).write_text('192.0.2.7 ssh-ed25519 AAAA\n10.0.0.1 ssh-rsa BBBB\n',
                                   encoding='utf-8')
            release.pin_host_key('192.0.2.7', self.fingerprint, path=known)
            body = Path(known).read_text(encoding='utf-8').splitlines()
            self.assertEqual(1, len([line for line in body if line.startswith('192.0.2.7 ')]))
            self.assertIn('10.0.0.1 ssh-rsa BBBB', body)
            entry = [line for line in body if line.startswith('192.0.2.7 ')][0]
            self.assertIn(base64.b64encode(self.key.asbytes()).decode('ascii'), entry)

    def test_openssh_style_fingerprint_without_padding_is_accepted(self):
        # `ssh-keygen -lf` 打印的 SHA256 不带 base64 的 '='；照抄必须还能通过，
        # 否则人只会去放宽策略而不是去核对指纹。
        with tempfile.TemporaryDirectory() as directory:
            known = os.path.join(directory, 'known_hosts')
            state, _got = release.pin_host_key('192.0.2.7', self.fingerprint.rstrip('='), path=known)
            self.assertEqual('pinned', state)
            self.assertTrue(os.path.isfile(known))

    def test_port_style_pattern_is_used_off_the_default_port(self):
        line = release.host_key_line('192.0.2.7', self.key, port=2222)
        self.assertTrue(line.startswith('[192.0.2.7]:2222 ssh-ed25519 '), line)

    def test_trust_flow_works_when_the_directory_does_not_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            known = os.path.join(directory, '.ssh', 'known_hosts')
            state, _got = release.pin_host_key('192.0.2.7', self.fingerprint, path=known)
            self.assertEqual('pinned', state, '新机器（还没有 .ssh 目录）接入不了，就会绕开校验')
            fields = Path(known).read_text(encoding='utf-8').split()
            self.assertEqual(['192.0.2.7', 'ssh-ed25519'], fields[:2])
            self.assertEqual(self.key.asbytes(), base64.b64decode(fields[2] + '=='))


class GuidanceTests(unittest.TestCase):
    def test_guidance_gives_the_fingerprint_and_the_exact_command(self):
        key = FakeKey()
        with patch.object(release, 'fetch_host_key', return_value=key):
            message = release.host_key_guidance('192.0.2.7', RuntimeError('no key'))
        self.assertIn(release.host_key_fingerprint(key), message)
        self.assertIn('--trust-host-key --expect-fingerprint', message)

    def test_guidance_survives_a_host_that_refuses_to_handshake(self):
        with patch.object(release, 'fetch_host_key', side_effect=OSError('connection refused')):
            message = release.host_key_guidance('192.0.2.7', RuntimeError('no key'))
        self.assertIn('主机密钥校验未通过', message)
        self.assertNotIn('Traceback', message)

    def test_no_host_key_helper_can_touch_the_credential(self):
        # 凭据只能进 connect；观测/入库/报错这三条路拿不到它，就不会被写进日志或信任库。
        helpers = (release.host_key_guidance, release.pin_host_key, release.fetch_host_key,
                   release.known_hosts_path, release.apply_host_keys)
        for helper in helpers:
            names = set(inspect.signature(helper).parameters) | set(helper.__code__.co_varnames)
            self.assertTrue(names.isdisjoint({'password', 'passphrase'}), helper.__name__)


class ReleaseConnectSourceTests(unittest.TestCase):
    def test_connect_happens_only_after_the_policy_is_applied(self):
        source = (ROOT / 'release.py').read_text(encoding='utf-8')
        self.assertLess(source.index('apply_host_keys(client)'), source.index('client.connect('),
                        'connect 排在策略之前，第一次连接就没有校验')
        self.assertIn('raise SystemExit(host_key_guidance(', source)

    def test_only_host_key_failures_get_the_guidance(self):
        # 密码错、认证失败不能伪装成「密钥没核实」，否则人会照着提示去放宽信任库。
        source = (ROOT / 'release.py').read_text(encoding='utf-8')
        branch = source[source.index('except paramiko.SSHException as error:'):]
        self.assertIn("if 'not found in known_hosts' not in str(error):", branch)
        self.assertIn('\n            raise\n', branch[:400],
                      '非密钥类 SSHException 被吞掉并给出了误导性指引')

    def test_host_key_modes_run_before_any_authentication(self):
        source = (ROOT / 'release.py').read_text(encoding='utf-8')
        for marker in ('args.show_host_key', 'args.trust_host_key'):
            self.assertLess(source.index(marker), source.index("getpass.getpass('SSH password: ')"),
                            '%s 之前就要口令：观测密钥也会把凭据发出去' % marker)

    def test_trust_mode_requires_the_fingerprint(self):
        source = (ROOT / 'release.py').read_text(encoding='utf-8')
        self.assertIn('--expect-fingerprint', source)
        self.assertLess(source.index('args.expect_fingerprint'),
                        source.index('pin_host_key(args.host'),
                        '没带指纹就调用入库，等于把 TOFU 又请了回来')


if __name__ == '__main__':
    unittest.main()
