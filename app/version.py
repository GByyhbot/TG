"""Build identity without exposing environment configuration."""
import json
from pathlib import Path


def build_info():
    try:
        data = json.loads(Path(__file__).with_name('build_info.json').read_text(encoding='utf-8'))
        return {k: data.get(k, '') for k in ('release', 'created_at')}
    except (OSError, ValueError):
        return {'release': '2026.09.12-improved', 'created_at': ''}
