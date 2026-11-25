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
