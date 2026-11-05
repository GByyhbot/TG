import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import junk_detect as junk
from app.db import Database


class JunkScanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root/'test.db')
        junk.reset_scan_state()
        for number in (1,2,3):
            self._add(number)
            (self.root/f'{number}.jpg').write_bytes(b'fixture')
        junk.save_scan(self.root, dict(items=[],cursor_id=99999,scanned=6567,found=50,total=6383))

    def tearDown(self):
        self.db.close();self.temp.cleanup();junk.reset_scan_state()

    def _add(self, number, phash=None):
        self.db.save_image_and_mark_processed(
            category='test', channel_key='channel', channel_title='test', message_id=number,
            message_date=None, file_path=f'{number}.jpg', sha256=str(number),
            phash=phash, dhash=None, width=1, height=1, size_bytes=1)

    def test_manual_full_scan_includes_previously_scanned_images(self):
        self.db.mark_images_scanned([1,2,3])
        with patch.object(junk,'detect_text',return_value=(0,0,[])) as ocr:
            result=junk.scan_all_images(self.db,self.root,self.root,full=True)
        self.assertEqual(ocr.call_count,3)
        self.assertEqual(result,(3,0))
        self.assertEqual((junk.SCAN_STATE['scanned'],junk.SCAN_STATE['total']),(3,3))

    def test_incremental_scan_ignores_stale_cursor_and_counts(self):
        self.db.mark_images_scanned([2,3])
        with patch.object(junk,'detect_text',return_value=(0,0,[])) as ocr:
            result=junk.scan_all_images(self.db,self.root,self.root)
        self.assertEqual(ocr.call_count,1)
        self.assertEqual(result,(1,0))
        self.assertEqual(junk.SCAN_STATE['total'],1)

    def test_empty_incremental_run_has_zero_progress(self):
        self.db.mark_images_scanned([1,2,3])
        self.assertEqual(junk.scan_all_images(self.db,self.root,self.root),(0,0))
        self.assertEqual(junk.SCAN_STATE['total'],0)

    def test_full_scan_preserves_manual_kept_decision(self):
        junk.save_scan(self.root,dict(items=[dict(id=1,status='kept',file_path='1.jpg')]))
        with patch.object(junk,'detect_text',return_value=(9,.1,['test'])):
            junk.scan_all_images(self.db,self.root,self.root,full=True)
        self.assertEqual(junk.load_scan(self.root)['items'][0]['status'],'kept')

    def test_confirmation_during_scan_is_not_overwritten(self):
        junk.save_scan(self.root,dict(items=[dict(id=1,status='pending',file_path='1.jpg')]))
        def detect(*args, **kwargs):
            junk.complete_batch(self.root)
            return 9,.1,['test']
        with patch.object(junk,'detect_text',side_effect=detect):
            junk.scan_all_images(self.db,self.root,self.root,full=True)
        self.assertEqual(junk.load_scan(self.root)['items'][0]['status'],'kept')

    def test_restart_keeps_one_run_denominator(self):
        data=dict(progress_version=2,total=10,scanned=10,scanned_at='started',finished='finished')
        result=junk.progress_state({},data)
        self.assertEqual((result['total'],result['scanned']),(10,10))
        self.assertEqual(result['finished'],'finished')

    def test_legacy_cumulative_progress_is_not_reused(self):
        result=junk.progress_state({},dict(total=6383,scanned=6567))
        self.assertEqual((result['total'],result['scanned']),(0,0))

    def test_deleted_similar_records_are_not_scanned(self):
        self.db.conn.execute("UPDATE images SET status='duplicate_similar' WHERE id=1")
        self.db.conn.commit()
        with patch.object(junk,'detect_text',return_value=(0,0,[])) as ocr:
            junk.scan_all_images(self.db,self.root,self.root,full=True)
        self.assertEqual(ocr.call_count,2)
        self.assertEqual(junk.SCAN_STATE['total'],2)

    def test_engine_unavailable_aborts_without_marking(self):
        # 引擎整体不可用(EngineUnavailable)：中止整轮，不标记任何图、不报完成，便于恢复后重试
        with patch.object(junk,'detect_text',side_effect=junk.EngineUnavailable('no engine')):
            junk.scan_all_images(self.db,self.root,self.root)
        self.assertEqual(self.db.unscanned_count(),3)
        self.assertTrue(junk.SCAN_STATE['error'])
        self.assertFalse(junk.SCAN_STATE['finished'])

    def test_one_bad_image_does_not_abort_scan(self):
        # 单张坏图/超时：标记并跳过，其余继续，全库不中断、无全局错误
        calls = {'n': 0}
        def detect(path, strict=False):
            calls['n'] += 1
            if calls['n'] == 1:
                raise RuntimeError('bad image')
            return (0, 0, [])
        with patch.object(junk,'engine_ready',return_value=True), \
             patch.object(junk,'detect_text',side_effect=detect):
            scanned, found = junk.scan_all_images(self.db,self.root,self.root,full=True)
        self.assertEqual(scanned, 3)
        self.assertEqual(found, 0)
        self.assertFalse(junk.SCAN_STATE['error'])
        self.assertTrue(junk.SCAN_STATE['finished'])
        self.assertEqual(self.db.unscanned_count(), 0)

    def test_consecutive_failures_circuit_break(self):
        # 引擎中途持续失效：连续 5 张异常即熔断，不空转整个图库
        for number in (4,5,6):
            self._add(number)
            (self.root/f'{number}.jpg').write_bytes(b'x')
        with patch.object(junk,'engine_ready',return_value=True), \
             patch.object(junk,'detect_text',side_effect=RuntimeError('engine dying')):
            junk.scan_all_images(self.db,self.root,self.root,full=True)
        self.assertTrue(junk.SCAN_STATE['error'])
        self.assertLess(junk.SCAN_STATE['scanned'], 6)

    def test_save_failure_cannot_mark_images_scanned(self):
        with patch.object(junk,'save_scan',return_value=False):
            junk.scan_all_images(self.db,self.root,self.root)
        self.assertEqual(self.db.unscanned_count(),3)
        self.assertTrue(junk.SCAN_STATE['error'])

    def test_unavailable_engine_raises_in_scan_mode(self):
        with patch.object(junk,'_load_engine',return_value=None):
            with self.assertRaises(RuntimeError):
                junk.detect_text('unused',strict=True)

    def test_interrupted_run_is_not_reported_completed(self):
        result=junk.progress_state({},dict(progress_version=2,total=3,scanned=1,finished=''))
        self.assertTrue(result['error'])
