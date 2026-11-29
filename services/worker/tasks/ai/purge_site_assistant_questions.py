"""Delete site-assistant question records (and their feedback columns) past retention.
Mirrors cleanup_sessions.py: a sync engine on the ai database, run daily from beat."""

from datetime import datetime, timedelta, timezone

from celery_app import app
from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url

_engine = None


def _get_engine():
    global _engine
    if _engine is None:
        from config import settings

        url = make_url(settings.AI_DATABASE_URL).set(drivername="postgresql+psycopg2")
        _engine = create_engine(url)
    return _engine


def _purge(engine=None, days: int | None = None, now: datetime | None = None):
    if engine is None:
        engine = _get_engine()
    if days is None:
        from config import settings

        days = settings.SITE_ASSISTANT_RETENTION_DAYS
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    with engine.begin() as conn:
        result = conn.execute(
            text("DELETE FROM site_assistant_questions WHERE created_at < :cutoff"),
            {"cutoff": cutoff},
        )
        return {"deleted": result.rowcount}


@app.task(name="tasks.ai.purge_site_assistant_questions")
def run():
    return _purge()
