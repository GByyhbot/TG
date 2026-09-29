import sys
import unittest
from unittest.mock import patch, Mock

from app.ocr_runtime import OCRClient, EngineUnavailable


ECHO = [sys.executable, '-u', '-c',
        'import sys,json; [(print(json.dumps({"result":json.loads(s)["path"]}),flush=True)) for s in sys.stdin]']


class OCRProcessTests(unittest.TestCase):
    def test_worker_is_reused_and_idle_release_reaps_it(self):
        client = OCRClient(ECHO)
        try:
            self.assertEqual(client.request('first', timeout=5), 'first')
            process = client.process
            self.assertEqual(client.request('second', timeout=5), 'second')
            self.assertIs(client.process, process)
            client.release_idle(0)
            self.assertIsNotNone(process.poll())
            self.assertIsNone(client.process)
        finally:
            client.stop()

    def test_timeout_kills_worker_and_next_request_recovers(self):
        client = OCRClient([sys.executable, '-u', '-c', 'import time; time.sleep(60)'])
        try:
            with self.assertRaisesRegex(EngineUnavailable, '超时'):
                client.request('hang', timeout=.1)
            self.assertIsNone(client.process)
            client.command = ECHO
            self.assertEqual(client.request('recovered', timeout=5), 'recovered')
        finally:
            client.stop()

    def test_worker_crash_is_reported_and_reaped(self):
        client = OCRClient([sys.executable, '-c', 'raise SystemExit(2)'])
        try:
            with self.assertRaises(EngineUnavailable):
                client.request(timeout=5)
            self.assertIsNone(client.process)
        finally:
            client.stop()

    def test_model_switch_releases_other_family(self):
        from app import model_runtime, ai_classify, nude_detect
        with patch.object(ai_classify, 'release_idle_model') as clip, \
             patch.object(nude_detect, 'release_model') as nude, \
             patch('app.ocr_runtime.CLIENT.stop') as ocr:
            with model_runtime.LOCK:
                model_runtime.select('ocr')
                clip.assert_called_once_with(0)
                nude.assert_called_once()
                model_runtime.select('clip')
                ocr.assert_called_once()
