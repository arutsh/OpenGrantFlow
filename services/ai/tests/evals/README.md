# Site-assistant evals

Two kinds of eval live here. The free ones run on every PR; the paid ones run only when asked.

All commands run from `services/ai` with a Postgres test database:

```bash
export AI_TEST_POSTGRES_URL=postgresql://postgres:postgres@localhost:5432/grandflow_ai
```

## Free evals (every PR, no model calls)

```bash
python -m pytest tests/evals -v
```

- **Retrieval evals** (`test_retrieval_evals.py`): recall@k, MRR and unanswerable accuracy over
  `data/golden_dataset.yaml`, against the floors in `baseline.yaml`.
- **Deterministic site-assistant evals** (`test_site_assistant_evals.py`): short-circuits,
  citations and probe checks with a scripted model.
- **Answer-eval library tests** (`test_answer_evals.py`): metrics, caps, gate and baseline logic
  with scripted models, plus `test_answer_baseline_matches_runtime_config`.

These also gate the production reindex: `reindex-content.yml` runs them before `reindex`, so a
content change that drops retrieval below its floors never reaches production.

## Paid answer evals

`scripts/eval_site_assistant.py` asks every golden question and probe once through the real
pipeline, judges served answers for groundedness and completeness, and reports quality, P95
latency, tokens and cost. Generation and the judge both use `ANTHROPIC_API_KEY`; one run costs
about $0.40 on Haiku.

```bash
ANTHROPIC_API_KEY=... python scripts/eval_site_assistant.py run                    # report only
ANTHROPIC_API_KEY=... python scripts/eval_site_assistant.py run --gate             # vs baseline
ANTHROPIC_API_KEY=... python scripts/eval_site_assistant.py run --write-baseline   # new baseline
ANTHROPIC_API_KEY=... python scripts/eval_site_assistant.py compare --candidate-prompt v2
```

`v2` stands for a candidate prompt version that a migration has already added; an unknown
version is refused before any paid call. `compare` also takes `--candidate-model
<dated-model-name>`. It runs production and the candidate side by side under one combined
per-run cap.

### Configuration and baseline

- `data/answer_eval.yaml` (hand-edited): caps, tolerances, judge model and prompt version,
  default token estimates and the price table. A model missing from the price table refuses to
  run; Ollama models cost nothing.
- `data/judge_prompt.yaml`: the versioned judge prompt.
- `answer_baseline.yaml` (machine-written): the last complete production run. Only
  `run --write-baseline` writes it, and only from a complete run. Don't hand-edit it.

### Spend caps

- **Per run: $0.50.** The run estimates its cost from a free retrieval pass and refuses to start
  over the cap; if actual spend reaches the cap mid-run it stops and marks itself incomplete.
  An incomplete run never passes the gate or becomes a baseline.
- **Per month in CI: $1.00.** Each CI run uploads an `eval-cost` artifact, even when it fails.
  The next run sums this month's artifacts and refuses to start if spend plus its estimate
  exceeds the cap. Local runs use your own key and only the per-run cap applies.

Also set a workspace spend limit in the Anthropic console as a backstop outside the repo.

### Running in CI

Add the **`answer-evals`** label to a PR. That starts one run of `answer-evals.yml`, which gates
against the committed baseline and puts the report and cost in the job summary. Later pushes
don't start new runs; to run again, remove and re-add the label. It can also be started by hand
from the Actions tab (`workflow_dispatch`).

There is no schedule: nothing changes between PRs that a nightly run would catch, and a schedule
would spend the monthly budget on unchanged code.

## Promoting a prompt or model change

`test_answer_baseline_matches_runtime_config` fails when the production prompt version or the
default model differs from the baseline, so such a change must come with a new baseline:

1. Add the new prompt as a migration (with `PROMPT_VERSION`) or change the model.
2. Optionally compare first: `python scripts/eval_site_assistant.py compare --candidate-prompt v2`.
3. Write the baseline from a complete run: `python scripts/eval_site_assistant.py run --write-baseline`.
4. Commit `answer_baseline.yaml` with the change and add the `answer-evals` label to the PR. The
   job summary shows the gate result for the new configuration.

Changing `golden_dataset.yaml`, the probe set or the injection corpus changes the dataset
fingerprint, so the gate will also ask for a new baseline.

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
