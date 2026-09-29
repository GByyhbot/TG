import sqlite3
import threading

from pathlib import Path


# =========================================================
# 数据库结构
# =========================================================

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA temp_store=FILE;
PRAGMA wal_autocheckpoint=1000;
PRAGMA cache_size=-1024;

CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    category TEXT NOT NULL,

    channel_key TEXT NOT NULL,
    channel_title TEXT,

    message_id INTEGER NOT NULL,
    message_date TEXT,

    file_path TEXT NOT NULL UNIQUE,

    sha256 TEXT NOT NULL UNIQUE,
    phash TEXT,
    dhash TEXT,

    width INTEGER,
    height INTEGER,
    size_bytes INTEGER,

    favorite INTEGER NOT NULL DEFAULT 0,
    tags TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    junk_scanned INTEGER NOT NULL DEFAULT 0,
    ai_scanned INTEGER NOT NULL DEFAULT 0,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    UNIQUE(channel_key, message_id)
);

CREATE TABLE IF NOT EXISTS image_tag_sources (image_id INTEGER NOT NULL, tag TEXT NOT NULL, source TEXT NOT NULL, PRIMARY KEY(image_id,tag,source));

CREATE INDEX IF NOT EXISTS idx_images_category
ON images(category);

CREATE INDEX IF NOT EXISTS idx_images_phash
ON images(phash);

CREATE INDEX IF NOT EXISTS idx_images_phash_b0 ON images(substr(phash, 1, 2));
CREATE INDEX IF NOT EXISTS idx_images_phash_b1 ON images(substr(phash, 3, 2));
CREATE INDEX IF NOT EXISTS idx_images_phash_b2 ON images(substr(phash, 5, 2));
CREATE INDEX IF NOT EXISTS idx_images_phash_b3 ON images(substr(phash, 7, 2));
CREATE INDEX IF NOT EXISTS idx_images_phash_b4 ON images(substr(phash, 9, 2));
CREATE INDEX IF NOT EXISTS idx_images_phash_b5 ON images(substr(phash, 11, 2));
CREATE INDEX IF NOT EXISTS idx_images_phash_b6 ON images(substr(phash, 13, 2));
CREATE INDEX IF NOT EXISTS idx_images_phash_b7 ON images(substr(phash, 15, 2));

CREATE INDEX IF NOT EXISTS idx_images_created_at
ON images(created_at);

CREATE INDEX IF NOT EXISTS idx_images_status_created
ON images(status, created_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_images_status_category_created
ON images(status, category, created_at DESC, id DESC);


CREATE TABLE IF NOT EXISTS processed (
    channel_key TEXT NOT NULL,

    message_id INTEGER NOT NULL,

    status TEXT NOT NULL,

    reason TEXT,

    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY(
        channel_key,
        message_id
    )
);

CREATE INDEX IF NOT EXISTS idx_processed_status
ON processed(status);

CREATE INDEX IF NOT EXISTS idx_processed_created_at
ON processed(created_at);

CREATE INDEX IF NOT EXISTS idx_processed_status_created_at
ON processed(status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_tag_sources_tag_image
ON image_tag_sources(tag, image_id);

CREATE TABLE IF NOT EXISTS similar_dupes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    image_id INTEGER NOT NULL,
    kept_id INTEGER NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_similar_dupes_created
ON similar_dupes(created_at);

CREATE TABLE IF NOT EXISTS channel_cursors (
    channel_key TEXT PRIMARY KEY,
    last_message_id INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS deleted_hashes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sha256 TEXT,
    phash TEXT,
    dhash TEXT,
    deleted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_deleted_hashes_sha
ON deleted_hashes(sha256);
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_phash_b0 ON deleted_hashes(substr(phash, 1, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_phash_b1 ON deleted_hashes(substr(phash, 3, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_phash_b2 ON deleted_hashes(substr(phash, 5, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_phash_b3 ON deleted_hashes(substr(phash, 7, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_phash_b4 ON deleted_hashes(substr(phash, 9, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_phash_b5 ON deleted_hashes(substr(phash, 11, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_phash_b6 ON deleted_hashes(substr(phash, 13, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_phash_b7 ON deleted_hashes(substr(phash, 15, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_dhash_b0 ON deleted_hashes(substr(dhash, 1, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_dhash_b1 ON deleted_hashes(substr(dhash, 3, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_dhash_b2 ON deleted_hashes(substr(dhash, 5, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_dhash_b3 ON deleted_hashes(substr(dhash, 7, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_dhash_b4 ON deleted_hashes(substr(dhash, 9, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_dhash_b5 ON deleted_hashes(substr(dhash, 11, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_dhash_b6 ON deleted_hashes(substr(dhash, 13, 2));
CREATE INDEX IF NOT EXISTS idx_deleted_hashes_dhash_b7 ON deleted_hashes(substr(dhash, 15, 2));

-- 相似图审查候选与回收站（原独立 similar-review.db，已并入主库）
CREATE TABLE IF NOT EXISTS candidates (
    drop_id INTEGER PRIMARY KEY, keep_id INTEGER NOT NULL,
    phash_distance INTEGER, dhash_distance INTEGER, state TEXT DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS trash (
    image_id INTEGER PRIMARY KEY, file_path TEXT NOT NULL,
    previous_status TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_candidates_state ON candidates(state);
CREATE INDEX IF NOT EXISTS idx_trash_state ON trash(state);
"""


class Database:

    # =====================================================
    # 初始化
    # =====================================================

    def __init__(
        self,
        path: Path,
    ):

        self.path = Path(path)

        self.path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.conn = sqlite3.connect(
            self.path,
            check_same_thread=False,
            cached_statements=32,
            timeout=30,
        )
        # WAL + busy_timeout：允许读写并发，避免采集写库与维护任务写库互相锁死
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=30000")
        self.conn.execute("PRAGMA synchronous=NORMAL")

        self._lock = threading.RLock()

        self.conn.row_factory = (
            sqlite3.Row
        )

        self.conn.executescript(
            SCHEMA
        )

        # 幂等迁移：为已有库补充 favorite / tags 列（新库 SCHEMA 中已含）
        try:
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(images)").fetchall()}
            if "favorite" not in cols:
                self.conn.execute("ALTER TABLE images ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0")
            if "tags" not in cols:
                self.conn.execute("ALTER TABLE images ADD COLUMN tags TEXT NOT NULL DEFAULT ''")
            if "dhash" not in cols:
                self.conn.execute("ALTER TABLE images ADD COLUMN dhash TEXT")
            if "status" not in cols:
                self.conn.execute("ALTER TABLE images ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
            if "junk_scanned" not in cols:
                self.conn.execute("ALTER TABLE images ADD COLUMN junk_scanned INTEGER NOT NULL DEFAULT 0")
            if "ai_scanned" not in cols:
                self.conn.execute("ALTER TABLE images ADD COLUMN ai_scanned INTEGER NOT NULL DEFAULT 0")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_images_junk_scanned ON images(junk_scanned)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_images_ai_scanned ON images(ai_scanned)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_images_favorite ON images(favorite)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_images_dhash ON images(dhash)")
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS similar_dupes ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " image_id INTEGER NOT NULL,"
                " kept_id INTEGER NOT NULL,"
                " reason TEXT,"
                " created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_similar_dupes_created ON similar_dupes(created_at)"
            )
        except Exception:
            pass

        self.conn.commit()
        from .migrations import migrate_review
        migrate_review(self.path)
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS image_ai_results (
                image_id INTEGER PRIMARY KEY, version TEXT NOT NULL,
                state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT '', retry_at REAL NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE INDEX IF NOT EXISTS idx_ai_retry ON image_ai_results(state,retry_at);
            CREATE INDEX IF NOT EXISTS idx_ai_queue
                ON image_ai_results(version,state,retry_at,image_id);
            CREATE TABLE IF NOT EXISTS ai_queue_meta (
                key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS images_ai_enqueue
            AFTER INSERT ON images BEGIN
                INSERT OR IGNORE INTO image_ai_results
                    (image_id,version,state,attempts,error,retry_at)
                VALUES (
                    NEW.id,
                    COALESCE((SELECT value FROM ai_queue_meta WHERE key='version'), ''),
                    'pending', 0, '', 0
                );
            END;
        """)
        self._backfill_tag_sources()
        self.ensure_junk_review()


    def _backfill_tag_sources(self):
        """Make the normalized tag table authoritative for legacy tagged rows."""
        with self._lock, self.conn:
            rows = self.conn.execute("""
                SELECT id, tags FROM images i
                WHERE TRIM(COALESCE(tags, ''))!=''
                  AND NOT EXISTS (
                    SELECT 1 FROM image_tag_sources s WHERE s.image_id=i.id
                  )
            """).fetchall()
            self.conn.executemany(
                "INSERT OR IGNORE INTO image_tag_sources(image_id,tag,source) VALUES (?,?, 'legacy')",
                (
                    (row["id"], tag.strip())
                    for row in rows
                    for tag in str(row["tags"] or "").split(",")
                    if tag.strip()
                ),
            )


    def prepare_ai_queue(self, version):
        """Seed or re-version durable AI jobs once per classifier version."""
        version = str(version)
        with self._lock, self.conn:
            row = self.conn.execute(
                "SELECT value FROM ai_queue_meta WHERE key='version'"
            ).fetchone()
            if row is not None and row["value"] == version:
                return False
            self.conn.execute("""
                INSERT OR IGNORE INTO image_ai_results
                    (image_id,version,state,attempts,error,retry_at)
                SELECT id, ?, 'pending', 0, '', 0
                FROM images WHERE status='active'
            """, (version,))
            self.conn.execute("""
                UPDATE image_ai_results
                SET version=?, state='pending', attempts=0, error='', retry_at=0,
                    updated_at=CURRENT_TIMESTAMP
                WHERE version!=? AND image_id IN (
                    SELECT id FROM images WHERE status='active'
                )
            """, (version, version))
            self.conn.execute("""
                INSERT INTO ai_queue_meta(key,value) VALUES ('version',?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """, (version,))
            return True


    # =====================================================
    # 消息是否已经处理
    # =====================================================

    def is_processed(
        self,
        channel_key: str,
        message_id: int,
    ) -> bool:

        row = self.conn.execute(
            """
            SELECT 1
            FROM processed
            WHERE channel_key=?
            AND message_id=?
            AND status IN ('saved', 'duplicate', 'skipped')
            LIMIT 1
            """,
            (
                channel_key,
                message_id,
            ),
        ).fetchone()

        return row is not None


    # =====================================================
    # 标记消息处理状态
    # =====================================================

    def mark_processed(
        self,
        channel_key: str,
        message_id: int,
        status: str,
        reason: str = "",
    ):

        self.conn.execute(
            """
            INSERT INTO processed
            (
                channel_key,
                message_id,
                status,
                reason
            )
            VALUES (?, ?, ?, ?)

            ON CONFLICT(
                channel_key,
                message_id
            )
            DO UPDATE SET
                status=excluded.status,
                reason=excluded.reason,
                created_at=CURRENT_TIMESTAMP
            """,
            (
                channel_key,
                message_id,
                status,
                reason[:1000],
            ),
        )

        self.conn.commit()


    # =====================================================
    # SHA256 是否存在
    # =====================================================

    def sha_exists(
        self,
        sha256: str,
    ) -> bool:
        """SHA256 是否已存在（含已删除图片的哈希，实现'删除后不再下载'）。"""
        if not sha256:
            return False
        row = self.conn.execute(
            """
            SELECT 1
            FROM images
            WHERE sha256=?
            LIMIT 1
            """,
            (
                sha256,
            ),
        ).fetchone()
        if row is not None:
            return True
        row = self.conn.execute(
            """
            SELECT 1
            FROM deleted_hashes
            WHERE sha256=?
            LIMIT 1
            """,
            (
                sha256,
            ),
        ).fetchone()
        return row is not None


    # =====================================================
    # 获取可能相似的 pHash，避免把全库哈希加载到内存
    # =====================================================

    def phash_candidates(self, phash, threshold, batch_size=256):
        value = str(phash or '').lower()

        # Eight 8-bit bands guarantee a shared band at distance <= 7.
        if len(value) == 16 and 0 <= threshold <= 7:
            bands = [value[index:index + 2] for index in range(0, 16, 2)]
            clauses = [
                f'substr(phash, {index + 1}, 2)=?'
                for index in range(0, 16, 2)
            ]
            cursor = self.conn.execute(
                'SELECT phash FROM images WHERE phash IS NOT NULL AND ('
                + ' OR '.join(clauses)
                + ')'
                + ' UNION ALL SELECT phash FROM deleted_hashes WHERE phash IS NOT NULL AND phash != \'\' AND ('
                + ' OR '.join(clauses)
                + ')',
                bands + bands,
            )
        else:
            cursor = self.conn.execute(
                "SELECT phash FROM images WHERE phash IS NOT NULL AND phash != ''"
                " UNION ALL SELECT phash FROM deleted_hashes WHERE phash IS NOT NULL AND phash != ''"
            )

        while True:
            rows = cursor.fetchmany(max(1, int(batch_size)))
            if not rows:
                break
            for row in rows:
                if row['phash']:
                    yield row['phash']


    def dhash_candidates(self, dhash, threshold, batch_size=256):
        """按 dHash 前缀 band 召回候选（8 个 2-hex band，distance<=7 必有共享 band）。"""
        value = str(dhash or '').lower()
        if len(value) == 16 and 0 <= threshold <= 7:
            bands = [value[index:index + 2] for index in range(0, 16, 2)]
            clauses = [
                f'substr(dhash, {index + 1}, 2)=?'
                for index in range(0, 16, 2)
            ]
            cursor = self.conn.execute(
                'SELECT dhash FROM images WHERE dhash IS NOT NULL AND ('
                + ' OR '.join(clauses)
                + ')'
                + ' UNION ALL SELECT dhash FROM deleted_hashes WHERE dhash IS NOT NULL AND dhash != \'\' AND ('
                + ' OR '.join(clauses)
                + ')',
                bands + bands,
            )
        else:
            cursor = self.conn.execute(
                "SELECT dhash FROM images WHERE dhash IS NOT NULL AND dhash != ''"
                " UNION ALL SELECT dhash FROM deleted_hashes WHERE dhash IS NOT NULL AND dhash != ''"
            )
        while True:
            rows = cursor.fetchmany(max(1, int(batch_size)))
            if not rows:
                break
            for row in rows:
                if row['dhash']:
                    yield row['dhash']

    def hashes_match(self, phash, dhash, phash_threshold, dhash_threshold):
        """Both hashes must match the SAME stored image, including tombstones.

        入库实时去重：两个阈值都 <=7 时按 dHash 的 8 个 8-bit band 在 SQL 层召回
        候选（鸽巢原理：dHash 距离 <=7 时必有一个 band 完全相同，不会漏判），
        再对少量候选做 pHash/dHash 双哈希确认，避免每张新图全表 Python 逐行比对；
        任一阈值 >7 时 band 召回可能漏，回退全表扫描（宽松策略优先召回）。
        """
        from .phash import hamming_distance
        phash = str(phash or '').strip().lower()
        dhash = str(dhash or '').strip().lower()
        if len(phash) != 16 or len(dhash) != 16:
            return False
        try:
            int(phash, 16)
            int(dhash, 16)
        except ValueError:
            return False
        pt = max(0, int(phash_threshold))
        dt = max(0, int(dhash_threshold))

        def _hit(rows):
            for row in rows:
                rp, rd = row['phash'], row['dhash']
                if not rp or not rd:
                    continue
                try:
                    if (hamming_distance(phash, rp) <= pt
                            and hamming_distance(dhash, rd) <= dt):
                        return True
                except (ValueError, TypeError):
                    continue
            return False

        if pt <= 7 and dt <= 7:
            bands = [dhash[i:i + 2] for i in range(0, 16, 2)]
            clauses = ' OR '.join(
                'substr(dhash, %d, 2)=?' % pos for pos in range(1, 16, 2))
            sql = (
                'SELECT phash, dhash FROM images '
                'WHERE dhash IS NOT NULL AND dhash != \'\' AND (' + clauses + ') '
                'UNION ALL '
                'SELECT phash, dhash FROM deleted_hashes '
                'WHERE dhash IS NOT NULL AND dhash != \'\' AND (' + clauses + ')'
            )
            cursor = self.conn.execute(sql, bands + bands)
            try:
                return _hit(cursor)
            finally:
                cursor.close()

        cursor = self.conn.execute(
            "SELECT phash,dhash FROM images UNION ALL "
            "SELECT phash,dhash FROM deleted_hashes"
        )
        try:
            return _hit(cursor)
        finally:
            cursor.close()


    # =====================================================
    # 图片入库
    # =====================================================

    def insert_image(
        self,
        category,
        channel_key,
        channel_title,
        message_id,
        message_date,
        file_path,
        sha256,
        phash,
        width,
        height,
        size_bytes,
    ):

        self.conn.execute(
            """
            INSERT INTO images
            (
                category,
                channel_key,
                channel_title,
                message_id,
                message_date,
                file_path,
                sha256,
                phash,
                width,
                height,
                size_bytes
            )
            VALUES
            (
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?
            )
            """,
            (
                category,
                channel_key,
                channel_title,
                message_id,
                message_date,
                file_path,
                sha256,
                phash,
                width,
                height,
                size_bytes,
            ),
        )

        self.conn.commit()


    def save_image_and_mark_processed(
        self,
        *,
        category,
        channel_key,
        channel_title,
        message_id,
        message_date,
        file_path,
        sha256,
        phash,
        dhash,
        width,
        height,
        size_bytes,
        tags="",
        ai_scanned=0,
        tag_sources=None,
    ):
        """Atomically add the image record and mark its message as saved."""
        with self._lock, self.conn:
            self.conn.execute(
                """
                INSERT INTO images (
                    category,
                    channel_key,
                    channel_title,
                    message_id,
                    message_date,
                    file_path,
                    sha256,
                    phash,
                    dhash,
                    width,
                    height,
                    size_bytes,
                    tags,
                    ai_scanned
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    category,
                    channel_key,
                    channel_title,
                    message_id,
                    message_date,
                    file_path,
                    sha256,
                    phash,
                    dhash,
                    width,
                    height,
                    size_bytes,
                    tags,
                    1 if ai_scanned else 0,
                ),
            )
            if tag_sources is not None:
                image_id = self.conn.execute('SELECT id FROM images WHERE file_path=?',(str(file_path),)).fetchone()[0]
                self.conn.executemany('INSERT OR IGNORE INTO image_tag_sources VALUES (?,?,?)',
                    [(image_id,t,source) for source, values in tag_sources.items() for t in values])
            self.conn.execute(
                """
                INSERT INTO processed (
                    channel_key,
                    message_id,
                    status,
                    reason
                )
                VALUES (?, ?, 'saved', '')
                ON CONFLICT(channel_key, message_id)
                DO UPDATE SET
                    status='saved',
                    reason='',
                    created_at=CURRENT_TIMESTAMP
                """,
                (channel_key, message_id),
            )


    def history_cursor(self, channel_key):
        row = self.conn.execute(
            """
            SELECT last_message_id
            FROM channel_cursors
            WHERE channel_key=?
            """,
            (str(channel_key),),
        ).fetchone()
        return int(row["last_message_id"]) if row else 0


    def update_history_cursor(self, channel_key, message_id):
        message_id = int(message_id or 0)
        if message_id <= 0:
            return
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO channel_cursors (
                    channel_key,
                    last_message_id
                )
                VALUES (?, ?)
                ON CONFLICT(channel_key)
                DO UPDATE SET
                    last_message_id=MAX(last_message_id, excluded.last_message_id),
                    updated_at=CURRENT_TIMESTAMP
                """,
                (str(channel_key), message_id),
            )


    def image_records_after(self, image_id=0, limit=256):
        return self.conn.execute(
            """
            SELECT id, file_path, channel_key, message_id,
                   category, width, height, size_bytes, message_date, tags, dhash, phash,
                   status
            FROM images
            WHERE id>?
            ORDER BY id
            LIMIT ?
            """,
            (int(image_id), max(1, int(limit))),
        ).fetchall()


    def image_records_unscanned(self, after_id=0, limit=256):
        """查询尚未垃圾图扫描的图片（junk_scanned=0，status=active），按 id 升序分页。"""
        return self.conn.execute(
            """
            SELECT id, file_path, channel_key, message_id,
                   category, width, height, size_bytes, message_date, tags, dhash, phash,
                   status
            FROM images
            WHERE status='active' AND junk_scanned=0 AND id>?
            ORDER BY id
            LIMIT ?
            """,
            (int(after_id), max(1, int(limit))),
        ).fetchall()


    def unscanned_count(self):
        """统计尚未垃圾图扫描的图片数量。"""
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM images WHERE status='active' AND junk_scanned=0"
        ).fetchone()
        return int(row["c"]) if row else 0


    def mark_images_scanned(self, ids):
        """批量标记图片为已垃圾图扫描（junk_scanned=1）。"""
        ids = [int(i) for i in ids if i]
        if not ids:
            return
        with self.conn:
            self.conn.executemany(
                "UPDATE images SET junk_scanned=1 WHERE id=?",
                [(i,) for i in ids],
            )


    def ensure_junk_review(self):
        """确保垃圾图决策表存在（主库权威；取代 JSON/日志作为计数来源）。"""
        with self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS junk_review (
                    id INTEGER PRIMARY KEY,
                    file_path TEXT NOT NULL,
                    boxes INTEGER NOT NULL DEFAULT 0,
                    ratio REAL NOT NULL DEFAULT 0,
                    reason TEXT NOT NULL DEFAULT '',
                    texts TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    scanned_at TEXT,
                    kept_at TEXT,
                    deleted_at TEXT
                )
                """
            )
            jr_cols = {r[1] for r in self.conn.execute(
                "PRAGMA table_info(junk_review)").fetchall()}
            if "reason" not in jr_cols:
                self.conn.execute(
                    "ALTER TABLE junk_review ADD COLUMN reason TEXT NOT NULL DEFAULT ''")

    def upsert_junk_review(self, image_id, file_path, boxes, ratio, texts, scanned_at, reason=""):
        """命中垃圾的图片写入/刷新决策记录；已 kept/deleted 的决策不覆盖。"""
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO junk_review(id, file_path, boxes, ratio, reason, texts, status, scanned_at)
                VALUES (?,?,?,?,?,?,'pending',?)
                ON CONFLICT(id) DO UPDATE SET
                    boxes=excluded.boxes, ratio=excluded.ratio,
                    reason=excluded.reason,
                    texts=excluded.texts, scanned_at=excluded.scanned_at
                WHERE status NOT IN ('kept','deleted')
                """,
                (int(image_id), str(file_path), int(boxes), float(ratio),
                 str(reason or ""),
                 ",".join(str(t) for t in (texts or [])[:12]), str(scanned_at)),
            )

    def set_junk_review_status(self, image_id, status, at=""):
        """更新垃圾图决策状态：pending/kept/deleted。"""
        status = str(status)
        if status not in ("pending", "kept", "deleted"):
            raise ValueError("非法垃圾图状态")
        column = {"kept": "kept_at", "deleted": "deleted_at"}.get(status, "scanned_at")
        with self.conn:
            self.conn.execute(
                "UPDATE junk_review SET status=?, %s=? WHERE id=?" % column,
                (status, at, int(image_id)),
            )

    def junk_review_counts(self):
        """各状态计数（主库权威）。"""
        try:
            rows = self.conn.execute(
                "SELECT status, COUNT(*) AS c FROM junk_review GROUP BY status"
            ).fetchall()
        except Exception:
            self.ensure_junk_review()
            rows = []
        counts = {"pending": 0, "kept": 0, "deleted": 0}
        for r in rows:
            counts[str(r["status"])] = int(r["c"])
        return counts

    def junk_review_pending(self):
        """待确认疑似垃圾图列表。"""
        try:
            return self.conn.execute(
                "SELECT * FROM junk_review WHERE status='pending' ORDER BY id"
            ).fetchall()
        except Exception:
            self.ensure_junk_review()
            return []

    def junk_review_deleted_count(self):
        """已删除计数（主库权威；日志仅作审计）。"""
        return int((self.junk_review_counts() or {}).get("deleted") or 0)

    def import_junk_review(self, items):
        """一次性迁移：把历史 junk_scan.json 决策导入主库（不覆盖已有记录）。"""
        with self.conn:
            for it in items or []:
                image_id = int(it.get("id") or 0)
                if not image_id:
                    continue
                status = str(it.get("status") or "pending")
                if status not in ("pending", "kept", "deleted"):
                    status = "pending"
                self.conn.execute(
                    """
                    INSERT OR IGNORE INTO junk_review
                        (id, file_path, boxes, ratio, reason, texts, status, scanned_at, kept_at, deleted_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                    """,
                    (image_id, str(it.get("file_path") or ""), int(it.get("boxes") or 0),
                     float(it.get("ratio") or 0), str(it.get("reason") or ""),
                     ",".join(str(t) for t in (it.get("texts") or [])[:12]),
                     status, str(it.get("scanned_at") or ""),
                     str(it.get("kept_at") or ""), str(it.get("deleted_at") or "")),
                )

    def image_records_unclassified(self, after_id=0, limit=256):
        """查询尚未 AI 分类的图片（ai_scanned=0，status=active），按 id 升序分页。"""
        return self.conn.execute(
            """
            SELECT id, file_path, channel_key, message_id,
                   category, width, height, size_bytes, message_date, tags, dhash, phash,
                   status, channel_title
            FROM images
            WHERE status='active' AND ai_scanned=0 AND id>?
            ORDER BY id
            LIMIT ?
            """,
            (int(after_id), max(1, int(limit))),
        ).fetchall()


    def unclassified_count(self):
        """统计尚未 AI 分类的图片数量。"""
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM images WHERE status='active' AND ai_scanned=0"
        ).fetchone()
        return int(row["c"]) if row else 0


    def mark_images_ai_scanned(self, ids):
        """批量标记图片为已 AI 分类（ai_scanned=1）。"""
        ids = [int(i) for i in ids if i]
        if not ids:
            return
        with self.conn:
            self.conn.executemany(
                "UPDATE images SET ai_scanned=1 WHERE id=?",
                [(i,) for i in ids],
            )


    def all_file_paths(self):
        """返回全部入库图片的 file_path 集合（相对 LIBRARY_DIR）。"""
        return {
            row["file_path"]
            for row in self.conn.execute(
                "SELECT file_path FROM images"
            ).fetchall()
        }


    def all_sha256s(self):
        """返回全部入库图片的 sha256 列表。"""
        return self.conn.execute(
            "SELECT sha256 FROM images"
        ).fetchall()

    def insert_orphan(
        self,
        *,
        category,
        channel_key,
        channel_title,
        message_id,
        file_path,
        sha256,
        phash,
        width,
        height,
        size_bytes,
        created_at,
    ):
        """重建索引时插入孤儿文件记录；UNIQUE 冲突自动忽略。"""
        with self.conn:
            self.conn.execute(
                """
                INSERT OR IGNORE INTO images (
                    category,
                    channel_key,
                    channel_title,
                    message_id,
                    file_path,
                    sha256,
                    phash,
                    width,
                    height,
                    size_bytes,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(category),
                    str(channel_key),
                    str(channel_title),
                    int(message_id),
                    str(file_path),
                    str(sha256),
                    str(phash) if phash else None,
                    int(width) if width else None,
                    int(height) if height else None,
                    int(size_bytes) if size_bytes else None,
                    str(created_at),
                ),
            )


    def mark_image_missing(self, image_id, channel_key, message_id):
        with self.conn:
            deleted = self.conn.execute(
                "DELETE FROM images WHERE id=? AND status='active'",
                (int(image_id),),
            )
            if not deleted.rowcount:
                return False
            # 孤儿索引使用的是本地生成的虚拟频道和消息 ID，无法从
            # Telegram 重新下载。将其写成 error 只会永久污染错误队列。
            if str(channel_key).startswith("orphan-"):
                self.conn.execute(
                    "DELETE FROM processed WHERE channel_key=? AND message_id=?",
                    (str(channel_key), int(message_id)),
                )
                return True
            self.conn.execute(
                """
                INSERT INTO processed (
                    channel_key,
                    message_id,
                    status,
                    reason
                )
                VALUES (?, ?, 'error', 'library file missing')
                ON CONFLICT(channel_key, message_id)
                DO UPDATE SET
                    status='error',
                    reason='library file missing',
                    created_at=CURRENT_TIMESTAMP
                """,
                (str(channel_key), int(message_id)),
            )
        return True


    def cleanup_orphan_missing_errors(self):
        """删除旧版本为本地孤儿索引生成的不可重试错误。"""
        with self.conn:
            result = self.conn.execute(
                """
                DELETE FROM processed
                WHERE status='error'
                  AND reason='library file missing'
                  AND channel_key LIKE 'orphan-%'
                """
            )
        return max(0, int(result.rowcount or 0))


    def cleanup_candidates(self, older_than_iso, min_size_bytes=0, max_width=0, limit=200, after_id=0):
        """返回符合清理条件的图片记录（按 created_at 升序，即最旧的先删）。"""
        where = ["created_at < ?", "status='active'", "id > ?"]
        args = [str(older_than_iso), int(after_id)]
        if min_size_bytes:
            where.append("size_bytes < ?")
            args.append(int(min_size_bytes))
        if max_width:
            where.append("width > 0 AND width <= ?")
            args.append(int(max_width))
        args.append(int(limit))
        return self.conn.execute(
            "SELECT id, file_path, channel_key, message_id, category, size_bytes, created_at "
            "FROM images WHERE "
            + " AND ".join(where)
            + " ORDER BY id ASC LIMIT ?",
            args,
        ).fetchall()

    def delete_image_record(self, image_id):
        """物理删除一张图：保留指纹到 deleted_hashes，并级联清理依赖行，
        避免 AI 结果 / 标签来源 / 垃圾审核 / 回收站候选残留孤儿数据污染统计。"""
        image_id = int(image_id)
        with self.conn:
            self.conn.execute(
                "INSERT INTO deleted_hashes (sha256,phash,dhash) "
                "SELECT sha256,phash,dhash FROM images WHERE id=? AND NOT EXISTS ("
                "SELECT 1 FROM deleted_hashes d WHERE d.sha256=images.sha256)",
                (image_id,),
            )
            self.conn.execute(
                "DELETE FROM image_ai_results WHERE image_id=?", (image_id,))
            self.conn.execute(
                "DELETE FROM image_tag_sources WHERE image_id=?", (image_id,))
            self.conn.execute(
                "DELETE FROM junk_review WHERE id=?", (image_id,))
            self.conn.execute(
                "DELETE FROM trash WHERE image_id=?", (image_id,))
            self.conn.execute(
                "DELETE FROM candidates WHERE drop_id=? OR keep_id=?",
                (image_id, image_id),
            )
            self.conn.execute(
                "DELETE FROM similar_dupes WHERE image_id=? OR kept_id=?",
                (image_id, image_id),
            )
            self.conn.execute(
                "DELETE FROM images WHERE id=?",
                (image_id,),
            )

    def claim_cleanup_image(self, image_id):
        """Move one active image into the recoverable cleanup state."""
        with self._lock, self.conn:
            result = self.conn.execute(
                "UPDATE images SET status='cleanup_pending' WHERE id=? AND status='active'",
                (int(image_id),),
            )
        return bool(result.rowcount)

    def release_cleanup_image(self, image_id):
        """Return a cleanup item to the gallery when its file was not removed."""
        with self._lock, self.conn:
            self.conn.execute(
                "UPDATE images SET status='active' WHERE id=? AND status='cleanup_pending'",
                (int(image_id),),
            )

    def cleanup_pending_rows(self):
        return self.conn.execute(
            "SELECT id,file_path FROM images WHERE status='cleanup_pending' ORDER BY id"
        ).fetchall()

    def record_deleted_hash(self, sha256="", phash="", dhash=""):
        """删除图片时记录其哈希，使后续下载去重仍能命中（'删除后不再下载'）。"""
        sha256 = str(sha256 or "").strip()
        phash = str(phash or "").strip().lower()
        dhash = str(dhash or "").strip().lower()
        if not (sha256 or phash or dhash):
            return False
        with self._lock:
            self.conn.execute(
                "INSERT INTO deleted_hashes (sha256, phash, dhash) VALUES (?,?,?)",
                (sha256 or None, phash or None, dhash or None),
            )
            self.conn.commit()
        return True

    def count_active_images(self):
        """统计状态为 active 的图片数量。"""
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM images WHERE status='active'"
        ).fetchone()
        return int(row["c"]) if row else 0

    def health_check(self):
        row = self.conn.execute("SELECT 1").fetchone()
        return bool(row) and row[0] == 1


    def integrity_check(self):
        row = self.conn.execute("PRAGMA quick_check").fetchone()
        return bool(row) and row[0] == "ok"


    def checkpoint(self):
        with self._lock:
            self.conn.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()


    def optimize(self):
        self.conn.execute("PRAGMA optimize")


    def backup_to(self, target):
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        destination = sqlite3.connect(target)
        try:
            with destination:
                self.conn.backup(destination)
        finally:
            destination.close()
        try:
            target.chmod(0o600)
        except OSError:
            pass


    # =====================================================
    # 获取分类统计
    # =====================================================

    def categories(self):

        return self.conn.execute(
            """
            SELECT
                category,
                COUNT(*) AS count,
                COALESCE(
                    SUM(size_bytes),
                    0
                ) AS bytes
            FROM images
            WHERE status = 'active'
            GROUP BY category
            ORDER BY count DESC
            """
        ).fetchall()


    def export_rows(self, limit=None):
        """全库图片元数据导出（CSV/JSON 数据源）。"""
        sql = (
            "SELECT id, category, channel_key, channel_title, file_path, "
            "width, height, size_bytes, sha256, phash, tags, favorite, "
            "message_id, message_date, created_at "
            "FROM images WHERE status = 'active' ORDER BY id"
        )
        if limit:
            sql += " LIMIT ?"
            args = (int(limit),)
        else:
            args = ()
        return self.conn.execute(sql, args).fetchall()

    def last_image(self):
        return self.conn.execute(
            """
            SELECT
                category,
                channel_title,
                file_path,
                created_at
            FROM images
            WHERE status = 'active'
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()


    # =====================================================
    # 图库总统计
    # =====================================================

    def stats(self):

        image_row = (
            self.conn.execute(
                """
                SELECT
                    COUNT(*) AS images,
                    COALESCE(
                        SUM(size_bytes),
                        0
                    ) AS bytes
                FROM images
                WHERE status = 'active'
                """
            ).fetchone()
        )

        processed_row = (
            self.conn.execute(
                """
                SELECT
                    COUNT(*) AS processed
                FROM processed
                """
            ).fetchone()
        )

        duplicate_row = (
            self.conn.execute(
                """
                SELECT
                    COUNT(*) AS duplicate
                FROM processed
                WHERE status='duplicate'
                """
            ).fetchone()
        )

        error_row = (
            self.conn.execute(
                """
                SELECT
                    COUNT(*) AS errors
                FROM processed
                WHERE status='error'
                """
            ).fetchone()
        )

        skipped_row = (
            self.conn.execute(
                """
                SELECT
                    COUNT(*) AS skipped
                FROM processed
                WHERE status='skipped'
                """
            ).fetchone()
        )

        return {
            "images":
                image_row[
                    "images"
                ],

            "bytes":
                image_row[
                    "bytes"
                ],

            "processed":
                processed_row[
                    "processed"
                ],

            "duplicate":
                duplicate_row[
                    "duplicate"
                ],

            "errors":
                error_row[
                    "errors"
                ],

            "skipped":
                skipped_row[
                    "skipped"
                ],
        }


    def gallery_meta_channels(self, category=""):
        """画廊元数据：可用来源频道列表（按计数降序）。主库唯一权威。"""
        rows = self.conn.execute(
            """
            SELECT channel_key, channel_title, COUNT(*) AS cnt
            FROM images
            WHERE (?='' OR category=?) AND status='active'
            GROUP BY channel_key, channel_title
            ORDER BY cnt DESC
            """,
            (str(category), str(category)),
        ).fetchall()
        return [{"key": r["channel_key"], "title": r["channel_title"], "count": r["cnt"]} for r in rows]

    def gallery_meta_date_range(self, category=""):
        """画廊筛选可选日期区间（最早/最晚），仅统计现存 active 图片。"""
        return self.conn.execute(
            """
            SELECT MIN(COALESCE(message_date, created_at)) AS dmin,
                   MAX(COALESCE(message_date, created_at)) AS dmax
            FROM images
            WHERE (?='' OR category=?) AND status='active'
            """,
            (str(category), str(category)),
        ).fetchone()

    # =====================================================
    # 今日新增图片数量
    #
    # created_at 使用 UTC
    # +8 hours 转为北京时间
    # =====================================================

    def today_saved_count(self):

        row = self.conn.execute(
            """
            SELECT
                COUNT(*) AS count
            FROM images

            WHERE status = 'active'
            AND date(
                datetime(
                    created_at,
                    '+8 hours'
                )
            )
            =
            date(
                'now',
                '+8 hours'
            )
            """
        ).fetchone()

        if not row:

            return 0

        return (
            row["count"]
            or 0
        )


    # =====================================================
    # 今日新增容量
    # =====================================================

    def today_saved_bytes(self):

        row = self.conn.execute(
            """
            SELECT
                COALESCE(
                    SUM(size_bytes),
                    0
                ) AS bytes

            FROM images

            WHERE status = 'active'
            AND date(
                datetime(
                    created_at,
                    '+8 hours'
                )
            )
            =
            date(
                'now',
                '+8 hours'
            )
            """
        ).fetchone()

        if not row:

            return 0

        return (
            row["bytes"]
            or 0
        )


    # =====================================================
    # 指定时间点之后的新增数量（created_at 为 UTC，直接比较）
    # =====================================================

    def count_since(self, cutoff_utc):

        row = self.conn.execute(
            """
            SELECT
                COUNT(*) AS count
            FROM images

            WHERE created_at >= ?
            """,
            (cutoff_utc,),
        ).fetchone()

        if not row:

            return 0

        return (
            row["count"]
            or 0
        )


    # =====================================================
    # 今日重复
    # =====================================================

    def today_duplicate_count(self):

        row = self.conn.execute(
            """
            SELECT
                COUNT(*) AS count

            FROM processed

            WHERE status='duplicate'

            AND date(
                datetime(
                    created_at,
                    '+8 hours'
                )
            )
            =
            date(
                'now',
                '+8 hours'
            )
            """
        ).fetchone()

        if not row:

            return 0

        return (
            row["count"]
            or 0
        )


    # =====================================================
    # 今日失败
    # =====================================================

    def today_failed_count(self):

        row = self.conn.execute(
            """
            SELECT
                COUNT(*) AS count

            FROM processed

            WHERE status='error'
              AND channel_key NOT LIKE 'orphan-%'

            AND date(
                datetime(
                    created_at,
                    '+8 hours'
                )
            )
            =
            date(
                'now',
                '+8 hours'
            )
            """
        ).fetchone()

        if not row:

            return 0

        return (
            row["count"]
            or 0
        )


    # =====================================================
    # 今日跳过
    # =====================================================

    def today_skipped_count(self):

        row = self.conn.execute(
            """
            SELECT
                COUNT(*) AS count

            FROM processed

            WHERE status='skipped'

            AND date(
                datetime(
                    created_at,
                    '+8 hours'
                )
            )
            =
            date(
                'now',
                '+8 hours'
            )
            """
        ).fetchone()

        if not row:

            return 0

        return (
            row["count"]
            or 0
        )


    # =====================================================
    # 今日分类统计
    # =====================================================

    def today_category_stats(self):

        return self.conn.execute(
            """
            SELECT
                category,

                COUNT(*) AS count,

                COALESCE(
                    SUM(size_bytes),
                    0
                ) AS bytes

            FROM images

            WHERE status = 'active'
            AND date(
                datetime(
                    created_at,
                    '+8 hours'
                )
            )
            =
            date(
                'now',
                '+8 hours'
            )

            GROUP BY category

            ORDER BY count DESC
            """
        ).fetchall()


    # =====================================================
    # 今日来源频道统计
    # =====================================================

    def today_channel_stats(self):

        return self.conn.execute(
            """
            SELECT
                channel_title,

                channel_key,

                COUNT(*) AS count,

                COALESCE(
                    SUM(size_bytes),
                    0
                ) AS bytes

            FROM images

            WHERE status = 'active'
            AND date(
                datetime(
                    created_at,
                    '+8 hours'
                )
            )
            =
            date(
                'now',
                '+8 hours'
            )

            GROUP BY
                channel_key,
                channel_title

            ORDER BY count DESC
            """
        ).fetchall()


    # =====================================================
    # 最近错误
    # =====================================================

    def recent_errors(
        self,
        limit=20,
        channel_keys=None,
    ):
        params = []
        channel_filter = ""
        if channel_keys is not None:
            normalized_keys = [str(key) for key in channel_keys]
            if not normalized_keys:
                return []
            placeholders = ",".join("?" for _ in normalized_keys)
            channel_filter = f" AND channel_key IN ({placeholders})"
            params.extend(normalized_keys)

        params.append(max(1, int(limit)))
        return self.conn.execute(
            f"""
            SELECT
                channel_key,
                message_id,
                status,
                reason,
                created_at

            FROM processed

            WHERE status='error'
              AND channel_key NOT LIKE 'orphan-%'
              {channel_filter}

            ORDER BY created_at DESC

            LIMIT ?
            """,
            params,
        ).fetchall()


    # =====================================================
    # 画廊查询：搜索 / 高级筛选 / 分组
    # =====================================================

    def gallery_query(
        self,
        *,
        category="",
        q="",
        channel="",
        min_width=0,
        max_width=0,
        min_height=0,
        max_height=0,
        ratio="",
        date_from="",
        date_to="",
        favorite=None,
        tag="",
        untagged=False,
        page=1,
        page_size=30,
    ):
        """基于数据库的图库查询，支持关键词/来源频道/尺寸/宽高比/日期筛选。

        返回 (items, total)。items 为 dict 列表，包含分类、频道、日期、尺寸等元数据。
        """
        where = ["status='active'"]
        args = []

        if category:
            where.append("category=?")
            args.append(str(category))
        if q:
            like = "%" + str(q) + "%"
            where.append("(file_path LIKE ? OR channel_title LIKE ? OR channel_key LIKE ?)")
            args.extend([like, like, like])
        if channel:
            where.append("(channel_title=? OR channel_key=?)")
            args.extend([str(channel), str(channel)])
        if int(min_width) > 0:
            where.append("width>=?")
            args.append(int(min_width))
        if int(max_width) > 0:
            where.append("width<=?")
            args.append(int(max_width))
        if int(min_height) > 0:
            where.append("height>=?")
            args.append(int(min_height))
        if int(max_height) > 0:
            where.append("height<=?")
            args.append(int(max_height))
        ratio = str(ratio or "").strip().lower()
        if ratio in ("portrait", "竖"):
            where.append("height>width")
        elif ratio in ("landscape", "横"):
            where.append("width>height")
        elif ratio in ("square", "方"):
            where.append("abs(width-height)<=50")
        if date_from:
            where.append("substr(COALESCE(message_date, created_at), 1, 10)>=?")
            args.append(str(date_from)[:10])
        if date_to:
            where.append("substr(COALESCE(message_date, created_at), 1, 10)<=?")
            args.append(str(date_to)[:10])
        if favorite is not None and str(favorite) in ("1", "true", "yes"):
            where.append("favorite=1")
        if tag:
            # 规范化来源表精确匹配；多个标签取 OR（任一命中即入选）。
            tag_items = [x.strip() for x in str(tag).split(",") if x.strip()]
            if tag_items:
                marks = ",".join("?" for _ in tag_items)
                where.append(
                    "EXISTS (SELECT 1 FROM image_tag_sources its "
                    "WHERE its.image_id=images.id AND its.tag IN (" + marks + "))"
                )
                args.extend(tag_items)
        if str(untagged) in ("1", "true", "yes"):
            where.append(
                "NOT EXISTS (SELECT 1 FROM image_tag_sources its "
                "WHERE its.image_id=images.id)"
            )

        where_sql = (" WHERE " + " AND ".join(where)) if where else ""

        total_row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM images" + where_sql,
            args,
        ).fetchone()
        total = int(total_row["c"] or 0)

        page = max(1, int(page))
        page_size = max(1, min(100, int(page_size)))
        rows = self.conn.execute(
            """
            SELECT id, category, channel_key, channel_title, message_id,
                   message_date, file_path, width, height, size_bytes, created_at,
                   favorite, tags
            FROM images
            """ + where_sql + """
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            args + [page_size, (page - 1) * page_size],
        ).fetchall()

        items = []
        for row in rows:
            items.append({
                "id": row["id"],
                "category": row["category"],
                "channel_key": row["channel_key"],
                "channel": row["channel_title"] or row["channel_key"],
                "message_id": row["message_id"],
                "message_date": row["message_date"],
                "file_path": row["file_path"],
                "width": row["width"],
                "height": row["height"],
                "size": row["size_bytes"] or 0,
                "created_at": row["created_at"],
                "favorite": int(row["favorite"] or 0),
                "tags": (row["tags"] or "").strip(),
            })
        return items, total

    def gallery_groups(
        self,
        *,
        category="",
        group_by="channel",
        q="",
    ):
        """按来源频道或按日期分组统计，用于相册视图。

        group_by: 'channel' | 'date'。返回分组列表，每项含 key/name/count/cover_file。
        """
        where = ["status='active'"]
        args = []
        if category:
            where.append("category=?")
            args.append(str(category))
        if q:
            like = "%" + str(q) + "%"
            where.append("(file_path LIKE ? OR channel_title LIKE ? OR channel_key LIKE ?)")
            args.extend([like, like, like])
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""

        if group_by == "date":
            select_key = "substr(COALESCE(message_date, created_at), 1, 10)"
            select_name = "substr(COALESCE(message_date, created_at), 1, 10)"
            order = select_key + " DESC"
        else:
            # 频道分组：key 用 channel_key（唯一，用于筛选），name 用标题
            select_key = "COALESCE(NULLIF(channel_key, ''), 'unknown')"
            select_name = "COALESCE(NULLIF(channel_title, ''), channel_key)"
            order = "cnt DESC"

        rows = self.conn.execute(
            """
            SELECT {key} AS group_key, {name} AS group_name,
                   COUNT(*) AS cnt,
                   MAX(id) AS last_id
            FROM images
            {where}
            GROUP BY {key}
            ORDER BY {order}
            """.format(
                key=select_key,
                name=select_name,
                where=where_sql,
                order=order,
            ),
            args,
        ).fetchall()

        groups = []
        for row in rows:
            last_row = None
            if row["last_id"]:
                last_row = self.conn.execute(
                    "SELECT file_path FROM images WHERE id=?",
                    (row["last_id"],),
                ).fetchone()
            groups.append({
                "key": str(row["group_key"]),
                "name": str(row["group_name"]),
                "count": int(row["cnt"]),
                "cover_file": last_row["file_path"] if last_row else "",
            })
        return groups

    def channel_health(self, limit=200):
        """返回每个频道的最后入库时间、今日新增、总数（用于健康监控）。"""
        rows = self.conn.execute(
            """
            SELECT channel_key, channel_title,
                   COUNT(*) AS total,
                   MAX(created_at) AS last_at,
                   SUM(CASE WHEN date(datetime(created_at, '+8 hours')) =
                                 date('now', '+8 hours')
                            THEN 1 ELSE 0 END) AS today_count,
                   (SELECT updated_at FROM channel_cursors cc
                    WHERE cc.channel_key = images.channel_key) AS last_scan
            FROM images
            WHERE status='active'
            GROUP BY channel_key, channel_title
            ORDER BY last_at DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
        result = []
        for row in rows:
            result.append({
                "channel_key": row["channel_key"],
                "channel": row["channel_title"] or row["channel_key"],
                "total": int(row["total"] or 0),
                "today_count": int(row["today_count"] or 0),
                "last_at": row["last_at"],
                "last_scan": row["last_scan"],
            })
        return result

    def recent_processed(self, statuses=None, limit=30):
        """最近处理记录（错误/跳过/重复等），用于管理台错误面板。"""
        statuses = statuses or ["error"]
        placeholders = ",".join("?" for _ in statuses)
        rows = self.conn.execute(
            """
            SELECT channel_key, message_id, status, reason, created_at
            FROM processed
            WHERE status IN ({})
            ORDER BY created_at DESC
            LIMIT ?
            """.format(placeholders),
            list(statuses) + [int(limit)],
        ).fetchall()
        result = []
        for row in rows:
            result.append({
                "channel_key": row["channel_key"],
                "message_id": row["message_id"],
                "status": row["status"],
                "reason": row["reason"] or "",
                "time": row["created_at"],
            })
        return result


    # =====================================================
    # 收藏与标签
    # =====================================================

    def set_dhash(self, image_id, dhash):
        with self._lock:
            c = sqlite3.connect(self.path, timeout=15)
            try:
                c.execute(
                    "UPDATE images SET dhash=? WHERE id=?",
                    (str(dhash or "") if dhash else None, int(image_id)),
                )
                c.commit()
            finally:
                c.close()


    def bulk_set_dhash(self, items):
        """用独立连接批量写 dhash，避免与采集主连接并发事务冲突。
        items: iterable of (image_id, dhash)"""
        if not items:
            return 0
        with self._lock:
            c = sqlite3.connect(self.path, timeout=30)
            try:
                c.executemany(
                    "UPDATE images SET dhash=? WHERE id=?",
                    [(str(d or "") if d else None, int(i)) for i, d in items],
                )
                c.commit()
                return len(items)
            finally:
                c.close()

    def bulk_set_hashes(self, items):
        """批量补写 pHash/dHash；空值用 COALESCE 保留原值，不覆盖已有哈希。

        用独立连接写入，避免与采集主连接的并发事务冲突。
        items: iterable of (image_id, phash, dhash)，phash/dhash 为空串/None 表示缺省。
        """
        rows = []
        for item in items:
            image_id, phash_value, dhash_value = item[0], item[1], item[2]
            rows.append((str(phash_value) if phash_value else None,
                         str(dhash_value) if dhash_value else None,
                         int(image_id)))
        if not rows:
            return 0
        with self._lock:
            conn = sqlite3.connect(self.path, timeout=30)
            try:
                conn.executemany(
                    "UPDATE images SET phash=COALESCE(?, phash), "
                    "dhash=COALESCE(?, dhash) WHERE id=?",
                    rows,
                )
                conn.commit()
                return len(rows)
            finally:
                conn.close()

    def get_image_full(self, image_id):
        row = self.conn.execute(
            "SELECT id, category, channel_key, channel_title, message_id, message_date, "
            "file_path, sha256, phash, dhash, width, height, size_bytes, created_at, "
            "favorite, tags, status FROM images WHERE id=?",
            (int(image_id),),
        ).fetchone()
        return dict(row) if row else None

    def mark_duplicate_similar(self, image_id, kept_id, reason):
        """将 image_id 标记为相似重复（status=duplicate_similar），记录到 similar_dupes。
        保留行（不物理删除）以维持消息已处理状态 + 参与后续去重判定。"""
        with self._lock:
            self.conn.execute(
                "UPDATE images SET status='duplicate_similar' WHERE id=?",
                (int(image_id),),
            )
            self.conn.execute(
                "INSERT INTO similar_dupes (image_id, kept_id, reason) VALUES (?,?,?)",
                (int(image_id), int(kept_id), str(reason or "")[:300]),
            )
            self.conn.commit()
        return True

    def recent_similar_dupes(self, limit=20):
        rows = self.conn.execute(
            """SELECT d.id, d.image_id, d.kept_id, d.reason, d.created_at,
                       i.category, i.channel_title, i.file_path
                FROM similar_dupes d
                LEFT JOIN images i ON i.id=d.image_id
                ORDER BY d.id DESC LIMIT ?""",
            (max(1, int(limit)),),
        ).fetchall()
        return [dict(r) for r in rows]

    def set_favorite(self, image_id, favorite):
        cursor = self.conn.execute("UPDATE images SET favorite=? WHERE id=?", (1 if favorite else 0, int(image_id)))
        self.conn.commit()
        return cursor.rowcount > 0

    @classmethod
    def from_conn(cls, conn):
        """从外部 sqlite3 连接构造实例（webapi 复用连接用，避免 __new__ 拼凑缺属性）。"""
        obj = cls.__new__(cls)
        obj.conn = conn
        obj.path = Path(conn.execute("PRAGMA database_list").fetchone()[2])
        obj._lock = threading.RLock()
        return obj

    def set_tags(self, image_id, tags, source='manual'):
        """写入某一来源(manual/ai/rule)的标签：只替换该来源、保留其他来源，
        重新合并写回 images.tags 缓存，返回合并后的标签列表。"""
        if source not in ('manual','ai','rule'):
            raise ValueError('Unknown tag source')
        values = list(dict.fromkeys(t.strip() for t in str(tags or '').split(',') if t.strip()))
        with self._lock, self.conn:
            row = self.conn.execute('SELECT tags FROM images WHERE id=?',(image_id,)).fetchone()
            if not row:
                return []
            # 首次建立来源记录时，先把仅存于 tags 缓存的历史标签兜底为 legacy，避免被覆盖丢失
            tracked = self.conn.execute('SELECT 1 FROM image_tag_sources WHERE image_id=? LIMIT 1',(image_id,)).fetchone()
            if not tracked:
                self.conn.executemany('INSERT OR IGNORE INTO image_tag_sources VALUES (?,?,?)',
                    [(image_id,t.strip(),'legacy') for t in (row['tags'] or '').split(',') if t.strip()])
            # 只替换当前来源，保留 manual/ai/rule/legacy 其他来源（多来源并存合并模型）
            self.conn.execute('DELETE FROM image_tag_sources WHERE image_id=? AND source=?',(image_id,source))
            self.conn.executemany('INSERT OR IGNORE INTO image_tag_sources VALUES (?,?,?)',[(image_id,t,source) for t in values])
            merged = [r[0] for r in self.conn.execute('SELECT DISTINCT tag FROM image_tag_sources WHERE image_id=? ORDER BY tag',(image_id,))]
            self.conn.execute('UPDATE images SET tags=? WHERE id=?',(','.join(merged),image_id))
            return merged

    def remove_tags(self, image_id, tags, source=None):
        """删除图片的指定标签：从 image_tag_sources 删除记录（默认全部来源，
        source 指定时仅删该来源），并重新合并写回 images.tags。"""
        if isinstance(tags, str):
            values = [x.strip() for x in tags.split(',') if x.strip()]
        else:
            values = [str(x).strip() for x in (tags or []) if str(x).strip()]
        values = list(dict.fromkeys(values))
        with self._lock, self.conn:
            row = self.conn.execute('SELECT tags FROM images WHERE id=?',(image_id,)).fetchone()
            if not row:
                return []
            if values:
                marks = ','.join('?' * len(values))
                if source:
                    self.conn.execute(
                        'DELETE FROM image_tag_sources WHERE image_id=? AND tag IN (%s) AND source=?' % marks,
                        [image_id, *values, source])
                else:
                    self.conn.execute(
                        'DELETE FROM image_tag_sources WHERE image_id=? AND tag IN (%s)' % marks,
                        [image_id, *values])
            merged = [r[0] for r in self.conn.execute('SELECT DISTINCT tag FROM image_tag_sources WHERE image_id=? ORDER BY tag',(image_id,))]
            self.conn.execute('UPDATE images SET tags=? WHERE id=?',(','.join(merged),image_id))
        return merged

    def reset_ai_classify(self, ai_labels=None):
        """重置 AI 扫描状态；给出 AI 标签时保留人工及规则生成的其他标签。"""
        labels = {str(x).strip() for x in (ai_labels or []) if str(x).strip()}
        protected = {}
        for r in self.conn.execute("SELECT image_id, tag FROM image_tag_sources WHERE source IN ('manual','rule')"):
            protected.setdefault(r[0], set()).add(r[1])
        with self.conn:
            self.conn.execute("DELETE FROM image_ai_results")
            self.conn.execute("DELETE FROM ai_queue_meta WHERE key='version'")
            self.conn.execute("DELETE FROM image_tag_sources WHERE source='ai'")
        if not labels and not protected:
            cursor = self.conn.execute("UPDATE images SET ai_scanned=0, tags='' WHERE status='active'")
            self.conn.commit()
            return cursor.rowcount
        rows = self.conn.execute("SELECT id, tags FROM images WHERE status='active'").fetchall()
        updates = []
        for row in rows:
            kept = []
            seen = set()
            for tag in str(row["tags"] or "").split(","):
                tag = tag.strip()
                if tag and ((labels and tag not in labels) or tag in protected.get(row["id"], set())) and tag not in seen:
                    kept.append(tag); seen.add(tag)
            updates.append((",".join(kept), int(row["id"])))
        with self.conn:
            self.conn.executemany(
                "UPDATE images SET ai_scanned=0, tags=? WHERE id=?",
                updates,
            )
        with self.conn:
            self.conn.execute("DELETE FROM image_tag_sources WHERE source='legacy' AND NOT EXISTS (SELECT 1 FROM images i WHERE i.id=image_tag_sources.image_id AND instr(','||i.tags||',', ','||image_tag_sources.tag||',')>0)")
        return len(updates)

    def get_image(self, image_id):
        row = self.conn.execute(
            "SELECT id, category, channel_key, channel_title, message_id, message_date, "
            "file_path, width, height, size_bytes, created_at, favorite, tags FROM images WHERE id=?",
            (int(image_id),),
        ).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "category": row["category"],
            "channel": row["channel_title"] or row["channel_key"],
            "message_date": row["message_date"],
            "file_path": row["file_path"],
            "width": row["width"],
            "height": row["height"],
            "size": row["size_bytes"] or 0,
            "created_at": row["created_at"],
            "favorite": int(row["favorite"] or 0),
            "tags": (row["tags"] or "").strip(),
        }


    # =====================================================
    # 统计分析（图库统计面板）
    # =====================================================

    def analytics(self, trend_days=14):
        """图库统计分析：分类占比、每日入库趋势、频道热度排行。"""
        cat_rows = self.conn.execute(
            """
            SELECT category AS name,
                   COUNT(*) AS count,
                   COALESCE(SUM(size_bytes), 0) AS size_bytes
            FROM images
            WHERE status = 'active'
            GROUP BY category
            ORDER BY count DESC
            """
        ).fetchall()

        trend_rows = self.conn.execute(
            """
            SELECT substr(created_at, 1, 10) AS day,
                   COUNT(*) AS count
            FROM images
            WHERE status = 'active'
            GROUP BY day
            ORDER BY day DESC
            LIMIT ?
            """,
            (int(trend_days),),
        ).fetchall()

        channel_rows = self.conn.execute(
            """
            SELECT COALESCE(NULLIF(channel_title, ''), channel_key) AS name,
                   COUNT(*) AS count
            FROM images
            WHERE status = 'active'
            GROUP BY channel_key
            ORDER BY count DESC
            LIMIT 20
            """
        ).fetchall()

        tag_rows = self.conn.execute(
            """
            SELECT tags FROM images
            WHERE status = 'active' AND tags IS NOT NULL AND tags != ''
            """
        ).fetchall()
        tag_count = {}
        for (tags,) in tag_rows:
            for t in (tags or "").split(","):
                t = (t or "").strip()
                if t:
                    tag_count[t] = tag_count.get(t, 0) + 1
        tag_list = [
            {"name": k, "count": v}
            for k, v in sorted(tag_count.items(), key=lambda x: -x[1])
        ]

        return {
            "categories": [
                {"name": r["name"], "count": r["count"], "size_bytes": r["size_bytes"]}
                for r in cat_rows
            ],
            "trend": [
                {"day": r["day"], "count": r["count"]}
                for r in trend_rows
            ],
            "channels": [
                {"name": r["name"], "count": r["count"]}
                for r in channel_rows
            ],
            "tags": tag_list,
        }


    # =====================================================
    # 关闭数据库
    # =====================================================

    def close(self):

        try:

            self.conn.commit()

        except Exception:

            pass

        try:

            self.conn.close()

        except Exception:

            pass
