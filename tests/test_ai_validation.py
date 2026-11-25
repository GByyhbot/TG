import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import ai_validation


class FakeDB:
    def __init__(self):
        self.rows = [
            {'id': 1, 'file_path': 'a.jpg', 'tags': '黑丝', 'status': 'active'},
            {'id': 2, 'file_path': 'b.jpg', 'tags': '白丝', 'status': 'active'},
            {'id': 3, 'file_path': 'c.jpg', 'tags': '', 'status': 'active'},
        ]

    def iter_validation_rows(self, batch=1000):
        # 与 Database.iter_validation_rows 同一契约：只给 id/file_path/tags，
        # active 过滤在这一层做完（真实现交给 SQL）。
        for row in self.rows:
            if row['status'] == 'active':
                yield {k: row[k] for k in ('id', 'file_path', 'tags')}


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_candidates_require_human_review(self):
        result = ai_validation.generate_candidates(FakeDB(), ['黑丝'], self.root, per_kind=2)
        self.assertEqual(result['total'], 3)
        self.assertEqual(result['reviewed'], 0)
        item = ai_validation.next_item(ai_validation.load(self.root))
        ai_validation.review(self.root, item['label'], item['image_id'], True)
        self.assertEqual(ai_validation.summary(ai_validation.load(self.root))['reviewed'], 1)
        stats = ai_validation.summary(ai_validation.load(self.root))['label_stats'][0]
        self.assertEqual(stats['reviewed'], 1)

    def test_next_item_can_skip_and_wrap(self):
        ai_validation.generate_candidates(FakeDB(), ['黑丝'], self.root, per_kind=2)
        data = ai_validation.load(self.root)
        first = ai_validation.next_item(data, '黑丝')
        second = ai_validation.next_item(data, '黑丝', after_id=first['image_id'])
        self.assertNotEqual(first['image_id'], second['image_id'])

    def test_next_round_appends_candidates_and_preserves_reviews(self):
        db = FakeDB()
        ai_validation.generate_candidates(db, ['黑丝'], self.root, per_kind=1)
        first_data = ai_validation.load(self.root)
        first_item = first_data['items'][0]
        ai_validation.review(self.root, first_item['label'], first_item['image_id'], True)
        first_total = len(first_data['items'])
        db.rows.extend([
            {'id': 4, 'file_path': 'd.jpg', 'tags': '黑丝', 'status': 'active'},
            {'id': 5, 'file_path': 'e.jpg', 'tags': '', 'status': 'active'},
            {'id': 6, 'file_path': 'f.jpg', 'tags': '', 'status': 'active'},
        ])
        result = ai_validation.generate_candidates(db, ['黑丝'], self.root, per_kind=1)
        merged = ai_validation.load(self.root)
        saved = next(x for x in merged['items'] if x['image_id'] == first_item['image_id'])
        self.assertGreater(result['total'], first_total)
        self.assertTrue(saved['reviewed'])
        self.assertTrue(saved['expected'])
        self.assertEqual(result['rounds'], 2)

    def test_metric_recommendation_requires_enough_balanced_samples(self):
        items = []
        for index in range(10):
            items.append({'label': '测试', 'image_id': index, 'reviewed': True, 'expected': True, 'score': 0.8})
            items.append({'label': '测试', 'image_id': index + 100, 'reviewed': True, 'expected': False, 'score': 0.2})
        metric = {'label': '测试', 'samples': 20, 'positive': 10, 'negative': 10,
                  'precision': 0.0, 'recall': 0.0, 'f1': 0.0,
                  'threshold': 0.9, 'suggested_threshold': 0.5}
        summary = ai_validation.summary({'items': items, 'metrics': [metric]})
        self.assertEqual(summary['metrics'][0]['recommendation'], 'apply')
        self.assertEqual(summary['metrics'][0]['suggested_f1'], 1.0)
        self.assertEqual(summary['metrics'][0]['suggested_f05'], 1.0)
        self.assertEqual(summary['applicable_thresholds'], 1)

    def test_metric_rejects_threshold_below_precision_target(self):
        items = []
        for index in range(10):
            items.append({'label': '测试', 'image_id': index, 'reviewed': True, 'expected': True, 'score': 0.8})
            items.append({'label': '测试', 'image_id': index + 100, 'reviewed': True, 'expected': False, 'score': 0.9 if index < 4 else 0.2})
        metric = {'label': '测试', 'samples': 20, 'positive': 10, 'negative': 10,
                  'threshold': 0.95, 'suggested_threshold': 0.5}
        result = ai_validation.summary({'items': items, 'metrics': [metric]})['metrics'][0]
        self.assertEqual(result['recommendation'], 'keep')
        self.assertLess(result['suggested_precision'], 0.8)

    def test_evaluation_merge_preserves_new_human_review(self):
        ai_validation.generate_candidates(FakeDB(), ['黑丝'], self.root, per_kind=2)
        data = ai_validation.load(self.root)
        item = data['items'][0]
        ai_validation.review(self.root, item['label'], item['image_id'], True)
        ai_validation._save_evaluation(
            self.root, [{'label': '黑丝', 'f1': 0.5}],
            {(item['label'], item['image_id']): 0.72},
        )
        merged = ai_validation.load(self.root)
        saved = next(x for x in merged['items'] if x['image_id'] == item['image_id'])
        self.assertTrue(saved['reviewed'])
        self.assertTrue(saved['expected'])
        self.assertEqual(saved['score'], 0.72)

    def test_threshold_search_finds_separating_score(self):
        threshold = ai_validation._best_threshold([(0.8, True), (0.7, True), (0.3, False)], 0.5)
        self.assertEqual(threshold, 0.5)  # 少于 5 个真阳性时不自动调阈值

    def test_threshold_search_prefers_f05_with_precision_floor(self):
        rows = [(0.9 - i * 0.01, True) for i in range(10)]
        rows += [(0.85, False), (0.84, False)] + [(0.2, False)] * 8
        threshold = ai_validation._best_threshold(rows, 0.95)
        stats = ai_validation._threshold_stats(rows, threshold)
        self.assertGreaterEqual(stats['precision'], 0.8)
        self.assertGreaterEqual(stats['recall'], 0.25)
        self.assertGreaterEqual(stats['tp'], 5)

    def test_stratified_candidates_store_scores_and_sources(self):
        db = FakeDB()
        db.rows.extend([
            {'id': 4, 'file_path': 'd.jpg', 'tags': '黑丝', 'status': 'active'},
            {'id': 5, 'file_path': 'e.jpg', 'tags': '', 'status': 'active'},
            {'id': 6, 'file_path': 'f.jpg', 'tags': '', 'status': 'active'},
        ])
        library = self.root / 'library'
        library.mkdir()
        for row in db.rows:
            (library / row['file_path']).write_bytes(b'image')

        def analyze(path, cfg):
            score = {'a.jpg': 0.9, 'b.jpg': 0.51, 'c.jpg': 0.49,
                     'd.jpg': 0.8, 'e.jpg': 0.45, 'f.jpg': 0.1}[path.name]
            return {'ok': True, 'scores': [{'tag': '黑丝', 'score': score}]}

        cfg = {'model': {'threshold': 0.5, 'strict_thresholds': {'黑丝': 0.5}}}
        with patch.object(ai_validation.ai_classify, 'clip_analyze', side_effect=analyze):
            result = ai_validation.generate_stratified_candidates(
                db, ['黑丝'], self.root, library, cfg, per_label=3,
            )
        items = ai_validation.load(self.root)['items']
        self.assertEqual(result['pending'], 3)
        self.assertTrue(all(item['score'] is not None for item in items))
        self.assertTrue({item['source'] for item in items} <= {
            'high_score_candidate', 'boundary_candidate',
            'hard_negative_candidate', 'discovery_candidate',
        })
        self.assertEqual(result['generation']['added'], 3)
