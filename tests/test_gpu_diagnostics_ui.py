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

    def test_delegated_handler_calls_retry_endpoint(self):
        self.assertIn("document.addEventListener('click', async (ev) => {", ADMIN_JS)
        self.assertIn("const btn = ev.target.closest('[data-gpu-retry]');", ADMIN_JS)
        self.assertIn("await tgFetch('/admin/gpu/retry', {", ADMIN_JS)
        self.assertIn("body.set('csrf', csrfInput.value)", ADMIN_JS)
        self.assertIn("await refreshStatus(true);", ADMIN_JS)

    def test_polling_side_keeps_button_in_sync(self):
        self.assertIn("if (fbCount > 0 || Number(data.inference_cooldown_seconds || 0) > 0) {", ADMIN_JS)
        self.assertIn("retryBtn.setAttribute('data-gpu-retry', '');", ADMIN_JS)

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


class PortalIdleStateTests(unittest.TestCase):
    """门户推理设备行支持空闲待机文案。"""

    def test_portal_handles_gpu_ready_idle(self):
        self.assertIn("s.inference_gpu_available", PORTAL_JS)
        self.assertIn("核显 GPU 就绪（空闲待机）", PORTAL_JS)


if __name__ == "__main__":
    unittest.main()
