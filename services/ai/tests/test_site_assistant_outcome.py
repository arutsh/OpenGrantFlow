"""`site_assistant.ask` reports which of the four outcomes happened (design.md Decision 2)."""

from unittest.mock import AsyncMock, patch

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.services import site_assistant
from app.services.provider import ResolvedModel
from tests.test_site_assistant_routes import _chunk, _seeded_prompt

STRONG = [_chunk("export", score=0.6), _chunk("reports", score=0.3)]
WEAK = [_chunk("export", score=0.001)]


def _tool(args: dict):
    def respond(messages, info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    return respond


def _raise(messages, info: AgentInfo) -> ModelResponse:
    raise RuntimeError("provider down")


def _plain_text(messages, info: AgentInfo) -> ModelResponse:
    return ModelResponse(parts=[TextPart("not a tool call")])


async def _ask(respond, chunks):
    resolved = ResolvedModel(FunctionModel(respond), "anthropic", "test-model")
    with (
        patch.object(site_assistant, "retrieve", AsyncMock(return_value=chunks)),
        patch.object(site_assistant, "load_prompt", AsyncMock(return_value=_seeded_prompt())),
    ):
        return await site_assistant.ask(None, "How do I export?", None, resolved)


@pytest.mark.anyio
async def test_answered_carries_model_identity():
    result = await _ask(
        _tool({"answer": "Use Export.", "cited_chunk_ids": ["export"], "answerable": True}), STRONG
    )
    assert result.outcome == "answered"
    assert result.response.answerable is True
    assert [c.content_id for c in result.chunks] == ["export", "reports"]
    assert (result.provider, result.model, result.prompt_version) == (
        "anthropic",
        "test-model",
        "v1",
    )


@pytest.mark.anyio
async def test_model_refusal_is_refused():
    result = await _ask(
        _tool({"answer": "Not on this site.", "cited_chunk_ids": [], "answerable": False}), STRONG
    )
    assert result.outcome == "refused"
    assert result.response.answerable is False
    assert result.model == "test-model"


@pytest.mark.anyio
async def test_dropped_citations_are_refused():
    result = await _ask(
        _tool({"answer": "Use Export.", "cited_chunk_ids": ["made-up"], "answerable": True}), STRONG
    )
    assert result.outcome == "refused"


@pytest.mark.anyio
@pytest.mark.parametrize("respond", [_raise, _plain_text], ids=["raised", "invalid-output"])
async def test_model_error_is_failed_not_refused(respond):
    result = await _ask(respond, STRONG)
    assert result.outcome == "failed"
    assert result.response.answerable is False
    assert result.response.answer == site_assistant.FALLBACK_ANSWER
    assert result.prompt_version == "v1"


@pytest.mark.anyio
async def test_weak_retrieval_short_circuits_without_model_fields():
    called = []

    def respond(messages, info: AgentInfo) -> ModelResponse:
        called.append(True)
        raise AssertionError("model must not be called")

    result = await _ask(respond, WEAK)
    assert result.outcome == "short_circuited"
    assert called == []
    assert [c.content_id for c in result.chunks] == ["export"]
    assert (result.provider, result.model, result.prompt_version) == (None, None, None)
