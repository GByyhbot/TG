import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from app import ai_classify as ai


class CpuSessionTests(unittest.TestCase):
    def test_legacy_gpu_setting_uses_bounded_cpu_session(self):
        runtime = Mock()
        with patch.dict('sys.modules', {'onnxruntime': runtime}):
            ai._create_onnx_session('model.onnx', device='gpu')
        options = runtime.SessionOptions.return_value
        self.assertEqual(options.intra_op_num_threads, 2)
        self.assertEqual(options.inter_op_num_threads, 1)
        self.assertFalse(options.enable_cpu_mem_arena)
        self.assertFalse(options.enable_mem_pattern)
        self.assertEqual(runtime.InferenceSession.call_args.kwargs['providers'], ['CPUExecutionProvider'])
        self.assertEqual(options.add_session_config_entry.call_count, 2)


class ModelCacheTests(unittest.TestCase):
    def test_idle_release_preserves_recent_session_and_reloads_expired_session(self):
        with patch.object(ai, '_create_onnx_session', side_effect=[Mock(), Mock()]):
            first = ai._clip_load(self.cfg)
            with patch.object(ai.time, 'monotonic', return_value=ai._CLIP_LAST_USED + 299):
                self.assertFalse(ai.release_idle_model())
                self.assertIs(ai._CLIP['sess'], first)
            with patch.object(ai.time, 'monotonic', return_value=ai._CLIP_LAST_USED + 301):
                self.assertTrue(ai.release_idle_model())
            self.assertIsNone(ai._CLIP['labels'])
            self.assertIsNot(ai._clip_load(self.cfg), first)

    def test_idle_release_does_not_interrupt_active_inference(self):
        entered, finish = threading.Event(), threading.Event()
        @ai._serialized_clip
        def active():
            entered.set()
            finish.wait(5)
        worker = threading.Thread(target=active)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertFalse(ai.release_idle_model(idle_seconds=0))
        finally:
            finish.set()
            worker.join(5)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.model = self.root / 'visual.onnx'
        self.model.write_bytes(b'model')
        self.labels = self.root / 'labels.npy'
        np.save(self.labels, np.eye(2, dtype=np.float32))
        self.cfg = {'labels': [{'name': 'one'}, {'name': 'two'}],
                    'model': {'model_path': str(self.model), 'labels_emb': str(self.labels)}}
        self.state = patch.object(ai, '_CLIP', dict(sess=None, labels=None, names=None, failed=False, signature=None))
        self.state.start()

    def tearDown(self):
        self.state.stop()
        self.temp.cleanup()

    def test_reuses_session_until_vectors_are_replaced(self):
        with patch.object(ai, '_create_onnx_session', side_effect=[Mock(), Mock()]) as factory:
            first = ai._clip_load(self.cfg)
            self.assertIs(ai._clip_load(self.cfg), first)
            replacement = self.root / 'next.npy'
            np.save(replacement, np.ones((2, 2), dtype=np.float32))
            os.replace(replacement, self.labels)
            self.assertIsNot(ai._clip_load(self.cfg), first)
            self.assertEqual(factory.call_count, 2)
            np.testing.assert_array_equal(ai._CLIP['labels'], np.ones((2, 2)))

    def test_recovers_when_missing_model_is_restored(self):
        self.model.unlink()
        self.assertIsNone(ai._clip_load(self.cfg))
        self.model.write_bytes(b'restored')
        with patch.object(ai, '_create_onnx_session', return_value=Mock()):
            self.assertIsNotNone(ai._clip_load(self.cfg))

    def test_rejects_invalid_vectors_before_loading_model(self):
        np.save(self.labels, np.array([[np.nan, 0], [0, 1]]))
        with patch.object(ai, '_create_onnx_session') as factory:
            self.assertIsNone(ai._clip_load(self.cfg))
            factory.assert_not_called()

    def test_failed_write_preserves_previous_vectors(self):
        previous = self.labels.read_bytes()
        def fail_save(stream, array):
            stream.write(b'incomplete')
            raise OSError('disk full')
        with patch.object(np, 'save', side_effect=fail_save):
            with self.assertRaises(OSError):
                ai._save_embeddings_atomic(self.labels, np.eye(2))
        self.assertEqual(self.labels.read_bytes(), previous)
        self.assertFalse(list(self.root.glob('.clip-labels-*')))

    def test_successful_write_replaces_complete_vectors(self):
        ai._save_embeddings_atomic(self.labels, np.ones((2, 2)))
        np.testing.assert_array_equal(np.load(self.labels), np.ones((2, 2)))
        self.assertFalse(list(self.root.glob('.clip-labels-*')))


class LabelSelectionTests(unittest.TestCase):
    def test_limits_tags_and_keeps_only_best_exclusive_label(self):
        hits, rows = ai._clip_decisions(
            ['白丝', '黑丝', 'jk', '古装'],
            [0.48, 0.46, 0.45, 0.44],
            0.40,
            max_tags=2,
            exclusive_groups=[['黑丝', '白丝']],
        )
        self.assertEqual(hits, ['白丝', 'jk'])

    def test_respects_per_label_threshold(self):
        hits, rows = ai._clip_decisions(
            ['黑丝', '古装'], [0.44, 0.43], 0.40,
            strict={'黑丝': 0.45}, max_tags=3,
        )
        self.assertEqual(hits, ['古装'])

    def test_exclusive_group_compares_margin_above_each_threshold(self):
        hits, rows = ai._clip_decisions(
            ['黑丝', '白丝'], [0.50, 0.47], 0.40,
            strict={'黑丝': 0.45, '白丝': 0.40},
            exclusive_groups=[['黑丝', '白丝']],
        )
        self.assertEqual(hits, ['白丝'])
        black = next(row for row in rows if row['tag'] == '黑丝')
        self.assertEqual(black['reason'], '被互斥规则排除')

    def test_decisions_explain_threshold_and_exclusion(self):
        hits, rows = ai._clip_decisions(
            ['白丝', '黑丝', '古装'], [0.48, 0.47, 0.39], 0.40,
            max_tags=3, exclusive_groups=[['黑丝', '白丝']],
        )
        self.assertEqual(hits, ['白丝'])
        self.assertEqual(rows[1]['reason'], '被互斥规则排除')
        self.assertEqual(rows[2]['reason'], '低于阈值')
