# -*- coding: utf-8 -*-
"""前端工程源码守卫（批次 0 底座 + 批次 1 门户/图库）。

门户与图库 Vue 化之后，原先钉在 `app/index_html.py` / `app/gallery_html.py` /
`app/static/portal.*` / `app/static/gallery.*` 上的护栏要么换了来源、要么随文件一起
下线。本模块承接「没有别处可去」的那几条，并补上迁移本身引入的新风险：

1. **样式原样搬运**（视觉冻结）：`tokens.css` / `ui.css` 在 `app/static`（控制台仍在用）
   与 `frontend/src/styles`（公开页在用）各存一份，两份必须逐字节一致——漂移就是
   「同一套令牌在两个页面长得不一样」。入口的 import 顺序也必须仍是
   tokens → ui → 页面专属。
2. **第一批禁止 scoped CSS / CSS Modules**（方案 D6）：`_css.py` 的精确选择器匹配靠
   全局 class 名，scoped 一开，大面积 CSS 守卫会静默返回空（风险 R6）。
3. **Vite 配置里的两条 CSP 硬约束**：`modulePreload.polyfill=false`（否则注入内联
   <script>，公开页白屏）与 `assetsInlineLimit=0`（管理台 CSP 禁 data:）。
4. **图库写接口的保护口径**：`_check_write_auth` 只认会话 Cookie + 同源 Origin +
   `X-Requested-With: XMLHttpRequest`，**没有 CSRF token**；管理台那套是表单字段
   `csrf`。两套混用（尤其重蹈 `X-CSRF-Token` 死代码的覆辙）会让写操作直接 403。
5. **签名图片的恢复链**：15 分钟过期后必须刷新签名 + 退避重试（R3）。

只读源码，不启动服务、不碰真实数据。产物侧的检查在 `tests/test_frontend_dist.py`
与 `frontend/scripts/check-dist.mjs`。
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
SRC = ROOT / "frontend" / "src"
STYLES = ROOT / "frontend" / "src" / "styles"

# 关键文件写成从 ROOT 出发的字面量链：tests/test_release_readiness.py 靠 AST 扫描
# 「tests 读了哪些仓库根文件」，写成 FE / "x" 这种中间变量它就看不见了。
PACKAGE_JSON = ROOT / "frontend" / "package.json"
VITE_CONFIG = ROOT / "frontend" / "vite.config.ts"
PORTAL_HTML = ROOT / "frontend" / "portal.html"
GALLERY_HTML = ROOT / "frontend" / "gallery.html"
PORTAL_MAIN = ROOT / "frontend" / "src" / "portal-main.ts"
GALLERY_MAIN = ROOT / "frontend" / "src" / "gallery-main.ts"
NAV_TS = ROOT / "frontend" / "src" / "shared" / "nav.ts"
GALLERY_API = ROOT / "frontend" / "src" / "api" / "gallery.ts"
MEDIA_TS = ROOT / "frontend" / "src" / "gallery" / "media.ts"
STORE_TS = ROOT / "frontend" / "src" / "gallery" / "store.ts"
TOKENS_CSS = ROOT / "frontend" / "src" / "styles" / "tokens.css"
UI_CSS = ROOT / "frontend" / "src" / "styles" / "ui.css"
GALLERY_CSS = ROOT / "frontend" / "src" / "styles" / "gallery.css"
PORTAL_CSS = ROOT / "frontend" / "src" / "styles" / "portal.css"

APP_STATIC = ROOT / "app" / "static"


def read(path):
    return path.read_text(encoding="utf-8")


def frontend_sources():
    """前端源码文件（.ts / .vue），不含样式表。"""
    return sorted(p for p in SRC.rglob("*") if p.suffix in (".ts", ".vue"))


class FrontendTreeTests(unittest.TestCase):
    """工程骨架：批次 0 的产出必须齐，入口与构建脚本的口径不能被顺手改掉。"""

    def test_required_files_exist(self):
        missing = [str(p.relative_to(ROOT)) for p in (
            PACKAGE_JSON, VITE_CONFIG, PORTAL_HTML, GALLERY_HTML, PORTAL_MAIN,
            GALLERY_MAIN, NAV_TS, GALLERY_API, MEDIA_TS, STORE_TS,
            TOKENS_CSS, UI_CSS, GALLERY_CSS, PORTAL_CSS,
            ROOT / "frontend" / "vitest.config.ts",
            ROOT / "frontend" / "scripts" / "check-dist.mjs",
        ) if not p.is_file()]
        self.assertEqual([], missing, "前端工程缺文件：%s" % missing)

    def test_entries_import_css_in_the_legacy_order(self):
        """tokens（唯一令牌源）→ ui（共享组件层）→ 页面专属，顺序即迁移前的 <link> 顺序。"""
        for entry, page_css in ((PORTAL_MAIN, "portal.css"), (GALLERY_MAIN, "gallery.css")):
            text = read(entry)
            order = [name for name in ("tokens.css", "ui.css", page_css)
                     if "./styles/%s" % name in text]
            self.assertEqual(["tokens.css", "ui.css", page_css], order,
                             "%s 的样式 import 顺序变了（视觉冻结）" % entry.name)
            self.assertLess(text.index("tokens.css"), text.index("ui.css"))

    def test_build_script_scans_the_dist(self):
        scripts = json.loads(read(PACKAGE_JSON))["scripts"]
        self.assertIn("vite build", scripts["build"])
        self.assertIn("check-dist.mjs", scripts["build"],
                      "产物 CSP 扫描必须挂在构建末尾，否则只靠人工记得跑")

    def test_sw_stays_on_its_fixed_path(self):
        """R4：/sw.js 不进产物、不加内容 hash（activate 的 tg-gallery 清理才有意义）。"""
        main = read(GALLERY_MAIN)
        self.assertIn("navigator.serviceWorker.register('/sw.js')", main)
        for path in (GALLERY_HTML, PORTAL_HTML, GALLERY_MAIN):
            self.assertNotIn("sw.js?v=", read(path), "%s 给 sw.js 加了版本参数" % path.name)
            self.assertNotIn("/assets/sw", read(path), "sw.js 被塞进了 Vite 产物" )


class CssParityTests(unittest.TestCase):
    """视觉冻结：样式是原样搬运的，两份共享 CSS 不允许各自漂移。"""

    def test_styles_live_only_in_frontend(self):
        """批次 2 之后样式表只有一份：frontend/src/styles。app/static 只剩两枚脚本，
        不得再出现任何 CSS 副本（两份并存就会漂移成「公开页与控制台各用一套令牌」）。"""
        leftovers = sorted(p.name for p in APP_STATIC.glob("*.css"))
        self.assertEqual([], leftovers, "app/static 残留了 CSS 副本：%s" % leftovers)
        for name in ("tokens.css", "ui.css", "admin.css", "auth.css", "review.css",
                     "gallery.css", "portal.css"):
            self.assertTrue((STYLES / name).is_file(), "缺少样式表 %s" % name)

    def test_gallery_css_keeps_the_frameless_scrolling_contract(self):
        css = read(GALLERY_CSS)
        frame = css.split(".gallery-frame{", 1)[1].split("}", 1)[0]
        self.assertIn("border:0", frame)
        self.assertIn("background:transparent", frame)
        self.assertNotIn("max-height", frame, "图库用整页滚动，容器不得限高")
        self.assertNotIn("overflow-y", frame)
        self.assertIn(".image-card{", css, "卡片样式丢了（视觉冻结）")
        self.assertIn("object-fit:cover", css, "缩略图必须裁切填充，不得拉伸变形")

    def test_gallery_grid_gap_still_owned_by_css(self):
        """列间距来自 CSS（桌面 --space-3 / 移动 --space-2），JS 只读不写。"""
        css = read(GALLERY_CSS)
        self.assertIn("grid-auto-rows:1px", css)
        desktop = re.search(r"\.image-grid\{[^}]*\}", css).group(0)
        self.assertIn("column-gap:var(--space-3)", desktop)
        self.assertIn(".image-grid{grid-template-columns:repeat(2,minmax(0,1fr));"
                      "column-gap:var(--space-2)}", css)

    def test_portal_css_keeps_bento_and_status_typography(self):
        css = read(PORTAL_CSS)
        self.assertIn(".cards{grid-template-columns:repeat(3,minmax(0,1fr))}", css)
        block = next(line for line in css.splitlines() if ".card-status em" in line)
        self.assertIn("font-style:normal", block, "状态文字不得渲染成斜体")

    def test_gallery_header_selector_stays_scoped(self):
        """裸 header{} 会把 ui-topbar 污染成卡片盒（390 档横向溢出的来源）。"""
        css = read(GALLERY_CSS)
        self.assertIn(".gallery-sticky header{display:flex", css)
        self.assertEqual([], re.findall(r"(?<!sticky )header\{", css))

    def test_no_scoped_css_or_css_modules(self):
        offenders = []
        for path in frontend_sources():
            text = read(path)
            if "<style" in text:
                offenders.append("%s 出现 <style> 块（第一批禁止 scoped CSS）" % path.name)
            if path.suffix == ".vue" and re.search(r"<style[^>]*\bscoped\b", text):
                offenders.append("%s 使用了 scoped CSS" % path.name)
        for path in SRC.rglob("*.module.css"):
            offenders.append("%s 是 CSS Module" % path.name)
        self.assertEqual([], offenders,
                         "scoped / CSS Modules 会让 _css.py 的精确选择器匹配全部返回空（风险 R6）")


class NavParityTests(unittest.TestCase):
    """顶栏主导航在 Python 壳层与 Vue 壳层必须仍是同一份（顺序与文案）。"""

    def test_frontend_nav_matches_ui_nav(self):
        from app.ui_nav import NAV_ITEMS

        text = read(NAV_TS)
        found = re.findall(r"\{\s*href:\s*'([^']+)',\s*label:\s*'([^']+)'\s*\}", text)
        self.assertEqual([(href, label) for href, label in NAV_ITEMS], found,
                         "frontend/src/shared/nav.ts 与 app/ui_nav.py 的导航不一致："
                         "公开页与控制台会给出两套顶栏")

    def test_current_nav_longest_prefix_rule_is_kept(self):
        text = read(NAV_TS)
        self.assertIn("href === '/' ? key === href : key.startsWith(href)", text,
                      "根路径必须精确匹配，否则所有页面都会被判成「工具箱」")
        self.assertIn("href.length > best.length", text, "最长前缀命中")


class ViteConfigTests(unittest.TestCase):
    """CSP 兼容（方案 §2.8）：两条硬约束写在配置里，改动前先读注释。"""

    def setUp(self):
        self.config = read(VITE_CONFIG)

    def test_module_preload_polyfill_is_off(self):
        self.assertIn("modulePreload: { polyfill: false }", self.config,
                      "polyfill 会往 HTML 注入内联 <script>，script-src 'self' 下整页白屏")

    def test_assets_are_never_inlined(self):
        self.assertIn("assetsInlineLimit: 0", self.config,
                      "控制台 CSP 没有 img-src/font-src，data: 资源会被拦")

    def test_both_public_pages_are_entries(self):
        self.assertIn("portal: fileURLToPath", self.config)
        self.assertIn("gallery: fileURLToPath", self.config)
        self.assertIn("entryFileNames: 'assets/[name]-[hash].js'", self.config,
                      "产物必须带内容 hash（immutable 缓存的失效机制）")

    def test_scanner_is_not_vacuous(self):
        # 反证：这两条若被改成 true，本文件的断言必须变红
        self.assertNotIn("polyfill: true", self.config)
        self.assertNotIn("assetsInlineLimit: 4096", self.config)


class GalleryWriteAuthTests(unittest.TestCase):
    """图库写接口的保护口径（app/webapi.py::_check_write_auth）。"""

    def setUp(self):
        self.api = read(GALLERY_API)

    def test_writes_carry_requested_with_and_no_csrf_token(self):
        self.assertIn("'X-Requested-With': 'XMLHttpRequest'", self.api)
        self.assertNotIn("X-CSRF-Token", self.api,
                         "后端全仓不读这个头，历史 ui-http.js 里那一行是死代码")
        # 注释里要说明「没有 CSRF token」这件事，所以先剥掉注释再查代码。
        code = re.sub(r"/\*.*?\*/|//[^\n]*", "", self.api, flags=re.S)
        self.assertNotIn("csrf", code.lower(),
                         "图库写接口没有 CSRF token，只有会话 Cookie + 同源 Origin + X-Requested-With")

    def test_write_paths_are_the_existing_endpoints(self):
        for path in ("/api/gallery/favorite", "/api/gallery/tags", "/api/gallery/delete"):
            self.assertIn("'%s'" % path, self.api, "写接口路径被改成了新造的端点")

    def test_api_key_never_travels_in_a_url(self):
        self.assertIn("'X-API-Key'", self.api)
        self.assertNotIn("?key=", self.api)
        self.assertNotIn("key='+encodeURIComponent", self.api)


class MediaRecoveryTests(unittest.TestCase):
    """签名图片 15 分钟过期：失败后必须刷新签名并退避重试（R3）。"""

    def test_retry_constants_and_refresh_endpoint(self):
        media = read(MEDIA_TS)
        self.assertIn("MEDIA_RETRY_BASE_MS = 2000", media)
        self.assertIn("MEDIA_RETRY_LIMIT = 2", media)
        self.assertIn("Math.pow(2, attempt)", media, "退避必须是指数的")
        api = read(GALLERY_API)
        self.assertIn("/api/gallery/media", api, "重试前必须能刷新签名地址")
        self.assertIn("export function fetchMedia", api)

    def test_card_recovery_refreshes_before_the_last_attempt(self):
        card = read(SRC / "components" / "gallery" / "ImageCard.vue")
        self.assertIn("refreshMedia", card)
        self.assertIn("setImageSource", card)
        self.assertIn("waitForImage", card)
        self.assertIn("mediaToken(img) !== createdToken", card,
                      "恢复流程启动后，旧 token 的回调不得再触发一次恢复")

    def test_every_media_source_goes_through_media_url(self):
        """origin 不进缓存键：所有 img 赋值都要过 mediaUrl / setImageSource。"""
        offenders = []
        for path in frontend_sources():
            text = read(path)
            for match in re.finditer(r"\.src\s*=\s*(.+)", text):
                value = match.group(1).strip()
                if "mediaUrl(" in value or "setImageSource(" in value:
                    continue
                # 允许先 const url = mediaUrl(...) 再 pre.src = url（预加载路径）。
                ident = re.match(r"([A-Za-z_$][\w$]*)\s*$", value)
                if ident and re.search(r"\b(?:const|let|var)\s+%s\s*=\s*mediaUrl\(" % ident.group(1),
                                       text):
                    continue
                offenders.append("%s: %s" % (path.name, value[:60]))
        self.assertEqual([], offenders, "有 img.src 赋值绕过了 mediaUrl：%s" % offenders)


class GalleryDomContractTests(unittest.TestCase):
    """迁移前钉在 gallery_html.py 上的 DOM 契约，现在钉在组件源码上。"""

    IDS = ("gallerySearch", "gallerySearchButton", "gallerySearchClear",
           "catScrollL", "catScrollR", "categoryTabs", "loadMoreBtn", "gridFooter")

    def _all_sources(self):
        return chr(10).join(read(p) for p in frontend_sources())

    def test_control_ids_appear_exactly_once(self):
        text = self._all_sources()
        for element_id in self.IDS:
            self.assertEqual(1, text.count('id="%s"' % element_id),
                             "id=%s 出现次数不是 1（重复 id 会让事件绑定与无障碍语义错位）" % element_id)

    def test_category_controls_stay_hidden_until_loaded(self):
        bar = read(SRC / "components" / "gallery" / "CategoryBar.vue")
        for element_id in ("catScrollL", "categoryTabs", "catScrollR"):
            self.assertIn(':hidden="!store.tabsReady.value"', bar,
                          "%s 必须在分类加载完成后才显示（否则会闪一排空按钮）" % element_id)

    def test_search_is_debounced_and_clearable(self):
        toolbar = read(SRC / "components" / "gallery" / "GalleryToolbar.vue")
        self.assertIn('@input="store.scheduleSearch()"', toolbar)
        self.assertIn("clearAndFocus", toolbar)
        store = read(STORE_TS)
        self.assertIn("350", store, "搜索防抖的 350ms 口径丢了")
        self.assertIn("function clearSearch", store)

    def test_delete_goes_through_the_danger_confirm(self):
        store = read(STORE_TS)
        self.assertIn("await confirmDialog(", store)
        self.assertIn("{ danger: true }", store, "删除确认必须是 danger 口径")

    def test_lightbox_sits_before_main(self):
        page = read(SRC / "pages" / "GalleryPage.vue")
        self.assertLess(page.index("<Lightbox"), page.index('<main class="shell"'),
                        "灯箱必须在 <main> 之外：焦点陷阱会给 main 设 inert")
        self.assertLess(page.index('<main class="shell"'), page.index("<TagModal"),
                        "标签弹窗同样必须在 <main> 之外")


if __name__ == "__main__":
    unittest.main()
