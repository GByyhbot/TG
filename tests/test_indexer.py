import json
import tempfile
import unittest
from pathlib import Path

from app.indexer import LibraryIndexer


class LibraryIndexerTests(unittest.TestCase):

    def test_filesystem_stats_match_actual_supported_images(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = root / 'first'
            second = root / 'second'
            hidden = root / '.hidden'
            nested = first / 'nested'
            for folder in (first, second, hidden, nested):
                folder.mkdir(parents=True, exist_ok=True)

            (first / 'one.jpg').write_bytes(b'a' * 10)
            (first / 'two.PNG').write_bytes(b'b' * 20)
            (first / 'notes.txt').write_bytes(b'ignored')
            (nested / 'nested.jpg').write_bytes(b'ignored')
            (hidden / 'hidden.jpg').write_bytes(b'ignored')
            (second / 'three.webp').write_bytes(b'c' * 30)
            (root / 'root.jpg').write_bytes(b'ignored')

            data = LibraryIndexer(root).scan_filesystem()

            self.assertEqual(list(data['categories']), ['first', 'second'])
            self.assertEqual(data['categories']['first']['count'], 2)
            self.assertEqual(data['categories']['first']['size'], 30)
            self.assertEqual(data['categories']['second']['count'], 1)
            self.assertEqual(data['categories']['second']['size'], 30)
            self.assertEqual(data['total']['count'], 3)
            self.assertEqual(data['total']['size'], 60)

    def test_database_index_is_written_atomically(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            indexer = LibraryIndexer(Path(temp_dir))
            data = indexer.save_from_database([
                {'category': 'one', 'count': 2, 'bytes': 1024},
                {'category': 'two', 'count': 3, 'bytes': 2048},
            ])

            saved = json.loads(indexer.index_file.read_text(encoding='utf-8'))
            self.assertEqual(data['total']['count'], 5)
            self.assertEqual(saved['total']['size'], 3072)
            self.assertFalse(
                indexer.index_file.with_suffix('.json.tmp').exists()
            )
