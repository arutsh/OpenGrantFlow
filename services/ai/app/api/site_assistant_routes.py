"""Anonymous site assistant (specs/site-assistant). No user-auth dependency, so no tenant data."""

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.session import get_db
from app.models.site_assistant_question import SiteAssistantQuestion
from app.services import geoip, site_assistant, site_assistant_records
from app.services.human_verification import HumanVerifier, get_human_verifier
from app.services.pii_redaction import redact
from app.services.provider import resolve_site_assistant_model
from app.services.rate_limiter import (
    CapStoreUnavailable,
    DailyCapReached,
    enforce_daily_cap,
    hash_client_ip,
)
from app.services.site_retrieval import Persona

router = APIRouter(prefix="/ai/site-assistant", tags=["Site Assistant"])

PER_IP_SCOPE = "site-assistant-ip"
GLOBAL_SCOPE = "site-assistant-global"
FEEDBACK_SCOPE = "site-assistant-feedback-ip"


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    persona: Persona | None = None


FeedbackReason = Literal["incorrect", "did_not_answer", "outdated", "missing_information", "other"]


class FeedbackRequest(BaseModel):
    """No free-text field: extra keys are rejected, and a reason only goes with thumbs-down."""

    model_config = ConfigDict(extra="forbid")

    answer_id: uuid.UUID
    rating: Literal["up", "down"]
    reason: FeedbackReason | None = None

    @model_validator(mode="after")
    def _reason_only_with_down(self) -> "FeedbackRequest":
        if self.reason is not None and self.rating != "down":
            raise ValueError("reason is only accepted with rating 'down'")
        return self


class SiteAssistantConfig(BaseModel):
    enabled: bool
    max_question_chars: int


@contextmanager
def _cap_errors_as_http() -> Generator[None, None, None]:
    try:
        yield
    except DailyCapReached as exc:
        raise HTTPException(
            status_code=429,
            detail={"code": "daily_cap_reached"},
            headers={"Retry-After": str(exc.retry_after)},
        ) from None
    except CapStoreUnavailable:
        raise HTTPException(status_code=503, detail={"code": "assistant_unavailable"}) from None


def _require_enabled() -> None:
    if not settings.SITE_ASSISTANT_ENABLED:
        raise HTTPException(status_code=404)


@router.get("/config", response_model=SiteAssistantConfig)
async def site_assistant_config() -> SiteAssistantConfig:
    return SiteAssistantConfig(
        enabled=settings.SITE_ASSISTANT_ENABLED,
        max_question_chars=settings.SITE_ASSISTANT_MAX_QUESTION_CHARS,
    )


@router.post(
    "/ask", response_model=site_assistant.AskResponse, dependencies=[Depends(_require_enabled)]
)
async def ask_route(
    body: AskRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    verifier: HumanVerifier = Depends(get_human_verifier),
) -> site_assistant.AskResponse:
    question = body.question.strip()
    if not question or len(question) > settings.SITE_ASSISTANT_MAX_QUESTION_CHARS:
        raise HTTPException(status_code=422, detail={"code": "invalid_question_length"})
    # Redact once, after the length check: retrieval, the model and any record see only this.
    redaction = redact(question)

    # Uvicorn's proxy-headers resolve client.host from the X-Forwarded-For the gateway overwrites.
    client_ip = request.client.host if request.client else "unknown"
    with _cap_errors_as_http():
        await enforce_daily_cap(
            PER_IP_SCOPE, hash_client_ip(client_ip), settings.site_assistant_per_ip_cap
        )

    if not await verifier.verify(request):
        raise HTTPException(status_code=403, detail={"code": "verification_failed"})

    resolved = resolve_site_assistant_model()
    if resolved is None:
        raise HTTPException(status_code=503, detail={"code": "assistant_unavailable"})

    async def _enforce_global_cap() -> None:
        await enforce_daily_cap(GLOBAL_SCOPE, "all", settings.site_assistant_global_cap)

    try:
        with _cap_errors_as_http():
            result = await site_assistant.ask(
                db,
                redaction.text,
                body.persona,
                resolved,
                before_model_call=_enforce_global_cap,
                redaction_counts=redaction.counts,
            )
    except site_assistant.SiteAssistantUnavailable:
        raise HTTPException(status_code=503, detail={"code": "assistant_unavailable"}) from None

    answer_id = await site_assistant_records.record_question(
        redaction.text, body.persona, geoip.country_for(client_ip), result
    )
    return result.response.model_copy(update={"answer_id": answer_id})


@router.post("/feedback", status_code=204, dependencies=[Depends(_require_enabled)])
async def feedback_route(
    body: FeedbackRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> Response:
    client_ip = request.client.host if request.client else "unknown"
    with _cap_errors_as_http():
        await enforce_daily_cap(
            FEEDBACK_SCOPE,
            hash_client_ip(client_ip),
            settings.SITE_ASSISTANT_FEEDBACK_PER_IP_DAILY_CAP,
        )

    # A later rating replaces the earlier one; an unknown or purged id matches no row.
    result = await db.execute(
        update(SiteAssistantQuestion)
        .where(SiteAssistantQuestion.id == body.answer_id)
        .values(rating=body.rating, reason=body.reason, rated_at=datetime.now(timezone.utc))
    )
    await db.commit()
    if getattr(result, "rowcount", 0) == 0:
        raise HTTPException(status_code=404)
    return Response(status_code=204)
