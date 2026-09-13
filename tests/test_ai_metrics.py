import tempfile
import unittest
from pathlib import Path

from app import ai_metrics


class MetricsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_records_and_summarizes_runs(self):
        ai_metrics.record(self.root, {'scanned': 10, 'failures': 1, 'no_hits': 2,
                                      'vlm_calls': 3, 'avg_ms': 500, 'p95_ms': 700,
                                      'peak_memory': 123})
        ai_metrics.record(self.root, {'scanned': 30, 'failures': 0, 'no_hits': 4,
                                      'vlm_calls': 1, 'avg_ms': 300, 'p95_ms': 600,
                                      'peak_memory': 456})
        result = ai_metrics.summary(self.root)
        self.assertEqual(result['runs'], 2)
        self.assertEqual(result['scanned'], 40)
        self.assertEqual(result['failures'], 1)
        self.assertEqual(result['avg_ms'], 350)
        self.assertEqual(result['peak_memory'], 456)
