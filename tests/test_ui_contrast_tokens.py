# -*- coding: utf-8 -*-
"""主题文字色对比度护栏（H2/H3/H6，WCAG 2.1 AA 正文 ≥ 4.5:1）。

解析 app/static/tokens.css 的十六进制色值（含 var() 引用解析与浅色主题
对 :root 的继承回落），按 WCAG 相对亮度公式复算，防止后续调色把对比度
改回不达标。覆盖两主题的：文字三档（main/sub/weak）、语义四色
（success/danger/warning/info）、强调文字色（accent-text）、主按钮文字
（btn-primary-text × 渐变三色停靠点）。
"""
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

TOKENS = Path(__file__).resolve().parent.parent / "frontend" / "src" / "styles" / "tokens.css"


def _lin(channel):
    c = channel / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(hex_color):
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast(a, b):
    la, lb = _luminance(a), _luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _parse_raw():
    text = TOKENS.read_text(encoding="utf-8-sig")
    raw = {"dark": {}, "light": {}}
    stops = []
    current = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(":root"):
            current = "dark"
            continue
        if stripped.startswith('[data-theme="light"]'):
            current = "light"
            continue
        if stripped.startswith("}"):
            current = None
            continue
        if not current:
            continue
        if stripped.startswith("--grad:"):
            stops = re.findall(r"#[0-9a-fA-F]{6}", stripped)
            continue
        m = re.match(r"(--[\w-]+)\s*:\s*([^;]+);", stripped)
        if m and m.group(1) not in raw[current]:
            raw[current][m.group(1)] = m.group(2).strip()
    return raw, stops


RAW, GRADIENT_STOPS = _parse_raw()


def _effective(theme, name, _seen=frozenset()):
    """取令牌生效值：本主题未覆盖则回落 :root，并解析 var() 引用链。"""
    value = RAW[theme].get(name) or RAW["dark"][name]
    m = re.match(r"^var\((--[\w-]+)\)$", value)
    if m:
        ref = m.group(1)
        assert ref not in _seen, f"循环引用: {name} -> {ref}"
        return _effective(theme, ref, _seen | {ref})
    return value


# 文字用途的令牌：值必须在其主题底色上达到 AA 正文对比度
TEXT_TOKENS = (
    "--text-main",
    "--text-sub",
    "--text-weak",
    "--success",
    "--danger",
    "--warning",
    "--info",
    "--accent-text",
)


class ThemeContrastTests(unittest.TestCase):
    def _require_hex(self, theme, name):
        value = _effective(theme, name)
        self.assertRegex(
            value, r"^#[0-9a-fA-F]{6}$",
            f"{theme}: {name} 解析结果不是 hex（{value!r}）",
        )
        return value

    def test_tokens_parsed(self):
        # 解析器自身有效性：必要令牌都能解析为 hex（含浅色对 :root 的回落），渐变三色齐
        for theme in ("dark", "light"):
            for name in TEXT_TOKENS + ("--bg-base", "--btn-primary-text"):
                with self.subTest(theme=theme, token=name):
                    self._require_hex(theme, name)
        self.assertEqual(len(GRADIENT_STOPS), 3)

    def test_text_tokens_meet_aa_on_both_themes(self):
        failures = []
        for theme in ("dark", "light"):
            bg = self._require_hex(theme, "--bg-base")
            for name in TEXT_TOKENS:
                color = self._require_hex(theme, name)
                ratio = _contrast(color, bg)
                if ratio < 4.5:
                    failures.append(
                        f"{theme}: {name}={color} on {bg} = {ratio:.2f}"
                    )
        self.assertEqual(failures, [])

    def test_primary_button_text_on_gradient(self):
        # H2：主按钮文字（两主题同为深色 #0e1024）压在共享的靛→紫→青渐变上，
        # 三个色停靠点都必须达标。修复前浅色主题覆写为白色，末端仅 1.81:1。
        for theme in ("dark", "light"):
            text = self._require_hex(theme, "--btn-primary-text")
            for stop in GRADIENT_STOPS:
                ratio = _contrast(text, stop)
                self.assertGreaterEqual(
                    ratio, 4.5,
                    f"{theme}: 主按钮文字 {text} 压渐变 {stop} 仅 {ratio:.2f}:1",
                )


if __name__ == "__main__":
    unittest.main()
