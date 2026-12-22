# -*- coding: utf-8 -*-
"""批次 7 · T-09：用例收集数下限（唯一来源，本地/镜像/CI 共用）。

`python -m unittest discover -s tests` 在**一个用例都没收集到**时输出 `Ran 0 tests`
并返回 0——门禁会把它当成全绿放行。所以这条检查必须有两份落点，而常量与判定只有本文件一份：

1. 作为套件里的用例（`CollectionFloorTests`）跑：覆盖本地全量与 `release.sh` 的候选镜像门禁。
2. 作为**独立进程**跑（`python tests/test_ci_collection_floor.py`，CI 的 collect 步骤）：
   一旦 discover 本身坏掉，第 1 条会随用例一起消失，只有套件之外的检查能报「收集为 0」。

下限取 950：2026-11-26 本地实测共收集 998 项（含本模块 2 项；跳过 5、通过 993），
同一份代码在容器内是 996 收集 / 跳过 1（本模块未上传时的口径）。留 48 项余量是给
「合并前删掉几个冗余用例」，它拦的是塌方式减少，不是质量线；删到接近时才需要下调。

批次 0/1（门户 / 图库 Vue 化）之后本地实测 1156 项：随页面一起下线的是
`tests/test_gallery_html.py`、`tests/test_gallery_masonry.py` 与三个 `.cjs`，
新增的是 `tests/test_frontend_dist.py`（产物 CSP 与路由）以及各守卫里指向 frontend/ 的断言。
下限不跟着调——余量变宽只说明这批没塌，不构成新的质量线。

批次 2（控制台 9 页 + 两登录页 Vue 化）之后本地实测 1142 项：脚本作用域/转义/骨架/
导航/弹窗等旧静态资产守卫迁移为 Vue 源码版本（38 个 `test_ui_*.py` 按新源重写断言），
新增 `tests/test_frontend_admin_api.py`（JSON API 认证/CSRF/双模 18 项）与前端 vitest 20 项
（vitest 不计入 Python 收集数）。下限 950 仍适用。
"""
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TESTS = REPO / 'tests'
MIN_COLLECTED = 950


def discover_tests(pattern='test*.py'):
    """与门禁同口径的收集：`-s tests` 的 top_level_dir 默认就是 start_dir。"""
    if str(REPO) not in sys.path:  # 独立进程运行时 app/ 还不在 sys.path 上
        sys.path.insert(0, str(REPO))
    loader = unittest.TestLoader()
    suite = loader.discover(str(TESTS), pattern=pattern, top_level_dir=str(TESTS))
    return suite.countTestCases(), list(loader.errors)


def collection_problems(count, loader_errors):
    """返回收集结果的硬问题清单；空列表才说明这一轮门禁有意义。"""
    problems = []
    if loader_errors:
        problems.append('discover 期间有 %d 个模块导入失败：%s'
                        % (len(loader_errors), loader_errors[0].strip().splitlines()[-1]))
    if count < MIN_COLLECTED:
        problems.append('共收集 %d 项，低于下限 %d：discover 静默空跑，或用例被批量删除'
                        % (count, MIN_COLLECTED))
    return problems


def check_collection():
    count, errors = discover_tests()
    print('[收集数] 共收集 %d 项 / 导入失败 %d / 下限 %d' % (count, len(errors), MIN_COLLECTED))
    return collection_problems(count, errors)


class CollectionFloorTests(unittest.TestCase):
    def test_current_collection_clears_the_floor(self):
        self.assertEqual([], check_collection())

    def test_floor_rejects_a_silent_empty_discovery(self):
        # 反证：pattern 匹配不到任何文件时 discover 不报错、只返回空套件——这正是
        # 「Ran 0 tests / OK」的形状。断言下限真能拦它，本文件就不是摆设。
        count, errors = discover_tests(pattern='test_zzz_nothing_matches_this.py')
        self.assertEqual(0, count, 'pattern 已经不再匹配任何文件，反证失效')
        self.assertEqual([], errors, 'discover 空跑时不会报错，所以下限才是唯一防线')
        self.assertTrue(collection_problems(count, errors),
                        '收集为 0 没被判红，门禁可以在没有任何用例时宣布通过')
        print('\n[变异核对] 收集 0 项被判红 OK')


if __name__ == '__main__':
    problems = check_collection()
    for line in problems:
        print('FAIL: %s' % line, file=sys.stderr)
    raise SystemExit(1 if problems else 0)
