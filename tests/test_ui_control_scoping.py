"""admin.css 控件规则作用域化护栏（frontend.md M18）。

改动前 admin.css 里有两类「页面级元素规则」，读者必须把好几层拼起来才知道最终样式：

- 按钮基线写了三遍：外壳层 `button{padding:10px 14px;font-weight:700;…}`、
  控件统一层 `button,.btn{min-height:40px;padding:0 15px;…}`、
  圆角层 `button,.btn{border-radius:…}`——同属性靠源码顺序取胜，改前面那份的人看不见它已失效。
- `.field,label{display:block;…;font-weight:700}` 与
  `input:not([type=checkbox]),textarea,select{display:block;width:100%;min-height:42px;…}`
  命中全站所有 label / 控件：`.search-box` 里的 `.sr-only`、统计页 `.days-picker`（都在 form 外）
  被迫吃这套块级加粗，而 `.check-label input`、`.api-key-row input`、`.days-picker select`
  又得逐条反向修补。

现在的契约（本文件钉死）：
1. 任何规则的选择器都不得以裸控件名开头——要么整段包在 `:where()`（重置层、按钮基线），
   要么挂在容器锚点上（`form` / `.ui-form` / 某个类）。
2. 按钮基线只有一条 `:where(button,.btn)`，值是三段合并后的最终值。
3. 控件规则锚到 `:where(form,.ui-form)`，且三个逗号段分开写——`input:not([type=checkbox])`
   是 0-1-1、`textarea`/`select` 是 0-0-1，合并成 `:is()` 会把后两者抬到 0-1-1，
   `.kw-text{min-height:132px}` 这类同权重后置规则就会被反向压住。
4. 模板里所有控件都在 `<form>` 或 `.ui-form` 容器内（渲染级检查，不是源码字符串检查）。

`test_css_scanner_is_not_vacuous` / `test_html_scanner_is_not_vacuous` 用注入违规的方式
证明两条判据真的会红。
"""

import re
import sys
import unittest

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from _css import iter_rules as css_iter_rules, rules_of as css_rules_of
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = {name: (ROOT / "app" / "static" / f"{name}.css").read_text(encoding="utf-8")
       for name in ("admin", "ui", "tokens")}

CONTROLS = ("label", "input", "textarea", "select", "button")
HTML_CONTROLS = {"label", "input", "textarea", "select"}
VOID = {"input", "img", "br", "hr", "meta", "link", "source", "path", "circle",
        "rect", "area", "col", "wbr"}


# ---------------------------------------------------------------- CSS 侧扫描

def strip_comments(src):
    """去注释但保留行数，报出来的行号才对得上文件。"""
    out, last = [], 0
    for m in re.finditer(r"/\*.*?\*/", src, re.S):
        out.append(src[last:m.start()])
        out.append("\n" * m.group(0).count("\n"))
        last = m.end()
    out.append(src[last:])
    return "".join(out)


def split_selector(sel):
    """按顶层逗号切选择器组，括号内的逗号（`:not(a,b)`）不算。"""
    parts, buf, depth = [], "", 0
    for ch in sel:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    parts.append(buf)
    return [p.strip() for p in parts if p.strip()]


def iter_rules(code):
    """逐个产出 (行号, 选择器)：选择器 = 该声明块起始 `{` 往前追溯到最近一个花括号之间的文本。

    不能用 `(?:^|[};])\\s*sel\\s*\\{` 这种一条正则——上一条规则的收尾 `}` 会被它吃掉，
    于是 `a{color:red} button{padding:10px}` 里的 `button` 永远扫不到。
    """
    for m in re.finditer(r"\{([^{}]*)\}", code):
        head = code[:m.start()]
        cut = max(head.rfind("}"), head.rfind("{"))
        sel = head[cut + 1:].strip()
        if not sel or sel.startswith("@"):
            continue
        yield head.count("\n") + 1, sel


def bare_control_rules(src, strict=True):
    """返回 [(行号, 选择器段)]：最左复合选择器是裸控件名的规则。

    strict=True 连 `input[aria-invalid="…"]`、`button:disabled` 这种带细化的也算违规
    （admin.css 走这个档位）；strict=False 只拦 `label{}` / `input{}` 这种整页级规则
    ——ui.css 的字段级错误态本就要跨表单生效，不该被容器锚点绑住。
    """
    hits = []
    for line, sel in iter_rules(strip_comments(src)):
        for part in split_selector(sel):
            left = re.split(r"[\s>+~]", part)[0]
            if not re.match(r"^(%s)\b" % "|".join(CONTROLS), left):
                continue
            if not strict and re.match(r"^(%s)[\[.:]" % "|".join(CONTROLS), left):
                continue
            hits.append((line, part))
    return hits


def props(body):
    out = {}
    for decl in body.split(";"):
        name, sep, value = decl.partition(":")
        if sep:
            out[name.strip()] = value.strip()
    return out


def body_of(selector, src=None):
    """取某选择器的声明体（含媒体查询内那份），返回属性字典列表。"""
    return [props(body)
            for body in re.findall(
                r"(?:^|[};{])\s*" + re.escape(selector) + r"\s*\{([^}]*)\}",
                strip_comments(src if src is not None else CSS["admin"]), re.M)]


# --------------------------------------------------------------- 渲染级扫描

class ControlAnchorScanner(HTMLParser):
    """记录既不在 <form> 内、也不在带 ui-form 的容器内的控件。"""

    def __init__(self):
        super().__init__()
        self.stack = []
        self.classes = []
        self.hits = []

    def handle_starttag(self, tag, attrs):
        cls = dict(attrs).get("class", "") or ""
        if tag in HTML_CONTROLS:
            if "form" not in self.stack and not any("ui-form" in c for c in self.classes):
                self.hits.append((tag, cls[:30], (self.classes[-1] if self.classes else "-")[:30]))
        if tag not in VOID:
            self.stack.append(tag)
            self.classes.append(cls)

    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack:
                if self.stack.pop() == tag:
                    self.classes.pop()
                    break


CHANNELS = [{"name": "精选", "category": "coser", "enabled": True,
             "sources": ["@one"], "chat_id": "1"}]
RULES = [{"id": 7, "name": "高清精选", "category": "coser", "enabled": True, "tags": "精选",
          "min_width": 1200, "max_width": 0, "min_height": 800, "max_height": 0,
          "min_size_mb": 0.4, "max_size_mb": 6, "date_from": "2024-01-01", "date_to": "",
          "phash_distance": 6, "dhash_distance": 4, "history_limit": 2000, "phash_enabled": "on"}]
ITEMS = [{"id": 1, "path": "library/2026/11/a.jpg", "reason": "低分辨率",
          "width": 320, "height": 240, "size_kb": 88, "days": 30}]


def render_admin_pages():
    """渲染层取页面：护栏要盯的是最终 HTML，不是模板源码。"""
    from app import admin

    return {
        "config": admin.render_page("tok"),
        "stats": admin.render_stats_page("tok"),
        "categories": admin.render_categories_page(CHANNELS, "tok"),
        "tag-rules": admin.render_tag_rules_page("tok", RULES),
        "api": admin.render_api_page("tok"),
        "export": admin.render_export_page("tok", [], 0),
        "ai-classify": admin.render_ai_classify_page(
            "tok", {"labels": [{"name": "cosplay", "prompt": "穿着 cosplay 服装",
                                "threshold": 0.24}]}),
        "junk": admin.render_junk_page("tok", pending_items=ITEMS,
                                       scan_data={"items": ITEMS,
                                                  "counts": {"junk": 1, "kept": 2}}),
    }


class CssScopingTests(unittest.TestCase):
    def test_no_rule_starts_with_a_bare_control_name(self):
        self.assertEqual(bare_control_rules(CSS["admin"]), [], "admin.css 仍有未锚定的控件规则")

    def test_shared_layer_has_no_page_wide_control_rules(self):
        for name in ("ui", "tokens"):
            self.assertEqual(bare_control_rules(CSS[name], strict=False), [],
                             f"{name}.css 出现了整页级裸控件规则")

    def test_css_scanner_is_not_vacuous(self):
        """把 M18 改动前的三条原样喂进去，扫描器必须逐条抓到。"""
        legacy = ("a{color:red} button { padding:10px 14px; } .x{}\n"
                  "input:not([type=checkbox]),textarea,select { width:100%; }\n"
                  ".field,label { display:block; }\n")
        self.assertEqual([p for _, p in bare_control_rules(legacy)],
                         ["button", "input:not([type=checkbox])", "textarea", "select", "label"])
        self.assertEqual([p for _, p in bare_control_rules(legacy, strict=False)],
                         ["button", "textarea", "select", "label"])

    def test_reset_layer_uses_where(self):
        self.assertEqual([["font:inherit"]], css_rules_of(":where(button,input,textarea,select)", CSS["admin"]))
        self.assertIn(":where(button,a,input,textarea,select,summary)", CSS["admin"])

    def test_form_baseline_is_anchored_to_form_or_ui_form(self):
        code = strip_comments(CSS["admin"])
        anchor = ":where(form,.ui-form)"
        rx = re.escape(anchor)
        self.assertRegex(code, rx + r"\s+label\s*\{[^}]*display:block")
        # 三个逗号段分开写，特异性与改动前逐部分一致（见模块 docstring 第 3 条）
        self.assertIn(anchor + " input:not([type=checkbox])," + anchor + " textarea,"
                      + anchor + " select {", code)
        self.assertRegex(code, rx + r"\s+textarea\s*\{[^}]*min-height:88px")
        self.assertRegex(code, rx + r"\s+input:focus")

    def test_unanchored_form_rules_are_gone(self):
        code = strip_comments(CSS["admin"])
        for gone in (".field,label", "input:not([type=checkbox]),textarea,select",
                     "input::placeholder,textarea::placeholder",
                     "input:focus,textarea:focus,select:focus"):
            self.assertNotIn(gone, code, f"元素级规则又回来了：{gone}")

    def test_mobile_font_size_rule_is_anchored(self):
        self.assertTrue(any("font-size:var(--fs-16)" in d
                            for ctx, sel, d in css_iter_rules(CSS["admin"])
                            if sel == ":where(form,.ui-form) :is(input,textarea,select)"),
                        "16px 防缩放锚定规则缺失")


class ButtonBaselineTests(unittest.TestCase):
    def test_single_merged_baseline_rule(self):
        bodies = [b for b in body_of(":where(button,.btn)") if "padding" in b]
        self.assertEqual(len(bodies), 1, f"按钮基线又被写了 {len(bodies)} 遍：{bodies}")
        found = bodies[0]
        for prop, value in (("min-height", "40px"), ("padding", "0 15px"), ("border", "0"),
                            ("font-weight", "700"), ("line-height", "1.2"),
                            ("cursor", "pointer")):
            self.assertEqual(found.get(prop), value, f"基线的 {prop} 变了")
        self.assertEqual(found.get("border-radius"), "var(--radius-ctrl)")

    def test_old_duplicate_baselines_are_deleted(self):
        code = strip_comments(CSS["admin"])
        for gone in ("button,.btn{min-height:40px", "button,.btn{border-radius",
                     "button { padding:10px 14px", "button:not(:disabled):hover {",
                     "button:disabled,.btn:disabled"):
            self.assertNotIn(gone, code, f"重复基线仍在位：{gone}")

    def test_states_share_the_same_scope(self):
        for state in (":where(button,.btn):not(:disabled):hover",
                      ":where(button,.btn):active", ":where(button,.btn):disabled"):
            self.assertEqual(len(body_of(state)), 1, f"{state} 应当只定义一次")

    def test_mobile_override_is_zeroed_too(self):
        self.assertTrue(any("min-height:42px" in d
                            for ctx, sel, d in css_iter_rules(CSS["admin"])
                            if ctx == "@media(max-width:640px)" and sel == ":where(button,.btn)"),
                        "≤640 档按钮 42px 覆盖缺失")


class MarkupAnchorTests(unittest.TestCase):
    def test_every_control_sits_in_a_form_or_ui_form(self):
        bad = {}
        for name, html in render_admin_pages().items():
            scanner = ControlAnchorScanner()
            scanner.feed(html)
            if scanner.hits:
                bad[name] = scanner.hits
        self.assertEqual(bad, {}, f"这些页面有脱离 form/.ui-form 的控件：{bad}")

    def test_html_scanner_is_not_vacuous(self):
        pages = render_admin_pages()
        stripped = pages["categories"].replace('class="search-box ui-form"', 'class="search-box"')
        self.assertNotEqual(stripped, pages["categories"], "categories 页的 .ui-form 标记不见了")
        scanner = ControlAnchorScanner()
        scanner.feed(stripped)
        self.assertIn("input", [h[0] for h in scanner.hits], f"扫描器没抓到被摘掉锚点的控件：{scanner.hits}")

    def test_form_less_control_groups_are_marked(self):
        src = chr(10).join(p.read_text(encoding="utf-8") for p in
                        [(ROOT / "app" / "admin.py"), *sorted((ROOT / "app" / "views").glob("*.py"))])
        self.assertIn('class="search-box ui-form">', src)
        self.assertIn('class="stats-head ui-form">', src)


class OffFormControlTests(unittest.TestCase):
    """控件规则锚定后，表单外那批控件得自己声明需要的样式。

    `ui-dialog.js` 的提示框输入框挂在 body 上、不在任何 <form> 里。实测（1440 与窄屏各测一次）：
    M18 之前它在 ≤760 档也只有 14px——`.ui-dialog-input` 的 0-1-0 一直压着 admin.css
    那条 0-0-1 的 `input,textarea,select{font-size:16px}`，所以 iOS 聚焦放大本来就没防住。
    这条属于顺手补上的修正（不是恢复旧行为），钉在这里是为了让它别被下一次「删重复规则」误删。
    """

    def test_dialog_input_carries_its_own_zoom_guard(self):
        ui = CSS["ui"]
        self.assertIn("@media(max-width:760px) { .ui-dialog-input { font-size: var(--fs-16); } }", ui)

    def test_dialog_input_really_is_form_less(self):
        js = (ROOT / "app" / "static" / "ui-dialog.js").read_text(encoding="utf-8")
        self.assertIn('<input class="ui-dialog-input" type="text" hidden>', js)
        self.assertNotIn("<form", js, "弹窗若已改成表单容器，上面的补写就该搬进 form 作用域")


if __name__ == "__main__":
    unittest.main()
