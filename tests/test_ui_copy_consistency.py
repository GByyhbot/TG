# -*- coding: utf-8 -*-
"""文案与取值口径一致性护栏（批次 3 · M29/M30/M4/L13）。

三类历史问题：
1. 术语与事实矛盾——垃圾图删除按钮写「删除选中 / 此操作不可恢复」，而实际
   行为是移入回收站、7 天可恢复（同页另一处已经这么写），用户会因此不敢
   执行本可安全回退的整理；「接口秘钥」为非规范写法。
2. 推理设备两处口径——概览卡走 `/api/status.inference_backend` 映射，AI 页
   硬编码「Chinese-CLIP · CPU」，核显 OpenVINO 上线后两页互相矛盾。
3. 概览「推理设备」卡主值 `white-space:nowrap + ellipsis`，「核显 GPU（OpenVINO）」
   被截成「核显 GPU（O…」；手机档顶栏版本徽章挤压导航。
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADMIN_PY = ROOT / 'app' / 'admin.py'
ADMIN_CSS = ROOT / 'app' / 'static' / 'admin.css'
UI_CSS = ROOT / 'app' / 'static' / 'ui.css'
ADMIN_JUNK_JS = ROOT / 'app' / 'static' / 'admin-junk.js'

# 参与术语扫描的页面/接口源（含后端返回给用户的文案）
COPY_SOURCES = [
    *sorted(p for p in (ROOT / 'app' / 'views').glob('*.py') if p.name != '__init__.py'),
    ROOT / 'app' / 'admin.py',
    ROOT / 'app' / 'admin_web.py',
    ROOT / 'app' / 'gallery_html.py',
    ROOT / 'app' / 'index_html.py',
    ROOT / 'app' / 'login_html.py',
    ROOT / 'app' / 'static' / 'similar.html',
    ROOT / 'app' / 'static' / 'trash.html',
    # M11：三页的内联脚本外移成静态文件，面向用户的动态文案也跟着搬，扫描口径必须覆盖。
    ROOT / 'app' / 'static' / 'admin.js',
    ROOT / 'app' / 'static' / 'admin-stats.js',
    ROOT / 'app' / 'static' / 'admin-junk.js',
    ROOT / 'app' / 'static' / 'admin-ai.js',
]


def _media_blocks(css):
    """按大括号配对切出 @media 块，返回 (条件, 块体) 列表（注释里的花括号不参与）。"""
    blocks = []
    for m in re.finditer(r'@media\s*([^{]+)\{', css):
        cond = m.group(1).strip().replace(' ', '')
        depth, i = 1, m.end()
        while i < len(css) and depth:
            if css[i] == '/*':
                i = css.find('*/', i) + 1
            elif css[i] == '{':
                depth += 1
            elif css[i] == '}':
                depth -= 1
            i += 1
        blocks.append((cond, css[m.end():i - 1]))
    return blocks


class CopyConsistencyTests(unittest.TestCase):
    def test_terminology_is_key_not_loose_variant(self):
        """「秘钥」→「密钥」：面向用户的文案与后端校验报错同一用词。"""
        hits = [f'{p.relative_to(ROOT)}:{text[:m.start()].count(chr(10)) + 1}'
                for p in COPY_SOURCES
                for text in [p.read_text(encoding='utf-8-sig')]
                for m in re.finditer('秘钥', text)]
        self.assertEqual(hits, [])

    def test_junk_delete_wording_matches_actual_behavior(self):
        # M11 之后「移入回收站（N）」的拼接在 admin-junk.js，按钮初值仍在 admin.py：
        # 两段合起来才是这套文案的完整口径。
        text = chr(10).join(p.read_text(encoding='utf-8') for p in [ADMIN_PY, *sorted(p for p in (ROOT / 'app' / 'views').glob('*.py') if p.name != '__init__.py')]) + ADMIN_JUNK_JS.read_text(encoding='utf-8')
        self.assertIn('移入回收站（0）', text)
        self.assertIn("'移入回收站（' + n + '）'", text)
        self.assertIn('将勾选的图片移入回收站，7 天内可在回收站恢复。确定继续？', text)
        self.assertIn('勾选后可移入回收站（7 天内可恢复）', text)
        self.assertNotIn('此操作不可恢复', text)
        self.assertNotIn('删除选中（', text)

    def test_inference_backend_label_has_one_mapping(self):
        """M30：概览与 AI 页共用 backend_text()，页面里不再出现硬编码设备名。"""
        text = chr(10).join(p.read_text(encoding='utf-8') for p in [ADMIN_PY, *sorted(p for p in (ROOT / 'app' / 'views').glob('*.py') if p.name != '__init__.py')])
        self.assertEqual(text.count('BACKEND_TEXT_MAP = {'), 1)
        self.assertGreaterEqual(len(re.findall(r'(?<!def )backend_text\(', text)), 2)
        self.assertNotIn('Chinese-CLIP · CPU', text)

    def test_ai_page_renders_backend_from_status(self):
        from app.admin import render_ai_classify_page
        gpu = render_ai_classify_page('csrf', {}, inference_backend='ov-gpu')
        self.assertIn('Chinese-CLIP · 核显 GPU（OpenVINO）', gpu)
        cpu = render_ai_classify_page('csrf', {}, inference_backend='ort-cpu')
        self.assertIn('Chinese-CLIP · CPU（onnxruntime）', cpu)
        none = render_ai_classify_page('csrf', {})
        self.assertIn('Chinese-CLIP · 尚未加载模型', none)

    def test_dashboard_card_value_can_wrap_two_lines(self):
        """M4：卡片主值改两行截断，长设备名不再被省略号吃掉。"""
        rule = re.search(r'\.cards strong\s*\{([^}]*)\}',
                         ADMIN_CSS.read_text(encoding='utf-8')).group(1)
        self.assertIn('line-clamp', rule)
        self.assertNotIn('nowrap', rule)

    def test_version_badge_hidden_on_mobile(self):
        css = UI_CSS.read_text(encoding='utf-8')
        # 同一档断点在文件里可以出现多次（顶栏块、组件块各写各的），
        # 早先用 dict 收条件会把先写的那块悄悄盖掉。
        bodies = {}
        for cond, body in _media_blocks(css):
            bodies[cond] = bodies.get(cond, '') + body
        body = bodies.get('(max-width:760px)')
        self.assertIsNotNone(body, 'ui.css 手机端顶栏块缺失')
        self.assertIn('.ui-topbar-tools .ui-badge', body)
        self.assertRegex(body, r'\.ui-topbar-tools \.ui-badge\s*\{\s*display:\s*none')


if __name__ == '__main__':
    unittest.main()
