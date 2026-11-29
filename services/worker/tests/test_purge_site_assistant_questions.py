"""90-day retention for site-assistant question records (specs/site-assistant-feedback)."""

import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url

import celery_app
from tasks.ai.purge_site_assistant_questions import _purge

NOW = datetime(2026, 11, 29, 3, 15, tzinfo=timezone.utc)
PG_URL = os.environ.get("AI_TEST_POSTGRES_URL")


def _mock_engine(rowcount: int = 0):
    conn = MagicMock()
    conn.execute.return_value = MagicMock(rowcount=rowcount)

    @contextmanager
    def begin():
        yield conn

    engine = MagicMock()
    engine.begin = begin
    return engine, conn


def test_purge_returns_deleted_count():
    engine, _ = _mock_engine(rowcount=4)
    assert _purge(engine=engine, days=90, now=NOW) == {"deleted": 4}


def test_cutoff_drops_91_day_rows_and_keeps_89_day_rows():
    engine, conn = _mock_engine()
    _purge(engine=engine, days=90, now=NOW)
    sql, params = conn.execute.call_args[0]
    assert "DELETE FROM site_assistant_questions WHERE created_at < :cutoff" in str(sql)
    assert NOW - timedelta(days=91) < params["cutoff"] < NOW - timedelta(days=89)


def test_default_retention_is_90_days():
    engine, conn = _mock_engine()
    _purge(engine=engine, now=NOW)
    assert conn.execute.call_args[0][1]["cutoff"] == NOW - timedelta(days=90)


def test_purge_runs_daily_after_session_cleanup():
    entry = celery_app.app.conf.beat_schedule["purge-site-assistant-questions-daily"]
    assert entry["task"] == "tasks.ai.purge_site_assistant_questions"
    assert (entry["schedule"].hour, entry["schedule"].minute) == ({3}, {15})


@pytest.mark.skipif(not PG_URL, reason="AI_TEST_POSTGRES_URL not set")
def test_purge_against_postgres_deletes_only_expired_rows():
    schema = f"purge_{uuid.uuid4().hex[:12]}"
    url = make_url(PG_URL).set(drivername="postgresql+psycopg2")
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE site_assistant_questions ("
                    "id text PRIMARY KEY, created_at timestamptz NOT NULL, rating text)"
                )
            )
            for row_id, age in (("old", 91), ("recent", 89)):
                conn.execute(
                    text("INSERT INTO site_assistant_questions VALUES (:id, :at, 'down')"),
                    {"id": row_id, "at": NOW - timedelta(days=age)},
                )
        assert _purge(engine=engine, days=90, now=NOW) == {"deleted": 1}
        with engine.connect() as conn:
            left = conn.execute(text("SELECT id, rating FROM site_assistant_questions")).all()
        assert [tuple(r) for r in left] == [("recent", "down")]
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()
