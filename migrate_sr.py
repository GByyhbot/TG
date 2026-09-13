"""Run the same review migration used at application startup."""
import json
import sys
from pathlib import Path
from app.migrations import migrate_review

if __name__ == '__main__':
    data = Path(sys.argv[1] if len(sys.argv) > 1 else '/data')
    target = data / 'collector.db'
    if not target.is_file():
        raise SystemExit('collector.db does not exist')
    print(json.dumps(migrate_review(target), ensure_ascii=False))
