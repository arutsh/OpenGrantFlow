# Site-assistant evals

## Turning production questions into eval cases

Visitor questions are stored redacted for 90 days in `site_assistant_questions`
(see `specs/site-assistant-feedback`). `scripts/site_assistant_review.py` turns the
interesting ones into permanent `source: production` entries in
`data/golden_dataset.yaml`. There is no HTTP endpoint for this, on purpose.

### 1. Export on prod (read-only)

From the deploy directory on the server:

```
docker compose --env-file .env.prod -f docker-compose.prod.yml exec -T ai \
  python scripts/site_assistant_review.py export --days 30 --rating down --outcome short_circuited \
  > batch-$(date +%F).site-review.jsonl
```

- `--days N` keeps records from the last N days (default 30).
- `--rating` and `--outcome` can be repeated. A record matches if it has any listed
  rating **or** any listed outcome. Leave both out to export everything in the window.
- Each line holds only the record's stored fields. The record count goes to stderr.

### 2. Copy it off the server, then delete it there

```
scp <host>:<deploy-dir>/batch-2026-11-29.site-review.jsonl ~/site-review/
ssh <host> rm <deploy-dir>/batch-2026-11-29.site-review.jsonl
```

Keep exports **outside the repo**, for example in `~/site-review/`. They hold visitor
questions and country codes. `*.site-review.jsonl` is gitignored as a backstop, not as
permission to keep them in a checkout. Delete them once the batch is promoted.

### 3. Promote locally

From `services/ai` in a checkout:

```
python scripts/site_assistant_review.py promote ~/site-review/batch-2026-11-29.site-review.jsonl <record-id>
```

The command shows the record and asks for:

1. the question: press Enter to keep it, or rewrite anything that could identify someone
2. whether the site answers it
3. the expected content IDs, comma-separated, which are checked against the site index
4. the category and persona

It appends one entry with `source: production`, an `id` of `prod-<slug>`, and no record
ID, country or timestamp. Comments in the dataset are kept. An unknown content ID, a
missing category or any other validation error leaves the file unchanged.

### 4. Re-run the evals

```
AI_TEST_POSTGRES_URL=postgresql://postgres:postgres@localhost:5432/grandflow_ai pytest tests/evals
```

The retrieval report shows a separate `by source` block once there's an answerable production entry.
Promoting changes the dataset fingerprint, so once `answer_baseline.yaml` exists (from the
release-gates change), a batch of promotions needs one fresh answer baseline. Promote in
batches to keep that to about one paid run per batch.
