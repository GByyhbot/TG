# -*- coding: utf-8 -*-
"""O-04 / H-02 / H-03：构建上下文里不该出现凭据，也不该出现构建需要的文件被排除。

三份清单各自演化时最容易出的两种事故：

1. `.gitignore` 挡住了凭据，`.dockerignore` 没挡 → 本地 `docker build .` 把
   `.env`、`tgbot-token.txt`、真实 `config/` 一起发给 daemon（镜像层里没有，但已经
   离开工作目录，会留在构建上下文与缓存里）。
2. 反过来排错了头，把 Dockerfile 真正要 `COPY` 的目录排除掉 → 构建期才炸。

H-04 之后配置搬到 `config/` 目录，只写 `config.yaml` 的那条清单等于没排；
`vendor/` 则是**故意**只进 `.gitignore` 不进 `.dockerignore`（GPU deb 要 COPY）。
"""
import fnmatch
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]

# 两份清单都必须覆盖的凭据与运行数据（H-03 的"同一口径"就是这一张表）。
CREDENTIAL_ENTRIES = (
    '.env',
    '.env.admin',
    '.env.deploy',
    'config.yaml',
    'config',
    '.botproxy_auth_token.txt',
    'tgbot-token.txt',
    'data',
    'clip_model',
)


def list_entries(text):
    """把 ignore 清单读成条目（去注释与空行，保留 `!` 取反）。"""
    return [line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith('#')]


def covered(entries, target):
    """清单是否覆盖某个目标：同名条目，或以 `target/` 开头的目录通配（config/ → config/*）。"""
    for entry in entries:
        if entry.startswith('!'):
            continue
        stripped = entry.rstrip('/')
        if stripped == target or stripped == target + '/*':
            return True
        if stripped.startswith(target + '/'):
            return True
    return False


def docker_excluded(path, entries):
    """Docker 的口径：路径本身或其任一层目录被匹配即排除；后写的 `!` 取反生效。"""
    verdict = False
    parts = path.split('/')
    for entry in entries:
        negate = entry.startswith('!')
        pattern = (entry[1:] if negate else entry).rstrip('/')
        if not pattern:
            continue
        for depth in range(1, len(parts)):
            ancestor = '/'.join(parts[:depth])
            if fnmatch.fnmatchcase(ancestor, pattern) or fnmatch.fnmatchcase(path, pattern + '/*'):
                verdict = not negate
                break
        else:
            if fnmatch.fnmatchcase(path, pattern):
                verdict = not negate
    return verdict


def copy_sources(dockerfile_text):
    """Dockerfile 里 COPY/ADD 的源路径（去掉 --flags 与目标）。"""
    sources = []
    for line in dockerfile_text.splitlines():
        match = re.match(r'\s*(?:COPY|ADD)\s+(.*)$', line)
        if not match:
            continue
        args = [token for token in match.group(1).split() if not token.startswith('--')]
        if len(args) >= 2:
            sources.extend(args[:-1])
    return sources


class CredentialListTests(unittest.TestCase):
    def setUp(self):
        self.git = list_entries((ROOT / '.gitignore').read_text(encoding='utf-8'))
        self.docker = list_entries((ROOT / '.dockerignore').read_text(encoding='utf-8'))

    def test_every_credential_entry_is_in_both_lists(self):
        gaps = ['%s 缺于 .dockerignore' % target for target in CREDENTIAL_ENTRIES
                if not covered(self.docker, target)]
        gaps += ['%s 缺于 .gitignore' % target for target in CREDENTIAL_ENTRIES
                 if not covered(self.git, target)]
        self.assertEqual([], gaps, '凭据只要有一份清单漏了，另一种传播途径就还是敞开的')

    def test_config_directory_is_excluded_not_just_the_old_file(self):
        self.assertTrue(covered(self.docker, 'config'),
                        'H-04 之后真实配置在 config/ 目录，只排 config.yaml 挡不住它进构建上下文')

    def test_the_lists_really_differ_when_one_side_drops_an_entry(self):
        # 反证：少一条就会被点名，而不是"两边都空所以通过"。
        trimmed = [entry for entry in self.docker if entry != 'tgbot-token.txt']
        self.assertIn('tgbot-token.txt', CREDENTIAL_ENTRIES)
        self.assertFalse(covered(trimmed, 'tgbot-token.txt'))

    def test_legacy_token_no_longer_sits_at_the_repo_root(self):
        self.assertFalse((ROOT / '.botproxy_auth_token.txt').exists(),
                         '根目录的零引用凭据文件仍在（O-04/H-02 的归档位置是 data/legacy/）')


class BuildContextTests(unittest.TestCase):
    def setUp(self):
        self.docker = list_entries((ROOT / '.dockerignore').read_text(encoding='utf-8'))
        self.sources = copy_sources((ROOT / 'Dockerfile').read_text(encoding='utf-8'))

    def test_dockerfile_sources_are_reachable_through_the_ignore_list(self):
        blocked = [source for source in self.sources
                   if docker_excluded(source.strip('/'), self.docker)]
        self.assertEqual([], blocked,
                         '.dockerignore 排掉了 Dockerfile 要 COPY 的东西，构建期才会发现')
        self.assertIn('app', [source.strip('/') for source in self.sources])

    def test_credentials_would_be_blocked_if_the_context_had_them(self):
        # 上一条只管"别排错"，这一条管"该排的真的排掉了"。
        for path in ('.env.deploy', 'config/config.yaml', 'tgbot-token.txt',
                     'data/sessions/tgcollector.session'):
            self.assertTrue(docker_excluded(path, self.docker), path)

    def test_matcher_flags_a_newly_excluded_build_directory(self):
        # 反证：把 app/ 加进清单，可达性检查必须变红。
        self.assertTrue(docker_excluded('app/main.py', self.docker + ['app/']))
        self.assertFalse(docker_excluded('app/main.py', self.docker))


class FrontendBuildContextTests(unittest.TestCase):
    """批次 0：frontend/ 的源码要进构建上下文（Dockerfile 的 fe 阶段），依赖与本地产物不进。

    反向的坑有两种：`frontend/` 被整目录排掉 → fe 阶段 COPY 不到源码，构建期才炸；
    以及宿主机 `node_modules` / 本地 `dist` 跟着进上下文 → 构建上下文暴涨，还会把
    宿主架构的二进制依赖塞进 `npm ci` 之后的层里。
    """

    def setUp(self):
        self.docker = list_entries((ROOT / '.dockerignore').read_text(encoding='utf-8'))
        self.git = list_entries((ROOT / '.gitignore').read_text(encoding='utf-8'))
        self.sources = [source.strip('/') for source in
                        copy_sources((ROOT / 'Dockerfile').read_text(encoding='utf-8'))]

    def test_fe_stage_copies_the_frontend_sources(self):
        for needed in ('frontend/package.json', 'frontend/package-lock.json', 'frontend'):
            self.assertIn(needed, self.sources, 'Dockerfile 的 fe 阶段不再 COPY %s' % needed)
            self.assertFalse(docker_excluded(needed, self.docker),
                             '%s 被 .dockerignore 排掉了，fe 阶段构建期才会发现' % needed)

    def test_node_modules_and_local_dist_stay_out(self):
        for target, sample in (('frontend/node_modules', 'frontend/node_modules/vue/package.json'),
                               ('frontend/dist', 'frontend/dist/portal.html')):
            self.assertTrue(docker_excluded(sample, self.docker),
                            '%s 仍会进构建上下文' % sample)
            self.assertTrue(covered(self.git, target), '%s 仍会被 git 带走' % target)

    def test_matcher_flags_a_frontend_source_that_gets_excluded(self):
        # 反证：把 frontend/ 整目录排掉，可达性检查必须变红。
        self.assertTrue(docker_excluded('frontend/src/portal-main.ts', self.docker + ['frontend/']))
        self.assertFalse(docker_excluded('frontend/src/portal-main.ts', self.docker))


class VendorAsymmetryTests(unittest.TestCase):
    def test_vendor_is_ignored_by_git_but_not_by_docker(self):
        docker = list_entries((ROOT / '.dockerignore').read_text(encoding='utf-8'))
        git = list_entries((ROOT / '.gitignore').read_text(encoding='utf-8'))
        self.assertTrue(covered(git, 'vendor'), 'GPU deb 不该进 git')
        self.assertFalse(docker_excluded('vendor/gpu/intel-gpu-driver.deb', docker),
                         '排除 vendor/ 会让 GPU 驱动层 COPY 不到文件')


if __name__ == '__main__':
    unittest.main()
