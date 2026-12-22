# -*- coding: utf-8 -*-
"""Phase 3 §5.2：admin.css 格式化（多行声明）后的结构化断言助手。

旧护栏大量断言「单行规则字面量」，格式化后改用本模块按 (选择器, 声明列表)
做结构化对拍，口径不变、写法与格式解耦。
"""
import re
from pathlib import Path

# 批次 2：控制台 / 登录页样式表已迁入 frontend/src/styles（Vite 产物），
# 这里只做文本解析，路径基准改为前端样式目录。
_STATIC = Path(__file__).resolve().parents[1] / "frontend" / "src" / "styles"


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def iter_rules(css: str):
    """yield (media_context, selector, [声明...])。@media 会带上上下文选择器。"""
    text = strip_comments(css)
    i, n = 0, len(text)
    while i < n:
        m = re.match(r"\s+", text[i:])
        if m:
            i += m.end()
            continue
        brace = text.find("{", i)
        if brace == -1:
            break
        header = " ".join(text[i:brace].split())
        depth, j = 1, brace + 1
        while j < n and depth:
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
            j += 1
        body = text[brace + 1:j - 1]
        if header.startswith("@media"):
            for _ctx, sel2, decls2 in iter_rules(body):
                yield header, sel2, decls2
        elif header.startswith("@"):
            # @keyframes 等：直接按 (header, step) 出
            k = 0
            while k < len(body):
                b2 = body.find("{", k)
                if b2 == -1:
                    break
                h2 = " ".join(body[k:b2].split())
                d2, e2 = 1, b2 + 1
                while e2 < len(body) and d2:
                    if body[e2] == "{":
                        d2 += 1
                    elif body[e2] == "}":
                        d2 -= 1
                    e2 += 1
                yield header, h2, [d.strip() for d in body[b2 + 1:e2 - 1].split(";") if d.strip()]
                k = e2
        else:
            yield "", header, [d.strip() for d in body.split(";") if d.strip()]
        i = j


def rules_of(selector: str, css: str, media: str = ""):
    """精确选择器匹配（可带 @media 上下文）→ 声明列表的列表。"""
    return [decls for ctx, sel, decls in iter_rules(css)
            if sel == selector and (not media or ctx == media)]


def media_rules_of(media: str, css: str):
    """某个 @media 上下文下的全部 (selector, decls)。"""
    return [(sel, decls) for ctx, sel, decls in iter_rules(css) if ctx == media]


def decls_text(selector: str, css: str, media: str = ""):
    """选择器的声明串（"; " 连接），找不到返回 None——供 assertIn 风格断言。"""
    found = rules_of(selector, css, media)
    if not found:
        return None
    return "; ".join(found[0])


def load(name: str) -> str:
    return (_STATIC / name).read_text(encoding="utf-8")
