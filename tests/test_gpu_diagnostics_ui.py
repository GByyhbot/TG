# -*- coding: utf-8 -*-
"""Phase 3 §5.3.2：GPU 诊断 UI 的护栏（Vue 版）。

概览卡三态 / 重探按钮 / AI 页各模型后端 / 图库检测 OCR 标注 / 门户空闲待机。
批次 2：控制台 Vue 化后，旧 admin.js / admin-ai.js / admin-stats.js / ui-http.js
与 render_* 模板全部下线，断言改钉在对应 Vue 页面与 api 层。
"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "frontend" / "src"

DASHBOARD_PAGE = (SRC / "pages" / "admin" / "DashboardPage.vue").read_text(encoding="utf-8")
AI_PAGE = (SRC / "pages" / "admin" / "AiClassifyPage.vue").read_text(encoding="utf-8")
JUNK_PAGE = (SRC / "pages" / "admin" / "JunkPage.vue").read_text(encoding="utf-8")
STATS_PAGE = (SRC / "pages" / "admin" / "StatsPage.vue").read_text(encoding="utf-8")
PORTAL_PAGE = (SRC / "pages" / "PortalPage.vue").read_text(encoding="utf-8")
ADMIN_API = (SRC / "api" / "admin.ts").read_text(encoding="utf-8")
FORMAT_TS = (SRC / "admin" / "format.ts").read_text(encoding="utf-8")


class DashboardInferenceCardTests(unittest.TestCase):
    """概览「推理设备」卡的三态口径（消除「尚未加载模型」误判）。Vue 版：computed 里分支。"""

    def test_ov_gpu_with_gpu_name_shows_model_in_title(self):
        self.assertIn("核显（${gpuName}）· CLIP·NudeNet 走 OpenVINO GPU", DASHBOARD_PAGE)
        self.assertIn("'核显 GPU（OpenVINO）'", FORMAT_TS)

    def test_idle_gpu_ready_state(self):
        self.assertIn("核显 GPU 就绪", DASHBOARD_PAGE)
        self.assertIn("空闲待机 · CLIP·NudeNet · OCR：CPU", DASHBOARD_PAGE)

    def test_fallback_state_keeps_contract_and_adds_retry_button(self):
        self.assertIn("GPU 回退 ${fbCount} 次 · CLIP·NudeNet · OCR：CPU", DASHBOARD_PAGE)
        self.assertIn("最近错误：${error}", DASHBOARD_PAGE)
        self.assertIn("冷却剩余 ${cooldown} 秒", DASHBOARD_PAGE)
        self.assertIn("class=\"gpu-retry\"", DASHBOARD_PAGE)
        self.assertIn("重新探测 GPU", DASHBOARD_PAGE)

    def test_no_fallback_has_no_retry_button(self):
        # 重探按钮只在 inference.showRetry 为真时渲染；showRetry 的三条件在 computed 里
        self.assertIn("const showRetry = fbCount > 0 || cooldown > 0 || (!gpuReady && backend !== 'ov-gpu')",
                      DASHBOARD_PAGE)
        self.assertIn('v-if="inference.showRetry"', DASHBOARD_PAGE)


class RetryWiringTests(unittest.TestCase):
    """重探按钮的接线与端点调用（Vue 版：api/admin.ts::retryGpu）。"""

    def test_retry_endpoint_lives_in_admin_api(self):
        self.assertIn("export function retryGpu", ADMIN_API)
        self.assertIn("/admin/gpu/retry", ADMIN_API)

    def test_overview_page_wires_retry(self):
        self.assertIn("import { adminPost, cancelTask, fetchDashboard, restoreBackup, retryGpu", DASHBOARD_PAGE)
        self.assertIn("async function onGpuRetry", DASHBOARD_PAGE)
        self.assertIn('<SubmitButton v-if="inference.showRetry"', DASHBOARD_PAGE)

    def test_ai_page_wires_retry(self):
        self.assertIn("async function onGpuRetry", AI_PAGE)
        self.assertIn("retryGpu", AI_PAGE)

    def test_polling_uses_gpu_ready_state(self):
        self.assertIn("else if (!backend && gpuReady) {", DASHBOARD_PAGE)
        self.assertIn("main = '核显 GPU 就绪'", DASHBOARD_PAGE)

    def test_polling_refreshes_diagnostics_title(self):
        self.assertIn("d.inference_last_error", DASHBOARD_PAGE)
        self.assertIn("d.inference_cooldown_seconds", DASHBOARD_PAGE)
        self.assertIn(':title="inference.title"', DASHBOARD_PAGE)


class AiPageGpuDiagTests(unittest.TestCase):
    """AI 分类页：各模型实时推理后端 + 重探入口。"""

    def test_per_model_backends_rendered(self):
        self.assertIn("inference_models", AI_PAGE)
        self.assertIn("backendText(info.backend)", AI_PAGE)
        self.assertIn("（GPU 冷却 ${cd} 秒）", AI_PAGE)
        self.assertIn("class=\"gpu-retry\"", AI_PAGE)

    def test_no_models_shows_lazy_loading_note(self):
        self.assertIn("推理模型尚未加载（懒加载：首批识别任务触发）", AI_PAGE)

    def test_backend_mapping_still_single_source(self):
        self.assertIn("Chinese-CLIP · {{ backendText(", AI_PAGE)
        self.assertIn("'ort-cpu': 'CPU（onnxruntime）'", FORMAT_TS)


class JunkOcrCpuNoteTests(unittest.TestCase):
    """图库检测页明确标注 OCR 走 CPU 子进程。"""

    def test_ocr_cpu_note_present(self):
        self.assertIn("OCR 文字广告扫描固定使用 CPU 子进程（1 GiB 内存边界设计），不占用核显 GPU",
                      JUNK_PAGE)


class ReviewRegressionTests(unittest.TestCase):
    """复审 6 项缺陷的回归护栏（Vue 版等价口径）。"""

    def test_stats_and_ai_use_admin_api(self):
        # 401 统一跳登录页：api/admin.ts 的 defaultUnauthorized 负责
        self.assertIn("/admin/login?expired=1", ADMIN_API)
        self.assertIn("fetchAnalytics", ADMIN_API)
        self.assertIn("/api/stats/analytics", ADMIN_API)
        self.assertIn("fetchAiClassify", ADMIN_API)
        self.assertIn("/admin/api/ai-classify", ADMIN_API)

    def test_ai_test_route_passes_inference_models(self):
        """复审 P1：AI 单图诊断接口必须把 inference_models 下发（/admin/api/ai-classify 的 test 分支）。"""
        admin_web = (ROOT / "app" / "admin_web.py").read_text(encoding="utf-8")
        self.assertIn("inference_models", admin_web)

    def test_server_button_condition_matches_polling_side(self):
        """复审 P2：服务端 dashboard 与前端 computed 的按钮展示口径一致。"""
        self.assertIn("const showRetry = fbCount > 0 || cooldown > 0 || (!gpuReady && backend !== 'ov-gpu')",
                      DASHBOARD_PAGE)

    def test_dockerfile_self_check_requires_the_driver_file(self):
        """复审 P3：ldd 自检前置 test -f，驱动缺失时构建立即失败而非误判成功。"""
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("test -f /usr/lib/x86_64-linux-gnu/libze_intel_gpu.so.1", dockerfile)
        literal_backslash_n = chr(92) + "n"
        bad_lines = [i + 1 for i, line in enumerate(dockerfile.splitlines()) if literal_backslash_n in line]
        self.assertEqual([], bad_lines, f"Dockerfile 含字面量反斜杠转义行：{bad_lines}")
        self.assertRegex(dockerfile, r"test -f /usr/lib/x86_64-linux-gnu/libze_intel_gpu\.so\.1 \\\n"
                                     r"    && ! ldd /usr/lib/x86_64-linux-gnu/libze_intel_gpu\.so\.1 \| grep -q \"not found\" \\")


class PortalIdleStateTests(unittest.TestCase):
    """门户推理设备行支持空闲待机文案。"""

    def test_portal_handles_gpu_ready_idle(self):
        self.assertIn("status.inference_gpu_available", PORTAL_PAGE)
        self.assertIn("核显 GPU 就绪（空闲待机）", PORTAL_PAGE)


if __name__ == "__main__":
    unittest.main()
