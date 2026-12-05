"""Fail-open write of one site-assistant question record (design.md Decision 4).
Its own session, so a failed insert can never touch the request's session or the answer."""

import uuid
from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.session import AsyncSessionLocal
from app.models.site_assistant_question import SiteAssistantQuestion
from app.services.site_assistant import AskOutcome

logger = get_logger(__name__)

session_factory: Callable[[], AsyncSession] = AsyncSessionLocal


def build_record(
    question: str, persona: str | None, country: str | None, result: AskOutcome
) -> SiteAssistantQuestion:
    called = result.outcome != "short_circuited"
    return SiteAssistantQuestion(
        id=uuid.uuid4(),
        question=question,
        persona=persona,
        country=country,
        retrieved=[{"content_id": c.content_id, "score": c.score} for c in result.chunks],
        outcome=result.outcome,
        answer=result.response.answer if called else None,
        cited_ids=[c.content_id for c in result.response.citations],
        provider=result.provider,
        model=result.model,
        prompt_version=result.prompt_version,
    )


async def record_question(
    question: str, persona: str | None, country: str | None, result: AskOutcome
) -> uuid.UUID | None:
    """Insert the record and return its id, or None (logging the error type only) on failure."""
    try:
        record = build_record(question, persona, country, result)
        async with session_factory() as session:
            session.add(record)
            await session.commit()
        return record.id
    except Exception as exc:
        logger.error("site_assistant_record_failed", error_type=type(exc).__name__)
        return None
