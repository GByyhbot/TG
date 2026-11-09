import os
import tempfile
import unittest

from app.channel_guard import (
    classify_error,
    load_failures,
    prune_candidates,
    prune_dead_sources,
    record_failure,
    record_success,
    save_failures,
)


class FailureCounterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data_dir = self.temp.name

    def tearDown(self):
        self.temp.cleanup()

    def test_record_failure_increments(self):
        self.assertEqual(record_failure(self.data_dir, "@a", "err1"), 1)
        self.assertEqual(record_failure(self.data_dir, "@a", "err2"), 2)
        counters = load_failures(self.data_dir)
        self.assertEqual(counters["@a"]["count"], 2)
        self.assertEqual(counters["@a"]["last_error"], "err2")

    def test_record_success_clears(self):
        record_failure(self.data_dir, "@a", "err")
        record_failure(self.data_dir, 123, "err")
        record_success(self.data_dir, "@a")
        counters = load_failures(self.data_dir)
        self.assertNotIn("@a", counters)
        self.assertIn("123", counters)

    def test_missing_file_is_empty(self):
        self.assertEqual(load_failures(self.data_dir), {})

    def test_save_and_load_roundtrip(self):
        save_failures(self.data_dir, {"@x": {"count": 3, "last_error": "e", "last_at": "t"}})
        self.assertEqual(load_failures(self.data_dir)["@x"]["count"], 3)

    def test_prune_candidates_threshold(self):
        save_failures(self.data_dir, {
            "@a": {"count": 3},
            "@b": {"count": 2},
            "1635010013": {"count": 5},
        })
        self.assertEqual(prune_candidates(load_failures(self.data_dir), 3), ["1635010013", "@a"])


class PruneDeadSourcesTests(unittest.TestCase):
    def base_config(self):
        return {
            "channels": [
                {"name": "组一", "category": "c1", "enabled": True, "sources": ["@keep", "@dead"]},
                {"name": "组二", "category": "c2", "enabled": True, "sources": ["@dead"]},
                {"name": "组三", "category": "c3", "enabled": True, "sources": ["@ok"]},
                {"name": "停用组", "category": "c4", "enabled": False, "sources": [1635010013]},
            ],
            "download": {"min_width": 500},
        }

    def test_removes_from_all_groups_and_disables_empty(self):
        # 候选为归一化后的键（解析失败日志形态，无 @ 前缀）
        new_cfg, removed, disabled = prune_dead_sources(self.base_config(), ["dead"])
        self.assertEqual(removed, ["@dead"])
        self.assertEqual(disabled, ["组二"])
        self.assertEqual(disabled, ["组二"])
        groups = new_cfg["channels"]
        self.assertEqual(groups[0]["sources"], ["@keep"])
        self.assertEqual(groups[1]["sources"], [])
        self.assertFalse(groups[1]["enabled"])
        self.assertTrue(groups[0]["enabled"])
        self.assertTrue(groups[2]["enabled"])

    def test_int_source_matched_by_str(self):
        new_cfg, removed, disabled = prune_dead_sources(self.base_config(), [1635010013])
        self.assertEqual(removed, ["1635010013"])
        self.assertEqual(disabled, [])
        self.assertEqual(new_cfg["channels"][3]["sources"], [])

    def test_at_prefixed_config_matched_by_normalized_candidate(self):
        # 配置原文含 @（YAML 形态），候选是归一化键（无 @）——实际生产踩过的坑
        new_cfg, removed, disabled = prune_dead_sources(self.base_config(), ["dead"])
        self.assertEqual(removed, ["@dead"])
        self.assertEqual(disabled, ["组二"])
        self.assertEqual(new_cfg["channels"][0]["sources"], ["@keep"])
        self.assertEqual(new_cfg["channels"][1]["sources"], [])
        self.assertFalse(new_cfg["channels"][1]["enabled"])

    def test_original_config_untouched(self):
        cfg = self.base_config()
        prune_dead_sources(cfg, ["@dead"])
        self.assertEqual(cfg["channels"][0]["sources"], ["@keep", "@dead"])
        self.assertTrue(cfg["channels"][1]["enabled"])

    def test_other_fields_untouched(self):
        new_cfg, _, _ = prune_dead_sources(self.base_config(), ["@dead"])
        self.assertEqual(new_cfg["download"], {"min_width": 500})

    def test_no_dead_sources_no_change(self):
        new_cfg, removed, disabled = prune_dead_sources(self.base_config(), [])
        self.assertEqual(removed, [])
        self.assertEqual(disabled, [])
        self.assertEqual(new_cfg, self.base_config())


class ClassifyErrorTests(unittest.TestCase):
    def test_hard_errors(self):
        class ChannelPrivateError(Exception):
            pass

        self.assertEqual(classify_error(ChannelPrivateError("private")), "hard")
        self.assertEqual(classify_error(ValueError("Cannot find any entity corresponding to 'x'")), "hard")

    def test_transient_errors(self):
        class FloodWaitError(Exception):
            pass

        self.assertEqual(classify_error(FloodWaitError("wait 3")), "transient")
        self.assertEqual(classify_error(TimeoutError("t")), "transient")

    def test_unknown(self):
        self.assertEqual(classify_error(RuntimeError("whatever")), "unknown")


class UpdateConfigIntegrationTests(unittest.TestCase):
    """经 AdminServer._update_config 真实写回路径验证 prune（备份/回验/热更回调）。"""

    def test_prune_via_update_config(self):
        import asyncio

        import yaml

        from app.admin import AdminServer

        temp = tempfile.TemporaryDirectory()
        try:
            config_path = os.path.join(temp.name, "config.yaml")
            data = {
                "channels": [
                    {"name": "组一", "category": "c1", "enabled": True, "sources": ["@keep", "@dead"]},
                    {"name": "组二", "category": "c2", "enabled": True, "sources": ["@dead"]},
                ],
            }
            with open(config_path, "w", encoding="utf-8") as f:
                yaml.safe_dump(data, f, allow_unicode=True)

            reloaded = {}

            async def reload_callback(channels):
                # 与生产 apply_runtime_config 一致：None 时从磁盘重读
                if channels is None:
                    channels = yaml.safe_load(open(config_path, encoding="utf-8")).get("channels")
                reloaded["channels"] = channels

            async def scenario():
                loop = asyncio.get_running_loop()
                server = AdminServer(
                    {"enabled": True},
                    config_path,
                    temp.name,
                    loop,
                    reload_callback,
                    lambda: {},
                    lambda *a, **k: None,
                )

                def mutator(config):
                    # 与生产 mutator 一致：就地替换 channels（_update_config 忽略返回值）；
                    # 候选传归一化键（生产中来自解析失败计数）
                    new_cfg, _, _ = prune_dead_sources(config, ["dead"])
                    config["channels"] = new_cfg["channels"]

                await asyncio.to_thread(server._update_config, mutator)

            asyncio.run(scenario())

            final = yaml.safe_load(open(config_path, encoding="utf-8"))
            self.assertEqual(final["channels"][0]["sources"], ["@keep"])
            self.assertEqual(final["channels"][1]["sources"], [])
            self.assertFalse(final["channels"][1]["enabled"])
            # 备份已生成
            backup_dir = os.path.join(temp.name, "config-backups")
            self.assertGreaterEqual(len(os.listdir(backup_dir)), 1)
            # 热更回调收到新频道表
            self.assertEqual(len(reloaded["channels"]), 2)
            self.assertEqual(reloaded["channels"][0]["sources"], ["@keep"])
        finally:
            temp.cleanup()


if __name__ == "__main__":
    unittest.main()
