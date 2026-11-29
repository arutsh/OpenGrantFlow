"""scripts/site_assistant_review.py: export filters (Postgres) and scripted promotion."""

import importlib.util
import io
import json
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.site_assistant_question import SiteAssistantQuestion
from tests.evals.retrieval_eval import DATASET_PATH, load_dataset
from tests.postgres_schema import postgres_schema_session, requires_postgres

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "site_assistant_review.py"
_spec = importlib.util.spec_from_file_location("site_assistant_review", _SCRIPT)
assert _spec and _spec.loader
review = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(review)

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
KNOWN = {"ngo-guide.5-reports-receipts", "ngo-guide.2-creating-a-budget"}


def _record(age_days: int, outcome: str = "answered", rating: str | None = None, **extra):
    return SiteAssistantQuestion(
        id=uuid.uuid4(),
        created_at=NOW - timedelta(days=age_days),
        question=f"q {age_days} {outcome} {rating}",
        persona=None,
        country="DE",
        retrieved=[{"content_id": "ngo-guide.5-reports-receipts", "score": 0.4}],
        outcome=outcome,
        answer=None if outcome == "short_circuited" else "An answer.",
        cited_ids=[],
        rating=rating,
        reason="outdated" if rating == "down" else None,
        **extra,
    )


async def _export(records, **filters) -> list[dict]:
    async with postgres_schema_session("review_export", [SiteAssistantQuestion.__table__]) as db:
        db.add_all(records)
        await db.commit()
        out = io.StringIO()
        factory = async_sessionmaker(db.bind, expire_on_commit=False)
        count = await review.export_records(factory, out, now=NOW, **filters)
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert count == len(lines)
    return lines


@requires_postgres
@pytest.mark.anyio
async def test_export_negative_feedback_from_last_30_days_only():
    wanted = _record(3, rating="down")
    rows = await _export(
        [wanted, _record(3, rating="up"), _record(3), _record(40, rating="down")],
        days=30,
        ratings=["down"],
    )
    assert [r["id"] for r in rows] == [str(wanted.id)]
    assert (rows[0]["rating"], rows[0]["reason"]) == ("down", "outdated")


@requires_postgres
@pytest.mark.anyio
async def test_export_rating_and_outcome_select_either():
    down = _record(5, rating="down")
    short = _record(4, outcome="short_circuited")
    rows = await _export(
        [down, short, _record(2), _record(1, outcome="failed")],
        days=30,
        ratings=["down"],
        outcomes=["short_circuited"],
    )
    assert {r["id"] for r in rows} == {str(down.id), str(short.id)}


@requires_postgres
@pytest.mark.anyio
async def test_export_holds_only_stored_fields():
    (row,) = await _export([_record(1, rating="down")], days=30)
    # Pinned on purpose: a new model column must be a deliberate choice to export.
    assert set(row) == {
        "id",
        "created_at",
        "question",
        "persona",
        "country",
        "retrieved",
        "outcome",
        "answer",
        "cited_ids",
        "provider",
        "model",
        "prompt_version",
        "rating",
        "reason",
        "rated_at",
    }


# Promotion


def _export_file(tmp_path: Path, **overrides) -> tuple[Path, str]:
    record_id = str(uuid.uuid4())
    record = {
        "id": record_id,
        "created_at": NOW.isoformat(),
        "question": "Once it's submitted can I still edit it?",
        "persona": "grantee",
        "country": "DE",
        "retrieved": [{"content_id": "ngo-guide.5-reports-receipts", "score": 0.3}],
        "outcome": "refused",
        "answer": "Fallback.",
        "cited_ids": [],
        "rating": "down",
        "reason": "did_not_answer",
        **overrides,
    }
    path = tmp_path / "batch.site-review.jsonl"
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    return path, record_id


def _dataset_copy(tmp_path: Path) -> Path:
    path = tmp_path / "golden_dataset.yaml"
    shutil.copy(DATASET_PATH, path)
    return path


def _scripted(*answers: str):
    queue = list(answers)
    return lambda prompt: queue.pop(0)


def test_promoted_entry_round_trips_without_provenance(tmp_path):
    export, record_id = _export_file(tmp_path)
    dataset = _dataset_copy(tmp_path)
    before = len(load_dataset(dataset, known_ids=KNOWN | _ids(dataset)))

    ok = review.promote(
        export,
        record_id,
        dataset_path=dataset,
        known_ids=KNOWN | _ids(dataset),
        ask=_scripted(
            "After I've submitted a report, can I still change it?",
            "y",
            "ngo-guide.5-reports-receipts",
            "reporting",
            "grantee",
        ),
        say=lambda _: None,
    )
    assert ok
    entries = load_dataset(dataset, known_ids=KNOWN | _ids(dataset))
    assert len(entries) == before + 1
    new = entries[-1]
    assert new.id.startswith("prod-after-i-ve-submitted-a-report")
    assert new.source == "production"
    assert new.question == "After I've submitted a report, can I still change it?"
    assert new.expected_content_ids == ["ngo-guide.5-reports-receipts"]
    appended = dataset.read_text(encoding="utf-8").split(f"- id: {new.id}")[1]
    for leaked in (record_id, "DE", "country", "created_at", NOW.isoformat()[:10]):
        assert leaked not in appended


def test_enter_keeps_the_question_and_unanswerable_has_no_ids(tmp_path):
    export, record_id = _export_file(tmp_path)
    dataset = _dataset_copy(tmp_path)
    ok = review.promote(
        export,
        record_id,
        dataset_path=dataset,
        known_ids=KNOWN | _ids(dataset),
        ask=_scripted("", "n", "unanswerable", ""),
        say=lambda _: None,
    )
    assert ok
    new = load_dataset(dataset, known_ids=KNOWN | _ids(dataset))[-1]
    assert new.question == "Once it's submitted can I still edit it?"
    assert (new.answerable, new.expected_content_ids, new.persona) == (False, [], None)


def test_unknown_content_id_leaves_dataset_byte_identical(tmp_path):
    export, record_id = _export_file(tmp_path)
    dataset = _dataset_copy(tmp_path)
    original = dataset.read_bytes()
    said: list[str] = []
    ok = review.promote(
        export,
        record_id,
        dataset_path=dataset,
        known_ids=KNOWN | _ids(dataset),
        ask=_scripted("", "y", "no.such-chunk", "reporting", ""),
        say=said.append,
    )
    assert not ok
    assert dataset.read_bytes() == original
    assert any("no.such-chunk" in line for line in said)


def test_blank_category_leaves_dataset_byte_identical(tmp_path):
    export, record_id = _export_file(tmp_path)
    dataset = _dataset_copy(tmp_path)
    original = dataset.read_bytes()
    said: list[str] = []
    ok = review.promote(
        export,
        record_id,
        dataset_path=dataset,
        known_ids=KNOWN | _ids(dataset),
        ask=_scripted("", "n", "  ", ""),
        say=said.append,
    )
    assert not ok
    assert dataset.read_bytes() == original
    assert any("category is required" in line for line in said)


def test_failed_reload_after_write_restores_the_dataset(tmp_path, monkeypatch):
    import tests.evals.retrieval_eval as retrieval_eval

    export, record_id = _export_file(tmp_path)
    dataset = _dataset_copy(tmp_path)
    original = dataset.read_bytes()
    real_load = retrieval_eval.load_dataset
    calls = []

    def load_then_fail(*args, **kwargs):
        calls.append(True)
        if len(calls) > 1:
            raise RuntimeError("reload broke")
        return real_load(*args, **kwargs)

    monkeypatch.setattr(retrieval_eval, "load_dataset", load_then_fail)
    with pytest.raises(RuntimeError, match="reload broke"):
        review.promote(
            export,
            record_id,
            dataset_path=dataset,
            known_ids=KNOWN | _ids(dataset),
            ask=_scripted("", "n", "unanswerable", ""),
            say=lambda _: None,
        )
    assert len(calls) == 2
    assert dataset.read_bytes() == original


def test_existing_comments_survive_promotion(tmp_path):
    export, record_id = _export_file(tmp_path)
    dataset = _dataset_copy(tmp_path)
    comments = [line for line in dataset.read_text().splitlines() if line.lstrip().startswith("#")]
    assert comments
    review.promote(
        export,
        record_id,
        dataset_path=dataset,
        known_ids=KNOWN | _ids(dataset),
        ask=_scripted("", "n", "unanswerable", ""),
        say=lambda _: None,
    )
    text = dataset.read_text()
    assert all(comment in text for comment in comments)
    assert text.startswith(DATASET_PATH.read_text())


def test_unknown_record_id_changes_nothing(tmp_path):
    export, _ = _export_file(tmp_path)
    dataset = _dataset_copy(tmp_path)
    original = dataset.read_bytes()
    assert not review.promote(
        export, "missing", dataset_path=dataset, known_ids=KNOWN, ask=_scripted(), say=print
    )
    assert dataset.read_bytes() == original


def _ids(dataset: Path) -> set[str]:
    import yaml

    raw = yaml.safe_load(dataset.read_text(encoding="utf-8"))
    return {cid for item in raw["entries"] for cid in item["expected_content_ids"]}
