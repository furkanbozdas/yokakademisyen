import logging
import aiosqlite
from datetime import datetime
from typing import List, Dict, Any
from config import Paths

logger = logging.getLogger(__name__)


class StateManager:
    def __init__(self) -> None:
        self.db_path = str(Paths.DB_PATH)

    async def init_db(self) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("PRAGMA journal_mode=WAL")
            await db.execute("PRAGMA synchronous=NORMAL")
            await db.execute("""
                CREATE TABLE IF NOT EXISTS universities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT,
                    token TEXT UNIQUE,
                    total_ids INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'pending',
                    error_msg TEXT,
                    updated_at TEXT
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS academic_ids (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    author_id TEXT UNIQUE,
                    university_id INTEGER,
                    status TEXT DEFAULT 'pending'
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    author_id TEXT UNIQUE,
                    raw_json TEXT,
                    status TEXT DEFAULT 'pending',
                    error_msg TEXT,
                    updated_at TEXT
                )
            """)
            # Eksik sütunları güvenli şekilde ekle (migration)
            for col_def in [
                ("universities", "token", "TEXT"),
                ("universities", "total_ids", "INTEGER DEFAULT 0"),
                ("universities", "error_msg", "TEXT"),
                ("universities", "updated_at", "TEXT"),
            ]:
                try:
                    await db.execute(f"ALTER TABLE {col_def[0]} ADD COLUMN {col_def[1]} {col_def[2]}")
                except Exception:
                    pass
            await db.commit()

    # ── Universities ─────────────────────────────────────────────────────────

    async def save_universities(self, universities: list[dict]) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            saved = 0
            for u in universities:
                try:
                    await db.execute(
                        "INSERT OR IGNORE INTO universities (name, token, status) VALUES (?, ?, 'pending')",
                        (u["name"], u["token"]),
                    )
                    saved += 1
                except Exception as e:
                    logger.warning("Üniversite kaydedilemedi: %s | %s", u.get("name"), e)
            await db.commit()
            return saved

    async def get_pending_universities(self) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT id, name, token FROM universities WHERE status='pending' ORDER BY name"
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def mark_university_done(self, token: str, total_ids: int = 0) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE universities SET status='done', total_ids=?, updated_at=? WHERE token=?",
                (total_ids, datetime.now().isoformat(), token),
            )
            await db.commit()

    async def mark_university_error(self, token: str, error_msg: str) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE universities SET status='error', error_msg=?, updated_at=? WHERE token=?",
                (error_msg, datetime.now().isoformat(), token),
            )
            await db.commit()

    # ── Academic IDs ─────────────────────────────────────────────────────────

    async def save_academic_ids(self, author_ids: list[str], university_id: int) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            saved = 0
            for aid in author_ids:
                try:
                    await db.execute(
                        "INSERT OR IGNORE INTO academic_ids (author_id, university_id, status) VALUES (?, ?, 'pending')",
                        (aid, university_id),
                    )
                    saved += 1
                except Exception:
                    pass
            await db.commit()
            return saved

    async def get_pending_academic_ids(self) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT author_id, university_id FROM academic_ids WHERE status='pending'"
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def mark_academic_id_done(self, author_id: str) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE academic_ids SET status='done' WHERE author_id=?", (author_id,)
            )
            await db.commit()

    # ── Profiles ─────────────────────────────────────────────────────────────

    async def save_profile(self, author_id: str, raw_json: str) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """INSERT OR REPLACE INTO profiles
                   (author_id, raw_json, status, updated_at)
                   VALUES (?, ?, 'done', ?)""",
                (author_id, raw_json, datetime.now().isoformat()),
            )
            await db.execute(
                "UPDATE academic_ids SET status='done' WHERE author_id=?", (author_id,)
            )
            await db.commit()

    async def mark_profile_error(self, author_id: str, error_msg: str) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """INSERT OR REPLACE INTO profiles
                   (author_id, status, error_msg, updated_at)
                   VALUES (?, 'error', ?, ?)""",
                (author_id, error_msg, datetime.now().isoformat()),
            )
            await db.execute(
                "UPDATE academic_ids SET status='error' WHERE author_id=?", (author_id,)
            )
            await db.commit()

    async def reset_profiles(self) -> None:
        """Tüm profilleri sil, academic_ids'i pending'e döndür."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM profiles")
            await db.execute("UPDATE academic_ids SET status='pending'")
            await db.commit()
        logger.info("Profiles temizlendi, academic_ids pending'e döndürüldü.")

    async def reset_profiles_only(self) -> None:
        """Sadece profilleri sil (academic_ids'e dokunma)."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM profiles")
            await db.execute("UPDATE academic_ids SET status='pending'")
            await db.commit()
        logger.info("Profiles silindi.")

    # ── Stats & Queries ───────────────────────────────────────────────────────

    async def get_stats(self) -> Dict[str, Dict[str, int]]:
        stats = {}
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            for table in ["universities", "academic_ids", "profiles"]:
                async with db.execute(
                    f"SELECT status, COUNT(*) as count FROM {table} GROUP BY status"
                ) as cur:
                    rows = await cur.fetchall()
                    stats[table] = {r["status"]: r["count"] for r in rows}
        return stats

    async def get_all_done_profiles(self) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT author_id, raw_json FROM profiles WHERE status='done'"
            ) as cur:
                return [dict(r) for r in await cur.fetchall()]

    async def get_university_progress(self) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT name, status FROM universities") as cur:
                return [dict(r) for r in await cur.fetchall()]
