"""Question records through the real route against Postgres (specs/site-assistant-feedback)."""

import logging
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.site_assistant_question import SiteAssistantQuestion
from app.services import geoip, rate_limiter, site_assistant, site_assistant_records
from main import app
from tests.postgres_schema import PG_URL, requires_postgres
from tests.test_site_assistant_routes import (  # noqa: F401
    ASK,
    _ask,
    _chunk,
    _seed_global,
    _seed_ip,
    assistant,
)

REAL_RECORD = site_assistant_records.record_question
pytestmark = requires_postgres


class _GermanyReader:
    def get(self, ip_address: str):
        return {"country": {"iso_code": "DE"}}


@pytest.fixture
def records(assistant):  # noqa: F811
    """Real record writes into a throwaway schema; yields a sync engine to read rows back."""
    schema = f"records_{uuid.uuid4().hex[:12]}"
    sync_url = make_url(PG_URL).set(drivername="postgresql+psycopg2")
    admin = create_engine(sync_url)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    reader = create_engine(sync_url, connect_args={"options": f"-csearch_path={schema}"})
    SiteAssistantQuestion.__table__.create(reader)
    # NullPool: the app writes on TestClient's own event loop, so no connection is reused.
    writer = create_async_engine(
        make_url(PG_URL).set(drivername="postgresql+asyncpg"),
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": schema}},
    )
    geoip.set_reader(_GermanyReader())
    try:
        with (
            patch.object(site_assistant_records, "record_question", REAL_RECORD),
            patch.object(
                site_assistant_records,
                "session_factory",
                async_sessionmaker(writer, expire_on_commit=False),
            ),
        ):
            yield reader
    finally:
        geoip.set_reader(None)
        reader.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def _rows(engine) -> list[dict]:
    with engine.connect() as conn:
        result = conn.execute(text("SELECT * FROM site_assistant_questions"))
        return [dict(row._mapping) for row in result]


def test_answered_question_writes_one_redacted_row_with_country(assistant, records):  # noqa: F811
    resp = _ask(assistant, question="Can jane@example.org export budgets?", persona="grantee")
    assert resp.status_code == 200
    rows = _rows(records)
    assert len(rows) == 1
    row = rows[0]
    assert str(row["id"]) == resp.json()["answer_id"]
    assert row["question"] == "Can [email] export budgets?"
    assert row["persona"] == "grantee"
    assert row["country"] == "DE"
    assert row["outcome"] == "answered"
    assert row["answer"] == "Use Export."
    assert row["cited_ids"] == ["export"]
    assert row["retrieved"] == [
        {"content_id": "export", "score": 0.5},
        {"content_id": "reports", "score": 0.3},
    ]
    assert (row["provider"], row["model"], row["prompt_version"]) == (
        "anthropic",
        "test-model",
        "v1",
    )
    assert row["rating"] is None and row["created_at"] is not None


def test_record_holds_no_ip_hash_or_headers(assistant, records):  # noqa: F811
    _ask(assistant)
    row = _rows(records)[0]
    assert set(row) == {c.name for c in SiteAssistantQuestion.__table__.columns}
    dumped = repr(row)
    assert "testclient" not in dumped
    assert rate_limiter.hash_client_ip("testclient") not in dumped


def test_short_circuit_is_recorded_without_model_fields(assistant, records):  # noqa: F811
    assistant["chunks"] = [_chunk("export", score=0.001)]
    resp = _ask(assistant)
    assert resp.status_code == 200
    row = _rows(records)[0]
    assert row["outcome"] == "short_circuited"
    assert row["retrieved"] == [{"content_id": "export", "score": 0.001}]
    assert row["answer"] is None and row["cited_ids"] == []
    assert (row["provider"], row["model"], row["prompt_version"]) == (None, None, None)
    assert assistant["model"].calls == []


def test_rejected_requests_write_nothing(assistant, records):  # noqa: F811
    assert assistant["client"].post(ASK, json={"question": "x" * 501}).status_code == 422

    _seed_global(assistant, 300)
    assert _ask(assistant).status_code == 429

    with patch.object(
        site_assistant, "load_prompt", AsyncMock(side_effect=ValueError("No active prompt"))
    ):
        assert _ask(assistant).status_code == 503

    class _Reject:
        async def verify(self, request) -> bool:
            return False

    from app.api import site_assistant_routes

    app.dependency_overrides[site_assistant_routes.get_human_verifier] = _Reject
    assert _ask(assistant).status_code == 403
    del app.dependency_overrides[site_assistant_routes.get_human_verifier]

    _seed_ip(assistant, 20)
    assert _ask(assistant).status_code == 429
    assert _rows(records) == []


def test_insert_failure_still_answers_and_logs_type_only(assistant, records, caplog):  # noqa: F811
    def _broken():
        raise ConnectionError("db at 10.0.0.5 refused jane@example.org")

    with (
        patch.object(site_assistant_records, "session_factory", _broken),
        caplog.at_level(logging.ERROR),
    ):
        resp = _ask(assistant, question="Can jane@example.org export budgets?")
    assert resp.status_code == 200
    body = resp.json()
    assert body["answer"] == "Use Export." and body["answer_id"] is None
    failures = [r for r in caplog.records if "site_assistant_record_failed" in r.getMessage()]
    assert len(failures) == 1
    logged = repr([r.getMessage() for r in caplog.records] + [r.__dict__ for r in failures])
    assert "ConnectionError" in logged
    for leaked in ("jane", "[email]", "export budgets", "Use Export.", "10.0.0.5"):
        assert leaked not in logged
    assert _rows(records) == []
