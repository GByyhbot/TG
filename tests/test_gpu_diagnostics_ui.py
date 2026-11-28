# -*- coding: utf-8 -*-
"""Phase 3 §5.3.2：GPU 诊断 UI 的护栏（概览卡三态 / 重探按钮 / AI 页 / junk OCR 标注 / 门户）。"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"

ADMIN_JS = (STATIC / "admin.js").read_text(encoding="utf-8")
PORTAL_JS = (STATIC / "portal.js").read_text(encoding="utf-8")
UI_HTTP_JS = (STATIC / "ui-http.js").read_text(encoding="utf-8")
ADMIN_AI_JS = (STATIC / "admin-ai.js").read_text(encoding="utf-8")
ADMIN_STATS_JS = (STATIC / "admin-stats.js").read_text(encoding="utf-8")

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))


def render_dashboard(status):
    from app.admin import render_page
    return render_page("token", status=status)


class DashboardInferenceCardTests(unittest.TestCase):
    """概览「推理设备」卡的三态口径（消除「尚未加载模型」误判）。"""

    def test_ov_gpu_with_gpu_name_shows_model_in_title(self):
        page = render_dashboard({"healthy": True, "inference_backend": "ov-gpu",
                                 "inference_gpu_available": True,
                                 "inference_gpu_name": "Intel(R) UHD Graphics (iGPU)"})
        self.assertIn("核显 GPU（OpenVINO）", page)
        self.assertIn("核显（Intel(R) UHD Graphics (iGPU)）· CLIP·NudeNet 走 OpenVINO GPU", page)

    def test_idle_gpu_ready_state(self):
        page = render_dashboard({"healthy": True, "inference_backend": None,
                                 "inference_gpu_available": True,
                                 "inference_gpu_name": "Intel(R) UHD Graphics (iGPU)"})
        self.assertIn("核显 GPU 就绪", page)
        self.assertIn("空闲待机 · CLIP·NudeNet · OCR：CPU", page)
        self.assertNotIn("尚未加载模型", page)

    def test_fallback_state_keeps_contract_and_adds_retry_button(self):
        page = render_dashboard({
            "healthy": True, "inference_backend": "ort-cpu",
            "inference_fallback_count": 3, "inference_last_fallback": "2026-11-22 01:00:00",
            "inference_last_error": "RuntimeError: 模拟编译失败",
            "inference_cooldown_seconds": 480,
        })
        self.assertIn("GPU 回退 3 次 · CLIP·NudeNet · OCR：CPU", page)
        self.assertIn('title="GPU 回退 3 次，最近 2026-11-22 01:00:00', page)
        self.assertIn("最近错误：RuntimeError: 模拟编译失败", page)
        self.assertIn("冷却剩余 480 秒", page)
        self.assertIn("data-gpu-retry", page)
        self.assertIn("重新探测 GPU", page)

    def test_no_fallback_has_no_retry_button(self):
        page = render_dashboard({"healthy": True, "inference_backend": "ov-gpu"})
        self.assertNotIn("GPU 回退", page)
        self.assertNotIn("data-gpu-retry", page)


class AdminJsRetryWiringTests(unittest.TestCase):
    """重探按钮的委托与端点调用。"""

    def test_shared_handler_lives_in_ui_http(self):
        """复审 P1：监听必须放在两页共有的 ui-http.js（AI 页 include_admin_js=False）。"""
        self.assertIn("window.tgBindGpuRetry = tgBindGpuRetry;", UI_HTTP_JS)
        self.assertIn("tgFetch('/admin/gpu/retry', {", UI_HTTP_JS)
        self.assertIn("body.set('csrf', csrfInput.value)", UI_HTTP_JS)
        self.assertIn("var gpuRetryBound = false;", UI_HTTP_JS)

    def test_overview_page_wires_shared_handler(self):
        self.assertIn("tgBindGpuRetry(async () => { await refreshStatus(true); });", ADMIN_JS)

    def test_ai_page_wires_shared_handler(self):
        from app.admin import render_ai_classify_page
        page = render_ai_classify_page("csrf", {})
        self.assertIn('<script src="/admin-ai.js', page, "AI 页未加载 admin-ai.js")
        self.assertIn("tgBindGpuRetry(function () { location.reload(); });", ADMIN_AI_JS)

    def test_ai_page_has_no_inline_retry_handler_and_no_admin_js(self):
        from app.admin import render_ai_classify_page
        page = render_ai_classify_page("csrf", {})
        self.assertNotIn("data-gpu-retry]", page.split("/admin-ai.js")[0],
                         "按钮出现在 admin-ai.js 引用之前却没有监听承载")

    def test_polling_side_keeps_button_in_sync(self):
        # 复审 P2：按钮口径扩到「GPU 未就绪且当前非 ov-gpu」，与服务端 dashboard.py 同步
        self.assertIn("if (fbCount > 0 || gpuCooldown > 0 || (!gpuReady && backend !== 'ov-gpu')) {", ADMIN_JS)
        self.assertIn("retryBtn.setAttribute('data-gpu-retry', '');", ADMIN_JS)

    def test_polling_refreshes_diagnostics_title(self):
        """复审 P2：small.title 随轮询刷新（最近错误 + 冷却倒计时）。"""
        self.assertIn("if (inferSmall) inferSmall.title = inferTitle;", ADMIN_JS)
        self.assertIn("data.inference_last_error", ADMIN_JS)
        self.assertIn("data.inference_cooldown_seconds", ADMIN_JS)

    def test_polling_uses_gpu_ready_state(self):
        self.assertIn("else if (!backend && gpuReady) {", ADMIN_JS)
        self.assertIn("inferMain = '核显 GPU 就绪';", ADMIN_JS)
        self.assertIn("inferDetail = '空闲待机 · CLIP·NudeNet · OCR：CPU';", ADMIN_JS)


class AiPageGpuDiagTests(unittest.TestCase):
    """AI 分类页：各模型实时推理后端 + 重探入口。"""

    def test_per_model_backends_rendered(self):
        from app.admin import render_ai_classify_page
        page = render_ai_classify_page("csrf", {}, inference_backend="ov-gpu",
                                       inference_models={
                                           "cn_clip_visual.onnx": {"backend": "ov-gpu", "cooldown_remaining": 0},
                                           "320n.onnx": {"backend": "ort-cpu", "cooldown_remaining": 320},
                                       })
        self.assertIn("cn_clip_visual.onnx · 核显 GPU（OpenVINO）", page)
        self.assertIn("320n.onnx · CPU（onnxruntime）（GPU 冷却 320 秒）", page)
        self.assertIn("data-gpu-retry", page)

    def test_no_models_shows_lazy_loading_note(self):
        from app.admin import render_ai_classify_page
        page = render_ai_classify_page("csrf", {}, inference_backend=None)
        self.assertIn("推理模型尚未加载（懒加载：首批识别任务触发）", page)

    def test_backend_mapping_still_single_source(self):
        from app.admin import render_ai_classify_page
        page = render_ai_classify_page("csrf", {}, inference_backend="ort-cpu")
        self.assertIn("Chinese-CLIP · CPU（onnxruntime）", page)


class JunkOcrCpuNoteTests(unittest.TestCase):
    """图库检测页明确标注 OCR 走 CPU 子进程。"""

    def test_ocr_cpu_note_present(self):
        from app.admin import render_junk_page
        page = render_junk_page("csrf")
        self.assertIn("OCR 文字广告扫描固定使用 CPU 子进程（1 GiB 内存边界设计），不占用核显 GPU", page)


class ReviewRegressionTests(unittest.TestCase):
    """复审 6 项缺陷的回归护栏。"""

    def test_ai_js_has_no_dangling_response_reference(self):
        """复审 P0：tgFetch 化后 `return response.ok` 是必现 ReferenceError。"""
        self.assertNotIn("return response.ok", ADMIN_AI_JS)
        self.assertNotIn("var response = await fetch", ADMIN_AI_JS)
        self.assertIn("return true;", ADMIN_AI_JS)

    def test_stats_and_ai_fetches_carry_admin_flag(self):
        """复审 P2：401 必须统一跳登录页（tgFetch 仅在 opts.admin 为真时跳转）。"""
        self.assertIn("tgFetch('/api/stats/analytics?days='+days,{headers:{'Accept':'application/json'}, admin: true})", ADMIN_STATS_JS)
        self.assertIn("tgFetch('/admin/csrf', {headers: {'Accept':'application/json'}, admin: true})", ADMIN_AI_JS)

    def test_ai_test_route_passes_inference_models(self):
        """复审 P1：/admin/ai-classify/test 渲染不得漏传 inference_models。"""
        admin_web = (ROOT / "app" / "admin_web.py").read_text(encoding="utf-8")
        self.assertIn("inference_models=(server._status() or {}).get('inference_models'),", admin_web)

    def test_server_button_condition_matches_polling_side(self):
        """复审 P2：dashboard.py 与 admin.js 的按钮展示口径一致。"""
        dashboard = (ROOT / "app" / "views" / "dashboard.py").read_text(encoding="utf-8")
        self.assertIn("if _fb > 0 or _infer_cd > 0 or (_bk != 'ov-gpu' and not _gpu_ready):", dashboard)

    def test_dockerfile_self_check_requires_the_driver_file(self):
        """复审 P3：ldd 自检前置 test -f，驱动缺失时构建立即失败而非误判成功。"""
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("test -f /usr/lib/x86_64-linux-gnu/libze_intel_gpu.so.1", dockerfile)
        # 自检的续行必须真实换行：字面量 "\n"（反斜杠+n 两字符）会让 Docker 把两行
        # 拼成一行，test -f 的语义直接被吃掉。Dockerfile 里没有需要反斜杠转义的字符串，
        # 出现即属工具写入事故（复审补丁实录），一律拒绝。
        literal_backslash_n = chr(92) + "n"
        bad_lines = [i + 1 for i, line in enumerate(dockerfile.splitlines()) if literal_backslash_n in line]
        self.assertEqual([], bad_lines, f"Dockerfile 含字面量反斜杠转义行：{bad_lines}")
        # 两行结构逐字成立：test -f 与 ! ldd 各占一行，行尾续行符各就各位
        self.assertRegex(dockerfile, r"test -f /usr/lib/x86_64-linux-gnu/libze_intel_gpu\.so\.1 \\\n"
                                     r"    && ! ldd /usr/lib/x86_64-linux-gnu/libze_intel_gpu\.so\.1 \| grep -q \"not found\" \\")


class PortalIdleStateTests(unittest.TestCase):
    """门户推理设备行支持空闲待机文案。"""

    def test_portal_handles_gpu_ready_idle(self):
        self.assertIn("s.inference_gpu_available", PORTAL_JS)
        self.assertIn("核显 GPU 就绪（空闲待机）", PORTAL_JS)


if __name__ == "__main__":
    unittest.main()
