# -*- coding: utf-8 -*-
"""批次 5 L 组D：注释口径与接口密钥传递（L-13 / L-14 / L-19 / L-29）。

- L-13 注释里的容器内存额度停在 512/640 MiB，容量评估（M-18 的 OOM 推算）照着作废数字算。
- L-14 读取密钥可以走查询串，会进访问日志与浏览器历史；收口的前提是先钉住现状清单。
- L-19 源码里残留乱码注释/文档串（编码事故），登录代理默认值还硬编码某台内网机器。
- L-29 `index.json` 没有任何读取方，却每 30 分钟做一次全库 GROUP BY 并写盘。
"""
import ast
import io
import re
import tokenize
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import yaml

from app import common
from app import webapi
from app.indexer import LibraryIndexer

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / 'app'
BYTES = {'mib': 1024 ** 2, 'mb': 1024 ** 2, 'm': 1024 ** 2,
         'gib': 1024 ** 3, 'gb': 1024 ** 3, 'g': 1024 ** 3}
# 只认「把某个数字当成容器额度来陈述」的写法（数字紧邻 容器/额度/上限/mem_limit），
# 峰值、页缓存这类实测数字本来就不该等于额度，误报会让人把注释改成废话。
BUDGET_ADJ_RE = re.compile(
    r'(\d+(?:\.\d+)?)\s*(mib|mb|gib|gb|g|m)(?:的)?\s*(?:容器|额度|上限|限额|预算)'
    r'|(?:容器|额度|上限|mem_limit)\D{0,6}(\d+(?:\.\d+)?)\s*(mib|gb|gib|mb|g|m)',
    re.IGNORECASE)
HISTORY_MARKERS = ('历史', '旧', '当年', '当时', '迁移前', '曾')
PRIVATE_NET_RE = re.compile(r'\b(?:192\.168\.|10\.0\.0\.|172\.(?:1[6-9]|2\d|3[01])\.)')


def _read(path):
    # 读原始字节再解码：既避开 Windows 的换行/编码猜测，也不留未关闭的文件句柄。
    return Path(path).read_bytes().decode('utf-8')


def _py_files():
    return sorted(APP_DIR.glob('*.py'))


def _compose_budget():
    m = re.search(r'^\s*mem_limit:\s*(\d+)\s*([mg])\s*$',
                  _read(ROOT / 'docker-compose.yml'), re.MULTILINE)
    assert m, 'docker-compose.yml 里读不到 mem_limit，L-13 的口径没有来源'
    return int(m.group(1)) * BYTES[m.group(2).lower()]


def _prose_blocks(source):
    """注释与多行字符串（文档串），按起始行号取出——口径只存在于说明文字里。"""
    blocks = []
    readline = io.StringIO(source).readline
    for tok in tokenize.generate_tokens(readline):
        if tok.type == tokenize.COMMENT:
            blocks.append((tok.start[0], tok.string))
        elif tok.type == tokenize.STRING and '\n' in tok.string:
            blocks.append((tok.start[0], tok.string))
    return blocks


def _budgets_stated(text):
    """取「数字被当成容器额度陈述」的所有写法，返回字节数。"""
    out = []
    for left, left_unit, right, right_unit in BUDGET_ADJ_RE.findall(text):
        # findall 给 4 元组：两个分支各填一半，凑齐 (数值, 单位) 才算一次额度陈述。
        for value, suffix in ((left, left_unit), (right, right_unit)):
            if value and suffix:
                out.append(float(value) * BYTES[suffix.lower()])
    return out


def _offending_budget_lines(source, budget):
    hits = []
    for start, text in _prose_blocks(source):
        if any(marker in text for marker in HISTORY_MARKERS):
            continue
        for offset, line in enumerate(text.splitlines()):
            if any(value != budget for value in _budgets_stated(line)):
                hits.append((start + offset, line.strip()))
    return hits


class ContainerBudgetCommentTests(unittest.TestCase):
    """L-13：注释里的内存额度必须有单一出处，历史数字必须标明是历史。"""

    def test_no_stale_present_tense_budget(self):
        budget = _compose_budget()
        offenders = []
        for path in _py_files():
            for lineno, text in _offending_budget_lines(_read(path), budget):
                offenders.append('%s:%d %s' % (path.name, lineno, text))
        self.assertEqual(offenders, [],
                         'L-13：注释里的容器内存额度与 compose mem_limit 不一致，也没标明是历史值')

    def test_operational_doc_states_the_current_budget(self):
        doc = _read(ROOT / 'docs' / 'OPERATIONS.md')
        self.assertIn(_compose_budget(), _budgets_stated(doc),
                      'L-13：运维文档没按同一口径记录当前 mem_limit，注释就没有可核对的出处')
        self.assertIn('L-13', doc, 'L-13：口径规则没写进文档，下一个人仍会照旧数字做容量评估')

    def test_budget_ratchet_is_not_vacuous(self):
        # 反向对照：把当前额度写成别的数字必须被判出来，否则上面两条在任何注释下都恒真。
        budget = _compose_budget()
        stale = int(budget / 1024 ** 2) + 1
        self.assertEqual(_offending_budget_lines(
            'x = 1  # GC 调优（%dMiB 容器）' % stale, budget),
            [(1, '# GC 调优（%dMiB 容器）' % stale)], '改成别的数字仍应被判出来')
        self.assertEqual(_offending_budget_lines(
            'x = 1  # 旧 %dMiB 额度下的历史实测' % stale, budget), [],
            '标明历史的历史数字不该被误报')
        self.assertEqual(_offending_budget_lines(
            'x = 1  # %dGiB 容器内峰值内存' % (budget // 1024 ** 3), budget), [],
            '同一额度的不同写法（1g / 1GiB）必须等价，否则注释只能改成废话')
        self.assertEqual(_budgets_stated('x = 1  # 8MiB 页缓存，与容器无关'), [])


class ApiKeyTransportTests(unittest.TestCase):
    """L-14：查询串密钥只留给既有外链与 `<img src>`，新接口改用请求头。"""

    PINNED = {
        '/api/tags': 'key',
        '/api/categories': 'api_key',
        '/api/stats/analytics': 'key',
        '/api/image': 'key',
        '/api/random': 'api_key',
        '/api/gallery': 'key',
        '/api/gallery/groups': 'key',
        '/api/gallery/meta': 'key',
    }

    def _query_key_endpoints(self):
        tree = ast.parse(_read(APP_DIR / 'webapi.py'))
        found = {}
        for fn in tree.body:
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            path = None
            for dec in fn.decorator_list:
                if isinstance(dec, ast.Call) and ast.unparse(dec.func).startswith('web_app.'):
                    if dec.args and isinstance(dec.args[0], ast.Constant):
                        path = dec.args[0].value
            if path is None:
                continue
            args, defaults = fn.args.args, fn.args.defaults
            offset = len(args) - len(defaults)
            for index, arg in enumerate(args):
                if arg.arg not in ('key', 'api_key') or index < offset:
                    continue
                default = defaults[index - offset]
                if isinstance(default, ast.Call) and ast.unparse(default.func) == 'Query':
                    found[path] = arg.arg
        return found

    def test_only_pinned_endpoints_accept_a_query_key(self):
        actual = self._query_key_endpoints()
        self.assertGreaterEqual(len(actual), 1, '枚举失效，清单测试不能空转')
        self.assertEqual(actual, self.PINNED,
                         'L-14：查询串密钥接口清单变了——新增接口应改用 X-API-Key 头')

    def test_header_is_checked_before_the_query_string(self):
        tree = ast.parse(_read(APP_DIR / 'webapi.py'))
        for name, fallback in (('_check_auth', 'or key'),
                               ('protect_media', "query_params.get('key'")):
            node = next((n for n in ast.walk(tree)
                         if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                         and n.name == name), None)
            self.assertIsNotNone(node, '找不到 %s' % name)
            src = ast.unparse(node)
            head = src.find('X-API-Key')
            self.assertGreater(head, -1, '%s 不再读 X-API-Key' % name)
            self.assertLess(head, src.find(fallback),
                            'L-14：%s 仍把查询串 key 排在请求头之前' % name)

    def test_documented_policy_exists(self):
        doc = _read(ROOT / 'docs' / 'OPERATIONS.md')
        self.assertIn('X-API-Key', doc, 'L-14：文档未标注首选请求头')
        self.assertIn('访问日志', doc, 'L-14：文档未说明查询串密钥的留痕风险')

    def test_header_and_query_key_both_still_verify(self):
        class Req:
            def __init__(self, headers):
                self.headers = headers
                self.cookies = {}

        with mock.patch.object(webapi, '_public_api_key', return_value='reader'):
            webapi._check_auth('', Req({'X-API-Key': 'reader'}))
            webapi._check_auth('reader', Req({}))
            webapi._check_auth('wrong', Req({'X-API-Key': 'reader'}))
            with self.assertRaises(webapi.HTTPException):
                webapi._check_auth('wrong', Req({}))
            with self.assertRaises(webapi.HTTPException):
                webapi._check_auth('', Req({}))


class MojibakeAndProxyDefaultTests(unittest.TestCase):
    """L-19：乱码注释清零，登录代理默认值不再硬编码内网机器。"""

    def _text_files(self):
        paths = _py_files() + [ROOT / 'config.example.yaml', ROOT / 'docker-compose.yml']
        paths += sorted((ROOT / 'docs').glob('*.md'))
        return [p for p in paths if p.exists()]

    def test_no_mojibake_runs_left(self):
        offenders = [str(p.relative_to(ROOT)) for p in self._text_files()
                     if '???' in _read(p)]
        self.assertEqual(offenders, [], 'L-19：仍有连续问号的乱码文本')

    def test_no_private_network_default_in_code(self):
        offenders = ['%s:%d' % (p.name, lineno) for p in _py_files()
                     for lineno, line in enumerate(_read(p).splitlines(), 1)
                     if PRIVATE_NET_RE.search(line)]
        self.assertEqual(offenders, [], 'L-19：代码里又写死了内网地址')

    def test_login_proxy_falls_back_to_direct(self):
        with mock.patch.object(common, 'get_proxy', return_value=None), \
             mock.patch.object(common, 'load_config', return_value={}), \
             mock.patch.object(webapi, 'TG_LOGIN_PROXY', ''), \
             self.assertLogs('webapi', level='WARNING') as logs:
            self.assertIsNone(webapi._login_proxy(), '两处都没配时应返回「不走代理」')
        self.assertTrue(any('未配置登录代理' in line for line in logs.output),
                        'L-19：直连是行为变更，必须提示而不是静默换语义')

    def test_configured_proxy_still_wins(self):
        with mock.patch.object(common, 'get_proxy', return_value=('socks5', 'h', 1)), \
             mock.patch.object(common, 'load_config', return_value={}), \
             mock.patch.object(webapi, 'TG_LOGIN_PROXY', 'socks5://proxy.invalid:2'):
            self.assertEqual(webapi._login_proxy(), ('socks5', 'h', 1))

    def test_env_proxy_is_used_when_config_is_silent(self):
        with mock.patch.object(common, 'get_proxy', return_value=None), \
             mock.patch.object(common, 'load_config', return_value={}), \
             mock.patch.object(webapi, 'TG_LOGIN_PROXY', 'socks5://proxy.invalid:7890'):
            self.assertEqual(webapi._login_proxy(), ('socks5', 'proxy.invalid', 7890))

    def test_example_config_no_longer_shows_a_lan_proxy(self):
        text = _read(ROOT / 'config.example.yaml')
        self.assertFalse(PRIVATE_NET_RE.search(text),
                         'L-19：模板里的示例代理仍指向某台内网机器')


class IndexTaskRemovedTests(unittest.TestCase):
    """L-29：index.json 无消费者，每半小时的全库 GROUP BY 一并删掉。"""

    def test_task_and_writer_are_gone(self):
        tree = ast.parse(_read(APP_DIR / 'main.py'))
        self.assertIsNone(next((n for n in ast.walk(tree)
                                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                                and n.name == 'index_task'), None), 'L-29：index_task 仍在')
        for path in _py_files():
            text = _read(path)
            self.assertNotIn('save_from_database', text,
                             'L-29：%s 仍在写 index.json' % path.name)
            self.assertNotIn('index.json', text, 'L-29：%s 仍引用 index.json' % path.name)
        self.assertFalse(hasattr(LibraryIndexer, 'save_from_database'))
        self.assertFalse(hasattr(LibraryIndexer, 'index_file'))

    def test_indexer_is_not_registered_as_resident(self):
        tree = ast.parse(_read(APP_DIR / 'main.py'))
        fn = next(n for n in tree.body
                  if isinstance(n, ast.AsyncFunctionDef) and n.name == 'main')
        names = [dec.args[1].value for dec in ast.walk(fn)
                 if isinstance(dec, ast.Call) and ast.unparse(dec.func) == 'spawn_resident'
                 and len(dec.args) > 1 and isinstance(dec.args[1], ast.Constant)]
        self.assertGreaterEqual(len(names), 5, '登记表枚举失效，本测试不能空转')
        self.assertNotIn('indexer', names, 'L-29：退出清单里还留着索引任务')
        self.assertEqual(len(names), len(set(names)), '常驻任务重名，取消时互相覆盖')

    def test_scan_filesystem_still_reports_the_library(self):
        # 反向对照：删 writer 不能把仍在用的文件系统统计一起删掉。
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'cat').mkdir()
            (root / 'cat' / 'a.jpg').write_bytes(b'x' * 40)
            (root / 'cat' / 'notes.txt').write_bytes(b'ignore')
            data = LibraryIndexer(root).scan_filesystem()
        self.assertEqual(data['categories']['cat']['count'], 1)
        self.assertEqual(data['total']['size'], 40)

    def test_deprecated_index_section_is_no_longer_validated(self):
        # 旧表里 ('index', 'interval', 60, 604800) 会把 5 判成非法；删掉后不该再管它。
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.yaml'
            path.write_text(yaml.safe_dump({'index': {'interval': 5}}), encoding='utf-8')
            with mock.patch.object(common, 'CONFIG_PATH', path):
                cfg = common.load_config()
        self.assertEqual(cfg.get('index'), {'interval': 5},
                         '遗留字段被改写，用户配置不该被动过')
        self.assertNotIn('index', _validated_sections(),
                         'L-29：index 段仍在 load_config 的已知清单里')

    def test_example_config_drops_the_dead_section(self):
        text = _read(ROOT / 'config.example.yaml')
        self.assertNotIn('interval: 1800', text,
                         'L-29：模板仍教用户配置没人读的 index.interval')


def _validated_sections():
    """取 load_config 里「必须是映射」的段落清单——口径只应有一份。"""
    block = _read(APP_DIR / 'common.py').split('for section in (', 1)[1].split(')\n    :', 1)[0]
    return re.findall(r"'([a-z_]+)'", block)


if __name__ == '__main__':
    unittest.main()
