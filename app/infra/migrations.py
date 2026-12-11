"""Lightweight startup migrations for SQLite (no Alembic).

Only additive schema changes run here (new tables or columns), because they run on every start,
unreviewed. A data migration that reinterprets existing rows (e.g. backfilling Learners and Courses,
#49) is an explicit, human-triggered command that backs up the database first and refuses to run
without the backup. Never add one to run_migrations().
"""

import logging

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)


def run_migrations(engine: Engine) -> None:
    """Apply any schema changes that create_all() cannot handle (e.g. new columns)."""
    with engine.connect() as conn:
        _add_column_if_missing(conn, "conversations", "name", "VARCHAR(256)")
        _add_ended_at_and_mark_existing(conn)
        _add_column_if_missing(
            conn, "conversations", "user_id", "VARCHAR(256) NOT NULL DEFAULT 'default'"
        )
        _add_column_if_missing(conn, "conversations", "prompt_slug", "VARCHAR(128)")
        _add_column_if_missing(conn, "conversations", "session_length_minutes", "INTEGER")
        _add_column_if_missing(conn, "conversations", "objective_met", "BOOLEAN NOT NULL DEFAULT 0")
        _add_column_if_missing(conn, "conversations", "framing_turns_required", "INTEGER")


def _add_ended_at_and_mark_existing(conn) -> None:
    """Add ended_at to conversations and mark all pre-existing rows as ended (one-time)."""
    rows = conn.execute(text("PRAGMA table_info(conversations)")).fetchall()
    existing = {row[1] for row in rows}
    if "ended_at" not in existing:
        conn.execute(text("ALTER TABLE conversations ADD COLUMN ended_at TIMESTAMP"))
        conn.execute(text("UPDATE conversations SET ended_at = created_at WHERE ended_at IS NULL"))
        conn.commit()
        logger.info("Migration: added conversations.ended_at, marked existing rows as ended")


def _add_column_if_missing(conn, table: str, column: str, col_type: str) -> None:
    rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
    existing = {row[1] for row in rows}
    if column not in existing:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}"))
        conn.commit()
        logger.info("Migration: added column %s.%s", table, column)
