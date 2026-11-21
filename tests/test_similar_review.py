import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app.db import Database
from app import similar_review as review

class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.db=Database(self.root/'collector.db')
        for n in (1,2):
            self.db.save_image_and_mark_processed(
                category='test',channel_key='c',channel_title='c',message_id=n,
                message_date=None,file_path=f'{n}.jpg',sha256=str(n),
                phash='0000000000000000',dhash=None,width=1,height=1,size_bytes=1)
            (self.root/f'{n}.jpg').write_bytes(b'original')
        review.save_candidates(self.root,[(1,2,19,19)])
    def tearDown(self):
        review.close_cached_connections()
        self.db.close();self.tmp.cleanup()
    def test_review_moves_and_restores_without_losing_hashes(self):
        review.decide(self.db,self.root,self.root,1,'recycle')
        self.assertFalse((self.root/'1.jpg').exists())
        self.assertEqual(self.db.count_active_images(),1)
        self.assertTrue(self.db.sha_exists('1'))
        review.decide(self.db,self.root,self.root,1,'restore')
        self.assertEqual((self.root/'1.jpg').read_bytes(),b'original')
        self.assertEqual(self.db.count_active_images(),2)
    def test_missing_keeper_prevents_recycle(self):
        (self.root/'2.jpg').unlink()
        with self.assertRaises(ValueError):review.decide(self.db,self.root,self.root,1,'recycle')
        self.assertTrue((self.root/'1.jpg').exists())
    def test_failed_move_preserves_original(self):
        with patch.object(review.os,'replace',side_effect=OSError('busy')):
            with self.assertRaises(OSError):review.recycle(self.db,self.root,self.root,1)
        self.assertEqual(self.db.count_active_images(),2)
        self.assertTrue((self.root/'1.jpg').exists())
    def test_expiry_retains_dedup_record(self):
        review.recycle(self.db,self.root,self.root,1)
        review.maintain(self.db,self.root,self.root,now=review.time.time()+8*86400)
        self.assertFalse((self.root/'recycle-bin/1/original').exists())
        self.assertTrue(self.db.sha_exists('1'))
        self.assertEqual(review.list_items(self.root,'trash'),[])
    def test_interrupted_move_reconciled(self):
        review.recycle(self.db,self.root,self.root,1)
        self.db.conn.execute("UPDATE images SET status='active' WHERE id=1");self.db.conn.commit()
        with review.connect(self.root) as con:con.execute("UPDATE trash SET state='moving'")
        review.maintain(self.db,self.root,self.root)
        self.assertEqual(self.db.get_image_full(1)['status'],'trashed')
    def test_path_escape_rejected(self):
        with self.assertRaises(ValueError):review.paths(self.root,self.root,1,'../escape')


    def test_cross_device_move_and_restore(self):
        import errno
        real = review.os.replace
        def replace(a,b):
            if Path(a).name != 'original.partial' and Path(a).name != '1.jpg.partial':
                raise OSError(errno.EXDEV, 'cross-device')
            return real(a,b)
        with patch.object(review.os,'replace',side_effect=replace):
            review.recycle(self.db,self.root,self.root,1)
            review.restore(self.db,self.root,self.root,1)
        self.assertEqual((self.root/'1.jpg').read_bytes(),b'original')

    def test_ai_reset_keeps_same_named_manual_tag(self):
        self.db.set_tags(1,'黑丝',source='manual')
        self.db.set_tags(1,'黑丝,白丝',source='ai')
        self.db.reset_ai_classify(['黑丝','白丝'])
        self.assertEqual(self.db.get_image_full(1)['tags'],'黑丝')

    def test_rule_replacement_does_not_erase_manual_tags(self):
        self.db.set_tags(1,'人工',source='manual')
        self.db.set_tags(1,'旧规则',source='rule')
        self.db.set_tags(1,'新规则',source='rule')
        self.assertEqual(set(self.db.get_image_full(1)['tags'].split(',')),{'人工','新规则'})

    def test_ai_start_requires_explicit_enable_marker(self):
        import ast
        tree=ast.parse((Path(__file__).parents[1]/'app/main.py').read_text(encoding='utf-8-sig'))
        names={'ai_classify_paused','set_ai_classify_paused'}
        functions=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
        env={'AI_CLASSIFY_PAUSE_FILE':self.root/'.paused','AI_CLASSIFY_ENABLE_FILE':self.root/'.enabled'}
        exec(compile(ast.Module(body=functions,type_ignores=[]),'main.py','exec'),env)
        self.assertTrue(env['ai_classify_paused']())
        env['set_ai_classify_paused'](False)
        self.assertFalse(env['ai_classify_paused']())
        env['set_ai_classify_paused'](True)
        self.assertTrue(env['ai_classify_paused']())
        env['AI_CLASSIFY_PAUSE_FILE'].unlink()
        self.assertTrue(env['ai_classify_paused']())
