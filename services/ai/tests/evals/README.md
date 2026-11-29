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
