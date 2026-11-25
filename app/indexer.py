import logging
import os
from pathlib import Path


log = logging.getLogger("indexer")

IMAGE_EXTENSIONS = frozenset({
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".gif",
    ".bmp",
})


class LibraryIndexer:
    def __init__(self, library_dir: Path):
        self.library_dir = Path(library_dir)

    def scan_filesystem(self):
        """Return actual first-level image counts and sizes from the library."""
        data = {
            "total": {
                "count": 0,
                "size": 0,
            },
            "categories": {},
        }

        with os.scandir(self.library_dir) as entries:
            category_names = sorted(
                entry.name
                for entry in entries
                if not entry.name.startswith(".") and entry.is_dir()
            )

        for category in category_names:
            folder = self.library_dir / category
            count = 0
            size = 0

            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        try:
                            if not entry.is_file():
                                continue
                            if Path(entry.name).suffix.lower() not in IMAGE_EXTENSIONS:
                                continue
                            size += entry.stat().st_size
                            count += 1
                        except OSError:
                            # 文件可能在扫描期间被移动或删除。
                            continue
            except OSError:
                log.warning("无法扫描图库分类: %s", folder, exc_info=True)

            data["categories"][category] = {
                "count": count,
                "size": size,
                "size_mb": round(size / 1024 / 1024, 2),
            }
            data["total"]["count"] += count
            data["total"]["size"] += size

        data["total"]["size_mb"] = round(
            data["total"]["size"] / 1024 / 1024,
            2,
        )
        return data

