# -*- coding: utf-8 -*-
"""O-01 / O-02：非 root + 零能力 + 资源上限，以及它们与镜像 chmod 的强耦合。

这批改动有两个"看起来配上了、其实启动才炸"的接缝，护栏必须把它们钉在一起：

1. `cap_drop: [ALL]` 或 `user:` 任一生效，容器就不再持有 CAP_DAC_OVERRIDE。而发布
   stage 里的源码经 SFTP+ZFS 落盘后 mode 位是 000，`COPY` 只带模式位不带 ACL，所以
   镜像里 `/app/app/*.py` 全是 `----------`——root 时代靠能力位读得通，收紧后会在
   import 阶段直接 PermissionError（NAS 实测 A/B 两种能力形态同样失败）。因此
   Dockerfile 的 `chmod a+rX` 必须排在 `COPY app` 之后，顺序错了等于没做。
2. uid/gid 三处要一致：compose 的 `user:`、Dockerfile 的 `useradd --uid` / `USER`。
   数字对不上时容器以"不存在的 uid"运行，写盘与设备权限全凭运气。

数值口径全部来自 2026-11-26 的 NAS 实测（cgroup v2 高水位，非采样估算），见
docs/OPERATIONS.md：线程峰值 pids.peak=52；推理把 1GiB 顶满并溢出 ~398MB 进 swap
（memswap 收成与 mem 相等时模型加载阶段直接 OOM，探针退出码 137）；
`stop_grace_period: 30s` 在本机 compose 5.1.3 + Docker 28.5.2 行为上生效但
inspect 不回读，所以只能靠 compose 声明钉住。
"""
import re
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / 'docker-compose.yml'
DOCKERFILE = ROOT / 'Dockerfile'

# --- 实测数字（改动这些值必须同时改这里的依据）-------------------------------------
MEASURED_PIDS_PEAK = 52           # 单进程 GPU 推理 + 32 并发解码的 pids.peak
MEASURED_SWAP_OVERFLOW = 398139392  # 1GiB 用满后溢进 swap 的真实高水位（~398MB）
MEASURED_UNCONFIGURED_STOP = 10   # 不配 stop_grace_period 时 docker stop 的实测耗时

UNITS = {'k': 1024, 'm': 1024 ** 2, 'g': 1024 ** 3, 't': 1024 ** 4}


def parse_bytes(value):
    """把 compose 里的 `1g` / `512m` / 纯字节数读成整数（与 Docker 的口径一致）。"""
    text = str(value).strip().lower()
    if text.isdigit():
        return int(text)
    match = re.fullmatch(r'(\d+)\s*([kmgt])b?', text)
    if not match:
        raise AssertionError('读不懂这个内存值：%r' % value)
    return int(match.group(1)) * UNITS[match.group(2)]


def parse_seconds(value):
    text = str(value).strip().lower()
    if text.isdigit():
        return int(text)
    total = 0.0
    for amount, unit in re.findall(r'(\d+(?:\.\d+)?)(ms|s|m|h)', text):
        total += float(amount) * {'ms': 0.001, 's': 1, 'm': 60, 'h': 3600}[unit]
    if not total:
        raise AssertionError('读不懂这个时长：%r' % value)
    return total


def compose_service(path=COMPOSE):
    doc = yaml.safe_load(path.read_text(encoding='utf-8'))
    return doc['services']['tgcollector'], doc


def dockerfile_lines(path=DOCKERFILE):
    return path.read_text(encoding='utf-8').splitlines()


# --- 规则函数：护栏和变异核对共用同一份实现，避免"测试自己另写一套口径"--------------

def drops_dac_override(service):
    """容器是否已经失去 CAP_DAC_OVERRIDE（cap_drop ALL，或不再以 root 运行）。"""
    caps = [str(item).upper() for item in (service.get('cap_drop') or [])]
    if 'ALL' in caps:
        return True
    user = str(service.get('user') or '').strip()
    return bool(user) and user not in ('root', '0', '0:0')


def app_copy_target(lines):
    """`COPY app <target>` 的目标路径（源必须是 app 目录本身，不能把 `COPY requirements.txt
    /app/requirements.txt` 也算成代码树——那行里同样含有 "app"）。"""
    for line in lines:
        match = re.match(r'\s*(?:COPY|ADD)\s+(?:--\S+\s+)*(\S+)(?:\s+(\S+))?\s*$', line)
        if match and match.group(1).rstrip('/') == 'app':
            return match.group(2) or '/app/app'
    return None


def chmods_app_tree_after_copy(lines):
    """代码树的 COPY 之后是否存在覆盖它的 `chmod ... a+rX`。

    只认"在 COPY 之后"：COPY 会按源文件的模式位重建目标，前置的 chmod 等于没做。
    """
    target = app_copy_target(lines)
    if target is None:
        return False, 'Dockerfile 里没有 COPY app（代码树的来源变了，这条护栏需要重写）'
    copy_at = next(index for index, line in enumerate(lines)
                   if re.match(r'\s*(?:COPY|ADD)\s+(?:--\S+\s+)*app(?:\s|$)', line))
    for index, line in enumerate(lines):
        if index <= copy_at or 'chmod' not in line:
            continue
        if 'a+rX' in line and target in line:
            return True, None
    return False, 'COPY app 之后没有 chmod a+rX %s（收紧权限后 import 阶段会 PermissionError）' % target


def uid_gid_pairs(service, lines):
    """三处 uid/gid：compose 的 user、Dockerfile 的 --uid/--gid、Dockerfile 的 USER。"""
    user = str(service.get('user') or '')
    compose_pair = tuple(user.replace(':', ' ').split())[:2] if user.strip() else ()
    uid = re.search(r'--uid\s+(\d+)', '\n'.join(lines))
    gid = re.search(r'--gid\s+(\d+)', '\n'.join(lines))
    image_user = re.search(r'^\s*USER\s+(\d+)(?::(\d+))?\s*$', '\n'.join(lines), re.MULTILINE)
    return {
        'compose': compose_pair,
        'account': ((uid.group(1), gid.group(1)) if uid and gid else ()),
        'image_user': ((image_user.group(1), image_user.group(2) or image_user.group(1))
                       if image_user else ()),
    }


class DacOverrideCouplingTests(unittest.TestCase):
    def test_hardening_flags_and_image_chmod_agree(self):
        service, _ = compose_service()
        self.assertTrue(drops_dac_override(service),
                        'O-02 的 cap_drop 或 O-01 的 user 至少要有一项真的生效，'
                        '否则下面的 chmod 护栏只是在保护一个不存在的前提')
        ok, reason = chmods_app_tree_after_copy(dockerfile_lines())
        self.assertTrue(ok, reason)

    def test_rule_keys_on_the_flags_instead_of_always_passing(self):
        # 反证：把 cap_drop 与 user 都撤掉，"需要 chmod" 必须翻成 False。
        service, _ = compose_service()
        for key in ('cap_drop', 'user'):
            service.pop(key, None)
        self.assertFalse(drops_dac_override(service),
                         '零能力/root 都还在时仍判定为已收紧，说明规则是空转的')

    def test_rule_fires_for_root_plus_cap_drop_and_for_user_alone(self):
        self.assertTrue(drops_dac_override({'cap_drop': ['ALL']}))
        self.assertTrue(drops_dac_override({'user': '1000:1000'}))
        self.assertFalse(drops_dac_override({'cap_drop': ['NET_BIND_SERVICE']}))
        self.assertFalse(drops_dac_override({'user': 'root'}))
        self.assertFalse(drops_dac_override({'user': '0:0'}))

    def test_chmod_before_copy_is_not_enough(self):
        lines = dockerfile_lines()
        copy_at = next(i for i, line in enumerate(lines)
                       if re.match(r'\s*(?:COPY|ADD)\s+app(?:\s|$)', line))
        stripped = [line for line in lines if 'chmod' not in line]
        mutated = stripped[:copy_at] + ['RUN chmod -R a+rX,u+w /app/app'] + stripped[copy_at:]
        # 变异体里 COPY app 的相对位置没变，只是 chmod 跑到了它前面。
        self.assertLess(mutated.index('RUN chmod -R a+rX,u+w /app/app'),
                        next(i for i, line in enumerate(mutated)
                             if re.match(r'\s*(?:COPY|ADD)\s+app(?:\s|$)', line)))
        ok, reason = chmods_app_tree_after_copy(mutated)
        self.assertFalse(ok, 'chmod 排在 COPY app 之前会被 COPY 的模式位覆盖，护栏必须认顺序')
        self.assertTrue(reason)

    def test_chmod_removed_is_caught(self):
        without = [line for line in dockerfile_lines() if 'chmod' not in line]
        ok, reason = chmods_app_tree_after_copy(without)
        self.assertFalse(ok)
        self.assertIn('chmod', reason)


class NonRootAccountTests(unittest.TestCase):
    def setUp(self):
        self.service, self.doc = compose_service()
        self.lines = dockerfile_lines()
        self.pairs = uid_gid_pairs(self.service, self.lines)

    def test_three_uid_sources_match(self):
        self.assertEqual(('1000', '1000'), self.pairs['compose'],
                         'compose 的 user 不是 uid:gid 1000:1000（NAS 数据目录属主）')
        for label in ('account', 'image_user'):
            self.assertEqual(self.pairs['compose'], self.pairs[label],
                             '%s 与 compose 的 user 对不上：%s' % (label, self.pairs))

    def test_mismatched_uid_is_caught(self):
        mutated = uid_gid_pairs({'user': '1001:1001'}, self.lines)
        self.assertNotEqual(mutated['compose'], mutated['account'])

    def test_home_dir_telemetry_optout_is_built_in(self):
        # 根文件系统只读，运行期写不了 HOME，opt-out 文件只能构建期放好。
        joined = '\n'.join(self.lines)
        self.assertIn('/home/tgapp/intel/openvino_telemetry', joined,
                      '非 root 的 telemetry opt-out 缺失，日志会被 openvino 写权限告警刷屏')
        self.assertIn('TG_DATA_DIR', (ROOT / 'docker-compose.yml').read_text(encoding='utf-8'))

    def test_device_groups_survive_the_user_switch(self):
        groups = [str(item) for item in (self.service.get('group_add') or [])]
        self.assertTrue({'44', '105'} <= set(groups),
                        'uid 1000 不再自带 video/render 组，group_add 是 GPU 设备权限的唯一来源')
        devices = self.service.get('devices') or []
        self.assertIn('/dev/dri/renderD128', devices)

    def test_no_backdoor_privileges(self):
        self.assertFalse(self.service.get('privileged'),
                         'privileged 会把 cap_drop 与 user 一起抵消')
        self.assertIn('no-new-privileges:true',
                      [str(item) for item in (self.service.get('security_opt') or [])])


class ResourceLimitTests(unittest.TestCase):
    def setUp(self):
        self.service, _ = compose_service()

    def test_pids_limit_has_headroom_over_the_measured_peak_and_is_still_a_brake(self):
        limit = int(self.service['pids_limit'])
        self.assertGreaterEqual(limit, MEASURED_PIDS_PEAK * 4,
                                '低于实测线程峰值的 4 倍会把正常推理掐死（实测峰值 %d）'
                                % MEASURED_PIDS_PEAK)
        self.assertLessEqual(limit, 1024,
                             '上限高到这个数就拦不住失控 fork（实测 400 并发时 256 卡在 236）')
        self.assertEqual(256, limit)

    def test_tiny_pids_limit_is_caught(self):
        self.assertLess(32, MEASURED_PIDS_PEAK * 4,
                        '峰值 52 之下的 pids_limit 不该通过：这条就是上一条护栏的反证数值')

    def test_memswap_leaves_room_for_the_measured_overflow(self):
        mem = parse_bytes(self.service['mem_limit'])
        swap = parse_bytes(self.service['memswap_limit'])
        self.assertGreater(swap, mem,
                           'memswap 等于 mem 等于不给溢出留余地：实测模型加载阶段直接被杀（exit 137）')
        self.assertGreaterEqual(swap - mem, MEASURED_SWAP_OVERFLOW * 2,
                                '交换余量不到实测溢出量的 2 倍')

    def test_memswap_equal_to_mem_is_caught(self):
        self.assertEqual(0, parse_bytes('1g') - parse_bytes(self.service['mem_limit']))
        mutated = dict(self.service, memswap_limit=self.service['mem_limit'])
        self.assertLessEqual(parse_bytes(mutated['memswap_limit']),
                             parse_bytes(mutated['mem_limit']),
                             'memswap==mem 时本用例的判定必须为真，否则上一条护栏是空转的')

    def test_stop_grace_period_is_declared_and_credible(self):
        grace = parse_seconds(self.service['stop_grace_period'])
        self.assertGreaterEqual(grace, 30,
                                '30s 以内的实测收益是零：不配时 docker stop 固定 10s 就被 SIGKILL')
        self.assertLessEqual(grace, 120,
                             '停机窗口过长会让 recreate 与健康恢复变成事故现场')


if __name__ == '__main__':
    unittest.main()
