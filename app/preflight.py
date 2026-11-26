"""Validate migrations against online backups, never the live database."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

from .db import Database


def snapshot(source, target):
    with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as src:
        with closing(sqlite3.connect(target)) as dest:
            src.backup(dest)


def stage_copy(source, target_dir):
    """把在线备份复制成一次性副本：只搬字节，副本权限按 0600 重建。

    这里不能用 `shutil.copy2`：它连模式位一起搬，而 NAS 上 ZFS 数据集里的文件模式位是
    000（真实权限靠 ACL，uid 1000 照样可读写）。搬到没有 ACL 的 tmpfs 之后 000 就是真的
    不可读，非 root 的发布校验容器会在 sqlite 打开时报 `unable to open database file`
    （O-01 实测：root 靠 CAP_DAC_OVERRIDE 掩盖，uid 1000 直接失败）。
    """
    dest = Path(target_dir) / Path(source).name
    with open(source, 'rb') as src, open(dest, 'wb') as dst:
        shutil.copyfileobj(src, dst)
    os.chmod(dest, 0o600)
    return dest


def validate(data_dir, backup_dir):
    source = Path(data_dir)
    backup = Path(backup_dir)
    backup.mkdir(parents=True, exist_ok=True)
    for name in ('collector.db', 'similar-review.db'):
        if (source / name).is_file():
            snapshot(source / name, backup / name)
    if not (backup / 'collector.db').is_file():
        raise RuntimeError('缺少 collector.db，拒绝把空数据库当作已有部署发布')
    with tempfile.TemporaryDirectory(prefix='tg-migration-check-') as temporary:
        temp = Path(temporary)
        for file in backup.glob('*.db'):
            stage_copy(file, temp)
        # Restore drill uses only an online snapshot in a disposable directory.
        with closing(sqlite3.connect(backup / 'collector.db')) as original:
            baseline = {name: original.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0]
                        for name in ('images', 'processed')}
        db = Database(temp / 'collector.db')
        try:
            if not db.integrity_check():
                raise RuntimeError('迁移后数据库校验失败')
            for name, count in baseline.items():
                if db.conn.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0] != count:
                    raise RuntimeError(f'恢复后 {name} 记录数不一致')
            db.conn.execute('CREATE TABLE restore_probe (value INTEGER)')
            db.conn.execute('INSERT INTO restore_probe VALUES (1)')
            db.conn.commit()
            if db.conn.execute('SELECT value FROM restore_probe').fetchone()[0] != 1:
                raise RuntimeError('恢复后数据库不可读写')
        finally:
            db.close()
    return {'ok': True, 'backup': str(backup), 'restore_drill': 'passed', 'row_counts': baseline}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', default='/snapshot')
    parser.add_argument('--backup-dir', default='/backup')
    args = parser.parse_args()
    print(validate(args.data_dir, args.backup_dir))
