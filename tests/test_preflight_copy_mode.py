# -*- coding: utf-8 -*-
"""O-01 暴露出的发布校验缺陷：一次性副本不能继承在线备份的模式位。

`app/preflight.py` 把在线备份复制进临时目录再跑迁移演练。原先用的是 `shutil.copy2`，
它会把源文件的模式位一起搬过去。NAS 上 ZFS 数据集里的文件模式位是 `000`（真实权限靠
ACL，uid 1000 照样读写），搬到没有 ACL 的 tmpfs 后 `000` 就真的不可读写——非 root 的
校验容器在 `sqlite3.connect` 处报 `unable to open database file`（2026-11-26 在候选镜像
里实测到；root 时代靠 CAP_DAC_OVERRIDE 一直没暴露）。

修法是不搬权限：只复制字节，副本按 0600 重建（`preflight.stage_copy`）。这几条测试用
`0444` 这个"可读但不可写"的中间态做靶子——它在 posix 与 Windows 上语义一致，既能钉住
副本必须可写，也不会把"源文件读不到"这类环境问题混进判定。
"""
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from unittest import mock
import unittest

from app import preflight
from app.db import Database


def make_source(path):
    """造一个结构完整的库（演练只关心能不能读写：baseline 用 images/processed 计数）。"""
    db = Database(path)
    db.conn.execute(
        'INSERT INTO images (category, channel_key, message_id, file_path, sha256) '
        'VALUES (?, ?, ?, ?, ?)',
        ('photo', 'chan_a', 1, '/library/sample.jpg', '0' * 64))
    db.conn.commit()
    db.close()
    return path


class StageCopyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = make_source(Path(self.tmp.name) / 'collector.db')
        # 副本目录必须与源分开：stage_copy 按原名落地，同目录会盖掉源文件。
        self.staged = self.source.parent / 'staged'
        self.staged.mkdir()

    def test_stage_copy_rebuilds_permissions_instead_of_inheriting_them(self):
        os.chmod(self.source, 0o444)
        dest = preflight.stage_copy(self.source, self.staged)
        self.assertTrue(os.access(dest, os.W_OK),
                        '副本必须自己可写：权限跟着源文件走就是这次缺陷的全部内容')
        if os.name == 'posix':
            # Windows 的 st_mode 是模拟值（只有只读位有意义），精确断言只在 posix 上有意义。
            self.assertEqual(0o600, os.stat(dest).st_mode & 0o777)

    def test_copy2_would_have_inherited_the_unusable_mode(self):
        # 反证：护栏拦的是一个真会发生的形态，不是空规则。
        os.chmod(self.source, 0o444)
        dest = self.source.parent / 'via-copy2.db'
        shutil.copy2(self.source, dest)
        self.assertEqual(0o444, os.stat(dest).st_mode & 0o777,
                         'copy2 不再继承模式位的话，这套修法就该换个说法')

    def test_inherited_read_only_mode_breaks_sqlite_writes(self):
        # 把"继承来的只读副本"喂给 sqlite：这就是发布校验实际撞上的那一步。
        os.chmod(self.source, 0o444)
        dest = self.source.parent / 'via-copy2.db'
        shutil.copy2(self.source, dest)
        conn = sqlite3.connect(dest)
        try:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute('CREATE TABLE restore_probe (value INTEGER)')
        finally:
            conn.close()

    def test_staged_copy_keeps_sqlite_writable(self):
        os.chmod(self.source, 0o444)
        dest = preflight.stage_copy(self.source, self.staged)
        conn = sqlite3.connect(dest)
        try:
            conn.execute('CREATE TABLE restore_probe (value INTEGER)')
            conn.execute('PRAGMA journal_mode=WAL')
            conn.commit()
        finally:
            conn.close()


class ValidateDrillTests(unittest.TestCase):
    def test_validate_survives_unusable_mode_bits_on_the_online_backup(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        data_dir, backup_dir = root / 'data', root / 'backup'
        data_dir.mkdir()
        backup_dir.mkdir()
        make_source(data_dir / 'collector.db')
        original = preflight.snapshot

        def snapshot_then_keep_archive_mode(source, target):
            # 线上备份带只读/归档权限是常态（NAS 上 ZFS 落盘后模式位甚至是 000）。
            # 演练的第一步必须是 snapshot 自己写出来的副本，所以在这里把模式位改回去，
            # 而不是提前 chmod——validate() 还要往同一个文件里写。
            original(source, target)
            os.chmod(target, 0o444)

        with mock.patch.object(preflight, 'snapshot', snapshot_then_keep_archive_mode):
            result = preflight.validate(data_dir, backup_dir)
        self.assertTrue(result['ok'])
        self.assertEqual('passed', result['restore_drill'])
        self.assertEqual({'images': 1, 'processed': 0}, result['row_counts'])


if __name__ == '__main__':
    unittest.main()
