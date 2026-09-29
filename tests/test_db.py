import tempfile
import unittest
from pathlib import Path

from app.db import Database


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / 'collector.db')

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_updates_report_only_the_current_statement(self):
        self.db.insert_image('category', 'channel', 'title', 1, None,
                             'one.jpg', 'sha-one', None, 1, 1, 1)
        image_id = self.db.conn.execute('SELECT id FROM images').fetchone()[0]
        self.assertTrue(self.db.set_favorite(image_id, True))
        self.assertFalse(self.db.set_favorite(image_id + 100, True))
        self.assertEqual(self.db.reset_ai_classify(), 1)
        self.db.conn.execute("UPDATE images SET status='duplicate_similar'")
        self.db.conn.commit()
        self.assertEqual(self.db.reset_ai_classify(), 0)

    def test_ai_reset_preserves_non_ai_tags(self):
        self.db.insert_image('category', 'channel', 'title', 1, None,
                             'one.jpg', 'sha-one', None, 1, 1, 1)
        image_id = self.db.conn.execute('SELECT id FROM images').fetchone()[0]
        self.db.conn.execute(
            "UPDATE images SET tags='黑丝,精选,人工', ai_scanned=1 WHERE id=?",
            (image_id,),
        )
        self.db.conn.commit()
        self.assertEqual(self.db.reset_ai_classify(['黑丝', '白丝']), 1)
        row = self.db.conn.execute(
            'SELECT tags, ai_scanned FROM images WHERE id=?', (image_id,)
        ).fetchone()
        self.assertEqual(row['tags'], '精选,人工')
        self.assertEqual(row['ai_scanned'], 0)

    def test_errors_are_retriable(self):
        self.db.mark_processed('channel', 1, 'error', 'network')
        self.assertFalse(self.db.is_processed('channel', 1))
        self.db.mark_processed('channel', 1, 'skipped', 'invalid')
        self.assertTrue(self.db.is_processed('channel', 1))

    def test_phash_candidates_include_near_hash(self):
        self.db.insert_image(
            'category', 'channel', 'title', 1, None, 'one.jpg',
            'sha-one', '0123456789abcdef', 1, 1, 1,
        )
        candidates = list(
            self.db.phash_candidates('0123456789abcdee', threshold=5)
        )
        self.assertIn('0123456789abcdef', candidates)

    def test_history_cursor_only_moves_forward(self):
        self.assertEqual(self.db.history_cursor('channel'), 0)
        self.db.update_history_cursor('channel', 20)
        self.db.update_history_cursor('channel', 10)
        self.assertEqual(self.db.history_cursor('channel'), 20)

    def test_saving_image_and_processed_status_is_atomic(self):
        self.db.save_image_and_mark_processed(
            category='category',
            channel_key='channel',
            channel_title='频道',
            message_id=9,
            message_date=None,
            file_path='category/image.jpg',
            sha256='sha-nine',
            dhash=None,
            phash='0123456789abcdef',
            width=100,
            height=200,
            size_bytes=300,
        )
        self.assertTrue(self.db.is_processed('channel', 9))
        self.assertTrue(self.db.sha_exists('sha-nine'))
        self.assertEqual(self.db.last_image()['file_path'], 'category/image.jpg')

    def test_online_backup_contains_schema_and_data(self):
        self.db.mark_processed('channel', 4, 'skipped', 'test')
        backup_path = Path(self.temp.name) / 'backup.db'
        self.db.backup_to(backup_path)

        backup = Database(backup_path)
        try:
            self.assertTrue(backup.is_processed('channel', 4))
            self.assertTrue(backup.integrity_check())
        finally:
            backup.close()

    def test_missing_file_record_becomes_retriable(self):
        self.db.save_image_and_mark_processed(
            category='category',
            channel_key='channel',
            channel_title='频道',
            message_id=10,
            message_date=None,
            file_path='category/missing.jpg',
            sha256='sha-missing',
            dhash=None,
            phash=None,
            width=100,
            height=100,
            size_bytes=10,
        )
        row = self.db.image_records_after(0, 1)[0]
        self.db.mark_image_missing(
            row['id'],
            row['channel_key'],
            row['message_id'],
        )

        self.assertFalse(self.db.sha_exists('sha-missing'))
        self.assertFalse(self.db.is_processed('channel', 10))

    def test_missing_orphan_does_not_create_unretryable_error(self):
        self.db.insert_orphan(
            category='legacy', channel_key='orphan-legacy', channel_title='legacy',
            message_id=99, file_path='legacy/a.jpg', sha256='orphan-sha',
            phash=None, width=100, height=100, size_bytes=10,
            created_at='2026-01-01 00:00:00',
        )
        row = self.db.conn.execute(
            "SELECT id FROM images WHERE channel_key='orphan-legacy' AND message_id=99"
        ).fetchone()
        self.assertTrue(self.db.mark_image_missing(row['id'], 'orphan-legacy', 99))
        self.assertEqual(
            self.db.conn.execute(
                "SELECT count(*) FROM processed WHERE channel_key='orphan-legacy'"
            ).fetchone()[0],
            0,
        )

    def test_cleanup_orphan_errors_preserves_real_download_errors(self):
        self.db.mark_processed('orphan-old', 1, 'error', 'library file missing')
        self.db.mark_processed('real-channel', 2, 'error', 'library file missing')
        self.assertEqual(self.db.cleanup_orphan_missing_errors(), 1)
        rows = self.db.recent_errors(10)
        self.assertEqual([(r['channel_key'], r['message_id']) for r in rows], [('real-channel', 2)])

    def test_cleanup_claim_can_be_recovered_or_completed(self):
        self.db.insert_image('category', 'channel', 'title', 1, None,
                             'one.jpg', 'sha-one', None, 1, 1, 1)
        image_id = self.db.conn.execute('SELECT id FROM images').fetchone()['id']
        self.assertTrue(self.db.claim_cleanup_image(image_id))
        self.assertFalse(self.db.claim_cleanup_image(image_id))
        self.assertEqual(self.db.cleanup_pending_rows()[0]['id'], image_id)
        self.db.release_cleanup_image(image_id)
        self.assertEqual(self.db.count_active_images(), 1)
        self.assertTrue(self.db.claim_cleanup_image(image_id))
        self.db.delete_image_record(image_id)
        self.assertEqual(self.db.cleanup_pending_rows(), [])

    def test_recent_errors_can_filter_active_channels_before_limit(self):
        self.db.mark_processed('active-channel', 1, 'error', 'active failure')
        for message_id in range(2, 12):
            self.db.mark_processed('removed-channel', message_id, 'error', 'old failure')

        rows = self.db.recent_errors(1, channel_keys=['active-channel'])

        self.assertEqual(
            [(row['channel_key'], row['message_id']) for row in rows],
            [('active-channel', 1)],
        )

    def test_recent_errors_with_no_active_channels_returns_empty(self):
        self.db.mark_processed('removed-channel', 1, 'error', 'old failure')
        self.assertEqual(self.db.recent_errors(20, channel_keys=[]), [])

    def test_gallery_tag_filter_uses_exact_normalized_tags(self):
        self.db.insert_image('category', 'channel', 'title', 1, None,
                             'one.jpg', 'sha-one', None, 1, 1, 1)
        self.db.insert_image('category', 'channel', 'title', 2, None,
                             'two.jpg', 'sha-two', None, 1, 1, 1)
        rows = self.db.conn.execute('SELECT id FROM images ORDER BY id').fetchall()
        self.db.set_tags(rows[0]['id'], 'jk', source='manual')
        self.db.set_tags(rows[1]['id'], 'jklike', source='manual')

        items, total = self.db.gallery_query(tag='jk')

        self.assertEqual(total, 1)
        self.assertEqual([item['id'] for item in items], [rows[0]['id']])

    def test_database_open_backfills_legacy_tag_sources(self):
        self.db.insert_image('category', 'channel', 'title', 1, None,
                             'one.jpg', 'sha-one', None, 1, 1, 1)
        image_id = self.db.conn.execute('SELECT id FROM images').fetchone()['id']
        self.db.conn.execute("UPDATE images SET tags='旧标签,精选' WHERE id=?", (image_id,))
        self.db.conn.commit()
        path = self.db.path
        self.db.close()

        self.db = Database(path)

        sources = self.db.conn.execute(
            'SELECT tag,source FROM image_tag_sources WHERE image_id=? ORDER BY tag',
            (image_id,),
        ).fetchall()
        self.assertEqual([(row['tag'], row['source']) for row in sources],
                         [('旧标签', 'legacy'), ('精选', 'legacy')])

    def test_manual_add_does_not_erase_ai_or_rule_tags(self):
        self.db.insert_image('category', 'channel', 'title', 1, None,
                             'one.jpg', 'sha-one', None, 1, 1, 1)
        image_id = self.db.conn.execute('SELECT id FROM images').fetchone()['id']
        self.db.set_tags(image_id, '黑丝', source='ai')
        self.db.set_tags(image_id, '精选', source='rule')
        merged = self.db.set_tags(image_id, '人工', source='manual')
        self.assertEqual(set(merged), {'黑丝', '精选', '人工'})
        self.assertEqual(set(self.db.get_image_full(image_id)['tags'].split(',')),
                         {'黑丝', '精选', '人工'})
        # 再次手动设置只替换 manual 来源，不影响 ai/rule
        self.db.set_tags(image_id, '人工2', source='manual')
        self.assertEqual(set(self.db.get_image_full(image_id)['tags'].split(',')),
                         {'黑丝', '精选', '人工2'})

    def test_manual_first_write_backfills_cached_tags_as_legacy(self):
        # 老图 tags 缓存有标签、来源表为空：manual 首次写入应把缓存兜底为 legacy 而非抹掉
        self.db.insert_image('category', 'channel', 'title', 2, None,
                             'two.jpg', 'sha-two', None, 1, 1, 1)
        image_id = self.db.conn.execute("SELECT id FROM images WHERE file_path='two.jpg'").fetchone()['id']
        self.db.conn.execute("UPDATE images SET tags='历史标签' WHERE id=?", (image_id,))
        self.db.conn.commit()
        merged = self.db.set_tags(image_id, '新标签', source='manual')
        self.assertEqual(set(merged), {'历史标签', '新标签'})
