"""Operator CLI for site-assistant question records (design.md Decision 8): export on prod, promote
locally. See tests/evals/README.md for the export -> copy -> promote flow."""

import argparse
import asyncio
import json
import os
import re
import sys
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import IO, Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

from sqlalchemy import or_, select  # noqa: E402

from app.models.site_assistant_question import SiteAssistantQuestion  # noqa: E402

RATINGS = ("up", "down")
OUTCOMES = ("answered", "refused", "short_circuited", "failed")
EXPORT_FIELDS = tuple(c.name for c in SiteAssistantQuestion.__table__.columns)
PERSONAS = ("grantee", "funder", "technical")


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


async def export_records(
    session_factory: Callable[[], Any],
    out: IO[str],
    *,
    days: int,
    ratings: Sequence[str] = (),
    outcomes: Sequence[str] = (),
    now: datetime | None = None,
) -> int:
    """Write matching records as JSON Lines; read-only. Returns how many were written."""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    query = select(SiteAssistantQuestion).where(SiteAssistantQuestion.created_at >= cutoff)
    selectors = []
    if ratings:
        selectors.append(SiteAssistantQuestion.rating.in_(list(ratings)))
    if outcomes:
        selectors.append(SiteAssistantQuestion.outcome.in_(list(outcomes)))
    if selectors:
        query = query.where(or_(*selectors))
    query = query.order_by(SiteAssistantQuestion.created_at)

    async with session_factory() as session:
        records = (await session.execute(query)).scalars().all()
    for record in records:
        row = {name: _jsonable(getattr(record, name)) for name in EXPORT_FIELDS}
        out.write(json.dumps(row, ensure_ascii=False) + "\n")
    return len(records)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48].strip("-") or "question"


def _find_record(export_path: Path, record_id: str) -> dict | None:
    for line in export_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            record = json.loads(line)
            if record.get("id") == record_id:
                return record
    return None


def _entry_block(entry: dict) -> str:
    # JSON scalars are valid YAML, so a text append keeps the file's comments intact.
    lines = [f"  - id: {entry['id']}"]
    for key in ("question", "expected_content_ids", "persona", "category", "answerable", "source"):
        lines.append(f"    {key}: {json.dumps(entry[key], ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


def promote(
    export_path: Path,
    record_id: str,
    *,
    dataset_path: Path,
    known_ids: set[str] | None = None,
    ask: Callable[[str], str] = input,
    say: Callable[[str], None] = print,
) -> bool:
    """Turn one exported record into a `source: production` entry, or leave the dataset as is."""
    from tests.evals.retrieval_eval import (
        GoldenEntry,
        corpus_content_ids,
        load_dataset,
        validate_dataset,
    )

    record = _find_record(export_path, record_id)
    if record is None:
        say(f"No record {record_id} in {export_path}.")
        return False
    say(f"Question: {record['question']}")
    say(f"Outcome: {record['outcome']}  Rating: {record.get('rating')} ({record.get('reason')})")
    say(f"Answer: {record.get('answer')}")
    say(f"Retrieved: {[r['content_id'] for r in record.get('retrieved') or []]}")

    question = ask("Question (Enter keeps it; rewrite anything identifying): ").strip()
    question = question or record["question"]
    answerable = ask("Answerable from the site? [y/n]: ").strip().lower().startswith("y")
    expected: list[str] = []
    if answerable:
        raw = ask("Expected content IDs (comma-separated): ")
        expected = [cid.strip() for cid in raw.split(",") if cid.strip()]
    category = ask("Category: ").strip()
    persona_raw = ask(f"Persona {list(PERSONAS)} (blank for none): ").strip() or None

    corpus = corpus_content_ids() if known_ids is None else known_ids
    existing = load_dataset(dataset_path, known_ids=corpus)
    taken = {e.id for e in existing}
    entry_id = base = f"prod-{_slug(question)}"
    suffix = 2
    while entry_id in taken:
        entry_id, suffix = f"{base}-{suffix}", suffix + 1
    entry = {
        "id": entry_id,
        "question": question,
        "expected_content_ids": expected,
        "persona": persona_raw,
        "category": category,
        "answerable": answerable,
        "source": "production",
    }
    try:
        if not category:
            raise ValueError("category is required")
        validate_dataset([*existing, GoldenEntry(**entry)], corpus)
    except ValueError as exc:
        say(f"Not promoted: {exc}")
        return False

    original = dataset_path.read_bytes()
    text = original.decode("utf-8")
    separator = "" if text.endswith("\n") else "\n"
    dataset_path.write_text(text + separator + _entry_block(entry), encoding="utf-8")
    try:
        load_dataset(dataset_path, known_ids=corpus)
    except Exception:
        dataset_path.write_bytes(original)
        raise
    say(f"Promoted as {entry_id}. Re-run the evals; a batch needs a fresh answer baseline.")
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="read-only JSON Lines export to stdout (prod)")
    export.add_argument("--days", type=int, default=30, help="only records from the last N days")
    export.add_argument("--rating", action="append", choices=RATINGS, default=[])
    export.add_argument("--outcome", action="append", choices=OUTCOMES, default=[])
    promote_parser = commands.add_parser("promote", help="add an exported record to the dataset")
    promote_parser.add_argument("file", type=Path)
    promote_parser.add_argument("record_id")
    args = parser.parse_args(argv)

    if args.command == "export":
        from app.db.session import AsyncSessionLocal

        count = asyncio.run(
            export_records(
                AsyncSessionLocal,
                sys.stdout,
                days=args.days,
                ratings=args.rating,
                outcomes=args.outcome,
            )
        )
        print(f"exported {count} record(s)", file=sys.stderr)
        return 0

    from tests.evals.retrieval_eval import DATASET_PATH

    return 0 if promote(args.file, args.record_id, dataset_path=DATASET_PATH) else 1


if __name__ == "__main__":
    sys.exit(main())
