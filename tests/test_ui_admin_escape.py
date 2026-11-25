# -*- coding: utf-8 -*-
"""批次 4 · M34 未转义插值的护栏测试。

frontend.md M34 数出 `admin.py` 里五处「配置/数据库来源的值直接写进模板」的插值
（`value="{pub_key}"`、`value="{model_path}"`、`<b>{label}</b>`、`recommendation_text`、
`aria-label="标签 …"`）。它们与同文件几十处 `_html.escape(..., quote=True)` 并存，属遗漏：
值里一个 `"` 就能闭合属性、一个 `<` 就能造出新标签。

本模块两层：
1. **行为对拍**——把带 `"` `'` `<` `>` 的载荷喂进每个渲染入口，用真解析器确认
   载荷只作为**数据**存在（属性值/文本能还原成原文），且没有多出带 `onerror` 的元素；
2. **静态棘轮**——扫源码，属性位置里「直接 `.get()` / `str()` 且没走转义」的插值必须为 0。

刻意不覆盖：`render_shell` 的 `body` / `admin_js` / `extra_scripts` 是**已渲染的 HTML 片段**，
按设计原样注入，不属于本护栏（它们各自的转义在生成处）。
"""
import html
import json
import os
import re
import sys
import unittest
from html.parser import HTMLParser

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADMIN_PY = os.path.join(ROOT, "app", "admin.py")

from app.admin import (  # noqa: E402
    _category_row_html,
    _js_attr,
    _render_api_panel,
    _render_dashboard,
    _tag_rule_fields,
    render_ai_classify_page,
    render_ai_validation_section,
    render_export_page,
    render_field_error,
    render_junk_page,
    render_notice,
)

CSRF = "t0ken"
# 一个载荷同时试属性闭合（"）、JS 单引号串（'）、标签注入（<>）
PAYLOAD = '"><img src=x onerror=alert(1)>'
NICE = html.escape(PAYLOAD, quote=True)


class _Collector(HTMLParser):
    """把渲染结果读回来：元素 + 属性（HTML 实体已解码）+ 文本。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.attrs = []      # [(tag, {name: value})]
        self.text = []

    def handle_starttag(self, tag, pairs):
        self.attrs.append((tag, dict(pairs)))

    def handle_data(self, data):
        self.text.append(data)


def parse(markup):
    col = _Collector()
    col.feed(markup)
    return col


class InjectionTests(unittest.TestCase):
    """载荷只能以数据形态存在，不得变成标签或事件属性。"""

    def assert_no_injected_element(self, markup, where):
        """载荷没转义时，解析器会凭空多出一个 `<img src=x onerror=alert(1)>` 元素。

        只认这两个「除注入外不会出现」的特征值，不 ban 内联事件本身——
        控制台合法用了 onclick / onsubmit / onerror，ban 掉只会逼人放宽断言。
        """
        for tag, attrs in parse(markup).attrs:
            self.assertNotEqual("x", attrs.get("src"),
                                f"{where}：出现注入元素 <{tag} {attrs}>")
            self.assertNotIn("alert(1)", set(attrs.values()),
                             f"{where}：出现注入事件 <{tag} {attrs}>")
        self.assertNotIn("<img src=x", markup, f"{where}：载荷原文进了标记")

    def assert_carried_as_data(self, markup, needle=NICE, *, attr=None):
        """转义后的值要能被解析器还原成原文——证明是真转义，不是把内容删掉了。"""
        col = parse(markup)
        if attr is not None:
            values = [v for _, a in col.attrs for k, v in a.items() if k == attr and v]
            self.assertTrue(any(html.unescape(needle) in (v or "") for v in values),
                            f"没有任何 {attr} 携带载荷：{[v for v in values][:3]}")
        else:
            self.assertIn(html.unescape(needle), "".join(col.text))

    # ── 逐入口 ──────────────────────────────────────────────

    def test_api_panel_key(self):
        out = _render_api_panel(CSRF, PAYLOAD, True)
        self.assert_no_injected_element(out, "API 面板")
        # 输入框 value + 四条 data-copy 示例都要走同一份转义值
        self.assertEqual(5, out.count(NICE), "pub_key 的转义点数量不对")
        self.assert_carried_as_data(out, attr="value")
        copies = [a["data-copy"] for _, a in parse(out).attrs if "data-copy" in a]
        self.assertEqual(4, len(copies))
        for value in copies:
            self.assertIn(PAYLOAD, value)

    def test_category_row(self):
        out = _category_row_html(index=1, name=PAYLOAD, category=PAYLOAD,
                                 sources=[PAYLOAD], rules={}, enabled=True)
        self.assert_no_injected_element(out, "分类行")
        self.assert_carried_as_data(out, attr="aria-label")     # 删除按钮
        self.assert_carried_as_data(out, attr="value")          # name / category 输入框
        self.assertIn(NICE, out)                                # <h3> 标题与 textarea 文本

    def test_tag_rule_form(self):
        out = _tag_rule_fields({"name": PAYLOAD, "category": PAYLOAD, "channel": PAYLOAD,
                                "tags": PAYLOAD, "date_from": PAYLOAD})
        self.assert_no_injected_element(out, "标签规则表单")
        self.assert_carried_as_data(out, attr="value")

    def test_export_page(self):
        out = render_export_page(CSRF, [{"category": PAYLOAD, "count": 2, "bytes": 2048}], 1)
        self.assert_no_injected_element(out, "导出页")
        self.assertIn(PAYLOAD, "".join(parse(out).text))

    def test_notice_and_field_error(self):
        for out in (render_notice(error=PAYLOAD), render_notice(message=PAYLOAD),
                    render_field_error("name-1", PAYLOAD)):
            self.assert_no_injected_element(out, "通知/字段错误")
            self.assertIn(PAYLOAD, "".join(parse(out).text))

    def test_dashboard(self):
        status = {
            "healthy": False,
            "uptime": PAYLOAD,
            "disk_free": PAYLOAD,
            "memory": PAYLOAD,
            "database_size": PAYLOAD,
            "total_size": PAYLOAD,
            "inference_backend": "ov-gpu",
            "inference_fallback_count": 3,
            "inference_last_fallback": PAYLOAD,
            "recent_errors": [{"time": PAYLOAD, "reason": PAYLOAD,
                               "channel_key": PAYLOAD, "message_id": "1"}],
            "recent_events": [{"time": PAYLOAD, "status": "error", "reason": PAYLOAD,
                               "channel_key": PAYLOAD, "message_id": "1"}],
            "channel_health": [{"channel": PAYLOAD, "status": "error",
                                "status_text": PAYLOAD}],
            "last_image": {"time": PAYLOAD, "channel": PAYLOAD, "path": PAYLOAD},
            "jobs": [{"label": PAYLOAD, "state": "running", "time": PAYLOAD,
                      "detail": PAYLOAD}],
        }
        out = _render_dashboard(status, CSRF, backups=[PAYLOAD])
        self.assert_no_injected_element(out, "运行概览")
        self.assert_carried_as_data(out, attr="title")          # 推理设备回退时间
        self.assertIn(NICE, out)                                # 备份 option 的 value

    def test_junk_page(self):
        items = [{"id": 7, "rel": PAYLOAD, "boxes": 2, "ratio": 0.31,
                  "texts": [PAYLOAD], "reason": "text_heavy",
                  "thumb": "/images/" + PAYLOAD, "status": "pending"}]
        out = render_junk_page(CSRF, scan_data={"items": items}, pending_items=items,
                               junk_log=[[PAYLOAD, PAYLOAD]], db_total=10)
        self.assert_no_injected_element(out, "垃圾图卡片")
        self.assert_carried_as_data(out, attr="alt")            # 缩略图 alt 是属性位

    def test_ai_validation_section(self):
        out = render_ai_validation_section(
            CSRF,
            validation={
                "label_stats": [{"label": PAYLOAD, "reviewed": 1, "total": 3}],
                "metrics": [{"label": PAYLOAD, "recommendation": "raise",
                             "recommendation_text": PAYLOAD, "support": 5}],
                "applicable_thresholds": 2,
            },
            validation_item={"file_path": PAYLOAD, "label": PAYLOAD, "image_id": 9,
                             "source": "boundary_candidate", "suggested": True},
            validation_label=PAYLOAD,
        )
        self.assert_no_injected_element(out, "AI 复核区")
        self.assert_carried_as_data(out, attr="value")

    def test_ai_classify_page(self):
        cfg = {
            "model": {"name": PAYLOAD, "model_path": PAYLOAD, "enabled": True,
                      "max_tags_per_image": 3,
                      "strict_thresholds": {PAYLOAD: 0.5}},
            "labels": [{"name": PAYLOAD, "prompt": PAYLOAD}],
        }
        out = render_ai_classify_page(CSRF, cfg)
        self.assert_no_injected_element(out, "AI 分类页")
        self.assert_carried_as_data(out, attr="value")
        # 标签名同时出现在 number 输入框与删除按钮的 value 上
        self.assertGreaterEqual(out.count(NICE), 3)

    def test_model_path_escapes_exactly_once(self):
        """M34 补转义时容易反向踩的坑：同一个值转义两次。

        `model_path` 曾在赋值处 `_html.escape` 一次、插值处再 `_html.escape` 一次，
        于是路径里的 `&` 在禁用输入框里显示成字面 `&amp;`。载荷特意含 `&`——
        只带 `"<>"` 的 PAYLOAD 测不出双转义（第二次转义没有可再转义的字符）。
        """
        raw = 'a&b<c>.onnx'
        out = render_ai_classify_page(CSRF, {"model": {"model_path": raw, "enabled": True},
                                             "labels": []})
        self.assertIn('value="a&amp;b&lt;c&gt;.onnx"', out, "模型路径的转义层数不对")
        self.assertNotIn("&amp;amp;", out, "出现二次转义")
        self.assert_no_injected_element(out, "模型路径")
        # 解析器已把属性值解码一次，所以这里必须等于原文（双转义会剩字面 `&amp;`）
        paths = [a["value"] for _, a in parse(out).attrs
                 if a.get("placeholder", "").startswith("/data/model/")]
        self.assertEqual([raw], paths, "模型路径输入框唯一性/还原失败")

    def test_ai_classify_page_with_metrics(self):
        cfg = {"model": {"name": "m", "enabled": True}, "labels": []}
        out = render_ai_classify_page(
            CSRF, cfg,
            validation={
                "label_stats": [{"label": PAYLOAD, "reviewed": 1, "total": 3}],
                "metrics": [{"label": PAYLOAD, "recommendation": "raise",
                             "recommendation_text": PAYLOAD, "support": 5,
                             "curves": [{"t": 0.1, "p": 0.5, "r": 0.4}]}],
                "applicable_thresholds": 1,
            },
        )
        self.assert_no_injected_element(out, "AI 指标表")
        self.assertIn(NICE, out)     # <b> 标签名 + aria-label


class ConfirmJsStringTests(unittest.TestCase):
    """onclick 里嵌文案要过两层：JS 字符串 + HTML 属性。"""

    def test_js_attr_roundtrips_to_the_same_string(self):
        for raw in ("高清", '含"双引号', "含'单引号", PAYLOAD, "换行\n与反斜杠\\"):
            encoded = _js_attr(raw)
            self.assertTrue(encoded.startswith("&quot;") and encoded.endswith("&quot;"),
                            f"属性层没转义：{encoded}")
            self.assertEqual(raw, json.loads(html.unescape(encoded)),
                             f"JS 层拿到的不是原文：{encoded}")

    def test_confirm_call_stays_one_attribute(self):
        markup = render_ai_classify_page(CSRF, {"model": {"enabled": False},
                                                "labels": [{"name": PAYLOAD}]})
        rows = [a for _, a in parse(markup).attrs
                if a.get("name") == "label" and a.get("value") == PAYLOAD]
        self.assertEqual(1, len(rows), "删除按钮的 value 应完整等于载荷")
        confirm = rows[0]["onclick"]
        self.assertIn("uiConfirmClick(event,", confirm)
        self.assertIn(PAYLOAD, confirm)   # 属性没被 `"` 提前截断，载荷仍在这一个属性值里

    def test_interpolated_confirm_text_only_via_js_attr(self):
        with open(ADMIN_PY, encoding="utf-8") as fh:
            src = fh.read()
        slots = set()
        for arg in re.findall(r'uiConfirmClick\(event,([^,"]*)', src):
            slots.update(re.findall(r"\{([^{}]*)\}", arg))
        self.assertTrue(slots, "一个确认文案插值都没取到，扫描已失效")
        self.assertIn("del_confirm", slots, "没扫到 AI 标签删除按钮的确认文案")
        for slot in sorted(slots):
            if re.match(r"^(?:len|int|round)\(", slot):
                continue          # 现算的数字：JS 串与 HTML 属性两层都不会被撑破
            self.assertRegex(slot, r"^[A-Za-z_]\w*$",
                             f"onclick 第一参数里不许直接内插表达式：{slot}")
            self.assertRegex(
                src, rf"{slot}\s*=\s*(?:_js_attr|int|len)\(",
                f"{slot} 必须整体走 _js_attr（文案）或 int/len（数字）")


class SourceRatchetTests(unittest.TestCase):
    """属性位置里裸取数据 = 红。"""

    ATTR_INTERP = re.compile(r'[\w-]+\s*=\s*"([^"<>]*\{[^{}]+\}[^"<>]*)"')
    SLOT = re.compile(r"\{([^{}]+)\}")
    SAFE = re.compile(r"escape|_quote|_js_attr|_rule_value|\bint\(|\blen\(|\bround\("
                      r"|bool\(|:0|VERSION|_rev\(")
    DATA = re.compile(r"\.get\(|\.strip\(|\bstr\(")

    def scan(self, text):
        hits = []
        for match in self.ATTR_INTERP.finditer(text):
            for slot in self.SLOT.findall(match.group(1)):
                if self.SAFE.search(slot) or not self.DATA.search(slot):
                    continue
                hits.append((text.count("\n", 0, match.start()) + 1, slot))
        return hits

    def test_admin_templates_have_no_bare_attr_interpolation(self):
        with open(ADMIN_PY, encoding="utf-8") as fh:
            src = fh.read()
        self.assertEqual([], self.scan(src), "属性里出现未转义的数据插值（M34）")

    def test_scanner_is_not_vacuous(self):
        bad = '<input value="{row.get(\'name\')}"><img alt="{str(x)}">'
        self.assertEqual(2, len(self.scan(bad)))
        self.assertEqual([], self.scan('<input value="{html.escape(v, quote=True)}">'
                                       '<td>{int(n)}</td>'))


if __name__ == "__main__":
    unittest.main()
