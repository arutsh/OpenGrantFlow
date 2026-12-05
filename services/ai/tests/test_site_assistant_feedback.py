"""POST /site-assistant/feedback against Postgres (specs/site-assistant-feedback, feedback)."""

import uuid

import pytest
from sqlalchemy import text

from app.api import site_assistant_routes
from app.core.config import settings
from app.services import rate_limiter, site_assistant_records
from main import app
from tests.postgres_schema import requires_postgres
from tests.test_site_assistant_records import records  # noqa: F401
from tests.test_site_assistant_routes import (  # noqa: F401
    _TESTCLIENT_IP,
    _ask,
    _cap_key,
    _seed,
    assistant,
)

FEEDBACK = "/api/v1/ai/site-assistant/feedback"
pytestmark = requires_postgres


@pytest.fixture
def answered(assistant, records):  # noqa: F811
    """An answered question whose record exists; feedback writes go to the same schema."""

    async def _db():
        async with site_assistant_records.session_factory() as session:
            yield session

    app.dependency_overrides[site_assistant_routes.get_db] = _db
    answer_id = _ask(assistant).json()["answer_id"]
    assert answer_id is not None
    return {"client": assistant["client"], "id": answer_id, "db": records, "state": assistant}


def _rate(answered, **body):
    return answered["client"].post(FEEDBACK, json={"answer_id": answered["id"], **body})


def _rating(answered) -> tuple:
    with answered["db"].connect() as conn:
        row = conn.execute(text("SELECT rating, reason, rated_at FROM site_assistant_questions"))
        return tuple(row.one())


def test_thumbs_down_with_reason_is_stored(answered):
    resp = _rate(answered, rating="down", reason="outdated")
    assert resp.status_code == 204
    assert resp.content == b""
    rating, reason, rated_at = _rating(answered)
    assert (rating, reason) == ("down", "outdated")
    assert rated_at is not None


def test_changing_rating_keeps_only_the_latest(answered):
    assert _rate(answered, rating="down", reason="incorrect").status_code == 204
    assert _rate(answered, rating="up").status_code == 204
    rating, reason, _ = _rating(answered)
    assert (rating, reason) == ("up", None)


@pytest.mark.parametrize(
    "body",
    [
        {"rating": "up", "reason": "outdated"},
        {"rating": "down", "comment": "the answer was wrong"},
        {"rating": "down", "reason": "free text here"},
        {"rating": "meh"},
    ],
    ids=["reason-with-up", "extra-text-field", "unknown-reason", "unknown-rating"],
)
def test_invalid_feedback_is_rejected_and_not_stored(answered, body):
    assert _rate(answered, **body).status_code == 422
    assert _rating(answered)[0] is None


def test_unknown_answer_id_returns_404(answered):
    resp = answered["client"].post(FEEDBACK, json={"answer_id": str(uuid.uuid4()), "rating": "up"})
    assert resp.status_code == 404
    assert _rating(answered)[0] is None


def test_disabled_assistant_returns_404(answered, monkeypatch):
    monkeypatch.setattr(settings, "SITE_ASSISTANT_ENABLED", False)
    assert _rate(answered, rating="up").status_code == 404
    assert _rating(answered)[0] is None


def test_feedback_has_its_own_per_ip_cap(answered, monkeypatch):
    monkeypatch.setattr(settings, "SITE_ASSISTANT_FEEDBACK_PER_IP_DAILY_CAP", 2)
    assert _rate(answered, rating="up").status_code == 204
    assert _rate(answered, rating="down").status_code == 204
    resp = _rate(answered, rating="up")
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers
    assert _rating(answered)[0] == "down"
    # Asking still works: the ask cap is a separate counter.
    assert _ask(answered["state"]).status_code == 200


def test_feedback_cap_keys_on_hashed_ip(answered):
    subject = rate_limiter.hash_client_ip(_TESTCLIENT_IP)
    key = _cap_key(site_assistant_routes.FEEDBACK_SCOPE, subject)
    _seed(answered["state"], key, settings.SITE_ASSISTANT_FEEDBACK_PER_IP_DAILY_CAP)
    assert _rate(answered, rating="up").status_code == 429
