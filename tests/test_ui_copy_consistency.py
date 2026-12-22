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
ADMIN_CSS = ROOT / "frontend" / "src" / "styles" / "admin.css"
UI_CSS = ROOT / "frontend" / "src" / "styles" / "ui.css"
FRONTEND_SRC = ROOT / 'frontend' / 'src'
FORMAT_TS = FRONTEND_SRC / 'admin' / 'format.ts'
JUNK_PAGE = FRONTEND_SRC / 'pages' / 'admin' / 'JunkPage.vue'
AI_PAGE = FRONTEND_SRC / 'pages' / 'admin' / 'AiClassifyPage.vue'
DASHBOARD_PAGE = FRONTEND_SRC / 'pages' / 'admin' / 'DashboardPage.vue'

# 参与术语扫描的页面/接口源（含后端返回给用户的文案）。
# 批次 2：控制台 Vue 化后，旧 views/login_html/static 脚本全部下线，扫描口径改到
# 后端仍输出用户文案的模块 + 全部前端源码（.ts / .vue）。
COPY_SOURCES = [
    ROOT / 'app' / 'admin.py',
    ROOT / 'app' / 'admin_web.py',
    ROOT / 'app' / 'webapi.py',
    ROOT / 'app' / 'admin_json.py',
    ROOT / 'frontend' / 'portal.html',
    ROOT / 'frontend' / 'gallery.html',
    ROOT / 'frontend' / 'admin.html',
    ROOT / 'frontend' / 'tg-login.html',
    *sorted(p for p in FRONTEND_SRC.rglob('*')
            if p.suffix in ('.ts', '.vue')),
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
        # 批次 2：文案在 JunkPage.vue 模板里，插值写的是 {{ selectedCount }}。
        text = JUNK_PAGE.read_text(encoding='utf-8')
        self.assertIn('移入回收站（{{ selectedCount }}）', text)
        self.assertIn('将勾选的图片移入回收站，7 天内可在回收站恢复。确定继续？', text)
        self.assertIn('勾选后可移入回收站（7 天内可恢复）', text)
        self.assertNotIn('此操作不可恢复', text)
        self.assertNotIn('删除选中（', text)

    def test_inference_backend_label_has_one_mapping(self):
        """M30：概览与 AI 页共用 backendText()，页面里不再出现硬编码设备名。"""
        text = chr(10).join(p.read_text(encoding='utf-8') for p in COPY_SOURCES)
        self.assertIn('BACKEND_TEXT_MAP', FORMAT_TS.read_text(encoding='utf-8'))
        self.assertEqual(text.count('export const BACKEND_TEXT_MAP'), 1)
        self.assertGreaterEqual(
            len(re.findall(r'backendText\(', AI_PAGE.read_text(encoding='utf-8') + DASHBOARD_PAGE.read_text(encoding='utf-8'))), 2)
        self.assertNotIn('Chinese-CLIP · CPU', text)

    def test_ai_page_renders_backend_from_status(self):
        """映射表在 frontend/src/admin/format.ts；AI 页用 `Chinese-CLIP · {{ backendText(...) }}` 渲染。"""
        fmt = FORMAT_TS.read_text(encoding='utf-8')
        self.assertIn("'ov-gpu': '核显 GPU（OpenVINO）'", fmt)
        self.assertIn("'ort-cpu': 'CPU（onnxruntime）'", fmt)
        self.assertIn('尚未加载模型', fmt)
        page = AI_PAGE.read_text(encoding='utf-8')
        self.assertIn('Chinese-CLIP · {{ backendText(', page)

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
